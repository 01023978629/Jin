"""24시간 3AI 릴레이 — 클로드가 정하고, 코덱스가 하고, 한도면 코덱스2가 이어받습니다.

한 바퀴(cycle)의 순서::

    plan(클로드) → dispatch(일감 집기) → execute(코덱스1) → review(클로드)
                  ↳ 코덱스1이 한도·사용량 오류면 → cooldown → 코덱스2로 넘김
                  ↳ 둘 다 막히면 쿨다운으로 쉬었다가 **스스로 다시 시작**

지키는 것
---------
- **멈추지 않는다**: 한도·한도 오류는 '실패'가 아니라 '기다림'입니다. 쿨다운·백오프를
  두고 다시 돌아옵니다(``cooldown_s``·``max_cooldown_s``).
- **끊겨도 이어진다**: 단계마다 ``relay_runs`` 에 심장박동과 체크포인트를 남깁니다.
  PC 가 꺼지면 ``recover`` 가 끊긴 실행을 ``interrupted`` 로 바꾸고, 다음 실행이 그
  체크포인트(사이클 수·제공자 상태)에서 이어집니다. 임대가 끝난 일감은 대기로 돌아갑니다.
- **바깥 일은 승인 뒤에**: 게시·병합·돈이 걸린 일은 결과를 ``approval_queue`` 에 올리고
  끝냅니다. 승인은 대표가 대시보드에서 합니다.

실행기(runner)는 갈아 끼울 수 있습니다. 기본값은 ``codex exec`` · ``claude -p`` CLI
이고, 시험에서는 가짜 실행기를 넣습니다.

    from woocheol import relay
    engine = relay.RelayEngine(relay.RelayConfig(max_cycles=3), conn)
    summary = engine.run()
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from woocheol import approval_queue, case_generator, db, work_queue

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_FILE = "relay"
DEFAULT_WORKERS = ("codex1", "codex2")
ALL_PROVIDERS = ("claude", "codex1", "codex2")
MAX_CAPTURE = 4000

DEFAULT_CONFIG: dict[str, Any] = {
    "workers": list(DEFAULT_WORKERS),
    "max_tasks_per_cycle": 3,
    "cooldown_s": 600,
    "max_cooldown_s": 21600,
    "retry_backoff_s": 60,
    "lease_s": 900,
    "poll_s": 30,
    "task_timeout_s": 1800,
    "review": True,
    "idle_stop_cycles": 0,
    "commands": {
        "claude": ["claude", "-p", "{prompt}"],
        "codex1": ["codex", "exec", "{prompt}"],
        "codex2": ["codex", "exec", "{prompt}"],
    },
}


class RelayError(ValueError):
    """릴레이 설정·실행이 잘못됐을 때."""


@dataclass
class TaskOutcome:
    """실행기가 돌려주는 한 일의 결과."""

    ok: bool
    output: str = ""
    error: str = ""
    quota: bool = False
    result: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_any(cls, value: Any) -> "TaskOutcome":
        if isinstance(value, cls):
            return value
        if isinstance(value, Mapping):
            return cls(
                ok=bool(value.get("ok")),
                output=str(value.get("output") or ""),
                error=str(value.get("error") or ""),
                quota=bool(value.get("quota")),
                result=dict(value.get("result") or {}),
            )
        if value is None:
            return cls(ok=True)
        return cls(ok=bool(value), output=str(value))


@dataclass
class ReviewResult:
    ok: bool
    summary: str = ""
    issues: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "summary": self.summary, "issues": self.issues}


@dataclass
class RelayConfig:
    workers: list[str] = field(default_factory=lambda: list(DEFAULT_WORKERS))
    max_tasks_per_cycle: int = 3
    cooldown_s: float = 600.0
    max_cooldown_s: float = 21600.0
    retry_backoff_s: float = 60.0
    lease_s: float = 900.0
    poll_s: float = 30.0
    task_timeout_s: int = 1800
    review: bool = True
    idle_stop_cycles: int = 0
    max_cycles: int = 0
    max_tasks: int = 0
    commands: dict[str, list[str]] = field(default_factory=dict)
    dry_run: bool = False

    def validate(self) -> "RelayConfig":
        workers = [str(item) for item in self.workers if str(item).strip()]
        if not workers:
            raise RelayError("workers 가 비어 있습니다 (codex1, codex2)")
        unknown = [item for item in workers if item not in ALL_PROVIDERS]
        if unknown:
            raise RelayError(f"알 수 없는 제공자: {', '.join(unknown)}")
        if "codex1" not in workers:
            raise RelayError("workers 에 codex1 이 있어야 합니다")
        self.workers = workers
        if self.max_tasks_per_cycle < 1:
            raise RelayError("max_tasks_per_cycle 은 1 이상이어야 합니다")
        if self.cooldown_s < 0 or self.max_cooldown_s < self.cooldown_s:
            raise RelayError("cooldown_s ≤ max_cooldown_s 여야 합니다")
        if self.max_cycles < 0 or self.max_tasks < 0 or self.idle_stop_cycles < 0:
            raise RelayError("max_cycles · max_tasks · idle_stop_cycles 는 0 이상이어야 합니다")
        return self


def load_config(root: str | os.PathLike[str] | None = None) -> tuple[dict[str, Any], list[str]]:
    """``config/relay.json`` (+ ``.local.json``) 을 읽고 기본값과 합칩니다."""
    from woocheol import settings

    raw, warnings = settings.load_json(CONFIG_FILE, DEFAULT_CONFIG, root)
    merged = json.loads(json.dumps(DEFAULT_CONFIG))
    if isinstance(raw, Mapping):
        for key, value in raw.items():
            if key == "commands" and isinstance(value, Mapping):
                merged["commands"].update({str(k): value[k] for k in value})
            elif value is not None:
                merged[key] = value
    workers = merged.get("workers")
    if not isinstance(workers, list) or not workers:
        warnings.append("relay.json 의 workers 가 비어 있어 기본값(codex1·codex2)을 씁니다")
        merged["workers"] = list(DEFAULT_WORKERS)
    return merged, warnings


def config_from(raw: Mapping[str, Any], **overrides: Any) -> RelayConfig:
    """설정 딕셔너리 → ``RelayConfig`` (검증 포함)."""
    def number(key: str, default: float, *, kind: type = float) -> Any:
        value = raw.get(key, default)
        try:
            return kind(value)
        except (TypeError, ValueError):
            raise RelayError(f"{key} 는 숫자여야 합니다: {value!r}") from None

    commands = raw.get("commands") if isinstance(raw.get("commands"), Mapping) else {}
    config = RelayConfig(
        workers=[str(item) for item in (raw.get("workers") or DEFAULT_WORKERS)],
        max_tasks_per_cycle=number("max_tasks_per_cycle", 3, kind=int),
        cooldown_s=number("cooldown_s", 600),
        max_cooldown_s=number("max_cooldown_s", 21600),
        retry_backoff_s=number("retry_backoff_s", 60),
        lease_s=number("lease_s", 900),
        poll_s=number("poll_s", 30),
        task_timeout_s=number("task_timeout_s", 1800, kind=int),
        review=bool(raw.get("review", True)),
        idle_stop_cycles=number("idle_stop_cycles", 0, kind=int),
        max_cycles=number("max_cycles", 0, kind=int),
        max_tasks=number("max_tasks", 0, kind=int),
        commands={
            str(key): [str(part) for part in (value if isinstance(value, list) else shlex.split(str(value)))]
            for key, value in commands.items()
        },
        dry_run=bool(raw.get("dry_run", False)),
    )
    for key, value in overrides.items():
        if value is None:
            continue
        setattr(config, key, value)
    return config.validate()


# ---------------------------------------------------------------- 기본 실행기


def task_prompt(task: Mapping[str, Any]) -> str:
    """일감을 코덱스에게 주는 지시문으로 만듭니다 (개인정보는 넣지 않습니다)."""
    payload = task.get("payload") or {}
    lines = [
        "Jin 저장소 작업 사본에서 아래 한 가지만 한다. 저장소·카톡봇 폴더는 이 사본 안에서만 고친다.",
        f"[일 종류] {task.get('kind')}",
        f"[할 일] {task.get('title')}",
    ]
    for key, label in (
        ("case_folder", "사례 폴더"),
        ("instruction", "지시서"),
        ("draft_path", "원고"),
        ("target", "대상"),
        ("note", "메모"),
    ):
        if payload.get(key):
            lines.append(f"[{label}] {payload[key]}")
    lines.append("지킬 것: 실제 고객 이름·전화번호·동호수 금지, 공개 저장소 비밀값 금지, 병합·게시·결제는 하지 않는다.")
    lines.append("끝나면 무엇을 했고 무엇이 남았는지 두세 줄로 보고한다.")
    return "\n".join(lines)


def cli_runner(
    config: RelayConfig,
    *,
    cwd: str | os.PathLike[str] | None = None,
    env: Mapping[str, str] | None = None,
    timeout_s: int | None = None,
) -> Callable[[Mapping[str, Any], str], TaskOutcome]:
    """``codex exec`` · ``claude -p`` 를 부르는 기본 실행기."""
    workdir = Path(cwd) if cwd else REPO_ROOT

    def run(task: Mapping[str, Any], provider: str) -> TaskOutcome:
        template = config.commands.get(provider) or DEFAULT_CONFIG["commands"].get(provider)
        if not template:
            return TaskOutcome(ok=False, error=f"{provider} 실행 명령이 설정에 없습니다")
        prompt = task_prompt(task)
        argv = [prompt if part == "{prompt}" else str(part) for part in template]
        if not any(part == "{prompt}" for part in template):
            argv.append(prompt)
        resolved = shutil.which(argv[0])
        if resolved is None:
            return TaskOutcome(
                ok=False,
                error=f"{argv[0]} 를 찾을 수 없습니다 (PC 에 설치·로그인이 필요합니다)",
            )
        command = [resolved, *argv[1:]]
        if os.name == "nt" and Path(resolved).suffix.lower() in (".cmd", ".bat"):
            command = ["cmd", "/c", resolved, *argv[1:]]
        merged_env = dict(os.environ)
        merged_env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        merged_env.update({str(key): str(value) for key, value in (env or {}).items()})
        try:
            proc = subprocess.run(
                command,
                cwd=str(workdir),
                env=merged_env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=int(timeout_s or config.task_timeout_s),
            )
        except subprocess.TimeoutExpired:
            return TaskOutcome(ok=False, error=f"시간 초과 ({timeout_s or config.task_timeout_s}초)")
        except OSError as exc:
            return TaskOutcome(ok=False, error=f"실행하지 못했습니다: {exc}")
        output = (proc.stdout or "") + (proc.stderr or "")
        from woocheol import pipeline

        quota = pipeline.detect_quota(output)
        if quota:
            return TaskOutcome(ok=False, output=_clip(output), error=f"한도·사용량: {quota}", quota=True)
        if proc.returncode != 0:
            return TaskOutcome(
                ok=False, output=_clip(output), error=f"종료 코드 {proc.returncode}: {_last_line(output)}"
            )
        return TaskOutcome(ok=True, output=_clip(output))

    return run


def make_runners(config: RelayConfig, *args: Any, **kwargs: Any) -> dict[str, Callable]:
    """제공자별 실행기 묶음 (claude·codex1·codex2)."""
    return {provider: cli_runner(config, *args, **kwargs) for provider in ALL_PROVIDERS}


# ---------------------------------------------------------------- 기본 계획·검토


def default_planner(
    candidates: Sequence[Mapping[str, Any]], config: RelayConfig
) -> list[int]:
    """클로드 자리 — 지금 할 수 있는 일 중 앞에서 몇 개만 고릅니다."""
    limit = max(1, int(config.max_tasks_per_cycle))
    return [int(task["id"]) for task in candidates[:limit]]


def default_reviewer(
    task: Mapping[str, Any],
    outcome: TaskOutcome,
    *,
    rules: Mapping[str, Any] | None = None,
) -> ReviewResult:
    """클로드 자리 — 결과에서 개인정보·금지 문구를 다시 봅니다."""
    text = "\n".join(
        str(part)
        for part in (
            outcome.output,
            (task.get("payload") or {}).get("body"),
            (task.get("payload") or {}).get("title"),
        )
        if part
    )
    issues = case_generator.guard(text, rules) if text.strip() else []
    blocking = [issue for issue in issues if issue.severity == "block"]
    summary = "검토 통과"
    if blocking:
        summary = "막는 값 " + str(len(blocking)) + "건: " + ", ".join(
            f"{issue.label}({issue.match})" for issue in blocking[:3]
        )
    return ReviewResult(ok=not blocking, summary=summary, issues=[issue.as_dict() for issue in issues])


# ---------------------------------------------------------------- 엔진


class RelayEngine:
    """한 번 실행(또는 이어서 실행)이 실제로 도는 곳."""

    def __init__(
        self,
        config: RelayConfig,
        conn,
        *,
        runners: Mapping[str, Callable] | None = None,
        planner: Callable[[Sequence[Mapping[str, Any]], RelayConfig], list[int]] | None = None,
        reviewer: Callable[[Mapping[str, Any], TaskOutcome], ReviewResult] | None = None,
        rules: Mapping[str, Any] | None = None,
        clock: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
        say: Callable[[str], None] | None = None,
        stop: Callable[[], bool] | None = None,
        resume: bool = True,
    ) -> None:
        self.config = config.validate()
        self.conn = conn
        self.runners = dict(runners) if runners else make_runners(config)
        self.planner = planner or default_planner
        self.reviewer = reviewer
        self.rules = dict(rules) if rules is not None else case_generator.load_rules()[0]
        self.clock = clock or time.time
        self.sleep = sleep or time.sleep
        self.say = say or (lambda message: print(message, flush=True))
        self.stop = stop or (lambda: False)
        self.resume = resume
        self.relay_id: int | None = None
        self.state: dict[str, dict[str, Any]] = {
            provider: {"failures": 0, "quota_hits": 0, "cooldown_until": 0.0}
            for provider in self.config.workers
        }
        self.cycle = 0
        self.tasks_done = 0
        self.tasks_failed = 0
        self.approvals = 0
        self.done_this_run = 0
        self.cycles_this_run = 0
        self.status = "idle"
        self.last_error = ""

    # ------------------------------------------------------------ 공개 API

    def run(self) -> dict[str, Any]:
        """릴레이를 돌립니다. 끝나면 요약을 돌려줍니다."""
        started = self.clock()
        if not self.config.dry_run:
            self._open_run()
        try:
            self._loop()
        except KeyboardInterrupt:  # pragma: no cover - 사람이 멈춘 경우
            self.status = "stopped"
            self.last_error = "사용자가 멈췄습니다"
        except Exception as exc:  # noqa: BLE001 - 어떤 오류도 기록하고 끝냅니다
            self.status = "failed"
            self.last_error = f"{type(exc).__name__}: {exc}"
            self._alert("error", "릴레이가 멈췄습니다", self.last_error, "critical")
        finally:
            duration = round(self.clock() - started, 2)
            if self.relay_id and not self.config.dry_run:
                db.finish_relay_run(
                    self.conn,
                    self.relay_id,
                    self.status if self.status in db.RELAY_STATUSES else "completed",
                    error=self.last_error or None,
                    detail=self._detail(),
                )
        return self.summary(duration)

    def summary(self, duration: float | None = None) -> dict[str, Any]:
        return {
            "relay_id": self.relay_id,
            "status": self.status,
            "cycles": self.cycle,
            "tasks_done": self.tasks_done,
            "tasks_failed": self.tasks_failed,
            "approvals": self.approvals,
            "providers": self.provider_state(),
            "error": self.last_error or None,
            "dry_run": self.config.dry_run,
            "duration_s": duration,
        }

    def provider_state(self) -> dict[str, dict[str, Any]]:
        now = self.clock()
        state = {}
        for provider, item in self.state.items():
            remaining = max(0.0, float(item.get("cooldown_until") or 0.0) - now)
            state[provider] = {
                "failures": int(item.get("failures") or 0),
                "quota_hits": int(item.get("quota_hits") or 0),
                "cooling": remaining > 0,
                "cooldown_remaining_s": round(remaining, 1),
            }
        return state

    # ------------------------------------------------------------ 준비

    def _open_run(self) -> None:
        if self.resume:
            resumable = db.resumable_relay_run(self.conn)
            if resumable is not None:
                checkpoint = resumable.get("checkpoint") or {}
                self.relay_id = int(resumable["id"])
                db.heartbeat_relay(
                    self.conn, self.relay_id, status="running", stage="idle",
                    checkpoint={**checkpoint, "resumed_at": db.now_iso()},
                )
                self._restore(checkpoint)
                self.say(f"↻ 릴레이 #{self.relay_id} 이어서 (사이클 {self.cycle}부터)")
                return
        self.relay_id = db.start_relay_run(
            self.conn,
            cycle_key=db.now_iso()[:10],
            workers=self.config.workers,
            detail={"config": self._config_detail()},
        )
        self.say(f"▶ 24시간 릴레이 #{self.relay_id} · 작업자 {', '.join(self.config.workers)}")

    def _restore(self, checkpoint: Mapping[str, Any]) -> None:
        self.cycle = int(checkpoint.get("cycle") or 0)
        self.tasks_done = int(checkpoint.get("tasks_done") or 0)
        self.tasks_failed = int(checkpoint.get("tasks_failed") or 0)
        self.approvals = int(checkpoint.get("approvals") or 0)
        for provider, item in (checkpoint.get("providers") or {}).items():
            if provider in self.state and isinstance(item, Mapping):
                self.state[provider].update(
                    failures=int(item.get("failures") or 0),
                    quota_hits=int(item.get("quota_hits") or 0),
                    cooldown_until=float(item.get("cooldown_until") or 0.0),
                )

    def _config_detail(self) -> dict[str, Any]:
        return {
            "workers": list(self.config.workers),
            "max_cycles": self.config.max_cycles,
            "max_tasks": self.config.max_tasks,
            "cooldown_s": self.config.cooldown_s,
            "max_cooldown_s": self.config.max_cooldown_s,
            "dry_run": self.config.dry_run,
        }

    def _detail(self) -> dict[str, Any]:
        return {
            **self._config_detail(),
            "cycle": self.cycle,
            "tasks_done": self.tasks_done,
            "tasks_failed": self.tasks_failed,
            "approvals": self.approvals,
            "providers": self.provider_state(),
            "error": self.last_error or None,
        }

    def _checkpoint(self) -> dict[str, Any]:
        return {
            "cycle": self.cycle,
            "tasks_done": self.tasks_done,
            "tasks_failed": self.tasks_failed,
            "approvals": self.approvals,
            "providers": {key: dict(value) for key, value in self.state.items()},
            "at": db.now_iso(),
        }

    def _beat(self, stage: str, *, provider: str | None = None, status: str | None = None) -> None:
        if self.config.dry_run or not self.relay_id:
            return
        db.heartbeat_relay(
            self.conn,
            self.relay_id,
            stage=stage,
            status=status or ("running" if self.status in ("idle", "running") else self.status),
            provider=provider,
            checkpoint=self._checkpoint(),
            cycles_completed=self.cycle,
            tasks_done=self.tasks_done,
            tasks_failed=self.tasks_failed,
            error=self.last_error or None,
        )

    # ------------------------------------------------------------ 바퀴

    def _loop(self) -> None:
        self.status = "running"
        idle_cycles = 0
        while True:
            if self._should_stop():
                break
            if self.config.max_cycles and self.cycles_this_run >= self.config.max_cycles:
                break
            self.cycle += 1
            self.cycles_this_run += 1
            self.say(f"── 사이클 {self.cycle}")
            worked = self._cycle()
            self._beat("idle")
            if worked:
                idle_cycles = 0
                continue
            idle_cycles += 1
            if self.config.idle_stop_cycles and idle_cycles >= self.config.idle_stop_cycles:
                self.say("  할 일이 없어 멈춥니다 (idle_stop_cycles)")
                break
            if self.config.max_cycles and self.cycles_this_run >= self.config.max_cycles:
                break
            if self._should_stop():
                break
            wait = self._wait_for_next()
            if wait is None:
                self.status = "cooldown"
                self.last_error = "모든 작업자가 한도로 쉽니다. 다음 실행에서 이어집니다."
                self.say("⏸ " + self.last_error)
                return
            if wait > 0:
                if wait > self.config.max_cooldown_s:
                    self.status = "cooldown"
                    self.last_error = (
                        f"한도 풀림까지 {int(wait)}초 남아 오늘은 쉽니다 (다음 실행에서 이어짐)"
                    )
                    self.say("⏸ " + self.last_error)
                    return
                self.status = "cooldown"
                self._beat("cooldown", status="cooldown")
                self.say(f"  ⏳ {int(wait)}초 쉬었다 다시 시작합니다")
                self.sleep(wait)
                self.status = "running"

        if self.status == "running":
            if self._pick_provider() is None:
                self.status = "cooldown"
                self.last_error = "모든 작업자가 한도로 쉽니다. 다음 실행에서 이어집니다."
            else:
                self.status = "completed"
        self.say(
            f"✔ 릴레이 끝 · 사이클 {self.cycle} · 완료 {self.tasks_done} · 실패 {self.tasks_failed}"
            + (f" · {self.status}" if self.status == "cooldown" else "")
        )

    def _should_stop(self) -> bool:
        if self.stop():
            self.status = "stopped"
            self.say("  ■ 멈춤 요청을 받았습니다")
            return True
        if self.config.max_tasks and self.done_this_run >= self.config.max_tasks:
            return True
        return False

    def _cycle(self) -> bool:
        """한 바퀴. 일을 했으면 True."""
        candidates = db.list_tasks(self.conn, status="queued", limit=200)
        ready = [task for task in candidates if _is_due(task.get("not_before"))]
        if not ready:
            return False
        self._beat("plan")
        chosen = list(self.planner(ready, self.config) or [])
        if not chosen:
            return False
        worked = False
        for task_id in chosen[: self.config.max_tasks_per_cycle]:
            if self._should_stop():
                return worked
            task = self._claim(task_id)
            if task is None:
                continue
            worked = self._run_task(task) or worked
        return worked

    def _claim(self, task_id: int) -> dict[str, Any] | None:
        self._beat("dispatch")
        return db.claim_task(
            self.conn,
            worker=self.config.workers[0],
            lease_s=self.config.lease_s,
            only_ids=[int(task_id)],
            now=self.clock(),
        )

    def _run_task(self, task: Mapping[str, Any]) -> bool:
        provider = self._pick_provider()
        if provider is None:
            # 둘 다 쉽니다 — 이 일은 잠시 뒤 다시 잡히게 돌려놓습니다.
            db.fail_task(
                self.conn, int(task["id"]), "모든 작업자가 한도로 쉽니다",
                retry_backoff_s=self._next_cooldown_wait(), now=self.clock(),
            )
            return False
        work_queue.assign_worker(self.conn, int(task["id"]), provider)

        if self.config.dry_run:
            self.say(f"  · [미리보기] {task.get('kind')} · {task.get('title')} → {provider}")
            self.tasks_done += 1
            self.done_this_run += 1
            work_queue.complete(self.conn, task, {"dry_run": True, "provider": provider})
            return True

        self.say(f"  ▶ {task.get('kind')} · {task.get('title')} → {provider}")
        self._beat("execute", provider=provider)
        outcome = self._execute(task, provider)

        if outcome.quota:
            self._handle_quota(provider, task, outcome)
            # 다른 작업자가 있으면 곧바로 그쪽으로 넘깁니다 (한도는 일의 흠이 아니므로 시도 횟수는 되돌립니다).
            other = self._pick_provider()
            if other is not None:
                self.say(f"  ↪ {provider} 한도 → {other} 로 넘깁니다")
                if db.requeue_task(self.conn, int(task["id"]), reset_attempts=True):
                    retried = self._claim(int(task["id"]))
                    if retried is not None:
                        return self._run_task(retried)
            db.requeue_task(self.conn, int(task["id"]), reset_attempts=True)
            db.fail_task(
                self.conn, int(task["id"]), outcome.error or "한도",
                retry_backoff_s=self._next_cooldown_wait(), now=self.clock(),
            )
            return False

        if not outcome.ok:
            self.tasks_failed += 1
            self.last_error = outcome.error or "실행 실패"
            db.fail_task(
                self.conn, int(task["id"]), self.last_error,
                retry_backoff_s=self.config.retry_backoff_s, now=self.clock(),
            )
            self._beat("execute", provider=provider)
            self.say(f"  ✘ {self.last_error[:140]}")
            return True

        review = self._review(task, outcome)
        self._beat("review", provider=provider)
        if not review.ok:
            self.tasks_failed += 1
            self.last_error = "검토에서 걸림: " + review.summary
            db.fail_task(
                self.conn, int(task["id"]), self.last_error,
                retry_backoff_s=self.config.retry_backoff_s, now=self.clock(),
            )
            self.say(f"  ⚠ {self.last_error}")
            return True

        self._beat("stage", provider=provider)
        approval = self._stage(task, outcome, review)
        work_queue.complete(
            self.conn,
            task,
            {
                "provider": provider,
                "review": review.as_dict(),
                "approval_id": (approval or {}).get("id"),
                "output": _clip(outcome.output, 800),
            },
        )
        self.tasks_done += 1
        self.done_this_run += 1
        self.last_error = ""
        if approval is not None:
            self.approvals += 1
            self.say(f"  ✔ 승인 큐에 올렸습니다 · {approval.get('title')}")
        else:
            self.say("  ✔ 완료")
        self._beat("idle", provider=provider)
        return True

    def _execute(self, task: Mapping[str, Any], provider: str) -> TaskOutcome:
        runner = self.runners.get(provider)
        if runner is None:
            return TaskOutcome(ok=False, error=f"{provider} 실행기가 없습니다")
        try:
            return TaskOutcome.from_any(runner(dict(task), provider))
        except Exception as exc:  # noqa: BLE001 - 실행기 오류도 실패로 기록
            return TaskOutcome(ok=False, error=f"{type(exc).__name__}: {exc}")

    def _review(self, task: Mapping[str, Any], outcome: TaskOutcome) -> ReviewResult:
        if not self.config.review:
            return ReviewResult(ok=True, summary="검토 끔")
        if self.reviewer is not None:
            try:
                return self.reviewer(task, outcome)
            except Exception as exc:  # noqa: BLE001
                return ReviewResult(ok=False, summary=f"검토 오류: {exc}")
        return default_reviewer(task, outcome, rules=self.rules)

    def _stage(
        self, task: Mapping[str, Any], outcome: TaskOutcome, review: ReviewResult
    ) -> dict[str, Any] | None:
        """승인이 필요한 일이면 승인 큐로. 아니면 None."""
        if not work_queue.needs_approval(str(task.get("kind"))):
            return None
        payload = {
            **(outcome.result or {}),
            "review": review.summary,
            "output": _clip(outcome.output, 1500),
        }
        item = approval_queue.request_for_task(
            self.conn, task, summary=review.summary, payload=payload, run_id=self.relay_id
        )
        self._beat("stage")
        return item

    # ------------------------------------------------------------ 한도·쿨다운

    def _pick_provider(self) -> str | None:
        now = self.clock()
        for provider in self.config.workers:
            state = self.state.get(provider) or {}
            if float(state.get("cooldown_until") or 0.0) <= now:
                return provider
        return None

    def _handle_quota(self, provider: str, task: Mapping[str, Any], outcome: TaskOutcome) -> None:
        state = self.state.setdefault(provider, {"failures": 0, "quota_hits": 0, "cooldown_until": 0.0})
        state["quota_hits"] = int(state.get("quota_hits") or 0) + 1
        state["failures"] = int(state.get("failures") or 0) + 1
        delay = min(
            self.config.max_cooldown_s,
            self.config.cooldown_s * (2 ** max(0, int(state["quota_hits"]) - 1)),
        )
        state["cooldown_until"] = self.clock() + delay
        self.last_error = outcome.error or f"{provider} 한도"
        self._alert(
            "quota",
            f"{provider} 한도 감지 · {int(delay)}초 쉼",
            _clip(outcome.error or outcome.output, 500),
            "warning",
            provider=provider,
        )
        self._beat("cooldown", provider=provider, status="cooldown")
        self.say(f"  ⏸ {provider} 한도 · {int(delay)}초 쉼")

    def _next_cooldown_wait(self) -> float:
        now = self.clock()
        waits = [
            max(0.0, float((self.state.get(provider) or {}).get("cooldown_until") or 0.0) - now)
            for provider in self.config.workers
        ]
        return max(1.0, min(waits) if waits else self.config.cooldown_s)

    def _wait_for_next(self) -> float | None:
        """다음에 일할 수 있는 시간(초). 아무도 못 하면 None."""
        now = self.clock()
        pending = db.list_tasks(self.conn, status="queued", limit=1)
        if not pending:
            # 할 일이 없다 — 잠깐 쉬었다 다시 본다(새 일이 들어올 수 있으므로).
            return self.config.poll_s
        waits = [
            max(0.0, float((self.state.get(provider) or {}).get("cooldown_until") or 0.0) - now)
            for provider in self.config.workers
        ]
        if not waits:
            return None
        if min(waits) <= 0:
            return 0.0
        return min(waits)

    def _alert(self, kind: str, title: str, message: str, severity: str, *, provider: str | None = None) -> None:
        if self.config.dry_run:
            return
        db.add_alert(
            self.conn,
            kind=kind,
            title=title,
            message=message,
            severity=severity,
            source=f"relay:{provider or ','.join(self.config.workers)}",
            run_id=self.relay_id,
        )


# ---------------------------------------------------------------- 바깥 도우미


def status(conn) -> dict[str, Any]:
    """대시보드용 — 마지막 릴레이, 큐, 승인 대기, 끊긴 실행."""
    latest = db.latest_relay_run(conn)
    queue = work_queue.summary(conn)
    approvals = approval_queue.summary(conn)
    return {
        "relay": latest,
        "queue": queue,
        "approvals": {"pending": approvals.get("pending", 0), "high_risk": approvals.get("high_risk", 0)},
        "resumable": db.resumable_relay_run(conn),
        "now": db.now_iso(),
    }


def recover(conn, *, stale_minutes: float = 10.0) -> dict[str, Any]:
    """PC 가 꺼졌다 켜졌을 때 — 끊긴 릴레이 표시 + 임대 만료 일감 되돌리기."""
    interrupted = db.mark_relay_interrupted(conn, minutes=stale_minutes)
    requeued = db.expire_leases(conn)
    return {"ok": True, "interrupted": interrupted, "requeued": requeued, "at": db.now_iso()}


def enqueue_from_approval(conn, item: Mapping[str, Any]) -> dict[str, Any] | None:
    """대표가 승인한 항목을 다시 할 일로 바꿉니다 (병합·게시·청구 실행용)."""
    kind = str(item.get("kind") or "")
    mapping = {"publish": "publish", "merge": "merge", "billing": "billing_send", "deploy": "merge"}
    task_kind = mapping.get(kind)
    if not task_kind:
        return None
    payload = dict(item.get("payload") or {})
    payload["approval_id"] = item.get("id")
    payload["approved"] = True
    return work_queue.add(
        conn,
        kind=task_kind,
        title=f"[승인됨] {item.get('title')}",
        subject=f"approved-{item.get('id')}-{item.get('item_key')}",
        payload=payload,
        priority=7,
        source="approval",
    )


def _is_due(not_before: str | None) -> bool:
    if not not_before:
        return True
    try:
        return datetime.fromisoformat(str(not_before)).timestamp() <= datetime.now().timestamp()
    except ValueError:
        return True


def _clip(text: Any, limit: int = MAX_CAPTURE) -> str:
    value = "" if text is None else str(text)
    return value if len(value) <= limit else value[:limit] + "…"


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1][:200] if lines else ""


def default_stop_file(root: str | os.PathLike[str] | None = None) -> Path:
    base = Path(root) if root else REPO_ROOT
    return base / "data" / "relay.stop"


def stop_file_checker(path: str | os.PathLike[str]) -> Callable[[], bool]:
    target = Path(path)

    def check() -> bool:
        return target.exists()

    return check


def request_stop(path: str | os.PathLike[str]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(datetime.now().astimezone().isoformat(timespec="seconds"), encoding="utf-8")
    return target


def clear_stop(path: str | os.PathLike[str]) -> bool:
    target = Path(path)
    if target.exists():
        target.unlink()
        return True
    return False


# ---------------------------------------------------------------- 파이프라인 단계


def recover_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 끊긴 릴레이·임대 정리."""
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        result = recover(conn, stale_minutes=float(params.get("stale_minutes") or 10))
    finally:
        conn.close()
    return {"ok": True, **result}


def run_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 3AI 릴레이 한 번."""
    raw, warnings = load_config(given.get("workdir"))
    config = config_from(
        raw,
        max_cycles=int(params.get("max_cycles") or 0),
        max_tasks=int(params.get("max_tasks") or 0),
        max_tasks_per_cycle=int(params.get("max_tasks_per_cycle") or 3),
        poll_s=float(params.get("poll_s") or 30),
        dry_run=bool(params.get("dry_run")),
        review=not bool(params.get("no_review")),
        idle_stop_cycles=int(params.get("idle_stop_cycles") or 0),
    )
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        engine = RelayEngine(config, conn)
        summary = engine.run()
    finally:
        conn.close()
    return {
        "ok": summary["status"] in ("completed", "stopped", "cooldown"),
        "status": summary["status"],
        "cycles": summary["cycles"],
        "tasks_done": summary["tasks_done"],
        "tasks_failed": summary["tasks_failed"],
        "approvals": summary["approvals"],
        "error": summary["error"],
        "warnings": warnings,
    }


def status_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 운영 상태를 ``data/relay_status.json`` 에 남깁니다."""
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        info = status(conn)
    finally:
        conn.close()
    out = Path(str(params.get("out") or "data/relay_status.json"))
    if not out.is_absolute():
        out = Path(str(given.get("workdir") or ".")) / out
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(info, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    except OSError:
        pass
    latest = info.get("relay") or {}
    return {
        "ok": True,
        "relay_status": latest.get("status"),
        "queued": (info.get("queue") or {}).get("due"),
        "approvals_pending": (info.get("approvals") or {}).get("pending"),
        "report": str(out),
    }
