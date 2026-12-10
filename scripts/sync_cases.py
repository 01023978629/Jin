#!/usr/bin/env python3
"""현장·사례 JSON ↔ SQLite 동기화.

운영부의 ``현장데이터.json`` 같은 파일을 읽어 ``sites`` · ``cases`` 표에 넣거나,
표 내용을 같은 모양의 JSON 으로 내보냅니다. **지우지는 않습니다** — 파일에서 빠진
항목도 DB 에는 그대로 남습니다. 잘못된 항목이 하나라도 있으면 아무것도 쓰지 않습니다.

    python scripts/sync_cases.py import 현장데이터.json --dry-run
    python scripts/sync_cases.py import 현장데이터.json
    python scripts/sync_cases.py export 현장데이터.json
    python scripts/sync_cases.py stats

파일 형식::

    {
      "sites": [
        {"key": "s1", "name": "둔산동 현장", "address": "…", "status": "active",
         "contact": "…", "notes": "…"}
      ],
      "cases": [
        {"key": "c1", "site_key": "s1", "title": "욕실 방수", "work_type": "방수",
         "work_date": "2026-11-20", "status": "draft", "notes": "…",
         "photos": [{"file": "before1.jpg", "phase": "before"}]}
      ]
    }

종료 코드: 0 성공 · 1 검증 오류 · 2 사용법·파일 오류
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db  # noqa: E402

MAX_FILE_BYTES = 20 * 1024 * 1024


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def load_payload(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ValueError(f"파일이 없습니다: {path}")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"파일이 너무 큽니다 (20MB 초과): {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"JSON 을 읽지 못했습니다: {exc}") from None
    if not isinstance(payload, Mapping):
        raise ValueError("최상위가 객체여야 합니다")
    if not isinstance(payload.get("sites") or [], list) or not isinstance(payload.get("cases") or [], list):
        raise ValueError("sites · cases 는 배열이어야 합니다")
    return dict(payload)


def validate(payload: Mapping[str, Any], conn) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """쓰기 전에 전부 검사합니다. (사이트, 사례, 오류) 를 돌려줍니다."""
    errors: list[str] = []
    sites: list[dict[str, Any]] = []
    cases: list[dict[str, Any]] = []
    seen_sites: set[str] = set()
    seen_cases: set[str] = set()

    for index, item in enumerate(payload.get("sites") or [], 1):
        if not isinstance(item, Mapping):
            errors.append(f"사이트 #{index}: 객체가 아닙니다")
            continue
        key = str(item.get("site_key") or item.get("key") or "").strip()
        name = str(item.get("name") or "").strip()
        if not key:
            errors.append(f"사이트 #{index}: key(site_key) 가 없습니다")
            continue
        if key in seen_sites:
            errors.append(f"사이트 {key}: 파일 안에서 key 가 중복됩니다")
            continue
        if not name:
            errors.append(f"사이트 {key}: name 이 없습니다")
            continue
        status = str(item.get("status") or "active")
        if status not in db.SITE_STATUSES:
            errors.append(f"사이트 {key}: 알 수 없는 status '{status}'")
            continue
        seen_sites.add(key)
        sites.append(
            {
                "site_key": key,
                "name": name,
                "address": _optional(item.get("address")),
                "contact": _optional(item.get("contact")),
                "status": status,
                "notes": _optional(item.get("notes")),
                "data": item.get("data") if isinstance(item.get("data"), Mapping) else None,
            }
        )

    known_sites = set(seen_sites)
    for row in conn.execute("SELECT site_key FROM sites"):
        known_sites.add(row["site_key"])

    for index, item in enumerate(payload.get("cases") or [], 1):
        if not isinstance(item, Mapping):
            errors.append(f"사례 #{index}: 객체가 아닙니다")
            continue
        key = str(item.get("case_key") or item.get("key") or "").strip()
        title = str(item.get("title") or "").strip()
        if not key:
            errors.append(f"사례 #{index}: key(case_key) 가 없습니다")
            continue
        if key in seen_cases:
            errors.append(f"사례 {key}: 파일 안에서 key 가 중복됩니다")
            continue
        if len(title) < 2:
            errors.append(f"사례 {key}: title 이 비었거나 너무 짧습니다")
            continue
        site_key = _optional(item.get("site_key"))
        if site_key and site_key not in known_sites:
            errors.append(f"사례 {key}: 없는 현장을 가리킵니다 (site_key={site_key})")
            continue
        status = str(item.get("status") or "draft")
        if status not in db.CASE_STATUSES:
            errors.append(f"사례 {key}: 알 수 없는 status '{status}'")
            continue
        photos = item.get("photos") if isinstance(item.get("photos"), list) else []
        try:
            photo_count = int(item.get("photo_count") or 0)
        except (TypeError, ValueError):
            photo_count = 0
        if photos:
            photo_count = len(photos)
        seen_cases.add(key)
        cases.append(
            {
                "case_key": key,
                "site_key": site_key,
                "title": title,
                "work_type": _optional(item.get("work_type")),
                "work_date": _optional(item.get("work_date") or item.get("date")),
                "status": status,
                "notes": _optional(item.get("notes")),
                "photo_count": photo_count,
                "data": item.get("data") if isinstance(item.get("data"), Mapping) else None,
            }
        )
    return sites, cases, errors


def _optional(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def cmd_import(args: argparse.Namespace) -> int:
    path = Path(args.file).expanduser()
    try:
        payload = load_payload(path)
    except ValueError as exc:
        print(f"sync_cases: {exc}", file=sys.stderr)
        return 2

    conn = db.connect(args.db)
    try:
        sites, cases, errors = validate(payload, conn)
        if errors:
            print(f"검증 오류 {len(errors)}건 — 아무것도 쓰지 않았습니다.", file=sys.stderr)
            for error in errors:
                print(f"  - {error}", file=sys.stderr)
            return 1

        existing_sites = {row["site_key"] for row in conn.execute("SELECT site_key FROM sites")}
        existing_cases = {row["case_key"] for row in conn.execute("SELECT case_key FROM cases")}
        created_sites = sum(1 for item in sites if item["site_key"] not in existing_sites)
        created_cases = sum(1 for item in cases if item["case_key"] not in existing_cases)

        if not args.dry_run:
            for item in sites:
                db.upsert_site(conn, **item)
            for item in cases:
                db.upsert_case(conn, **item)
            if created_sites or created_cases:
                db.add_alert(
                    conn,
                    "info",
                    f"현장 데이터 동기화 · 현장 {len(sites)}건 · 사례 {len(cases)}건",
                    message=f"새로 추가 {created_sites + created_cases}건 · {path.name}",
                    severity="info",
                    source="sync_cases",
                )

        summary = {
            "ok": True,
            "dry_run": bool(args.dry_run),
            "file": str(path),
            "sites": len(sites),
            "cases": len(cases),
            "created_sites": created_sites,
            "created_cases": created_cases,
            "updated_sites": len(sites) - created_sites,
            "updated_cases": len(cases) - created_cases,
        }
        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            prefix = "미리보기" if args.dry_run else "동기화 완료"
            print(
                f"{prefix} · 현장 {len(sites)}건(새 {created_sites}) · "
                f"사례 {len(cases)}건(새 {created_cases})"
            )
            print(f"  파일: {path}")
            if args.dry_run:
                print("  쓰지 않았습니다. 실제 반영은 --dry-run 없이 실행하세요.")
        return 0
    finally:
        conn.close()


def cmd_export(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    try:
        sites = db.list_sites(conn, limit=10000)
        cases = db.list_cases(conn, limit=10000)
    finally:
        conn.close()

    def site_out(item: Mapping[str, Any]) -> dict[str, Any]:
        out = {
            "key": item["site_key"],
            "name": item["name"],
            "status": item["status"],
        }
        for field in ("address", "contact", "notes"):
            if item.get(field):
                out[field] = item[field]
        if item.get("data"):
            out["data"] = item["data"]
        return out

    def case_out(item: Mapping[str, Any]) -> dict[str, Any]:
        out = {
            "key": item["case_key"],
            "title": item["title"],
            "status": item["status"],
            "photo_count": item.get("photo_count") or 0,
            "photos": [],
        }
        for field in ("site_key", "work_type", "work_date", "notes"):
            if item.get(field):
                out[field] = item[field]
        if item.get("data"):
            out["data"] = item["data"]
        return out

    payload = {
        "exported_at": db.now_iso(),
        "sites": [site_out(item) for item in sites],
        "cases": [case_out(item) for item in cases],
    }
    if args.file == "-":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    path = Path(args.file).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.json:
        print(json.dumps({"ok": True, "file": str(path), "sites": len(sites), "cases": len(cases)}, ensure_ascii=False))
    else:
        print(f"내보냈습니다 · 현장 {len(sites)}건 · 사례 {len(cases)}건 → {path}")
        print("  이 파일에는 현장 주소·연락처가 들어 있습니다. 공개 저장소에 커밋하지 마세요.")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    try:
        counts = db.counts(conn)
        sites = db.list_sites(conn, limit=5)
        cases = db.list_cases(conn, limit=5)
    finally:
        conn.close()
    if args.json:
        print(json.dumps({"counts": counts, "sites": sites, "cases": cases}, ensure_ascii=False, indent=2))
        return 0
    print(f"현장 {counts['sites']}건 · 사례 {counts['cases']}건 · 실행 {counts['runs']}건")
    for site in sites:
        print(f"  현장 {site['site_key']} · {site['name']} ({site['status']})")
    for case in cases:
        print(f"  사례 {case['case_key']} · {case['title']} ({case['status']})")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    _init_console()
    parser = argparse.ArgumentParser(prog="sync_cases.py", description="현장·사례 JSON ↔ SQLite")
    sub = parser.add_subparsers(dest="command", required=True)

    imp = sub.add_parser("import", help="JSON 을 DB 로 (추가·갱신, 삭제 없음)")
    imp.add_argument("file")
    imp.add_argument("--db")
    imp.add_argument("--dry-run", action="store_true", help="검사만 하고 쓰지 않습니다")
    imp.add_argument("--json", action="store_true")

    exp = sub.add_parser("export", help="DB 를 JSON 으로")
    exp.add_argument("file", help="출력 경로 ('-' 면 표준출력)")
    exp.add_argument("--db")
    exp.add_argument("--json", action="store_true")

    stats = sub.add_parser("stats", help="건수와 최근 항목만 보기")
    stats.add_argument("--db")
    stats.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "import":
            return cmd_import(args)
        if args.command == "export":
            return cmd_export(args)
        return cmd_stats(args)
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
