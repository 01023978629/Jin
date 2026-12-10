#!/usr/bin/env python3
"""Jin 자기 업그레이드 — 백업 → ``git pull --ff-only`` → 검사 → 실패하면 되돌리기.

    python scripts/upgrade_jin.py --dry-run     # 무엇을 할지 먼저 보기
    python scripts/upgrade_jin.py               # 실행 (실패해도 코드는 그대로)
    python scripts/upgrade_jin.py --auto-rollback
    python scripts/upgrade_jin.py --no-pull     # 검사만 다시 돌리기

실패하면 되돌리는 명령을 그대로 출력합니다::

    git -C "<저장소>" reset --hard <이전 커밋>
    python scripts/backup_db.py --restore "<업그레이드 전 백업>" --yes

종료 코드: 0 성공 · 1 검사 실패(또는 되돌림) · 2 사전 확인 실패
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import upgrade  # noqa: E402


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
    parser = argparse.ArgumentParser(prog="upgrade_jin.py", description="안전한 자기 업그레이드")
    parser.add_argument("--repo", default=str(REPO_ROOT), help="저장소 폴더")
    parser.add_argument("--db", help="DB 파일 (기본 data/loop_runs.db)")
    parser.add_argument("--backups", help="백업 폴더 (기본 data/backups)")
    parser.add_argument("--config", help="설정 폴더 (기본 config/)")
    parser.add_argument("--keep", type=int, default=14, help="백업 보관 개수")
    parser.add_argument("--dry-run", action="store_true", help="아무것도 바꾸지 않고 순서만 확인")
    parser.add_argument("--no-pull", action="store_true", help="git pull 없이 검사만")
    parser.add_argument("--no-tests", action="store_true", help="테스트 단계 건너뛰기")
    parser.add_argument("--auto-rollback", action="store_true", help="실패하면 코드·DB 를 자동으로 되돌림")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    result = upgrade.upgrade(
        args.repo,
        db_path=args.db,
        backup_dir=args.backups,
        config_dir=args.config,
        keep=args.keep,
        skip_pull=args.no_pull,
        skip_tests=args.no_tests,
        auto_rollback=args.auto_rollback,
        dry_run=args.dry_run,
        echo=None if args.json else (lambda message: print(message)),
    )
    payload = {
        **{key: value for key, value in result.items() if key != "steps"},
        "steps": [step.as_dict() if hasattr(step, "as_dict") else dict(step) for step in result.get("steps") or []],
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print()
        if payload["ok"]:
            print("업그레이드 완료 · 코드·설정·DB 모두 정상입니다.")
        else:
            print(f"업그레이드 실패: {payload.get('error')}")
            if payload.get("auto_rolled_back"):
                print("  자동으로 이전 상태로 되돌렸습니다.")
            elif payload.get("rollback"):
                print("  되돌리려면 아래 명령을 실행하세요:")
                for line in payload["rollback"]:
                    print("   " + line)
        backup_info = payload.get("backup") or {}
        if backup_info.get("path"):
            print(f"  업그레이드 전 백업: {backup_info['path']}")
    if payload["ok"]:
        return 0
    return 2 if not payload.get("old_sha") else 1


if __name__ == "__main__":
    raise SystemExit(main())
