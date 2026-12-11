"""파이프라인(DAG) 실행 엔진.

JSON(또는 YAML 하위 집합)로 쓴 파이프라인을 단계별로 실행하고, 단계마다
``pipeline_steps`` 에 체크포인트를 남깁니다. 그래서 실행이 중간에 끊겨도
(창 닫힘·정전·재부팅) ``resume`` 으로 완료된 단계를 건너뛰고 이어서 돌 수 있습니다.

핵심 기능
---------
- ``needs`` 로 순서를 정하는 DAG. 선언 순서를 tie-break 로 써서 실행 순서가 항상 같습니다.
- 단계 실패 시 ``retries`` 만큼 재시도, 그래도 실패하면 파이프라인 중단(또는 ``allow_failure``).
- ``agent`` / ``loop`` 단계가 사용량·한도 오류를 내면 ``fallback`` 모델(Claude ↔ Codex)로
  자동 전환해 같은 단계를 다시 시도합니다.
- ``max_usage_pct`` (기본 70): 오늘 모델 호출이 하루 예산의 이 비율에 닿으면
  새 모델 단계를 시작하지 않습니다. 구독 잔여량은 CLI 가 알려 주지 않으므로
  로컬 호출 예산(``usage_budget_daily``)에 대한 비율입니다.
- 단계 유형: ``command`` (임의 명령) · ``agent`` (claude/codex CLI) ·
  ``loop`` (기존 run_loop.py 검토·빌드) · ``python`` (이 저장소의 검사 함수).

파이프라인 파일 형식은 ``docs/파이프라인_작성.md`` 를 보세요.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from woocheol import db

REPO_ROOT = Path(__file__).resolve().parents[1]
PIPELINES_DIR = REPO_ROOT / "pipelines"
MAX_CAPTURE = 12000
DEFAULT_TIMEOUT_S = 1800
DEFAULT_MAX_USAGE_PCT = 70.0
DEFAULT_USAGE_BUDGET = 50

STEP_TYPES = ("command", "agent", "loop", "python")
MODEL_STEP_TYPES = ("agent", "loop")
LOOP_MODES = ("review", "build", "inspect", "check", "roles")
DEFAULT_AGENT_COMMANDS = {
    "claude": ["claude", "-p", "{prompt}"],
    "codex": ["codex", "exec", "{prompt}"],
}
QUOTA_PATTERNS = (
    r"rate[ _-]?limit(?:ed)?",
    r"usage[ _-]?limit",
    r"quota",
    r"\b429\b",
    r"too many requests",
    r"limit (?:has been )?reached",
    r"credit balance",
    r"insufficient[_ ]quota",
    r"out of credits",
    r"사용량 한도",
    r"한도를? 초과",
)
_QUOTA_RE = [re.compile(pattern, re.IGNORECASE) for pattern in QUOTA_PATTERNS]


class PipelineError(ValueError):
    """파이프라인 정의나 실행 조건이 잘못됐을 때."""


@dataclass
class Step:
    id: str
    name: str
    type: str
    needs: list[str] = field(default_factory=list)
    retries: int = 0
    retry_delay_s: float = 0.5
    timeout_s: int = DEFAULT_TIMEOUT_S
    allow_failure: bool = False
    provider: str | None = None
    fallback: str | None = None
    max_usage_pct: float | None = None
    params: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class Pipeline:
    name: str
    title: str
    description: str
    path: Path
    sha256: str
    workdir: Path
    defaults: dict[str, Any]
    steps: list[Step]
    max_usage_pct: float = DEFAULT_MAX_USAGE_PCT
    usage_budget_daily: int = DEFAULT_USAGE_BUDGET
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunContext:
    """한 번의 실행 동안 단계들이 공유하는 값."""

    definition: Pipeline
    run_id: int
    db_path: Path
    log_dir: Path
    say: Callable[[str], None]


# ---------------------------------------------------------------- 정의 읽기


def load_pipeline(path: str | os.PathLike[str], *, workdir: str | os.PathLike[str] | None = None) -> Pipeline:
    """파이프라인 파일을 읽고 검증합니다. 잘못된 정의는 ``PipelineError``."""
    target = Path(path).expanduser()
    if not target.is_absolute():
        target = (Path.cwd() / target).resolve()
    if not target.is_file():
        raise PipelineError(f"파이프라인 파일이 없습니다: {target}")
    text = target.read_text(encoding="utf-8-sig")
    raw = _parse_document(text, target)
    if not isinstance(raw, Mapping):
        raise PipelineError("파이프라인 최상위는 이름·단계를 가진 객체여야 합니다")

    steps_raw = raw.get("steps")
    if not isinstance(steps_raw, list) or not steps_raw:
        raise PipelineError("steps 가 비어 있습니다")

    defaults = dict(raw.get("defaults") or {})
    steps = [_parse_step(item, index, defaults) for index, item in enumerate(steps_raw, 1)]
    _validate_steps(steps)
    topo_order(steps)  # 순환·미지 참조를 여기서 잡습니다.

    max_usage_pct = raw.get("max_usage_pct", defaults.get("max_usage_pct", DEFAULT_MAX_USAGE_PCT))
    try:
        max_usage_pct = float(max_usage_pct)
    except (TypeError, ValueError):
        raise PipelineError(f"max_usage_pct 는 숫자여야 합니다: {max_usage_pct!r}") from None
    if not 1 <= max_usage_pct <= 100:
        raise PipelineError("max_usage_pct 는 1~100 사이여야 합니다")

    budget = raw.get("usage_budget_daily", defaults.get("usage_budget_daily", DEFAULT_USAGE_BUDGET))
    try:
        budget = int(budget)
    except (TypeError, ValueError):
        raise PipelineError(f"usage_budget_daily 는 정수여야 합니다: {budget!r}") from None
    if budget < 1:
        raise PipelineError("usage_budget_daily 는 1 이상이어야 합니다")

    root = Path(workdir).expanduser().resolve() if workdir else _default_workdir(target)
    return Pipeline(
        name=str(raw.get("name") or target.stem),
        title=str(raw.get("title") or raw.get("name") or target.stem),
        description=str(raw.get("description") or ""),
        path=target,
        sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
        workdir=root,
        defaults=defaults,
        steps=steps,
        max_usage_pct=max_usage_pct,
        usage_budget_daily=budget,
        raw=dict(raw),
    )


def list_pipelines(directory: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
    """파이프라인 폴더의 템플릿을 요약해 돌려줍니다 (대시보드 드롭다운용)."""
    folder = Path(directory) if directory else PIPELINES_DIR
    items: list[dict[str, Any]] = []
    if not folder.is_dir():
        return items
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() not in (".json", ".yaml", ".yml"):
            continue
        try:
            pipeline = load_pipeline(path)
        except (PipelineError, OSError) as exc:
            items.append({"file": path.name, "name": path.stem, "error": str(exc), "steps": []})
            continue
        items.append(
            {
                "file": path.name,
                "name": pipeline.name,
                "title": pipeline.title,
                "description": pipeline.description,
                "max_usage_pct": pipeline.max_usage_pct,
                "usage_budget_daily": pipeline.usage_budget_daily,
                "steps": [
                    {
                        "id": step.id,
                        "name": step.name,
                        "type": step.type,
                        "needs": list(step.needs),
                        "provider": step.provider,
                        "fallback": step.fallback,
                    }
                    for step in topo_order(pipeline.steps)
                ],
            }
        )
    return items


def _skip_map(value: Iterable[str] | Mapping[str, str] | None) -> dict[str, str]:
    """꺼진 단계 목록 → {단계 id: 이유}."""
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return {str(key): str(reason or "") for key, reason in value.items()}
    reason = "모듈 프로필에서 꺼진 단계 — 건너뜀"
    return {str(item): reason for item in value}


def describe(pipeline: Pipeline, *, disabled_steps: Iterable[str] | Mapping[str, str] | None = None) -> dict[str, Any]:
    skip_map = _skip_map(disabled_steps)
    return {
        "name": pipeline.name,
        "title": pipeline.title,
        "description": pipeline.description,
        "path": str(pipeline.path),
        "sha256": pipeline.sha256,
        "workdir": str(pipeline.workdir),
        "max_usage_pct": pipeline.max_usage_pct,
        "usage_budget_daily": pipeline.usage_budget_daily,
        "steps": [
            {
                "id": step.id,
                "name": step.name,
                "type": step.type,
                "needs": list(step.needs),
                "provider": step.provider,
                "fallback": step.fallback,
                "retries": step.retries,
                "disabled": step.id in skip_map,
                "disabled_reason": skip_map.get(step.id, ""),
            }
            for step in topo_order(pipeline.steps)
        ],
        "disabled_steps": sorted(skip_map),
    }


def _default_workdir(path: Path) -> Path:
    parent = path.parent
    if parent.name.lower() == "pipelines":
        return parent.parent
    return parent


def _parse_document(text: str, path: Path) -> Any:
    suffix = path.suffix.lower()
    stripped = text.lstrip()
    if suffix == ".json" or stripped.startswith("{"):
        try:
            return json.loads(text)
        except ValueError as exc:
            raise PipelineError(f"JSON 을 읽지 못했습니다: {exc}") from exc
    if suffix in (".yaml", ".yml"):
        try:
            return parse_yaml_subset(text)
        except ValueError as exc:
            raise PipelineError(f"YAML 을 읽지 못했습니다: {exc}") from exc
    try:
        return json.loads(text)
    except ValueError:
        return parse_yaml_subset(text)


def _parse_step(item: Any, index: int, defaults: Mapping[str, Any]) -> Step:
    if not isinstance(item, Mapping):
        raise PipelineError(f"{index}번째 단계가 객체가 아닙니다")
    step_id = str(item.get("id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", step_id):
        raise PipelineError(f"{index}번째 단계의 id 가 올바르지 않습니다: {step_id!r}")
    kind = str(item.get("type") or "command").strip().lower()
    if kind not in STEP_TYPES:
        raise PipelineError(f"{step_id}: 알 수 없는 단계 유형 {kind!r} (가능: {', '.join(STEP_TYPES)})")

    needs = item.get("needs") or []
    if isinstance(needs, str):
        needs = [needs]
    needs = [str(need) for need in needs]

    provider = item.get("provider") or item.get("agent") or item.get("host")
    fallback = item.get("fallback")
    if kind in MODEL_STEP_TYPES and not provider:
        agents = defaults.get("agents") if isinstance(defaults.get("agents"), Mapping) else {}
        provider = "claude" if "claude" in agents else next(iter(agents), None) or "claude"
    if fallback == provider:
        fallback = None

    params = {
        key: value
        for key, value in item.items()
        if key
        not in {
            "id", "name", "type", "needs", "retries", "retry_delay_s", "timeout_s",
            "allow_failure", "provider", "agent", "host", "fallback", "max_usage_pct",
        }
    }
    if isinstance(item.get("params"), Mapping):
        params.pop("params", None)
        params.update(dict(item["params"]))
    name = str(item.get("name") or step_id)
    max_usage = item.get("max_usage_pct")
    try:
        retries = max(0, int(item.get("retries", 0)))
        retry_delay = max(0.0, float(item.get("retry_delay_s", 0.5)))
        timeout_s = max(1, int(item.get("timeout_s", DEFAULT_TIMEOUT_S)))
        max_usage = float(max_usage) if max_usage is not None else None
    except (TypeError, ValueError) as exc:
        raise PipelineError(f"{step_id}: 숫자 옵션이 잘못됐습니다 ({exc})") from None
    if max_usage is not None and not 1 <= max_usage <= 100:
        raise PipelineError(f"{step_id}: max_usage_pct 는 1~100 사이여야 합니다")

    step = Step(
        id=step_id,
        name=name,
        type=kind,
        needs=needs,
        retries=retries,
        retry_delay_s=retry_delay,
        timeout_s=timeout_s,
        allow_failure=bool(item.get("allow_failure", False)),
        provider=str(provider) if provider else None,
        fallback=str(fallback) if fallback else None,
        max_usage_pct=max_usage,
        params=params,
        raw=dict(item),
    )
    _validate_step_params(step)
    return step


def _validate_step_params(step: Step) -> None:
    if step.type == "command":
        run = step.params.get("run")
        if not run or not isinstance(run, (list, str)):
            raise PipelineError(f"{step.id}: command 단계에는 run(명령 배열)이 필요합니다")
    elif step.type == "agent":
        if not (step.params.get("prompt") or step.params.get("prompt_file")):
            raise PipelineError(f"{step.id}: agent 단계에는 prompt 또는 prompt_file 이 필요합니다")
        if step.fallback and step.fallback == step.provider:
            raise PipelineError(f"{step.id}: fallback 이 provider 와 같습니다")
    elif step.type == "loop":
        mode = str(step.params.get("mode") or "review")
        if mode not in LOOP_MODES:
            raise PipelineError(f"{step.id}: loop mode 는 {', '.join(LOOP_MODES)} 중 하나여야 합니다")
        step.params["mode"] = mode
    elif step.type == "python":
        target = str(step.params.get("callable") or "")
        if ":" not in target:
            raise PipelineError(f"{step.id}: python 단계의 callable 은 '모듈:함수' 형식이어야 합니다")


def _validate_steps(steps: list[Step]) -> None:
    seen: set[str] = set()
    for step in steps:
        if step.id in seen:
            raise PipelineError(f"단계 id 가 중복됩니다: {step.id}")
        seen.add(step.id)
    for step in steps:
        for need in step.needs:
            if need == step.id:
                raise PipelineError(f"{step.id}: 자기 자신을 needs 로 가질 수 없습니다")
            if need not in seen:
                raise PipelineError(f"{step.id}: 없는 단계를 needs 로 참조합니다: {need}")


def topo_order(steps: Sequence[Step]) -> list[Step]:
    """의존성 순서로 단계를 정렬합니다. 같은 조건이면 선언 순서를 지킵니다."""
    by_id = {step.id: step for step in steps}
    declared = {step.id: index for index, step in enumerate(steps)}
    indegree = {step.id: len(set(step.needs)) for step in steps}
    ready = [step.id for step in steps if indegree[step.id] == 0]
    ordered: list[Step] = []
    while ready:
        ready.sort(key=declared.get)
        current = ready.pop(0)
        ordered.append(by_id[current])
        for step in steps:
            if current in step.needs:
                indegree[step.id] -= 1
                if indegree[step.id] == 0:
                    ready.append(step.id)
    if len(ordered) != len(steps):
        remaining = [step.id for step in steps if step.id not in {item.id for item in ordered}]
        raise PipelineError("순환 의존성이 있습니다: " + ", ".join(sorted(remaining)))
    return ordered


# ---------------------------------------------------------------- 실행


def run_pipeline(
    path: str | os.PathLike[str],
    *,
    db_path: str | os.PathLike[str] | None = None,
    workdir: str | os.PathLike[str] | None = None,
    resume: int | None = None,
    force: bool = False,
    dry_run: bool = False,
    log: Callable[[str], None] | None = None,
    disabled_steps: Iterable[str] | Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """파이프라인을 실행(또는 재개)하고 결과 요약을 돌려줍니다.

    ``disabled_steps`` 는 꺼진 모듈(프로필)에 속한 단계입니다. 그 단계는 실행하지 않고
    ``skipped`` 로 남기되, 뒤 단계가 막히지 않도록 완료로도 쳐 줍니다.
    """
    say = log or (lambda message: print(message, flush=True))
    skip_map = _skip_map(disabled_steps)
    target_db = Path(db_path).expanduser() if db_path else db.default_db_path()

    if dry_run:
        definition = load_pipeline(path, workdir=workdir)
        say(f"▷ {definition.title} ({definition.name}) · 단계 {len(definition.steps)}개 · "
            f"사용량 상한 {definition.max_usage_pct:g}% / 하루 {definition.usage_budget_daily}회")
        for index, step in enumerate(topo_order(definition.steps), 1):
            needs = f" ← {', '.join(step.needs)}" if step.needs else ""
            model = f" [{step.provider or '-'}→{step.fallback}]" if step.type in MODEL_STEP_TYPES else ""
            mark = " ⏭ 꺼짐" if step.id in skip_map else ""
            say(f"  {index}. {step.id} · {step.name} ({step.type}){model}{needs}{mark}")
        return {
            "status": "dry-run",
            "pipeline": definition.name,
            "steps": describe(definition, disabled_steps=skip_map)["steps"],
            "disabled_steps": sorted(skip_map),
        }

    conn = db.connect(target_db)
    try:
        resume_detail: Mapping[str, Any] = {}
        if resume is not None:
            resume_detail = _resume_detail(conn, int(resume))
            if workdir is None and resume_detail.get("workdir"):
                workdir = resume_detail["workdir"]
        definition = load_pipeline(path, workdir=workdir)
        run_id, done = _prepare_run(conn, definition, resume=resume, force=force)
        info = _run_detail(definition)
        log_dir = _log_dir(target_db, run_id, definition.name)
        log_dir.mkdir(parents=True, exist_ok=True)
        db.set_run_artifacts(conn, run_id, log_dir)
        ctx = RunContext(
            definition=definition, run_id=run_id, db_path=target_db, log_dir=log_dir, say=say
        )

        say(f"▶ {definition.title} · run #{run_id} · 단계 {len(definition.steps)}개"
            + (" (재개)" if resume else ""))
        say(f"  사용량 상한 {definition.max_usage_pct:g}% / 하루 {definition.usage_budget_daily}회 · "
            f"기록 {target_db}")
        if resume:
            say(f"  완료된 단계 {len(done)}개는 건너뜁니다.")

        order = topo_order(definition.steps)
        stop_reason: str | None = None
        usage_alerted = False
        started = time.monotonic()

        for index, step in enumerate(order, 1):
            label = f"{index}/{len(order)} {step.name}"
            if step.id in done:
                say(f"↷ {label} — 완료된 단계, 건너뜀")
                continue
            if stop_reason:
                _mark_skipped(conn, run_id, step, f"이전 단계 실패로 건너뜀: {stop_reason}", idx=index)
                continue
            unmet = [need for need in step.needs if need not in done]
            if unmet:
                _mark_skipped(conn, run_id, step, "선행 단계 미완료: " + ", ".join(unmet), idx=index)
                say(f"↷ {label} — 선행 단계 미완료 ({', '.join(unmet)})")
                continue
            if step.id in skip_map:
                reason = skip_map[step.id] or "모듈 프로필에서 꺼진 단계 — 건너뜀"
                _mark_skipped(conn, run_id, step, reason, idx=index)
                done.add(step.id)
                say(f"⏭ {label} — {reason}")
                continue

            if step.type in MODEL_STEP_TYPES:
                limit = step.max_usage_pct or definition.max_usage_pct
                usage = db.usage_today(conn, budget=definition.usage_budget_daily)
                if usage["pct"] is not None and usage["pct"] >= limit:
                    message = (
                        f"사용량 상한 {limit:g}% 도달 — 오늘 {usage['calls']}/{usage['budget']}회 "
                        f"({usage['pct']}%). 새 모델 단계를 시작하지 않습니다."
                    )
                    _mark_skipped(conn, run_id, step, message, checkpoint={"usage": usage}, idx=index)
                    say(f"⏸ {label} — {message}")
                    if not usage_alerted:
                        db.add_alert(
                            conn=conn,
                            kind="quota",
                            title=f"사용량 상한 {limit:g}% 도달",
                            message=message,
                            severity="warning",
                            source=f"pipeline:{definition.name}",
                            run_id=run_id,
                        )
                        usage_alerted = True
                    if not step.allow_failure:
                        stop_reason = message
                    continue

            say(f"▶ {label}")
            outcome = _execute_step(conn, ctx, step, index)
            if outcome["status"] == "completed":
                done.add(step.id)
                say(f"✔ {label} — {outcome['duration_s']:.1f}s"
                    + (f" · {outcome['provider']}" if outcome.get("provider") else ""))
            elif step.allow_failure:
                say(f"⚠ {label} — 실패했지만 계속합니다: {outcome['error']}")
            else:
                stop_reason = outcome["error"] or f"{step.id} 단계 실패"
                say(f"✘ {label} — {stop_reason}")

        duration = round(time.monotonic() - started, 2)
        summary_steps = db.step_rows(conn, run_id)
        if stop_reason:
            db.finish_run(conn, run_id, "failed", exit_code=1, error=stop_reason, duration_s=duration)
            if not usage_alerted:
                db.add_alert(
                    conn=conn,
                    kind="error",
                    title=f"파이프라인 실패: {definition.title}",
                    message=stop_reason,
                    severity="critical",
                    source=f"pipeline:{definition.name}",
                    run_id=run_id,
                )
            say(f"✘ run #{run_id} 실패 · {duration}s · {stop_reason}")
            status = "failed"
        else:
            db.finish_run(conn, run_id, "completed", exit_code=0, duration_s=duration)
            db.add_alert(
                conn=conn,
                kind="completed",
                title=f"파이프라인 완료: {definition.title}",
                message=f"{len(definition.steps)}단계 · {duration}s · run #{run_id}",
                severity="info",
                source=f"pipeline:{definition.name}",
                run_id=run_id,
            )
            say(f"✔ run #{run_id} 완료 · {duration}s")
            status = "completed"

        usage = db.usage_today(conn, budget=definition.usage_budget_daily)
        return {
            "run_id": run_id,
            "pipeline": definition.name,
            "title": definition.title,
            "status": status,
            "error": stop_reason,
            "duration_s": duration,
            "steps": summary_steps,
            "usage": usage,
            "db": str(target_db),
            "log_dir": str(log_dir),
            "detail": info,
        }
    finally:
        conn.close()


def _resume_detail(conn, run_id: int) -> dict[str, Any]:
    row = db.get_run(conn, int(run_id))
    if row is None:
        raise PipelineError(f"run #{run_id} 가 없습니다")
    if row["kind"] != "pipeline":
        raise PipelineError(f"run #{run_id} 는 파이프라인 실행이 아닙니다 (kind={row['kind']})")
    return dict(row.get("detail") or {})


def _prepare_run(
    conn,
    definition: Pipeline,
    *,
    resume: int | None,
    force: bool,
) -> tuple[int, set[str]]:
    if resume is None:
        run_id = db.start_run(
            conn,
            kind="pipeline",
            mode="pipeline",
            plan_path=definition.path,
            plan_sha256=definition.sha256,
            detail=_run_detail(definition),
        )
        return run_id, set()

    detail = _resume_detail(conn, int(resume))
    previous_path = detail.get("pipeline_path")
    if previous_path and Path(previous_path).resolve() != Path(definition.path).resolve():
        raise PipelineError(
            f"run #{resume} 는 다른 파이프라인입니다: {previous_path} (지금: {definition.path})"
        )
    previous_sha = detail.get("pipeline_sha256")
    if previous_sha and previous_sha != definition.sha256 and not force:
        raise PipelineError(
            "파이프라인 정의가 바뀌었습니다. 체크포인트가 맞지 않을 수 있습니다. "
            "그래도 이어서 돌리려면 --force 를 붙이세요."
        )
    merged = dict(detail)
    merged["resumed_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    if force:
        merged["pipeline_sha256"] = definition.sha256
        merged["pipeline_path"] = str(definition.path)
        merged["workdir"] = str(definition.workdir)
    db.reopen_run(conn, int(resume), detail=merged)
    return int(resume), db.completed_step_ids(conn, int(resume))


def _run_detail(definition: Pipeline) -> dict[str, Any]:
    return {
        "pipeline": definition.name,
        "pipeline_title": definition.title,
        "pipeline_path": str(definition.path),
        "pipeline_sha256": definition.sha256,
        "workdir": str(definition.workdir),
        "max_usage_pct": definition.max_usage_pct,
        "usage_budget_daily": definition.usage_budget_daily,
        "steps": [step.id for step in topo_order(definition.steps)],
    }


def _log_dir(db_path: Path, run_id: int, name: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", name)[:40] or "pipeline"
    return db_path.parent / "pipeline_logs" / f"{run_id:04d}-{safe}"


def _mark_skipped(
    conn,
    run_id: int,
    step: Step,
    reason: str,
    checkpoint: Mapping[str, Any] | None = None,
    idx: int | None = None,
) -> None:
    db.begin_step(conn, run_id, step.id, name=step.name, idx=idx, kind=step.type)
    db.finish_step(
        conn, run_id, step.id, "skipped", error=reason, checkpoint=checkpoint, duration_s=0.0
    )


# ---------------------------------------------------------------- 단계 실행


def _execute_step(conn, ctx: RunContext, step: Step, index: int) -> dict[str, Any]:
    definition = ctx.definition
    run_id = ctx.run_id
    providers: list[str | None] = [None]
    if step.type in MODEL_STEP_TYPES:
        primary = step.provider or "claude"
        providers = [primary]
        if step.fallback and step.fallback != primary:
            providers.append(step.fallback)

    attempts = max(1, step.retries + 1)
    last_error = ""
    quota_seen = False
    total_started = time.monotonic()

    for attempt in range(1, attempts + 1):
        for position, provider in enumerate(providers):
            db.begin_step(
                conn, run_id, step.id, name=step.name, idx=index, kind=step.type,
                provider=provider, attempt=attempt,
            )
            started = time.monotonic()
            try:
                outcome = _run_once(step, provider, ctx)
            except Exception as exc:  # 단계 함수·명령 준비 오류도 기록으로 남깁니다.
                outcome = {
                    "ok": False, "exit_code": None, "output": "",
                    "error": f"{type(exc).__name__}: {exc}", "checkpoint": {},
                }
            duration = round(time.monotonic() - started, 2)
            if step.type in MODEL_STEP_TYPES:
                db.record_usage(
                    conn, provider=provider, kind=step.type, run_id=run_id, step_id=step.id
                )

            if outcome["ok"]:
                db.finish_step(
                    conn, run_id, step.id, "completed",
                    exit_code=outcome.get("exit_code"),
                    output=_clip(outcome.get("output", "")),
                    checkpoint={
                        **(outcome.get("checkpoint") or {}),
                        "attempt": attempt,
                        "duration_s": duration,
                    },
                    provider=provider,
                    duration_s=duration,
                )
                return {
                    "status": "completed",
                    "provider": provider,
                    "duration_s": round(time.monotonic() - total_started, 2),
                    "error": None,
                }

            last_error = outcome.get("error") or _clip(outcome.get("output", "")) or "알 수 없는 오류"
            quota = detect_quota(f"{outcome.get('output', '')}\n{outcome.get('error', '')}")
            quota_seen = quota_seen or bool(quota)
            db.finish_step(
                conn, run_id, step.id, "failed",
                exit_code=outcome.get("exit_code"),
                output=_clip(outcome.get("output", "")),
                error=last_error,
                provider=provider,
                duration_s=duration,
            )
            if quota and position + 1 < len(providers):
                next_provider = providers[position + 1]
                ctx.say(f"  ⚠ {provider} 사용량·한도 오류 감지 → {next_provider} 로 전환")
                db.add_alert(
                    conn=conn,
                    kind="quota",
                    title=f"{provider} 한도 감지 · {next_provider} 로 전환",
                    message=_clip(last_error, 500),
                    severity="warning",
                    source=f"pipeline:{definition.name}:{step.id}",
                    run_id=run_id,
                )
                continue
            if quota:
                break
        if quota_seen:
            # 한도는 기다린다고 풀리지 않으므로 재시도하지 않습니다.
            break
        if attempt < attempts:
            ctx.say(f"  ↻ {step.id} 재시도 {attempt}/{step.retries} — {last_error[:120]}")
            if step.retry_delay_s:
                time.sleep(step.retry_delay_s)

    if quota_seen:
        db.add_alert(
            conn=conn,
            kind="quota",
            title=f"사용량·한도 오류: {step.name}",
            message=_clip(last_error, 500),
            severity="critical",
            source=f"pipeline:{definition.name}:{step.id}",
            run_id=run_id,
        )
    return {
        "status": "failed",
        "provider": providers[-1] if providers else None,
        "duration_s": round(time.monotonic() - total_started, 2),
        "error": last_error,
    }


def _run_once(step: Step, provider: str | None, ctx: RunContext) -> dict[str, Any]:
    if step.type == "command":
        argv = _argv(step.params.get("run"), ctx, step, provider=None)
        return _run_process_step(step, argv, ctx, provider)
    if step.type == "agent":
        prompt = _prompt(step, ctx)
        template = _agent_template(step, provider, ctx.definition)
        argv = [_expand(str(part), ctx, step, prompt=prompt) for part in template]
        if "{prompt}" not in " ".join(str(part) for part in template):
            argv.append(prompt)
        return _run_process_step(step, argv, ctx, provider)
    if step.type == "loop":
        argv = _loop_argv(step, provider, ctx)
        return _run_process_step(step, argv, ctx, provider)
    if step.type == "python":
        return _run_python_step(step, ctx)
    raise PipelineError(f"알 수 없는 단계 유형: {step.type}")


def _run_process_step(
    step: Step, argv: list[str], ctx: RunContext, provider: str | None
) -> dict[str, Any]:
    env = dict(os.environ)
    env.update(
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
        WOOCHEOL_RUN_ID=str(ctx.run_id),
        WOOCHEOL_STEP_ID=step.id,
        WOOCHEOL_PIPELINE=ctx.definition.name,
        WOOCHEOL_DB=str(ctx.db_path),
        WOOCHEOL_LOG_DIR=str(ctx.log_dir),
    )
    env.update({str(key): str(value) for key, value in (step.params.get("env") or {}).items()})
    code, output, timed_out = _run_process(argv, ctx.definition.workdir, env, step.timeout_s)
    _write_step_log(ctx.log_dir, step, argv, output, code, timed_out)
    error = None
    if timed_out:
        error = f"시간 초과 ({step.timeout_s}초)"
    elif code != 0:
        error = f"종료 코드 {code}" + (f": {_last_line(output)}" if _last_line(output) else "")
    return {
        "ok": error is None,
        "exit_code": code,
        "output": output,
        "error": error,
        "checkpoint": {"argv": argv, "timed_out": timed_out},
    }


def _run_python_step(step: Step, ctx: RunContext) -> dict[str, Any]:
    definition = ctx.definition
    target = str(step.params.get("callable") or "")
    function = _resolve_callable(target, definition.workdir)
    params = {
        key: _expand(str(value), ctx, step) if isinstance(value, str) else value
        for key, value in step.params.items()
        if key != "callable"
    }
    given = {
        "run_id": ctx.run_id,
        "step_id": step.id,
        "workdir": str(definition.workdir),
        "pipeline_dir": str(definition.path.parent),
        "pipeline": definition.name,
        "pipeline_title": definition.title,
        "db_path": str(ctx.db_path),
        "log_dir": str(ctx.log_dir),
        "max_usage_pct": step.max_usage_pct or definition.max_usage_pct,
    }
    try:
        result = function(params, given)
    except Exception as exc:  # noqa: BLE001 - 단계 실패로 기록하고 계속
        return {
            "ok": False, "exit_code": 1, "output": "",
            "error": f"{type(exc).__name__}: {exc}", "checkpoint": {},
        }
    if result is None:
        result = {}
    if not isinstance(result, Mapping):
        result = {"value": result}
    ok = bool(result.get("ok", True))
    error = None
    if not ok:
        issues = result.get("issues") or []
        detail = "; ".join(str(item.get("message", item)) for item in issues[:3]) if isinstance(issues, list) else str(issues)
        error = str(result.get("error") or detail or "검사에서 문제가 발견됐습니다")
    return {
        "ok": ok,
        "exit_code": 0 if ok else 1,
        "output": json.dumps(result, ensure_ascii=False, default=str)[:MAX_CAPTURE],
        "error": error,
        "checkpoint": dict(result),
    }


def _agent_template(step: Step, provider: str | None, definition: Pipeline) -> list[str]:
    agents = definition.defaults.get("agents")
    if isinstance(agents, Mapping):
        entry = agents.get(provider or "") if provider else None
        if isinstance(entry, Mapping) and entry.get("command"):
            command = entry["command"]
            return [command] if isinstance(command, str) else [str(part) for part in command]
    return list(DEFAULT_AGENT_COMMANDS.get(provider or "claude", DEFAULT_AGENT_COMMANDS["claude"]))


def _prompt(step: Step, ctx: RunContext) -> str:
    definition = ctx.definition
    inline = step.params.get("prompt")
    if inline:
        return _expand(str(inline), ctx, step)
    raw = str(step.params.get("prompt_file") or "")
    path = Path(_expand(raw, ctx, step))
    if not path.is_absolute():
        path = definition.workdir / path
    return path.read_text(encoding="utf-8")


def _argv(run: Any, ctx: RunContext, step: Step, provider: str | None) -> list[str]:
    if isinstance(run, str):
        parts = shlex.split(run, posix=(os.name != "nt"))
    else:
        parts = [str(part) for part in run]
    return [_expand(part, ctx, step, provider) for part in parts]


def _loop_argv(step: Step, provider: str | None, ctx: RunContext) -> list[str]:
    params = step.params
    argv = [
        sys.executable,
        str(REPO_ROOT / "scripts" / "run_loop.py"),
        str(params.get("mode") or "review"),
        "--host",
        str(provider or "claude"),
        "--db",
        str(ctx.db_path),
    ]
    for key, flag in (
        ("plan", "--plan"),
        ("proof", "--proof"),
        ("approval", "--approval"),
        ("base", "--base"),
        ("repo", "--repo"),
        ("artifacts", "--artifacts"),
    ):
        value = params.get(key)
        if value:
            argv += [flag, str(value)]
    extra = params.get("extra") or []
    if isinstance(extra, str):
        extra = shlex.split(extra, posix=(os.name != "nt"))
    argv += [str(item) for item in extra]
    return [_expand(part, ctx, step, provider) for part in argv]


_EXPAND_RE = re.compile(r"\{(workdir|pipeline_dir|run_id|step_id|python|db|pipeline)\}")


def _expand(
    value: str, ctx: RunContext, step: Step, provider: str | None = None, prompt: str | None = None
) -> str:
    if value == "{prompt}" and prompt is not None:
        return prompt
    mapping = {
        "workdir": str(ctx.definition.workdir),
        "pipeline_dir": str(ctx.definition.path.parent),
        "run_id": str(ctx.run_id),
        "step_id": step.id,
        "python": sys.executable,
        "db": str(ctx.db_path),
        "pipeline": ctx.definition.name,
    }
    return _EXPAND_RE.sub(lambda match: mapping.get(match.group(1), match.group(0)), value)


def _resolve_callable(spec: str, workdir: Path) -> Callable[..., Any]:
    target, _, name = spec.rpartition(":")
    if not target or not name:
        raise PipelineError(f"callable 형식이 잘못됐습니다: {spec}")
    for extra in (str(REPO_ROOT), str(workdir)):
        if extra not in sys.path:
            sys.path.append(extra)
    if target.endswith(".py") or "/" in target or "\\" in target:
        path = Path(target)
        if not path.is_absolute():
            path = workdir / path
        module_name = "woocheol_step_" + hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:10]
        spec_obj = importlib.util.spec_from_file_location(module_name, path)
        if spec_obj is None or spec_obj.loader is None:
            raise PipelineError(f"파이썬 파일을 불러올 수 없습니다: {path}")
        module = importlib.util.module_from_spec(spec_obj)
        spec_obj.loader.exec_module(module)
    else:
        module = importlib.import_module(target)
    function = getattr(module, name, None)
    if not callable(function):
        raise PipelineError(f"함수를 찾을 수 없습니다: {spec}")
    return function


def _run_process(
    argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout_s: int
) -> tuple[int, str, bool]:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    command = [str(part) for part in argv]
    if os.name == "nt" and command:
        # Windows 에서 claude·codex 가 .cmd 셈이면 cmd /c 로 감싸야 실행됩니다.
        resolved = shutil.which(command[0])
        if resolved and Path(resolved).suffix.lower() in (".cmd", ".bat"):
            command = ["cmd", "/c", resolved, *command[1:]]
    try:
        proc = subprocess.Popen(
            command,
            cwd=str(cwd),
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
    except OSError as exc:
        return 127, f"명령을 실행할 수 없습니다: {exc}".strip(), False
    timed_out = False
    try:
        output, _ = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tree(proc)
        try:
            output, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            output = ""
    code = proc.returncode if proc.returncode is not None else -1
    return int(code), output or "", timed_out


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            proc.terminate()
    except OSError:
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def _write_step_log(
    log_dir: Path, step: Step, argv: Sequence[str], output: str, code: int, timed_out: bool
) -> None:
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", step.id)[:40] or "step"
        path = log_dir / f"{stamp}-{safe}.log"
        path.write_text(
            "$ " + " ".join(str(part) for part in argv) + "\n"
            + f"# exit={code} timeout={timed_out}\n\n" + (output or ""),
            encoding="utf-8",
        )
    except OSError:
        pass


def detect_quota(text: str) -> str | None:
    """출력에서 사용량·한도 오류 신호를 찾습니다."""
    if not text:
        return None
    for pattern in _QUOTA_RE:
        match = pattern.search(text)
        if match:
            return match.group(0)
    return None


def _clip(text: Any, limit: int = MAX_CAPTURE) -> str:
    value = "" if text is None else str(text)
    if len(value) <= limit:
        return value
    return "…(앞부분 생략)\n" + value[-limit:]


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1][:300] if lines else ""


# ---------------------------------------------------------------- YAML 하위 집합

_YAML_SCALARS = {
    "true": True, "yes": True, "on": True,
    "false": False, "no": False, "off": False,
    "null": None, "~": None,
}


def parse_yaml_subset(text: str) -> Any:
    """파이프라인 파일에 쓰는 YAML 하위 집합만 읽습니다.

    지원: 들여쓰기 기반 매핑·목록, ``- key: value`` 목록 항목, 따옴표 문자열,
    숫자·불리언·null, ``[a, b]`` 인라인 목록, ``#`` 주석. 앵커·다중 문서·
    블록 문자열(``|``, ``>``)은 지원하지 않습니다 — 그런 파일은 JSON 으로 쓰세요.
    """
    lines: list[tuple[int, str, int]] = []
    for number, raw_line in enumerate(text.splitlines(), 1):
        line = _strip_yaml_comment(raw_line).replace("\t", "    ")
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        lines.append((indent, line.strip(), number))
    if not lines:
        return None
    value, index = _yaml_block(lines, 0, lines[0][0])
    if index != len(lines):
        raise ValueError(f"{lines[index][2]}번째 줄을 해석하지 못했습니다")
    return value


def _strip_yaml_comment(line: str) -> str:
    quote: str | None = None
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in ("'", '"'):
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
    return line


def _yaml_block(lines: list[tuple[int, str, int]], index: int, indent: int) -> tuple[Any, int]:
    if index >= len(lines):
        return None, index
    if lines[index][1].startswith("- "):
        return _yaml_list(lines, index, indent)
    return _yaml_map(lines, index, indent)


def _yaml_list(lines: list[tuple[int, str, int]], index: int, indent: int) -> tuple[list[Any], int]:
    items: list[Any] = []
    while index < len(lines):
        line_indent, content, _number = lines[index]
        if line_indent != indent or not content.startswith("- "):
            break
        rest = content[2:].strip()
        if not rest:
            index += 1
            value, index = _yaml_block(lines, index, indent + 2) if index < len(lines) and lines[index][0] > indent else (None, index)
            items.append(value)
            continue
        if re.match(r"^[A-Za-z0-9_.-]+:(\s|$)", rest):
            # "- key: value" — 항목 하나가 매핑입니다. (URL 의 ':' 는 제외)
            key, _, tail = rest.partition(":")
            item: dict[str, Any] = {}
            key = key.strip()
            tail = tail.strip()
            if tail:
                item[key] = _yaml_scalar(tail)
                index += 1
            else:
                index += 1
                if index < len(lines) and lines[index][0] > indent:
                    item[key], index = _yaml_block(lines, index, lines[index][0])
                else:
                    item[key] = None
            while index < len(lines) and lines[index][0] > indent and not lines[index][1].startswith("- "):
                sub_indent, sub_content, _ = lines[index]
                if ":" not in sub_content:
                    raise ValueError(f"매핑 항목을 해석하지 못했습니다: {sub_content}")
                sub_key, _, sub_tail = sub_content.partition(":")
                sub_key, sub_tail = sub_key.strip(), sub_tail.strip()
                index += 1
                if sub_tail:
                    item[sub_key] = _yaml_scalar(sub_tail)
                elif index < len(lines) and lines[index][0] > sub_indent:
                    item[sub_key], index = _yaml_block(lines, index, lines[index][0])
                else:
                    item[sub_key] = None
            items.append(item)
            continue
        items.append(_yaml_scalar(rest))
        index += 1
    return items, index


def _yaml_map(lines: list[tuple[int, str, int]], index: int, indent: int) -> tuple[dict[str, Any], int]:
    result: dict[str, Any] = {}
    while index < len(lines):
        line_indent, content, number = lines[index]
        if line_indent < indent:
            break
        if line_indent > indent:
            raise ValueError(f"{number}번째 줄의 들여쓰기가 맞지 않습니다")
        if content.startswith("- "):
            break
        if ":" not in content:
            raise ValueError(f"{number}번째 줄에 ':' 가 없습니다: {content}")
        key, _, tail = content.partition(":")
        key = key.strip().strip("'\"")
        tail = tail.strip()
        index += 1
        if tail:
            result[key] = _yaml_scalar(tail)
            continue
        if index < len(lines) and lines[index][0] > indent:
            result[key], index = _yaml_block(lines, index, lines[index][0])
        elif index < len(lines) and lines[index][0] == indent and lines[index][1].startswith("- "):
            result[key], index = _yaml_list(lines, index, indent)
        else:
            result[key] = None
    return result, index


def _yaml_scalar(text: str) -> Any:
    text = text.strip()
    if not text:
        return None
    if text[0] in ("'", '"') and text[-1:] == text[0] and len(text) >= 2:
        inner = text[1:-1]
        return inner.replace("''", "'") if text[0] == "'" else json.loads(text)
    if text.startswith("[") and text.endswith("]"):
        body = text[1:-1].strip()
        if not body:
            return []
        return [_yaml_scalar(part) for part in _split_inline(body)]
    if text.startswith("{") and text.endswith("}"):
        try:
            return json.loads(text)
        except ValueError:
            body = text[1:-1].strip()
            result: dict[str, Any] = {}
            for part in _split_inline(body):
                key, _, value = part.partition(":")
                result[key.strip().strip("'\"")] = _yaml_scalar(value)
            return result
    lowered = text.lower()
    if lowered in _YAML_SCALARS:
        return _YAML_SCALARS[lowered]
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?\d+\.\d+", text):
        return float(text)
    return text


def _split_inline(body: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    quote: str | None = None
    depth = 0
    for char in body:
        if quote:
            current.append(char)
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
            current.append(char)
        elif char in "[{":
            depth += 1
            current.append(char)
        elif char in "]}":
            depth -= 1
            current.append(char)
        elif char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    if current:
        parts.append("".join(current).strip())
    return [part for part in parts if part]
