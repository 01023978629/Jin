"""고객 안내문 생성기 — 예약·시공 전·완료/보증·정산·후기 문구 초안.

**자동 발송은 하지 않습니다.** 문구를 만들어 복사하거나, 필요하면 승인 큐(`other`)에
"보낼 후보"로 올릴 뿐입니다. 보내는 일은 대표가 직접 합니다.

- 예약 확정 · 시공 전 안내(단수·소음·주차) · 시공 완료/보증 · 정산/입금 요청 · 후기 요청
- 개인정보·동호수 가드: `package_builder.guard_text` 규칙을 그대로 씁니다.
  `allow_contact: true` 면 대표 본인 연락처로 보고 **경고로 낮춥니다**(막지는 않음).
- 보증 개월 수는 `warranty_tracker` 설정(방수 24·배관 12개월)에서 가져옵니다.

    from woocheol import customer_templates as t
    out = t.render("before_work", {"site": "예시현장A", "date": "2026-12-15", "time": "09:00"})
    out["body"]          # 복사해서 보낼 문구
    out["safe"]          # 가드 통과 여부

공개 저장소에는 실제 고객 이름·연락처를 넣지 않습니다.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Mapping

from woocheol import db

KINDS: dict[str, dict[str, Any]] = {
    "booking_confirmed": {
        "label": "예약 확정",
        "title": "{site} 방문 예약 안내",
        "required": ["site", "date", "time"],
        "body": (
            "안녕하세요, {company}입니다.\n"
            "{site} 방문 일정이 확정되었습니다.\n\n"
            "- 날짜: {date}\n"
            "- 시간: {time}\n"
            "- 작업: {work}\n\n"
            "방문 전에 주차 위치와 출입 방법만 알려 주시면 바로 시작하겠습니다.\n"
            "일정 변경이 필요하시면 하루 전까지 연락 주세요.\n\n"
            "감사합니다."
        ),
    },
    "before_work": {
        "label": "시공 전 안내",
        "title": "{site} 시공 전 안내 말씀",
        "required": ["site", "date"],
        "body": (
            "안녕하세요, {company}입니다.\n"
            "{date} {site} 시공을 앞두고 미리 말씀드립니다.\n\n"
            "- 단수: 작업 시간 동안 물 사용이 잠시 어려울 수 있습니다.\n"
            "- 소음·분진: 드릴·철거 작업으로 소리가 날 수 있어 양해 부탁드립니다.\n"
            "- 주차: {parking}\n"
            "- 준비: 작업 공간의 물건을 조금만 비워 주시면 작업이 빨라집니다.\n\n"
            "작업 범위나 시간은 {work} 기준으로 진행합니다.\n"
            "궁금한 점은 편하게 연락 주세요.\n\n"
            "감사합니다."
        ),
    },
    "after_work": {
        "label": "시공 완료·보증 안내",
        "title": "{site} 시공 완료 안내",
        "required": ["site"],
        "body": (
            "안녕하세요, {company}입니다.\n"
            "{site} 시공이 마무리되었습니다. {work} 작업을 진행했습니다.\n\n"
            "- 보증: {warranty}\n"
            "- 무상점검: 시공 후 약 {free_check_months}개월 뒤 한 번 점검드립니다.\n"
            "- 사용 안내: {care}\n\n"
            "작업 후 2~3일은 환기를 충분히 해 주세요.\n"
            "이상이 보이면 언제든 연락 주시면 확인하겠습니다.\n\n"
            "감사합니다."
        ),
    },
    "warranty": {
        "label": "보증 안내",
        "title": "{site} 하자보증 안내",
        "required": ["site"],
        "body": (
            "안녕하세요, {company}입니다.\n"
            "{site} 작업의 하자보증 기간을 안내드립니다.\n\n"
            "- 공정: {work}\n"
            "- 보증: {warranty}\n"
            "- 보증 시작: {date}\n\n"
            "보증 기간 안에 이상이 생기면 사진과 함께 연락 주세요. 확인 후 일정을 잡겠습니다.\n"
            "보증은 정상 사용을 기준으로 하며, 외부 충격·임의 변경은 제외됩니다.\n\n"
            "감사합니다."
        ),
    },
    "payment_request": {
        "label": "정산·입금 요청",
        "title": "{site} 정산 안내",
        "required": ["site"],
        "body": (
            "안녕하세요, {company}입니다.\n"
            "{site} 작업 정산 안내드립니다.\n\n"
            "- 작업: {work}\n"
            "- 금액: {amount}\n"
            "- 입금 계좌: {account}\n\n"
            "내역서와 사진은 따로 보내드렸습니다. 확인하시고 궁금한 점 있으면 말씀해 주세요.\n"
            "입금 확인 후 감사 인사를 드리겠습니다.\n\n"
            "감사합니다."
        ),
    },
    "review_request": {
        "label": "후기 요청",
        "title": "{site} 작업 후기 부탁드립니다",
        "required": ["site"],
        "body": (
            "안녕하세요, {company}입니다.\n"
            "{site} 작업이 잘 마무리되었는지 궁금합니다.\n\n"
            "불편한 점이 있으면 먼저 알려 주시고, 만족하셨다면 짧은 후기 한 줄 부탁드립니다.\n"
            "후기는 다음 작업을 준비하는 데 큰 도움이 됩니다.\n\n"
            "바쁘신 중에 시간 내 주셔서 감사합니다."
        ),
    },
}

DEFAULT_VALUES: dict[str, str] = {
    "company": "저희",
    "work": "요청하신 공정",
    "parking": "건물 주차장 또는 가까운 공영주차장을 이용하시면 됩니다",
    "care": "물 사용과 환기만 조금 신경 써 주세요",
    "account": "○○은행 000-000-000000 (예금주 ○○○)",
    "amount": "협의된 금액",
}

PLACEHOLDER = re.compile(r"\{([A-Za-z0-9_]+)\}")


class TemplateError(ValueError):
    """알 수 없는 종류나 값이 잘못됐을 때."""


def kinds() -> list[dict[str, Any]]:
    return [
        {"kind": key, "label": value["label"], "title": value["title"], "required": list(value["required"])}
        for key, value in KINDS.items()
    ]


def _money(value: Any) -> str:
    try:
        number = int(float(str(value).replace(",", "").replace("원", "").strip()))
    except (TypeError, ValueError):
        return str(value or DEFAULT_VALUES["amount"])
    return f"{number:,}원"


def warranty_text(values: Mapping[str, Any], root: str | None = None) -> str:
    """공정 목록 → '방수 24개월 · 배관 12개월'."""
    from woocheol import warranty_tracker

    config, _ = warranty_tracker.load_config(root)
    trades = values.get("trades")
    if not trades and values.get("trade"):
        trades = [values["trade"]]
    if not trades:
        return f"{config['default_months']}개월 (공정 기준)"
    parts = []
    for trade in trades if isinstance(trades, (list, tuple)) else str(trades).split(","):
        name = str(trade).strip()
        if name:
            parts.append(f"{name} {warranty_tracker.trade_months(name, config)}개월")
    return " · ".join(parts) if parts else f"{config['default_months']}개월"


def build_values(values: Mapping[str, Any] | None, root: str | None = None) -> dict[str, Any]:
    merged: dict[str, Any] = dict(DEFAULT_VALUES)
    merged.update({key: value for key, value in (values or {}).items() if value not in (None, "")})
    merged["amount"] = _money(merged.get("amount"))
    merged["warranty"] = merged.get("warranty") or warranty_text(merged, root)
    merged["free_check_months"] = merged.get("free_check_months") or _free_months(root)
    return merged


def _free_months(root: str | None) -> int:
    from woocheol import warranty_tracker

    config, _ = warranty_tracker.load_config(root)
    return int(config.get("free_check_months") or 6)


def _fill(text: str, values: Mapping[str, Any]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        value = values.get(key, "")
        return str(value) if value is not None else ""

    return PLACEHOLDER.sub(replace, text)


def render(
    kind: str,
    values: Mapping[str, Any] | None = None,
    *,
    root: str | None = None,
    allow_contact: bool = False,
    rules: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """안내문 초안 하나. 가드 결과를 함께 돌려줍니다 (자동 발송 없음)."""
    key = str(kind or "").strip()
    if key not in KINDS:
        raise TemplateError(f"알 수 없는 안내문 종류: {kind!r} (가능: {', '.join(KINDS)})")
    template = KINDS[key]
    merged = build_values(values, root)
    missing = [field for field in template["required"] if not str(merged.get(field) or "").strip()]
    title = _fill(template["title"], merged).strip()
    body = _fill(template["body"], merged).strip()

    from woocheol import package_builder

    guard_rules = dict(rules or package_builder.load_rules(root)[0])
    issues = package_builder.guard_text(body, guard_rules)
    if allow_contact:
        for issue in issues:
            if issue.get("code") in ("phone", "email"):
                issue["severity"] = "warn"
                issue["hint"] = "대표 본인 연락처라면 그대로 두세요 (allow_contact)"
    blocking = [issue for issue in issues if issue.get("severity") == "block"]
    masked = package_builder.mask_text(body, guard_rules)
    return {
        "ok": True,
        "kind": key,
        "label": template["label"],
        "title": title,
        "body": body,
        "masked": masked,
        "fields": {name: merged.get(name) for name in sorted(set(template["required"]) | set(merged))},
        "missing": missing,
        "issues": issues,
        "safe": not blocking and not missing,
        "allow_contact": bool(allow_contact),
        "auto_send": False,
        "note": "자동 발송하지 않습니다. 복사해서 직접 보내거나 승인 큐에 후보로 올리세요.",
        "at": db.now_iso(),
    }


def to_approval(
    conn,
    rendered: Mapping[str, Any],
    *,
    channel: str = "kakao",
    site: str | None = None,
    requested_by: str = "claude",
) -> dict[str, Any]:
    """안내문을 승인 큐에 '보낼 후보'로 올립니다 (보내지는 않습니다)."""
    from woocheol import approval_queue

    title = f"안내문 발송 후보 — {rendered.get('label') or rendered.get('kind')}"
    subject = f"{site or rendered.get('title') or rendered.get('kind')}:{channel}"
    digest = hashlib.sha1(f"{subject}|{rendered.get('body')}".encode("utf-8")).hexdigest()[:10]
    return approval_queue.request(
        conn,
        kind="other",
        title=title,
        summary=f"{channel} · {rendered.get('title')}",
        payload={
            "channel": channel,
            "site": site,
            "kind": rendered.get("kind"),
            "body": rendered.get("body"),
            "auto_send": False,
        },
        key=f"other:template-{digest}",
        requested_by=requested_by,
    )
