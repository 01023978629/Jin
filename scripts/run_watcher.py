#!/usr/bin/env python3
"""폴더 감시 실행 — 한 번만 돌리거나 일정 간격으로 계속 돌립니다.

    python scripts/run_watcher.py --once
    python scripts/run_watcher.py --once --dry-run --json
    python scripts/run_watcher.py --interval 300

감시 대상은 ``config/watch_dirs.json`` 입니다 (없으면 기본: 현장사진·작업내역서·
현장데이터.json). 자세한 동작은 ``woocheol/watcher.py`` 를 보세요.

종료 코드: 0 성공 · 1 반응(동기화·파이프라인) 실패 · 2 설정 오류
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db, watcher  # noqa: E402


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def main(argv: list[str] | None = None) -> int:
    _init_console()
    parser = argparse.ArgumentParser(prog="run_watcher.py", description="폴더 감시 (현장사진·작업내역서·현장데이터)")
    parser.add_argument("--once", action="store_true", help="한 번만 스캔하고 끝냅니다")
    parser.add_argument("--interval", type=int, help="반복 간격(초). 기본은 설정 파일 값")
    parser.add_argument("--config", help="감시 설정 JSON 경로")
    parser.add_argument("--root", help="상대 경로의 기준 폴더 (기본 저장소 루트)")
    parser.add_argument("--db", help="SQLite 파일 경로")
    parser.add_argument("--dry-run", action="store_true", help="상태를 바꾸지 않고 무엇이 바뀌었는지 보기만")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--cycles", type=int, help="반복 횟수 제한 (시험용)")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    options = {
        "config_path": args.config,
        "root": args.root,
        "db_path": args.db,
        "dry_run": bool(args.dry_run),
    }
    try:
        if args.once:
            conn = db.connect(args.db)
            try:
                summary = watcher.run_once(conn, **options)
            finally:
                conn.close()
        else:
            config, _ = watcher.load_config(args.config, args.root)
            interval = (
                int(args.interval)
                if args.interval is not None
                else int(config.get("interval_sec") or watcher.DEFAULT_INTERVAL_S)
            )
            interval = max(1, interval)
            loop = watcher.watch_forever(interval=interval, max_cycles=args.cycles, **options)
            summary = loop.get("last") or loop
    except ValueError as exc:
        print(f"run_watcher: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"run_watcher: DB 를 열지 못했습니다 — {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    elif not args.quiet:
        counts = summary.get("counts") or {}
        print(
            f"감시 1회 · 새 {counts.get('new', 0)} · 변경 {counts.get('changed', 0)} · "
            f"사라짐 {counts.get('removed', 0)}"
        )
        for item in summary.get("changes") or []:
            print(f"  [{item['kind']}] {item['watch_key']} · {item['name']} ({item['action']})")
        for warning in summary.get("warnings") or []:
            print(f"  경고: {warning}", file=sys.stderr)
        if summary.get("missing"):
            print(f"  없는 감시 경로 {len(summary['missing'])}개 (건너뜀)")

    failed = [
        result for result in summary.get("results") or []
        if result.get("action") != "alert" and result.get("ok") is False
    ]
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
