#!/usr/bin/env python3
"""Jin 지역 대시보드 실행 진입점.

    python scripts/run_dashboard.py
    python scripts/run_dashboard.py --port 8788 --open

실제 서버는 ``dashboard/server.py`` 에 있습니다.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dashboard.server import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
