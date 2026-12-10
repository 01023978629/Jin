"""내역서-수금 자동 대사 · 협력사 정산기.

한 달이 끝나면 늘 하는 계산을 대신합니다.

- **작업내역서 금액**(``.xlsx`` · ``.csv`` · ``.json``)과 **수금 기록**(카톡봇
  ``수금이력.csv`` · 현장 앱 ``payLog``)을 현장·협력사 기준으로 맞춥니다.
- 판정: ``완납`` · ``부분입금``(잔액 계산) · ``미입금`` · ``과입금`` · ``내역서 누락``
- 미수금 위험도: ``normal`` · ``attention`` · ``overdue`` (경과일수 기준)
- 협력사별 월간 정산 요약과 **인쇄용 HTML 정산서 초안**(``render_partner_statement_html``)

파일 이름은 ``billing_cycle`` 과 같은 모양을 씁니다::

    작업내역서20261030_누수나라.xlsx
    2026-10_더케이_내역서.xlsx

정산서 파일은 ``data/reports/`` 아래에만 씁니다(gitignore). **실제 발송·결제는
여전히 ``approval_queue`` 승인 뒤에** 합니다 — 여기서는 초안과 승인 요청만 만듭니다.

    from woocheol import invoice_reconciler
    result = invoice_reconciler.scan(conn, month="2026-11",
                                     folder="작업내역서",
                                     csv_path="수금이력.csv")
    result["totals"]["receivable"], result["partners"]

공개 저장소이므로 실제 고객 이름·금액은 코드·시험에 넣지 않고, 계산 결과는
``data/`` 아래에만 남깁니다.
"""

from __future__ import annotations

import html
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from woocheol import approval_queue, billing_cycle, db, estimate_parser, one_cycle, settings

DEFAULT_CONFIG: dict[str, Any] = {
    "grace_days": 20,
    "attention_days": 30,
    "overdue_days": 45,
    "statement_dir": "작업내역서",
    "payment_csv": "수금이력.csv",
    "report_dir": "data/reports",
    "approval_limit": 5,
}

STATUS_LABELS = {
    "paid": "완납",
    "partial": "부분입금",
    "unpaid": "미입금",
    "overpaid": "과입금",
    "missing_statement": "내역서 누락",
}
STATUS_ORDER = ("overdue", "missing_statement", "unpaid", "partial", "overpaid", "paid")
RISK_LABELS = {"normal": "정상", "attention": "관찰", "overdue": "연체"}
RISK_ORDER = {key: index for index, key in enumerate(("normal", "attention", "overdue"))}
STATEMENT_SUFFIXES = (".xlsx", ".xlsm", ".csv", ".json")
DEFAULT_PARTNERS = one_cycle.DEFAULT_PARTNERS


def load_config(
    path: str | Path | None = None, root: str | Path | None = None
) -> tuple[dict[str, Any], list[str]]:
    """위험도 기준 일수·기본 폴더를 읽습니다 (``config/partners.json`` 재사용)."""
    warnings: list[str] = []
    if path:
        target = Path(path).expanduser()
        try:
            raw = json.loads(target.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"정산 설정을 읽지 못했습니다: {target} ({exc})") from None
    else:
        raw, warnings = settings.load_json("partners", {}, root)
    config = dict(DEFAULT_CONFIG)
    if isinstance(raw, Mapping):
        for key in ("grace_days", "attention_days", "overdue_days", "approval_limit"):
            if raw.get(key) is not None:
                try:
                    config[key] = max(0, int(raw[key]))
                except (TypeError, ValueError):
                    warnings.append(f"partners.json 의 {key} 값이 숫자가 아닙니다")
        for key in ("statement_dir", "payment_csv", "report_dir"):
            if raw.get(key):
                config[key] = str(raw[key])
    if config["attention_days"] < config["grace_days"]:
        config["attention_days"] = config["grace_days"]
    if config["overdue_days"] < config["attention_days"]:
        config["overdue_days"] = config["attention_days"]
    return config, warnings


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _int_amount(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(round(float(str(value).replace(",", "").replace("원", "").strip())))
    except (TypeError, ValueError):
        return None


def _date_of(value: Any) -> str | None:
    return one_cycle._date_of(value)


def _today(value: str | None = None) -> str:
    return (value or db.now_iso())[:10]


def days_between(start: Any, end: Any) -> int | None:
    """``YYYY-MM-DD`` 두 날 사이 일수 (음수 가능)."""
    first, second = _date_of(start), _date_of(end)
    if not first or not second:
        return None
    try:
        return (date.fromisoformat(second) - date.fromisoformat(first)).days
    except ValueError:
        return None


def risk_for(days: int | None, config: Mapping[str, Any] | None = None) -> str:
    """경과일수 → 위험도. 날짜를 모르면 ``normal``."""
    conf = {**DEFAULT_CONFIG, **dict(config or {})}
    if days is None or days < 0:
        return "normal"
    if days > int(conf["overdue_days"]):
        return "overdue"
    if days > int(conf["grace_days"]):
        return "attention"
    return "normal"


def status_for(*, billed: int | None, paid: int) -> str:
    """금액 → 판정. 내역서 금액을 모르면 '내역서 누락'으로 봅니다."""
    if billed is None:
        return "missing_statement"
    if paid <= 0:
        return "unpaid"
    balance = billed - paid
    if balance > 0:
        return "partial"
    if balance == 0:
        return "paid"
    return "overpaid"


# ---------------------------------------------------------------- 내역서 파일


def _site_from_name(stem: str, partner: str | None) -> str:
    """파일 이름에서 협력사·날짜를 걷어 낸 나머지를 현장 이름으로 씁니다."""
    text = _norm(stem)
    for word in ("작업내역서", "공사내역서", "내역서", "견적서", "청구서"):
        text = text.replace(word, " ")
    text = re.sub(r"(20\d{2})[-./]?(\d{2})[-./]?(\d{2})", " ", text)
    text = re.sub(r"(20\d{2})[-./]?(\d{2})", " ", text)
    if partner:
        text = text.replace(partner, " ")
    text = re.sub(r"[_·]+", " ", text)
    return _norm(text)


def read_statement(path: str | Path, *, config: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """내역서 파일 하나 → 현장·협력사·금액. 읽을 수 없으면 ``None``."""
    target = Path(path).expanduser()
    if target.suffix.lower() not in STATEMENT_SUFFIXES:
        return None
    conf = {**DEFAULT_CONFIG, **dict(config or {})}
    stem = target.stem
    partner = billing_cycle.partner_of(stem, {"partners": _partner_entries(conf)})
    site: str | None = None
    amount: int | None = None
    work_date: str | None = None
    error = ""
    try:
        estimate = estimate_parser.parse_estimate(target)
        site = _norm(estimate.site_name) or None
        work_date = estimate.date
        total = estimate.total if estimate.total is not None else estimate.items_total
        amount = _int_amount(total)
        if not partner:
            partner = billing_cycle.partner_of(
                f"{site or ''} {estimate.work_type or ''}", {"partners": _partner_entries(conf)}
            )
    except Exception as exc:  # noqa: BLE001 - 깨진 파일은 '내역서 누락'으로 남깁니다
        error = f"{type(exc).__name__}: {exc}"
    if not site:
        site = _site_from_name(stem, partner) or stem
    month = (work_date or "")[:7] or billing_cycle.month_of(stem) or ""
    return {
        "file": target.name,
        "path": target.as_posix(),
        "site": site,
        "partner": partner,
        "date": work_date,
        "month": month,
        "amount": amount,
        "amount_known": amount is not None and amount > 0,
        "kind": target.suffix.lower().lstrip("."),
        "error": error,
    }


def _partner_entries(config: Mapping[str, Any]) -> list[dict[str, Any]]:
    """billing_cycle 이 쓰는 협력사 모양으로 맞춥니다."""
    partners = config.get("partners")
    if isinstance(partners, Sequence) and not isinstance(partners, (str, bytes)):
        entries = []
        for item in partners:
            if isinstance(item, str):
                entries.append({"name": item, "aliases": []})
            elif isinstance(item, Mapping) and item.get("name"):
                entries.append(
                    {"name": str(item["name"]), "aliases": [str(a) for a in item.get("aliases") or []]}
                )
        if entries:
            return entries
    names = config.get("partner_names") or DEFAULT_PARTNERS
    return [{"name": str(name), "aliases": []} for name in names]


def load_statements(
    folder: str | Path | None,
    *,
    config: Mapping[str, Any] | None = None,
    recursive: bool = True,
) -> list[dict[str, Any]]:
    """내역서 폴더에서 파일을 읽어 금액·현장·협력사를 붙입니다."""
    if not folder:
        return []
    root = Path(folder).expanduser()
    if root.is_file():
        found = [read_statement(root, config=config)]
        return [item for item in found if item]
    if not root.is_dir():
        return []
    iterator = root.rglob("*") if recursive else root.glob("*")
    rows: list[dict[str, Any]] = []
    for path in sorted(iterator):
        if not path.is_file() or path.suffix.lower() not in STATEMENT_SUFFIXES:
            continue
        item = read_statement(path, config=config)
        if item:
            rows.append(item)
    return rows


# ---------------------------------------------------------------- 수금 기록


def load_payments(
    *,
    csv_path: str | Path | None = None,
    field_app: str | Path | None = None,
    config: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """수금이력 CSV 와 현장 앱 ``payLog`` 에서 입금을 모읍니다."""
    conf = {**DEFAULT_CONFIG, **dict(config or {})}
    partners = _partner_entries(conf)
    payments: list[dict[str, Any]] = []

    if csv_path:
        target = Path(csv_path).expanduser()
        for row in one_cycle.read_csv_rows(target):
            columns = {name: name for name in row}
            site = _norm(row.get(one_cycle.pick(columns, "site"), ""))
            if not site:
                continue
            memo = _norm(row.get(one_cycle.pick(columns, "memo"), ""))
            payments.append(
                {
                    "site": site,
                    "date": _date_of(row.get(one_cycle.pick(columns, "date"), "")),
                    "amount": _int_amount(row.get(one_cycle.pick(columns, "amount"), "")) or 0,
                    "memo": memo,
                    "partner": billing_cycle.partner_of(memo, {"partners": partners}),
                    "source": "수금이력",
                }
            )

    if field_app:
        for event in one_cycle.load_field_app(field_app):
            if event.kind != "payment":
                continue
            data = event.data if isinstance(event.data, Mapping) else {}
            payments.append(
                {
                    "site": event.site_name,
                    "date": event.date,
                    "amount": _int_amount(data.get("amount")) or 0,
                    "memo": event.detail,
                    "partner": event.partner,
                    "source": "현장앱",
                }
            )
    return payments


# ---------------------------------------------------------------- 대사


def _window_start(month: str | None) -> str | None:
    """그 달 1일. 이보다 앞선 입금은 그 전달 내역서 몫이라 여기서 세지 않습니다."""
    if not month:
        return None
    try:
        return date.fromisoformat(f"{month}-01").isoformat()
    except ValueError:
        return None


def reconcile(
    statements: Sequence[Mapping[str, Any]],
    payments: Sequence[Mapping[str, Any]],
    *,
    sites: Sequence[Mapping[str, Any]] | None = None,
    month: str | None = None,
    config: Mapping[str, Any] | None = None,
    aliases: Mapping[str, str] | None = None,
    today: str | None = None,
) -> dict[str, Any]:
    """내역서와 입금 기록을 현장·협력사별로 맞춥니다."""
    conf = {**DEFAULT_CONFIG, **dict(config or {})}
    alias_map = one_cycle.AliasMap(aliases or {})
    now = _today(today)
    window = _window_start(month)

    def keeps(item: Mapping[str, Any]) -> bool:
        if month and _norm(item.get("month")) != month:
            # 그 달 내역서만 대상으로 합니다. 날짜를 모르는 내역서는 남깁니다.
            if item.get("month"):
                return False
        return True

    def keep_payment(item: Mapping[str, Any]) -> bool:
        if not window:
            return True
        value = _date_of(item.get("date"))
        return value is None or value >= window

    # 현장마다 내역서가 있는 달을 미리 봅니다 (다른 달 정산에 속한 입금을 걸러 내려고).
    months_by_site: dict[str, set[str]] = {}
    for row in statements:
        name = _norm(row.get("site"))
        if not name:
            continue
        key = alias_map.resolve(name) or name
        value = _norm(row.get("month"))
        months_by_site.setdefault(key, set())
        if value:
            months_by_site[key].add(value)

    by_site: dict[str, dict[str, Any]] = {}

    def slot(name: str) -> dict[str, Any]:
        key = alias_map.resolve(name) or _norm(name)
        return by_site.setdefault(
            key,
            {
                "site": key,
                "partner": None,
                "statements": [],
                "payments": [],
                "work_date": None,
            },
        )

    for row in statements:
        if not keeps(row):
            continue
        name = _norm(row.get("site"))
        if not name:
            continue
        entry = slot(name)
        entry["statements"].append(dict(row))
        entry["partner"] = entry["partner"] or row.get("partner")

    for row in payments:
        if not keep_payment(row):
            continue
        name = _norm(row.get("site"))
        if not name:
            continue
        if month:
            key = alias_map.resolve(name) or name
            known_months = months_by_site.get(key) or set()
            if known_months and month not in known_months:
                # 이 현장 내역서는 다른 달에 있습니다 — 이번 달 몫이 아닙니다.
                continue
        entry = slot(name)
        entry["payments"].append(dict(row))
        entry["partner"] = entry["partner"] or row.get("partner")

    for site in sites or []:
        name = _norm(site.get("name"))
        if not name:
            continue
        work_date = _date_of(site.get("work_date"))
        if month and work_date and work_date[:7] != month:
            continue
        entry = slot(name)
        entry["partner"] = entry["partner"] or site.get("partner")
        if work_date and not entry["work_date"]:
            entry["work_date"] = work_date

    rows: list[dict[str, Any]] = []
    for key in sorted(by_site):
        entry = by_site[key]
        statements_here = entry["statements"]
        payments_here = entry["payments"]
        known = [row for row in statements_here if row.get("amount_known")]
        billed = sum(int(row.get("amount") or 0) for row in known) if known else None
        paid = sum(int(row.get("amount") or 0) for row in payments_here)
        status = status_for(billed=billed, paid=paid)
        balance = (billed or 0) - paid if billed is not None else None
        dates = [_date_of(row.get("date")) for row in statements_here if _date_of(row.get("date"))]
        start = min(dates) if dates else entry.get("work_date")
        if not dates and payments_here and status == "missing_statement":
            pay_dates = [_date_of(row.get("date")) for row in payments_here if _date_of(row.get("date"))]
            start = min(pay_dates) if pay_dates else start
        days = days_between(start, now) if start else None
        risk = "normal" if status in ("paid", "overpaid") else risk_for(days, conf)
        last_payment = max(
            (_date_of(row.get("date")) or "" for row in payments_here), default=""
        )
        rows.append(
            {
                "site": key,
                "partner": entry.get("partner") or "미지정",
                "month": month or (min(row.get("month") or "" for row in statements_here) if statements_here else ""),
                "status": status,
                "status_label": STATUS_LABELS[status],
                "risk": risk,
                "risk_label": RISK_LABELS[risk],
                "billed": billed,
                "paid": paid,
                "balance": balance,
                "receivable": max(0, balance) if balance is not None else 0,
                "overpaid": max(0, -balance) if balance is not None else 0,
                "days_open": days,
                "start_date": start,
                "last_payment": last_payment or None,
                "statements": [
                    {
                        "file": row.get("file"),
                        "date": row.get("date"),
                        "amount": row.get("amount"),
                        "error": row.get("error") or "",
                    }
                    for row in statements_here
                ],
                "statement_count": len(statements_here),
                "payments": [
                    {
                        "date": row.get("date"),
                        "amount": row.get("amount"),
                        "memo": row.get("memo"),
                        "source": row.get("source"),
                    }
                    for row in payments_here
                ],
            }
        )

    rows.sort(
        key=lambda item: (
            STATUS_ORDER.index(item["status"]),
            -RISK_ORDER.get(item["risk"], 0),
            -(item["receivable"] or 0),
            item["site"],
        )
    )
    totals = _totals(rows)
    return {
        "month": month,
        "rows": rows,
        "partners": _partner_summary(rows),
        "missing": [row for row in rows if row["status"] == "missing_statement"],
        "overdue": [row for row in rows if row["risk"] == "overdue" and row["receivable"] > 0],
        "totals": totals,
        "config": {key: conf[key] for key in ("grace_days", "attention_days", "overdue_days")},
        "at": db.now_iso(),
    }


def _totals(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    by_status = {key: 0 for key in STATUS_LABELS}
    by_risk = {key: 0 for key in RISK_LABELS}
    billed = paid = receivable = overpaid = 0
    unknown = 0
    for row in rows:
        by_status[row["status"]] = by_status.get(row["status"], 0) + 1
        by_risk[row["risk"]] = by_risk.get(row["risk"], 0) + 1
        if row.get("billed") is None:
            unknown += 1
        billed += int(row.get("billed") or 0)
        paid += int(row.get("paid") or 0)
        receivable += int(row.get("receivable") or 0)
        overpaid += int(row.get("overpaid") or 0)
    return {
        "sites": len(rows),
        "billed": billed,
        "paid": paid,
        "receivable": receivable,
        "overpaid": overpaid,
        "unverified": unknown,
        "by_status": by_status,
        "by_risk": by_risk,
    }


def _partner_summary(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        partner = str(row.get("partner") or "미지정")
        bucket = buckets.setdefault(
            partner,
            {
                "partner": partner,
                "sites": 0,
                "billed": 0,
                "paid": 0,
                "receivable": 0,
                "overpaid": 0,
                "unpaid": 0,
                "missing": 0,
                "overdue": 0,
                "rows": [],
            },
        )
        bucket["sites"] += 1
        bucket["billed"] += int(row.get("billed") or 0)
        bucket["paid"] += int(row.get("paid") or 0)
        bucket["receivable"] += int(row.get("receivable") or 0)
        bucket["overpaid"] += int(row.get("overpaid") or 0)
        if row["status"] in ("unpaid", "partial"):
            bucket["unpaid"] += 1
        if row["status"] == "missing_statement":
            bucket["missing"] += 1
        if row["risk"] == "overdue" and row.get("receivable"):
            bucket["overdue"] += 1
        bucket["rows"].append(row)
    ordered = sorted(
        buckets.values(),
        key=lambda item: (-item["receivable"], -item["sites"], item["partner"]),
    )
    for item in ordered:
        item["risk_label"] = RISK_LABELS["normal"]
        if item["overdue"]:
            item["risk_label"] = RISK_LABELS["overdue"]
        elif item["unpaid"] or item["missing"]:
            item["risk_label"] = RISK_LABELS["attention"]
    return ordered


# ---------------------------------------------------------------- 정산서 HTML


def _money(value: Any) -> str:
    if value is None:
        return "-"
    try:
        return f"{int(round(float(value))):,}원"
    except (TypeError, ValueError):
        return "-"


def render_partner_statement_html(
    partner: str,
    rows: Sequence[Mapping[str, Any]],
    *,
    month: str | None = None,
    totals: Mapping[str, Any] | None = None,
    generated_at: str | None = None,
    note: str = "금액은 작업내역서 파일과 수금 기록을 맞춘 초안입니다. 발송 전에 대표가 확인합니다.",
) -> str:
    """협력사별 인쇄용 정산서 초안(HTML 문자열)."""
    title = f"{month or '전체'} {partner} 정산서" if month else f"{partner} 정산서"
    sums = dict(totals or {})
    if not sums:
        sums = {
            "billed": sum(int(row.get("billed") or 0) for row in rows),
            "paid": sum(int(row.get("paid") or 0) for row in rows),
            "receivable": sum(int(row.get("receivable") or 0) for row in rows),
            "sites": len(rows),
        }
    stamp = generated_at or db.now_iso()
    body_rows = []
    for row in rows:
        body_rows.append(
            "<tr>"
            f"<td>{html.escape(str(row.get('site') or ''))}</td>"
            f"<td>{html.escape(str(row.get('start_date') or '-'))}</td>"
            f"<td class='num'>{_money(row.get('billed'))}</td>"
            f"<td class='num'>{_money(row.get('paid'))}</td>"
            f"<td class='num'>{_money(row.get('balance'))}</td>"
            f"<td>{html.escape(str(row.get('status_label') or row.get('status') or ''))}</td>"
            f"<td>{html.escape(str(row.get('risk_label') or row.get('risk') or ''))}</td>"
            "</tr>"
        )
    if not body_rows:
        body_rows.append("<tr><td colspan='7' class='empty'>해당 현장이 없습니다.</td></tr>")
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(title)}</title>
<style>
  body {{ font-family: "Malgun Gothic", "Apple SD Gothic Neo", system-ui, sans-serif; margin: 24px; color: #1c2330; }}
  h1 {{ font-size: 20px; margin: 0 0 4px; }}
  .muted {{ color: #6b7280; font-size: 12.5px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 14px; font-size: 13px; }}
  th, td {{ border: 1px solid #d7dce3; padding: 7px 8px; text-align: left; }}
  th {{ background: #f3f5f8; }}
  td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  tfoot td {{ font-weight: 700; background: #f8fafc; }}
  .empty {{ color: #6b7280; text-align: center; }}
  .sign {{ display: flex; gap: 32px; margin-top: 26px; font-size: 12.5px; color: #374151; }}
  .sign div {{ flex: 1; border-top: 1px solid #9aa6b6; padding-top: 6px; }}
  @media print {{ body {{ margin: 8mm; }} .no-print {{ display: none; }} }}
  @media (max-width: 640px) {{ body {{ margin: 12px; }} table {{ font-size: 12px; }} th, td {{ padding: 5px; }} }}
</style>
</head>
<body>
<h1>{html.escape(title)}</h1>
<p class="muted">만들 때 {html.escape(str(stamp)[:19].replace('T', ' '))} · 현장 {int(sums.get('sites') or 0)}곳</p>
<table>
  <thead>
    <tr><th>현장</th><th>기준일</th><th>내역서</th><th>입금</th><th>잔액</th><th>판정</th><th>위험</th></tr>
  </thead>
  <tbody>
    {''.join(body_rows)}
  </tbody>
  <tfoot>
    <tr>
      <td>합계</td><td>-</td>
      <td class="num">{_money(sums.get('billed'))}</td>
      <td class="num">{_money(sums.get('paid'))}</td>
      <td class="num">{_money(sums.get('receivable'))}</td>
      <td colspan="2">남은 돈 기준</td>
    </tr>
  </tfoot>
</table>
<div class="sign"><div>보낸 사람</div><div>받은 사람</div></div>
<p class="muted">{html.escape(note)}</p>
</body>
</html>
"""


def write_reports(
    result: Mapping[str, Any],
    out_dir: str | Path | None = None,
    *,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """대사 결과 → ``data/reports/`` 의 JSON + 협력사별 HTML. 승인 없이 보내지는 않습니다."""
    conf = {**DEFAULT_CONFIG, **dict(config or {})}
    folder = Path(out_dir).expanduser() if out_dir else Path(str(conf["report_dir"]))
    folder.mkdir(parents=True, exist_ok=True)
    month = str(result.get("month") or db.now_iso()[:7])
    written: list[str] = []
    json_path = folder / f"정산대사_{month}.json"
    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    written.append(json_path.as_posix())
    html_paths: dict[str, str] = {}
    for partner in result.get("partners") or []:
        name = str(partner.get("partner") or "미지정")
        safe = re.sub(r"[^0-9A-Za-z가-힣_-]+", "_", name)[:40] or "partner"
        html_path = folder / f"정산_{month}_{safe}.html"
        html_path.write_text(
            render_partner_statement_html(name, partner.get("rows") or [], month=month, totals=partner),
            encoding="utf-8",
        )
        html_paths[name] = html_path.as_posix()
        written.append(html_path.as_posix())
    return {"ok": True, "dir": folder.as_posix(), "json": json_path.as_posix(), "html": html_paths, "files": written}


def request_approvals(
    conn,
    result: Mapping[str, Any],
    *,
    limit: int = 5,
    month: str | None = None,
) -> list[dict[str, Any]]:
    """정산서 '발송'은 대표 승인 뒤에 — 승인 큐에 올리기만 합니다."""
    label = month or str(result.get("month") or db.now_iso()[:7])
    created: list[dict[str, Any]] = []
    for partner in (result.get("partners") or [])[: max(0, int(limit))]:
        name = str(partner.get("partner") or "미지정")
        if not partner.get("sites"):
            continue
        created.append(
            approval_queue.request(
                conn,
                kind="billing",
                title=f"{label} {name} 정산서 발송",
                summary=(
                    f"현장 {partner.get('sites')}곳 · 남은 돈 {_money(partner.get('receivable'))}"
                    f" · 미입금 {partner.get('unpaid')} · 내역서 누락 {partner.get('missing')}"
                ),
                payload={
                    "partner": name,
                    "month": label,
                    "receivable": partner.get("receivable"),
                    "sites": partner.get("sites"),
                    "report": f"data/reports/정산_{label}_{name}.html",
                },
                key=f"billing:settlement:{label}:{name}",
            )
        )
    return created


def alerts_for(result: Mapping[str, Any], *, limit: int = 20) -> list[dict[str, Any]]:
    """대사 결과 → 알림 초안 (``db.add_alert`` 에 그대로)."""
    alerts: list[dict[str, Any]] = []
    for row in (result.get("missing") or [])[:limit]:
        alerts.append(
            {
                "kind": "info",
                "severity": "warning",
                "title": f"내역서 누락: {row['site']}",
                "message": f"{row.get('partner')} · 입금 {_money(row.get('paid'))} · 내역서 금액을 확인하세요",
                "source": "reconcile",
            }
        )
    for row in (result.get("overdue") or [])[:limit]:
        alerts.append(
            {
                "kind": "info",
                "severity": "warning",
                "title": f"미수금 연체: {row['site']}",
                "message": (
                    f"{row.get('partner')} · 남은 돈 {_money(row.get('receivable'))}"
                    f" · {row.get('days_open')}일 경과"
                ),
                "source": "reconcile",
            }
        )
    return alerts


# ---------------------------------------------------------------- 한 번에


def scan(
    conn,
    *,
    month: str | None = None,
    folder: str | Path | None = None,
    csv_path: str | Path | None = None,
    field_app: str | Path | None = None,
    out_dir: str | Path | None = None,
    config: Mapping[str, Any] | None = None,
    sites: Sequence[Mapping[str, Any]] | None = None,
    notify: bool = True,
    today: str | None = None,
    write: bool = True,
    root: str | Path | None = None,
) -> dict[str, Any]:
    """폴더·CSV·DB 를 읽어 대사 → (필요하면) 알림·승인 요청 → 파일 저장."""
    conf, warnings = load_config(None, root)
    if config:
        conf = {**conf, **dict(config)}
    target_month = month or billing_cycle.shift_month(_today(today), -1)[:7]
    if sites is None:
        sites = [
            {
                "name": row["name"],
                "partner": row.get("partner"),
                "work_date": row.get("work_date"),
                "open_stages": row.get("open_stages") or [],
            }
            for row in db.list_one_cycle_sites(conn, limit=2000)
        ]
    statements = load_statements(folder, config=conf)
    payments = load_payments(csv_path=csv_path, field_app=field_app, config=conf)
    result = reconcile(
        statements,
        payments,
        sites=sites,
        month=target_month,
        config=conf,
        aliases=one_cycle.load_aliases(None, root)[0],
        today=today,
    )
    result["warnings"] = warnings + [
        f"내역서 파일을 읽지 못했습니다: {row['file']} ({row['error']})"
        for row in statements
        if row.get("error")
    ]
    result["sources"] = {
        "folder": str(folder) if folder else None,
        "csv": str(csv_path) if csv_path else None,
        "field_app": str(field_app) if field_app else None,
        "statements": len(statements),
        "payments": len(payments),
    }
    if write:
        report_dir = out_dir
        if report_dir is None:
            candidate = Path(str(conf["report_dir"]))
            report_dir = candidate if candidate.is_absolute() else (
                (Path(root) if root else Path(".")) / candidate
            )
        result["report"] = write_reports(result, report_dir, config=conf)
    if notify and conn is not None:
        for alert in alerts_for(result):
            db.add_alert(
                conn,
                kind=str(alert["kind"]),
                title=str(alert["title"]),
                message=str(alert.get("message") or ""),
                severity=str(alert.get("severity") or "info"),
                source=str(alert.get("source") or "reconcile"),
            )
        result["approvals"] = [
            {"id": item.get("id"), "title": item.get("title")}
            for item in request_approvals(
                conn, result, limit=int(conf.get("approval_limit", 5)), month=target_month
            )
        ]
    return result


def summary(conn, *, month: str | None = None) -> dict[str, Any]:
    """파일 없이 지금 아는 것만 — 대시보드 첫 화면용(내역서 누락·수금 열림)."""
    board = one_cycle.summary_from_db(conn)
    rows = []
    for site in board.get("sites") or []:
        open_stages = site.get("open_stages") or []
        if "4_내역서" not in open_stages and "5_수금" not in open_stages:
            continue
        rows.append(
            {
                "site": site["name"],
                "partner": site.get("partner") or "미지정",
                "work_date": site.get("work_date"),
                "status": "missing_statement" if "4_내역서" in open_stages else "unpaid",
                "status_label": STATUS_LABELS[
                    "missing_statement" if "4_내역서" in open_stages else "unpaid"
                ],
                "days_open": days_between(site.get("work_date"), _today()),
            }
        )
    return {
        "month": month,
        "rows": rows,
        "totals": {"sites": len(rows), "receivable": 0, "paid": 0, "billed": 0},
        "partners": [],
        "missing": [row for row in rows if row["status"] == "missing_statement"],
        "overdue": [],
        "provisional": True,
        "at": db.now_iso(),
    }


def save_report(result: Mapping[str, Any], path: str | Path) -> Path:
    """대사 결과(JSON)를 한 파일에 남깁니다 (대시보드가 읽는 자리)."""
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    return target


def load_report(path: str | Path) -> dict[str, Any] | None:
    """저장해 둔 대사 결과(JSON)를 읽습니다. 없거나 깨졌으면 ``None``."""""
    target = Path(path).expanduser()
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, Mapping) else None


def scan_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 내역서-수금 대사 + 협력사 정산서 초안."""
    workdir = Path(str(given.get("workdir") or "."))
    conf, warnings = load_config(None, workdir)
    folder = params.get("folder") or conf.get("statement_dir")
    csv_path = params.get("csv_path") or conf.get("payment_csv")
    field_app = params.get("field_app")

    def resolve(value: Any) -> Path | None:
        text = str(value or "").strip()
        if not text:
            return None
        path = Path(text).expanduser()
        return path if path.is_absolute() else workdir / path

    out_dir = params.get("out_dir") or conf.get("report_dir")
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        result = scan(
            conn,
            month=params.get("month"),
            folder=resolve(folder),
            csv_path=resolve(csv_path),
            field_app=resolve(field_app),
            out_dir=resolve(out_dir),
            notify=not bool(params.get("no_notify")),
        )
    finally:
        conn.close()
    out = Path(str(params.get("out") or "data/reconcile.json"))
    if not out.is_absolute():
        out = workdir / out
    try:
        save_report(result, out)
    except OSError:
        pass
    totals = result.get("totals") or {}
    return {
        "ok": True,
        "month": result.get("month"),
        "sites": totals.get("sites", 0),
        "receivable": totals.get("receivable", 0),
        "missing": len(result.get("missing") or []),
        "overdue": len(result.get("overdue") or []),
        "report": str(out),
        "warnings": (result.get("warnings") or [])[:5] + warnings,
    }
