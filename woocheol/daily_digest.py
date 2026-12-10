"""일일 리포트 — 지난 24시간을 한 장으로.

아침에 한 번 보면 되는 것만 모읍니다.

- 지난 24시간 릴레이 실행 (완료·실패·끊김, 끝낸 일 수)
- 끝난 일감 / 실패한 일감
- 대표 승인을 기다리는 일 (위험도 높은 것 먼저)
- 원싸이클에서 막힌 현장 (단계·임자)
- 미수금 (대사 결과 ``data/reconcile.json`` · 월말 점검 ``data/billing.json``)
- 당근 예약 현황 (하루 5건 한도에서 몇 건 남았는지)
- 열린 알림

    from woocheol import daily_digest
    digest = daily_digest.build(conn)
    markdown = daily_digest.render_markdown(digest)
    daily_digest.save(conn)      # data/daily_digest_YYYY-MM-DD.md · .json

공개 저장소에는 실제 고객 이름·금액이 올라가지 않습니다(결과는 ``data/`` 아래, gitignore).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Mapping

from woocheol import approval_queue, db, invoice_reconciler, one_cycle, publish_queue, work_queue

DEFAULT_CONFIG = {
    "lookback_h": 24,
    "digest_dir": "data",
    "approval_items": 8,
    "loop_sites": 6,
    "money_sites": 8,
}
DANGGEUN = "danggeun"


def _parse(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _in_window(value: Any, start: datetime) -> bool:
    moment = _parse(value)
    if moment is None:
        return False
    try:
        return moment >= start
    except TypeError:  # 시간대 없는 값과 섞이면 문자열 앞자리로 비교합니다
        return str(value)[:19] >= start.strftime("%Y-%m-%dT%H:%M:%S")


def _money(value: Any) -> str:
    try:
        return f"{int(round(float(value))):,}원"
    except (TypeError, ValueError):
        return "-"


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return dict(data) if isinstance(data, Mapping) else {}


def build(
    conn,
    *,
    day: str | None = None,
    now: datetime | None = None,
    lookback_h: int = DEFAULT_CONFIG["lookback_h"],
    work_root: str | Path | None = None,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """지난 ``lookback_h`` 시간을 한 장으로 모읍니다 (파일을 쓰지 않습니다)."""
    conf = {**DEFAULT_CONFIG, **dict(config or {})}
    moment = (now or datetime.now().astimezone())
    start = moment - timedelta(hours=float(lookback_h))
    base = Path(work_root) if work_root else Path(".")
    data_dir = base / str(conf["digest_dir"])

    # --- 릴레이
    relay_rows = []
    for run in db.list_relay_runs(conn, limit=50):
        stamp = run.get("started_epoch")
        if stamp is not None:
            if float(stamp) < start.timestamp():
                continue
        elif not _in_window(run.get("started_at"), start):
            continue
        relay_rows.append(run)
    relay_by_status: dict[str, int] = {}
    for run in relay_rows:
        key = str(run.get("status") or "unknown")
        relay_by_status[key] = relay_by_status.get(key, 0) + 1
    latest = db.latest_relay_run(conn)

    # --- 일감
    tasks = db.list_tasks(conn, limit=500)
    done = [
        {
            "id": task.get("id"),
            "kind": task.get("kind"),
            "title": task.get("title"),
            "worker": task.get("worker"),
            "finished_at": task.get("finished_at"),
        }
        for task in tasks
        if task.get("status") == "done" and _in_window(task.get("finished_at"), start)
    ]
    failed = [
        {
            "id": task.get("id"),
            "kind": task.get("kind"),
            "title": task.get("title"),
            "error": (task.get("error") or "")[:160],
            "finished_at": task.get("finished_at"),
        }
        for task in tasks
        if task.get("status") == "failed" and _in_window(task.get("finished_at"), start)
    ]
    queue = work_queue.summary(conn)

    # --- 승인
    approvals = approval_queue.summary(conn)
    pending_items = [
        {
            "id": item.get("id"),
            "kind": item.get("kind"),
            "risk": item.get("risk"),
            "title": item.get("title"),
            "summary": item.get("summary"),
            "created_at": item.get("created_at"),
        }
        for item in (approvals.get("items") or [])[: int(conf["approval_items"])]
    ]

    # --- 원싸이클 막힌 고리
    board = one_cycle.summary_from_db(conn)
    loops = [
        {
            "stage": bucket.get("stage"),
            "label": bucket.get("label"),
            "owner": bucket.get("owner"),
            "count": bucket.get("count"),
            "sites": [
                {"name": site.get("name"), "reason": site.get("reason")}
                for site in (bucket.get("sites") or [])[: int(conf["loop_sites"])]
            ],
        }
        for bucket in board.get("open_loops") or []
    ]

    # --- 돈
    reconcile_file = invoice_reconciler.load_report(data_dir / "reconcile.json")
    billing_file = _read_json(data_dir / "billing.json")
    money = {
        "reconcile_at": (reconcile_file or {}).get("at"),
        "reconcile_month": (reconcile_file or {}).get("month"),
        "billed": ((reconcile_file or {}).get("totals") or {}).get("billed", 0),
        "paid": ((reconcile_file or {}).get("totals") or {}).get("paid", 0),
        "receivable": ((reconcile_file or {}).get("totals") or {}).get("receivable", 0),
        "overdue": [
            {
                "site": row.get("site"),
                "partner": row.get("partner"),
                "receivable": row.get("receivable"),
                "days_open": row.get("days_open"),
            }
            for row in (reconcile_file or {}).get("overdue") or []
        ][: int(conf["money_sites"])],
        "missing": [
            {"site": row.get("site"), "partner": row.get("partner"), "paid": row.get("paid")}
            for row in (reconcile_file or {}).get("missing") or []
        ][: int(conf["money_sites"])],
        "billing_missing": list(billing_file.get("missing") or [])[: int(conf["money_sites"])],
        "billing_unpaid": list(billing_file.get("unpaid") or [])[: int(conf["money_sites"])],
        "unpaid_sites": list(board.get("unpaid") or [])[: int(conf["money_sites"])],
        "missing_sites": list(board.get("missing_statements") or [])[: int(conf["money_sites"])],
        "source": "reconcile" if reconcile_file else ("billing" if billing_file else "one_cycle"),
    }

    # --- 게시·당근
    publish = publish_queue.summary(conn)
    danggeun = next(
        (item for item in publish.get("channels") or [] if item.get("channel") == DANGGEUN),
        {},
    )
    publishing = {
        "day": publish.get("day"),
        "danggeun": {
            "used": danggeun.get("used", 0),
            "limit": danggeun.get("limit", publish_queue.DEFAULT_LIMITS[DANGGEUN]),
            "remaining": danggeun.get("remaining", 0),
            "reserved_days": list(danggeun.get("reserved_days") or [])[:7],
        },
        "queued": {key: value for key, value in (publish.get("counts") or {}).items() if value},
        "upcoming": len(publish.get("upcoming") or []),
    }

    # --- 알림
    alerts = [
        {"id": item.get("id"), "kind": item.get("kind"), "severity": item.get("severity"),
         "title": item.get("title"), "created_at": item.get("created_at")}
        for item in db.list_alerts(conn, status="open", limit=10)
    ]

    digest = {
        "day": day or moment.date().isoformat(),
        "generated_at": moment.isoformat(timespec="seconds"),
        "lookback_h": int(lookback_h),
        "relay": {
            "runs": len(relay_rows),
            "by_status": relay_by_status,
            "tasks_done": sum(int(run.get("tasks_done") or 0) for run in relay_rows),
            "tasks_failed": sum(int(run.get("tasks_failed") or 0) for run in relay_rows),
            "latest": {
                "id": (latest or {}).get("id"),
                "status": (latest or {}).get("status"),
                "stage": (latest or {}).get("stage"),
                "heartbeat_age_s": (latest or {}).get("heartbeat_at_age_s"),
                "cycles_completed": (latest or {}).get("cycles_completed"),
            } if latest else None,
        },
        "tasks": {
            "done": done,
            "failed": failed,
            "counts": {"done": len(done), "failed": len(failed)},
            "queue": {
                "total": queue.get("total", 0),
                "due": queue.get("due", 0),
                "by_status": queue.get("by_status", {}),
            },
        },
        "approvals": {
            "pending": approvals.get("pending", 0),
            "high_risk": approvals.get("high_risk", 0),
            "oldest_pending_at": approvals.get("oldest_pending_at"),
            "items": pending_items,
        },
        "loops": loops,
        "money": money,
        "publish": publishing,
        "alerts": alerts,
    }
    digest["counts"] = {
        "relay_runs": digest["relay"]["runs"],
        "tasks_done": len(done),
        "tasks_failed": len(failed),
        "approvals": approvals.get("pending", 0),
        "blocked_loops": sum(int(bucket.get("count") or 0) for bucket in loops),
        "receivable": money["receivable"],
        "overdue": len(money["overdue"]),
        "danggeun_remaining": publishing["danggeun"]["remaining"],
        "alerts": len(alerts),
    }
    digest["headline"] = headline(digest)
    return digest


def headline(digest: Mapping[str, Any]) -> str:
    """한 줄 요약."""
    counts = digest.get("counts") or {}
    parts = [
        f"릴레이 {counts.get('relay_runs', 0)}회",
        f"완료 {counts.get('tasks_done', 0)} · 실패 {counts.get('tasks_failed', 0)}",
        f"승인 대기 {counts.get('approvals', 0)}",
        f"막힌 현장 {counts.get('blocked_loops', 0)}",
        f"남은 돈 {_money(counts.get('receivable', 0))}",
        f"당근 {counts.get('danggeun_remaining', 0)}건 남음",
    ]
    return " · ".join(parts)


def render_markdown(digest: Mapping[str, Any]) -> str:
    """일일 리포트 → Markdown (사람이 읽는 본문)."""
    relay = digest.get("relay") or {}
    tasks = digest.get("tasks") or {}
    approvals = digest.get("approvals") or {}
    money = digest.get("money") or {}
    publish = digest.get("publish") or {}
    lines: list[str] = []
    lines.append(f"# 일일 리포트 — {digest.get('day')}")
    lines.append("")
    lines.append(f"**한 줄** — {digest.get('headline')}")
    lines.append("")
    lines.append(f"- 만든 때: {str(digest.get('generated_at', '')).replace('T', ' ')}")
    lines.append(f"- 보는 구간: 지난 {digest.get('lookback_h', 24)}시간")
    lines.append("")

    lines.append("## 1. 릴레이")
    latest = relay.get("latest") or {}
    if relay.get("runs"):
        by_status = ", ".join(f"{key} {value}" for key, value in (relay.get("by_status") or {}).items())
        lines.append(f"- 실행 {relay.get('runs')}회 ({by_status})")
        lines.append(f"- 끝낸 일 {relay.get('tasks_done', 0)} · 실패 {relay.get('tasks_failed', 0)}")
    else:
        lines.append("- 지난 구간에 돈 릴레이가 없습니다.")
    if latest:
        beat = latest.get("heartbeat_age_s")
        beat_text = "기록 없음" if beat is None else (f"{int(beat)}초 전" if beat < 120 else f"{int(beat / 60)}분 전")
        lines.append(
            f"- 마지막 #{latest.get('id')} · {latest.get('status')} · 단계 {latest.get('stage')} · 심장박동 {beat_text}"
        )
    lines.append("")

    lines.append("## 2. 일감")
    done = tasks.get("done") or []
    failed = tasks.get("failed") or []
    lines.append(f"### 끝난 일 ({len(done)})")
    if done:
        for task in done[:20]:
            lines.append(f"- [{task.get('kind')}] {task.get('title')} — {task.get('worker') or '-'}")
    else:
        lines.append("- 없음")
    lines.append("")
    lines.append(f"### 실패한 일 ({len(failed)})")
    if failed:
        for task in failed[:20]:
            lines.append(f"- [{task.get('kind')}] {task.get('title')} — {task.get('error') or '이유 없음'}")
    else:
        lines.append("- 없음")
    queue = tasks.get("queue") or {}
    lines.append("")
    lines.append(
        f"### 큐 — 전체 {queue.get('total', 0)} · 지금 할 수 있음 {queue.get('due', 0)}"
    )
    by_status = ", ".join(f"{key} {value}" for key, value in (queue.get("by_status") or {}).items())
    if by_status:
        lines.append(f"- {by_status}")
    lines.append("")

    lines.append(f"## 3. 승인 대기 ({approvals.get('pending', 0)})")
    if approvals.get("high_risk"):
        lines.append(f"- 되돌리기 어려운 일 {approvals.get('high_risk')}건")
    items = approvals.get("items") or []
    if items:
        for item in items:
            lines.append(f"- [{item.get('risk')}/{item.get('kind')}] {item.get('title')} — {item.get('summary') or ''}")
    else:
        lines.append("- 없음")
    lines.append("")

    lines.append("## 4. 원싸이클 막힌 현장")
    loops = digest.get("loops") or []
    if loops:
        for bucket in loops:
            names = ", ".join(
                f"{site.get('name')}({site.get('reason')})" for site in bucket.get("sites") or []
            )
            lines.append(f"- **{bucket.get('label')}** ({bucket.get('owner')}) {bucket.get('count')}곳 — {names}")
    else:
        lines.append("- 막힌 고리 없음")
    lines.append("")

    lines.append("## 5. 미수금")
    lines.append(
        f"- 내역서 {_money(money.get('billed'))} · 입금 {_money(money.get('paid'))} · 남은 돈 {_money(money.get('receivable'))}"
    )
    if money.get("reconcile_month"):
        lines.append(f"- 대사 기준 {money.get('reconcile_month')} (출처: {money.get('source')})")
    for row in money.get("overdue") or []:
        lines.append(
            f"- 연체: {row.get('site')} ({row.get('partner')}) {_money(row.get('receivable'))} · {row.get('days_open')}일"
        )
    for row in money.get("missing") or []:
        lines.append(f"- 내역서 누락: {row.get('site')} ({row.get('partner')}) · 입금 {_money(row.get('paid'))}")
    for row in money.get("billing_missing") or []:
        lines.append(f"- 내역서 빠짐: {row.get('partner')} {row.get('month')} — {row.get('reason')}")
    for row in money.get("billing_unpaid") or []:
        lines.append(f"- 남은 돈: {row.get('site')} — {row.get('reason')}")
    if not any(
        money.get(key)
        for key in ("overdue", "missing", "billing_missing", "billing_unpaid")
    ):
        for name in money.get("unpaid_sites") or []:
            lines.append(f"- 수금 열림: {name}")
        for name in money.get("missing_sites") or []:
            lines.append(f"- 내역서 없음: {name}")
    lines.append("")

    lines.append("## 6. 게시·당근")
    danggeun = publish.get("danggeun") or {}
    lines.append(
        f"- 당근 오늘 {danggeun.get('used', 0)}/{danggeun.get('limit', 5)}건 · 남음 {danggeun.get('remaining', 0)}"
    )
    if danggeun.get("reserved_days"):
        lines.append(f"- 예약된 날: {', '.join(danggeun.get('reserved_days') or [])}")
    queued = publish.get("queued") or {}
    if queued:
        lines.append("- 큐: " + ", ".join(f"{key} {value}" for key, value in queued.items()))
    lines.append("")

    lines.append("## 7. 알림")
    alerts = digest.get("alerts") or []
    if alerts:
        for alert in alerts:
            lines.append(f"- [{alert.get('severity')}] {alert.get('title')}")
    else:
        lines.append("- 열린 알림 없음")
    lines.append("")
    return "\n".join(lines)


def save(
    conn,
    *,
    day: str | None = None,
    now: datetime | None = None,
    lookback_h: int = DEFAULT_CONFIG["lookback_h"],
    work_root: str | Path | None = None,
    out_dir: str | Path | None = None,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """리포트를 만들어 ``data/daily_digest_YYYY-MM-DD.md`` · ``.json`` 로 저장합니다."""
    conf = {**DEFAULT_CONFIG, **dict(config or {})}
    digest = build(conn, day=day, now=now, lookback_h=lookback_h, work_root=work_root, config=conf)
    folder = Path(out_dir).expanduser() if out_dir else (
        (Path(work_root) if work_root else Path(".")) / str(conf["digest_dir"])
    )
    folder.mkdir(parents=True, exist_ok=True)
    markdown = render_markdown(digest)
    md_path = folder / f"daily_digest_{digest['day']}.md"
    json_path = folder / f"daily_digest_{digest['day']}.json"
    md_path.write_text(markdown + "\n", encoding="utf-8")
    json_path.write_text(
        json.dumps(digest, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    return {
        "ok": True,
        "day": digest["day"],
        "headline": digest["headline"],
        "counts": digest["counts"],
        "markdown": markdown,
        "md": md_path.as_posix(),
        "json": json_path.as_posix(),
        "digest": digest,
    }


def load(day: str | None = None, *, work_root: str | Path | None = None) -> dict[str, Any] | None:
    """저장해 둔 오늘 리포트 (없으면 ``None``)."""
    target_day = day or datetime.now().astimezone().date().isoformat()
    folder = (Path(work_root) if work_root else Path(".")) / "data"
    return _read_json(folder / f"daily_digest_{target_day}.json") or None


def digest_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 일일 리포트를 만들어 남깁니다."""
    workdir = Path(str(given.get("workdir") or "."))
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        result = save(
            conn,
            day=params.get("day"),
            lookback_h=int(params.get("lookback_h") or DEFAULT_CONFIG["lookback_h"]),
            work_root=workdir,
            out_dir=params.get("out_dir"),
        )
    finally:
        conn.close()
    return {
        "ok": True,
        "day": result["day"],
        "headline": result["headline"],
        "counts": result["counts"],
        "report": result["md"],
    }
