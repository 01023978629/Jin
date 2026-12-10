"""A/S · 하자보증 · 후기 추적기 — 원싸이클 7단계 '후기·AS'를 실제 날짜로 채웁니다.

완료 현장(현장 앱 ``projects``·``asLog``, 만물웹 공개 사례, 드라이브 사례 폴더)을 모아
**공정별 보증기간**을 계산합니다. 기본값은 방수 24개월 · 배관 12개월이고
``config/warranty.json`` 에서 바꿀 수 있습니다.

탐지하는 것:

- 보증 만료 ``D-30`` · ``D-7`` (지난 것은 ``expired``)
- 무상점검 시기 (기본 6개월 뒤, 앞뒤 30일 창)
- 미수집 고객 후기 후보 (협력사 일이 아닌 직접 고객, 시공 7일 뒤부터 60일 창)

결과는 ``data/warranty.json`` 에 남기고 대시보드 [AS·보증] 탭이 읽습니다.

    from woocheol import warranty_tracker
    report = warranty_tracker.scan(sources={"field_app": "현장데이터.json"})
    report["counts"]        # {'sites': 3, 'due_d30': 1, ...}

개인정보: 현장 이름·공정·날짜·개월 수만 다룹니다. 고객 연락처·동호수는 읽지 않습니다.
"""

from __future__ import annotations

import calendar
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from woocheol import db, one_cycle

DEFAULT_CONFIG: dict[str, Any] = {
    "default_months": 12,
    "trade_months": {
        "방수": 24,
        "배관": 12,
        "미장": 12,
        "도배": 12,
        "장판": 12,
        "단열": 24,
        "타일": 12,
        "전기": 12,
        "수전": 12,
        "창호": 24,
        "샷시": 24,
        "철거": 6,
    },
    "notice_days": [30, 7],
    "free_check_months": 6,
    "free_check_window_days": 30,
    "review_after_days": 7,
    "review_window_days": 60,
    "max_items": 500,
    "_note": "공정별 보증 개월 수. 이 PC 만 바꾸려면 config/warranty.local.json 에 같은 모양으로 적으세요.",
}

#: 공정 이름 동의어 → 설정 키
TRADE_SYNONYMS: dict[str, str] = {
    "욕실방수": "방수",
    "옥상방수": "방수",
    "우레탄": "방수",
    "누수": "방수",
    "급수": "배관",
    "급배수": "배관",
    "하수": "배관",
    "수도": "배관",
    "보일러": "배관",
    "도기": "타일",
    "벽지": "도배",
    "바닥": "장판",
    "인테리어": "",
    "수전교체": "수전",
    "샷시교체": "창호",
}

STATUS_ORDER = ("expired", "due_d7", "due_d30", "active", "unknown")


class WarrantyError(ValueError):
    """설정이나 입력이 잘못됐을 때."""


def today_iso() -> str:
    return datetime.now().astimezone().date().isoformat()


def _to_date(value: Any) -> date | None:
    text = str(value or "").strip()[:10]
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _safe_int(value: Any, fallback: int, *, minimum: int = 0, maximum: int = 1200) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return fallback
    return max(minimum, min(number, maximum))


def load_config(root: str | os.PathLike[str] | None = None) -> tuple[dict[str, Any], list[str]]:
    """``config/warranty.json`` (+ ``.local.json``) — 보증 개월 수와 탐지 창."""
    from woocheol import settings

    raw, warnings = settings.load_json("warranty", DEFAULT_CONFIG, root)
    config = dict(DEFAULT_CONFIG)
    if not isinstance(raw, Mapping):
        warnings.append("warranty.json 의 최상위가 객체가 아닙니다")
        return config, warnings
    config["default_months"] = _safe_int(raw.get("default_months"), 0) or DEFAULT_CONFIG["default_months"]
    config["free_check_months"] = _safe_int(
        raw.get("free_check_months"), DEFAULT_CONFIG["free_check_months"]
    )
    config["free_check_window_days"] = _safe_int(
        raw.get("free_check_window_days"), DEFAULT_CONFIG["free_check_window_days"]
    )
    config["review_after_days"] = _safe_int(
        raw.get("review_after_days"), DEFAULT_CONFIG["review_after_days"]
    )
    config["review_window_days"] = _safe_int(
        raw.get("review_window_days"), DEFAULT_CONFIG["review_window_days"]
    )
    config["max_items"] = _safe_int(
        raw.get("max_items"), DEFAULT_CONFIG["max_items"], minimum=1, maximum=5000
    )
    months = dict(DEFAULT_CONFIG["trade_months"])
    if isinstance(raw.get("trade_months"), Mapping):
        for trade, value in raw["trade_months"].items():
            text = re.sub(r"\s+", "", str(trade or ""))
            if not text:
                continue
            months[text] = _safe_int(value, months.get(text, config["default_months"]), minimum=1)
    config["trade_months"] = months
    notice = raw.get("notice_days")
    if isinstance(notice, (list, tuple)):
        days = sorted(
            {_safe_int(item, 0, minimum=0, maximum=3650) for item in notice} - {0}, reverse=True
        )
        if days:
            config["notice_days"] = days
    return config, warnings


def add_months(start: date, months: int) -> date:
    """달을 더합니다 (31일 → 그 달 마지막 날)."""
    index = start.month - 1 + int(months)
    year = start.year + index // 12
    month = index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def normalize_trade(text: Any) -> str:
    """'욕실 방수' → '방수' 처럼 공정 이름을 하나로 맞춥니다."""
    value = re.sub(r"\s+", "", str(text or ""))
    if not value:
        return ""
    for synonym, canonical in TRADE_SYNONYMS.items():
        if synonym and synonym in value and canonical:
            return canonical
    return value


def trade_months(trade: str, config: Mapping[str, Any]) -> int:
    """공정 이름 → 보증 개월 수 (가장 긴 이름이 이깁니다)."""
    text = normalize_trade(trade)
    months = config.get("trade_months") or {}
    best = ""
    for key in months:
        if key and key in text and len(key) > len(best):
            best = key
    if best:
        return int(months[best])
    return int(config.get("default_months") or 12)


def _split_trades(text: Any) -> list[str]:
    parts = re.split(r"[·,/|+>]|그리고|및", str(text or ""))
    trades: list[str] = []
    for part in parts:
        canonical = normalize_trade(part)
        if canonical and canonical not in trades and len(canonical) <= 20:
            trades.append(canonical)
    return trades


# ---------------------------------------------------------------- 자료 모으기


def collect_jobs(
    *,
    sources: Mapping[str, Any] | None = None,
    root: str | os.PathLike[str] | None = None,
    conn=None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """완료 현장 목록 — 현장 앱·카톡봇·사례에서 공정·날짜·AS 기록을 뽑습니다.

    ``sources`` 를 주면 그 자료원만 읽고, ``conn`` 을 주면 저장된 원싸이클 판정도
    합칩니다(둘 다 없으면 ``config/sources.json`` 을 씁니다).
    """
    warnings: list[str] = []
    events: list[one_cycle.Event] = []
    if sources is not None:
        raw, _, source_warnings = one_cycle.load_events(sources, root=root)
        events = list(raw)
        warnings.extend(source_warnings)
    else:
        raw, _, source_warnings = one_cycle.load_events(None, root=root)
        events = list(raw)
        warnings.extend(source_warnings)

    aliases, alias_warnings = one_cycle.load_aliases(root=root)
    warnings.extend(alias_warnings)
    unified = one_cycle.unify(events, one_cycle.AliasMap(aliases))

    jobs: dict[str, dict[str, Any]] = {}
    for name, slot in unified.items():
        job = {
            "site_key": name,
            "name": name,
            "work_date": slot.get("work_date"),
            "partner": slot.get("partner"),
            "trades": [],
            "as_dates": [],
            "sources": list(slot.get("sources") or []),
            "evidence": [],
            "stage7_closed": None,
        }
        for event in slot.get("evidence") or []:
            if event.kind == "project":
                for trade in _split_trades(event.detail):
                    if trade not in job["trades"]:
                        job["trades"].append(trade)
                if event.date and not job["work_date"]:
                    job["work_date"] = event.date
                if event.date:
                    job["evidence"].append(event.date)
            elif event.kind == "folder":
                for trade in _split_trades(event.detail):
                    if trade not in job["trades"]:
                        job["trades"].append(trade)
            elif event.kind == "as":
                if event.date:
                    job["as_dates"].append(event.date)
        if job["trades"] or job["as_dates"] or job["work_date"]:
            jobs[name] = job

    if conn is not None:
        for row in db.list_one_cycle_sites(conn, limit=int(DEFAULT_CONFIG["max_items"])):
            name = str(row.get("name") or row.get("site_key") or "")
            if not name:
                continue
            job = jobs.get(name) or {
                "site_key": name,
                "name": name,
                "work_date": row.get("work_date"),
                "partner": row.get("partner"),
                "trades": [],
                "as_dates": [],
                "sources": list(row.get("sources") or []),
                "evidence": [],
                "stage7_closed": None,
            }
            job["work_date"] = job.get("work_date") or row.get("work_date")
            job["partner"] = job.get("partner") or row.get("partner")
            stages = row.get("stages") or {}
            stage7 = stages.get("7_후기AS") or {}
            if isinstance(stage7, Mapping) and stage7:
                job["stage7_closed"] = bool(stage7.get("closed"))
            for key in ("3_작업보고", "4_내역서", "6_사례홍보"):
                block = stages.get(key) or {}
                for evidence in (block.get("evidence") or []) if isinstance(block, Mapping) else []:
                    detail = evidence.get("detail") if isinstance(evidence, Mapping) else ""
                    for trade in _split_trades(detail):
                        if trade not in job["trades"]:
                            job["trades"].append(trade)
            jobs[name] = job

    ordered = sorted(
        jobs.values(), key=lambda item: (str(item.get("work_date") or ""), item["name"]), reverse=True
    )
    return ordered[: int(DEFAULT_CONFIG["max_items"])], warnings


# ---------------------------------------------------------------- 계산


def _notice_label(days: int, notice_days: Sequence[int]) -> str:
    if days < 0:
        return "만료"
    for limit in sorted(notice_days):
        if days <= limit:
            return f"D-{limit}"
    return ""


def _warranty_status(days: int, notice_days: Sequence[int]) -> str:
    if days < 0:
        return "expired"
    for limit in sorted(notice_days):
        if days <= limit:
            return f"due_d{limit}"
    return "active"


def compute_job(
    job: Mapping[str, Any],
    *,
    config: Mapping[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """현장 하나의 보증·무상점검·후기 상태."""
    conf = dict(config or DEFAULT_CONFIG)
    moment = today or datetime.now().astimezone().date()
    notices = list(conf.get("notice_days") or [30, 7])
    work = _to_date(job.get("work_date"))
    trades = list(job.get("trades") or [])
    if not trades:
        trades = ["일반"]
    as_dates = sorted(str(item) for item in job.get("as_dates") or [] if item)
    partner = str(job.get("partner") or "").strip() or None

    entries: list[dict[str, Any]] = []
    if work is not None:
        for trade in trades:
            months = trade_months(trade, conf)
            end = add_months(work, months)
            days = (end - moment).days
            entries.append(
                {
                    "trade": trade,
                    "months": months,
                    "start": work.isoformat(),
                    "ends": end.isoformat(),
                    "days_left": days,
                    "status": _warranty_status(days, notices),
                    "notice": _notice_label(days, notices),
                }
            )

    free_check: dict[str, Any] = {"status": "unknown", "due": None, "days_left": None}
    if work is not None and int(conf.get("free_check_months") or 0) > 0:
        due = add_months(work, int(conf.get("free_check_months") or 0))
        window = int(conf.get("free_check_window_days") or 30)
        days = (due - moment).days
        if days < -window:
            status = "passed"
        elif days < 0:
            status = "overdue"
        elif days <= window:
            status = "due"
        else:
            status = "planned"
        done = any(item >= due.isoformat() for item in as_dates)
        free_check = {
            "status": "done" if done else status,
            "due": due.isoformat(),
            "days_left": days,
        }

    stage7 = job.get("stage7_closed")
    reviewed = bool(as_dates) or stage7 is True or bool(job.get("reviewed"))
    review: dict[str, Any] = {
        "candidate": False,
        "status": "not_ready",
        "due": None,
        "reason": "",
    }
    if work is not None:
        after = int(conf.get("review_after_days") or 7)
        window = int(conf.get("review_window_days") or 60)
        start = work + timedelta(days=after)
        end = work + timedelta(days=window)
        review["due"] = start.isoformat()
        if reviewed:
            review["status"] = "collected"
            review["reason"] = "후기·AS 기록 있음" if (as_dates or stage7 is True) else "이미 수집"
        elif partner:
            review["status"] = "partner"
            review["reason"] = f"협력사({partner}) 일 — 후기는 협력사를 거칩니다"
        elif moment < start:
            review["status"] = "waiting"
            review["reason"] = f"{start.isoformat()} 부터 물어볼 수 있습니다"
        elif moment > end:
            review["status"] = "late"
            review["reason"] = f"후기 시기({end.isoformat()})가 지났습니다"
            review["candidate"] = True
        else:
            review["status"] = "due"
            review["reason"] = "직접 고객 — 후기를 물어볼 시기입니다"
            review["candidate"] = True

    statuses = [entry["status"] for entry in entries]
    if not entries:
        overall = "unknown"
    elif "expired" in statuses:
        overall = "expired"
    elif any(item.startswith("due_d") for item in statuses):
        overall = min(
            (item for item in statuses if item.startswith("due_d")),
            key=lambda item: int(item.rsplit("d", 1)[1]),
        )
    else:
        overall = "active"
    days_lefts = [int(entry["days_left"]) for entry in entries]
    return {
        **dict(job),
        "work_date": work.isoformat() if work else job.get("work_date"),
        "trades": trades,
        "warranty": entries,
        "warranty_end": max((entry["ends"] for entry in entries), default=None),
        "nearest_days_left": min(days_lefts) if days_lefts else None,
        "overall_status": overall,
        "free_check": free_check,
        "review": review,
        "as": {"count": len(as_dates), "last": as_dates[-1] if as_dates else None},
        "months_source": "trade" if job.get("trades") else "default",
    }


def build(
    *,
    sources: Mapping[str, Any] | None = None,
    root: str | os.PathLike[str] | None = None,
    conn=None,
    today: str | date | None = None,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """전체 보증 판 — 파일을 쓰지 않고 결과만 돌려줍니다."""
    conf, warnings = load_config(root) if config is None else (dict(config), [])
    moment = _to_date(today) if isinstance(today, str) else (today or datetime.now().astimezone().date())
    jobs, job_warnings = collect_jobs(sources=sources, root=root, conn=conn)
    warnings.extend(job_warnings)
    sites = [compute_job(job, config=conf, today=moment) for job in jobs]
    order = {name: index for index, name in enumerate(STATUS_ORDER)}
    sites.sort(key=lambda item: (order.get(item["overall_status"], 9), str(item.get("warranty_end") or "")))

    expiring = [item for item in sites if str(item["overall_status"]).startswith("due_d")]
    expired = [item for item in sites if item["overall_status"] == "expired"]
    free_checks = [
        item for item in sites
        if item["free_check"].get("status") in ("due", "overdue")
    ]
    review_candidates = [item for item in sites if item["review"].get("candidate")]

    counts = {
        "sites": len(sites),
        "active": sum(1 for item in sites if item["overall_status"] == "active"),
        "due_d30": sum(1 for item in sites if item["overall_status"] == "due_d30"),
        "due_d7": sum(1 for item in sites if item["overall_status"] == "due_d7"),
        "expiring": len(expiring),
        "expired": len(expired),
        "free_check": len(free_checks),
        "review_candidates": len(review_candidates),
        "unknown": sum(1 for item in sites if item["overall_status"] == "unknown"),
    }
    return {
        "ok": True,
        "at": db.now_iso(),
        "today": moment.isoformat(),
        "counts": counts,
        "sites": sites,
        "expiring": expiring,
        "expired": expired,
        "free_checks": free_checks,
        "review_candidates": review_candidates,
        "config": {
            "notice_days": conf.get("notice_days"),
            "trade_months": conf.get("trade_months"),
            "free_check_months": conf.get("free_check_months"),
            "review_window_days": conf.get("review_window_days"),
        },
        "warnings": warnings,
    }


def save(report: Mapping[str, Any], path: str | os.PathLike[str]) -> Path:
    """``data/warranty.json`` 원자적 저장."""
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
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


def default_report_path(root: str | os.PathLike[str] | None = None) -> Path:
    base = Path(root) if root else Path.cwd()
    return base / "data" / "warranty.json"


def summary(
    conn=None,
    *,
    root: str | os.PathLike[str] | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """대시보드용 — 저장된 판이 있으면 그대로, 없으면 DB 판정으로 임시 계산."""
    path = default_report_path(root)
    stored = None if refresh else load_report(path)
    if stored is not None:
        return {**stored, "provisional": False, "report": str(path)}
    report = build(conn=conn, root=root)
    return {**report, "provisional": True, "report": None}


def scan_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 보증 판을 다시 계산해 ``data/warranty.json`` 에 남깁니다."""
    root = given.get("workdir")
    sources = params.get("sources") if isinstance(params.get("sources"), Mapping) else None
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        report = build(sources=sources, root=root, conn=conn, today=params.get("today"))
    finally:
        conn.close()
    out = Path(str(params.get("out") or "data/warranty.json"))
    if not out.is_absolute():
        out = Path(str(root or ".")) / out
    try:
        save(report, out)
    except OSError:
        pass
    return {
        "ok": True,
        "sites": report["counts"]["sites"],
        "expiring": report["counts"]["expiring"],
        "expired": report["counts"]["expired"],
        "free_check": report["counts"]["free_check"],
        "review_candidates": report["counts"]["review_candidates"],
        "report": str(out),
    }
