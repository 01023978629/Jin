#!/usr/bin/env python3
"""DB 백업 · 복원 · 목록 — ``sqlite3.Connection.backup()`` 을 쓰는 온라인 백업.

    python scripts/backup_db.py                      # 백업 (기본 14개 보관)
    python scripts/backup_db.py --label pre-upgrade
    python scripts/backup_db.py --keep 30 --json
    python scripts/backup_db.py --list
    python scripts/backup_db.py --restore data/backups/loop_runs-20261210-140500.db --yes

백업은 ``data/backups/loop_runs-YYYYmmdd-HHMMSS[-label].db`` 로 쌓입니다.
``--restore`` 는 되돌리기 전에 현재 DB 를 ``before-restore`` 이름으로 한 번 더
백업한 뒤 복원합니다. 그래서 "복원이 잘못됐다"는 경우에도 한 번은 더 돌아갈 수 있습니다.

종료 코드: 0 성공 · 1 실패 · 2 사용법 오류
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import backup  # noqa: E402


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def _size(value: int) -> str:
    if value >= 1024 * 1024:
        return f"{value / 1024 / 1024:.1f}MB"
    if value >= 1024:
        return f"{value / 1024:.0f}KB"
    return f"{value}B"


def main(argv: list[str] | None = None) -> int:
    _init_console()
    parser = argparse.ArgumentParser(prog="backup_db.py", description="SQLite 온라인 백업·복원")
    parser.add_argument("--db", help="원본 DB (기본 data/loop_runs.db)")
    parser.add_argument("--out", help="백업 폴더 (기본 DB 옆 backups/)")
    parser.add_argument("--keep", type=int, default=backup.DEFAULT_KEEP, help="보관 개수 (기본 14)")
    parser.add_argument("--label", help="파일 이름에 붙일 꼬리표 (예: pre-upgrade)")
    parser.add_argument("--list", action="store_true", help="백업 목록만 보기")
    parser.add_argument("--restore", help="이 백업 파일로 되돌리기")
    parser.add_argument("--yes", action="store_true", help="--restore 확인")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if args.list:
        items = backup.list_backups(args.out, limit=200)
        if args.json:
            print(json.dumps({"backups": items}, ensure_ascii=False, indent=2))
            return 0
        if not items:
            print("백업이 없습니다.")
            return 0
        for item in items:
            print(f"{item['name']}  {_size(item['bytes']):>8}  {item['created_at']}")
        print(f"합계 {len(items)}개 · {_size(backup.total_bytes(args.out))}")
        return 0

    if args.restore:
        if not args.yes:
            print(
                "복원은 현재 DB 를 덮어씁니다. 먼저 --list 로 백업을 확인하고 --yes 를 붙여 다시 실행하세요.",
                file=sys.stderr,
            )
            return 2
        result = backup.restore_database(args.restore, args.db)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif result.get("ok"):
            print(f"복원 완료 · {result['restored']} (무결성 {result['integrity']})")
            safety = result.get("safety") or {}
            if safety.get("path"):
                print(f"  되돌리기 전 상태: {safety['path']}")
        else:
            print(f"복원 실패: {result.get('error')}", file=sys.stderr)
        return 0 if result.get("ok") else 1

    result = backup.backup_database(args.db, args.out, keep=args.keep, label=args.label)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result.get("ok"):
        print(f"백업 완료 · {result['path']} ({_size(result['bytes'])}) · 무결성 {result['integrity']}")
        if result.get("removed"):
            print(f"  오래된 백업 {len(result['removed'])}개를 지웠습니다 (보관 {result['kept']}개)")
    else:
        print(f"백업 실패: {result.get('error')}", file=sys.stderr)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
