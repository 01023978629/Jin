#!/usr/bin/env python3
"""DB 안전 복구 — 복구 전에 **현재 DB 를 자동 스냅샷** 으로 남기고 되돌립니다.

    python scripts/restore_db.py --list
    python scripts/restore_db.py --check data/backups/loop_runs-20261210-140500.db
    python scripts/restore_db.py restore data/backups/loop_runs-20261210-140500.db --yes
    python scripts/restore_db.py restore latest --yes
    python scripts/restore_db.py restore latest --yes --no-snapshot

안전장치:

- ``--yes`` 없이는 복구하지 않습니다 (현재 DB 를 덮어쓰기 때문).
- 복구 전에 ``before-restore`` 이름으로 현재 DB 를 한 번 더 백업합니다.
  ``--no-snapshot`` 은 정말 필요할 때만 (이미 백업이 확실할 때).
- 백업 파일의 ``PRAGMA integrity_check`` 와 Jin 표(``meta``/``runs``)를 먼저 확인합니다.
  깨졌거나 Jin DB 가 아니면 거절합니다 (``--force`` 로만 넘길 수 있음).
- 복구 뒤 무결성을 다시 확인하고, 스냅샷 경로를 알려 줍니다.

종료 코드: 0 성공 · 1 복구 실패 · 2 사용법·확인 필요
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import backup, db  # noqa: E402

REQUIRED_TABLES = ("meta", "runs")


class RestoreError(RuntimeError):
    """복구를 진행할 수 없을 때."""


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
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


def inspect_backup(path: str | Path) -> dict[str, Any]:
    """백업 파일 사전 점검 — 무결성·Jin 표·스키마 버전."""
    target = Path(path).expanduser()
    if not target.is_file():
        return {"ok": False, "error": f"파일이 없습니다: {target}"}
    try:
        conn = sqlite3.connect(f"file:{target.as_posix()}?mode=ro", uri=True, timeout=30)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    try:
        check = conn.execute("PRAGMA integrity_check").fetchone()
        integrity = str(check[0]) if check else "unknown"
        tables = {
            str(row["name"])
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        version = None
        if "meta" in tables:
            try:
                row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
                version = str(row[0]) if row else None
            except sqlite3.Error:
                version = None
        counts = {}
        for name in ("runs", "pipeline_steps", "sites", "cases", "alerts", "publish_queue", "approval_queue"):
            if name in tables:
                try:
                    counts[name] = int(conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
                except sqlite3.Error:
                    counts[name] = None
    except sqlite3.Error as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        conn.close()
    missing = [name for name in REQUIRED_TABLES if name not in tables]
    return {
        "ok": integrity == "ok" and not missing,
        "path": str(target),
        "name": target.name,
        "bytes": target.stat().st_size,
        "integrity": integrity,
        "schema_version": version,
        "missing_tables": missing,
        "counts": counts,
        "error": None if integrity == "ok" and not missing
        else (f"무결성 {integrity}" if integrity != "ok" else f"Jin 표가 없습니다: {', '.join(missing)}"),
    }


def pick_latest(folder: str | Path | None = None) -> Path | None:
    items = backup.list_backups(folder, limit=200)
    if not items:
        return None
    return Path(str(items[0]["path"]))


def restore(
    source: str | Path,
    *,
    db_path: str | Path | None = None,
    snapshot: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    """사전 점검 → 현재 DB 스냅샷 → 복구 → 무결성 확인."""
    path = Path(source).expanduser()
    check = inspect_backup(path)
    if not check["ok"] and not force:
        return {"ok": False, "error": check.get("error"), "check": check}
    result = backup.restore_database(path, db_path, keep_safety_copy=snapshot)
    result["check"] = check
    if result.get("restored"):
        after = inspect_backup(result["restored"])
        result["after"] = after
        result["ok"] = bool(result.get("ok")) and bool(after.get("ok"))
    return result


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="restore_db.py", description="DB 안전 복구 (스냅샷 먼저)")
    parser.add_argument("--db", help="되돌릴 DB (기본 data/loop_runs.db)")
    parser.add_argument("--out", help="백업 폴더 (기본 DB 옆 backups/)")
    parser.add_argument("--list", action="store_true", help="백업 목록")
    parser.add_argument("--check", metavar="FILE", help="백업 파일 사전 점검만")
    parser.add_argument("--force", action="store_true", help="사전 점검이 실패해도 복구")
    parser.add_argument("--no-snapshot", action="store_true", help="현재 DB 스냅샷 없이 복구 (권장하지 않음)")
    parser.add_argument("--yes", action="store_true", help="복구 확인")
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="command")
    run = sub.add_parser("restore", help="백업으로 되돌리기 (latest 가능)")
    run.add_argument("file")
    run.add_argument("--db")
    run.add_argument("--out")
    run.add_argument("--force", action="store_true")
    run.add_argument("--no-snapshot", action="store_true")
    run.add_argument("--yes", action="store_true")
    run.add_argument("--json", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _init_console()
    parser = _parser()
    args = parser.parse_args(argv)

    if args.list:
        items = backup.list_backups(args.out, limit=200)
        if args.json:
            print(json.dumps({"backups": items}, ensure_ascii=False, indent=2))
            return 0
        if not items:
            print("백업이 없습니다. `python scripts/backup_db.py` 로 먼저 백업하세요.")
            return 0
        for item in items:
            print(f"{item['name']}  {_size(int(item.get('bytes') or 0)):>8}  {item.get('created_at')}")
        print(f"합계 {len(items)}개 · {_size(backup.total_bytes(args.out))}")
        return 0

    if args.check:
        result = inspect_backup(args.check)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            mark = "✔" if result.get("ok") else "✘"
            print(f"{mark} {result.get('name')} · 무결성 {result.get('integrity')} · 스키마 {result.get('schema_version')}")
            if result.get("counts"):
                print("  " + " · ".join(f"{name} {count}" for name, count in result["counts"].items()))
            if result.get("error"):
                print(f"  {result['error']}")
        return 0 if result.get("ok") else 1

    if args.command != "restore":
        parser.print_help()
        return 2

    if args.file == "latest":
        source = pick_latest(args.out)
        if source is None:
            print("백업이 없습니다.", file=sys.stderr)
            return 2
    else:
        source = Path(args.file)
    check = inspect_backup(source)
    if not check["ok"] and not args.force:
        print(f"복구 전 점검 실패: {check.get('error')}", file=sys.stderr)
        print("  `--check` 로 확인하거나, 그래도 복구하려면 --force 를 붙이세요.", file=sys.stderr)
        return 2
    if not args.yes:
        print(
            f"복구하면 현재 DB({args.db or db.default_db_path()})를 덮어씁니다.\n"
            f"  백업: {source}\n"
            "  먼저 --check 로 확인하고, --yes 를 붙여 다시 실행하세요. (기본은 현재 DB 스냅샷을 남깁니다)",
            file=sys.stderr,
        )
        return 2
    result = restore(
        source,
        db_path=args.db,
        snapshot=not args.no_snapshot,
        force=args.force,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result.get("ok"):
        print(f"복구 완료 · {result['restored']} (무결성 {(result.get('after') or {}).get('integrity')})")
        safety = result.get("safety") or {}
        if safety.get("path"):
            print(f"  복구 전 스냅샷: {safety['path']}")
        print("  대시보드·파이프라인을 다시 시작하세요.")
    else:
        print(f"복구 실패: {result.get('error')}", file=sys.stderr)
        safety = result.get("safety") or {}
        if safety.get("path"):
            print(f"  복구 전 스냅샷은 그대로 있습니다: {safety['path']}", file=sys.stderr)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
