"""공정 단가표 · 빠른 견적 · 현장 마진 분석 — 표준 라이브러리만.

``config/unit_prices.json`` 의 공정별 자재비·인건비로 **빠른 견적**을 만들고,
``estimate_parser`` 로 읽은 내역서 품목과 ``invoice_reconciler`` 의 실수입을 붙여
**현장별 예상 마진율**을 냅니다.

- 단가표: 방수·배관·미장·단열·수전 등. 이 PC 만 바꾸려면 ``config/unit_prices.local.json``.
- 견적: 품목(공정·수량) → 자재비·인건비·원가·권장 견적(마진 포함)·부가세.
- 마진: 내역서 품목이 있으면 단가표로 원가를 계산하고, 없으면
  ``fallback_cost_ratio_pct``(기본 65%)로 추정합니다. **추정은 ``cost_source: "ratio"`` 로 표시**합니다.

    from woocheol import quote_engine
    quote = quote_engine.calc([{"trade": "욕실 방수", "qty": 12}])
    quote["totals"]["recommended"]        # 권장 견적(원)
    report = quote_engine.margin_report(conn)

개인정보: 공정·수량·금액만 다룹니다. 고객 연락처·동호수는 읽지 않습니다.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from woocheol import db

CONFIG_NAME = "unit_prices"
DEFAULT_UNIT_PRICES: dict[str, Any] = {
    "currency": "KRW",
    "default_margin_pct": 30,
    "vat_pct": 10,
    "round_unit": 1000,
    "fallback_cost_ratio_pct": 65,
    "items": {
        "방수": {"unit": "㎡", "material": 12000, "labor": 15000, "note": "우레탄 1.5mm 기준"},
        "배관": {"unit": "m", "material": 9000, "labor": 13000, "note": "급수·급탕 교체"},
        "미장": {"unit": "㎡", "material": 6000, "labor": 12000},
        "도배": {"unit": "㎡", "material": 5000, "labor": 8000},
        "장판": {"unit": "㎡", "material": 18000, "labor": 8000},
        "타일": {"unit": "㎡", "material": 16000, "labor": 20000},
        "단열": {"unit": "㎡", "material": 9000, "labor": 10000},
        "수전": {"unit": "개", "material": 45000, "labor": 35000},
        "전기": {"unit": "개", "material": 12000, "labor": 25000},
        "철거": {"unit": "㎡", "material": 1000, "labor": 9000},
    },
    "_note": "공정별 자재비·인건비(원). 이 PC 만 바꾸려면 config/unit_prices.local.json 에 같은 모양으로 적으세요.",
}

TRADE_ALIASES = {
    "욕실방수": "방수",
    "옥상방수": "방수",
    "우레탄": "방수",
    "누수": "방수",
    "급수": "배관",
    "급배수": "배관",
    "배관교체": "배관",
    "수도": "배관",
    "벽지": "도배",
    "바닥": "장판",
    "수전교체": "수전",
    "콘센트": "전기",
}


class QuoteError(ValueError):
    """입력이나 단가표가 잘못됐을 때."""


def _num(value: Any, fallback: float = 0.0) -> float:
    try:
        return float(str(value).replace(",", "").replace("원", "").strip())
    except (TypeError, ValueError):
        return fallback


def _int(value: Any, fallback: int, *, minimum: int = 0) -> int:
    try:
        return max(minimum, int(float(str(value).replace(",", "").strip())))
    except (TypeError, ValueError):
        return fallback


def normalize_trade(text: Any) -> str:
    value = re.sub(r"\s+", "", str(text or ""))
    if not value:
        return ""
    for alias, canonical in TRADE_ALIASES.items():
        if alias in value:
            return canonical
    return value


def load_config(root: str | os.PathLike[str] | None = None) -> tuple[dict[str, Any], list[str]]:
    """``config/unit_prices.json`` (+ ``.local.json``)."""
    from woocheol import settings

    raw, warnings = settings.load_json(CONFIG_NAME, DEFAULT_UNIT_PRICES, root)
    config = {
        "currency": "KRW",
        "default_margin_pct": int(DEFAULT_UNIT_PRICES["default_margin_pct"]),
        "vat_pct": int(DEFAULT_UNIT_PRICES["vat_pct"]),
        "round_unit": int(DEFAULT_UNIT_PRICES["round_unit"]),
        "fallback_cost_ratio_pct": int(DEFAULT_UNIT_PRICES["fallback_cost_ratio_pct"]),
        "items": {key: dict(value) for key, value in DEFAULT_UNIT_PRICES["items"].items()},
    }
    if not isinstance(raw, Mapping):
        warnings.append("unit_prices.json 의 최상위가 객체가 아닙니다")
        return config, warnings
    config["default_margin_pct"] = _int(raw.get("default_margin_pct"), config["default_margin_pct"])
    config["vat_pct"] = _int(raw.get("vat_pct"), config["vat_pct"])
    config["round_unit"] = _int(raw.get("round_unit"), config["round_unit"], minimum=1)
    config["fallback_cost_ratio_pct"] = _int(
        raw.get("fallback_cost_ratio_pct"), config["fallback_cost_ratio_pct"], minimum=1
    )
    items = raw.get("items")
    if isinstance(items, Mapping):
        for trade, entry in items.items():
            key = normalize_trade(trade)
            if not key:
                continue
            if not isinstance(entry, Mapping):
                warnings.append(f"unit_prices.json 의 {trade} 항목이 객체가 아닙니다")
                continue
            config["items"][key] = {
                "unit": str(entry.get("unit") or "식"),
                "material": _int(entry.get("material"), 0),
                "labor": _int(entry.get("labor"), 0),
                "note": str(entry.get("note") or ""),
            }
    else:
        warnings.append("unit_prices.json 에 items 객체가 없습니다")
    return config, warnings


def price_for(trade: Any, config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """공정 하나의 단가 (가장 긴 이름이 이깁니다). 없으면 ``known=False``."""
    conf = config or DEFAULT_UNIT_PRICES
    text = normalize_trade(trade)
    items = conf.get("items") or {}
    best = ""
    for key in items:
        if key and key in text and len(key) > len(best):
            best = key
    if not best:
        return {"trade": text or "기타", "known": False, "unit": "식", "material": 0, "labor": 0,
                "unit_cost": 0, "note": ""}
    entry = items[best]
    material = int(entry.get("material") or 0)
    labor = int(entry.get("labor") or 0)
    return {
        "trade": best,
        "known": True,
        "unit": str(entry.get("unit") or "식"),
        "material": material,
        "labor": labor,
        "unit_cost": material + labor,
        "note": str(entry.get("note") or ""),
    }


def _round(value: float, unit: int) -> int:
    if unit <= 1:
        return int(round(value))
    return int(round(value / unit) * unit)


def calc(
    items: Sequence[Mapping[str, Any]],
    *,
    margin_pct: float | None = None,
    vat: bool = True,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """품목 목록 → 빠른 견적. 수량(qty)과 공정(trade/name)이 필요합니다."""
    conf = config or DEFAULT_UNIT_PRICES
    margin = float(conf.get("default_margin_pct", 30) if margin_pct is None else margin_pct)
    if margin < 0 or margin > 500:
        raise QuoteError("margin_pct 는 0~500 사이여야 합니다")
    lines: list[dict[str, Any]] = []
    for raw in items or []:
        if not isinstance(raw, Mapping):
            continue
        trade = raw.get("trade") or raw.get("name") or raw.get("공정") or ""
        qty = _num(raw.get("qty") or raw.get("수량") or 1, 0.0)
        if qty <= 0:
            continue
        base = price_for(trade, conf)
        material = _num(raw.get("material"), base["material"] if base["known"] else 0)
        labor = _num(raw.get("labor"), base["labor"] if base["known"] else 0)
        if not base["known"] and not (material or labor):
            price = _num(raw.get("unit_price") or raw.get("단가"), 0)
            material = price
        unit_cost = material + labor
        cost = qty * unit_cost
        lines.append(
            {
                "trade": base["trade"],
                "label": str(raw.get("label") or raw.get("name") or trade or base["trade"]),
                "unit": base["unit"],
                "qty": qty,
                "material": int(material),
                "labor": int(labor),
                "unit_cost": int(unit_cost),
                "cost": int(round(cost)),
                "known": base["known"],
                "note": base["note"],
            }
        )
    if not lines:
        raise QuoteError("견적 품목이 없습니다 — trade 와 qty 를 확인하세요")
    cost_total = sum(line["cost"] for line in lines)
    recommended_raw = cost_total * (1 + margin / 100.0)
    recommended = _round(recommended_raw, int(conf.get("round_unit", 1000)))
    vat_amount = _round(recommended * float(conf.get("vat_pct", 10)) / 100.0, 1) if vat else 0
    totals = {
        "cost": int(cost_total),
        "recommended": int(recommended),
        "margin": int(recommended - cost_total),
        "margin_pct": round((recommended - cost_total) / recommended * 100, 1) if recommended else 0.0,
        "vat": int(vat_amount),
        "total_with_vat": int(recommended + vat_amount),
        "items": len(lines),
    }
    for line in lines:
        line["recommended"] = _round(line["cost"] * (1 + margin / 100.0), int(conf.get("round_unit", 1000)))
    return {
        "ok": True,
        "margin_pct": margin,
        "vat": bool(vat),
        "lines": lines,
        "totals": totals,
        "unknown_trades": [line["label"] for line in lines if not line["known"]],
        "config": {"currency": conf.get("currency", "KRW"), "round_unit": conf.get("round_unit", 1000)},
        "at": db.now_iso(),
    }


def estimate_cost(estimate: Any, *, config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """``estimate_parser.Estimate`` 의 품목 → 단가표 기준 원가."""
    items = []
    for line in getattr(estimate, "items", []) or []:
        name = getattr(line, "name", "") or ""
        qty = getattr(line, "qty", None)
        if qty is None:
            amount = getattr(line, "amount", None)
            price = getattr(line, "unit_price", None)
            qty = (amount / price) if (amount and price) else 1
        items.append({"trade": name, "qty": qty})
    if not items:
        return {"cost": 0, "items": 0, "unknown": []}
    result = calc(items, config=config, margin_pct=0, vat=False)
    return {"cost": result["totals"]["cost"], "items": result["totals"]["items"],
            "unknown": result["unknown_trades"]}


def _statement_costs(
    folder: str | os.PathLike[str] | None,
    config: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """폴더의 내역서 파일을 읽어 현장별 원가를 계산합니다."""
    if not folder:
        return {}
    from woocheol import estimate_parser, invoice_reconciler

    statements = invoice_reconciler.load_statements(folder)
    costs: dict[str, dict[str, Any]] = {}
    for row in statements:
        if row.get("error"):
            continue
        site = str(row.get("site") or "")
        if not site:
            continue
        try:
            estimate = estimate_parser.parse_estimate(str(row.get("path") or ""))
        except Exception:  # noqa: BLE001 - 깨진 파일은 비용 계산에서 뺍니다
            continue
        computed = estimate_cost(estimate, config=config)
        if computed["cost"] <= 0:
            continue
        bucket = costs.setdefault(site, {"cost": 0, "items": 0, "files": []})
        bucket["cost"] += computed["cost"]
        bucket["items"] += computed["items"]
        bucket["files"].append(row.get("file"))
    return costs


def margin_report(
    conn=None,
    *,
    root: str | os.PathLike[str] | None = None,
    month: str | None = None,
    folder: str | os.PathLike[str] | None = None,
    reconcile: Mapping[str, Any] | None = None,
    config: Mapping[str, Any] | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    """현장별 실수입 대비 예상 마진율."""
    from woocheol import invoice_reconciler

    conf, warnings = (dict(config), []) if config is not None else load_config(root)
    data = dict(reconcile) if reconcile is not None else None
    if data is None:
        path = Path(root) / "data" / "reconcile.json" if root else None
        data = invoice_reconciler.load_report(path) if path else None
    if data is None and conn is not None:
        data = invoice_reconciler.summary(conn, month=month)
    rows = list((data or {}).get("rows") or [])
    costs = _statement_costs(folder, conf) if folder else {}
    fallback = float(conf.get("fallback_cost_ratio_pct", 65)) / 100.0

    sites: list[dict[str, Any]] = []
    for row in rows[:limit]:
        if not isinstance(row, Mapping):
            continue
        site = str(row.get("site") or row.get("name") or "")
        if not site:
            continue
        billed = _num(row.get("billed"), 0)
        paid = _num(row.get("paid"), 0)
        receivable = _num(row.get("receivable"), 0)
        revenue = billed if billed > 0 else paid
        computed = costs.get(site)
        if computed:
            cost = int(computed["cost"])
            source = "unit_prices"
        else:
            cost = int(round(revenue * fallback))
            source = "ratio"
        margin = int(round(revenue - cost))
        pct = round(margin / revenue * 100, 1) if revenue else 0.0
        sites.append(
            {
                "site": site,
                "partner": row.get("partner"),
                "status": row.get("status"),
                "billed": int(billed),
                "paid": int(paid),
                "receivable": int(receivable),
                "revenue": int(revenue),
                "cost": cost,
                "cost_source": source,
                "margin": margin,
                "margin_pct": pct,
                "risk": row.get("risk"),
            }
        )
    sites.sort(key=lambda item: (item["margin_pct"], item["revenue"]))
    revenue_total = sum(item["revenue"] for item in sites)
    cost_total = sum(item["cost"] for item in sites)
    return {
        "ok": True,
        "month": month or (data or {}).get("month"),
        "sites": sites,
        "counts": {
            "sites": len(sites),
            "unit_prices": sum(1 for item in sites if item["cost_source"] == "unit_prices"),
            "ratio": sum(1 for item in sites if item["cost_source"] == "ratio"),
        },
        "totals": {
            "revenue": revenue_total,
            "cost": cost_total,
            "margin": revenue_total - cost_total,
            "margin_pct": round((revenue_total - cost_total) / revenue_total * 100, 1) if revenue_total else 0.0,
            "receivable": sum(item["receivable"] for item in sites),
        },
        "unit_prices": {
            "default_margin_pct": conf.get("default_margin_pct"),
            "fallback_cost_ratio_pct": conf.get("fallback_cost_ratio_pct"),
            "trades": len(conf.get("items") or {}),
        },
        "warnings": warnings,
        "at": db.now_iso(),
    }


def save(report: Mapping[str, Any], path: str | os.PathLike[str]) -> Path:
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    os.replace(temp, target)
    return target


def load_report(path: str | os.PathLike[str]) -> dict[str, Any] | None:
    target = Path(path).expanduser()
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return dict(data) if isinstance(data, Mapping) else None


def summary(
    conn=None,
    *,
    root: str | os.PathLike[str] | None = None,
    month: str | None = None,
    folder: str | os.PathLike[str] | None = None,
    reconcile: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """대시보드 — 단가표 + 마진 보고."""
    conf, warnings = load_config(root)
    report = margin_report(conn, root=root, month=month, folder=folder, reconcile=reconcile, config=conf)
    report["prices"] = [
        {"trade": key, **value} for key, value in sorted(conf.get("items", {}).items())
    ]
    report["warnings"] = list(report.get("warnings") or []) + warnings
    report["config"] = {
        "default_margin_pct": conf.get("default_margin_pct"),
        "vat_pct": conf.get("vat_pct"),
        "round_unit": conf.get("round_unit"),
    }
    return report
