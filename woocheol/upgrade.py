"""안전한 자기 업그레이드 — 백업 → ``git pull --ff-only`` → 검사 → 실패 시 되돌리기.

순서::

    1) DB 백업 (+ config/*.json 사본)
    2) git pull --ff-only     (지금 커밋을 기억해 둠)
    3) DB 스키마 열기 (v1·v2 는 v3 로 자동 이전)
    4) python scripts/verify_vendor.py
    5) python -m unittest discover -s tests

4~5 가 실패하면 **아무것도 더 하지 않고** 되돌리는 명령을 출력합니다.
``auto_rollback=True`` 면 ``git reset --hard <이전 커밋>`` 과 DB 복원까지 직접 합니다.

    python scripts/upgrade_jin.py --dry-run
    python scripts/upgrade_jin.py
    python scripts/upgrade_jin.py --auto-rollback
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from woocheol import backup, db, settings

DEFAULT_TIMEOUT_S = 1800


@dataclass
class CommandResult:
    code: int
    stdout: str = ""
    stderr: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "stdout": self.stdout[-4000:], "stderr": self.stderr[-4000:]}


def run_command(argv: Sequence[str], cwd: str | os.PathLike[str], timeout: int = DEFAULT_TIMEOUT_S) -> CommandResult:
    """명령 한 줄. 환경 변수는 UTF-8 로 고정합니다."""
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", GIT_TERMINAL_PROMPT="0")
    try:
        proc = subprocess.run(
            [str(part) for part in argv],
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
        return CommandResult(int(proc.returncode), proc.stdout or "", proc.stderr or "")
    except subprocess.TimeoutExpired:
        return CommandResult(124, "", f"시간 초과 ({timeout}초)")
    except OSError as exc:
        return CommandResult(127, "", f"{type(exc).__name__}: {exc}")


@dataclass
class Step:
    name: str
    status: str  # ok · failed · skipped
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status, "detail": self.detail, "data": self.data}


def upgrade(
    repo_root: str | os.PathLike[str] | None = None,
    *,
    db_path: str | os.PathLike[str] | None = None,
    backup_dir: str | os.PathLike[str] | None = None,
    config_dir: str | os.PathLike[str] | None = None,
    keep: int = backup.DEFAULT_KEEP,
    skip_pull: bool = False,
    skip_tests: bool = False,
    auto_rollback: bool = False,
    dry_run: bool = False,
    python: str | None = None,
    runner: Callable[..., CommandResult] = run_command,
    echo: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """업그레이드를 한 번 수행하고 결과를 돌려줍니다 (실패해도 예외를 내지 않음)."""
    say = echo or (lambda message: None)
    root = Path(repo_root).expanduser().resolve() if repo_root else _repo_root()
    exe = python or sys.executable
    target_db = Path(db_path).expanduser() if db_path else root / "data" / "loop_runs.db"
    target_config = Path(config_dir).expanduser() if config_dir else settings.config_dir(root)
    steps: list[Step] = []
    result: dict[str, Any] = {
        "ok": False,
        "dry_run": bool(dry_run),
        "repo": str(root),
        "db": str(target_db),
        "steps": steps,
        "old_sha": None,
        "new_sha": None,
        "backup": None,
        "config_backup": None,
        "changed_files": [],
        "rollback": [],
        "error": None,
    }

    def add(name: str, status: str, detail: str = "", data: Mapping[str, Any] | None = None) -> Step:
        step = Step(name, status, detail, dict(data or {}))
        steps.append(step)
        say(f"[{status}] {name}{' — ' + detail if detail else ''}")
        return step

    # 1. 저장소 확인
    inside = runner(["git", "rev-parse", "--show-toplevel"], cwd=root)
    if inside.code != 0:
        add("저장소 확인", "failed", _first(inside.stderr) or "git 저장소가 아닙니다")
        result["error"] = "git 저장소가 아닙니다"
        return result
    add("저장소 확인", "ok", str(inside.stdout).strip())

    # 2. 현재 커밋
    head = runner(["git", "rev-parse", "HEAD"], cwd=root)
    old_sha = str(head.stdout).strip() if head.code == 0 else ""
    result["old_sha"] = old_sha or None
    if head.code != 0:
        add("현재 커밋", "failed", _first(head.stderr))
        result["error"] = "현재 커밋을 읽지 못했습니다"
        return result
    add("현재 커밋", "ok", old_sha[:12])

    dirty = runner(["git", "status", "--porcelain"], cwd=root)
    dirty_lines = [line for line in (dirty.stdout or "").splitlines() if line.strip()]
    if dirty_lines:
        add(
            "변경 사항 확인",
            "ok",
            f"커밋하지 않은 변경 {len(dirty_lines)}개 — pull 이 실패할 수 있습니다",
            {"dirty": dirty_lines[:20]},
        )
    else:
        add("변경 사항 확인", "ok", "깨끗함")

    if dry_run:
        add("백업", "skipped", "미리보기 — 실제로 만들지 않음")
        add("코드 받기", "skipped", "미리보기")
        result["ok"] = True
        result["rollback"] = _rollback_hint(root, None, old_sha)
        return result

    # 3. DB 백업
    backup_result = backup.backup_database(target_db, backup_dir, keep=keep, label="pre-upgrade", source="upgrade")
    result["backup"] = backup_result
    if not backup_result.get("ok"):
        add("DB 백업", "failed", str(backup_result.get("error") or "알 수 없는 오류"))
        result["error"] = "DB 백업 실패 — 업그레이드를 시작하지 않았습니다"
        return result
    add("DB 백업", "ok", f"{backup_result['path']} ({_size(backup_result.get('bytes'))})")

    # 4. config 사본
    config_result = backup.config_snapshot(target_config, backup_dir, keep=keep, db_path=target_db)
    result["config_backup"] = config_result
    add(
        "설정 사본",
        "ok" if config_result.get("ok") else "skipped",
        config_result.get("path") or config_result.get("skipped") or "복사하지 못했습니다",
    )

    # 5. pull
    if skip_pull:
        add("코드 받기", "skipped", "--no-pull")
        result["new_sha"] = old_sha
    else:
        pull = runner(["git", "pull", "--ff-only"], cwd=root)
        if pull.code != 0:
            add("코드 받기", "failed", _first(pull.stderr) or _first(pull.stdout) or f"종료 코드 {pull.code}")
            result["error"] = "git pull 실패 — 코드는 그대로입니다"
            result["rollback"] = _rollback_hint(root, backup_result.get("path"), old_sha)
            return result
        add("코드 받기", "ok", _first(pull.stdout) or "이미 최신")
        new = runner(["git", "rev-parse", "HEAD"], cwd=root)
        new_sha = str(new.stdout).strip() if new.code == 0 else old_sha
        result["new_sha"] = new_sha
        if new_sha and old_sha and new_sha != old_sha:
            diff = runner(["git", "diff", "--name-only", old_sha, new_sha], cwd=root)
            result["changed_files"] = [
                line for line in (diff.stdout or "").splitlines() if line.strip()
            ][:200]
            add("바뀐 파일", "ok", f"{len(result['changed_files'])}개")

    # 6. 스키마 열기 (자동 이전)
    try:
        conn = db.connect(target_db)
        try:
            version = db.schema_version(conn)
        finally:
            conn.close()
        add("DB 스키마", "ok", f"v{version}")
    except Exception as exc:  # noqa: BLE001 - 실패를 결과로 남깁니다
        add("DB 스키마", "failed", f"{type(exc).__name__}: {exc}")
        result["error"] = "DB 스키마를 열지 못했습니다"
        return _finish(result, root, old_sha, backup_result, auto_rollback, runner, say, exe, failed=True)

    # 7. 벤더 검사
    vendor = runner([exe, "scripts/verify_vendor.py"], cwd=root)
    add("벤더 검사", "ok" if vendor.code == 0 else "failed", _last(vendor.stdout or vendor.stderr))
    if vendor.code != 0:
        result["error"] = "vendor 검사 실패"
        return _finish(result, root, old_sha, backup_result, auto_rollback, runner, say, exe, failed=True)

    # 8. 테스트
    if skip_tests:
        add("테스트", "skipped", "--no-tests")
    else:
        tests = runner([exe, "-m", "unittest", "discover", "-s", "tests", "-q"], cwd=root)
        detail = _last(tests.stderr or tests.stdout)
        add("테스트", "ok" if tests.code == 0 else "failed", detail)
        if tests.code != 0:
            result["error"] = "테스트 실패"
            return _finish(result, root, old_sha, backup_result, auto_rollback, runner, say, exe, failed=True)

    result["ok"] = True
    return _finish(result, root, old_sha, backup_result, auto_rollback, runner, say, exe, failed=False)


def _finish(
    result: dict[str, Any],
    root: Path,
    old_sha: str,
    backup_result: Mapping[str, Any],
    auto_rollback: bool,
    runner: Callable[..., CommandResult],
    say: Callable[[str], None],
    exe: str,
    *,
    failed: bool,
) -> dict[str, Any]:
    result["rollback"] = _rollback_hint(root, backup_result.get("path"), old_sha)
    if not failed:
        return result
    if not auto_rollback:
        say("실패했습니다. 아래 명령으로 되돌릴 수 있습니다:")
        for line in result["rollback"]:
            say("  " + line)
        return result

    say("자동 되돌리기를 시작합니다…")
    if old_sha:
        reset = runner(["git", "reset", "--hard", old_sha], cwd=root)
        say(f"  git reset --hard {old_sha[:12]} → 종료 코드 {reset.code}")
        result.setdefault("steps", []).append(
            Step("코드 되돌리기", "ok" if reset.code == 0 else "failed", _last(reset.stdout or reset.stderr))
        )
    if backup_result.get("path"):
        restored = backup.restore_database(backup_result["path"], result["db"])
        say(f"  DB 복원 → {'성공' if restored.get('ok') else '실패: ' + str(restored.get('error'))}")
        result.setdefault("steps", []).append(
            Step("DB 되돌리기", "ok" if restored.get("ok") else "failed", str(restored.get("error") or restored.get("restored") or ""))
        )
    result["auto_rolled_back"] = True
    return result


def _rollback_hint(root: Path, backup_path: str | None, old_sha: str) -> list[str]:
    lines = []
    if old_sha:
        lines.append(f"git -C \"{root}\" reset --hard {old_sha}")
    if backup_path:
        lines.append(f"{Path(sys.executable).name} scripts/backup_db.py --restore \"{backup_path}\" --db \"{root / 'data' / 'loop_runs.db'}\" --yes")
    lines.append("python -m unittest discover -s tests -q   # 되돌린 뒤 확인")
    return lines


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _first(text: str | None) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()[:300]
    return ""


def _last(text: str | None) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1][:300] if lines else ""


def _size(value: Any) -> str:
    try:
        size = int(value or 0)
    except (TypeError, ValueError):
        return "-"
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.1f}MB"
    if size >= 1024:
        return f"{size / 1024:.0f}KB"
    return f"{size}B"
