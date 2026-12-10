"""폴더 감시 — 현장사진·작업내역서·현장데이터.json 이 바뀌면 알아서 반응합니다.

운영부가 쓰는 폴더를 폴링(polling)합니다. 감시 에이전트(Watchdog)를 쓰지 않고
``mtime``·크기·SHA-256 을 ``watcher_state`` 표에 남겨 비교하므로, PC 가 꺼졌다
켜져도 마지막으로 본 상태와 비교해 **놓친 변경**까지 찾습니다.

감시 대상은 ``config/watch_dirs.json`` 에 적습니다::

    {
      "interval_sec": 300,
      "hash_max_bytes": 4194304,
      "watch": [
        {"path": "현장사진", "pattern": "*.jpg", "action": "alert"},
        {"path": "작업내역서", "pattern": ["*.pdf", "*.xlsx"], "action": "alert"},
        {"path": "현장데이터.json", "action": "sync_cases"}
      ]
    }

``action``:

- ``alert``      — ``alerts`` 표에 "새 파일/변경/사라짐" 한 줄 (기본)
- ``sync_cases`` — ``scripts/sync_cases.py import <파일>`` 을 실행해 DB 에 반영
- ``case_prep``  — ``pipelines/case-publish-prep.json`` 을 백그라운드로 실행

파일을 지우지는 않습니다. 감시 폴더가 없으면 조용히 건너뜁니다.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from woocheol import db, settings

REPO_ROOT = Path(__file__).resolve().parents[1]
ACTIONS = ("alert", "sync_cases", "case_prep")
DEFAULT_HASH_MAX_BYTES = 4 * 1024 * 1024
DEFAULT_INTERVAL_S = 300
SKIP_NAMES = ("Thumbs.db", "desktop.ini", ".DS_Store")
SKIP_PREFIXES = ("~$", ".~")


@dataclass
class WatchEntry:
    """감시 한 줄 — 폴더 하나 + 파일 패턴 + 할 일."""

    key: str
    path: Path
    pattern: tuple[str, ...] = ("*",)
    recursive: bool = True
    action: str = "alert"
    label: str = ""
    ignore: tuple[str, ...] = ()


@dataclass
class Change:
    kind: str  # new · changed · removed
    entry: WatchEntry
    path: Path
    size: int = 0
    mtime: float = 0.0
    sha256: str | None = None
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "watch_key": self.entry.key,
            "path": str(self.path),
            "name": self.path.name,
            "size": self.size,
            "mtime": self.mtime,
            "sha256": self.sha256,
            "action": self.entry.action,
            "note": self.note,
        }


def _default_config() -> dict[str, Any]:
    return {
        "interval_sec": DEFAULT_INTERVAL_S,
        "hash_max_bytes": DEFAULT_HASH_MAX_BYTES,
        "watch": [
            {"key": "photos", "path": "현장사진", "pattern": ["*.jpg", "*.jpeg", "*.png"], "action": "alert"},
            {"key": "sheets", "path": "작업내역서", "pattern": ["*.pdf", "*.xlsx", "*.hwp"], "action": "alert"},
            {"key": "data", "path": "현장데이터.json", "action": "sync_cases"},
        ],
    }


def load_config(
    path: str | os.PathLike[str] | None = None, root: str | os.PathLike[str] | None = None
) -> tuple[dict[str, Any], list[str]]:
    """감시 설정을 읽고 검사합니다. (설정, 경고) 를 돌려줍니다."""
    warnings: list[str] = []
    if path:
        candidate = Path(path).expanduser()
        try:
            raw = json.loads(candidate.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"감시 설정을 읽지 못했습니다: {candidate} ({exc})") from None
    else:
        raw, warnings = settings.load_json(settings.WATCH_FILE, _default_config(), root)
    if not isinstance(raw, Mapping):
        raise ValueError("감시 설정의 최상위가 객체가 아닙니다")

    entries: list[WatchEntry] = []
    base = Path(root).expanduser() if root else REPO_ROOT
    seen: set[str] = set()
    for index, item in enumerate(raw.get("watch") or [], 1):
        if not isinstance(item, Mapping):
            warnings.append(f"watch #{index}: 객체가 아닙니다")
            continue
        raw_path = str(item.get("path") or "").strip()
        if not raw_path:
            warnings.append(f"watch #{index}: path 가 없습니다")
            continue
        target = Path(raw_path).expanduser()
        if not target.is_absolute():
            target = (base / target).resolve()
        pattern = item.get("pattern") or ["*"]
        if isinstance(pattern, str):
            pattern = [pattern]
        patterns = tuple(str(part) for part in pattern if str(part).strip()) or ("*",)
        action = str(item.get("action") or "alert").strip().lower()
        if action not in ACTIONS:
            warnings.append(f"watch #{index}: 알 수 없는 action '{action}' — alert 로 바꿉니다")
            action = "alert"
        key = str(item.get("key") or target.name or f"watch-{index}").strip()
        if key in seen:
            key = f"{key}-{index}"
        seen.add(key)
        ignore = item.get("ignore") or []
        entries.append(
            WatchEntry(
                key=key,
                path=target,
                pattern=patterns,
                recursive=bool(item.get("recursive", True)),
                action=action,
                label=str(item.get("label") or target.name),
                ignore=tuple(str(part) for part in ignore),
            )
        )
    config = {
        "interval_sec": _positive_int(raw.get("interval_sec"), DEFAULT_INTERVAL_S),
        "hash_max_bytes": _positive_int(raw.get("hash_max_bytes"), DEFAULT_HASH_MAX_BYTES),
        "watch": entries,
        "source": str(path) if path else str(settings.config_dir(root) / f"{settings.WATCH_FILE}.json"),
        "warnings": warnings,
    }
    return config, warnings


def _positive_int(value: Any, fallback: int) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return fallback
    return number if number > 0 else fallback


def _skip(name: str, extra: Iterable[str] = ()) -> bool:
    if name in SKIP_NAMES or name.startswith(SKIP_PREFIXES):
        return True
    return any(fnmatch.fnmatch(name, pattern) for pattern in extra)


def iter_files(entry: WatchEntry) -> list[Path]:
    """감시 한 줄에 해당하는 파일 목록 (정렬). 폴더가 없으면 빈 목록."""
    target = entry.path
    if target.is_file():
        return [target] if _matches(target, entry) else []
    if not target.is_dir():
        return []
    pattern = "**/*" if entry.recursive else "*"
    found: list[Path] = []
    for path in target.glob(pattern):
        if not path.is_file():
            continue
        if _skip(path.name, entry.ignore):
            continue
        if any(part in ("__pycache__", ".git") for part in path.parts):
            continue
        if _matches(path, entry):
            found.append(path)
    return sorted(found)


def _matches(path: Path, entry: WatchEntry) -> bool:
    name = path.name.lower()
    return any(fnmatch.fnmatch(name, pattern.lower()) for pattern in entry.pattern)


def signature(path: Path, hash_max_bytes: int = DEFAULT_HASH_MAX_BYTES) -> tuple[int, float, str | None]:
    """(크기, 수정시각, SHA-256). 큰 파일은 해시를 생략합니다."""
    stat = path.stat()
    digest: str | None = None
    if int(stat.st_size) <= int(hash_max_bytes):
        hasher = hashlib.sha256()
        try:
            with path.open("rb") as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    hasher.update(block)
            digest = hasher.hexdigest()
        except OSError:
            digest = None
    return int(stat.st_size), float(stat.st_mtime), digest


def scan(
    conn,
    config: Mapping[str, Any],
    *,
    hash_max_bytes: int | None = None,
) -> list[Change]:
    """마지막 상태(``watcher_state``)와 비교해 새/바뀐/사라진 파일을 찾습니다."""
    limit = int(hash_max_bytes or config.get("hash_max_bytes") or DEFAULT_HASH_MAX_BYTES)
    changes: list[Change] = []
    for entry in config.get("watch") or []:
        state = db.watcher_rows(conn, entry.key)
        current: dict[str, tuple[int, float, str | None]] = {}
        if entry.path.is_file():
            current[str(entry.path)] = signature(entry.path, limit)
        else:
            for path in iter_files(entry):
                try:
                    current[str(path)] = signature(path, limit)
                except OSError:
                    continue
        for path_text, (size, mtime, digest) in current.items():
            previous = state.get(path_text)
            change = _compare(entry, Path(path_text), size, mtime, digest, previous)
            if change is not None:
                changes.append(change)
        for path_text, previous in state.items():
            if path_text in current:
                continue
            path = Path(path_text)
            if path.exists():
                continue
            changes.append(
                Change(
                    "removed", entry, path, int(previous.get("size") or 0),
                    float(previous.get("mtime") or 0.0), previous.get("sha256"),
                    note="파일이 사라졌습니다",
                )
            )
    changes.sort(key=lambda item: (item.entry.key, item.kind, str(item.path)))
    return changes


def _compare(
    entry: WatchEntry,
    path: Path,
    size: int,
    mtime: float,
    digest: str | None,
    previous: Mapping[str, Any] | None,
) -> Change | None:
    if previous is None:
        return Change("new", entry, path, size, mtime, digest)
    old_size = int(previous.get("size") or 0)
    old_mtime = float(previous.get("mtime") or 0.0)
    old_digest = previous.get("sha256")
    if size == old_size and abs(mtime - old_mtime) < 0.001:
        return None
    if digest and old_digest and digest == old_digest and size == old_size:
        # 시각만 바뀌고 내용은 같습니다 (복사·백업 도구가 흔히 이렇게 합니다).
        return Change("changed", entry, path, size, mtime, digest, note="내용은 같고 수정시각만 바뀜")
    return Change("changed", entry, path, size, mtime, digest)


def remember(conn, changes: Sequence[Change], config: Mapping[str, Any], *, hash_max_bytes: int | None = None) -> None:
    """이번 스캔 결과를 상태 표에 반영합니다 (다음 스캔에서 다시 알리지 않게)."""
    limit = int(hash_max_bytes or config.get("hash_max_bytes") or DEFAULT_HASH_MAX_BYTES)
    for change in changes:
        if change.kind == "removed":
            db.delete_watcher_state(conn, change.entry.key, str(change.path))
            continue
        size, mtime, digest = change.size, change.mtime, change.sha256
        try:
            size, mtime, digest = signature(change.path, limit)
        except OSError:
            pass
        db.upsert_watcher_state(
            conn,
            watch_key=change.entry.key,
            path=str(change.path),
            size=size,
            mtime=mtime,
            sha256=digest,
        )


# ---------------------------------------------------------------- actions


def _run_sync_cases(argv: Sequence[str], timeout: int = 180) -> tuple[int, str, str]:
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    try:
        proc = subprocess.run(
            list(argv),
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return int(proc.returncode), proc.stdout or "", proc.stderr or ""
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", f"{type(exc).__name__}: {exc}"


def _spawn_pipeline(pipeline_name: str, db_path: Path) -> int:
    log_dir = Path(db_path).parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    from datetime import datetime

    log_file = log_dir / f"watcher-{datetime.now():%Y%m%d-%H%M%S}.log"
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with log_file.open("ab") as handle:
        proc = subprocess.Popen(
            [
                sys.executable,
                str(REPO_ROOT / "scripts" / "run_pipeline.py"),
                "run",
                str(REPO_ROOT / "pipelines" / pipeline_name),
                "--db",
                str(db_path),
            ],
            cwd=str(REPO_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            **kwargs,
        )
    return int(proc.pid)


def apply_changes(
    conn,
    changes: Sequence[Change],
    *,
    db_path: Path,
    sync_runner: Callable[[Sequence[str]], tuple[int, str, str]] | None = None,
    pipeline_spawner: Callable[[str, Path], int] | None = None,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """변경 하나마다 알림·동기화·파이프라인 실행을 하고 결과를 돌려줍니다."""
    runner = sync_runner or _run_sync_cases
    spawner = pipeline_spawner or _spawn_pipeline
    results: list[dict[str, Any]] = []
    for change in changes:
        label = change.entry.label or change.entry.key
        title = _title_for(change, label)
        outcome: dict[str, Any] = {"action": change.entry.action, "path": str(change.path)}
        if dry_run:
            outcome["skipped"] = "미리보기"
            results.append(outcome)
            continue
        severity = "warning" if change.kind == "removed" else "info"
        db.add_alert(
            conn,
            "info" if change.kind != "removed" else "error",
            title,
            message=f"{label} · {change.path.name}"
            + (f" · {change.note}" if change.note else ""),
            severity=severity,
            source=f"watcher:{change.entry.key}",
        )
        if change.kind == "removed":
            results.append(outcome)
            continue
        if change.entry.action == "sync_cases":
            if not change.path.is_file():
                continue
            argv = [
                sys.executable,
                str(REPO_ROOT / "scripts" / "sync_cases.py"),
                "import",
                str(change.path),
                "--db",
                str(db_path),
                "--json",
            ]
            code, out, err = runner(argv)
            outcome.update({"ok": code == 0, "exit_code": code, "output": (out or err)[:2000]})
            db.add_alert(
                conn,
                "completed" if code == 0 else "error",
                f"현장 데이터 동기화 {'완료' if code == 0 else '실패'} · {change.path.name}",
                message=(_first_line(out) or _first_line(err) or None),
                severity="info" if code == 0 else "critical",
                source="watcher:sync_cases",
            )
        elif change.entry.action == "case_prep":
            pid = spawner("case-publish-prep.json", Path(db_path))
            outcome.update({"ok": True, "pid": pid})
            db.add_alert(
                conn,
                "info",
                f"사례 게시 준비 검사 시작 · {change.path.name}",
                message=f"PID {pid} · pipelines/case-publish-prep.json",
                severity="info",
                source="watcher:case_prep",
            )
        results.append(outcome)
    return results


def _title_for(change: Change, label: str) -> str:
    if change.kind == "new":
        return f"새 파일 · {label} · {change.path.name}"
    if change.kind == "changed":
        return f"파일 변경 · {label} · {change.path.name}"
    return f"파일 사라짐 · {label} · {change.path.name}"


def _first_line(text: str | None) -> str | None:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()[:300]
    return None


# ---------------------------------------------------------------- one cycle


def run_once(
    conn,
    *,
    config_path: str | os.PathLike[str] | None = None,
    root: str | os.PathLike[str] | None = None,
    db_path: str | os.PathLike[str] | None = None,
    dry_run: bool = False,
    sync_runner: Callable[[Sequence[str]], tuple[int, str, str]] | None = None,
    pipeline_spawner: Callable[[str, Path], int] | None = None,
) -> dict[str, Any]:
    """한 번 스캔하고 반응합니다. 대시보드·CLI·스케줄러가 같이 씁니다."""
    config, warnings = load_config(config_path, root)
    target_db = Path(db_path).expanduser() if db_path else Path(db.default_db_path())
    run_id = db.start_run(
        conn,
        kind="sync",
        mode="watcher",
        detail={"config": config["source"], "watch": [entry.key for entry in config["watch"]]},
    )
    try:
        changes = scan(conn, config)
        results = apply_changes(
            conn,
            changes,
            db_path=target_db,
            sync_runner=sync_runner,
            pipeline_spawner=pipeline_spawner,
            dry_run=dry_run,
        )
        if not dry_run:
            remember(conn, changes, config)
        summary = {
            "ok": True,
            "dry_run": bool(dry_run),
            "run_id": run_id,
            "config": config["source"],
            "watched": [entry.key for entry in config["watch"]],
            "missing": [str(entry.path) for entry in config["watch"] if not entry.path.exists()],
            "changes": [change.as_dict() for change in changes],
            "results": results,
            "warnings": warnings,
            "counts": _counts(changes),
        }
        db.finish_run(
            conn,
            run_id,
            "completed",
            exit_code=0,
            detail={
                "changes": summary["counts"]["total"],
                "new": summary["counts"]["new"],
                "changed": summary["counts"]["changed"],
                "removed": summary["counts"]["removed"],
                "dry_run": bool(dry_run),
            },
        )
        return summary
    except Exception as exc:  # noqa: BLE001 - 실행 기록을 남기고 다시 올립니다
        db.finish_run(conn, run_id, "failed", exit_code=1, error=f"{type(exc).__name__}: {exc}")
        raise


def _counts(changes: Sequence[Change]) -> dict[str, int]:
    counts = {"new": 0, "changed": 0, "removed": 0, "total": len(changes)}
    for change in changes:
        counts[change.kind] = counts.get(change.kind, 0) + 1
    return counts


def watch_forever(
    *,
    interval: int = DEFAULT_INTERVAL_S,
    max_cycles: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
    **options: Any,
) -> dict[str, Any]:
    """``--interval`` 초마다 ``run_once`` 를 반복합니다 (Ctrl+C 까지)."""
    cycles = 0
    last: dict[str, Any] = {}
    while True:
        conn = db.connect(options.get("db_path"))
        try:
            last = run_once(conn, **options)
        finally:
            conn.close()
        cycles += 1
        if max_cycles is not None and cycles >= int(max_cycles):
            return {"ok": True, "cycles": cycles, "last": last}
        if not last.get("changes"):
            sleep(float(interval))
        else:
            sleep(2.0)
