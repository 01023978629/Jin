"""카톡봇 양방향 안전 브리지 — ``codex_todo.json`` 을 서로 해치지 않고 주고받습니다.

카톡봇은 네이버 올리기 같은 일을 ``codex_todo.json`` 에 적어 두고, Jin 은 그 일을
``work_queue`` 로 가져와 코덱스에게 맡깁니다. 반대로 Jin 이 끝낸 일은 그 파일에
**완료 표시만** 다시 적습니다.

안전 규칙:

- **읽기 → 흡수**: 아직 안 끝난 항목만 가져옵니다. ``dedup_key`` 가 ``kakaobot:<id>``
  라서 같은 항목을 여러 번 흡수해도 일감은 하나입니다.
- **쓰기 → 반영**: 원본을 먼저 ``codex_todo.json.bak-YYYYmmdd-HHMMSS`` 로 복사하고,
  임시 파일에 쓴 뒤 ``os.replace`` 로 원자적 교체합니다. 기존 필드·순서·``nextId``·
  ID 형식은 그대로 둡니다.
- **모르면 손대지 않습니다**: 깨진 JSON, 목록이 아닌 ``items``, ID 가 없는 항목,
  ID 가 겹치는 항목이면 덮어쓰지 않고 경고만 남깁니다.

    from woocheol import kakaobot_bridge
    result = kakaobot_bridge.sync(conn, "codex_todo.json")
    result["absorbed"], result["reflected"], result["warnings"]
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

from woocheol import db, work_queue

#: 이미 끝난 것으로 보는 상태 (흡수하지 않음)
CLOSED_STATUSES = ("done", "dropped", "cancelled", "canceled")
#: 완료 표시를 다시 적을 때 남기는 말
DONE_NOTE = "Jin 완료"

#: 글 → 일 종류. 앞에서부터 먼저 맞는 것을 씁니다.
KIND_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("네이버 블로그", "블로그"), "naver_blog"),
    (("네이버 클립", "클립"), "naver_clip"),
    (("플레이스",), "naver_place"),
    (("당근",), "danggeun_post"),
    (("메타", "인스타"), "meta_post"),
    (("스레드",), "threads_post"),
)


class BridgeError(ValueError):
    """파일 형식이 예상과 다를 때 (덮어쓰지 않음)."""


def detect_kind(text: Any) -> str:
    """할 일 글 → ``work_queue`` 종류 (모르면 ``other``)."""
    value = str(text or "")
    for words, kind in KIND_RULES:
        if any(word in value for word in words):
            return kind
    return "other"


def _load_raw(path: Path) -> dict[str, Any]:
    """파일을 **있는 그대로** 읽습니다 (순서 보존을 위해 dict 사용)."""
    if not path.is_file():
        raise FileNotFoundError(str(path))
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise BridgeError(f"codex_todo.json 을 읽지 못했습니다: {exc}") from None
    if not isinstance(raw, Mapping):
        raise BridgeError("codex_todo.json 의 최상위가 객체가 아닙니다")
    items = raw.get("items")
    if not isinstance(items, list):
        raise BridgeError("codex_todo.json 의 items 가 목록이 아닙니다")
    clean: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if not isinstance(item, Mapping):
            raise BridgeError(f"items[{index}] 가 객체가 아닙니다")
        clean.append(dict(item))
    data = dict(raw)
    data["items"] = clean
    return data


def open_items(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """아직 안 끝난 항목만 골라 ID·글·종류를 붙입니다."""
    rows: list[dict[str, Any]] = []
    for item in items:
        status = str(item.get("status") or "waiting").strip().lower()
        if status in CLOSED_STATUSES:
            continue
        text = str(item.get("text") or "").strip()
        raw_id = item.get("id")
        if raw_id is None or str(raw_id).strip() == "":
            continue
        if not text:
            continue
        rows.append({"id": str(raw_id).strip(), "text": text, "kind": detect_kind(text), "status": status})
    return rows


def duplicates(items: Sequence[Mapping[str, Any]]) -> list[str]:
    """ID 가 겹치는 항목 — 겹치면 그 ID 는 건드리지 않습니다."""
    seen: dict[str, int] = {}
    for item in items:
        key = str(item.get("id") or "").strip()
        if not key:
            continue
        seen[key] = seen.get(key, 0) + 1
    return sorted(key for key, count in seen.items() if count > 1)


def absorb(conn, path: str | os.PathLike[str], *, limit: int = 200) -> dict[str, Any]:
    """``codex_todo.json`` 의 미완료 항목을 일감 큐로 가져옵니다(중복 없이)."""
    target = Path(path).expanduser()
    data = _load_raw(target)
    warnings: list[str] = []
    dupes = set(duplicates(data["items"]))
    if dupes:
        warnings.append("ID 가 겹치는 항목은 건너뜁니다: " + ", ".join(sorted(dupes)))
    absorbed = already = 0
    created: list[dict[str, Any]] = []
    for row in open_items(data["items"])[: max(0, int(limit))]:
        if row["id"] in dupes:
            continue
        spec = work_queue.spec_for(row["kind"])
        payload = {
            "label": spec.label,
            "kakaobot_id": row["id"],
            "kakaobot_file": target.name,
            "kakaobot_text": row["text"],
        }
        if spec.approval:
            payload["approval_kind"] = spec.approval
        task = db.enqueue_task(
            conn,
            task_key=f"kakaobot:{row['id']}",
            kind=spec.kind,
            title=row["text"],
            payload=payload,
            source="kakaobot",
            priority=spec.priority,
        )
        if task.get("created"):
            absorbed += 1
            created.append({"id": task["id"], "kind": spec.kind, "title": row["text"]})
        else:
            already += 1
    return {
        "ok": True,
        "file": target.name,
        "absorbed": absorbed,
        "already": already,
        "created": created,
        "warnings": warnings,
    }


def _done_by_kakaobot(conn, limit: int = 500) -> dict[str, dict[str, Any]]:
    """Jin 에서 끝난 일 중 카톡봇 항목에서 온 것 (``payload.kakaobot_id``)."""
    done: dict[str, dict[str, Any]] = {}
    for task in db.list_tasks(conn, status="done", limit=limit):
        payload = task.get("payload") or {}
        key = str(payload.get("kakaobot_id") or "").strip()
        if key and key not in done:
            done[key] = task
    return done


def _write_atomic(target: Path, data: Mapping[str, Any]) -> Path:
    """사전 백업 → 임시 파일 → 원자적 교체. 백업 경로를 돌려줍니다."""
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    backup = target.with_name(f"{target.name}.bak-{stamp}")
    try:
        shutil.copy2(target, backup)
    except OSError as exc:
        raise BridgeError(f"백업을 만들지 못해 쓰지 않았습니다: {exc}") from None
    temp = target.with_name(target.name + ".tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    try:
        temp.write_text(payload, encoding="utf-8")
        os.replace(temp, target)
    except OSError as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise BridgeError(f"codex_todo.json 을 쓰지 못했습니다: {exc}") from None
    return backup


def reflect(
    conn,
    path: str | os.PathLike[str],
    *,
    dry_run: bool = False,
    now: str | None = None,
) -> dict[str, Any]:
    """Jin 에서 끝난 일을 ``codex_todo.json`` 에 완료로 반영합니다."""
    target = Path(path).expanduser()
    data = _load_raw(target)
    dupes = set(duplicates(data["items"]))
    done = _done_by_kakaobot(conn)
    stamp = now or db.now_iso()
    warnings: list[str] = []
    if dupes:
        warnings.append("ID 가 겹치는 항목은 건드리지 않습니다: " + ", ".join(sorted(dupes)))
    changes: list[dict[str, Any]] = []
    items = list(data["items"])
    for index, item in enumerate(items):
        key = str(item.get("id") or "").strip()
        if not key or key in dupes or key not in done:
            continue
        status = str(item.get("status") or "waiting").strip().lower()
        if status in CLOSED_STATUSES:
            continue
        updated = dict(item)
        updated["status"] = "done"
        updated["doneAt"] = str(updated.get("doneAt") or "") or stamp
        note = str(updated.get("note") or "").strip()
        updated["note"] = f"{note} · {DONE_NOTE}".strip(" ·") if note else DONE_NOTE
        items[index] = updated
        changes.append({"id": key, "text": str(item.get("text") or ""), "title": (done[key] or {}).get("title")})
    result: dict[str, Any] = {
        "ok": True,
        "file": target.name,
        "reflected": len(changes),
        "changes": changes,
        "dry_run": bool(dry_run),
        "backup": None,
        "warnings": warnings,
    }
    if not changes or dry_run:
        return result
    data["items"] = items
    try:
        backup = _write_atomic(target, data)
    except BridgeError as exc:
        result["ok"] = False
        result["warnings"] = warnings + [str(exc)]
        return result
    result["backup"] = backup.name
    return result


def sync(
    conn,
    path: str | os.PathLike[str],
    *,
    dry_run: bool = False,
    limit: int = 200,
) -> dict[str, Any]:
    """흡수 + 반영을 한 번에. 파일이 없거나 깨지면 손대지 않고 경고만 남깁니다."""
    target = Path(path).expanduser()
    if not target.is_file():
        return {
            "ok": True,
            "file": target.name,
            "skipped": True,
            "absorbed": 0,
            "already": 0,
            "reflected": 0,
            "backup": None,
            "warnings": [f"할 일 파일이 없습니다: {target.name} (카톡봇 폴더를 확인하세요)"],
        }
    try:
        taken = absorb(conn, target, limit=limit)
        written = reflect(conn, target, dry_run=dry_run)
    except BridgeError as exc:
        return {
            "ok": False,
            "file": target.name,
            "skipped": True,
            "absorbed": 0,
            "already": 0,
            "reflected": 0,
            "backup": None,
            "warnings": [str(exc)],
        }
    return {
        "ok": bool(taken.get("ok") and written.get("ok")),
        "file": target.name,
        "skipped": False,
        "absorbed": taken.get("absorbed", 0),
        "already": taken.get("already", 0),
        "created": taken.get("created", []),
        "reflected": written.get("reflected", 0),
        "changes": written.get("changes", []),
        "backup": written.get("backup"),
        "dry_run": bool(dry_run),
        "warnings": list(taken.get("warnings") or []) + list(written.get("warnings") or []),
        "at": db.now_iso(),
    }


def sync_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 카톡봇 ``codex_todo.json`` 양방향 동기화."""
    workdir = Path(str(given.get("workdir") or "."))
    raw = str(params.get("path") or params.get("codex_todo") or "codex_todo.json").strip()
    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = workdir / target
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        result = sync(conn, target, dry_run=bool(params.get("dry_run")))
    finally:
        conn.close()
    return {
        "ok": bool(result.get("ok")),
        "file": result.get("file"),
        "absorbed": result.get("absorbed", 0),
        "reflected": result.get("reflected", 0),
        "skipped": result.get("skipped", False),
        "warnings": (result.get("warnings") or [])[:5],
    }
