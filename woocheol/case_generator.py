"""시공 사례 → 채널별 게시 초안 + 개인정보·금지 문구 가드.

DB 의 ``cases`` · ``sites`` 를 읽어 **당근비즈니스 · 스레드 · 카카오맵 · 네이버 블로그**
형식에 맞는 글을 만듭니다. 채널마다 제목·본문 길이 제한이 달라 (당근비즈니스는
제목 30자) 넘치면 문장 단위로 자르고 ``trimmed`` 로 표시합니다.

가드(``woocheol.case_generator.guard``)는 초안을 내보내기 전에 다음을 봅니다.

==========================  ==========================================
막음(block)                  동·호수, 전화번호, 설정에 적은 고객 이름,
                            금지 문구 (기본 ``1인 직접 시공``)
걸림(warn)                   "○○ 고객님" 같은 호칭, 긴 숫자(계좌·사업자번호 의심)
==========================  ==========================================

규칙은 ``config/guard_rules.json`` 에서 바꿉니다. 고객 이름처럼 공개 저장소에
올리면 안 되는 값은 ``config/guard_rules.local.json`` (gitignore) 에 적으세요.

    from woocheol import case_generator
    result = case_generator.generate(conn, "c1", channels=["danggeun", "threads"])
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from woocheol import settings

DEFAULT_CHANNELS = ("danggeun", "threads", "kakaomap", "naver_blog")


@dataclass(frozen=True)
class ChannelSpec:
    """채널 하나의 형식 — 제목·본문 제한과 말투."""

    key: str
    label: str
    title_limit: int | None
    body_limit: int
    tone: str
    tags: int = 0


CHANNELS: dict[str, ChannelSpec] = {
    "danggeun": ChannelSpec(
        key="danggeun", label="당근비즈니스", title_limit=30, body_limit=500,
        tone="short", tags=3,
    ),
    "threads": ChannelSpec(
        key="threads", label="스레드", title_limit=None, body_limit=500,
        tone="chatty", tags=4,
    ),
    "kakaomap": ChannelSpec(
        key="kakaomap", label="카카오맵", title_limit=None, body_limit=300,
        tone="review", tags=0,
    ),
    "naver_blog": ChannelSpec(
        key="naver_blog", label="네이버 블로그", title_limit=60, body_limit=20000,
        tone="long", tags=6,
    ),
}

DEFAULT_RULES: dict[str, Any] = {
    "block_phone": True,
    "block_unit_number": True,
    "warn_honorific": True,
    "warn_long_number": True,
    "forbidden_phrases": ["1인 직접 시공"],
    "allowed_phrases": [],
    "person_names": [],
    "address_number_lines": True,
}

# 휴대전화·지역번호. 같은 패턴을 대시보드·테스트가 함께 씁니다.
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:01[016789]|02|0[3-6]\d|070)[-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"
)
# "101동 1203호", "3호" 같은 세대 표기. "2호선" 은 뺍니다.
UNIT_PATTERN = re.compile(r"(?<![\dA-Za-z])\d{1,4}\s*(?:동|호)(?!\s*선)(?![\dA-Za-z])")
HONORIFIC_PATTERN = re.compile(r"(?:[가-힣]{2,4})\s*(?:고객님|사장님|대표님|사모님|부인)")
LONG_NUMBER_PATTERN = re.compile(r"(?<!\d)\d{6,}[-.\s]?\d{0,6}(?!\d)")
ADDRESS_PATTERN = re.compile(r"(?:[가-힣]+(?:로|길|동|읍|면))(?:\s?\d{1,4}(?:-\d{1,4})?)")
MASK = "***"


@dataclass
class Issue:
    """가드가 찾은 한 건."""

    code: str
    severity: str  # block · warn
    label: str
    match: str
    hint: str

    def as_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "severity": self.severity,
            "label": self.label,
            "match": self.match,
            "hint": self.hint,
        }


@dataclass
class Draft:
    channel: str
    label: str
    title: str | None
    body: str
    title_limit: int | None
    body_limit: int
    status: str = "ok"  # ok · warn · blocked
    trimmed: bool = False
    issues: list[Issue] = field(default_factory=list)
    source_text: str = ""  # 가드 전 원문 (로컬 확인용, 커밋 금지)

    def as_dict(self, include_source: bool = False) -> dict[str, Any]:
        data = {
            "channel": self.channel,
            "label": self.label,
            "title": self.title,
            "body": self.body,
            "title_limit": self.title_limit,
            "body_limit": self.body_limit,
            "status": self.status,
            "trimmed": self.trimmed,
            "lengths": {
                "title": len(self.title or ""),
                "body": len(self.body),
            },
            "issues": [issue.as_dict() for issue in self.issues],
        }
        if include_source:
            data["source_text"] = self.source_text
        return data


# ---------------------------------------------------------------- guard


def load_rules(root: str | Path | None = None) -> tuple[dict[str, Any], list[str]]:
    raw, warnings = settings.load_json(settings.GUARD_FILE, DEFAULT_RULES, root)
    rules = dict(DEFAULT_RULES)
    if isinstance(raw, Mapping):
        rules.update({key: value for key, value in raw.items() if value is not None})
    for key in ("forbidden_phrases", "allowed_phrases", "person_names"):
        value = rules.get(key)
        if isinstance(value, str):
            rules[key] = [value]
        elif not isinstance(value, list):
            rules[key] = list(DEFAULT_RULES[key])
    return rules, warnings


def guard(text: str, rules: Mapping[str, Any] | None = None) -> list[Issue]:
    """글 한 덩어리에서 막아야 할 값과 걸러야 할 값을 찾습니다."""
    rules = dict(DEFAULT_RULES, **(rules or {}))
    text = text or ""
    issues: list[Issue] = []
    allowed = [str(item) for item in rules.get("allowed_phrases") or [] if str(item).strip()]

    for phrase in rules.get("forbidden_phrases") or []:
        phrase = str(phrase).strip()
        if not phrase or any(phrase in item for item in allowed):
            continue
        for match in re.finditer(re.escape(phrase), text, re.IGNORECASE):
            issues.append(
                Issue("forbidden_phrase", "block", "금지 문구", match.group(0),
                      f"'{phrase}' 는 쓰지 않기로 한 표현입니다")
            )

    for name in rules.get("person_names") or []:
        name = str(name).strip()
        if len(name) < 2:
            continue
        for match in re.finditer(re.escape(name), text):
            issues.append(
                Issue("person_name", "block", "고객 이름", match.group(0),
                      "고객 이름은 초안에서 빼고 '고객님'으로만 씁니다")
            )

    if rules.get("block_phone", True):
        for match in PHONE_PATTERN.finditer(text):
            issues.append(
                Issue("phone", "block", "전화번호", match.group(0), "연락처는 게시글에 넣지 않습니다")
            )

    if rules.get("block_unit_number", True):
        for match in UNIT_PATTERN.finditer(text):
            issues.append(
                Issue("unit_number", "block", "동·호수", match.group(0), "세대 표기는 빼고 동네 이름까지만 씁니다")
            )

    if rules.get("warn_honorific", True):
        for match in HONORIFIC_PATTERN.finditer(text):
            issues.append(
                Issue("honorific_name", "warn", "이름으로 보이는 호칭", match.group(0),
                      "이름이 들어갔는지 확인하고 '고객님'만 남기세요")
            )

    if rules.get("warn_long_number", True):
        for match in LONG_NUMBER_PATTERN.finditer(text):
            value = match.group(0)
            if len(re.sub(r"\D", "", value)) < 6:
                continue
            if any(value in item for item in allowed):
                continue
            issues.append(
                Issue("long_number", "warn", "긴 숫자", value,
                      "계좌·사업자번호로 보이면 지우세요")
            )
    return _dedupe(issues)


def _dedupe(issues: Iterable[Issue]) -> list[Issue]:
    seen: set[tuple[str, str]] = set()
    unique: list[Issue] = []
    for issue in issues:
        key = (issue.code, issue.match)
        if key in seen:
            continue
        seen.add(key)
        unique.append(issue)
    return unique


def mask(text: str, rules: Mapping[str, Any] | None = None) -> str:
    """가드가 막은 값을 ``***`` 로 가립니다 (초안을 사람이 확인할 때)."""
    rules = dict(DEFAULT_RULES, **(rules or {}))
    masked = text or ""
    patterns: list[re.Pattern[str]] = []
    if rules.get("block_phone", True):
        patterns.append(PHONE_PATTERN)
    if rules.get("block_unit_number", True):
        patterns.append(UNIT_PATTERN)
    for pattern in patterns:
        masked = pattern.sub(MASK, masked)
    for name in rules.get("person_names") or []:
        if len(str(name).strip()) >= 2:
            masked = masked.replace(str(name).strip(), MASK)
    allowed = [str(item) for item in rules.get("allowed_phrases") or [] if str(item).strip()]
    for phrase in rules.get("forbidden_phrases") or []:
        phrase = str(phrase).strip()
        if not phrase or any(phrase in item for item in allowed):
            continue
        masked = re.sub(re.escape(phrase), MASK, masked, flags=re.IGNORECASE)
    return masked


def status_of(issues: Sequence[Issue]) -> str:
    if any(issue.severity == "block" for issue in issues):
        return "blocked"
    if any(issue.severity == "warn" for issue in issues):
        return "warn"
    return "ok"


# ---------------------------------------------------------------- generation


def case_context(conn, case_key: str) -> dict[str, Any]:
    """사례 한 건과 그 현장 이름을 초안 재료로 정리합니다."""
    row = conn.execute("SELECT * FROM cases WHERE case_key = ?", (str(case_key),)).fetchone()
    if row is None:
        raise KeyError(f"사례를 찾을 수 없습니다: {case_key}")
    case = dict(row)
    site = None
    if case.get("site_key"):
        site_row = conn.execute(
            "SELECT * FROM sites WHERE site_key = ?", (case["site_key"],)
        ).fetchone()
        site = dict(site_row) if site_row else None
    data = {}
    if case.get("data"):
        try:
            data = json.loads(case["data"]) or {}
        except (TypeError, ValueError):
            data = {}
    area = str(data.get("area") or data.get("동네") or "").strip()
    return {
        "case_key": case["case_key"],
        "title": case["title"],
        "work_type": case.get("work_type") or "",
        "work_date": case.get("work_date") or "",
        "notes": case.get("notes") or "",
        "photo_count": int(case.get("photo_count") or 0),
        "site_name": (site or {}).get("name") or "",
        "area": area or _area_from_site((site or {}).get("address") or ""),
        "duration": str(data.get("duration") or data.get("기간") or "").strip(),
    }


def _area_from_site(address: str) -> str:
    """주소에서 동네 이름만 (번지·호수는 버립니다)."""
    parts = [part for part in str(address).split() if part]
    if not parts:
        return ""
    for part in reversed(parts):
        if part.endswith(("동", "읍", "면", "가")):
            return part
    return parts[-1][:12]


def generate(
    conn,
    case_key: str,
    *,
    channels: Sequence[str] | None = None,
    rules: Mapping[str, Any] | None = None,
    root: str | Path | None = None,
    include_notes: bool = True,
) -> dict[str, Any]:
    """사례 하나로 채널별 초안을 만들고 가드 결과를 함께 돌려줍니다."""
    context = case_context(conn, case_key)
    rules = dict(rules) if rules is not None else load_rules(root)[0]
    keys = [str(key) for key in (channels or DEFAULT_CHANNELS)]
    unknown = [key for key in keys if key not in CHANNELS]
    if unknown:
        raise ValueError(f"알 수 없는 채널: {', '.join(unknown)} (가능: {', '.join(CHANNELS)})")

    drafts: list[Draft] = []
    for key in keys:
        spec = CHANNELS[key]
        title, body = _compose(spec, context, include_notes=include_notes)
        title, title_trimmed = _fit(title, spec.title_limit)
        body, body_trimmed = _fit(body, spec.body_limit, sentence=True)
        issues = guard(f"{title or ''}\n{body}", rules)
        status = status_of(issues)
        drafts.append(
            Draft(
                channel=key,
                label=spec.label,
                title=mask(title, rules) if title else title,
                body=mask(body, rules),
                title_limit=spec.title_limit,
                body_limit=spec.body_limit,
                status=status,
                trimmed=bool(title_trimmed or body_trimmed),
                issues=issues,
                source_text=body if status != "ok" else "",
            )
        )
    blocked = any(draft.status == "blocked" for draft in drafts)
    return {
        "ok": not blocked,
        "case_key": context["case_key"],
        "case_title": context["title"],
        "safe": not blocked,
        "blocked_count": sum(1 for draft in drafts if draft.status == "blocked"),
        "warn_count": sum(1 for draft in drafts if draft.status == "warn"),
        "drafts": [draft.as_dict() for draft in drafts],
        "issues": [
            {"channel": draft.channel, **issue.as_dict()}
            for draft in drafts
            for issue in draft.issues
        ],
        "generated_at": _now(),
    }


def _now() -> str:
    from woocheol import db

    return db.now_iso()


def _compose(spec: ChannelSpec, context: Mapping[str, Any], *, include_notes: bool) -> tuple[str | None, str]:
    title_text = str(context.get("title") or "시공 사례").strip()
    work = str(context.get("work_type") or "").strip()
    area = str(context.get("area") or "").strip()
    site = str(context.get("site_name") or "").strip()
    date = str(context.get("work_date") or "").strip()
    photos = int(context.get("photo_count") or 0)
    duration = str(context.get("duration") or "").strip()
    notes = str(context.get("notes") or "").strip() if include_notes else ""
    place = area or site
    tags = _tags([work, place, "인테리어", "방수", "배관"][: spec.tags or 0])

    lines: list[str] = []
    if spec.key == "danggeun":
        title = f"{place} {title_text}".strip() if place else title_text
        lines.append(f"{place + ' ' if place else ''}{title_text} 작업을 마쳤습니다.")
        if duration:
            lines.append(f"기간은 {duration} 걸렸습니다.")
        if photos:
            lines.append(f"작업 전·후 사진 {photos}장 올렸습니다.")
        lines.append("견적·일정은 채팅으로 문의해 주세요.")
        if tags:
            lines.append(tags)
        return title, "\n".join(lines)

    if spec.key == "threads":
        lines.append(f"{place + ' ' if place else ''}{title_text} 끝냈습니다.")
        if work:
            lines.append(f"작업은 {work}. {duration or '현장 상황에 맞춰 진행했습니다.'}".strip())
        if photos:
            lines.append(f"사진 {photos}장은 아래에 이어서 올립니다.")
        lines.append("비슷한 증상 있으면 댓글이나 DM 주세요. 동네는 말씀 주시면 됩니다.")
        if tags:
            lines.append(tags)
        return None, "\n".join(lines)

    if spec.key == "kakaomap":
        lines.append(f"{title_text} 시공 후기입니다.")
        if work:
            lines.append(f"{work} 작업이었고 {duration + ' 걸렸습니다.' if duration else '깔끔하게 마무리했습니다.'}")
        if photos:
            lines.append(f"사진 {photos}장 남겼습니다.")
        lines.append("문의는 매장 채팅으로 주세요.")
        return None, "\n".join(lines)

    # naver_blog
    title = f"{place + ' ' if place else ''}{title_text} 시공 후기"
    if date:
        title = f"{title} ({date})"
    lines.append(f"{place or '대전'}에서 {title_text} 작업을 했습니다.")
    lines.append("")
    lines.append("[작업 내용]")
    if work:
        lines.append(f"- 공종: {work}")
    if date:
        lines.append(f"- 작업일: {date}")
    if duration:
        lines.append(f"- 소요 기간: {duration}")
    if photos:
        lines.append(f"- 사진: 시공 전 {max(1, photos // 2)}장 · 시공 후 {max(1, photos - photos // 2)}장")
    if notes:
        lines.append("")
        lines.append("[현장 메모]")
        lines.append(notes)
    lines.append("")
    lines.append("[진행 순서]")
    lines.append("1. 현장 확인과 상태 진단")
    lines.append("2. 자재·일정 안내 후 작업")
    lines.append("3. 마감 확인과 정리")
    lines.append("")
    lines.append("같은 증상으로 고민이면 편하게 문의해 주세요.")
    if tags:
        lines.append("")
        lines.append(tags)
    return title, "\n".join(lines)


def _tags(words: Sequence[str]) -> str:
    unique: list[str] = []
    for word in words:
        word = str(word).strip().replace(" ", "")
        if word and word not in unique:
            unique.append(word)
    return " ".join(f"#{word}" for word in unique)


def _fit(text: str | None, limit: int | None, *, sentence: bool = False) -> tuple[str | None, bool]:
    """제한 글자 수에 맞춰 자릅니다. 문장이면 문장 경계에서 자릅니다."""
    if text is None or limit is None or len(text) <= limit:
        return text, False
    if sentence:
        cut = text[:limit]
        for mark in (".", "!", "?", "\n"):
            index = cut.rfind(mark)
            if index >= int(limit * 0.6):
                return cut[: index + 1].rstrip(), True
    return text[:limit].rstrip(), True


# ---------------------------------------------------------------- files


def save_drafts(result: Mapping[str, Any], out_dir: str | Path) -> Path:
    """초안을 ``data/case_drafts/<case_key>.json`` 으로 저장합니다 (로컬 전용)."""
    folder = Path(out_dir).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{str(result.get('case_key') or 'case')}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
