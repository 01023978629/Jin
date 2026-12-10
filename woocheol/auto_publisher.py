"""승인 기반 예약 게시 실행 준비기 — 대표가 승인한 글만 채널 패키지로 만듭니다.

게시 큐(``publish_queue``)와 승인 큐(``approval_queue``)를 함께 봅니다.
**``approval_queue`` 에서 ``approved`` 된 항목만** 처리하고, 대기(pending)·거절(rejected)·
만료(expired)·취소(cancelled) 건은 절대 실행하지 않습니다. 승인이 없으면 아무 파일도
만들지 않고 이유만 남깁니다.

채널별로 다른 모양의 패키지를 만듭니다.

- ``manmool`` — 만물웹에 넣을 **MD + JSON 번들** (``case.md`` · ``case.json`` · ``index-entry.json``)
- ``danggeun`` · ``kakaomap`` · ``meta`` · ``threads`` — 붙여넣어 발행할 **글 패키지**
  (``post.md`` · ``post.json``)

상태는 ``ready`` → ``dispatched`` → ``posted`` 로만 갑니다. ``dispatch`` 는 "채널에 넘길
준비가 끝났다"는 표시이고, 실제로 올린 뒤에 ``mark_posted`` 로 URL 을 남깁니다.
이력은 ``data/publish_dispatch.json`` 에 쌓입니다.

    from woocheol import auto_publisher
    result = auto_publisher.prepare(conn)          # 승인된 것만
    auto_publisher.dispatch(conn, ids=[item["id"] for item in result["items"]])
    auto_publisher.mark_posted(conn, "1-danggeun", url="…")

공개 저장소에는 실제 글·URL 을 커밋하지 않습니다(DB·``data/`` 는 gitignore).
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

from woocheol import db

CHANNEL_LABELS: dict[str, str] = {
    "manmool": "만물웹",
    "danggeun": "당근",
    "kakaomap": "카카오맵",
    "meta": "메타(인스타·페이스북)",
    "threads": "스레드",
}
CHANNELS: tuple[str, ...] = tuple(CHANNEL_LABELS)
MANMOOL = "manmool"
DISPATCH_STATUSES = ("ready", "dispatched", "posted", "blocked")
DEFAULT_OUT_DIR = "data/publish_packages"
DEFAULT_HISTORY = "data/publish_dispatch.json"


class PublisherError(ValueError):
    """승인 없이 실행하려 했거나 입력이 잘못됐을 때."""


def _slug(text: Any, limit: int = 60) -> str:
    value = re.sub(r"[^0-9A-Za-z가-힣_-]+", "-", str(text or "").strip()).strip("-")
    return value[:limit] or "post"


def _now() -> str:
    return db.now_iso()


def channel_label(channel: str) -> str:
    return CHANNEL_LABELS.get(str(channel), str(channel))


# ---------------------------------------------------------------- 승인 확인


def approved_approvals(conn) -> list[dict[str, Any]]:
    """``approval_queue`` 에서 **승인된** 항목만 (게시 종류)."""
    return db.list_approvals(conn, status="approved", kind="publish", limit=500)


def approval_status_of(conn, approval_id: Any) -> str | None:
    try:
        item = db.get_approval(conn, int(approval_id))
    except (TypeError, ValueError):
        return None
    return str(item.get("status")) if item else None


def is_approved(conn, approval_id: Any) -> bool:
    return approval_status_of(conn, approval_id) == "approved"


def assert_approved(conn, approval_id: Any) -> dict[str, Any]:
    """승인되지 않은 항목은 여기서 멈춥니다 (예외)."""
    item = db.get_approval(conn, int(approval_id))
    if item is None:
        raise PublisherError(f"승인 항목 #{approval_id} 가 없습니다")
    status = str(item.get("status"))
    if status != "approved":
        raise PublisherError(
            f"승인 항목 #{approval_id} 는 '{status}' 상태입니다 — approved 만 실행합니다"
        )
    return item


def _match_approval(
    conn,
    row: Mapping[str, Any],
    approved: Iterable[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """게시 한 건에 붙은 승인 항목 찾기 (id → payload 의 publish_id/queue_id/task_key)."""
    raw = row.get("approval_id")
    if raw not in (None, ""):
        try:
            item = db.get_approval(conn, int(raw))
        except (TypeError, ValueError):
            item = None
        if item is not None:
            return item
    row_id = row.get("id")
    for item in approved:
        payload = item.get("payload") if isinstance(item.get("payload"), Mapping) else {}
        for key in ("publish_id", "queue_id", "publish_queue_id", "id"):
            if payload.get(key) is not None and str(payload.get(key)) == str(row_id):
                return dict(item)
        task_key = str(payload.get("task_key") or "")
        if task_key and task_key in {f"publish:{row_id}", f"publish_queue:{row_id}"}:
            return dict(item)
    # 같은 제목·채널로 올린 승인 (초안에서 큐로 갈 때 approval_id 가 비는 경우)
    title = str(row.get("title") or "").strip()
    channel = str(row.get("channel") or "").strip()
    for item in approved:
        payload = item.get("payload") if isinstance(item.get("payload"), Mapping) else {}
        same_channel = str(payload.get("channel") or "").strip() in ("", channel)
        same_title = title and str(item.get("title") or "").strip() == title
        if same_channel and same_title:
            return dict(item)
    return None


def blockers(conn, rows: Iterable[Mapping[str, Any]] | None = None) -> list[dict[str, Any]]:
    """승인이 없어 실행하면 안 되는 게시 건 목록 (대시보드 안내용)."""
    rows = list(rows) if rows is not None else db.list_publish(conn, limit=500)
    approved = approved_approvals(conn)
    blocked = []
    for row in rows:
        if str(row.get("status")) not in ("queued", "staged"):
            continue
        approval = _match_approval(conn, row, approved)
        if approval is None:
            blocked.append(
                {
                    "publish_id": row.get("id"),
                    "channel": row.get("channel"),
                    "title": row.get("title"),
                    "reason": "승인된 게시 항목이 아닙니다 — 승인 큐에서 approved 가 되기 전에는 만들지 않습니다",
                }
            )
        elif str(approval.get("status")) != "approved":  # 방어: 목록이 바뀌었을 때
            blocked.append(
                {
                    "publish_id": row.get("id"),
                    "channel": row.get("channel"),
                    "title": row.get("title"),
                    "reason": f"승인 상태가 '{approval.get('status')}' 입니다",
                }
            )
    return blocked


# ---------------------------------------------------------------- 이력


def history_path(root: str | os.PathLike[str] | None = None) -> Path:
    base = Path(root) if root else Path.cwd()
    return base / DEFAULT_HISTORY


def load_history(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    target = Path(path).expanduser() if path else history_path()
    if not target.is_file():
        return {"items": [], "updated_at": None}
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"items": [], "updated_at": None}
    items = [item for item in (data.get("items") or []) if isinstance(item, Mapping)] if isinstance(data, Mapping) else []
    return {"items": [dict(item) for item in items], "updated_at": data.get("updated_at") if isinstance(data, Mapping) else None}


def save_history(data: Mapping[str, Any], path: str | os.PathLike[str] | None = None) -> Path:
    target = Path(path).expanduser() if path else history_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"updated_at": _now(), "items": list(data.get("items") or [])}
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, target)
    return target


def _find(history: Mapping[str, Any], dispatch_id: str) -> dict[str, Any] | None:
    for item in history.get("items") or []:
        if str(item.get("id")) == dispatch_id:
            return item  # type: ignore[return-value]
    return None


def _display(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except (ValueError, OSError):
        return path.name


# ---------------------------------------------------------------- 패키지


def build_package(
    row: Mapping[str, Any],
    *,
    out_dir: Path,
    base: Path,
    approval: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """게시 한 건 → 채널 패키지 파일. 실제 발행은 하지 않습니다."""
    channel = str(row.get("channel") or "").strip()
    if channel not in CHANNELS:
        raise PublisherError(f"알 수 없는 채널입니다: {channel!r} (가능: {', '.join(CHANNELS)})")
    publish_id = row.get("id")
    folder = out_dir / f"{_slug(channel, 20)}-{publish_id}"
    folder.mkdir(parents=True, exist_ok=True)
    title = str(row.get("title") or "").strip() or f"{channel_label(channel)} 글 #{publish_id}"
    body = str(row.get("body") or "").strip()
    site = str(row.get("case_key") or "").strip()
    approval_id = (approval or {}).get("id") or row.get("approval_id")
    files: list[str] = []
    markdown = (
        f"# {title}\n\n"
        f"- 채널: {channel_label(channel)}\n"
        f"- 현장: {site or '—'}\n"
        f"- 승인 번호: {approval_id or '—'}\n\n"
        f"{body}\n"
    )
    if channel == MANMOOL:
        md_path = folder / "case.md"
        md_path.write_text(markdown, encoding="utf-8")
        json_path = folder / "case.json"
        payload = {
            "channel": channel,
            "site": site,
            "title": title,
            "body": body,
            "publish_id": publish_id,
            "approval_id": approval_id,
            "source": "auto_publisher",
            "approved": True,
        }
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        index_path = folder / "index-entry.json"
        index_path.write_text(
            json.dumps(
                {
                    "slug": _slug(f"{site or title}", 80),
                    "title": title,
                    "published": False,
                    "channel": channel,
                    "note": "만물웹에 넣을 초안입니다. 올린 뒤 게시 큐에서 '올림'을 누르세요.",
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        files = [_display(md_path, base), _display(json_path, base), _display(index_path, base)]
    else:
        md_path = folder / "post.md"
        md_path.write_text(markdown, encoding="utf-8")
        json_path = folder / "post.json"
        payload = {
            "channel": channel,
            "label": channel_label(channel),
            "title": title,
            "body": body,
            "site": site,
            "publish_id": publish_id,
            "approval_id": approval_id,
            "approved": True,
            "note": "붙여넣어 발행하는 글입니다. 올린 뒤 URL 을 남기면 posted 로 바뀝니다.",
        }
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        files = [_display(md_path, base), _display(json_path, base)]
    return {
        "channel": channel,
        "dir": _display(folder, base),
        "files": files,
        "title": title,
        "case_key": site or None,
        "publish_id": publish_id,
        "approval_id": approval_id,
    }


# ---------------------------------------------------------------- 실행


def prepare(
    conn,
    *,
    root: str | os.PathLike[str] | None = None,
    out_dir: str | os.PathLike[str] | None = None,
    day: str | None = None,
    ids: Iterable[int] | None = None,
    history: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """승인된 게시 건만 채널 패키지 ``ready`` 로 만듭니다."""
    base = Path(root) if root else Path.cwd()
    target_dir = Path(out_dir) if out_dir else base / DEFAULT_OUT_DIR
    if not target_dir.is_absolute():
        target_dir = base / target_dir
    history_file = Path(history) if history else history_path(base)
    data = load_history(history_file)
    wanted = {int(item) for item in ids} if ids is not None else None
    rows = db.list_publish(conn, limit=500)
    if day:
        rows = [
            row for row in rows
            if str(row.get("scheduled_for") or row.get("created_at") or "")[:10] <= str(day)[:10]
        ]
    if wanted is not None:
        rows = [row for row in rows if int(row.get("id") or 0) in wanted]
    approved = approved_approvals(conn)
    prepared: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for row in rows:
        if str(row.get("status")) not in ("queued", "staged"):
            continue
        approval = _match_approval(conn, row, approved)
        if approval is None or str(approval.get("status")) != "approved":
            skipped.append(
                {
                    "publish_id": row.get("id"),
                    "channel": row.get("channel"),
                    "title": row.get("title"),
                    "reason": "승인(approved) 없음 — 패키지를 만들지 않았습니다",
                }
            )
            continue
        dispatch_id = f"{row.get('id')}-{row.get('channel')}"
        existing = _find(data, dispatch_id)
        if existing is not None and str(existing.get("status")) in ("ready", "dispatched", "posted"):
            skipped.append(
                {
                    "publish_id": row.get("id"),
                    "channel": row.get("channel"),
                    "title": row.get("title"),
                    "reason": f"이미 '{existing.get('status')}' 상태입니다",
                    "dispatch_id": dispatch_id,
                }
            )
            continue
        package = build_package(row, out_dir=target_dir, base=base, approval=approval)
        entry = {
            "id": dispatch_id,
            "publish_id": row.get("id"),
            "approval_id": approval.get("id"),
            "channel": row.get("channel"),
            "channel_label": channel_label(str(row.get("channel"))),
            "title": package["title"],
            "case_key": package.get("case_key"),
            "status": "ready",
            "package": {"dir": package["dir"], "files": package["files"]},
            "created_at": (existing or {}).get("created_at") or _now(),
            "dispatched_at": None,
            "posted_at": None,
            "url": None,
            "reason": "",
        }
        if existing is None:
            data["items"].append(entry)
        else:
            existing.update(entry)
        prepared.append(entry)
        if str(row.get("status")) == "queued":
            db.mark_publish(conn, int(row["id"]), "staged")
    save_history(data, history_file)
    return {
        "ok": True,
        "prepared": len(prepared),
        "skipped": len(skipped),
        "items": prepared,
        "skipped_items": skipped,
        "blocked": blockers(conn, rows),
        "history": _display(history_file, base),
        "out_dir": _display(target_dir, base),
        "note": "승인된 글만 패키지로 만들었습니다. 실제 발행은 사람이 채널에서 합니다.",
        "at": _now(),
    }


def dispatch(
    conn,
    ids: Iterable[str] | None = None,
    *,
    root: str | os.PathLike[str] | None = None,
    history: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """``ready`` → ``dispatched`` — 채널에 넘길 준비가 끝났다는 표시."""
    base = Path(root) if root else Path.cwd()
    history_file = Path(history) if history else history_path(base)
    data = load_history(history_file)
    wanted = {str(item) for item in ids} if ids is not None else None
    moved: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for item in data.get("items") or []:
        if wanted is not None and str(item.get("id")) not in wanted:
            continue
        status = str(item.get("status"))
        if status != "ready":
            skipped.append({"id": item.get("id"), "reason": f"'{status}' 상태입니다"})
            continue
        item["status"] = "dispatched"
        item["dispatched_at"] = _now()
        moved.append(dict(item))
    save_history(data, history_file)
    return {"ok": True, "dispatched": len(moved), "items": moved, "skipped": skipped, "at": _now()}


def mark_posted(
    conn,
    dispatch_id: str,
    *,
    url: str | None = None,
    root: str | os.PathLike[str] | None = None,
    history: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """``dispatched`` → ``posted`` — 실제로 올린 뒤에만. 게시 큐도 같이 맞춥니다."""
    base = Path(root) if root else Path.cwd()
    history_file = Path(history) if history else history_path(base)
    data = load_history(history_file)
    item = _find(data, str(dispatch_id))
    if item is None:
        raise PublisherError(f"발행 이력이 없습니다: {dispatch_id}")
    if str(item.get("status")) == "posted":
        return {"ok": True, "changed": False, "item": dict(item), "reason": "이미 posted 입니다"}
    if str(item.get("status")) != "dispatched":
        raise PublisherError(
            f"'{item.get('status')}' 상태에서는 posted 로 바꿀 수 없습니다 (dispatched 먼저)"
        )
    item["status"] = "posted"
    item["posted_at"] = _now()
    item["url"] = url or item.get("url")
    save_history(data, history_file)
    publish_id = item.get("publish_id")
    if publish_id is not None:
        db.mark_publish(conn, int(publish_id), "posted", url=url or None)
    return {"ok": True, "changed": True, "item": dict(item), "at": _now()}


def summary(
    conn,
    *,
    root: str | os.PathLike[str] | None = None,
    history: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """대시보드 — 준비·넘김·올림 상태와 승인 대기 건."""
    base = Path(root) if root else Path.cwd()
    data = load_history(Path(history) if history else history_path(base))
    counts = {status: 0 for status in DISPATCH_STATUSES}
    for item in data.get("items") or []:
        key = str(item.get("status"))
        counts[key] = counts.get(key, 0) + 1
    return {
        "ok": True,
        "counts": counts,
        "items": sorted(data.get("items") or [], key=lambda item: str(item.get("created_at") or ""), reverse=True),
        "blocked": blockers(conn),
        "history": _display(Path(history) if history else history_path(base), base),
        "updated_at": data.get("updated_at"),
    }


def prepare_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 승인된 게시 건만 패키지로 준비합니다."""
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        result = prepare(
            conn,
            root=given.get("workdir") or params.get("root"),
            out_dir=params.get("out_dir"),
        )
    finally:
        conn.close()
    return {
        "ok": True,
        "prepared": result["prepared"],
        "skipped": result["skipped"],
        "blocked": len(result["blocked"]),
        "history": result["history"],
    }
