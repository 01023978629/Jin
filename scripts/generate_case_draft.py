#!/usr/bin/env python3
"""시공 사례 → 채널별 게시 초안 (개인정보·금지 문구 가드 포함).

    python scripts/generate_case_draft.py --case c1
    python scripts/generate_case_draft.py --case c1 --channels danggeun,threads
    python scripts/generate_case_draft.py --all --out data/case_drafts
    python scripts/generate_case_draft.py --list-channels

- 제목·본문 제한(당근비즈니스 제목 30자 등)을 넘으면 문장 단위로 자릅니다.
- 동·호수, 전화번호, 설정에 적은 고객 이름, 금지 문구가 나오면 그 초안은
  ``blocked`` 가 되고 값은 ``***`` 로 가려집니다. ``--require-safe`` 를 주면
  막힌 초안이 있을 때 종료 코드 1 로 끝나 스크립트가 게시로 넘어가지 않게 합니다.

종료 코드: 0 성공 · 1 막힌 초안 있음(--require-safe) · 2 입력 오류
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import case_generator, db  # noqa: E402


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def _channels(values: list[str] | None) -> list[str] | None:
    if not values:
        return None
    keys: list[str] = []
    for value in values:
        for part in str(value).split(","):
            part = part.strip()
            if part and part not in keys:
                keys.append(part)
    return keys or None


def main(argv: list[str] | None = None) -> int:
    _init_console()
    parser = argparse.ArgumentParser(prog="generate_case_draft.py", description="시공 사례 채널별 초안")
    parser.add_argument("--case", action="append", help="사례 키 (여러 번 줄 수 있음)")
    parser.add_argument("--all", action="store_true", help="DB 의 모든 사례")
    parser.add_argument("--status", default="draft", help="--all 일 때 사례 상태 (기본 draft, 'all' 이면 전부)")
    parser.add_argument("--channels", action="append", help="채널 (danggeun, threads, kakaomap, naver_blog)")
    parser.add_argument("--db")
    parser.add_argument("--out", help="초안을 저장할 폴더 (예: data/case_drafts)")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 으로 출력")
    parser.add_argument("--require-safe", action="store_true", help="막힌 초안이 있으면 종료 코드 1")
    parser.add_argument("--no-notes", action="store_true", help="사례 메모를 초안에 넣지 않음")
    parser.add_argument("--list-channels", action="store_true")
    args = parser.parse_args(argv)

    if args.list_channels:
        for spec in case_generator.CHANNELS.values():
            title = f"제목 {spec.title_limit}자" if spec.title_limit else "제목 없음"
            print(f"{spec.key:12s} {spec.label:10s} {title} · 본문 {spec.body_limit}자")
        return 0

    channels = _channels(args.channels)
    if channels:
        unknown = [key for key in channels if key not in case_generator.CHANNELS]
        if unknown:
            print(f"generate_case_draft: 알 수 없는 채널 {', '.join(unknown)}", file=sys.stderr)
            return 2

    conn = db.connect(args.db)
    try:
        keys = list(args.case or [])
        if args.all or not keys:
            status = None if str(args.status).lower() == "all" else args.status
            keys = [row["case_key"] for row in db.list_cases(conn, limit=1000, status=status)]
        if not keys:
            print("사례가 없습니다. 먼저 sync_cases.py 로 현장 데이터를 넣으세요.", file=sys.stderr)
            return 2
        results = []
        for key in keys:
            try:
                results.append(
                    case_generator.generate(conn, key, channels=channels, include_notes=not args.no_notes)
                )
            except KeyError as exc:
                print(f"generate_case_draft: {exc}", file=sys.stderr)
                return 2
    finally:
        conn.close()

    saved: list[str] = []
    if args.out:
        for result in results:
            saved.append(str(case_generator.save_drafts(result, args.out)))

    blocked = [item for item in results if not item["safe"]]
    if args.json:
        print(json.dumps({"results": results, "saved": saved}, ensure_ascii=False, indent=2))
    else:
        for result in results:
            print(f"■ {result['case_key']} · {result['case_title']}")
            for draft in result["drafts"]:
                mark = {"ok": "OK", "warn": "주의", "blocked": "막힘"}.get(draft["status"], draft["status"])
                print(f"  [{mark}] {draft['label']} — 제목 {draft['lengths']['title']}자 · 본문 {draft['lengths']['body']}자")
                if draft["title"]:
                    print(f"        {draft['title']}")
                for issue in draft["issues"]:
                    print(f"        ! {issue['label']}: {issue['match']} → {issue['hint']}")
            print()
        for path in saved:
            print(f"저장: {path}")
        print("초안 파일에는 가린 원문 일부가 남을 수 있습니다. data/ 는 커밋되지 않습니다.")
    return 1 if (blocked and args.require_safe) else 0


if __name__ == "__main__":
    raise SystemExit(main())
