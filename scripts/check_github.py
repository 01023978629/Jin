#!/usr/bin/env python3
"""GitHub PR·CI 감시 한 번 — ``gh`` 로 저장소를 확인하고 알림을 남깁니다.

    python scripts/check_github.py
    python scripts/check_github.py --repo owner/name --json
    python scripts/check_github.py --config config/repos.local.json --auto-review

저장소 목록은 ``config/repos.json`` (개인용은 ``repos.local.json``) 에 있습니다.
종료 코드: 0 성공 · 1 저장소 조회 실패 · 2 설정 오류
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db, github_sync  # noqa: E402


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
    parser = argparse.ArgumentParser(prog="check_github.py", description="GitHub PR·CI 감시")
    parser.add_argument("--config", help="저장소 설정 JSON 경로")
    parser.add_argument("--repo", action="append", help="이번만 확인할 owner/name (설정보다 우선)")
    parser.add_argument("--db")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--auto-review", action="store_true", help="PR·실패 CI 가 있으면 검토 파이프라인 실행")
    parser.add_argument("--no-auto-review", action="store_true")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args(argv)

    try:
        config, warnings = github_sync.load_config(args.config)
    except ValueError as exc:
        print(f"check_github: {exc}", file=sys.stderr)
        return 2
    if args.repo:
        config["repos"] = [str(item).strip() for item in args.repo if str(item).strip()]
    if args.auto_review:
        config["auto_review"] = True
    if args.no_auto_review:
        config["auto_review"] = False
    if args.limit:
        config["limit"] = max(1, min(50, int(args.limit)))
    config["warnings"] = list(config.get("warnings") or []) + warnings

    conn = db.connect(args.db)
    try:
        summary = github_sync.check(conn, config, db_path=args.db)
    finally:
        conn.close()

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        if summary.get("note"):
            print(summary["note"])
        print(
            f"저장소 {summary['checked']}개 · PR {len(summary['prs'])}건 · "
            f"실패 CI {len(summary['failed_runs'])}건 · 새 알림 {summary['created']}건 "
            f"(이미 알림 {summary['skipped']}건)"
        )
        for pr in summary["prs"]:
            print(f"  PR #{pr['number']} {pr['title']} ({pr['repo']})")
        for run in summary["failed_runs"]:
            print(f"  CI 실패 {run['workflow']} · {run['branch']} ({run['repo']})")
        for item in summary.get("errors") or []:
            print(f"  오류 {item['repo']} {item['where']}: {item['error']}", file=sys.stderr)
        for warning in summary.get("warnings") or []:
            print(f"  경고: {warning}", file=sys.stderr)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
