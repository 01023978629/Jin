#!/usr/bin/env python3
"""운영부 화면 연결을 확인할 때 쓰는 테스트 알림.

    python scripts/test_alert.py                 # 테스트 알림 한 줄 넣기
    python scripts/test_alert.py --delete        # source=manual-test 인 테스트 알림만 지우기

실제 운영 알림과 섞이지 않도록 ``source`` 를 ``manual-test`` 로 고정합니다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db  # noqa: E402

SOURCE = "manual-test"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    parser = argparse.ArgumentParser(description="운영부 연결 확인용 테스트 알림")
    parser.add_argument("--db", help="SQLite 파일 경로 (기본 data/loop_runs.db)")
    parser.add_argument("--title", default="운영부 연결 확인용 알림")
    parser.add_argument("--message", default="이 알림이 운영부 화면에 보이면 연결이 된 것입니다.")
    parser.add_argument("--delete", action="store_true", help="테스트 알림만 지웁니다")
    args = parser.parse_args(argv)

    conn = db.connect(args.db)
    try:
        if args.delete:
            cur = conn.execute("DELETE FROM alerts WHERE source = ?", (SOURCE,))
            conn.commit()
            print(f"테스트 알림 {cur.rowcount}건을 지웠습니다.")
            return 0
        alert_id = db.add_alert(
            conn,
            "info",
            args.title,
            message=args.message,
            severity="info",
            source=SOURCE,
        )
        print(f"테스트 알림 #{alert_id} 를 넣었습니다. 운영부 화면에서 확인하세요.")
        print("  지우기: python scripts/test_alert.py --delete")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
