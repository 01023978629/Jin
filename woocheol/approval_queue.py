"""승인 큐 — 대표의 말씀 없이는 하지 않는 일.

24시간 자동화가 스스로 해도 되는 일(코드 고치기·시험·PR·초안·쇼츠·내역서 초안)과
**대표 승인 뒤에만 하는 일**을 갈라 두는 곳입니다. 승인이 필요한 일은 여기에 쌓이고,
대시보드의 '승인' 탭에서 한 번 누르면 결정이 남습니다.

승인이 필요한 일(``work_queue.KINDS`` 와 같은 기준):
- ``merge``        — ``main`` 병합
- ``publish``      — 바깥에 글 올리기(네이버·당근·메타·카카오맵·스레드)
- ``billing``      — 돈이 오가는 일(내역서·청구 보내기)
- ``deploy``       — 배포·설치
- ``purchase``     — 결제·구매

승인 항목은 **한 번만** 결정됩니다(approved · rejected). 같은 키로 다시 넣어도
새 줄을 만들지 않으므로, 승인 뒤에 다시 올리려면 새 키(날짜·버전)를 씁니다.

    from woocheol import approval_queue
    item = approval_queue.request(conn, kind="publish", title="네이버 블로그 글 올리기",
                                  summary="○○아파트 사례", payload={"url": "…"})
    approval_queue.approve(conn, item["id"], note="올려")
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Iterable, Mapping

from woocheol import db

KINDS = db.APPROVAL_KINDS
RISKS = db.APPROVAL_RISKS

#: 위험도 기본값 — 되돌리기 어려운 순서.
DEFAULT_RISK = {
    "merge": "high",
    "publish": "medium",
    "billing": "high",
    "deploy": "high",
    "purchase": "high",
    "other": "low",
}

#: 승인 뒤에 할 수 있는 일 — 대시보드가 안내 문구로 씁니다.
NEXT_STEP = {
    "merge": "승인하면 클로드가 PR 을 main 에 병합합니다.",
    "publish": "승인하면 클로드가 그 채널에 올립니다(네이버는 코덱스에게 맡깁니다).",
    "billing": "승인하면 내역서·청구를 협력사에 보냅니다.",
    "deploy": "승인하면 설치·배포를 진행합니다.",
    "purchase": "승인하면 결제를 진행합니다.",
    "other": "승인하면 맡은 일을 진행합니다.",
}


class ApprovalError(ValueError):
    """승인 항목을 넣거나 결정할 수 없을 때."""


def _slug(text: str) -> str:
    value = re.sub(r"[^0-9A-Za-z가-힣_.:-]+", "-", str(text or "").strip()).strip("-")
    return value[:80] or "item"


def item_key(kind: str, subject: str | None = None, extra: str | None = None) -> str:
    if subject:
        return f"{kind}:{_slug(subject)}"
    digest = hashlib.sha1(f"{kind}|{extra or ''}".encode("utf-8")).hexdigest()[:12]
    return f"{kind}:{digest}"


def _check_kind(kind: str) -> str:
    value = str(kind or "").strip()
    if value not in KINDS:
        raise ApprovalError(f"알 수 없는 승인 종류: {kind!r} (가능: {', '.join(KINDS)})")
    return value


def request(
    conn,
    *,
    kind: str,
    title: str,
    summary: str | None = None,
    payload: Mapping[str, Any] | None = None,
    risk: str | None = None,
    key: str | None = None,
    subject: str | None = None,
    requested_by: str = "claude",
    run_id: int | None = None,
) -> dict[str, Any]:
    """승인 항목을 넣습니다 (같은 키는 한 번만)."""
    kind = _check_kind(kind)
    chosen_risk = str(risk or DEFAULT_RISK.get(kind, "medium"))
    if chosen_risk not in RISKS:
        raise ApprovalError(f"알 수 없는 위험도: {risk!r}")
    return db.request_approval(
        conn,
        item_key=key or item_key(kind, subject, extra=title),
        kind=kind,
        title=title,
        summary=summary,
        payload=payload,
        risk=chosen_risk,
        requested_by=requested_by,
        run_id=run_id,
    )


def request_for_task(
    conn,
    task: Mapping[str, Any],
    *,
    summary: str | None = None,
    payload: Mapping[str, Any] | None = None,
    run_id: int | None = None,
) -> dict[str, Any] | None:
    """일감 하나가 끝났을 때, 승인이 필요한 종류면 승인 큐로 옮깁니다."""
    kind = str((task.get("payload") or {}).get("approval_kind") or "")
    if kind not in KINDS:
        kind = {"merge": "merge", "billing_send": "billing"}.get(str(task.get("kind")), "")
    if kind not in KINDS:
        return None
    data = dict(task.get("payload") or {})
    data.update(dict(payload or {}))
    data.setdefault("task_key", task.get("task_key"))
    data.setdefault("task_id", task.get("id"))
    return request(
        conn,
        kind=kind,
        title=str(task.get("title") or "승인 요청"),
        summary=summary or str(task.get("title") or ""),
        payload=data,
        key=f"{kind}:{task.get('task_key') or task.get('id')}",
        requested_by=str(task.get("source") or "claude"),
        run_id=run_id,
    )


def pending(conn, *, kind: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    return db.list_approvals(conn, status="pending", kind=kind, limit=limit)


def decide(
    conn,
    item_id: int,
    *,
    approve: bool,
    by: str = "owner",
    note: str | None = None,
) -> dict[str, Any] | None:
    """대표 결정을 남깁니다. 이미 결정된 항목은 그대로 돌려주고 ``changed=False``."""
    item = db.decide_approval(conn, item_id, approve=approve, decided_by=by, note=note)
    if item is None:
        return None
    item["next"] = NEXT_STEP.get(str(item.get("kind")), "")
    if not item.get("changed"):
        item["reason"] = f"이미 '{item.get('status')}' 로 결정된 항목입니다"
    return item


def approve(conn, item_id: int, *, by: str = "owner", note: str | None = None) -> dict[str, Any] | None:
    return decide(conn, item_id, approve=True, by=by, note=note)


def reject(conn, item_id: int, *, by: str = "owner", note: str | None = None) -> dict[str, Any] | None:
    return decide(conn, item_id, approve=False, by=by, note=note)


def decide_many(
    conn, item_ids: Iterable[int], *, approve: bool, by: str = "owner", note: str | None = None
) -> list[dict[str, Any]]:
    results = []
    for item_id in item_ids:
        item = decide(conn, int(item_id), approve=approve, by=by, note=note)
        if item is not None:
            results.append(item)
    return results


def is_approved(conn, key: str) -> bool:
    """그 키가 이미 승인됐는지 — 게시·병합 직전에 확인합니다."""
    row = conn.execute(
        "SELECT status FROM approval_queue WHERE item_key = ?", (str(key),)
    ).fetchone()
    return bool(row) and str(row["status"]) == "approved"


def status_of(conn, key: str) -> str | None:
    row = conn.execute(
        "SELECT status FROM approval_queue WHERE item_key = ?", (str(key),)
    ).fetchone()
    return str(row["status"]) if row else None


def summary(conn) -> dict[str, Any]:
    stats = db.approval_stats(conn)
    pending_items = pending(conn, limit=200)
    oldest = min((item.get("created_at") or "" for item in pending_items), default=None)
    high = [item for item in pending_items if item.get("risk") == "high"]
    return {
        **stats,
        "oldest_pending_at": oldest or None,
        "high_risk": len(high),
        "next_steps": NEXT_STEP,
        "items": pending_items,
    }


def expire(conn, hours: float = 72.0) -> int:
    return db.expire_approvals(conn, hours=hours)


def summary_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 승인 대기 현황을 ``data/approvals.json`` 에 남깁니다."""
    import json
    from pathlib import Path

    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        info = summary(conn)
        if params.get("expire_hours"):
            info["expired"] = expire(conn, hours=float(params["expire_hours"]))
    finally:
        conn.close()
    out = Path(str(params.get("out") or "data/approvals.json"))
    if not out.is_absolute():
        out = Path(str(given.get("workdir") or ".")) / out
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(info, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    except OSError:
        pass
    return {
        "ok": True,
        "pending": info.get("pending", 0),
        "high_risk": info.get("high_risk", 0),
        "report": str(out),
    }
