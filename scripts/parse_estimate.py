#!/usr/bin/env python3
"""공사내역서 · 견적서 읽기 — .xlsx · .csv · .json → ``sites`` · ``cases``.

    python scripts/parse_estimate.py 작업내역서/견적서.xlsx --dry-run
    python scripts/parse_estimate.py 작업내역서/견적서.xlsx
    python scripts/parse_estimate.py 내역.csv --sheet 내역서 --json
    python scripts/parse_estimate.py 내역.json --site-key s1 --case-key c1

- ``.xlsx`` 는 표준 라이브러리(zipfile + ElementTree)로 셀을 직접 읽습니다.
- 현장명·날짜·품목(품명·규격·수량·단가·금액)·합계를 뽑아 보여 주고,
  ``--dry-run`` 이면 무엇이 만들어질지만 확인합니다.
- 실제 실행은 키 기준 **추가·갱신만** 합니다 (지우지 않음).
- ``runs`` 에 kind=``estimate`` 한 줄을 남깁니다.

종료 코드: 0 완료 · 1 읽기·반영 실패 · 2 사용법·파일 오류
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db, estimate_parser  # noqa: E402


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def _money(value) -> str:
    if value is None:
        return "-"
    try:
        return f"{int(round(float(value))):,}원"
    except (TypeError, ValueError):
        return str(value)


def _number(value) -> str:
    if value is None:
        return "-"
    if float(value).is_integer():
        return str(int(value))
    return f"{float(value):g}"


def main(argv: list[str] | None = None) -> int:
    _init_console()
    parser = argparse.ArgumentParser(
        prog="parse_estimate.py", description="공사내역서 · 견적서(.xlsx · .csv · .json) 읽기"
    )
    parser.add_argument("file", help="내역서 파일")
    parser.add_argument("--sheet", help="xlsx 시트 이름 또는 번호 (기본 첫 시트)")
    parser.add_argument("--dry-run", action="store_true", help="DB 에 쓰지 않고 미리보기만")
    parser.add_argument("--site-key", help="현장 키 직접 지정")
    parser.add_argument("--case-key", help="사례 키 직접 지정")
    parser.add_argument("--status", default="draft", choices=("draft", "ready", "published"))
    parser.add_argument("--db", help="SQLite 경로 (기본 data/loop_runs.db)")
    parser.add_argument("--no-record", action="store_true", help="DB 에 실행 기록을 남기지 않음")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 으로 출력")
    args = parser.parse_args(argv)

    path = Path(args.file).expanduser()
    if not path.is_file():
        print(f"파일이 없습니다: {path}", file=sys.stderr)
        return 2
    if path.suffix.lower() not in estimate_parser.EXTENSIONS:
        print(
            "지원하지 않는 형식입니다: "
            f"{path.suffix or '(확장자 없음)'} (.xlsx · .csv · .json)",
            file=sys.stderr,
        )
        return 2

    try:
        estimate = estimate_parser.parse_estimate(path, sheet=args.sheet)
    except estimate_parser.EstimateError as exc:
        print(f"읽지 못했습니다: {exc}", file=sys.stderr)
        return 1

    conn = None
    try:
        if not args.no_record:
            conn = db.connect(args.db)
        result = estimate_parser.run_import(
            conn,
            estimate,
            dry_run=args.dry_run,
            site_key=args.site_key,
            case_key=args.case_key,
            status=args.status,
            record=not args.no_record,
        )
    except estimate_parser.EstimateError as exc:
        print(f"가져오지 못했습니다: {exc}", file=sys.stderr)
        return 1
    finally:
        if conn is not None:
            conn.close()

    if args.json:
        print(json.dumps({"estimate": estimate.as_dict(), "import": result}, ensure_ascii=False, indent=2, default=str))
        return 0

    print(f"내역서 · {path.name}" + (f" · 시트 {estimate.sheet}" if estimate.sheet else ""))
    print(f"  현장명  {estimate.site_name or '(찾지 못함)'}")
    print(f"  날짜    {estimate.date or '-'}")
    print(f"  공종    {estimate.work_type or '-'}")
    for item in estimate.items:
        spec = f" [{item.spec}]" if item.spec else ""
        unit = f" {item.unit}" if item.unit else ""
        print(
            f"    - {item.name}{spec} · {_number(item.qty)}{unit} × {_money(item.unit_price)}"
            f" = {_money(item.amount)}"
        )
    print(f"  품목 {len(estimate.items)}건 · 품목 금액 {_money(estimate.items_total)}")
    print(
        f"  소계 {_money(estimate.subtotal)} · 부가세 {_money(estimate.vat)} · "
        f"합계 {_money(estimate.total)}"
    )
    for warning in estimate.warnings:
        print(f"  주의: {warning}")

    before = "미리보기" if result["dry_run"] else "반영"
    print(
        f"{before} · 현장 {result['site_key']} ({'새로 만듦' if result['site']['created'] else '갱신'})"
        f" · 사례 {result['case_key']} ({'새로 만듦' if result['case']['created'] else '갱신'})"
    )
    if result["dry_run"]:
        print("  DB 에는 쓰지 않았습니다. 실제로 반영하려면 --dry-run 을 빼고 다시 실행하세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
