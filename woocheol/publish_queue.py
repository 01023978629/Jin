"""게시 큐 — 채널에 무엇을 언제 올릴지, 당근 하루 5건 한도까지.

채널마다 하루에 올릴 수 있는 양이 다릅니다(당근비즈니스는 **하루 5건**). 한도를 넘긴
글은 버리지 않고 **다음 날로 넘겨** 둡니다.

- ``enqueue`` — 대기열에 넣기. 그날 한도가 차 있으면 다음 빈 날로 예약합니다.
- ``mark_posted`` — 실제로 올린 뒤 URL·시각 기록. (올리는 일은 대표 승인 뒤)
- ``codex_todo.json`` — 네이버 일(블로그·클립·플레이스)은 코덱스 몫이라, 코덱스 할 일
  파일에 **덧붙이기만** 합니다(형식 유지, ``nextId`` 증가).

    from woocheol import publish_queue
    result = publish_queue.enqueue(conn, channel="danggeun", title="…", body="…", case_key="…")
    publish_queue.mark_posted(conn, result["item"]["id"], url="…")
    publish_queue.append_codex_task("codex_todo.json", "네이버 블로그 글 넣기 — …")

공개 저장소에는 실제 글·URL 을 커밋하지 않습니다(게시 큐는 DB·로컬 파일).
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping, Sequence

from woocheol import db, settings

#: 채널별 하루 한도 (설정 ``config/publish_limits.json`` 으로 바꿀 수 있음)
DEFAULT_LIMITS: dict[str, int] = {
    "danggeun": 5,
    "kakaomap": 3,
    "naver_blog": 2,
    "naver_clip": 2,
    "naver_place": 2,
    "meta": 2,
    "threads": 3,
    "manmool": 3,
}
DEFAULT_RESERVED_DAYS = 14
NAVER_CHANNELS = ("naver_blog", "naver_clip", "naver_place")


def load_limits(root: str | os.PathLike[str] | None = None) -> tuple[dict[str, int], list[str]]:
    raw, warnings = settings.load_json("publish_limits", {"limits": DEFAULT_LIMITS}, root)
    limits = dict(DEFAULT_LIMITS)
    data = raw.get("limits") if isinstance(raw, Mapping) else None
    if isinstance(data, Mapping):
        for channel, value in data.items():
            try:
                limits[str(channel)] = max(0, int(value))
            except (TypeError, ValueError):
                warnings.append(f"publish_limits.json 의 {channel} 값이 숫자가 아닙니다")
    return limits, warnings


def today() -> str:
    return datetime.now().astimezone().date().isoformat()


def day_after(day: str, offset: int = 1) -> str:
    base = date.fromisoformat(str(day)[:10])
    return (base + timedelta(days=int(offset))).isoformat()


def dedup_key(channel: str, case_key: str | None, title: str | None, body: str | None) -> str:
    raw = "|".join([str(channel), str(case_key or ""), str(title or ""), str(body or "")])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def counts_for(conn, day: str | None = None) -> dict[str, int]:
    return db.publish_counts(conn, day or today())


def usage(conn, channel: str, day: str | None = None, limits: Mapping[str, int] | None = None) -> dict[str, Any]:
    """그 채널·그날 몇 건 잡혔고 몇 건 남았는지."""
    limits = dict(limits or DEFAULT_LIMITS)
    target = day or today()
    used = int(counts_for(conn, target).get(channel, 0))
    limit = int(limits.get(channel, 1))
    return {
        "channel": channel,
        "day": target,
        "used": used,
        "limit": limit,
        "remaining": max(0, limit - used),
        "full": used >= limit,
    }


def can_post(conn, channel: str, day: str | None = None, limits: Mapping[str, int] | None = None) -> bool:
    return not usage(conn, channel, day, limits)["full"]


def next_free_day(conn, channel: str, *, start: str | None = None, limits: Mapping[str, int] | None = None,
                  horizon: int = DEFAULT_RESERVED_DAYS) -> str:
    """한도가 남는 가장 가까운 날 (오늘부터 ``horizon`` 일 안)."""
    limits = dict(limits or DEFAULT_LIMITS)
    current = start or today()
    for offset in range(0, horizon + 1):
        day = day_after(current, offset)
        if not usage(conn, channel, day, limits)["full"]:
            return day
    return day_after(current, horizon + 1)


def enqueue(
    conn,
    *,
    channel: str,
    title: str | None = None,
    body: str | None = None,
    case_key: str | None = None,
    day: str | None = None,
    limits: Mapping[str, int] | None = None,
    status: str = "queued",
    origin: str = "local",
    approval_id: int | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """게시 한 건을 큐에 넣습니다. 한도가 차면 다음 날로 넘깁니다."""
    channel = str(channel or "").strip()
    if not channel:
        raise ValueError("channel 이 필요합니다")
    limits = dict(limits or DEFAULT_LIMITS)
    key = dedup_key(channel, case_key, title, body)
    existing = conn.execute("SELECT * FROM publish_queue WHERE dedup_key = ?", (key,)).fetchone()
    if existing is not None:
        return {"ok": True, "created": False, "item": dict(existing),
                "reason": "이미 큐에 있습니다"}
    wanted = (day or today())[:10]
    schedule = wanted
    rolled = False
    if not force and usage(conn, channel, schedule, limits)["full"]:
        schedule = next_free_day(conn, channel, start=wanted, limits=limits)
        rolled = schedule != wanted
    item = db.enqueue_publish(
        conn,
        channel=channel,
        title=title,
        body=body,
        case_key=case_key,
        scheduled_for=schedule,
        dedup_key=key,
        origin=origin,
        approval_id=approval_id,
        status=status,
    )
    return {
        "ok": True,
        "created": bool(item.get("created")),
        "item": item,
        "scheduled_for": schedule,
        "rolled": rolled,
        "reason": f"{channel} 하루 {limits.get(channel)}건이 차서 {schedule} 로 넘겼습니다" if rolled else "",
    }


def enqueue_drafts(
    conn,
    drafts: Mapping[str, Any],
    *,
    case_key: str | None = None,
    day: str | None = None,
    limits: Mapping[str, int] | None = None,
    channels: Sequence[str] | None = None,
    blocked: bool = False,
) -> dict[str, Any]:
    """사례 초안 묶음 → 채널별 게시 큐. 가드에 걸린 초안은 넣지 않습니다."""
    results = []
    for draft in drafts.get("drafts") or []:
        channel = str(draft.get("channel"))
        if channels and channel not in channels:
            continue
        if draft.get("status") == "blocked" and not blocked:
            results.append({"ok": False, "channel": channel, "reason": "가드에 걸려 넣지 않았습니다"})
            continue
        results.append(
            enqueue(
                conn,
                channel=channel,
                title=draft.get("title"),
                body=draft.get("body"),
                case_key=case_key or drafts.get("site"),
                day=day,
                limits=limits,
                origin="package",
            )
        )
    return {
        "ok": all(item.get("ok") for item in results) if results else False,
        "queued": sum(1 for item in results if item.get("ok") and item.get("created")),
        "items": results,
    }


def mark_posted(conn, item_id: int, *, url: str | None = None, posted_at: str | None = None) -> bool:
    return db.mark_publish(conn, int(item_id), "posted", url=url, posted_at=posted_at)


def mark_staged(conn, item_id: int) -> bool:
    return db.mark_publish(conn, int(item_id), "staged")


def skip(conn, item_id: int, reason: str | None = None) -> bool:
    ok = db.mark_publish(conn, int(item_id), "skipped")
    if ok and reason:
        conn.execute(
            "UPDATE publish_queue SET body = COALESCE(body, '') || ? WHERE id = ?",
            (f"\n[건너뜀] {reason}", int(item_id)),
        )
        conn.commit()
    return ok


def queue(conn, *, day: str | None = None, channel: str | None = None,
          status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    return db.list_publish(conn, status=status, channel=channel, day=day, limit=limit)


def summary(conn, *, day: str | None = None, limits: Mapping[str, int] | None = None) -> dict[str, Any]:
    """대시보드 — 오늘 채널별 사용량·한도·대기 목록."""
    limits = dict(limits or DEFAULT_LIMITS)
    target = day or today()
    counts = counts_for(conn, target)
    channels = [
        {**usage(conn, channel, target, limits), "reserved_days": _reserved_days(conn, channel, limits)}
        for channel in sorted(limits)
    ]
    return {
        "day": target,
        "channels": channels,
        "counts": counts,
        "items": queue(conn, day=target),
        "upcoming": _upcoming(conn, target),
        "limits": limits,
        "at": db.now_iso(),
    }


def _reserved_days(conn, channel: str, limits: Mapping[str, int]) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT substr(COALESCE(scheduled_for, created_at), 1, 10) AS day FROM publish_queue"
        " WHERE channel = ? AND status IN ('queued', 'staged') ORDER BY day",
        (channel,),
    ).fetchall()
    return [str(row["day"]) for row in rows]


def _upcoming(conn, day: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM publish_queue WHERE status IN ('queued', 'staged')"
        " AND substr(COALESCE(scheduled_for, created_at), 1, 10) > ?"
        " ORDER BY scheduled_for, id LIMIT 50",
        (str(day),),
    ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------- 코덱스 할 일


def todo_path(root: str | os.PathLike[str] | None = None) -> Path:
    """코덱스 할 일 파일 — 기본 ``codex_todo.json`` (없으면 만듭니다)."""
    base = Path(root) if root else Path.cwd()
    return base / "codex_todo.json"


def read_codex_todo(path: str | os.PathLike[str]) -> dict[str, Any]:
    target = Path(path).expanduser()
    if not target.is_file():
        return {"items": [], "nextId": 1}
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"items": [], "nextId": 1}
    if not isinstance(data, Mapping):
        return {"items": [], "nextId": 1}
    items = [item for item in data.get("items") or [] if isinstance(item, Mapping)]
    next_id = data.get("nextId")
    if not isinstance(next_id, int) or next_id < 1:
        next_id = max([int(item.get("id") or 0) for item in items] + [0]) + 1
    return {"items": items, "nextId": next_id}


def append_codex_task(
    path: str | os.PathLike[str],
    text: str,
    *,
    src: str = "claude",
    note: str = "",
    at: str | None = None,
) -> dict[str, Any]:
    """코덱스 할 일 파일에 한 줄 덧붙입니다 (기존 항목·nextId 는 그대로)."""
    target = Path(path).expanduser()
    data = read_codex_todo(target)
    items = list(data["items"])
    next_id = int(data["nextId"])
    # 같은 글을 두 번 넣지 않습니다.
    for item in items:
        if str(item.get("text") or "").strip() == str(text).strip() and str(item.get("status")) != "dropped":
            return {"ok": True, "created": False, "item": dict(item), "nextId": next_id}
    item = {
        "id": next_id,
        "at": at or datetime.now().astimezone().isoformat(timespec="minutes"),
        "text": str(text),
        "src": src,
        "status": "waiting",
        "doneAt": "",
        "note": note,
    }
    items.append(item)
    payload = {"items": items, "nextId": next_id + 1}
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(temp, target)
    return {"ok": True, "created": True, "item": item, "nextId": next_id + 1}


def naver_tasks(path: str | os.PathLike[str]) -> list[dict[str, Any]]:
    """아직 안 끝난 네이버 일 (블로그·클립·플레이스)."""
    data = read_codex_todo(path)
    return [
        item for item in data["items"]
        if str(item.get("status")) == "waiting" and any(word in str(item.get("text")) for word in ("네이버", "블로그", "클립", "플레이스"))
    ]


def naver_done(path: str | os.PathLike[str], limit: int = 20) -> list[dict[str, Any]]:
    data = read_codex_todo(path)
    done = [item for item in data["items"] if str(item.get("status")) == "done"]
    return done[-limit:]


def plan_naver_task(case_name: str, work: str, date_text: str, *, draft_path: str = "", channel: str = "네이버 블로그") -> str:
    """코덱스에게 줄 한 줄 (지시서·원고 경로 포함)."""
    parts = [f"{channel} 글 넣기 — {case_name} {work}".strip()]
    if date_text:
        parts.append(f"({date_text})")
    text = " ".join(parts)
    if draft_path:
        text += f" · 원고 {draft_path}"
    return text


def enqueue_codex(
    path: str | os.PathLike[str],
    *,
    case_name: str,
    work: str,
    date_text: str,
    draft_path: str = "",
    channel: str = "네이버 블로그",
    note: str = "",
) -> dict[str, Any]:
    """네이버 일은 게시 큐가 아니라 코덱스 할 일 파일로 넘깁니다."""
    return append_codex_task(
        path, plan_naver_task(case_name, work, date_text, draft_path=draft_path, channel=channel),
        note=note or "코덱스 — 한도 풀린 뒤",
    )


def publish_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 사례 초안을 게시 큐에 넣고 네이버는 코덱스로."""
    from woocheol import package_builder

    folder = Path(str(params.get("folder") or ""))
    if not folder.is_absolute():
        folder = Path(str(given.get("workdir") or ".")) / folder
    drafts_file = folder / "초안_채널별.json"
    if drafts_file.is_file():
        drafts = json.loads(drafts_file.read_text(encoding="utf-8-sig"))
    else:
        package = package_builder.build_package(folder, dry_run=True)
        drafts = package["drafts"]
    limits, warnings = load_limits(given.get("workdir"))
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        queued = enqueue_drafts(
            conn, drafts, case_key=drafts.get("site"), day=params.get("day"), limits=limits,
        )
    finally:
        conn.close()
    codex = None
    if params.get("codex_todo"):
        codex = enqueue_codex(
            params["codex_todo"],
            case_name=str(drafts.get("site") or folder.name),
            work=str(drafts.get("work") or ""),
            date_text=str(drafts.get("date") or ""),
            draft_path=str(drafts_file),
        )
    return {
        "ok": bool(queued["ok"]),
        "queued": queued["queued"],
        "channels": [item.get("item", {}).get("channel") for item in queued["items"] if item.get("ok")],
        "codex": codex,
        "warnings": warnings,
    }
