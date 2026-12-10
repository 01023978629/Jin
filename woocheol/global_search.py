"""통합 검색 — 현장·내역서·수금·사례·보증·일감·게시·알림을 한 번에.

SQLite 표와 ``data/*.json`` 을 함께 뒤집니다. 검색어는 **LIKE 특수문자를 escape** 해서
``%``·``_`` 가 와일드카드로 새지 않게 합니다.

검색 대상:

| 종류 | 어디서 |
|---|---|
| 현장 | `sites`, `one_cycle_sites` |
| 사례 | `cases` |
| 내역서·수금 | `data/reconcile.json` 행 |
| 보증 | `data/warranty.json` |
| 일감·승인 | `work_queue`, `approval_queue` |
| 게시 | `publish_queue` |
| 알림 | `data/alerts.json` |

    from woocheol import global_search
    result = global_search.search(conn, "예시현장A")
    result["total"]              # 전체 건수
    result["groups"][0]["items"] # 종류별 결과

개인정보: 검색은 로컬 파일과 DB 만 읽습니다. 밖으로 나가지 않습니다.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from woocheol import db

TYPE_LABELS: dict[str, str] = {
    "site": "현장",
    "case": "사례",
    "cycle": "원싸이클",
    "reconcile": "내역서·수금",
    "warranty": "보증",
    "task": "일감",
    "approval": "승인",
    "publish": "게시",
    "alert": "알림",
}
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snippet(text: Any, query: str, width: int = 70) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    if not value:
        return ""
    lower = value.lower()
    index = lower.find(query.lower())
    if index < 0:
        return value[:width] + ("…" if len(value) > width else "")
    start = max(0, index - width // 3)
    end = min(len(value), start + width)
    return ("…" if start else "") + value[start:end] + ("…" if end < len(value) else "")


def _score(title: str, text: str, query: str) -> float:
    low_title = str(title or "").lower()
    low_query = query.lower()
    score = 0.0
    if low_title == low_query:
        score += 100
    elif low_title.startswith(low_query):
        score += 80
    elif low_query in low_title:
        score += 60
    elif low_query in str(text or "").lower():
        score += 40
    else:
        return 0.0
    return score + min(len(str(text or "")) / 1000.0, 5)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return dict(data) if isinstance(data, Mapping) else {}


def _rows(conn, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
    try:
        return [dict(row) for row in conn.execute(sql, list(params))]
    except Exception:  # noqa: BLE001 - 표가 없는 옛 DB 에서도 검색은 살아 있게
        return []


def _like(query: str) -> str:
    return f"%{_escape(query)}%"


def _db_items(conn, query: str, *, limit: int) -> dict[str, list[dict[str, Any]]]:
    like = _like(query)
    groups: dict[str, list[dict[str, Any]]] = {key: [] for key in TYPE_LABELS}

    for row in _rows(
        conn,
        "SELECT site_key, name, status, address FROM sites"
        " WHERE name LIKE ? ESCAPE '\\' OR site_key LIKE ? ESCAPE '\\' OR address LIKE ? ESCAPE '\\'"
        " ORDER BY updated_at DESC LIMIT ?",
        (like, like, like, limit),
    ):
        groups["site"].append(
            {
                "type": "site",
                "key": row.get("site_key"),
                "title": row.get("name") or row.get("site_key"),
                "snippet": _snippet(row.get("address"), query),
                "meta": {"status": row.get("status"), "site_key": row.get("site_key")},
                "api": "/api/sites",
            }
        )

    for row in _rows(
        conn,
        "SELECT case_key, site_key, title, work_type, work_date, status FROM cases"
        " WHERE title LIKE ? ESCAPE '\\' OR work_type LIKE ? ESCAPE '\\' OR site_key LIKE ? ESCAPE '\\'"
        " ORDER BY updated_at DESC LIMIT ?",
        (like, like, like, limit),
    ):
        groups["case"].append(
            {
                "type": "case",
                "key": row.get("case_key"),
                "title": row.get("title"),
                "snippet": _snippet(" · ".join(str(row.get(key) or "") for key in ("work_type", "work_date")), query),
                "meta": {"site_key": row.get("site_key"), "status": row.get("status"), "date": row.get("work_date")},
                "api": "/api/cases",
            }
        )

    for row in _rows(
        conn,
        "SELECT site_key, name, aliases, work_date, partner, open_stages FROM one_cycle_sites"
        " WHERE name LIKE ? ESCAPE '\\' OR site_key LIKE ? ESCAPE '\\' OR aliases LIKE ? ESCAPE '\\'"
        " ORDER BY work_date DESC LIMIT ?",
        (like, like, like, limit),
    ):
        groups["cycle"].append(
            {
                "type": "cycle",
                "key": row.get("site_key"),
                "title": row.get("name"),
                "snippet": _snippet(
                    " · ".join(str(row.get(key) or "") for key in ("work_date", "partner", "aliases")), query
                ),
                "meta": {"work_date": row.get("work_date"), "partner": row.get("partner"),
                         "open_stages": json.loads(row["open_stages"]) if row.get("open_stages") else []},
                "api": "/api/one-cycle",
            }
        )

    for row in _rows(
        conn,
        "SELECT id, task_key, kind, title, status, source FROM work_queue"
        " WHERE title LIKE ? ESCAPE '\\' OR task_key LIKE ? ESCAPE '\\'"
        " ORDER BY id DESC LIMIT ?",
        (like, like, limit),
    ):
        groups["task"].append(
            {
                "type": "task",
                "key": row.get("task_key"),
                "title": row.get("title"),
                "snippet": _snippet(row.get("kind"), query),
                "meta": {"id": row.get("id"), "status": row.get("status"), "kind": row.get("kind")},
                "api": "/api/work-queue",
            }
        )

    for row in _rows(
        conn,
        "SELECT id, item_key, kind, title, summary, status FROM approval_queue"
        " WHERE title LIKE ? ESCAPE '\\' OR summary LIKE ? ESCAPE '\\'"
        " ORDER BY id DESC LIMIT ?",
        (like, like, limit),
    ):
        groups["approval"].append(
            {
                "type": "approval",
                "key": row.get("item_key"),
                "title": row.get("title"),
                "snippet": _snippet(row.get("summary"), query),
                "meta": {"id": row.get("id"), "status": row.get("status"), "kind": row.get("kind")},
                "api": "/api/approvals",
            }
        )

    for row in _rows(
        conn,
        "SELECT id, channel, title, body, case_key, status, posted_at FROM publish_queue"
        " WHERE title LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\' OR case_key LIKE ? ESCAPE '\\'"
        " ORDER BY id DESC LIMIT ?",
        (like, like, like, limit),
    ):
        groups["publish"].append(
            {
                "type": "publish",
                "key": row.get("id"),
                "title": row.get("title"),
                "snippet": _snippet(row.get("body"), query),
                "meta": {"id": row.get("id"), "channel": row.get("channel"), "status": row.get("status")},
                "api": "/api/publish-queue",
            }
        )

    for row in _rows(
        conn,
        "SELECT id, kind, title, message, source, status, created_at FROM alerts"
        " WHERE title LIKE ? ESCAPE '\\' OR message LIKE ? ESCAPE '\\'"
        " ORDER BY id DESC LIMIT ?",
        (like, like, limit),
    ):
        groups["alert"].append(
            {
                "type": "alert",
                "key": row.get("id"),
                "title": row.get("title"),
                "snippet": _snippet(row.get("message"), query),
                "meta": {"id": row.get("id"), "kind": row.get("kind"), "status": row.get("status")},
                "api": "/api/alerts",
            }
        )
    return groups


def _file_items(root: Path, query: str, *, limit: int) -> dict[str, list[dict[str, Any]]]:
    like = query.lower()
    groups: dict[str, list[dict[str, Any]]] = {key: [] for key in TYPE_LABELS}

    reconcile = _read_json(root / "data" / "reconcile.json")
    for row in reconcile.get("rows") or []:
        if not isinstance(row, Mapping):
            continue
        text = " ".join(str(row.get(key) or "") for key in ("site", "partner", "status"))
        if like in text.lower():
            groups["reconcile"].append(
                {
                    "type": "reconcile",
                    "key": row.get("site"),
                    "title": row.get("site"),
                    "snippet": _snippet(
                        f"내역서 {row.get('billed')} · 입금 {row.get('paid')} · 잔액 {row.get('receivable')}", query
                    ),
                    "meta": {"partner": row.get("partner"), "status": row.get("status"), "risk": row.get("risk")},
                    "api": "/api/reconcile",
                }
            )

    warranty = _read_json(root / "data" / "warranty.json")
    for row in warranty.get("sites") or []:
        if not isinstance(row, Mapping):
            continue
        text = " ".join(str(row.get(key) or "") for key in ("name", "trades", "partner"))
        if like in text.lower():
            groups["warranty"].append(
                {
                    "type": "warranty",
                    "key": row.get("name"),
                    "title": row.get("name"),
                    "snippet": _snippet(
                        f"보증 끝 {row.get('warranty_end')} · 상태 {row.get('overall_status')}", query
                    ),
                    "meta": {"work_date": row.get("work_date"), "status": row.get("overall_status"),
                             "days_left": row.get("nearest_days_left")},
                    "api": "/api/warranty",
                }
            )

    alerts = _read_json(root / "data" / "alerts.json")
    seen = {str(item.get("key")) for item in groups["alert"]}
    for row in alerts.get("items") or []:
        if not isinstance(row, Mapping):
            continue
        text = f"{row.get('title') or ''} {row.get('message') or ''}"
        if like in text.lower() and str(row.get("key")) not in seen:
            groups["alert"].append(
                {
                    "type": "alert",
                    "key": row.get("key"),
                    "title": row.get("title"),
                    "snippet": _snippet(row.get("message"), query),
                    "meta": {"kind": row.get("kind"), "status": row.get("status"), "severity": row.get("severity")},
                    "api": "/api/alerts",
                }
            )
    return groups


def search(
    conn,
    query: str,
    *,
    root: str | Path | None = None,
    limit: int = DEFAULT_LIMIT,
    types: Iterable[str] | None = None,
) -> dict[str, Any]:
    """검색어 하나로 DB + ``data/`` 를 뒤집니다."""
    text = re.sub(r"\s+", " ", str(query or "")).strip()
    safe_limit = max(1, min(int(limit), MAX_LIMIT))
    if not text:
        return {"ok": True, "query": "", "total": 0, "groups": [], "types": dict(TYPE_LABELS),
                "note": "검색어를 입력하세요"}
    if len(text) < 2:
        return {"ok": False, "query": text, "total": 0, "groups": [], "types": dict(TYPE_LABELS),
                "error": "검색어는 두 글자 이상이어야 합니다"}
    base = Path(root) if root else Path.cwd()
    groups = _db_items(conn, text, limit=safe_limit * 2) if conn is not None else {
        key: [] for key in TYPE_LABELS
    }
    for key, items in _file_items(base, text, limit=safe_limit * 2).items():
        groups.setdefault(key, []).extend(items)
    wanted = {str(item) for item in types} if types else set(TYPE_LABELS)

    result_groups = []
    total = 0
    for key, label in TYPE_LABELS.items():
        if key not in wanted:
            continue
        items = []
        for item in groups.get(key) or []:
            score = _score(str(item.get("title") or ""), str(item.get("snippet") or ""), text)
            if score <= 0:
                continue
            items.append({**item, "score": round(score, 2)})
        items.sort(key=lambda item: (-item["score"], str(item.get("title") or "")))
        items = items[:safe_limit]
        total += len(items)
        result_groups.append({"type": key, "label": label, "count": len(items), "items": items})
    result_groups.sort(key=lambda group: (-group["count"], group["type"]))
    return {
        "ok": True,
        "query": text,
        "total": total,
        "groups": [group for group in result_groups if group["count"]],
        "types": dict(TYPE_LABELS),
        "limit": safe_limit,
        "at": db.now_iso(),
    }
