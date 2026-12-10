"""원클릭 환경 진단기 — PC 에서 ``git pull`` 한 직후 한 번에 점검합니다.

점검 항목:

- **프로그램**: Python 3.10+, ``git``, ``claude``, ``codex``, ``ffmpeg``, ``playwright``
- **설정 파일**: ``config/sources.local.json`` · ``config/relay.local.json`` ·
  ``config/site_aliases.local.json`` (있으면 좋고, 없으면 기본값으로 돕니다)
- **PC 경로**: 카톡봇 폴더 · 현장 앱 JSON · 만물웹 사례 목록 · 드라이브 사례 폴더
- **DB**: 스키마 버전(v4, v1~v3 는 자동으로 올라감) · 무결성
- **디스크**: 남은 공간 · **백업**: 마지막 DB 백업이 언제였는지

항목마다 상태를 셋 중 하나로 돌려줍니다.

=================  ================================================
``ok``             그대로 쓰면 됩니다
``warn``           없어도 돌지만 있으면 좋습니다 (경로·백업·선택 도구)
``fail``           이대로는 안 됩니다 (Python·git·설정 문법·DB 스키마·디스크)
=================  ================================================

``fix_hint`` 는 **그대로 복사해 실행할 수 있는 명령**입니다: PC(Windows) 기준이며,
경로는 사용자가 ``config/*.local.json`` 에 적는 자기 폴더입니다. 공개 저장소에
실제 경로는 넣지 않습니다.

    from woocheol import doctor
    report = doctor.run_doctor(".")
    report["status"], report["items"][0]

    python scripts/doctor.py --json
    python scripts/doctor.py --fix-hints
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from woocheol import db, settings

OK, WARN, FAIL = "ok", "warn", "fail"
STATUS_ORDER = {OK: 0, WARN: 1, FAIL: 2}
STATUS_LABELS = {OK: "정상", WARN: "주의", FAIL: "실패"}

#: 최소 파이썬 버전 (저장소가 쓰는 문법 기준)
MIN_PYTHON = (3, 10)

#: (id, 이름, 필수가 아닌 이유, fix_hint)
PROGRAMS: tuple[tuple[str, str, bool, str], ...] = (
    ("git", "git", True, "winget install --id Git.Git -e"),
    ("claude", "Claude Code CLI", False, "npm install -g @anthropic-ai/claude-code  →  claude auth status"),
    ("codex", "Codex CLI", False, "npm install -g @openai/codex  →  codex login status"),
    ("ffmpeg", "ffmpeg (쇼츠·영상)", False, "winget install --id Gyan.FFmpeg -e"),
)

CONFIG_FILES: tuple[tuple[str, str, bool], ...] = (
    ("sources.local.json", "카톡봇·현장앱·만물웹·사례 폴더 경로", True),
    ("relay.local.json", "릴레이 실행 명령 (claude·codex)", True),
    ("site_aliases.local.json", "현장 이름 별칭", False),
)

SOURCES_NOTE = (
    "config/sources.local.json 예시: "
    '{"kakaobot": {"path": "C:\\\\내폴더\\\\mm-kakaobot", "enabled": true}, '
    '"field_app": {"path": "C:\\\\내폴더\\\\현장데이터.json", "enabled": true}, '
    '"manmool": {"path": "C:\\\\내폴더\\\\만물웹\\\\data\\\\leak-case-index.json", "enabled": true}, '
    '"case_folders": {"path": "C:\\\\내폴더\\\\사례 작성", "enabled": true}}'
)

DEFAULT_LIMITS = {
    "disk_warn_mb": 2000,
    "disk_fail_mb": 200,
    "backup_warn_days": 7,
}


def _item(
    item_id: str,
    label: str,
    status: str,
    detail: str,
    fix_hint: str = "",
    *,
    required: bool = False,
) -> dict[str, Any]:
    return {
        "id": item_id,
        "label": label,
        "status": status,
        "detail": detail,
        "fix_hint": fix_hint,
        "required": bool(required),
    }


def _clip(text: Any, limit: int = 240) -> str:
    value = "" if text is None else str(text).replace("\n", " ").strip()
    return value if len(value) <= limit else value[: limit - 1] + "…"


def default_probe(command: list[str], timeout_s: int = 15) -> str:
    """``<cli> --version`` 첫 줄. 실패하면 빈 문자열."""
    try:
        done = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_s,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    raw = (done.stdout or b"") + (done.stderr or b"")
    text = raw.decode("utf-8", "replace").strip()
    return text.splitlines()[0][:120] if text else ""


def _playwright_status() -> tuple[bool, str]:
    try:
        found = importlib.util.find_spec("playwright") is not None
    except (ImportError, ValueError):
        found = False
    if not found:
        return False, "미설치"
    try:
        import playwright  # noqa: F401 - 설치 여부만 봅니다

        version = getattr(playwright, "__version__", "")
    except Exception:  # noqa: BLE001 - 설치가 깨진 경우도 '미설치'로 봅니다
        version = ""
    return True, f"설치됨{(' ' + version) if version else ''}"


def _check_python() -> dict[str, Any]:
    version = sys.version_info
    text = f"{version.major}.{version.minor}.{version.micro} (3.10+ 필요)"
    if (version.major, version.minor) >= MIN_PYTHON:
        return _item("python", "Python", OK, text, required=True)
    return _item(
        "python", "Python", FAIL, text,
        "winget install --id Python.Python.3.12 -e  (설치 뒤 새 창에서 다시 실행)",
        required=True,
    )


def _check_programs(
    which: Callable[[str], str | None],
    probe: Callable[[list[str]], str] | None,
    *,
    probe_versions: bool,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for program, label, required, hint in PROGRAMS:
        found = which(program)
        if not found:
            items.append(
                _item(
                    program, label, FAIL if required else WARN,
                    "PATH 에 없습니다", hint, required=required,
                )
            )
            continue
        detail = str(found)
        status = OK
        if probe is not None and probe_versions:
            printed = probe([str(found), "--version"])
            if printed:
                detail = f"{printed} · {found}"
            elif program in ("claude", "codex"):
                # 버전만 실패해도 설치·로그인 확인이 필요합니다.
                status = WARN
                detail = f"{found} (--version 실패 — 설치·로그인 확인)"
        items.append(_item(program, label, status, detail, hint, required=required))
    return items


def _check_playwright() -> dict[str, Any]:
    found, detail = _playwright_status()
    hint = "pip install playwright  →  playwright install chromium"
    if found:
        return _item("playwright", "Playwright (화면 검사)", OK, detail, hint)
    return _item("playwright", "Playwright (화면 검사)", WARN, detail, hint)


def _check_config_files(root: Path) -> list[dict[str, Any]]:
    folder = settings.config_dir(root)
    items: list[dict[str, Any]] = []
    for name, label, wanted in CONFIG_FILES:
        path = folder / name
        if not path.is_file():
            items.append(
                _item(
                    f"config:{name}", label,
                    WARN if wanted else OK,
                    f"{path.name} 없음 — {'기본값으로 돕니다' if wanted else '선택 사항, 기본 별칭으로 돕니다'}",
                    f'copy config\\{name.replace(".local", "")} config\\{name}'
                    if (folder / name.replace(".local", "")).is_file()
                    else f'New-Item -ItemType File -Force config\\{name}',
                )
            )
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            items.append(
                _item(
                    f"config:{name}", label, FAIL,
                    f"{path.name} 을 읽지 못했습니다: {_clip(exc, 120)}",
                    f"python -m json.tool config\\{name}",
                )
            )
            continue
        if not isinstance(raw, (Mapping, list)):
            items.append(
                _item(
                    f"config:{name}", label, FAIL,
                    f"{path.name} 의 최상위가 객체나 배열이 아닙니다",
                    f"config\\{name} 을 {{ }} 모양으로 고치세요",
                )
            )
            continue
        items.append(_item(f"config:{name}", label, OK, f"{path.name} 있음"))
    return items


def _source_entries(root: Path) -> tuple[dict[str, Any], list[str]]:
    raw, warnings = settings.load_json("sources", None, root)
    return (dict(raw) if isinstance(raw, Mapping) else {}), warnings


def _entry_path(entry: Any, base: Path) -> tuple[Path | None, bool]:
    value = entry.get("path") if isinstance(entry, Mapping) else entry
    enabled = bool(entry.get("enabled", True)) if isinstance(entry, Mapping) else True
    text = str(value or "").strip()
    if not text:
        return None, enabled
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = base / path
    return path, enabled


SOURCE_KEYS: tuple[tuple[str, str, str], ...] = (
    ("kakaobot", "카톡봇 폴더", "dir"),
    ("field_app", "현장 앱 JSON", "file"),
    ("manmool", "만물웹 사례 목록", "file"),
    ("case_folders", "드라이브 사례 폴더", "dir"),
)


def _check_sources(root: Path, config: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    if config is not None and isinstance(config.get("sources"), Mapping):
        raw: dict[str, Any] = dict(config["sources"])  # type: ignore[index]
    else:
        raw, _ = _source_entries(root)
    items: list[dict[str, Any]] = []
    for key, label, kind in SOURCE_KEYS:
        path, enabled = _entry_path(raw.get(key), root)
        if path is None:
            items.append(
                _item(
                    f"source:{key}", label, WARN,
                    "경로가 설정되지 않았습니다 — 이 자료원은 건너뜁니다",
                    f"config\\sources.local.json 의 {key}.path 에 실제 경로를 적으세요",
                )
            )
            continue
        exists = path.is_dir() if kind == "dir" else path.exists()
        if exists:
            items.append(_item(f"source:{key}", label, OK, str(path)))
        else:
            items.append(
                _item(
                    f"source:{key}", label, FAIL if enabled else WARN,
                    f"{path} 가 없습니다",
                    f"config\\sources.local.json 의 {key}.path 를 실제 경로로 고치거나 enabled 를 false 로 두세요",
                )
            )
    return items


def _check_db(db_path: Path) -> dict[str, Any]:
    if not db_path.exists():
        return _item(
            "db", "SQLite 기록", WARN,
            f"{db_path} 없음 — 처음 실행할 때 새로 만듭니다",
            "python scripts\\run_pipeline.py run pipelines\\site-qa-check.json",
        )
    # 먼저 **읽기만** 해서 저장된 스키마 버전을 봅니다 (진단이 DB 를 올려 버리면 안 됩니다).
    try:
        probe = sqlite3.connect(str(db_path), timeout=5)
        try:
            row = probe.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            check = probe.execute("PRAGMA quick_check").fetchone()
        finally:
            probe.close()
    except sqlite3.DatabaseError as exc:
        return _item(
            "db", "SQLite 기록", FAIL, _clip(f"{type(exc).__name__}: {exc}", 160),
            "DB 파일을 다른 폴더로 옮기고 다시 실행해 보세요 (동기화 폴더면 WAL 이 잠깁니다)",
            required=True,
        )
    integrity = str(check[0]) if check else "unknown"
    if integrity != "ok":
        return _item(
            "db", "SQLite 기록", FAIL, f"무결성 검사: {integrity}",
            "python scripts\\backup_db.py  →  옛 DB 를 보관하고 data\\loop_runs.db 를 새로 만드세요",
            required=True,
        )
    version = str(row[0]) if row else None
    if version is None:
        return _item(
            "db", "SQLite 기록", WARN,
            f"스키마 정보가 없습니다 — 열면 v{db.SCHEMA_VERSION} 로 새로 만듭니다",
            "python scripts\\backup_db.py  (기존 파일을 보관한 뒤 다시 실행)",
            required=True,
        )
    detail = f"스키마 v{version} · {db_path.name} · 무결성 ok"
    if version == db.SCHEMA_VERSION:
        return _item("db", "SQLite 기록", OK, detail, required=True)
    if version in db.MIGRATABLE_VERSIONS:
        return _item(
            "db", "SQLite 기록", WARN,
            f"스키마 v{version} — 열면 v{db.SCHEMA_VERSION} 로 자동으로 올라갑니다 (기존 행 보존)",
            "python scripts\\backup_db.py  (올리기 전에 백업)",
            required=True,
        )
    return _item(
        "db", "SQLite 기록", FAIL,
        f"스키마 v{version} 는 이 코드(v{db.SCHEMA_VERSION})와 맞지 않습니다",
        "python scripts\\backup_db.py  →  data\\loop_runs.db 를 새로 만드세요",
        required=True,
    )


def _check_disk(
    root: Path,
    disk_usage: Callable[[Any], Any] | None,
    limits: Mapping[str, int],
) -> dict[str, Any]:
    try:
        usage = (disk_usage or shutil.disk_usage)(root)
    except OSError as exc:
        return _item(
            "disk", "디스크 여유", FAIL, _clip(f"폴더를 확인하지 못했습니다: {exc}", 120),
            "--root 에 저장소 폴더를 지정하거나, 폴더가 있는지 확인하세요",
            required=True,
        )
    free_mb = int(getattr(usage, "free", 0) // (1024 * 1024))
    warn_mb = int(limits.get("disk_warn_mb", DEFAULT_LIMITS["disk_warn_mb"]))
    fail_mb = int(limits.get("disk_fail_mb", DEFAULT_LIMITS["disk_fail_mb"]))
    detail = f"남은 공간 {free_mb:,}MB"
    hint = "Windows 설정 → 저장 공간에서 임시 파일·옛 백업을 정리하세요"
    if free_mb < fail_mb:
        return _item("disk", "디스크 여유", FAIL, detail, hint, required=True)
    if free_mb < warn_mb:
        return _item("disk", "디스크 여유", WARN, detail, hint)
    return _item("disk", "디스크 여유", OK, detail)


def _check_backup(
    root: Path,
    *,
    limits: Mapping[str, int],
    now: datetime | None = None,
) -> dict[str, Any]:
    folder = Path(root) / "data" / "backups"
    newest: tuple[float, Path] | None = None
    if folder.is_dir():
        for path in folder.iterdir():
            if not path.is_file() or path.suffix.lower() in (".tmp", ".wal", ".json"):
                continue
            try:
                stamp = path.stat().st_mtime
            except OSError:
                continue
            if newest is None or stamp > newest[0]:
                newest = (stamp, path)
    if newest is None:
        return _item(
            "backup", "DB 백업", WARN,
            "백업이 아직 없습니다",
            "python scripts\\backup_db.py",
        )
    moment = datetime.fromtimestamp(newest[0]).astimezone()
    age_days = ((now or datetime.now().astimezone()) - moment).days
    warn_days = int(limits.get("backup_warn_days", DEFAULT_LIMITS["backup_warn_days"]))
    detail = f"마지막 백업 {moment:%Y-%m-%d %H:%M} ({age_days}일 전) · {newest[1].name}"
    if age_days > warn_days:
        return _item("backup", "DB 백업", WARN, detail, "python scripts\\backup_db.py")
    return _item("backup", "DB 백업", OK, detail)


def summarize(items: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """항목 목록 → 상태별 개수와 전체 상태."""
    counts = {OK: 0, WARN: 0, FAIL: 0}
    worst = OK
    for item in items:
        status = str(item.get("status") or OK)
        if status not in counts:
            status = WARN
        counts[status] += 1
        if STATUS_ORDER[status] > STATUS_ORDER[worst]:
            worst = status
    return {
        "status": worst,
        "counts": counts,
        "ok": worst != FAIL,
        "label": STATUS_LABELS[worst],
    }


def run_doctor(
    root: str | os.PathLike[str] | None = None,
    config: Mapping[str, Any] | None = None,
    *,
    db_path: str | os.PathLike[str] | None = None,
    which: Callable[[str], str | None] | None = None,
    probe: Callable[[list[str]], str] | None = None,
    probe_versions: bool = True,
    disk_usage: Callable[[Any], Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """설정 폴더·PC 경로·DB·디스크를 한 번에 점검합니다.

    ``config`` 로 항목별 설정을 덮을 수 있습니다::

        {"limits": {"disk_warn_mb": 2000}, "sources": {...}, "skip": ["ffmpeg"]}
    """
    base = Path(root).expanduser() if root else settings.REPO_ROOT
    raw_config = dict(config or {})
    limits = {**DEFAULT_LIMITS, **dict(raw_config.get("limits") or {})}
    skip = {str(item) for item in (raw_config.get("skip") or [])}
    target_db = (
        Path(db_path).expanduser()
        if db_path
        else Path(raw_config.get("db_path") or (base / "data" / db.DEFAULT_DB_NAME))
    )

    items: list[dict[str, Any]] = []
    if "python" not in skip:
        items.append(_check_python())
    if "programs" not in skip:
        items.extend(
            _check_programs(
                which or shutil.which,
                probe,
                probe_versions=probe_versions and probe is not None,
            )
        )
    if "playwright" not in skip:
        items.append(_check_playwright())
    if "config" not in skip:
        items.extend(_check_config_files(base))
    if "sources" not in skip:
        items.extend(_check_sources(base, raw_config if raw_config else None))
    if "db" not in skip:
        items.append(_check_db(target_db))
    if "disk" not in skip:
        items.append(_check_disk(base, disk_usage, limits))
    if "backup" not in skip:
        items.append(_check_backup(base, limits=limits, now=now))
    if skip:
        items = [item for item in items if item["id"] not in skip]

    summary = summarize(items)
    warnings = [str(item) for item in (raw_config.get("warnings") or [])]
    return {
        **summary,
        "items": items,
        "fix_hints": [
            {"id": item["id"], "label": item["label"], "command": item["fix_hint"]}
            for item in items
            if item["status"] != OK and item.get("fix_hint")
        ],
        "notes": [SOURCES_NOTE],
        "root": str(base),
        "db": str(target_db),
        "warnings": warnings,
        "at": db.now_iso(),
    }


def format_lines(report: Mapping[str, Any], *, only_problems: bool = False) -> list[str]:
    """사람이 읽는 줄 목록 (CLI·로그용)."""
    marks = {OK: "✔", WARN: "!", FAIL: "✘"}
    lines = [f"환경 점검 — {report.get('label')} (정상 {report['counts'][OK]} · 주의 {report['counts'][WARN]} · 실패 {report['counts'][FAIL]})"]
    for item in report.get("items") or []:
        if only_problems and item.get("status") == OK:
            continue
        mark = marks.get(str(item.get("status")), "·")
        lines.append(f"  {mark} {item.get('label'):<24} {item.get('detail')}")
        if item.get("fix_hint") and item.get("status") != OK:
            lines.append(f"      → {item['fix_hint']}")
    return lines
