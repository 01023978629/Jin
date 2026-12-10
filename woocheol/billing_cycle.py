"""수금·내역서 — 협력사별 내역서가 빠졌는지, 받을 돈이 남았는지 봅니다.

월초 마감(매달 1~5일)에 하는 일을 자동으로 확인합니다.

- **빠진 내역서**: 그 달에 협력사 일이 있었는데 ``작업내역서YYYYMMDD_협력사.xlsx``
  같은 파일이 없으면 알립니다.
- **남은 돈**: 입금 기록이 없는 내역서(``payLog`` 에 있는데 매칭되는 입금이 없거나,
  원싸이클 5단계가 열려 있는 현장)를 모읍니다.

파일 이름은 여러 모양을 받습니다::

    작업내역서20261030_누수나라.xlsx
    공사내역서_2026-10_더케이.pdf
    2026-11_집담_내역서.xlsx

설정 ``config/partners.json``::

    {"partners": [{"name": "누수나라", "aliases": ["누수"]}],
     "grace_days": 20}

공개 저장소이므로 실제 고객 이름·금액은 저장소에 넣지 않습니다. 계산 결과는
``data/billing.json`` (gitignore) 에만 남깁니다.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from woocheol import db, settings

DEFAULT_PARTNERS = ("누수나라", "더케이", "집담")
STATEMENT_SUFFIXES = (".xlsx", ".xls", ".pdf", ".csv")
DEFAULT_GRACE_DAYS = 20

DEFAULT_CONFIG: dict[str, Any] = {
    "partners": [{"name": name, "aliases": []} for name in DEFAULT_PARTNERS],
    "grace_days": DEFAULT_GRACE_DAYS,
    "statement_days": [1, 5],
}

MONTH_RE = re.compile(r"(20\d{2})[-./]?(\d{2})")


def load_config(
    path: str | Path | None = None, root: str | Path | None = None
) -> tuple[dict[str, Any], list[str]]:
    """협력사 목록과 유예 일수를 읽습니다."""
    warnings: list[str] = []
    if path:
        target = Path(path).expanduser()
        try:
            raw = json.loads(target.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"협력사 설정을 읽지 못했습니다: {target} ({exc})") from None
    else:
        raw, warnings = settings.load_json("partners", DEFAULT_CONFIG, root)
    config = dict(DEFAULT_CONFIG)
    if isinstance(raw, Mapping):
        config.update({key: value for key, value in raw.items() if value is not None})
    partners: list[dict[str, Any]] = []
    for item in config.get("partners") or []:
        if isinstance(item, str):
            partners.append({"name": item, "aliases": []})
        elif isinstance(item, Mapping) and item.get("name"):
            partners.append(
                {"name": str(item["name"]), "aliases": [str(alias) for alias in item.get("aliases") or []]}
            )
    if not partners:
        partners = [{"name": name, "aliases": []} for name in DEFAULT_PARTNERS]
        warnings.append("partners.json 에 협력사가 없어 기본값을 씁니다")
    config["partners"] = partners
    try:
        config["grace_days"] = max(0, int(config.get("grace_days", DEFAULT_GRACE_DAYS)))
    except (TypeError, ValueError):
        config["grace_days"] = DEFAULT_GRACE_DAYS
    return config, warnings


def partner_names(config: Mapping[str, Any]) -> list[str]:
    return [str(item["name"]) for item in config.get("partners") or [] if item.get("name")]


def partner_of(text: Any, config: Mapping[str, Any]) -> str | None:
    """글 안에서 협력사 이름을 찾습니다 (별칭 포함)."""
    value = str(text or "")
    for item in config.get("partners") or []:
        for candidate in [item.get("name"), *(item.get("aliases") or [])]:
            if candidate and str(candidate) in value:
                return str(item["name"])
    return None


def parse_statement_name(name: str, config: Mapping[str, Any]) -> dict[str, Any] | None:
    """파일 이름 → 협력사·해당 월."""
    path = Path(str(name))
    if path.suffix.lower() not in STATEMENT_SUFFIXES:
        return None
    stem = path.stem
    partner = partner_of(stem, config)
    if not partner:
        return None
    month = None
    # 20261030 처럼 날짜가 붙으면 그 달, 2026-10 이면 그 달.
    compact = re.search(r"(20\d{2})(\d{2})(\d{2})", stem)
    if compact:
        month = f"{compact.group(1)}-{compact.group(2)}"
    else:
        loose = MONTH_RE.search(stem)
        if loose:
            month = f"{loose.group(1)}-{loose.group(2)}"
    return {
        "file": path.name,
        "partner": partner,
        "month": month,
        "kind": path.suffix.lower().lstrip("."),
    }


def scan_statements(
    folder: str | Path, config: Mapping[str, Any], *, recursive: bool = True
) -> list[dict[str, Any]]:
    """폴더에서 내역서 파일을 찾아 협력사·월을 붙입니다."""
    root = Path(folder).expanduser()
    if not root.is_dir():
        return []
    iterator = root.rglob("*") if recursive else root.glob("*")
    found: list[dict[str, Any]] = []
    for path in sorted(iterator):
        if not path.is_file():
            continue
        parsed = parse_statement_name(path.name, config)
        if parsed is None:
            continue
        parsed["path"] = str(path.relative_to(root).as_posix())
        parsed["bytes"] = path.stat().st_size
        found.append(parsed)
    return found


def month_of(value: Any) -> str | None:
    match = MONTH_RE.search(str(value or ""))
    if not match:
        return None
    month = int(match.group(2))
    if not 1 <= month <= 12:
        return None
    return f"{match.group(1)}-{month:02d}"


def shift_month(month: str, delta: int) -> str:
    year, mon = (int(part) for part in month.split("-")[:2])
    index = (year * 12 + (mon - 1)) + delta
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def partner_jobs(
    sites: Iterable[Mapping[str, Any]], month: str, config: Mapping[str, Any]
) -> dict[str, list[dict[str, Any]]]:
    """그 달 협력사별 일 목록 (원싸이클 판정의 현장 목록에서)."""
    jobs: dict[str, list[dict[str, Any]]] = {}
    for site in sites:
        partner = site.get("partner") or partner_of(site.get("name"), config)
        if not partner:
            continue
        work_date = str(site.get("work_date") or "")
        if month_of(work_date) != month:
            continue
        jobs.setdefault(str(partner), []).append(
            {
                "name": site.get("name"),
                "work_date": work_date,
                "unpaid": "5_수금" in (site.get("open_stages") or []),
            }
        )
    return jobs


def analyze(
    sites: Sequence[Mapping[str, Any]],
    statements: Sequence[Mapping[str, Any]],
    *,
    month: str,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """협력사별로 '일은 있었는데 내역서가 없다'와 '받을 돈이 남았다'를 가립니다."""
    config = dict(config or DEFAULT_CONFIG)
    jobs = partner_jobs(sites, month, config)
    by_partner: dict[str, list[dict[str, Any]]] = {}
    for item in statements:
        if item.get("month") != month:
            continue
        by_partner.setdefault(str(item["partner"]), []).append(dict(item))

    partners: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    unpaid: list[dict[str, Any]] = []
    names = sorted(set(jobs) | set(by_partner) | set(partner_names(config)))
    for name in names:
        partner_job_list = jobs.get(name) or []
        files = by_partner.get(name) or []
        uncovered = [] if files else list(partner_job_list)
        entry = {
            "partner": name,
            "jobs": len(partner_job_list),
            "job_sites": [job["name"] for job in partner_job_list],
            "statements": [item["file"] for item in files],
            "statement_count": len(files),
            "missing": not files and bool(partner_job_list),
            "unpaid": [job["name"] for job in partner_job_list if job.get("unpaid")],
        }
        partners.append(entry)
        if entry["missing"]:
            missing.append(
                {
                    "partner": name,
                    "month": month,
                    "jobs": entry["jobs"],
                    "sites": entry["job_sites"],
                    "reason": f"{month} {name} 일 {entry['jobs']}건인데 내역서 파일이 없습니다",
                    "files": [job["name"] for job in uncovered],
                }
            )
        for site_name in entry["unpaid"]:
            unpaid.append(
                {
                    "partner": name,
                    "site": site_name,
                    "month": month,
                    "reason": f"{site_name} — {name} 내역서는 있는데 입금 기록이 없습니다"
                    if files
                    else f"{site_name} — {name} 내역서·입금 기록이 없습니다",
                }
            )
    expected = [
        {
            "partner": name,
            "month": month,
            "name": statement_filename(name, month, "xlsx"),
        }
        for name in names
        if jobs.get(name)
    ]
    return {
        "month": month,
        "partners": partners,
        "missing": missing,
        "unpaid": unpaid,
        "expected_files": expected,
        "counts": {
            "partners": len(partners),
            "missing": len(missing),
            "unpaid": len(unpaid),
            "statements": sum(entry["statement_count"] for entry in partners),
        },
        "at": db.now_iso(),
    }


def statement_filename(partner: str, month: str, kind: str = "xlsx") -> str:
    """PC 에서 쓰는 내역서 파일 이름 하나 (예: ``작업내역서20261030_누수나라.xlsx``)."""
    year, mon = month.split("-")
    return f"작업내역서{year}{mon}30_{partner}.{kind.lstrip('.')}"


def unpaid_from_csv(path: str | Path, month: str, config: Mapping[str, Any]) -> list[dict[str, Any]]:
    """카톡봇 ``수금이력.csv`` 에서 그 달 입금을 읽어 내역서와 맞춥니다."""
    target = Path(path).expanduser()
    if not target.is_file():
        return []
    from woocheol import one_cycle

    rows = one_cycle.read_csv_rows(target)
    paid: dict[str, int] = {}
    for row in rows:
        columns = {name: name for name in row}
        site = str(row.get(one_cycle.pick(columns, "site"), "") or "").strip()
        if not site:
            continue
        if month_of(row.get(one_cycle.pick(columns, "date"), "")) != month:
            continue
        amount = 0
        try:
            amount = int(float(str(row.get(one_cycle.pick(columns, "amount"), "0")).replace(",", "")))
        except (TypeError, ValueError):
            amount = 0
        paid[site] = paid.get(site, 0) + amount
    return [{"site": site, "paid": amount, "partner": partner_of(site, config)} for site, amount in paid.items()]


def alerts_for(report: Mapping[str, Any], *, limit: int = 20) -> list[dict[str, Any]]:
    """보고서 → 알림 초안 (``db.add_alert`` 에 그대로 넣을 수 있게)."""
    alerts: list[dict[str, Any]] = []
    for item in (report.get("missing") or [])[:limit]:
        alerts.append(
            {
                "kind": "info",
                "severity": "warning",
                "title": f"내역서 빠짐: {item['partner']} {item['month']}",
                "message": item["reason"],
                "source": "billing",
            }
        )
    for item in (report.get("unpaid") or [])[:limit]:
        alerts.append(
            {
                "kind": "info",
                "severity": "warning",
                "title": f"미수금: {item['site']}",
                "message": item["reason"],
                "source": "billing",
            }
        )
    return alerts


def run(
    conn,
    *,
    month: str | None = None,
    folder: str | Path | None = None,
    sites: Sequence[Mapping[str, Any]] | None = None,
    config: Mapping[str, Any] | None = None,
    notify: bool = True,
) -> dict[str, Any]:
    """폴더·DB 를 읽어 빠진 내역서·미수금을 찾고 알림까지 남깁니다."""
    config = config or load_config()[0]
    target_month = month or shift_month(db.now_iso()[:7], -1)
    if sites is None:
        sites = [
            {"name": row["name"], "partner": row.get("partner"), "work_date": row.get("work_date"),
             "open_stages": row.get("open_stages") or []}
            for row in db.list_one_cycle_sites(conn, limit=2000)
        ]
    statements = scan_statements(folder, config) if folder else []
    report = analyze(sites, statements, month=target_month, config=config)
    if notify:
        for alert in alerts_for(report):
            db.add_alert(
                conn,
                kind=str(alert["kind"]),
                title=str(alert["title"]),
                message=str(alert.get("message") or ""),
                severity=str(alert.get("severity") or "info"),
                source=str(alert.get("source") or "billing"),
            )
    return report


def scan_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 월초 마감 점검."""
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        report = run(
            conn,
            month=params.get("month"),
            folder=params.get("folder"),
            notify=not bool(params.get("no_notify")),
        )
    finally:
        conn.close()
    out = Path(str(params.get("out") or "data/billing.json"))
    if not out.is_absolute():
        out = Path(str(given.get("workdir") or ".")) / out
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    except OSError:
        pass
    return {
        "ok": True,
        "month": report["month"],
        "missing": len(report["missing"]),
        "unpaid": len(report["unpaid"]),
        "report": str(out),
    }


def due_soon(now: datetime | None = None, config: Mapping[str, Any] | None = None) -> bool:
    """월초 마감(1~5일)인지 — 아침 알림에 쓸 판단."""
    config = dict(config or DEFAULT_CONFIG)
    moment = (now or datetime.now()).day
    return moment in [int(day) for day in config.get("statement_days") or [1, 5]]


def statement_deadline(month: str, config: Mapping[str, Any] | None = None) -> str:
    """그 달 내역서 마감일(기본 5일)."""
    config = dict(config or DEFAULT_CONFIG)
    days = [int(day) for day in config.get("statement_days") or [1, 5]]
    return f"{month}-{max(days):02d}"


def is_overdue(month: str, *, today: str | None = None, config: Mapping[str, Any] | None = None) -> bool:
    deadline = statement_deadline(month, config)
    return (today or db.now_iso()[:10]) > deadline


def _days_between(start: str, end: str) -> int | None:
    try:
        first = datetime.fromisoformat(start)
        second = datetime.fromisoformat(end)
    except ValueError:
        return None
    return (second - first).days


def payment_lag(payments: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """내역서 작성 → 입금까지 걸린 날 (운영 방향의 '43일' 같은 값)."""
    lags: list[int] = []
    for item in payments:
        start = str(item.get("statement_date") or "")
        end = str(item.get("paid_at") or "")
        days = _days_between(start, end)
        if days is not None and days >= 0:
            lags.append(days)
    return {
        "count": len(lags),
        "average_days": round(sum(lags) / len(lags), 1) if lags else None,
        "max_days": max(lags) if lags else None,
        "grace_days": DEFAULT_GRACE_DAYS,
        "overdue": [lag for lag in lags if lag > DEFAULT_GRACE_DAYS],
        "horizon": (datetime.now() + timedelta(days=DEFAULT_GRACE_DAYS)).date().isoformat(),
    }
