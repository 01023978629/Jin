#!/usr/bin/env python3
"""24시간 릴레이 실행기 — PC 작업 스케줄러가 부르는 한 줄.

    python scripts/run_24h.py run --cycles 0 --interval 30        # 계속 돈다 (24시간)
    python scripts/run_24h.py run --cycles 1 --dry-run            # 한 바퀴 미리보기
    python scripts/run_24h.py status                              # 지금 상태
    python scripts/run_24h.py recover                             # 꺼졌다 켜진 뒤 정리
    python scripts/run_24h.py stop                                # 오늘은 멈춤
    python scripts/run_24h.py seed --month 2026-11                # 월초 마감 일감 넣기

동작은 ``woocheol/relay.py`` 를 보세요. 이 파일은 얇은 껍데기입니다.

종료 코드: 0 끝까지 돌았거나 멈춤 · 1 실패 · 3 한도로 쉬는 중(다음 실행에서 이어짐)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db, relay, work_queue  # noqa: E402


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def _print(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def cmd_run(args) -> int:
    raw, warnings = relay.load_config(args.config_root)
    for warning in warnings:
        print(f"! {warning}", file=sys.stderr)
    if args.dry_run:
        raw["dry_run"] = True
    config = relay.config_from(
        raw,
        max_cycles=args.cycles,
        max_tasks=args.max_tasks,
        poll_s=args.interval,
        cooldown_s=args.cooldown,
        max_cooldown_s=args.max_cooldown,
    )
    stop_path = Path(args.stop_file).expanduser() if args.stop_file else relay.default_stop_file(REPO_ROOT)
    if args.clear_stop:
        relay.clear_stop(stop_path)
    conn = db.connect(args.db)
    try:
        engine = relay.RelayEngine(
            config,
            conn,
            resume=not args.no_resume,
            stop=relay.stop_file_checker(stop_path) if not args.ignore_stop else None,
            say=lambda message: print(message, file=sys.stderr, flush=True),
        )
        summary = engine.run()
    finally:
        conn.close()
    _print(summary)
    if summary["status"] == "cooldown":
        return 3
    return 0 if summary["status"] in ("completed", "stopped") else 1


def cmd_status(args) -> int:
    conn = db.connect(args.db)
    try:
        info = relay.status(conn)
        info["queue"]["tasks"] = work_queue.open_tasks(conn, limit=20)
    finally:
        conn.close()
    _print(info)
    return 0


def cmd_recover(args) -> int:
    conn = db.connect(args.db)
    try:
        result = relay.recover(conn, stale_minutes=args.stale_minutes)
    finally:
        conn.close()
    _print(result)
    return 0


def cmd_stop(args) -> int:
    path = Path(args.stop_file).expanduser() if args.stop_file else relay.default_stop_file(REPO_ROOT)
    relay.request_stop(path)
    _print({"ok": True, "stop_file": str(path), "note": "다음 사이클에서 멈춥니다"})
    return 0


def cmd_clear_stop(args) -> int:
    path = Path(args.stop_file).expanduser() if args.stop_file else relay.default_stop_file(REPO_ROOT)
    _print({"ok": True, "removed": relay.clear_stop(path)})
    return 0


def cmd_seed(args) -> int:
    conn = db.connect(args.db)
    try:
        items = work_queue.seed_default_tasks(conn, month=args.month)
    finally:
        conn.close()
    _print({"ok": True, "added": [{"id": item["id"], "title": item["title"], "created": item["created"]} for item in items]})
    return 0


def cmd_enqueue(args) -> int:
    conn = db.connect(args.db)
    try:
        item = work_queue.add(
            conn,
            kind=args.kind,
            title=args.title,
            subject=args.subject,
            priority=args.priority,
        )
    finally:
        conn.close()
    _print({"ok": True, "task": item})
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_24h.py", description="Jin 24시간 3AI 릴레이 (클로드 → 코덱스1 → 코덱스2)"
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", help="SQLite 파일 (기본 data/loop_runs.db)")
    common.add_argument("--config", dest="config_root", help="설정 폴더 기준 (기본 저장소 루트)")

    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", parents=[common], help="릴레이를 돌립니다")
    run.add_argument("--cycles", type=int, default=0, help="바퀴 수 (0 = 계속)")
    run.add_argument("--max-tasks", type=int, default=0, help="이번 실행에서 끝낼 일 수 (0 = 제한 없음)")
    run.add_argument("--interval", type=float, default=30, help="할 일이 없을 때 쉬는 초")
    run.add_argument("--cooldown", type=float, default=600, help="한도 뒤 첫 쿨다운 초")
    run.add_argument("--max-cooldown", type=float, default=21600, help="쿨다운 상한 초")
    run.add_argument("--dry-run", action="store_true", help="실행 없이 계획만")
    run.add_argument("--no-resume", action="store_true", help="끊긴 실행을 잇지 않고 새로 시작")
    run.add_argument("--stop-file", help="이 파일이 생기면 멈춥니다 (기본 data/relay.stop)")
    run.add_argument("--ignore-stop", action="store_true", help="멈춤 파일을 무시합니다")
    run.add_argument("--clear-stop", action="store_true", help="시작 전에 멈춤 파일을 지웁니다")
    run.set_defaults(func=cmd_run)

    status = sub.add_parser("status", parents=[common], help="지금 상태 (JSON)")
    status.set_defaults(func=cmd_status)

    recover = sub.add_parser("recover", parents=[common], help="끊긴 실행·임대 정리")
    recover.add_argument("--stale-minutes", type=float, default=10)
    recover.set_defaults(func=cmd_recover)

    stop = sub.add_parser("stop", parents=[common], help="다음 사이클에서 멈춤")
    stop.add_argument("--stop-file")
    stop.set_defaults(func=cmd_stop)

    clear = sub.add_parser("clear-stop", parents=[common], help="멈춤 표시 지우기")
    clear.add_argument("--stop-file")
    clear.set_defaults(func=cmd_clear_stop)

    seed = sub.add_parser("seed", parents=[common], help="월초 마감 일감 넣기")
    seed.add_argument("--month", help="예: 2026-11")
    seed.set_defaults(func=cmd_seed)

    enqueue = sub.add_parser("enqueue", parents=[common], help="일 하나 넣기")
    enqueue.add_argument("--kind", required=True, help=", ".join(work_queue.KINDS))
    enqueue.add_argument("--title", required=True)
    enqueue.add_argument("--subject", help="같은 일을 두 번 넣지 않게 하는 주제")
    enqueue.add_argument("--priority", type=int)
    enqueue.set_defaults(func=cmd_enqueue)
    return parser


def main(argv: list[str] | None = None) -> int:
    _init_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ValueError, KeyError) as exc:
        print(f"! {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
