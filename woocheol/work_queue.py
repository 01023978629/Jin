"""일감 큐 — 클로드가 정하고 코덱스가 집어 가는 일.

Jin 의 24시간 운영은 **클로드(계획·검토) → 코덱스1(실행) → 코덱스2(한도 시 이어받기)**
순서로 돕니다. 그 사이에 '무엇을 할지'를 글로 남기는 곳이 이 큐입니다. 큐에 들어온
일은 코덱스가 하나씩 집어(``claim``) 실행하고, 끝나면 결과를 남깁니다. 중간에 PC 가
꺼지면 임대(lease)가 만료된 일이 다시 대기로 돌아와 이어집니다.

일 종류(``KINDS``)마다 **대표 승인이 필요한지**가 정해져 있습니다.

=====================  ==========================  ==================
종류                    하는 일                      대표 승인
=====================  ==========================  ==================
``dev_patch``           코드 고치기(사본에서)        필요 없음
``dev_test``            시험·검사 돌리기             필요 없음
``dev_pr``              PR 만들기(병합 아님)         필요 없음
``review``              코드·글 읽고 검토            필요 없음
``case_draft``          사례 글 초안                 필요 없음
``package``             사례 폴더 한 번에 묶기        필요 없음
``shorts``              9:16 쇼츠 만들기              필요 없음
``photo_dedup``         사진 중복 정리(계획만)        필요 없음
``statement``           협력사 내역서 만들기          필요 없음
``collection``          미수금 챙기기(알림만)         필요 없음
``naver_*``             네이버 올리기                 **필요(publish)**
``danggeun_post`` 등    채널에 게시                   **필요(publish)**
``merge``               ``main`` 병합                 **필요(merge)**
``billing_send``        내역서·청구 보내기             **필요(billing)**
=====================  ==========================  ==================

    from woocheol import work_queue
    task = work_queue.add(conn, kind="case_draft", title="○○아파트 사례 초안",
                          subject="2026-11-23_○○아파트_보일러노출밸브")
    claimed = work_queue.claim(conn, worker="codex1")
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from woocheol import db

#: 종류 → (이름, 승인 종류 또는 None, 기본 우선순위)
KINDS: dict[str, tuple[str, str | None, int]] = {
    "dev_patch": ("코드 고치기", None, 6),
    "dev_test": ("시험·검사", None, 6),
    "dev_pr": ("PR 만들기", None, 5),
    "review": ("코드·글 검토", None, 5),
    "case_draft": ("사례 초안", None, 7),
    "package": ("사례 폴더 묶기", None, 7),
    "shorts": ("9:16 쇼츠", None, 6),
    "photo_dedup": ("사진 중복 정리", None, 4),
    "statement": ("협력사 내역서", None, 8),
    "collection": ("미수금 챙기기", None, 8),
    "naver_blog": ("네이버 블로그", "publish", 6),
    "naver_clip": ("네이버 클립", "publish", 6),
    "naver_place": ("네이버 플레이스", "publish", 6),
    "danggeun_post": ("당근 게시", "publish", 6),
    "meta_post": ("메타 게시", "publish", 6),
    "threads_post": ("스레드 게시", "publish", 6),
    "kakaomap_post": ("카카오맵 게시", "publish", 6),
    "publish": ("채널 게시", "publish", 6),
    "merge": ("main 병합", "merge", 3),
    "billing_send": ("내역서·청구 보내기", "billing", 4),
    "other": ("그 밖의 일", None, 5),
}

PRIORITY_RANGE = (1, 10)


class WorkQueueError(ValueError):
    """일감을 넣거나 집을 수 없을 때."""


@dataclass(frozen=True)
class TaskSpec:
    kind: str
    label: str
    approval: str | None
    priority: int


def spec_for(kind: str) -> TaskSpec:
    key = str(kind or "").strip()
    if key not in KINDS:
        raise WorkQueueError(f"알 수 없는 일 종류: {kind!r} (가능: {', '.join(KINDS)})")
    label, approval, priority = KINDS[key]
    return TaskSpec(kind=key, label=label, approval=approval, priority=priority)


def needs_approval(kind: str) -> bool:
    """이 일이 끝난 뒤 대표 승인을 거쳐야 하는지."""
    try:
        return spec_for(kind).approval is not None
    except WorkQueueError:
        return False


def _slug(text: str) -> str:
    value = re.sub(r"[^0-9A-Za-z가-힣_.-]+", "-", str(text or "").strip()).strip("-")
    return value[:60] or "task"


def task_key(kind: str, subject: str | None = None, extra: str | None = None) -> str:
    """같은 일을 두 번 넣지 않게 하는 키. 주제가 없으면 제목 해시를 씁니다."""
    if subject:
        return f"{kind}:{_slug(subject)}"
    raw = f"{kind}|{extra or ''}"
    return f"{kind}:{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:12]}"


def add(
    conn,
    *,
    kind: str,
    title: str,
    subject: str | None = None,
    payload: Mapping[str, Any] | None = None,
    priority: int | None = None,
    source: str | None = None,
    run_id: int | None = None,
    not_before: str | None = None,
    max_attempts: int = db.DEFAULT_MAX_ATTEMPTS,
) -> dict[str, Any]:
    """일감을 넣습니다 (같은 키가 있으면 그대로 돌려줍니다)."""
    spec = spec_for(kind)
    chosen = int(priority) if priority is not None else spec.priority
    low, high = PRIORITY_RANGE
    if not low <= chosen <= high:
        raise WorkQueueError(f"우선순위는 {low}~{high} 사이여야 합니다: {chosen}")
    data = dict(payload or {})
    data.setdefault("label", spec.label)
    if spec.approval:
        data.setdefault("approval_kind", spec.approval)
    task = db.enqueue_task(
        conn,
        task_key=task_key(kind, subject, extra=title),
        kind=spec.kind,
        title=title,
        payload=data,
        source=source,
        priority=chosen,
        max_attempts=max_attempts,
        not_before=not_before,
        run_id=run_id,
    )
    return task


def add_many(conn, items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """여러 일을 한 번에 넣습니다 (하나라도 잘못되면 앞의 것만 들어간 상태로 남습니다)."""
    results = []
    for item in items:
        data = dict(item)
        if "kind" not in data or "title" not in data:
            raise WorkQueueError("kind 와 title 이 필요합니다")
        results.append(add(conn, **data))
    return results


def claim(
    conn,
    *,
    worker: str,
    kinds: Iterable[str] | None = None,
    exclude_kinds: Iterable[str] | None = None,
    lease_s: float = db.DEFAULT_LEASE_S,
    now: float | None = None,
) -> dict[str, Any] | None:
    """코덱스가 일 하나를 집어 갑니다."""
    if not str(worker or "").strip():
        raise WorkQueueError("worker 가 필요합니다")
    return db.claim_task(
        conn, worker=str(worker), lease_s=lease_s, kinds=kinds,
        exclude_kinds=exclude_kinds, now=now,
    )


def complete(conn, task: Mapping[str, Any], result: Mapping[str, Any] | str | None = None) -> bool:
    return db.finish_task(conn, int(task["id"]), result=result, status="done")


def assign_worker(conn, task_id: int, worker: str) -> None:
    """실제로 이 일을 하는 작업자를 적습니다 (한도 때문에 코덱스2가 받을 때)."""
    conn.execute(
        "UPDATE work_queue SET worker = ?, updated_at = ? WHERE id = ?",
        (str(worker), db.now_iso(), int(task_id)),
    )
    conn.commit()


def block(conn, task: Mapping[str, Any], reason: str) -> bool:
    """일을 '막힘'으로 남깁니다 (대표 확인·권한 필요)."""
    return db.finish_task(conn, int(task["id"]), result={"reason": reason}, status="blocked")


def fail(
    conn,
    task: Mapping[str, Any],
    error: str,
    *,
    retry_backoff_s: float = 30.0,
    now: float | None = None,
) -> dict[str, Any] | None:
    return db.fail_task(conn, int(task["id"]), error, retry_backoff_s=retry_backoff_s, now=now)


def open_tasks(conn, *, limit: int = 50) -> list[dict[str, Any]]:
    """아직 끝나지 않은 일 — 대시보드 '다음에 할 일' 목록."""
    return [task for task in db.list_tasks(conn, limit=limit) if task["status"] in ("queued", "running", "blocked")]


def by_kind(conn, kind: str, *, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    spec_for(kind)
    return db.list_tasks(conn, kind=kind, status=status, limit=limit)


def due_count(conn) -> int:
    return int(db.task_stats(conn).get("due", 0))


def summary(conn) -> dict[str, Any]:
    """큐 현황 — 종류별 대기·실행·실패와 지금 할 수 있는 일 수."""
    stats = db.task_stats(conn)
    rows = conn.execute(
        "SELECT kind, status, COUNT(*) AS n FROM work_queue GROUP BY kind, status"
    ).fetchall()
    by_kind_map: dict[str, dict[str, int]] = {}
    for row in rows:
        by_kind_map.setdefault(row["kind"], {})[row["status"]] = int(row["n"])
    labels = {key: value[0] for key, value in KINDS.items()}
    oldest = conn.execute(
        "SELECT MIN(created_at) AS t FROM work_queue WHERE status = 'queued'"
    ).fetchone()
    return {
        "total": stats["total"],
        "by_status": stats["by_status"],
        "due": stats["due"],
        "by_kind": {key: {"label": labels.get(key, key), **value} for key, value in by_kind_map.items()},
        "oldest_queued_at": oldest["t"] if oldest else None,
    }


def seed_default_tasks(conn, *, month: str | None = None) -> list[dict[str, Any]]:
    """달초 마감 때 늘 있는 일을 큐에 미리 넣습니다 (내역서·미수금·사례)."""
    label = month or db.now_iso()[:7]
    return add_many(
        conn,
        [
            {"kind": "statement", "title": f"{label} 협력사별 내역서 만들기",
             "subject": f"statement:{label}", "source": "monthly"},
            {"kind": "collection", "title": f"{label} 남은 돈(미수금) 점검",
             "subject": f"collection:{label}", "priority": 8, "source": "monthly"},
            {"kind": "case_draft", "title": f"{label} 사진 있는 끝난 일 사례 초안",
             "subject": f"case:{label}", "source": "monthly"},
        ],
    )


def seed_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 그 달 기본 일감(내역서·미수금·사례)을 채웁니다."""
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        items = seed_default_tasks(conn, month=params.get("month"))
        stats = summary(conn)
    finally:
        conn.close()
    return {
        "ok": True,
        "seeded": sum(1 for item in items if item.get("created")),
        "queued": stats["due"],
        "by_status": stats["by_status"],
    }
