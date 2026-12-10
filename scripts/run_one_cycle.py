#!/usr/bin/env python3
"""원싸이클 7단계 판정 — 자료원을 읽어 현장별로 닫힘·막힘을 봅니다.

    python scripts/run_one_cycle.py                     # 판정 + DB 저장 + 요약
    python scripts/run_one_cycle.py --json data/one_cycle.json
    python scripts/run_one_cycle.py --field-app 현장데이터.json --manmool manmool/data/leak-case-index.json
    python scripts/run_one_cycle.py --month 2026-11 --only-open

종료 코드: 0 성공 · 2 사용법·파일 오류
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db, one_cycle  # noqa: E402


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def _sources(args) -> dict:
    sources = {}
    for key, value in (
        ("kakaobot", args.kakaobot),
        ("field_app", args.field_app),
        ("manmool", args.manmool),
        ("case_folders", args.case_folders),
    ):
        if value:
            sources[key] = {"path": value, "enabled": True}
    return sources


def _text_report(board) -> str:
    lines = [
        f"원싸이클 — 현장 {board['count']}곳 · {board.get('at', '')}",
        "",
        "[단계별]",
    ]
    for key, item in board["by_stage"].items():
        lines.append(f"  {item['label']:<8} 닫힘 {item['closed']:>3} · 열림 {item['open']:>3}  ({item['owner']})")
    lines.append("")
    lines.append("[막힌 고리]")
    if not board["open_loops"]:
        lines.append("  없음 — 이번 달 바퀴는 다 닫혔습니다")
    for bucket in board["open_loops"]:
        lines.append(f"  {bucket['label']} ({bucket['owner']}) — {bucket['count']}곳")
        for site in bucket["sites"][:8]:
            lines.append(f"    · {site['name']} — {site['reason']}")
    if board["unknown_sources"]:
        lines.append("")
        lines.append("[출처 모름] " + ", ".join(board["unknown_sources"][:12]))
    if board["missing_statements"]:
        lines.append("[내역서 없음] " + ", ".join(board["missing_statements"][:12]))
    if board["unpaid"]:
        lines.append("[수금 열림] " + ", ".join(board["unpaid"][:12]))
    for warning in board.get("warnings") or []:
        lines.append(f"! {warning}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    _init_console()
    parser = argparse.ArgumentParser(prog="run_one_cycle.py", description="원싸이클 7단계 판정")
    parser.add_argument("--db", help="SQLite 파일 (기본 data/loop_runs.db)")
    parser.add_argument("--root", help="자료원 상대 경로 기준 (기본 저장소 루트)")
    parser.add_argument("--kakaobot", help="카톡봇 폴더")
    parser.add_argument("--field-app", help="현장데이터.json 또는 그 폴더")
    parser.add_argument("--manmool", help="manmool leak-case-index.json")
    parser.add_argument("--case-folders", help="드라이브 사례 폴더")
    parser.add_argument("--aliases", help="별칭 JSON (기본 config/site_aliases.json)")
    parser.add_argument("--json", help="결과를 이 파일에 JSON 으로 남깁니다")
    parser.add_argument("--only-open", action="store_true", help="열린 고리만 보기")
    parser.add_argument("--no-store", action="store_true", help="DB 에 저장하지 않음")
    args = parser.parse_args(argv)

    root = args.root or str(REPO_ROOT)
    aliases = one_cycle.load_aliases(args.aliases, root)[0] if args.aliases else None
    conn = db.connect(args.db or str(Path(root) / "data" / "loop_runs.db"))
    try:
        board = one_cycle.build_board(
            conn, sources=_sources(args) or None, aliases=aliases, root=root,
            store=not args.no_store,
        )
    except (ValueError, OSError) as exc:
        print(f"! {exc}", file=sys.stderr)
        return 2
    finally:
        conn.close()

    if args.json:
        target = Path(args.json).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(board, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"저장: {target}")
    if args.only_open:
        board = {**board, "sites": [site for site in board["sites"] if site.get("open_stages")]}
    print(_text_report(board))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
