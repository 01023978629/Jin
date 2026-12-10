"""실시간 알림 · 에스컬레이션 허브 — 여러 기록을 한 곳에서 보고, 같은 알림은 한 번만.

모으는 것:

- **미수금 연체** — ``data/reconcile.json`` 의 overdue, ``data/billing.json`` 의 미입금
- **PR/CI 실패** — ``data/github_report.json`` 의 실패한 워크플로
- **릴레이 연속 실패 / 양쪽 한도 쿨다운** — 마지막 릴레이 실행의 제공자 상태
- **보증 임박** — ``data/warranty.json`` 의 D-30 · D-7 · 무상점검
- **승인 대기 초과** — 승인 큐에 ``approval_hours`` 시간 넘게 쌓인 항목

같은 알림은 **키(kind+대상)** 로 묶어 ``data/alerts.json`` 한 파일에 중복 없이 남깁니다.
읽음(``read``)·확인(``ack``)을 하면 ``cooldown_hours`` 동안 다시 뜨지 않고, 조건이
사라지면 ``resolved`` 로 닫힙니다.

바깥으로 보내는 알림은 **선택**입니다. 실제 URL 은 ``config/alerts.local.json``
(gitignore)에서만 읽고, 없으면 ``data/alerts.log`` 에만 남깁니다.

    from woocheol import notifier
    report = notifier.collect_and_save(conn)
    report["counts"]["open"]
    notifier.ack(keys=["warranty:예시현장A"], mode="ack")

개인정보: 현장 이름·금액·날짜만 다룹니다. 연락처는 읽지 않습니다.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping

from woocheol import db

DEFAULT_CONFIG: dict[str, Any] = {
    "cooldown_hours": 24,
    "approval_hours": 24,
    "relay_fail_streak": 2,
    "max_items": 300,
    "webhook_url": "",
    "webhook_timeout_s": 5,
    "min_severity": "warning",
    "_note": "실제 웹훅 URL 은 config/alerts.local.json 에만 적으세요(공개 저장소 금지). 비우면 data/alerts.log 에만 남깁니다.",
}

KIND_LABELS: dict[str, str] = {
    "receivable": "미수금",
    "ci": "PR·CI",
    "relay": "릴레이",
    "warranty": "보증",
    "approval": "승인 대기",
}
SEVERITY_RANK = {"info": 1, "warning": 2, "critical": 3}
STATUSES = ("open", "read", "ack", "resolved")
DEFAULT_FILE = "data/alerts.json"
DEFAULT_LOG = "data/alerts.log"


class NotifierError(ValueError):
    """설정이 잘못됐을 때."""


def _now(moment: datetime | None = None) -> datetime:
    return moment or datetime.now().astimezone()


def _iso(moment: datetime | None = None) -> str:
    return _now(moment).isoformat(timespec="seconds")


def _key(kind: str, subject: Any) -> str:
    digest = hashlib.sha1(f"{kind}|{subject}".encode("utf-8")).hexdigest()[:12]
    return f"{kind}:{digest}"


def _safe_int(value: Any, fallback: int, *, minimum: int = 0, maximum: int = 100000) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return fallback
    return max(minimum, min(number, maximum))


def load_config(root: str | os.PathLike[str] | None = None) -> tuple[dict[str, Any], list[str]]:
    """``config/alerts.json`` + ``config/alerts.local.json`` (웹훅 URL 은 여기서만)."""
    from woocheol import settings

    raw, warnings = settings.load_json("alerts", DEFAULT_CONFIG, root)
    config = dict(DEFAULT_CONFIG)
    if isinstance(raw, Mapping):
        config["cooldown_hours"] = _safe_int(raw.get("cooldown_hours"), DEFAULT_CONFIG["cooldown_hours"])
        config["approval_hours"] = _safe_int(raw.get("approval_hours"), DEFAULT_CONFIG["approval_hours"])
        config["relay_fail_streak"] = _safe_int(
            raw.get("relay_fail_streak"), DEFAULT_CONFIG["relay_fail_streak"], minimum=1
        )
        config["max_items"] = _safe_int(raw.get("max_items"), DEFAULT_CONFIG["max_items"], minimum=10)
        config["webhook_timeout_s"] = _safe_int(
            raw.get("webhook_timeout_s") or 5, 5, minimum=1, maximum=30
        )
        severity = str(raw.get("min_severity") or "warning").strip()
        config["min_severity"] = severity if severity in SEVERITY_RANK else "warning"
        url = str(raw.get("webhook_url") or "").strip()
        if url:
            if url.startswith(("https://", "http://")):
                config["webhook_url"] = url
            else:
                warnings.append("alerts.local.json 의 webhook_url 이 http(s) 주소가 아닙니다 — 무시합니다")
    else:
        warnings.append("alerts.json 의 최상위가 객체가 아닙니다")
    return config, warnings


# ---------------------------------------------------------------- 파일


def alerts_path(root: str | os.PathLike[str] | None = None) -> Path:
    base = Path(root) if root else Path.cwd()
    return base / DEFAULT_FILE


def log_path(root: str | os.PathLike[str] | None = None) -> Path:
    base = Path(root) if root else Path.cwd()
    return base / DEFAULT_LOG


def load(root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    target = alerts_path(root)
    if not target.is_file():
        return {"items": [], "updated_at": None}
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"items": [], "updated_at": None}
    items = [dict(item) for item in (data.get("items") or []) if isinstance(item, Mapping)]
    return {"items": items, "updated_at": data.get("updated_at")}


def save(data: Mapping[str, Any], root: str | os.PathLike[str] | None = None) -> Path:
    target = alerts_path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    items = sorted(
        list(data.get("items") or []),
        key=lambda item: (
            0 if str(item.get("status")) == "open" else 1,
            -int(SEVERITY_RANK.get(str(item.get("severity")), 1)),
            str(item.get("first_seen") or ""),
        ),
    )
    payload = {"updated_at": _iso(), "items": items}
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    os.replace(temp, target)
    return target


def _read_json(path: Path) -> dict[str, Any]:
    try:
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return dict(data) if isinstance(data, Mapping) else {}


# ---------------------------------------------------------------- 모으기


def _event(
    kind: str,
    subject: Any,
    title: str,
    message: str,
    *,
    severity: str = "warning",
    source: str = "",
    data: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "key": _key(kind, subject),
        "kind": kind,
        "kind_label": KIND_LABELS.get(kind, kind),
        "subject": str(subject),
        "title": title,
        "message": message,
        "severity": severity if severity in SEVERITY_RANK else "warning",
        "source": source,
        "data": dict(data or {}),
    }


def from_reconcile(root: Path) -> list[dict[str, Any]]:
    """미수금 연체 — 내역서-수금 대사 결과."""
    report = _read_json(root / "data" / "reconcile.json")
    events = []
    for row in report.get("overdue") or []:
        if not isinstance(row, Mapping):
            continue
        site = row.get("site") or row.get("name") or "?"
        receivable = row.get("receivable")
        days = row.get("days_open")
        try:
            amount = int(float(str(receivable).replace(",", "")))
        except (TypeError, ValueError):
            amount = None
        severity = "critical" if (isinstance(days, (int, float)) and days >= 45) else "warning"
        message = f"{days}일 경과 · 잔액 {'{:,}'.format(amount) + '원' if amount is not None else '금액 미확인'}"
        events.append(
            _event(
                "receivable",
                site,
                f"미수금 — {site}",
                message,
                severity=severity,
                source="reconcile",
                data={"partner": row.get("partner"), "receivable": amount, "days_open": days},
            )
        )
    return events


def from_billing(root: Path) -> list[dict[str, Any]]:
    """내역서는 있는데 입금 기록이 없는 현장 — 월 마감 점검 결과."""
    report = _read_json(root / "data" / "billing.json")
    events = []
    for row in report.get("unpaid") or []:
        if not isinstance(row, Mapping):
            continue
        site = row.get("site") or "?"
        if not site:
            continue
        events.append(
            _event(
                "receivable",
                site,
                f"미수금 — {site}",
                str(row.get("reason") or "입금 기록이 없습니다"),
                severity="warning",
                source="billing",
                data={"partner": row.get("partner"), "month": row.get("month")},
            )
        )
    return events


def from_github(root: Path) -> list[dict[str, Any]]:
    """PR·CI 실패 — ``data/github_report.json``."""
    report = _read_json(root / "data" / "github_report.json")
    events = []
    for row in report.get("failed_runs") or []:
        if not isinstance(row, Mapping):
            continue
        repo = str(row.get("repo") or "?")
        run_id = row.get("id") or row.get("workflow")
        workflow = str(row.get("workflow") or "워크플로")
        events.append(
            _event(
                "ci",
                f"{repo}#{run_id}",
                f"CI 실패 — {repo} · {workflow}",
                f"{row.get('branch') or ''} · {row.get('conclusion') or 'failure'}",
                severity="warning",
                source="github",
                data={"repo": repo, "url": row.get("url"), "run_id": run_id},
            )
        )
    return events


def from_warranty(root: Path) -> list[dict[str, Any]]:
    """보증 임박·무상점검 시기 — ``data/warranty.json``."""
    report = _read_json(root / "data" / "warranty.json")
    events = []
    for row in report.get("sites") or []:
        if not isinstance(row, Mapping):
            continue
        name = str(row.get("name") or "?")
        days = row.get("nearest_days_left")
        status = str(row.get("overall_status") or "")
        if status == "due_d7":
            events.append(
                _event(
                    "warranty",
                    f"{name}:d7",
                    f"보증 D-7 — {name}",
                    f"{row.get('trades') or ''} 보증이 {days}일 뒤 끝납니다",
                    severity="critical",
                    source="warranty",
                    data={"site": name, "days_left": days, "status": status},
                )
            )
        elif status == "due_d30":
            events.append(
                _event(
                    "warranty",
                    f"{name}:d30",
                    f"보증 D-30 — {name}",
                    f"{row.get('trades') or ''} 보증이 {days}일 뒤 끝납니다",
                    severity="warning",
                    source="warranty",
                    data={"site": name, "days_left": days, "status": status},
                )
            )
        free = row.get("free_check") if isinstance(row.get("free_check"), Mapping) else {}
        if free.get("status") in ("due", "overdue"):
            events.append(
                _event(
                    "warranty",
                    f"{name}:free",
                    f"무상점검 시기 — {name}",
                    f"{free.get('due')} 무상점검 ({free.get('status')})",
                    severity="info",
                    source="warranty",
                    data={"site": name, "due": free.get("due")},
                )
            )
    return events


def from_relay(conn) -> list[dict[str, Any]]:
    """릴레이 연속 실패 · 모든 작업자 한도 쿨다운."""
    if conn is None:
        return []
    latest = db.latest_relay_run(conn)
    if not latest:
        return []
    events: list[dict[str, Any]] = []
    detail = latest.get("detail") if isinstance(latest.get("detail"), Mapping) else {}
    providers = detail.get("providers") if isinstance(detail.get("providers"), Mapping) else {}
    cooling = [
        str(name)
        for name, value in providers.items()
        if isinstance(value, Mapping) and value.get("cooling")
    ]
    if providers and len(cooling) >= len(providers):
        events.append(
            _event(
                "relay",
                f"{latest.get('id')}:all-cooling",
                "릴레이 — 모든 작업자 한도 쿨다운",
                f"{', '.join(cooling)} 모두 쉽니다. 다음 실행에서 이어집니다.",
                severity="critical",
                source="relay",
                data={"relay_id": latest.get("id"), "providers": cooling},
            )
        )
    failures = int(latest.get("tasks_failed") or 0)
    if failures >= 2 or str(latest.get("status")) == "failed":
        events.append(
            _event(
                "relay",
                f"{latest.get('id')}:failed",
                "릴레이 연속 실패",
                f"실행 #{latest.get('id')} · 실패 {failures}건 · {latest.get('error') or '상태 ' + str(latest.get('status'))}",
                severity="warning" if failures < 3 else "critical",
                source="relay",
                data={"relay_id": latest.get("id"), "tasks_failed": failures},
            )
        )
    return events


def from_approvals(conn, *, hours: float = 24.0, moment: datetime | None = None) -> list[dict[str, Any]]:
    """승인 대기 초과 — 대표 결정을 기다리는 항목."""
    if conn is None:
        return []
    now = _now(moment)
    events = []
    for item in db.list_approvals(conn, status="pending", limit=300):
        created = str(item.get("created_at") or "")
        try:
            stamp = datetime.fromisoformat(created)
        except ValueError:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.astimezone()
        age_h = (now - stamp).total_seconds() / 3600.0
        if age_h < float(hours):
            continue
        events.append(
            _event(
                "approval",
                item.get("id"),
                f"승인 대기 {int(age_h)}시간 — {item.get('title')}",
                f"{item.get('kind')} · 위험도 {item.get('risk')} · 대표 결정을 기다립니다",
                severity="warning",
                source="approval",
                data={"approval_id": item.get("id"), "kind": item.get("kind")},
            )
        )
    return events


def collect(
    conn=None,
    *,
    root: str | os.PathLike[str] | None = None,
    config: Mapping[str, Any] | None = None,
    now: datetime | None = None,
    existing: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """새 알림을 모으고 기존 파일과 합칩니다 (저장은 ``collect_and_save``)."""
    base = Path(root) if root else Path.cwd()
    conf, warnings = load_config(root) if config is None else (dict(config), [])
    moment = _now(now)
    current = dict(existing) if existing is not None else load(base)

    events: list[dict[str, Any]] = []
    events.extend(from_reconcile(base))
    events.extend(from_billing(base))
    events.extend(from_github(base))
    events.extend(from_warranty(base))
    events.extend(from_relay(conn))
    events.extend(from_approvals(conn, hours=float(conf.get("approval_hours") or 24), moment=moment))

    merged, new_items, reopened = _merge(current.get("items") or [], events, conf, moment)
    counts = _counts(merged)
    return {
        "ok": True,
        "at": _iso(moment),
        "items": merged,
        "new": new_items,
        "reopened": reopened,
        "counts": counts,
        "by_kind": _by_kind(merged),
        "by_severity": _by_severity(merged),
        "config": {
            "cooldown_hours": conf.get("cooldown_hours"),
            "approval_hours": conf.get("approval_hours"),
            "webhook": bool(conf.get("webhook_url")),
        },
        "warnings": warnings,
    }


def _merge(
    existing: Iterable[Mapping[str, Any]],
    events: Iterable[Mapping[str, Any]],
    config: Mapping[str, Any],
    moment: datetime,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    items: dict[str, dict[str, Any]] = {
        str(item.get("key")): dict(item) for item in existing if item.get("key")
    }
    seen: set[str] = set()
    new_items: list[dict[str, Any]] = []
    reopened: list[dict[str, Any]] = []
    cooldown = timedelta(hours=float(config.get("cooldown_hours") or 24))
    for event in events:
        key = str(event["key"])
        seen.add(key)
        old = items.get(key)
        if old is None:
            entry = {
                **dict(event),
                "status": "open",
                "first_seen": _iso(moment),
                "last_seen": _iso(moment),
                "count": 1,
                "ack_at": None,
                "ack_by": None,
                "note": "",
                "cooldown_until": None,
            }
            items[key] = entry
            new_items.append(entry)
            continue
        old["last_seen"] = _iso(moment)
        old["message"] = event.get("message") or old.get("message")
        old["title"] = event.get("title") or old.get("title")
        old["data"] = dict(event.get("data") or {})
        if SEVERITY_RANK.get(str(event.get("severity")), 1) > SEVERITY_RANK.get(str(old.get("severity")), 1):
            old["severity"] = event.get("severity")
        status = str(old.get("status"))
        if status in ("read", "ack"):
            until = str(old.get("cooldown_until") or "")
            if until and moment < _parse(until):
                continue
            old["status"] = "open"
            old["count"] = int(old.get("count") or 0) + 1
            old["reopened_at"] = _iso(moment)
            old["ack_at"] = None
            old["cooldown_until"] = None
            reopened.append(old)
        elif status == "resolved":
            old["status"] = "open"
            old["count"] = int(old.get("count") or 0) + 1
            old["resolved_at"] = None
            reopened.append(old)
        else:
            old["count"] = int(old.get("count") or 0) + 1
    for key, item in items.items():
        if key not in seen and str(item.get("status")) == "open":
            item["status"] = "resolved"
            item["resolved_at"] = _iso(moment)

    ordered = list(items.values())
    limit = int(config.get("max_items") or 300)
    if len(ordered) > limit:
        keep = sorted(
            ordered,
            key=lambda item: (
                0 if str(item.get("status")) == "open" else 1,
                str(item.get("last_seen") or ""),
            ),
        )[-limit:]
        ordered = keep
    return ordered, new_items, reopened


def _parse(value: str) -> datetime:
    try:
        stamp = datetime.fromisoformat(str(value))
    except ValueError:
        return datetime.min.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return stamp if stamp.tzinfo else stamp.astimezone()


def _counts(items: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    counts = {status: 0 for status in STATUSES}
    counts["total"] = 0
    counts["unread"] = 0
    for item in items:
        status = str(item.get("status") or " open".strip())
        counts[status] = counts.get(status, 0) + 1
        counts["total"] += 1
        if status == "open":
            counts["unread"] += 1
    return counts


def _by_kind(items: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    result: dict[str, int] = {}
    for item in items:
        if str(item.get("status")) != "open":
            continue
        kind = str(item.get("kind") or "other")
        result[kind] = result.get(kind, 0) + 1
    return result


def _by_severity(items: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    result = {name: 0 for name in SEVERITY_RANK}
    for item in items:
        if str(item.get("status")) != "open":
            continue
        result[str(item.get("severity") or "info")] = result.get(str(item.get("severity") or "info"), 0) + 1
    return result


# ---------------------------------------------------------------- 알림 내보내기


def send(report: Mapping[str, Any], config: Mapping[str, Any], root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """웹훅이 설정돼 있으면 보내고, 아니면 로컬 로그에만 남깁니다."""
    base = Path(root) if root else Path.cwd()
    threshold = SEVERITY_RANK.get(str(config.get("min_severity") or "warning"), 2)
    fresh = [
        item for item in list(report.get("new") or []) + list(report.get("reopened") or [])
        if SEVERITY_RANK.get(str(item.get("severity")), 1) >= threshold
    ]
    if not fresh:
        return {"mode": "none", "sent": 0, "reason": "새 알림 없음"}
    stamp = str(report.get("at") or _iso())
    lines = [
        f"{stamp} [{item.get('severity')}][{item.get('kind')}] {item.get('title')} — {item.get('message')}"
        for item in fresh
    ]
    url = str(config.get("webhook_url") or "").strip()
    if not url:
        target = log_path(root)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as handle:
                for line in lines:
                    handle.write(line + "\n")
        except OSError as exc:
            return {"mode": "log", "sent": 0, "error": str(exc), "path": target.name}
        return {"mode": "log", "sent": len(lines), "path": str(target.relative_to(base)) if target.is_relative_to(base) else target.name}
    body = json.dumps(
        {"at": report.get("at"), "counts": report.get("counts"), "items": fresh},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=float(config.get("webhook_timeout_s") or 5)) as response:
            code = int(getattr(response, "status", 0) or 0)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"mode": "webhook", "sent": 0, "error": str(exc)}
    return {"mode": "webhook", "sent": len(fresh), "status": code}


# ---------------------------------------------------------------- 저장·확인


def collect_and_save(
    conn=None,
    *,
    root: str | os.PathLike[str] | None = None,
    config: Mapping[str, Any] | None = None,
    now: datetime | None = None,
    notify: bool = True,
) -> dict[str, Any]:
    """모아서 ``data/alerts.json`` 에 저장하고, 설정이 있으면 알림을 내보냅니다."""
    report = collect(conn, root=root, config=config, now=now)
    conf = config if config is not None else load_config(root)[0]
    save(report, root)
    delivered = send(report, conf, root) if notify else {"mode": "skipped", "sent": 0}
    report["delivered"] = delivered
    return report


def ack(
    *,
    root: str | os.PathLike[str] | None = None,
    keys: Iterable[str] | None = None,
    ids: Iterable[str] | None = None,
    mode: str = "ack",
    by: str = "owner",
    note: str = "",
    all_open: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """읽음(``read``) 또는 확인(``ack``) 처리. ack 은 쿨다운 동안 다시 뜨지 않습니다."""
    if mode not in ("read", "ack"):
        raise NotifierError("mode 는 'read' 또는 'ack' 여야 합니다")
    conf, _ = load_config(root)
    data = load(root)
    wanted = {str(item) for item in (list(keys or []) + list(ids or []))}
    moment = _now(now)
    until = (moment + timedelta(hours=float(conf.get("cooldown_hours") or 24))).isoformat(timespec="seconds")
    changed: list[str] = []
    for item in data.get("items") or []:
        if str(item.get("status")) != "open":
            continue
        if not all_open and str(item.get("key")) not in wanted and str(item.get("id")) not in wanted:
            continue
        item["status"] = mode
        item["ack_at"] = _iso(moment)
        item["ack_by"] = by
        item["note"] = note or item.get("note") or ""
        if mode == "ack":
            item["cooldown_until"] = until
        changed.append(str(item.get("key")))
    save(data, root)
    return {"ok": True, "changed": len(changed), "keys": changed, "mode": mode, "counts": _counts(data.get("items") or [])}


def summary(root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """대시보드 알림 벨 — 미확인 건수와 목록."""
    data = load(root)
    items = data.get("items") or []
    return {
        "ok": True,
        "counts": _counts(items),
        "by_kind": _by_kind(items),
        "by_severity": _by_severity(items),
        "items": items,
        "open": [item for item in items if str(item.get("status")) == "open"],
        "updated_at": data.get("updated_at"),
        "kinds": dict(KIND_LABELS),
        "file": str(alerts_path(root)),
    }


def collect_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 알림 허브를 다시 모읍니다."""
    root = given.get("workdir")
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        report = collect_and_save(
            conn,
            root=root,
            notify=not bool(params.get("no_notify")),
        )
    finally:
        conn.close()
    return {
        "ok": True,
        "open": report["counts"]["unread"],
        "new": len(report["new"]),
        "reopened": len(report["reopened"]),
        "delivered": report.get("delivered", {}).get("mode"),
        "report": "data/alerts.json",
    }
