"""월간 경영 리포트 — 매출·미수금·공정 분포·마진·홍보·릴레이를 한 장으로.

``data/monthly_report_YYYY-MM.md`` 와 ``.html`` 을 만듭니다. 숫자는 모두 로컬 기록에서
나오고, 추정치는 ``cost_source: "ratio"`` 처럼 **추정임을 표시**합니다.

구성:

1. 요약 (매출·입금·미수금·마진·현장 수)
2. 매출·수금 (대사 결과)
3. 공정 분포 (보증 판·원싸이클)
4. 마진 (``quote_engine.margin_report``)
5. 홍보 (게시 큐·올린 건)
6. 릴레이·일감 (성공/실패)
7. 승인 (승인·거절·대기)
8. 보증·알림 (다음 달 챙길 것)

    from woocheol import monthly_report
    report = monthly_report.build(conn, month="2026-11")
    paths = monthly_report.save(report)

개인정보: 현장 이름·금액만 씁니다. 연락처는 읽지 않습니다.
"""

from __future__ import annotations

import html
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

from woocheol import db

DEFAULT_DIR = "data"


def _month(value: Any = None, now: datetime | None = None) -> str:
    text = str(value or "").strip()
    if len(text) == 7 and text[4] == "-":
        return text
    moment = now or datetime.now().astimezone()
    return moment.date().isoformat()[:7]


def _prev_month(month: str) -> str:
    year, mon = (int(part) for part in month.split("-"))
    return f"{year - 1}-12" if mon == 1 else f"{year}-{mon - 1:02d}"


def _money(value: Any) -> str:
    try:
        return f"{int(round(float(value or 0))):,}원"
    except (TypeError, ValueError):
        return "0원"


def _in_month(value: Any, month: str) -> bool:
    return str(value or "")[:7] == month


def _read_json(path: Path) -> dict[str, Any]:
    try:
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return dict(data) if isinstance(data, Mapping) else {}


def _trade_counts(root: Path, conn) -> dict[str, int]:
    """공정 분포 — 보증 판 우선, 없으면 원싸이클 작업보고 근거."""
    warranty = _read_json(root / "data" / "warranty.json")
    counts: dict[str, int] = {}
    for row in warranty.get("sites") or []:
        if not isinstance(row, Mapping):
            continue
        for trade in row.get("trades") or []:
            name = str(trade or "").strip()
            if name:
                counts[name] = counts.get(name, 0) + 1
    if counts or conn is None:
        return counts
    try:
        rows = db.list_one_cycle_sites(conn, limit=2000)
    except Exception:  # noqa: BLE001
        return counts
    for row in rows:
        stages = row.get("stages") or {}
        block = stages.get("3_작업보고") if isinstance(stages, Mapping) else {}
        for evidence in (block or {}).get("evidence") or [] if isinstance(block, Mapping) else []:
            detail = str(evidence.get("detail") or "")
            for part in detail.replace("/", " ").replace(",", " ").split():
                if part and len(part) <= 12:
                    counts[part] = counts.get(part, 0) + 1
    return counts


def _publish_stats(conn, root: Path, month: str) -> dict[str, Any]:
    rows = db.list_publish(conn, limit=1000) if conn is not None else []
    in_month = [
        row for row in rows
        if _in_month(row.get("posted_at") or row.get("scheduled_for") or row.get("created_at"), month)
    ]
    by_channel: dict[str, int] = {}
    posted = 0
    for row in in_month:
        channel = str(row.get("channel") or "-")
        by_channel[channel] = by_channel.get(channel, 0) + 1
        if str(row.get("status")) == "posted":
            posted += 1
    manmool = _read_json(root / "data" / "case_publish_report.json")
    return {
        "total": len(in_month),
        "posted": posted,
        "queued": sum(1 for row in in_month if str(row.get("status")) in ("queued", "staged")),
        "by_channel": by_channel,
        "manmool_cases": int((manmool.get("summary") or {}).get("published", 0))
        if isinstance(manmool.get("summary"), Mapping) else 0,
    }


def _relay_stats(conn, month: str) -> dict[str, Any]:
    runs = db.list_relay_runs(conn, limit=500) if conn is not None else []
    picked = [run for run in runs if _in_month(run.get("started_at"), month)]
    return {
        "runs": len(picked),
        "tasks_done": sum(int(run.get("tasks_done") or 0) for run in picked),
        "tasks_failed": sum(int(run.get("tasks_failed") or 0) for run in picked),
        "statuses": {str(run.get("status")): sum(1 for item in picked if str(item.get("status")) == str(run.get("status")))
                     for run in picked},
    }


def _task_stats(conn, month: str) -> dict[str, Any]:
    tasks = db.list_tasks(conn, limit=2000) if conn is not None else []
    done = [task for task in tasks if str(task.get("status")) == "done" and _in_month(task.get("finished_at"), month)]
    failed = [task for task in tasks if str(task.get("status")) == "failed" and _in_month(task.get("finished_at"), month)]
    queued = [task for task in tasks if str(task.get("status")) in ("queued", "running", "blocked")]
    return {"done": len(done), "failed": len(failed), "open": len(queued)}


def _approval_stats(conn, month: str) -> dict[str, Any]:
    items = db.list_approvals(conn, status=None, limit=2000) if conn is not None else []
    approved = sum(1 for item in items if str(item.get("status")) == "approved" and _in_month(item.get("decided_at"), month))
    rejected = sum(1 for item in items if str(item.get("status")) == "rejected" and _in_month(item.get("decided_at"), month))
    pending = sum(1 for item in items if str(item.get("status")) == "pending")
    return {"approved": approved, "rejected": rejected, "pending": pending}


def build(
    conn=None,
    *,
    month: str | None = None,
    root: str | os.PathLike[str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """한 달 경영 리포트 (파일을 쓰지 않습니다)."""
    from woocheol import invoice_reconciler, notifier, quote_engine, warranty_tracker

    base = Path(root) if root else Path.cwd()
    target = _month(month, now)
    reconcile = invoice_reconciler.load_report(base / "data" / "reconcile.json")
    if reconcile is None and conn is not None:
        reconcile = invoice_reconciler.summary(conn, month=target)
    reconcile = dict(reconcile or {})
    rows = [row for row in reconcile.get("rows") or [] if isinstance(row, Mapping)]
    if reconcile.get("month") and str(reconcile["month"])[:7] != target:
        month_rows = [row for row in rows if str(row.get("month") or "")[:7] == target]
    else:
        month_rows = [
            row for row in rows
            if not row.get("month") or str(row.get("month"))[:7] == target
        ]
    revenue = sum(int(row.get("billed") or 0) for row in month_rows)
    paid = sum(int(row.get("paid") or 0) for row in month_rows)
    receivable = sum(int(row.get("receivable") or 0) for row in month_rows)
    overdue = [row for row in reconcile.get("overdue") or [] if isinstance(row, Mapping)]

    margin = quote_engine.margin_report(conn, root=base, month=target, reconcile=reconcile)
    warranty = warranty_tracker.summary(conn, root=base)
    alerts = notifier.summary(base)
    publish = _publish_stats(conn, base, target)
    relay = _relay_stats(conn, target)
    tasks = _task_stats(conn, target)
    approvals = _approval_stats(conn, target)

    report: dict[str, Any] = {
        "ok": True,
        "month": target,
        "previous_month": _prev_month(target),
        "generated_at": db.now_iso(),
        "money": {
            "billed": revenue,
            "paid": paid,
            "receivable": receivable,
            "collection_pct": round(paid / revenue * 100, 1) if revenue else 0.0,
            "overdue_count": len(overdue),
            "overdue_amount": sum(int(row.get("receivable") or 0) for row in overdue),
            "sites": len(month_rows),
            "source": "reconcile" if reconcile else "none",
        },
        "margin": {
            "revenue": margin["totals"]["revenue"],
            "cost": margin["totals"]["cost"],
            "margin": margin["totals"]["margin"],
            "margin_pct": margin["totals"]["margin_pct"],
            "estimated_sites": margin["counts"]["ratio"],
            "priced_sites": margin["counts"]["unit_prices"],
            "worst": (margin.get("sites") or [{}])[0].get("site") if margin.get("sites") else None,
            "sites": (margin.get("sites") or [])[:20],
        },
        "trades": dict(sorted(_trade_counts(base, conn).items(), key=lambda item: (-item[1], item[0]))),
        "publish": publish,
        "relay": relay,
        "tasks": tasks,
        "approvals": approvals,
        "warranty": {
            "sites": warranty["counts"]["sites"],
            "expiring": warranty["counts"]["expiring"],
            "expired": warranty["counts"]["expired"],
            "free_check": warranty["counts"]["free_check"],
            "review_candidates": warranty["counts"]["review_candidates"],
        },
        "alerts": {
            "unread": alerts["counts"]["unread"],
            "by_kind": alerts["by_kind"],
        },
    }
    report["counts"] = {
        "sites": report["money"]["sites"],
        "revenue": revenue,
        "receivable": receivable,
        "margin_pct": report["margin"]["margin_pct"],
        "publish": publish["total"],
        "relay_done": relay["tasks_done"],
        "relay_failed": relay["tasks_failed"],
        "approvals_pending": approvals["pending"],
        "warranty_expiring": warranty["counts"]["expiring"],
        "alerts": alerts["counts"]["unread"],
    }
    report["headline"] = (
        f"{target} 매출 {_money(revenue)} · 입금 {_money(paid)} · 미수 {_money(receivable)}"
        f" · 마진 {report['margin']['margin_pct']}% · 홍보 {publish['posted']}건"
    )
    return report


def render_markdown(report: Mapping[str, Any]) -> str:
    """사람이 읽는 Markdown 한 장."""
    month = report.get("month")
    money = report.get("money") or {}
    margin = report.get("margin") or {}
    publish = report.get("publish") or {}
    relay = report.get("relay") or {}
    tasks = report.get("tasks") or {}
    approvals = report.get("approvals") or {}
    warranty = report.get("warranty") or {}
    lines = [
        f"# {month} 월간 경영 리포트",
        "",
        f"> {report.get('headline', '')}",
        f"> 만든 시각: {report.get('generated_at')}",
        "",
        "## 1. 요약",
        "",
        "| 항목 | 값 |",
        "|---|---|",
        f"| 매출(내역서) | {_money(money.get('billed'))} |",
        f"| 입금 | {_money(money.get('paid'))} ({money.get('collection_pct', 0)}%) |",
        f"| 미수금 | {_money(money.get('receivable'))} · 연체 {money.get('overdue_count', 0)}건 {_money(money.get('overdue_amount'))} |",
        f"| 예상 마진 | {_money(margin.get('margin'))} ({margin.get('margin_pct', 0)}%) |",
        f"| 현장 | {money.get('sites', 0)}곳 |",
        f"| 홍보 | 게시 {publish.get('posted', 0)}건 · 대기 {publish.get('queued', 0)}건 |",
        "",
        "## 2. 매출·수금",
        "",
        f"- 내역서 {_money(money.get('billed'))} · 입금 {_money(money.get('paid'))} · 남은 돈 {_money(money.get('receivable'))}",
        f"- 연체 {money.get('overdue_count', 0)}건 · {_money(money.get('overdue_amount'))}",
        "",
        "## 3. 공정 분포",
        "",
    ]
    trades = report.get("trades") or {}
    if trades:
        lines += ["| 공정 | 현장 수 |", "|---|---|"]
        lines += [f"| {name} | {count} |" for name, count in list(trades.items())[:15]]
    else:
        lines.append("- 보증 판이나 원싸이클에 공정 기록이 아직 없습니다.")
    lines += [
        "",
        "## 4. 마진",
        "",
        f"- 예상 마진 {_money(margin.get('margin'))} · 마진율 {margin.get('margin_pct', 0)}%",
        f"- 단가표 기준 {margin.get('priced_sites', 0)}곳 · 비율 추정 {margin.get('estimated_sites', 0)}곳",
    ]
    if margin.get("worst"):
        lines.append(f"- 가장 낮은 현장: {margin['worst']}")
    margin_sites = margin.get("sites") or []
    if margin_sites:
        lines += ["", "| 현장 | 매출 | 원가 | 마진율 | 근거 |", "|---|---|---|---|---|"]
        for site in margin_sites[:10]:
            lines.append(
                f"| {site.get('site')} | {_money(site.get('revenue'))} | {_money(site.get('cost'))}"
                f" | {site.get('margin_pct')}% | {'단가표' if site.get('cost_source') == 'unit_prices' else '비율 추정'} |"
            )
    lines += [
        "",
        "## 5. 홍보",
        "",
        f"- 게시 {publish.get('total', 0)}건 · 올림 {publish.get('posted', 0)}건 · 대기 {publish.get('queued', 0)}건",
    ]
    for channel, count in sorted((publish.get("by_channel") or {}).items()):
        lines.append(f"- {channel}: {count}건")
    lines += [
        "",
        "## 6. 릴레이·일감",
        "",
        f"- 릴레이 {relay.get('runs', 0)}회 · 완료 {relay.get('tasks_done', 0)} · 실패 {relay.get('tasks_failed', 0)}",
        f"- 일감 완료 {tasks.get('done', 0)} · 실패 {tasks.get('failed', 0)} · 남음 {tasks.get('open', 0)}",
        "",
        "## 7. 승인",
        "",
        f"- 승인 {approvals.get('approved', 0)} · 거절 {approvals.get('rejected', 0)} · 대기 {approvals.get('pending', 0)}",
        "",
        "## 8. 보증·알림 — 다음 달에 챙길 것",
        "",
        f"- 보증 현장 {warranty.get('sites', 0)} · 만료 임박 {warranty.get('expiring', 0)} · 끝남 {warranty.get('expired', 0)}",
        f"- 무상점검 {warranty.get('free_check', 0)} · 후기 후보 {warranty.get('review_candidates', 0)}",
        f"- 미확인 알림 {report.get('alerts', {}).get('unread', 0)}건",
        "",
        "---",
        "",
        "숫자는 로컬 기록(대사·보증·게시 큐·릴레이·승인 큐)에서 나옵니다. 마진 중 비율 추정은 실제 단가표가 아니라",
        "설정된 원가율로 계산한 값이므로, 정확한 마진은 해당 현장의 내역서 품목을 확인하세요.",
        "",
    ]
    return "\n".join(lines)


def render_html(report: Mapping[str, Any]) -> str:
    """인쇄·공유용 HTML 한 장 (외부 의존 없음)."""
    markdown = render_markdown(report)
    body: list[str] = []
    in_table = False
    title = f"{report.get('month')} 월간 경영 리포트"
    for line in markdown.splitlines():
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if all(set(cell) <= set("-: ") for cell in cells):
                continue
            if not in_table:
                body.append("<table>")
                in_table = True
                tag = "th"
            else:
                tag = "td"
            body.append("<tr>" + "".join(f"<{tag}>{html.escape(cell)}</{tag}>" for cell in cells) + "</tr>")
            continue
        if in_table:
            body.append("</table>")
            in_table = False
        if line.startswith("# "):
            body.append(f"<h1>{html.escape(line[2:])}</h1>")
        elif line.startswith("## "):
            body.append(f"<h2>{html.escape(line[3:])}</h2>")
        elif line.startswith("> "):
            body.append(f"<p class=lead>{html.escape(line[2:])}</p>")
        elif line.startswith("- "):
            body.append(f"<li>{html.escape(line[2:])}</li>")
        elif line.strip() == "---":
            body.append("<hr>")
        elif line.strip():
            body.append(f"<p>{html.escape(line)}</p>")
    if in_table:
        body.append("</table>")
    return (
        "<!doctype html><html lang=ko><head><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width, initial-scale=1'>"
        f"<title>{html.escape(title)}</title><style>"
        "body{font:15px/1.6 'Malgun Gothic','Apple SD Gothic Neo',system-ui,sans-serif;max-width:900px;margin:32px auto;padding:0 18px;color:#1c2330}"
        "h1{font-size:24px;margin-bottom:4px}h2{font-size:17px;margin-top:28px;border-bottom:1px solid #e5e7eb;padding-bottom:6px}"
        ".lead{color:#374151;background:#f5f6f8;border-radius:10px;padding:10px 14px}"
        "table{border-collapse:collapse;width:100%;margin:8px 0;font-size:14px}"
        "th,td{border-bottom:1px solid #e5e7eb;padding:7px 8px;text-align:left}th{color:#6b7280}"
        "li{margin:3px 0}hr{border:0;border-top:1px solid #e5e7eb;margin:28px 0}"
        "@media print{body{margin:0;max-width:none}}"
        "</style></head><body>" + "".join(body) + "</body></html>"
    )


def save(
    report: Mapping[str, Any],
    *,
    root: str | os.PathLike[str] | None = None,
    out_dir: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """``data/monthly_report_YYYY-MM.md`` · ``.html`` · ``.json`` 저장."""
    base = Path(root) if root else Path.cwd()
    folder = Path(out_dir) if out_dir else base / DEFAULT_DIR
    if not folder.is_absolute():
        folder = base / folder
    folder.mkdir(parents=True, exist_ok=True)
    month = str(report.get("month") or _month())
    stem = folder / f"monthly_report_{month}"
    files = {}
    for suffix, text in (
        (".md", render_markdown(report)),
        (".html", render_html(report)),
        (".json", json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n"),
    ):
        target = Path(str(stem) + suffix)
        temp = target.with_name(target.name + ".tmp")
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, target)
        files[suffix.lstrip(".")] = str(target)
    return {"ok": True, "month": month, "files": files, "md": files["md"], "html": files["html"]}


def load(month: str | None = None, *, root: str | os.PathLike[str] | None = None) -> dict[str, Any] | None:
    base = Path(root) if root else Path.cwd()
    target = base / DEFAULT_DIR / f"monthly_report_{_month(month)}.json"
    data = _read_json(target)
    return data or None


def summary(
    conn=None,
    *,
    month: str | None = None,
    root: str | os.PathLike[str] | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """대시보드 — 저장된 리포트가 있으면 그대로, 없으면 지금 만든 초안."""
    stored = None if refresh else load(month, root=root)
    if stored is not None:
        return {**stored, "provisional": False, "markdown": render_markdown(stored)}
    report = build(conn, month=month, root=root)
    return {**report, "provisional": True, "markdown": render_markdown(report)}
