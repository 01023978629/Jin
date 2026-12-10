#!/usr/bin/env python3
"""운영부용 Claudex Loop 실행 래퍼.

`vendor/claudex-loop/skills/claudex-loop/scripts/runner.py` 를 그대로 호출하면서,
모든 실행을 SQLite(`data/loop_runs.db`)에 한 줄씩 남깁니다. 러너 자체는 손대지 않습니다.

    python scripts/run_loop.py review  --host claude --plan PLAN.md
    python scripts/run_loop.py build   --host claude --plan PLAN.md --approval <result.json> --proof "python -m unittest"
    python scripts/run_loop.py inspect --host claude --plan PLAN.md --base <commit>
    python scripts/run_loop.py doctor
    python scripts/run_loop.py status --limit 10

이 스크립트가 정의하지 않은 옵션은 전부 러너에 그대로 전달됩니다.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db  # noqa: E402  (경로 설정 뒤에 불러옵니다)

DEFAULT_RUNNER = REPO_ROOT / "vendor" / "claudex-loop" / "skills" / "claudex-loop" / "scripts" / "runner.py"
LOOP_MODES = ("review", "build", "inspect", "check", "roles")


def main(argv: Sequence[str] | None = None) -> int:
    _init_console()
    args, extra = _parse(argv)
    try:
        if args.mode == "doctor":
            return cmd_doctor(args)
        if args.mode == "status":
            return cmd_status(args)
        return cmd_run(args, extra)
    except BrokenPipeError:  # 파이프로 넘길 때
        return 0
    except (RuntimeError, OSError, ValueError, KeyError) as exc:
        print(f"run_loop: {exc}", file=sys.stderr)
        return 2


def _init_console() -> None:
    """cp949 콘솔·리다이렉트에서도 한글이 깨지지 않게 합니다."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def _parse(argv: Sequence[str] | None) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(
        prog="run_loop.py",
        description="Claudex Loop 실행 + SQLite 기록 (정의하지 않은 옵션은 러너로 전달)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "예시:\n"
            "  python scripts/run_loop.py review --host claude --plan PLAN.md\n"
            "  python scripts/run_loop.py doctor\n"
            "  python scripts/run_loop.py status --limit 10 --json\n"
        ),
    )
    parser.add_argument("mode", choices=(*LOOP_MODES, "doctor", "status"))
    parser.add_argument("--db", help="SQLite 파일 경로 (기본: data/loop_runs.db, 환경변수 WOOCHEOL_DB)")
    parser.add_argument("--runner", help="러너 스크립트 경로 (기본: vendor/.../runner.py, 환경변수 WOOCHEOL_RUNNER)")
    parser.add_argument("--artifacts", help="실행 산출물 루트 (기본: data/artifacts, 대상 저장소가 이 저장소면 임시 폴더)")
    parser.add_argument("--limit", type=int, default=20, help="status 에서 볼 최근 실행 수 (기본 20)")
    parser.add_argument("--json", action="store_true", help="status 결과를 JSON 으로 출력")
    parser.add_argument("--mark-stale", action="store_true", help="status 전에 오래 running 인 행을 abandoned 로 정리")
    args, extra = parser.parse_known_args(argv)
    if args.limit < 1:
        parser.error("--limit 은 1 이상이어야 합니다")
    return args, extra


# ---------------------------------------------------------------- 실행

def cmd_run(args: argparse.Namespace, extra: list[str]) -> int:
    runner = _resolve_runner(args.runner)
    target = _target_repo(extra)
    plan_path, plan_sha = _plan_info(extra, target)
    artifacts_root = Path(args.artifacts).expanduser() if args.artifacts else _default_artifacts(target)
    # 같은 초에 두 번 돌려도 섞이지 않게 짧은 접미사를 붙입니다.
    run_dir = artifacts_root / f"{datetime.now():%Y%m%d-%H%M%S}-{args.mode}-{uuid.uuid4().hex[:4]}"
    command = [*runner, args.mode, *extra, "--artifacts", str(run_dir)]

    conn = db.connect(args.db)
    run_id = db.start_run(
        conn,
        kind=args.mode,
        mode=args.mode,
        host=_option(extra, "--host"),
        builder=_option(extra, "--builder"),
        provider=_option(extra, "--provider"),
        plan_path=plan_path,
        plan_sha256=plan_sha,
        artifacts=run_dir,
        detail={"command": command, "python": sys.version.split()[0]},
    )
    print(f"▶ {args.mode} · host={_option(extra, '--host') or '-'} · run #{run_id}")
    if plan_path:
        print(f"  계획: {plan_path}")
    print(f"  산출물: {run_dir}")
    sys.stdout.flush()

    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    started = time.monotonic()
    try:
        code = _stream(command, Path.cwd(), run_dir / "console.log", env)
    except KeyboardInterrupt:
        db.finish_run(conn, run_id, "interrupted", error="사용자가 중단했습니다")
        print("\n중단했습니다. 기록은 interrupted 로 남겼습니다.", file=sys.stderr)
        return 130
    duration = round(time.monotonic() - started, 2)

    result_path = _find_result(run_dir)
    if result_path is None:
        tail = _tail(run_dir / "console.log")
        error = "러너가 result.json 을 남기지 않았습니다."
        if tail:
            error = f"{error} 마지막 출력: {tail}"
        db.finish_run(conn, run_id, "failed", exit_code=code, error=error, duration_s=duration)
        print(f"✘ 기록 실패(run #{run_id}): {error}", file=sys.stderr)
        return code or 1

    try:
        record = json.loads(result_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        db.finish_run(conn, run_id, "failed", exit_code=code, error=f"result.json 파싱 실패: {exc}",
                      duration_s=duration)
        print(f"✘ result.json 을 읽지 못했습니다: {exc}", file=sys.stderr)
        return 1

    summary = db.summarize_result(record)
    status = summary["status"] if code == 0 else "failed"
    error = summary["error"] or (None if code == 0 else f"러너 종료 코드 {code}")
    db.finish_run(
        conn,
        run_id,
        status,
        exit_code=code,
        verdict=summary["verdict"],
        error=error,
        detail=summary["detail"],
        duration_s=duration,
    )
    count = db.add_findings(conn, run_id, summary["findings"])

    mark = "✔" if status == "completed" else "✘"
    verdict = summary["verdict"] or "-"
    print(f"{mark} run #{run_id} · {status} · 판정 {verdict} · {duration}s · 지적 {count}건")
    print(f"  DB: {_db_label(args.db)}")
    return 0 if status == "completed" else 1


def _resolve_runner(value: str | None) -> list[str]:
    candidate = value or os.environ.get("WOOCHEOL_RUNNER") or str(DEFAULT_RUNNER)
    path = Path(candidate).expanduser()
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    if not path.is_file():
        raise RuntimeError(f"러너를 찾을 수 없습니다: {path}")
    if path.suffix.lower() == ".py":
        return [sys.executable, str(path)]
    return [str(path)]


def _target_repo(extra: list[str]) -> Path:
    raw = _option(extra, "--repo") or "."
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def _plan_info(extra: list[str], target: Path) -> tuple[Path | None, str | None]:
    raw = _option(extra, "--plan")
    if not raw:
        return None, None
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = target / path
    path = path.resolve()
    if not path.is_file():
        return path, None
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _default_artifacts(target: Path) -> Path:
    override = os.environ.get("WOOCHEOL_ARTIFACTS")
    if override:
        return Path(override).expanduser()
    inside = target == REPO_ROOT or REPO_ROOT in target.parents or target in REPO_ROOT.parents
    if inside:
        # 러너는 산출물이 대상 체크아웃 안에 있으면 거부합니다.
        return Path(tempfile.gettempdir()) / "woocheol-artifacts"
    return REPO_ROOT / "data" / "artifacts"


def _option(args: Sequence[str], name: str) -> str | None:
    for index, item in enumerate(args):
        if item == name and index + 1 < len(args):
            return args[index + 1]
        if item.startswith(name + "="):
            return item.split("=", 1)[1]
    return None


def _stream(command: list[str], cwd: Path, log_path: Path, env: dict[str, str]) -> int:
    """자식 출력을 콘솔과 로그 파일에 동시에 흘려보냅니다."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("wb") as log:
        proc = subprocess.Popen(
            command,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                log.write(raw)
                log.flush()
                sys.stdout.write(raw.decode("utf-8", "replace"))
                sys.stdout.flush()
            proc.wait()
        finally:
            if proc.poll() is None:
                _terminate(proc)
    return int(proc.returncode or 0)


def _terminate(proc: subprocess.Popen[bytes]) -> None:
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


def _find_result(run_dir: Path) -> Path | None:
    if not run_dir.is_dir():
        return None
    candidates = sorted(run_dir.glob("*/result.json"), key=lambda p: p.stat().st_mtime)
    return candidates[-1] if candidates else None


def _tail(path: Path, limit: int = 800) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return text[-limit:]


def _db_label(value: str | None) -> str:
    return str(Path(value).expanduser() if value else db.default_db_path())


# ---------------------------------------------------------------- doctor

def cmd_doctor(args: argparse.Namespace) -> int:
    checks: list[tuple[str, bool, bool, str]] = []  # 이름, 필수, 통과, 설명

    version = sys.version_info
    checks.append(
        ("python", True, version >= (3, 10), f"{version.major}.{version.minor}.{version.micro} (3.10+ 필요)")
    )
    for name, required in (("git", True), ("claude", True), ("codex", True), ("node", False)):
        found = shutil.which(name)
        text = found or "PATH 에 없음"
        ok = bool(found)
        if found and name in ("claude", "codex"):
            printed = _probe([found, "--version"])
            ok = bool(printed)
            text = printed or found
            if not ok:
                text = f"{found} (--version 실패: 설치/로그인 확인)"
        checks.append((name, required, ok, text))

    try:
        playwright_ok = importlib.util.find_spec("playwright") is not None
    except (ImportError, ValueError):
        playwright_ok = False
    checks.append(
        (
            "playwright",
            False,
            playwright_ok,
            "설치됨" if playwright_ok else "미설치 (pip install playwright && playwright install chromium)",
        )
    )

    runner_ok = DEFAULT_RUNNER.is_file()
    checks.append(("claudex 러너", True, runner_ok, str(DEFAULT_RUNNER)))

    db_ok, db_text = False, _db_label(args.db)
    try:
        conn = db.connect(args.db)
        db.stats(conn)
        db_ok = True
        db_text = f"{db_text} (스키마 v{db.schema_version(conn)})"
    except Exception as exc:  # sqlite3.DatabaseError 포함
        db_text = f"{db_text} — {exc}"
    checks.append(("sqlite 기록", True, db_ok, db_text))

    print("환경 점검")
    for name, required, ok, text in checks:
        flag = "✔" if ok else ("✘" if required else "-")
        print(f"  {flag} {name:<11} {text}")

    failed = [name for name, required, ok, _ in checks if required and not ok]
    status = "failed" if failed else "completed"
    try:
        conn = db.connect(args.db)
        run_id = db.start_run(conn, kind="env", mode="doctor",
                              detail={"checks": [
                                  {"name": n, "required": r, "ok": o, "info": t}
                                  for n, r, o, t in checks
                              ]})
        db.finish_run(conn, run_id, status,
                      error=None if not failed else "필수 항목 실패: " + ", ".join(failed))
    except Exception as exc:  # 기록 실패가 점검 결과를 가리지 않게
        print(f"  (기록 저장 실패: {exc})", file=sys.stderr)

    if failed:
        print()
        print("필수 항목이 빠졌습니다: " + ", ".join(failed))
        print("  claude: https://code.claude.com/docs  ·  codex: https://learn.chatgpt.com/docs")
        print("  설치 후 `claude auth status`, `codex login status` 로 로그인을 확인하세요.")
        return 1
    print("\n모두 준비됐습니다. `python scripts/run_loop.py review --host claude --plan PLAN.md` 로 시작하세요.")
    return 0


def _probe(command: list[str], timeout: int = 20) -> str:
    try:
        done = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    text = (done.stdout or done.stderr).decode("utf-8", "replace").strip()
    return text.splitlines()[0][:160] if text else ""


# ---------------------------------------------------------------- status

def cmd_status(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    if args.mark_stale:
        closed = db.close_stale(conn)
        if closed:
            print(f"오래 running 인 실행 {closed}건을 abandoned 로 정리했습니다.")
    summary = db.stats(conn)
    rows = db.recent_runs(conn, limit=args.limit)
    if args.json:
        print(json.dumps({"stats": summary, "runs": rows}, ensure_ascii=False, indent=2))
        return 0

    by_status = ", ".join(f"{k} {v}" for k, v in sorted(summary["by_status"].items())) or "없음"
    by_verdict = ", ".join(f"{k} {v}" for k, v in sorted(summary["by_verdict"].items())) or "없음"
    print(f"총 {summary['total']}회 · 상태: {by_status} · 판정: {by_verdict}")
    print(f"DB: {_db_label(args.db)}")
    if not rows:
        print("\n아직 실행 기록이 없습니다.")
        return 0
    print()
    columns = (("#", 4), ("시작", 19), ("종류", 7), ("상태", 11), ("판정", 9), ("초", 6), ("계획", 40))
    print("  ".join(_pad(title, width) for title, width in columns).rstrip())
    for row in rows:
        started = (row.get("started_at") or "")[:19].replace("T", " ")
        plan = Path(row["plan_path"]).name if row.get("plan_path") else "-"
        duration = f"{row['duration_s']:.1f}" if row.get("duration_s") is not None else "-"
        cells = (
            str(row["id"]),
            started,
            row["kind"],
            row["status"],
            row.get("verdict") or "-",
            duration,
            plan,
        )
        print("  ".join(_pad(text, width) for text, (_, width) in zip(cells, columns)).rstrip())
    return 0


def _pad(text: str, width: int) -> str:
    """한글(폭 2)을 고려해 칸을 맞춥니다."""
    kept, used = "", 0
    for char in text:
        size = 2 if unicodedata.east_asian_width(char) in "WF" else 1
        if used + size > width:
            break
        kept += char
        used += size
    return kept + " " * (width - used)


if __name__ == "__main__":
    raise SystemExit(main())
