"""GitHub PR · CI 감시 — 열린 PR 과 실패한 워크플로를 알림으로 남깁니다.

``gh`` CLI 로 저장소를 조회합니다. 저장소 목록은 ``config/repos.json`` 에 적고
(코드에 저장소 이름을 박지 않습니다), 조회 결과는 ``alerts`` 표에 쌓입니다.
같은 PR·실행은 이미 열린 알림이 있으면 다시 넣지 않습니다.

``config/repos.json``::

    {
      "repos": ["owner/name"],
      "limit": 10,
      "auto_review": false,
      "review_pipeline": "code-review-and-fix.json",
      "usage_pct_cap": 70
    }

``auto_review`` 가 참이고 오늘 사용량이 상한 미만이면, 새 PR·실패 실행이 있을 때
``pipelines/code-review-and-fix.json`` 을 백그라운드로 한 번 띄웁니다 (기본 꺼짐).

    from woocheol import github_sync
    github_sync.check(conn, github_sync.load_config()[0])

종료 코드(CLI): 0 성공 · 1 일부 저장소 조회 실패 · 2 설정 오류
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from woocheol import db, settings

REPO_ROOT = Path(__file__).resolve().parents[1]
REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
FAILED_CONCLUSIONS = ("failure", "timed_out", "startup_failure", "cancelled")
DEFAULT_LIMIT = 10
DEFAULT_TIMEOUT_S = 60


@dataclass
class GhResult:
    code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.code == 0

    def json(self) -> Any:
        try:
            return json.loads(self.stdout or "null")
        except ValueError:
            return None


def load_config(
    path: str | os.PathLike[str] | None = None, root: str | os.PathLike[str] | None = None
) -> tuple[dict[str, Any], list[str]]:
    """저장소 감시 설정을 읽고 검사합니다."""
    warnings: list[str] = []
    if path:
        candidate = Path(path).expanduser()
        try:
            raw = json.loads(candidate.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"저장소 설정을 읽지 못했습니다: {candidate} ({exc})") from None
    else:
        raw, warnings = settings.load_json(
            settings.REPOS_FILE,
            {"repos": [], "limit": DEFAULT_LIMIT, "auto_review": False,
             "review_pipeline": "code-review-and-fix.json", "usage_pct_cap": 70},
            root,
        )
    if not isinstance(raw, Mapping):
        raise ValueError("저장소 설정의 최상위가 객체가 아닙니다")

    repos: list[str] = []
    for item in raw.get("repos") or []:
        name = str(item).strip()
        if not name:
            continue
        if not REPO_PATTERN.match(name):
            warnings.append(f"저장소 이름 형식이 아닙니다 (owner/name): {name}")
            continue
        if name not in repos:
            repos.append(name)
    try:
        limit = max(1, min(50, int(raw.get("limit") or DEFAULT_LIMIT)))
    except (TypeError, ValueError):
        limit = DEFAULT_LIMIT
    try:
        cap = float(raw.get("usage_pct_cap") or 70)
    except (TypeError, ValueError):
        cap = 70.0
    return (
        {
            "repos": repos,
            "limit": limit,
            "auto_review": bool(raw.get("auto_review")),
            "review_pipeline": str(raw.get("review_pipeline") or "code-review-and-fix.json"),
            "usage_pct_cap": max(1.0, min(100.0, cap)),
            "source": str(path) if path else str(settings.config_dir(root) / f"{settings.REPOS_FILE}.json"),
            "warnings": warnings,
        },
        warnings,
    )


# ---------------------------------------------------------------- gh


def run_gh(args: Sequence[str], timeout: int = DEFAULT_TIMEOUT_S) -> GhResult:
    """``gh`` 를 실행합니다. 없으면 종료 코드 127 로 알려 줍니다."""
    if shutil.which("gh") is None:
        return GhResult(127, "", "gh CLI 를 찾지 못했습니다 (GitHub CLI 설치 필요)")
    try:
        proc = subprocess.run(
            ["gh", *[str(part) for part in args]],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return GhResult(int(proc.returncode), proc.stdout or "", proc.stderr or "")
    except (OSError, subprocess.SubprocessError) as exc:
        return GhResult(1, "", f"{type(exc).__name__}: {exc}")


def list_open_prs(
    repo: str, *, limit: int = DEFAULT_LIMIT, gh: Callable[..., GhResult] = run_gh
) -> tuple[list[dict[str, Any]], str | None]:
    """열린 PR 목록과 실패 사유(있으면)."""
    result = gh(
        [
            "pr", "list", "-R", repo, "--state", "open", "--limit", str(limit),
            "--json", "number,title,url,isDraft,reviewDecision,updatedAt,headRefName,author",
        ]
    )
    if not result.ok:
        return [], _error_text(result)
    payload = result.json()
    if not isinstance(payload, list):
        return [], "PR 목록을 JSON 으로 읽지 못했습니다"
    return [item for item in payload if isinstance(item, Mapping)], None


def list_failed_runs(
    repo: str, *, limit: int = DEFAULT_LIMIT, gh: Callable[..., GhResult] = run_gh
) -> tuple[list[dict[str, Any]], str | None]:
    """최근 워크플로 실행 중 실패한 것만."""
    result = gh(
        [
            "run", "list", "-R", repo, "--limit", str(max(limit, 10)),
            "--json", "databaseId,workflowName,status,conclusion,headBranch,createdAt,url,displayTitle",
        ]
    )
    if not result.ok:
        return [], _error_text(result)
    payload = result.json()
    if not isinstance(payload, list):
        return [], "워크플로 목록을 JSON 으로 읽지 못했습니다"
    failed = [
        item
        for item in payload
        if isinstance(item, Mapping) and str(item.get("conclusion") or "") in FAILED_CONCLUSIONS
    ]
    return failed[:limit], None


def _error_text(result: GhResult) -> str:
    text = (result.stderr or result.stdout or "").strip()
    return (text.splitlines()[0] if text else f"gh 종료 코드 {result.code}")[:300]


# ---------------------------------------------------------------- alerts


def _open_alert_sources(conn) -> set[str]:
    return {
        str(row["source"])
        for row in conn.execute("SELECT source FROM alerts WHERE status = 'open' AND source IS NOT NULL")
    }


def _record(conn, *, see: set[str], source: str, kind: str, severity: str, title: str, message: str) -> bool:
    """같은 원본(``source``)의 열린 알림이 있으면 건너뜁니다. 새로 넣었으면 True."""
    if source in see:
        return False
    db.add_alert(conn, kind, title, message=message, severity=severity, source=source)
    see.add(source)
    return True


def check(
    conn,
    config: Mapping[str, Any],
    *,
    gh: Callable[..., GhResult] = run_gh,
    spawner: Callable[[str, Path], int] | None = None,
    db_path: str | os.PathLike[str] | None = None,
    usage_pct: float | None = None,
) -> dict[str, Any]:
    """저장소마다 PR·CI 를 확인하고 알림을 남깁니다."""
    repos = list(config.get("repos") or [])
    target_db = Path(db_path).expanduser() if db_path else Path(db.default_db_path())
    run_id = db.start_run(
        conn,
        kind="check",
        mode="github",
        detail={"repos": repos, "source": config.get("source")},
    )
    if not repos:
        db.finish_run(conn, run_id, "completed", exit_code=0, detail={"repos": 0, "note": "저장소 없음"})
        return {
            "ok": True,
            "run_id": run_id,
            "repos": [],
            "checked": 0,
            "note": "config/repos.json 에 감시할 저장소가 없습니다",
            "prs": [],
            "failed_runs": [],
            "created": 0,
            "skipped": 0,
            "errors": [],
            "warnings": list(config.get("warnings") or []),
        }

    see = _open_alert_sources(conn)
    prs: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    created = 0
    skipped = 0
    limit = int(config.get("limit") or DEFAULT_LIMIT)

    for repo in repos:
        pr_items, pr_error = list_open_prs(repo, limit=limit, gh=gh)
        if pr_error:
            errors.append({"repo": repo, "where": "pr", "error": pr_error})
        for item in pr_items:
            number = item.get("number")
            record = {
                "repo": repo,
                "number": number,
                "title": item.get("title") or "",
                "url": item.get("url") or "",
                "draft": bool(item.get("isDraft")),
                "review": item.get("reviewDecision") or "",
                "branch": item.get("headRefName") or "",
                "updated_at": item.get("updatedAt") or "",
            }
            prs.append(record)
            source = f"github:{repo}:pr:{number}"
            message = f"{record['title']} · {record['url']}"
            if _record(
                conn, see=see, source=source, kind="info",
                severity="info" if record["draft"] else "warning",
                title=f"PR #{number} {'초안' if record['draft'] else '검토 대기'} · {repo}",
                message=message,
            ):
                created += 1
            else:
                skipped += 1

        run_items, run_error = list_failed_runs(repo, limit=limit, gh=gh)
        if run_error:
            errors.append({"repo": repo, "where": "runs", "error": run_error})
        for item in run_items:
            run_key = item.get("databaseId")
            record = {
                "repo": repo,
                "id": run_key,
                "workflow": item.get("workflowName") or "",
                "conclusion": item.get("conclusion") or "",
                "branch": item.get("headBranch") or "",
                "url": item.get("url") or "",
                "created_at": item.get("createdAt") or "",
            }
            failed.append(record)
            source = f"github:{repo}:run:{run_key}"
            if _record(
                conn, see=see, source=source, kind="error", severity="critical",
                title=f"CI 실패 · {record['workflow'] or '워크플로'} · {repo}",
                message=f"{record['branch']} · {record['conclusion']} · {record['url']}",
            ):
                created += 1
            else:
                skipped += 1

    review: dict[str, Any] | None = None
    if config.get("auto_review"):
        review = _maybe_review(
            conn, config, target_db, spawner=spawner, usage_pct=usage_pct,
            has_findings=bool(prs or failed),
        )

    status = "completed" if not errors else "failed"
    summary = {
        "ok": not errors,
        "run_id": run_id,
        "repos": repos,
        "checked": len(repos),
        "prs": prs,
        "failed_runs": failed,
        "created": created,
        "skipped": skipped,
        "errors": errors,
        "review": review,
        "warnings": list(config.get("warnings") or []),
    }
    db.finish_run(
        conn,
        run_id,
        status,
        exit_code=0 if not errors else 1,
        error="; ".join(f"{item['repo']} {item['where']}: {item['error']}" for item in errors) or None,
        detail={"prs": len(prs), "failed_runs": len(failed), "created": created, "skipped": skipped},
    )
    return summary


def _maybe_review(
    conn,
    config: Mapping[str, Any],
    db_path: Path,
    *,
    spawner: Callable[[str, Path], int] | None,
    usage_pct: float | None,
    has_findings: bool,
) -> dict[str, Any]:
    """사용량 상한 안이면 검토 파이프라인을 한 번 띄웁니다."""
    if not has_findings:
        return {"started": False, "reason": "새 PR·실패 실행 없음"}
    if usage_pct is None:
        budget = settings.load_budget()
        usage_pct = db.usage_today(conn, budget=budget["usage_budget_daily"]) ["pct"] or 0.0
    cap = float(config.get("usage_pct_cap") or 70)
    if float(usage_pct) >= cap:
        db.add_alert(
            conn,
            "quota",
            f"자동 검토를 건너뜀 · 오늘 사용량 {usage_pct:g}% (상한 {cap:g}%)",
            message="내일 다시 확인하거나 예산을 올리세요",
            severity="warning",
            source="github:auto_review",
        )
        return {"started": False, "reason": f"사용량 {usage_pct:g}% ≥ 상한 {cap:g}%", "usage_pct": usage_pct}

    pipeline_name = str(config.get("review_pipeline") or "code-review-and-fix.json")
    path = REPO_ROOT / "pipelines" / Path(pipeline_name).name
    if not path.is_file():
        return {"started": False, "reason": f"파이프라인 파일이 없습니다: {pipeline_name}"}
    launcher = spawner or _spawn_pipeline
    try:
        pid = launcher(path.name, db_path)
    except OSError as exc:
        return {"started": False, "reason": f"실행 실패: {exc}"}
    db.add_alert(
        conn,
        "info",
        f"코드 검토 파이프라인 시작 · {path.name}",
        message=f"PID {pid} · 사용량 {usage_pct:g}%",
        severity="info",
        source="github:auto_review",
    )
    return {"started": True, "pid": pid, "pipeline": path.name, "usage_pct": usage_pct}


def _spawn_pipeline(pipeline_name: str, db_path: Path) -> int:
    from datetime import datetime

    log_dir = Path(db_path).parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"github-check-{datetime.now():%Y%m%d-%H%M%S}.log"
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with log_file.open("ab") as handle:
        proc = subprocess.Popen(
            [
                sys.executable,
                str(REPO_ROOT / "scripts" / "run_pipeline.py"),
                "run",
                str(REPO_ROOT / "pipelines" / pipeline_name),
                "--db",
                str(db_path),
            ],
            cwd=str(REPO_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            **kwargs,
        )
    return int(proc.pid)


# ---------------------------------------------------------------- pipeline step


def watch_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """``pipelines/github-pr-watch.json`` 의 python 단계에서 부르는 함수.

    판정 단계가 읽을 수 있도록 ``data/github_report.json`` 형태로도 남깁니다.
    """
    config_path = params.get("config")
    root = given.get("workdir")
    config, warnings = load_config(config_path, root)
    db_path = given.get("db_path")
    conn = db.connect(db_path)
    try:
        summary = check(conn, config, db_path=db_path)
    finally:
        conn.close()

    issues = [
        {"code": "github_error", "severity": "high", "message": f"{item['repo']} {item['where']}: {item['error']}"}
        for item in summary.get("errors") or []
    ]
    report = {
        "ok": summary["ok"],
        "issues": issues,
        "summary": {
            "repos": summary["repos"],
            "prs": len(summary["prs"]),
            "failed_runs": len(summary["failed_runs"]),
            "created": summary["created"],
            "skipped": summary["skipped"],
        },
        "prs": summary["prs"],
        "failed_runs": summary["failed_runs"],
    }
    out = Path(str(params.get("out") or "data/github_report.json"))
    if not out.is_absolute():
        out = Path(str(root or ".")) / out
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report["report"] = str(out)
    except OSError as exc:
        warnings.append(f"보고서를 쓰지 못했습니다: {exc}")

    return {
        "ok": summary["ok"],
        "exit_code": 0 if summary["ok"] else 1,
        "output": (
            f"저장소 {summary['checked']}개 · PR {len(summary['prs'])}건 · "
            f"실패 CI {len(summary['failed_runs'])}건 · 새 알림 {summary['created']}건"
        ),
        "checkpoint": {
            "repos": summary["repos"],
            "created": summary["created"],
            "skipped": summary["skipped"],
            "errors": summary["errors"],
            "warnings": warnings,
            "report": report.get("report"),
        },
    }
