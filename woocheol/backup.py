"""SQLite 온라인 백업 · 복원 · 오래된 백업 정리.

``sqlite3.Connection.backup()`` 을 쓰므로 **대시보드나 파이프라인이 DB 를 쓰는 중에도**
안전하게 복사할 수 있습니다 (파일 복사처럼 깨지지 않습니다). 백업은 원본과 같은
폴더의 ``data/backups/`` 에 쌓고, 기본 14개만 남기고 오래된 것부터 지웁니다.

    from woocheol import backup
    backup.backup_database("data/loop_runs.db")
    backup.list_backups()
    backup.restore_database("data/backups/loop_runs-20261210-140500.db",
                            "data/loop_runs.db")

파일 이름에는 만든 시각이 들어가고, 같은 이름이 있으면 ``-2`` 를 붙입니다.
지우기는 **이 모듈이 만든 이름 규칙**(``loop_runs-*.db``)에 맞는 파일만 합니다.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

DEFAULT_KEEP = 14
PREFIX = "loop_runs"
BACKUP_DIR_NAME = "backups"
CONFIG_PREFIX = "config"


def default_backup_dir(db_path: str | os.PathLike[str] | None = None) -> Path:
    """기본 백업 폴더 — DB 옆의 ``backups/``."""
    if db_path:
        return Path(db_path).expanduser().parent / BACKUP_DIR_NAME
    return Path(__file__).resolve().parents[1] / "data" / BACKUP_DIR_NAME


def _safe_label(label: str | None) -> str:
    if not label:
        return ""
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in str(label))
    return "-" + cleaned.strip("-")[:40] if cleaned.strip("-") else ""


def backup_filename(label: str | None = None, stamp: datetime | None = None) -> str:
    stamp = stamp or datetime.now()
    return f"{PREFIX}-{stamp:%Y%m%d-%H%M%S}{_safe_label(label)}.db"


def _unique_path(folder: Path, name: str) -> Path:
    path = folder / name
    index = 2
    while path.exists():
        path = folder / f"{Path(name).stem}-{index}{Path(name).suffix}"
        index += 1
    return path


def backup_database(
    db_path: str | os.PathLike[str] | None = None,
    backup_dir: str | os.PathLike[str] | None = None,
    *,
    keep: int = DEFAULT_KEEP,
    label: str | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    """DB 를 백업하고 결과를 돌려줍니다. 실패하면 ``ok=False`` 와 이유를 담습니다."""
    source_path = Path(db_path).expanduser() if db_path else _default_db()
    if not source_path.exists():
        return {"ok": False, "error": f"DB 파일이 없습니다: {source_path}"}
    folder = Path(backup_dir).expanduser() if backup_dir else default_backup_dir(source_path)
    folder.mkdir(parents=True, exist_ok=True)
    target = _unique_path(folder, backup_filename(label))

    try:
        # 원본을 읽기 전용으로 열어 백업합니다 (WAL 내용도 함께 반영됨).
        uri = f"file:{source_path.as_posix()}?mode=ro"
        source_conn = sqlite3.connect(uri, uri=True, timeout=30)
        try:
            dest_conn = sqlite3.connect(str(target), timeout=30)
            try:
                source_conn.backup(dest_conn)
                check = dest_conn.execute("PRAGMA integrity_check").fetchone()
                integrity = str(check[0]) if check else "unknown"
            finally:
                dest_conn.close()
        finally:
            source_conn.close()
    except sqlite3.Error as exc:
        target.unlink(missing_ok=True)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    if integrity != "ok":
        target.unlink(missing_ok=True)
        return {"ok": False, "error": f"백업 무결성 검사 실패: {integrity}"}

    size = target.stat().st_size
    removed = rotate(folder, keep=keep)
    result = {
        "ok": True,
        "path": str(target),
        "name": target.name,
        "bytes": size,
        "label": label or None,
        "source": source or str(source_path),
        "integrity": integrity,
        "removed": [str(item) for item in removed],
        "kept": max(1, int(keep)),
    }
    _record(result, "db", db_path=source_path)
    return result


def _default_db() -> Path:
    return Path(__file__).resolve().parents[1] / "data" / "loop_runs.db"


def rotate(folder: str | os.PathLike[str], *, keep: int = DEFAULT_KEEP) -> list[Path]:
    """``loop_runs-*.db`` 중 최신 ``keep`` 개만 남깁니다."""
    folder = Path(folder)
    keep = max(1, int(keep))
    files = sorted(
        (path for path in folder.glob(f"{PREFIX}-*.db") if path.is_file()),
        key=lambda path: (path.stat().st_mtime, path.name),
        reverse=True,
    )
    removed: list[Path] = []
    for path in files[keep:]:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            continue
    return removed


def list_backups(
    backup_dir: str | os.PathLike[str] | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    """백업 폴더의 파일 목록 (최신순)."""
    folder = Path(backup_dir).expanduser() if backup_dir else default_backup_dir()
    if not folder.is_dir():
        return []
    items = [path for path in folder.glob(f"{PREFIX}-*.db") if path.is_file()]
    items.sort(key=lambda path: (path.stat().st_mtime, path.name), reverse=True)
    result = []
    for path in items[: int(limit)]:
        stat = path.stat()
        result.append(
            {
                "name": path.name,
                "path": str(path),
                "bytes": stat.st_size,
                "created_at": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds"),
            }
        )
    return result


def restore_database(
    backup_path: str | os.PathLike[str],
    db_path: str | os.PathLike[str] | None = None,
    *,
    keep_safety_copy: bool = True,
) -> dict[str, Any]:
    """백업 파일을 DB 자리로 되돌립니다. 먼저 현재 DB 를 한 번 더 백업합니다."""
    source = Path(backup_path).expanduser()
    if not source.is_file():
        return {"ok": False, "error": f"백업 파일이 없습니다: {source}"}
    target = Path(db_path).expanduser() if db_path else _default_db()
    target.parent.mkdir(parents=True, exist_ok=True)
    safety: dict[str, Any] | None = None
    if keep_safety_copy and target.exists():
        safety = backup_database(target, label="before-restore", source="restore")
        if not safety.get("ok"):
            return {"ok": False, "error": f"되돌리기 전 백업 실패: {safety.get('error')}"}
    try:
        source_conn = sqlite3.connect(str(source), timeout=30)
        try:
            dest_conn = sqlite3.connect(str(target), timeout=30)
            try:
                source_conn.backup(dest_conn)
                check = dest_conn.execute("PRAGMA integrity_check").fetchone()
                integrity = str(check[0]) if check else "unknown"
            finally:
                dest_conn.close()
        finally:
            source_conn.close()
    except sqlite3.Error as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "safety": safety}
    return {
        "ok": integrity == "ok",
        "restored": str(target),
        "from": str(source),
        "integrity": integrity,
        "safety": safety,
    }


# ---------------------------------------------------------------- config


def config_snapshot(
    config_dir: str | os.PathLike[str],
    backup_dir: str | os.PathLike[str] | None = None,
    *,
    keep: int = DEFAULT_KEEP,
    db_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """``config/*.json`` 을 한 폴더에 복사해 둡니다 (업그레이드 전 설정 보관)."""
    source = Path(config_dir).expanduser()
    if not source.is_dir():
        return {"ok": True, "skipped": "config 폴더가 없습니다", "files": []}
    files = sorted(path for path in source.glob("*.json") if path.is_file())
    if not files:
        return {"ok": True, "skipped": "config 에 JSON 파일이 없습니다", "files": []}
    folder = Path(backup_dir).expanduser() if backup_dir else source.parent / "data" / BACKUP_DIR_NAME
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now()
    target = _unique_path(folder, f"{CONFIG_PREFIX}-{stamp:%Y%m%d-%H%M%S}")
    target.mkdir(parents=True, exist_ok=True)
    copied = []
    for path in files:
        destination = target / path.name
        shutil.copy2(path, destination)
        copied.append(str(destination))
    rotate_configs(folder, keep=keep)
    result = {"ok": True, "path": str(target), "files": copied, "bytes": sum(Path(p).stat().st_size for p in copied)}
    _record(result, "config", db_path=db_path)
    return result


def rotate_configs(folder: str | os.PathLike[str], *, keep: int = DEFAULT_KEEP) -> list[Path]:
    folder = Path(folder)
    dirs = sorted(
        (path for path in folder.glob(f"{CONFIG_PREFIX}-*") if path.is_dir()),
        key=lambda path: (path.stat().st_mtime, path.name),
        reverse=True,
    )
    removed: list[Path] = []
    for path in dirs[max(1, int(keep)):]:
        try:
            shutil.rmtree(path)
            removed.append(path)
        except OSError:
            continue
    return removed


# ---------------------------------------------------------------- DB 기록


def _record(result: dict[str, Any], kind: str, db_path: str | os.PathLike[str] | None = None) -> None:
    """가능하면 ``backups`` 표에도 한 줄 남깁니다 (DB 가 없거나 잠겼으면 넘어감)."""
    try:
        from woocheol import db

        conn = db.connect(db_path)
    except Exception:  # noqa: BLE001 - 기록 실패가 백업 자체를 막지 않게
        return
    try:
        db.add_backup(
            conn,
            result.get("path") or "",
            size=int(result.get("bytes") or 0),
            label=result.get("label"),
            kind=kind,
            source=result.get("source") or "backup",
        )
    except Exception:  # noqa: BLE001
        pass
    finally:
        conn.close()


def total_bytes(folder: str | os.PathLike[str] | None = None) -> int:
    folder = Path(folder).expanduser() if folder else default_backup_dir()
    if not folder.is_dir():
        return 0
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def iter_backup_files(folder: str | os.PathLike[str] | None = None) -> Iterable[Path]:
    root = Path(folder).expanduser() if folder else default_backup_dir()
    if not root.is_dir():
        return []
    return sorted(path for path in root.glob(f"{PREFIX}-*.db") if path.is_file())
