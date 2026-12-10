#!/usr/bin/env python3
"""사례 폴더 한 번에 묶기 — 사진 정리 · 전후 썸네일 · 쇼츠 · 채널별 초안.

    python scripts/build_case_package.py "사례 작성/2026-11-23_○○아파트_보일러노출밸브"
    python scripts/build_case_package.py 사례폴더 --dry-run --json
    python scripts/build_case_package.py 사례폴더 --no-shorts --out "_패키지"
    python scripts/build_case_package.py 사례폴더 --publish --codex-todo codex_todo.json

``--publish`` 는 초안을 게시 큐에 넣고(당근 하루 5건 한도) 네이버 일을 코덱스 할 일
파일에 덧붙입니다. **실제 게시는 하지 않습니다** — 승인 뒤 대표가/클로드가 합니다.

종료 코드: 0 성공 · 1 가드에 걸림 · 2 사용법·폴더 오류
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db, package_builder, publish_queue  # noqa: E402


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def _print_summary(result) -> None:
    print(f"사례: {result.get('date') or ''} {result.get('site') or ''} {result.get('work') or ''}".strip())
    photos = result.get("photos") or {}
    print(f"  사진 {photos.get('total', 0)}장 (전 {photos.get('before', 0)} · 후 {photos.get('after', 0)})")
    if result.get("dry_run"):
        print("  [미리보기] 파일을 쓰지 않았습니다")
        plan = result.get("plan") or {}
        print(f"  초안: {', '.join(plan.get('drafts') or [])}")
        print(f"  썸네일: {plan.get('thumbnail')}")
        return
    for key, value in (result.get("outputs") or {}).items():
        print(f"  {key}: {value}")
    shorts = result.get("shorts") or {}
    if shorts:
        print(f"  쇼츠: {shorts.get('out') or shorts.get('reason')}")
    for warning in result.get("warnings") or []:
        print(f"  ! {warning}")
    drafts = result.get("drafts") or {}
    print(f"  초안 상태: 막힘 {drafts.get('blocked', 0)} · 걸림 {drafts.get('warn', 0)}")


def main(argv: list[str] | None = None) -> int:
    _init_console()
    parser = argparse.ArgumentParser(prog="build_case_package.py", description="사례 폴더 한 번에 묶기")
    parser.add_argument("folder", help="사례 폴더 (YYYY-MM-DD_현장_공정)")
    parser.add_argument("--out", help="결과 폴더 (기본: 사례 폴더 안)")
    parser.add_argument("--dry-run", action="store_true", help="쓰지 않고 계획만")
    parser.add_argument("--no-shorts", action="store_true", help="쇼츠는 만들지 않음")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 으로 출력")
    parser.add_argument("--publish", action="store_true", help="초안을 게시 큐에 넣기")
    parser.add_argument("--codex-todo", help="코덱스 할 일 파일 (네이버 일 덧붙이기)")
    parser.add_argument("--db", help="SQLite 파일 (게시 큐·기록)")
    args = parser.parse_args(argv)

    folder = Path(args.folder).expanduser()
    if not folder.is_absolute():
        folder = REPO_ROOT / folder
    if not folder.is_dir():
        print(f"! 폴더가 없습니다: {folder}", file=sys.stderr)
        return 2
    try:
        result = package_builder.build_package(
            folder,
            out_dir=args.out,
            dry_run=args.dry_run,
            make_shorts=not args.no_shorts,
        )
    except (ValueError, OSError) as exc:
        print(f"! {exc}", file=sys.stderr)
        return 2

    if args.publish and not args.dry_run:
        conn = db.connect(args.db or str(REPO_ROOT / "data" / "loop_runs.db"))
        try:
            limits, warnings = publish_queue.load_limits()
            queued = publish_queue.enqueue_drafts(
                conn, result["drafts"], case_key=result.get("site"), limits=limits,
            )
            result["publish"] = queued
            if args.codex_todo:
                result["codex"] = publish_queue.enqueue_codex(
                    args.codex_todo,
                    case_name=str(result.get("site") or ""),
                    work=str(result.get("work") or ""),
                    date_text=str(result.get("date") or ""),
                    draft_path=str((Path(result["outputs"]).get("drafts_json") if isinstance(result.get("outputs"), dict) else "") or ""),
                )
        finally:
            conn.close()

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        _print_summary(result)
        if result.get("publish"):
            print(f"  게시 큐: {result['publish'].get('queued', 0)}건")
        if result.get("codex"):
            print(f"  코덱스 할 일: {result['codex'].get('item', {}).get('text')}")
    blocked = (result.get("drafts") or {}).get("blocked") or 0
    return 1 if blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())
