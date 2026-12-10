"""원싸이클 7단계 — 일 한 건이 한 바퀴를 다 돌고 닫혔는지 봅니다.

운영 방향(``운영방향_원싸이클.md``)의 7단계를 여러 기록에서 모아 현장 하나씩 판정합니다.

===========  ==========  ================================  ============
#            단계        닫힘 기준                          맡는 이
===========  ==========  ================================  ============
1            일감출처    출처(협력사 이름 또는 직접 채널)   대표
2            일정        캘린더·일정에 현장·공정            카톡봇
3            작업·보고   작업 보고 글과 사진               대표
4            내역서      협력사별 내역서에 들어감            클로드
5            수금        돈을 다 받음                       대표
6            사례·홍보   사례 공개 + 채널 게시              클로드
7            후기·AS     후기·AS 확인(직접 고객)            대표
===========  ==========  ================================  ============

자료원(모두 **읽기만** 합니다):

- 카톡봇 폴더 — ``state.json`` · ``docs.json`` · ``codex_todo.json`` · ``작업이력.csv`` ·
  ``수금이력.csv`` · ``일감출처.csv``
- 현장 앱 — ``현장데이터.json`` / ``_현장.json`` (projects · schedule · payLog · asLog · quotes · notes)
- 만물웹 — ``data/leak-case-index.json`` (공개 사례)
- 드라이브 사례 폴더 — ``YYYY-MM-DD_현장_공정/``

이름은 현장 하나로 맞춥니다(``config/site_aliases.json``). 예: ``○○로9번길`` = ``○○동 주택``.

    from woocheol import one_cycle
    board = one_cycle.build_board(conn, sources={"field_app": "현장데이터.json",
                                                 "manmool": "leak-case-index.json"})
    board["open_loops"]   # 막힌 고리 목록
"""

from __future__ import annotations

import csv
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from woocheol import db, settings

STAGES: tuple[tuple[str, str], ...] = (
    ("1_일감출처", "일감출처"),
    ("2_일정", "일정"),
    ("3_작업보고", "작업·보고"),
    ("4_내역서", "내역서"),
    ("5_수금", "수금"),
    ("6_사례홍보", "사례·홍보"),
    ("7_후기AS", "후기·AS"),
)
STAGE_LABELS = dict(STAGES)

#: 단계 → 맡는 이 (열린 고리를 누구에게 보여 줄지)
STAGE_OWNER = {
    "1_일감출처": "대표",
    "2_일정": "카톡봇",
    "3_작업보고": "대표",
    "4_내역서": "클로드",
    "5_수금": "대표",
    "6_사례홍보": "클로드",
    "7_후기AS": "대표",
}

#: 증거 종류 → 단계
EVIDENCE_STAGE = {
    "source": "1_일감출처",
    "schedule": "2_일정",
    "report": "3_작업보고",
    "photo": "3_작업보고",
    "statement": "4_내역서",
    "estimate": "4_내역서",
    "payment": "5_수금",
    "promo": "6_사례홍보",
    "draft": "6_사례홍보",
    "review": "7_후기AS",
    "as": "7_후기AS",
    "project": None,
    "folder": None,
}

#: '출처 모름' 으로 보는 값
UNKNOWN_SOURCES = ("", "-", "?", "모름", "미상", "unknown", "기타", "없음", "직접", "직접문의")

#: 협력사 이름 (config/partners.json 으로 늘릴 수 있습니다)
DEFAULT_PARTNERS = ("누수나라", "더케이", "집담")

SOURCE_KEYS = ("kakaobot", "field_app", "manmool", "case_folders")

DEFAULT_SOURCES: dict[str, Any] = {
    "kakaobot": {"path": "", "enabled": False},
    "field_app": {"path": "", "enabled": False},
    "manmool": {"path": "", "enabled": False},
    "case_folders": {"path": "", "enabled": False},
    "partners": list(DEFAULT_PARTNERS),
    "_note": "PC 경로는 config/sources.local.json 에 적으세요(공개 저장소에 올리지 않음).",
}


@dataclass
class Event:
    """한 자료원에서 나온 한 줄의 기록."""

    site_name: str
    kind: str
    date: str | None = None
    detail: str = ""
    partner: str | None = None
    source: str = ""
    known: bool = True
    data: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "site": self.site_name,
            "kind": self.kind,
            "date": self.date,
            "partner": self.partner,
            "source": self.source,
            "detail": _clip(self.detail, 300),
        }


def _clip(text: Any, limit: int = 300) -> str:
    value = "" if text is None else str(text)
    return value if len(value) <= limit else value[:limit] + "…"


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _date_of(value: Any) -> str | None:
    """여러 날짜 표기에서 ``YYYY-MM-DD`` 만 뽑습니다."""
    text = str(value or "").strip()
    if not text:
        return None
    match = re.search(r"(\d{4})\s*[-./년]?\s*(\d{1,2})\s*[-./월]?\s*(\d{1,2})", text)
    if not match:
        return None
    year, month, day = (int(part) for part in match.groups())
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


# ---------------------------------------------------------------- 이름 맞추기


def load_aliases(
    path: str | os.PathLike[str] | None = None, root: str | os.PathLike[str] | None = None
) -> tuple[dict[str, str], list[str]]:
    """``config/site_aliases.json`` — 별칭 → 현장 이름."""
    warnings: list[str] = []
    if path:
        target = Path(path).expanduser()
        try:
            raw = json.loads(target.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"별칭 파일을 읽지 못했습니다: {target} ({exc})") from None
    else:
        raw, warnings = settings.load_json("site_aliases", {"aliases": {}}, root)
    aliases: dict[str, str] = {}
    data = raw.get("aliases") if isinstance(raw, Mapping) else {}
    if isinstance(data, Mapping):
        for alias, canonical in data.items():
            alias_text, canonical_text = _norm(alias), _norm(canonical)
            if alias_text and canonical_text:
                aliases[alias_text] = canonical_text
    elif isinstance(data, list):
        for item in data:
            if not isinstance(item, Mapping):
                continue
            alias_text = _norm(item.get("alias"))
            canonical_text = _norm(item.get("name") or item.get("canonical"))
            if alias_text and canonical_text:
                aliases[alias_text] = canonical_text
    return aliases, warnings


class AliasMap:
    """별칭을 현장 이름 하나로 맞춥니다 (정확 → 포함 → 그대로)."""

    def __init__(self, aliases: Mapping[str, str] | None = None) -> None:
        self.aliases = {_norm(key): _norm(value) for key, value in (aliases or {}).items()}
        self.canonical = sorted(set(self.aliases.values()) | set(self.aliases), key=len, reverse=True)

    def resolve(self, name: Any) -> str:
        text = _norm(name)
        if not text:
            return ""
        if text in self.aliases:
            return self.aliases[text]
        for alias, canonical in self.aliases.items():
            if alias and (alias in text or text in alias) and len(alias) >= 3:
                return canonical
        return text

    def matches(self, title: str, name: str) -> bool:
        """긴 글(사례 제목) 안에 현장 이름·별칭이 들어 있는지."""
        text = _norm(title)
        if not text or not name:
            return False
        candidates = {name} | {alias for alias, canonical in self.aliases.items() if canonical == name}
        return any(_norm(candidate) and _norm(candidate) in text for candidate in candidates)

    def as_dict(self) -> dict[str, str]:
        return dict(self.aliases)


# ---------------------------------------------------------------- CSV 도우미


CSV_ALIASES: dict[str, tuple[str, ...]] = {
    "date": ("날짜", "일자", "date", "d", "작업일", "등록일", "when"),
    "site": ("현장", "현장명", "현장이름", "site", "project", "place", "곳", "이름"),
    "work": ("작업", "공정", "내용", "work", "공종", "할일"),
    "partner": ("거래처", "협력사", "출처", "partner", "업체", "경로", "source"),
    "amount": ("금액", "amt", "amount", "입금", "돈"),
    "memo": ("메모", "비고", "memo", "note", "note_text"),
    "photo": ("사진", "사진수", "photo", "photos", "첨부"),
    "report": ("보고", "report", "보고글"),
    "method": ("방법", "method", "수단"),
}


def read_csv_rows(path: str | os.PathLike[str]) -> list[dict[str, str]]:
    """CSV 를 읽습니다 (UTF-8·CP949 모두). 첫 줄은 머리글."""
    target = Path(path).expanduser()
    if not target.is_file():
        return []
    for encoding in ("utf-8-sig", "cp949", "utf-8"):
        try:
            with target.open("r", encoding=encoding, newline="") as handle:
                return [dict(row) for row in csv.DictReader(handle)]
        except UnicodeDecodeError:
            continue
        except (OSError, csv.Error):
            return []
    return []


def pick(column_map: Mapping[str, str], key: str) -> str:
    """머리글에서 ``key`` 에 해당하는 실제 열 이름을 찾습니다."""
    for candidate in CSV_ALIASES.get(key, ()):
        for name in column_map:
            if _norm(name).lower() == _norm(candidate).lower():
                return name
    for candidate in CSV_ALIASES.get(key, ()):
        for name in column_map:
            if candidate.lower() in _norm(name).lower():
                return name
    return ""


# ---------------------------------------------------------------- 자료원 읽기


def load_field_app(path: str | os.PathLike[str], *, source: str = "field_app") -> list[Event]:
    """현장 앱 ``현장데이터.json`` / ``_현장.json`` → 기록."""
    target = Path(path).expanduser()
    if target.is_dir():
        for name in ("현장데이터.json", "_현장.json", "현장.json"):
            candidate = target / name
            if candidate.is_file():
                target = candidate
                break
    if not target.is_file():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, Mapping):
        return []

    events: list[Event] = []

    for item in _as_list(data.get("schedule")):
        name = _norm(item.get("project") or item.get("location") or item.get("title"))
        if not name:
            continue
        date = _date_of(item.get("date"))
        events.append(
            Event(name, "schedule", date, _norm(item.get("title")), source=source,
                  data={"time": item.get("time"), "location": item.get("location")})
        )
        report = item.get("report")
        if isinstance(report, Mapping):
            text = " ".join(str(value) for value in report.values() if value)
            if text.strip():
                events.append(Event(name, "report", date, _clip(text), source=source))
        elif str(report or "").strip():
            events.append(Event(name, "report", date, _clip(report), source=source))

    for item in _as_list(data.get("projects")):
        name = _norm(item.get("name"))
        if not name:
            continue
        customer = item.get("customer") if isinstance(item.get("customer"), Mapping) else {}
        events.append(
            Event(
                name, "project", _date_of(item.get("doneAt")),
                " · ".join(str(part) for part in (item.get("phases") or []) if part),
                source=source,
                data={"stage": item.get("stage"), "addr": _norm(customer.get("addr"))},
            )
        )
        for unit in _as_list(item.get("aptUnits")):
            _ = unit  # 동·호수는 판정에 쓰지 않습니다 (공개 금지 값).

    for item in _as_list(data.get("payLog")):
        name = _norm(item.get("project"))
        if not name:
            continue
        date = _date_of(item.get("d"))
        amount = _safe_int(item.get("amt"))
        stmt = _norm(item.get("stmt"))
        partner = _partner_from_text(f"{stmt} {item.get('memo') or ''}")
        events.append(
            Event(name, "payment", date, _clip(item.get("memo") or stmt), partner=partner,
                  source=source, data={"amount": amount, "stmt": stmt})
        )
        if stmt:
            events.append(
                Event(name, "statement", date, stmt, partner=partner, source=source,
                      data={"file": stmt, "amount": amount})
            )

    for item in _as_list(data.get("quotes")):
        name = _norm(item.get("project") or item.get("place") or item.get("title"))
        if not name:
            continue
        date = _date_of(item.get("date"))
        stmt = item.get("stmt") if isinstance(item.get("stmt"), Mapping) else {}
        if stmt or _norm(item.get("no")):
            events.append(
                Event(name, "statement", date, _norm(stmt.get("doc") or item.get("no")),
                      partner=_partner_from_text(str(stmt.get("to") or "")), source=source,
                      data={"file": _norm(stmt.get("file")), "no": _norm(item.get("no"))})
            )

    for item in _as_list(data.get("asLog")):
        name = _norm(item.get("project") or item.get("name"))
        if not name:
            continue
        events.append(Event(name, "as", _date_of(item.get("date") or item.get("d")),
                            _clip(item.get("memo") or item.get("text")), source=source))

    for item in _as_list(data.get("notes")):
        text = str(item.get("text") or "")
        name = _norm(item.get("project"))
        if not name:
            match = re.search(r"·\s*([^·]{2,30}?)\s*·", text)
            name = _norm(match.group(1)) if match else ""
        if not name:
            continue
        partner = _partner_from_text(text)
        if "[누수 접수]" in text or partner:
            events.append(
                Event(name, "source", _date_of(item.get("date") or text),
                      _clip(text, 200), partner=partner, source=source,
                      known=bool(partner) or _source_known(text))
            )
    return events


def _as_list(value: Any) -> list[Any]:
    return [item for item in value if isinstance(item, (Mapping, str))] if isinstance(value, list) else []


def _safe_int(value: Any) -> int | None:
    try:
        return int(float(str(value).replace(",", "").strip()))
    except (TypeError, ValueError):
        return None


def _partner_from_text(text: str, partners: Sequence[str] = DEFAULT_PARTNERS) -> str | None:
    for partner in partners:
        if partner and partner in str(text or ""):
            return partner
    return None


def _source_known(text: str, partners: Sequence[str] = DEFAULT_PARTNERS) -> bool:
    value = _norm(text)
    if not value:
        return False
    if _partner_from_text(value, partners):
        return True
    return any(word in value for word in ("당근", "소개", "블로그", "카카오", "문의", "직접", "만물웹"))


def load_kakaobot(folder: str | os.PathLike[str], *, partners: Sequence[str] = DEFAULT_PARTNERS) -> list[Event]:
    """카톡봇 폴더 — 작업·수금·출처 기록과 코덱스 할 일."""
    root = Path(folder).expanduser()
    if not root.is_dir():
        return []
    events: list[Event] = []

    state = _read_json(root / "state.json")
    for key in ("sites", "rooms", "watch", "watchers", "projects", "현장"):
        for item in _as_list(state.get(key) if isinstance(state, Mapping) else None):
            name = _norm(item.get("name") if isinstance(item, Mapping) else item)
            if name:
                events.append(Event(name, "source", None, f"감시 방: {name}", source="kakaobot",
                                    known=False))

    docs = _read_json(root / "docs.json")
    if isinstance(docs, Mapping):
        for name in docs:
            if _norm(name):
                events.append(Event(name, "source", None, "카톡 문서 기록", source="kakaobot", known=False))

    for row in read_csv_rows(root / "일감출처.csv"):
        columns = {name: name for name in row}
        site = _norm(row.get(pick(columns, "site"), ""))
        if not site:
            continue
        raw_source = _norm(row.get(pick(columns, "partner"), ""))
        events.append(
            Event(site, "source", _date_of(row.get(pick(columns, "date"), "")),
                  raw_source, partner=_partner_from_text(raw_source, partners),
                  source="kakaobot", known=raw_source.lower() not in UNKNOWN_SOURCES)
        )

    for row in read_csv_rows(root / "작업이력.csv"):
        columns = {name: name for name in row}
        site = _norm(row.get(pick(columns, "site"), ""))
        if not site:
            continue
        date = _date_of(row.get(pick(columns, "date"), ""))
        work = _norm(row.get(pick(columns, "work"), ""))
        photos = _norm(row.get(pick(columns, "photo"), ""))
        report = _norm(row.get(pick(columns, "report"), ""))
        events.append(Event(site, "schedule", date, work, source="kakaobot"))
        if photos or report or work:
            events.append(
                Event(site, "report", date, _clip(f"{work} 사진 {photos}" if photos else work),
                      source="kakaobot", data={"photos": photos})
            )
        partner = _partner_from_text(str(row.get(pick(columns, "partner"), "")), partners)
        if partner:
            events.append(Event(site, "source", date, partner, partner=partner, source="kakaobot"))

    for row in read_csv_rows(root / "수금이력.csv"):
        columns = {name: name for name in row}
        site = _norm(row.get(pick(columns, "site"), ""))
        if not site:
            continue
        stmt = _norm(row.get(pick(columns, "memo"), ""))
        events.append(
            Event(site, "payment", _date_of(row.get(pick(columns, "date"), "")),
                  _clip(stmt), partner=_partner_from_text(stmt, partners), source="kakaobot",
                  data={"amount": _safe_int(row.get(pick(columns, "amount"), ""))})
        )

    todo = _read_json(root / "codex_todo.json")
    for item in _as_list(todo.get("items") if isinstance(todo, Mapping) else None):
        if str(item.get("status")) != "done":
            continue
        text = str(item.get("text") or "")
        match = re.search(r"—\s*([^·—]{2,40})", text)
        site = _norm(match.group(1)) if match else ""
        if site:
            events.append(
                Event(site, "promo", _date_of(item.get("doneAt") or item.get("at")),
                      _clip(text, 160), source="kakaobot", data={"channel": "naver"})
            )
    return events


def _read_json(path: Path) -> Any:
    try:
        if not path.is_file():
            return {}
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def load_manmool(path: str | os.PathLike[str], *, published_only: bool = True) -> list[Event]:
    """만물웹 ``leak-case-index.json`` → 공개 사례 기록. 현장 이름은 제목에서 찾습니다."""
    target = Path(path).expanduser()
    if target.is_dir():
        for name in ("leak-case-index.json", "data/leak-case-index.json"):
            candidate = target / name
            if candidate.is_file():
                target = candidate
                break
    data = _read_json(target)
    cases = data.get("cases") if isinstance(data, Mapping) else None
    events: list[Event] = []
    for item in _as_list(cases):
        if published_only and not item.get("published", False):
            continue
        title = _norm(item.get("title"))
        events.append(
            Event(title, "promo", _date_of(item.get("slug")), title, source="manmool",
                  data={"slug": item.get("slug"), "title": title, "published": bool(item.get("published"))})
        )
    return events


CASE_FOLDER_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[_ ](.+?)(?:[_ ](.+))?$")
PHOTO_SUFFIXES = (".jpg", ".jpeg", ".png", ".heic", ".webp")
ESTIMATE_SUFFIXES = (".xlsx", ".xls", ".csv", ".pdf")


def load_case_folders(folder: str | os.PathLike[str]) -> list[Event]:
    """드라이브 사례 폴더 ``YYYY-MM-DD_현장_공정`` → 작업·사진·내역서 기록."""
    root = Path(folder).expanduser()
    if not root.is_dir():
        return []
    events: list[Event] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        match = CASE_FOLDER_RE.match(entry.name)
        if not match:
            continue
        date, site, work = match.groups()
        site_name = _norm(site.replace("_", " "))
        if not site_name:
            continue
        events.append(
            Event(site_name, "folder", date, _norm(work or ""), source="case_folders",
                  data={"folder": entry.name})
        )
        photos = 0
        estimate = ""
        for path in entry.rglob("*"):
            if not path.is_file():
                continue
            suffix = path.suffix.lower()
            if suffix in PHOTO_SUFFIXES:
                photos += 1
            elif suffix in ESTIMATE_SUFFIXES and not estimate:
                estimate = path.name
        if photos:
            events.append(
                Event(site_name, "photo", date, f"사진 {photos}장", source="case_folders",
                      data={"photos": photos, "folder": entry.name})
            )
        if estimate:
            events.append(
                Event(site_name, "estimate", date, estimate, source="case_folders",
                      data={"file": estimate, "folder": entry.name})
            )
    return events


# ---------------------------------------------------------------- 합치기·판정


def unify(events: Iterable[Event], aliases: AliasMap | None = None) -> dict[str, dict[str, Any]]:
    """자료원이 달라도 같은 현장이면 한 칸으로 모읍니다."""
    alias_map = aliases or AliasMap()
    sites: dict[str, dict[str, Any]] = {}
    for event in events:
        canonical = alias_map.resolve(event.site_name)
        if not canonical:
            continue
        # 사례 제목처럼 긴 글은 현장 이름이 들어 있으면 그 현장 기록으로 붙입니다.
        target = canonical
        if event.kind == "promo" and canonical not in sites:
            for name in sites:
                if alias_map.matches(canonical, name):
                    target = name
                    break
        slot = sites.setdefault(
            target,
            {"name": target, "aliases": [], "sources": [], "evidence": [], "work_date": None,
             "partner": None, "folder": None},
        )
        if _norm(event.site_name) != target and _norm(event.site_name):
            alias = _norm(event.site_name)
            if event.kind != "promo" and alias not in slot["aliases"]:
                slot["aliases"].append(alias)
        if event.source and event.source not in slot["sources"]:
            slot["sources"].append(event.source)
        slot["evidence"].append(event)
        if event.date and (slot["work_date"] is None or event.date > slot["work_date"]):
            if event.kind in ("schedule", "folder", "report", "payment", "statement", "estimate"):
                slot["work_date"] = event.date
        if event.partner and not slot["partner"]:
            slot["partner"] = event.partner
        if event.kind == "folder" and event.data.get("folder"):
            slot["folder"] = event.data["folder"]
    for slot in sites.values():
        slot["evidence"].sort(key=lambda item: (item.date or "", item.kind))
    _merge_promo_sites(sites, alias_map)
    return sites


def _merge_promo_sites(sites: dict[str, dict[str, Any]], alias_map: AliasMap) -> None:
    """사례 제목만으로 만들어진 칸을, 그 이름이 들어 있는 현장 칸으로 합칩니다."""
    for key in [name for name in sites if name]:
        slot = sites.get(key)
        if slot is None:
            continue
        kinds = {event.kind for event in slot["evidence"]}
        if kinds - {"promo", "draft"}:
            continue
        candidates = [
            name for name in sites
            if name != key and len(name) >= 3 and alias_map.matches(key, name)
        ]
        if not candidates:
            continue
        target = max(candidates, key=len)
        holder = sites[target]
        for event in slot["evidence"]:
            event.site_name = target
            holder["evidence"].append(event)
            if event.source and event.source not in holder["sources"]:
                holder["sources"].append(event.source)
        holder["evidence"].sort(key=lambda item: (item.date or "", item.kind))
        sites.pop(key, None)


def compute_stages(site: Mapping[str, Any], *, partners: Sequence[str] = DEFAULT_PARTNERS) -> dict[str, Any]:
    """현장 하나의 7단계 닫힘 여부와 근거·이유."""
    evidence: list[Event] = list(site.get("evidence") or [])
    partner = site.get("partner")
    has_photo = any(event.kind in ("photo", "report") for event in evidence)
    unknown_source = any(
        event.kind == "source" and not event.partner and not event.known for event in evidence
    )
    source_known = any(
        event.kind in ("source", "statement", "payment") and (event.partner or (event.kind == "source" and event.known))
        for event in evidence
    )
    paid = any(event.kind == "payment" for event in evidence)
    statement = any(event.kind in ("statement", "estimate") for event in evidence)
    scheduled = any(event.kind == "schedule" for event in evidence)
    reported = any(event.kind in ("report", "photo") for event in evidence)
    promo = any(event.kind in ("promo", "draft") for event in evidence)
    reviewed = any(event.kind in ("review", "as") for event in evidence)

    def block(closed: bool, reason: str, items: list[Event]) -> dict[str, Any]:
        return {
            "closed": bool(closed),
            "reason": reason,
            "evidence": [item.as_dict() for item in items][-4:],
        }

    stages: dict[str, Any] = {}
    stages["1_일감출처"] = block(
        source_known,
        "출처 확인" if source_known else ("출처 모름" if unknown_source else "출처 기록 없음"),
        [event for event in evidence if event.kind == "source"],
    )
    stages["2_일정"] = block(
        scheduled or bool(site.get("folder")),
        "일정·폴더 있음" if (scheduled or site.get("folder")) else "일정 기록 없음",
        [event for event in evidence if event.kind == "schedule"],
    )
    stages["3_작업보고"] = block(
        reported, "보고·사진 있음" if reported else "보고·사진 없음",
        [event for event in evidence if event.kind in ("report", "photo")],
    )
    stages["4_내역서"] = block(
        statement,
        "내역서·견적 있음" if statement else "내역서 없음",
        [event for event in evidence if event.kind in ("statement", "estimate")],
    )
    stages["5_수금"] = block(
        paid,
        "입금 확인" if paid else ("내역서는 있는데 입금 기록 없음" if statement else "내역서·수금 기록 없음"),
        [event for event in evidence if event.kind == "payment"],
    )
    stages["6_사례홍보"] = block(
        promo,
        "사례·게시 있음" if promo else ("사진 없음" if not has_photo else "사례 초안 전"),
        [event for event in evidence if event.kind in ("promo", "draft")],
    )
    if reviewed:
        stages["7_후기AS"] = block(True, "후기·AS 기록 있음",
                                   [event for event in evidence if event.kind in ("review", "as")])
    elif partner:
        stages["7_후기AS"] = block(True, f"협력사({partner}) 일 — 후기는 협력사를 거칩니다", [])
    else:
        stages["7_후기AS"] = block(False, "직접 고객 후기·AS 확인 전", [])

    open_stages = [key for key, _ in STAGES if not stages[key]["closed"]]
    blocked = [
        {
            "stage": key,
            "label": STAGE_LABELS[key],
            "reason": stages[key]["reason"],
            "owner": STAGE_OWNER[key],
        }
        for key in open_stages
    ]
    return {
        "stages": stages,
        "open_stages": open_stages,
        "blocked": blocked,
        "closed_count": len(STAGES) - len(open_stages),
        "complete": not open_stages,
    }


def build_site(site: Mapping[str, Any], *, partners: Sequence[str] = DEFAULT_PARTNERS) -> dict[str, Any]:
    judged = compute_stages(site, partners=partners)
    return {
        "site_key": site["name"],
        "name": site["name"],
        "aliases": list(site.get("aliases") or []),
        "sources": list(site.get("sources") or []),
        "work_date": site.get("work_date"),
        "partner": site.get("partner"),
        "folder": site.get("folder"),
        "evidence": [event.as_dict() for event in site.get("evidence") or []],
        "_events": list(site.get("evidence") or []),
        **judged,
    }


def load_events(
    sources: Mapping[str, Any] | None = None,
    *,
    root: str | os.PathLike[str] | None = None,
) -> tuple[list[Event], dict[str, Any], list[str]]:
    """설정에 적힌 자료원을 모두 읽어 기록을 모읍니다 (없는 폴더는 조용히 건너뜁니다)."""
    config = dict(DEFAULT_SOURCES)
    warnings: list[str] = []
    if sources is None:
        raw, warnings = settings.load_json("sources", DEFAULT_SOURCES, root)
        if isinstance(raw, Mapping):
            config.update(raw)
    elif isinstance(sources, Mapping):
        config.update(sources)

    partners = [str(item) for item in (config.get("partners") or DEFAULT_PARTNERS)]
    base = Path(root) if root else Path.cwd()
    events: list[Event] = []

    def entry_path(key: str) -> Path | None:
        raw = config.get(key)
        value = raw.get("path") if isinstance(raw, Mapping) else raw
        text = _norm(value)
        if not text:
            return None
        path = Path(text).expanduser()
        if not path.is_absolute():
            path = base / path
        enabled = raw.get("enabled", True) if isinstance(raw, Mapping) else True
        if not enabled:
            return None
        return path

    kakaobot = entry_path("kakaobot")
    if kakaobot is not None:
        if kakaobot.is_dir():
            events.extend(load_kakaobot(kakaobot, partners=partners))
        else:
            warnings.append(f"카톡봇 폴더가 없습니다: {kakaobot}")
    field_app = entry_path("field_app")
    if field_app is not None:
        if field_app.exists():
            events.extend(load_field_app(field_app))
        else:
            warnings.append(f"현장 자료가 없습니다: {field_app}")
    manmool = entry_path("manmool")
    if manmool is not None:
        if manmool.exists():
            events.extend(load_manmool(manmool))
        else:
            warnings.append(f"만물웹 사례 목록이 없습니다: {manmool}")
    folders = entry_path("case_folders")
    if folders is not None:
        if folders.is_dir():
            events.extend(load_case_folders(folders))
        else:
            warnings.append(f"사례 폴더가 없습니다: {folders}")
    return events, {"partners": partners, "config": config}, warnings


def build_board(
    conn,
    *,
    sources: Mapping[str, Any] | None = None,
    aliases: Mapping[str, str] | None = None,
    root: str | os.PathLike[str] | None = None,
    publish_rows: Sequence[Mapping[str, Any]] | None = None,
    store: bool = True,
) -> dict[str, Any]:
    """모든 자료원 → 7단계 판정 → DB 저장 → 대시보드용 요약."""
    events, meta, warnings = load_events(sources, root=root)
    alias_map = AliasMap(aliases if aliases is not None else load_aliases(root=root)[0])
    unify_map = unify(events, alias_map)
    sites = [build_site(site, partners=meta["partners"]) for site in unify_map.values()]
    sites.sort(key=lambda item: (item.get("work_date") or "", item["name"]), reverse=True)

    if store:
        for site in sites:
            db.upsert_one_cycle_site(
                conn,
                site_key=site["site_key"],
                name=site["name"],
                aliases=site["aliases"],
                sources=site["sources"],
                stages=site["stages"],
                open_stages=site["open_stages"],
                blocked=site["blocked"],
                work_date=site.get("work_date"),
                partner=site.get("partner"),
            )
        db.prune_one_cycle_sites(conn, [site["site_key"] for site in sites])

    matrix = channel_matrix(sites, publish_rows if publish_rows is not None else db.list_publish(conn, limit=500))
    for site in sites:
        site.pop("_events", None)
    summary = {
        "sites": sites,
        "count": len(sites),
        "by_stage": stage_totals(sites),
        "open_loops": open_loops(sites),
        "unknown_sources": [site["name"] for site in sites if "1_일감출처" in site["open_stages"]],
        "missing_statements": [site["name"] for site in sites if "4_내역서" in site["open_stages"]],
        "unpaid": [site["name"] for site in sites if "5_수금" in site["open_stages"]],
        "channel_gap": matrix,
        "warnings": warnings,
        "stored": bool(store),
        "at": db.now_iso(),
    }
    return summary


def stage_totals(sites: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    totals: dict[str, dict[str, Any]] = {}
    for key, label in STAGES:
        closed = sum(1 for site in sites if (site.get("stages") or {}).get(key, {}).get("closed"))
        totals[key] = {
            "label": label,
            "closed": closed,
            "open": len(sites) - closed,
            "owner": STAGE_OWNER[key],
        }
    return totals


def open_loops(sites: Sequence[Mapping[str, Any]], *, limit: int = 200) -> list[dict[str, Any]]:
    """막힌 고리 — 단계 → 현장 목록과 이유."""
    loops: dict[str, dict[str, Any]] = {}
    for site in sites:
        for item in site.get("blocked") or []:
            bucket = loops.setdefault(
                item["stage"],
                {"stage": item["stage"], "label": item["label"], "owner": item["owner"], "sites": []},
            )
            bucket["sites"].append({"name": site["name"], "reason": item["reason"],
                                    "work_date": site.get("work_date")})
    ordered = [loops[key] for key, _ in STAGES if key in loops]
    for bucket in ordered:
        bucket["count"] = len(bucket["sites"])
        bucket["sites"] = bucket["sites"][:limit]
    return ordered


CHANNELS = ("manmool", "naver_blog", "danggeun", "kakaomap", "meta", "threads")


def channel_matrix(
    sites: Sequence[Mapping[str, Any]], publish_rows: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """현장 × 채널 — 어디에 올렸고 어디가 비었는지."""
    posted: dict[str, set[str]] = {}
    for row in publish_rows:
        channel = str(row.get("channel") or "")
        if channel not in CHANNELS or str(row.get("status")) not in ("posted", "staged"):
            continue
        key = str(row.get("case_key") or row.get("title") or "")
        for site in sites:
            if key and (key == site["name"] or key in str(site.get("aliases") or []) or key in str(row.get("title") or "")):
                posted.setdefault(site["name"], set()).add(channel)
    matrix = []
    for site in sites:
        evidence_channels: set[str] = set()
        for event in site.get("_events") or []:
            channel = getattr(event, "data", {}).get("channel") if isinstance(getattr(event, "data", None), Mapping) else None
            if channel:
                evidence_channels.add(str(channel))
        if "6_사례홍보" in (site.get("stages") or {}) and site["stages"]["6_사례홍보"]["closed"]:
            evidence_channels.add("manmool")
        cells = {}
        for channel in CHANNELS:
            cells[channel] = channel in (posted.get(site["name"]) or set()) or channel in evidence_channels
        matrix.append(
            {
                "site_key": site["site_key"],
                "name": site["name"],
                "cells": cells,
                "gap": [channel for channel in CHANNELS if not cells[channel]],
            }
        )
    return matrix


def summary_from_db(conn, *, only_open: bool = False) -> dict[str, Any]:
    """저장된 판정을 그대로 읽어 요약합니다 (다시 계산하지 않음)."""
    rows = db.list_one_cycle_sites(conn, only_open=only_open)
    sites = []
    for row in rows:
        sites.append(
            {
                "site_key": row["site_key"],
                "name": row["name"],
                "aliases": row.get("aliases") or [],
                "sources": row.get("sources") or [],
                "work_date": row.get("work_date"),
                "partner": row.get("partner"),
                "stages": row.get("stages") or {},
                "open_stages": row.get("open_stages") or [],
                "blocked": row.get("blocked") or [],
            }
        )
    return {
        "sites": sites,
        "count": len(sites),
        "by_stage": stage_totals(sites),
        "open_loops": open_loops(sites),
        "unknown_sources": [site["name"] for site in sites if "1_일감출처" in site["open_stages"]],
        "missing_statements": [site["name"] for site in sites if "4_내역서" in site["open_stages"]],
        "unpaid": [site["name"] for site in sites if "5_수금" in site["open_stages"]],
        "at": db.now_iso(),
    }


def refresh_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 원싸이클 판정을 다시 계산하고 ``data/one_cycle.json`` 에 남깁니다."""
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        board = build_board(
            conn,
            sources=params.get("sources") if isinstance(params.get("sources"), Mapping) else None,
            root=given.get("workdir"),
        )
    finally:
        conn.close()
    out = Path(str(params.get("out") or "data/one_cycle.json"))
    if not out.is_absolute():
        out = Path(str(given.get("workdir") or ".")) / out
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(board, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    except OSError:
        pass
    return {
        "ok": True,
        "sites": board["count"],
        "open_loops": sum(bucket["count"] for bucket in board["open_loops"]),
        "unknown_sources": len(board["unknown_sources"]),
        "missing_statements": len(board["missing_statements"]),
        "unpaid": len(board["unpaid"]),
        "report": str(out),
    }
