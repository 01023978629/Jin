"""공사내역서 · 견적서 읽기 — .xlsx · .csv · .json 을 표준 라이브러리만으로.

현장에서 쓰는 견적서·공사내역서에서 **현장명 · 날짜 · 품목(공종·규격·수량·단가·금액)
· 합계**를 읽어 ``sites`` · ``cases`` 에 넣습니다.

- ``.xlsx``: ``zipfile`` + ``xml.etree.ElementTree`` 로 셀을 직접 읽습니다
  (openpyxl 같은 외부 패키지 없음). 공유 문자열·인라인 문자열·숫자·엑셀 날짜 서식
  (``numFmtId`` 14~22, 45~47, 사용자 서식)을 처리합니다.
- ``.csv`` / ``.tsv``: 구분자를 스스로 고르고, ``utf-8-sig`` → ``cp949`` 순서로
  해독합니다 (Windows 한글 엑셀이 저장한 CSV 대응).
- ``.json``: ``items``/``line_items``/``lines`` 배열과 ``site_name``/``현장명`` 같은
  이름을 받아들입니다.

읽은 결과는 바로 쓰지 않습니다. ``import_estimate()`` 가 키를 만들어
``upsert_site`` · ``upsert_case`` 로 **추가·갱신만** 합니다 (지우지 않음).
``dry_run`` 이면 무엇이 만들어질지만 돌려줍니다.

개인정보: 파일 이름과 금액·품목만 저장하고, 원본 절대 경로·고객 연락처는 DB 에
남기지 않습니다. ``runs`` kind=``estimate`` 에 한 줄 남깁니다.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from woocheol import db

EXTENSIONS = (".xlsx", ".xlsm", ".csv", ".tsv", ".txt", ".json")
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_ROWS = 5_000
MAX_ITEMS = 500
MAX_COLUMNS = 200

SITE_LABELS = ("현장명", "현장이름", "현장 이름", "공사명", "현장", "고객명", "발주처", "수신처", "상호")
SITE_LABELS_PRIMARY = SITE_LABELS[:5]
SITE_LABELS_FALLBACK = SITE_LABELS[5:]
DATE_LABELS = ("작성일", "견적일", "공사일", "작업일", "거래일", "발행일", "날짜", "일자")
TYPE_LABELS = ("공종", "공사종류", "작업종류", "시공내역", "공사내용")
ADDRESS_LABELS = ("주소", "현장주소", "공사장소", "장소")

NAME_KEYS = ("품명", "항목", "공종", "내역", "명칭", "품목", "작업내용", "공사내역", "item", "name")
SPEC_KEYS = ("규격", "spec", "사양")
UNIT_KEYS = ("단위", "unit")
QTY_KEYS = ("수량", "qty", "quantity", "량")
PRICE_KEYS = ("단가", "unit price", "unit_price", "판매단가")
AMOUNT_KEYS = ("금액", "amount", "합계금액", "금 액")

TOTAL_WORDS = ("합계", "총액", "총공사비", "총금액", "합계금액", "총견적", "total")
SUBTOTAL_WORDS = ("소계", "공급가액", "공급가", "subtotal")
VAT_WORDS = ("부가세", "vat", "세액", "tax")

TITLE_SUFFIXES = ("공사내역서", "공사내역", "견적서", "내역서", "작업내역서", "거래명세서", "명세서")
ALL_LABEL_WORDS = frozenset(
    re.sub(r"\s+", "", label)
    for label in (
        *SITE_LABELS,
        *DATE_LABELS,
        *TYPE_LABELS,
        *ADDRESS_LABELS,
        *NAME_KEYS,
        *SPEC_KEYS,
        *UNIT_KEYS,
        *QTY_KEYS,
        *PRICE_KEYS,
        *AMOUNT_KEYS,
    )
)

_DATE_PATTERNS = (
    re.compile(r"(?P<y>20\d{2})\s*[-./년]\s*(?P<m>\d{1,2})\s*[-./월]\s*(?P<d>\d{1,2})\s*일?"),
    re.compile(r"(?<!\d)(?P<m>\d{1,2})\s*[-./월]\s*(?P<d>\d{1,2})\s*일?(?!\d)"),
)
_NUMBER_CLEAN = re.compile(r"[,\s₩원]")
_CELL_REF = re.compile(r"^([A-Z]+)(\d+)$")
_DATE_FORMAT_HINT = re.compile(r"[ymd]", re.IGNORECASE)


class EstimateError(ValueError):
    """파일 구조를 읽을 수 없을 때."""


# ---------------------------------------------------------------- 자료형


@dataclass
class LineItem:
    name: str
    spec: str = ""
    unit: str = ""
    qty: float | None = None
    unit_price: float | None = None
    amount: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "spec": self.spec,
            "unit": self.unit,
            "qty": _num(self.qty),
            "unit_price": _num(self.unit_price),
            "amount": _num(self.amount),
        }


@dataclass
class Estimate:
    source: str
    site_name: str | None = None
    address: str | None = None
    date: str | None = None
    work_type: str | None = None
    items: list[LineItem] = field(default_factory=list)
    subtotal: float | None = None
    vat: float | None = None
    total: float | None = None
    sheet: str | None = None
    rows_scanned: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def items_total(self) -> float | None:
        amounts = [item.amount for item in self.items if item.amount is not None]
        if not amounts:
            return None
        return float(sum(amounts))

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "site_name": self.site_name,
            "address": self.address,
            "date": self.date,
            "work_type": self.work_type,
            "items": [item.as_dict() for item in self.items],
            "item_count": len(self.items),
            "items_total": _num(self.items_total),
            "subtotal": _num(self.subtotal),
            "vat": _num(self.vat),
            "total": _num(self.total),
            "sheet": self.sheet,
            "rows_scanned": self.rows_scanned,
            "warnings": list(self.warnings),
        }


def _num(value: float | None) -> int | float | None:
    if value is None:
        return None
    if float(value).is_integer():
        return int(value)
    return round(float(value), 4)


# ---------------------------------------------------------------- 값 읽기


def parse_number(value: Any) -> float | None:
    """'1,200,000원' · '₩ 35000' · 12.5 → 숫자. 숫자가 아니면 ``None``."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = _NUMBER_CLEAN.sub("", text.strip("()"))
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return -number if negative else number


def parse_date(value: Any, *, today: date | None = None) -> str | None:
    """'2026-12-05' · '2026.12.05' · '2026년 12월 5일' → 'YYYY-MM-DD'."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    for pattern in _DATE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        groups = match.groupdict()
        year = int(groups.get("y") or (today or date.today()).year)
        month = int(groups["m"])
        day = int(groups["d"])
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            return None
    return None


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _label_kind(text: Any) -> str | None:
    token = re.sub(r"\s+", "", _clean(text)).lower()
    if not token:
        return None
    if any(word.lower() in token for word in VAT_WORDS):
        return "vat"
    if any(word.lower() in token for word in SUBTOTAL_WORDS):
        return "subtotal"
    if any(word.lower() in token for word in TOTAL_WORDS):
        return "total"
    return None


def _header_score(row: Sequence[str]) -> dict[str, int]:
    columns: dict[str, int] = {}
    for index, cell in enumerate(row):
        token = re.sub(r"\s+", "", _clean(cell)).lower()
        if not token:
            continue
        if "name" not in columns and any(key.lower() in token for key in NAME_KEYS):
            columns["name"] = index
        if "spec" not in columns and any(key.lower() in token for key in SPEC_KEYS):
            columns["spec"] = index
        if "unit" not in columns and any(key.lower() in token for key in UNIT_KEYS):
            columns["unit"] = index
        if "qty" not in columns and any(key.lower() in token for key in QTY_KEYS):
            columns["qty"] = index
        if "price" not in columns and any(key.lower() in token for key in PRICE_KEYS):
            columns["price"] = index
        if "amount" not in columns and any(key.lower() in token for key in AMOUNT_KEYS):
            columns["amount"] = index
    return columns


def _find_header(rows: Sequence[Sequence[str]]) -> tuple[int | None, dict[str, int]]:
    """품명·수량·단가·금액이 함께 있는 머리글 줄을 찾습니다."""
    best_index: int | None = None
    best_columns: dict[str, int] = {}
    best_score = 0
    for index, row in enumerate(rows):
        columns = _header_score(row)
        if "name" not in columns or not ({"amount", "price"} & set(columns)):
            continue
        score = len(columns)
        if score > best_score:
            best_index, best_columns, best_score = index, columns, score
    return best_index, best_columns


def _is_label_word(text: Any) -> bool:
    """값이 아니라 머리글 이름 자체인지 (예: '현장 주소' 의 '주소')."""
    return re.sub(r"\s+", "", _clean(text)) in ALL_LABEL_WORDS


def _find_label_value(
    rows: Sequence[Sequence[str]], labels: Sequence[str], limit: int = 30, *, look_below: bool = True
) -> tuple[str, int, int] | None:
    ordered = sorted(labels, key=len, reverse=True)
    for row_index, row in enumerate(rows[:limit]):
        for column, cell in enumerate(row):
            text = _clean(cell)
            if not text:
                continue
            for label in ordered:
                if text == label or text == label + ":" or text == label + "：":
                    rest = ""
                elif text.startswith(label) and len(text) > len(label) and text[len(label)] in ":： ":
                    rest = text[len(label) :].lstrip(":： ").strip()
                else:
                    continue
                if rest and not _is_label_word(rest) and _label_kind(rest) is None:
                    return rest, row_index, column
                for candidate in row[column + 1 :]:
                    value = _clean(candidate)
                    if value and _label_kind(value) is None and not _is_label_word(value):
                        return value, row_index, column
                if not look_below:
                    continue
                for below in rows[row_index + 1 : row_index + 3]:
                    if column < len(below):
                        value = _clean(below[column])
                        if value and not _is_label_word(value):
                            return value, row_index, column
    return None


def _first_number_in(row: Sequence[str], preferred: int | None = None) -> float | None:
    if preferred is not None and 0 <= preferred < len(row):
        value = parse_number(row[preferred])
        if value is not None:
            return value
    for cell in reversed(list(row)):
        value = parse_number(cell)
        if value is not None:
            return value
    return None


# ---------------------------------------------------------------- 추출


def extract(rows: Sequence[Sequence[str]], *, source: str, sheet: str | None = None) -> Estimate:
    """행 목록에서 현장명·날짜·품목·합계를 뽑습니다 (xlsx·csv 공용)."""
    estimate = Estimate(source=source, sheet=sheet)
    text_rows = [[_clean(cell) for cell in row] for row in rows[:MAX_ROWS]]
    estimate.rows_scanned = len(text_rows)
    if not text_rows:
        estimate.warnings.append("빈 파일입니다")
        return estimate

    found = _find_label_value(text_rows, SITE_LABELS_PRIMARY)
    if found is None:
        found = _find_label_value(text_rows, SITE_LABELS_FALLBACK)
    if found:
        estimate.site_name = found[0][:120]
    found_address = _find_label_value(text_rows, ADDRESS_LABELS)
    if found_address:
        estimate.address = found_address[0][:200]
    found_type = _find_label_value(text_rows, TYPE_LABELS, limit=15, look_below=False)
    if found_type and found_type[0] not in SITE_LABELS:
        estimate.work_type = found_type[0][:40]

    found_date = _find_label_value(text_rows, DATE_LABELS)
    if found_date:
        estimate.date = parse_date(found_date[0])
        if estimate.date is None:
            estimate.warnings.append(f"날짜를 해석하지 못했습니다: {found_date[0][:40]}")
    if estimate.date is None:
        for row in text_rows[:15]:
            for cell in row:
                value = parse_date(cell)
                if value:
                    estimate.date = value
                    estimate.warnings.append("날짜 줄이 없어 본문에서 첫 날짜를 썼습니다")
                    break
            if estimate.date:
                break

    if estimate.site_name is None:
        for row in text_rows[:6]:
            for cell in row:
                title = _strip_title(cell)
                if len(title) >= 4 and _label_kind(title) is None:
                    estimate.site_name = title[:120]
                    estimate.warnings.append("현장명 줄이 없어 제목에서 읽었습니다")
                    break
            if estimate.site_name:
                break

    header_index, columns = _find_header(text_rows[:40])
    totals: dict[str, float] = {}
    if header_index is not None:
        first_total_row = None
        empty_run = 0
        amount_sum = 0.0
        counted = 0
        for row_index in range(header_index + 1, len(text_rows)):
            row = text_rows[row_index]
            if not any(row):
                empty_run += 1
                if empty_run >= 2 and first_total_row is None:
                    break
                continue
            empty_run = 0
            name_cell = row[columns["name"]] if columns.get("name") is not None and columns["name"] < len(row) else ""
            label_cell = name_cell or (row[0] if row else "")
            kind = _label_kind(label_cell)
            if kind:
                if first_total_row is None:
                    first_total_row = row_index
                value = _first_number_in(row, columns.get("amount"))
                if value is not None and kind not in totals:
                    totals[kind] = value
                continue
            if first_total_row is not None:
                continue  # 합계 줄 뒤의 서명·메모는 품목이 아닙니다
            name = _clean(name_cell)
            if not name:
                name = next((cell for cell in row if cell and parse_number(cell) is None), "")
            if not name:
                continue
            qty = _cell_number(row, columns.get("qty"))
            price = _cell_number(row, columns.get("price"))
            amount = _cell_number(row, columns.get("amount"))
            if amount is None and qty is not None and price is not None:
                amount = qty * price
            if qty is None and amount is None and price is None:
                continue
            estimate.items.append(
                LineItem(
                    name=name[:120],
                    spec=_cell(row, columns.get("spec")),
                    unit=_cell(row, columns.get("unit")),
                    qty=qty,
                    unit_price=price,
                    amount=amount,
                )
            )
            if amount is not None:
                amount_sum += amount
                counted += 1
            if len(estimate.items) >= MAX_ITEMS:
                estimate.warnings.append(f"품목이 {MAX_ITEMS}개를 넘어 앞부분만 읽었습니다")
                break

        estimate.subtotal = totals.get("subtotal")
        estimate.vat = totals.get("vat")
        estimate.total = totals.get("total")
        if estimate.total is None and estimate.subtotal is not None and estimate.vat is not None:
            estimate.total = estimate.subtotal + estimate.vat
        if estimate.total is None and counted:
            estimate.total = amount_sum
            estimate.warnings.append("합계 줄이 없어 품목 금액을 더했습니다")
        footprint = estimate.subtotal if estimate.subtotal is not None else estimate.total
        if estimate.subtotal is not None and estimate.vat is not None and estimate.total is not None:
            if abs(estimate.total - (estimate.subtotal + estimate.vat)) > 1:
                estimate.warnings.append(
                    f"합계가 소계+부가세와 다릅니다: 합계 {_num(estimate.total)} · "
                    f"소계+부가세 {_num(estimate.subtotal + estimate.vat)}"
                )
        if footprint is not None and counted and abs(footprint - amount_sum) > 1:
            estimate.warnings.append(
                f"합계와 품목 금액의 차이: 합계 {_num(footprint)} · 품목 {_num(amount_sum)}"
            )
    else:
        estimate.warnings.append("품목 표(품명·수량·단가·금액)를 찾지 못했습니다")

    return estimate


def _cell(row: Sequence[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return _clean(row[index])


def _cell_number(row: Sequence[str], index: int | None) -> float | None:
    if index is None or index >= len(row):
        return None
    return parse_number(row[index])


def _strip_title(text: str) -> str:
    result = _clean(text)
    for suffix in TITLE_SUFFIXES:
        if result.endswith(suffix):
            result = result[: -len(suffix)].strip(" -_:/")
            break
    return result


# ---------------------------------------------------------------- CSV


def decode_text(raw: bytes) -> tuple[str, str]:
    """utf-8-sig → cp949 → euc-kr → 대체 문자 순서로 해독합니다."""
    for encoding in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8(replace)"


def read_csv_bytes(raw: bytes) -> list[list[str]]:
    text, _encoding = decode_text(raw)
    if not text.strip():
        return []
    sample = text[:4096]
    delimiter = ","
    counts = {candidate: sample.count(candidate) for candidate in (",", "\t", ";", "|")}
    if counts:
        best = max(counts, key=counts.get)
        if counts[best] > 0:
            delimiter = best
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows: list[list[str]] = []
    for index, row in enumerate(reader):
        if index >= MAX_ROWS:
            break
        rows.append([_clean(cell) for cell in row[:MAX_COLUMNS]])
    return rows


# ---------------------------------------------------------------- XLSX

_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_BUILTIN_DATE_FORMATS = frozenset({*range(14, 23), 45, 46, 47})


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(node, name: str):
    for child in list(node):
        if _local(child.tag) == name:
            yield child


def _descend(node, name: str):
    for item in node.iter():
        if _local(item.tag) == name:
            yield item


def read_xlsx_bytes(raw: bytes, *, sheet: str | None = None) -> tuple[list[list[str]], str | None]:
    """xlsx 바이트에서 첫 시트(또는 지정 시트)를 행 목록으로 읽습니다."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise EstimateError(f"xlsx(zip) 를 열지 못했습니다: {exc}") from None
    with archive:
        names = set(archive.namelist())
        shared = _shared_strings(archive, names)
        date_styles = _date_styles(archive, names)
        target, sheet_name = _pick_sheet(archive, names, sheet)
        try:
            root = _parse_xml(archive.read(target))
        except KeyError:
            raise EstimateError(f"워크시트를 찾지 못했습니다: {target}") from None
        return _sheet_rows(root, shared, date_styles), sheet_name


def _parse_xml(raw: bytes):
    import xml.etree.ElementTree as ET

    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise EstimateError(f"xlsx XML 을 읽지 못했습니다: {exc}") from None


def _shared_strings(archive: zipfile.ZipFile, names: set[str]) -> list[str]:
    if "xl/sharedStrings.xml" not in names:
        return []
    root = _parse_xml(archive.read("xl/sharedStrings.xml"))
    strings: list[str] = []
    for item in _descend(root, "si"):
        text = "".join(node.text or "" for node in _descend(item, "t"))
        strings.append(text)
    return strings


def _date_styles(archive: zipfile.ZipFile, names: set[str]) -> set[int]:
    """날짜 서식이 걸린 cellXfs 인덱스 집합."""
    if "xl/styles.xml" not in names:
        return set()
    root = _parse_xml(archive.read("xl/styles.xml"))
    custom: dict[int, str] = {}
    for node in _descend(root, "numFmt"):
        try:
            custom[int(node.get("numFmtId") or 0)] = node.get("formatCode") or ""
        except (TypeError, ValueError):
            continue
    styles: set[int] = set()
    cell_xfs = next(_children(root, "cellXfs"), None)
    if cell_xfs is None:
        return styles
    for index, xf in enumerate(_children(cell_xfs, "xf")):
        try:
            fmt_id = int(xf.get("numFmtId") or 0)
        except ValueError:
            continue
        if fmt_id in _BUILTIN_DATE_FORMATS:
            styles.add(index)
            continue
        code = custom.get(fmt_id, "")
        cleaned = re.sub(r'"[^"]*"', "", code)
        if cleaned and _DATE_FORMAT_HINT.search(cleaned):
            styles.add(index)
    return styles


def _pick_sheet(
    archive: zipfile.ZipFile, names: set[str], wanted: str | None
) -> tuple[str, str | None]:
    sheets: list[tuple[str, str | None]] = []
    rels: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in names:
        rel_root = _parse_xml(archive.read("xl/_rels/workbook.xml.rels"))
        for node in _descend(rel_root, "Relationship"):
            target = node.get("Target") or ""
            target = target.lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            rels[node.get("Id") or ""] = target
    if "xl/workbook.xml" in names:
        book = _parse_xml(archive.read("xl/workbook.xml"))
        for node in _descend(book, "sheet"):
            rel_id = node.get(f"{{{_NS_REL}}}id") or node.get("id") or ""
            sheets.append((node.get("name") or "", rels.get(rel_id)))
    if not sheets:
        candidates = sorted(name for name in names if name.startswith("xl/worksheets/") and name.endswith(".xml"))
        if not candidates:
            raise EstimateError("워크시트가 없습니다")
        return candidates[0], None

    chosen = sheets[0]
    if wanted:
        token = str(wanted).strip()
        match = next((item for item in sheets if item[0] == token), None)
        if match is None and token.isdigit():
            index = int(token) - 1
            if 0 <= index < len(sheets):
                match = sheets[index]
        if match is None:
            raise EstimateError(f"시트를 찾지 못했습니다: {wanted}")
        chosen = match
    target = chosen[1]
    if not target or target not in names:
        target = sorted(name for name in names if name.startswith("xl/worksheets/") and name.endswith(".xml"))[0]
    return target, chosen[0] or None


def _sheet_rows(root, shared: Sequence[str], date_styles: set[int]) -> list[list[str]]:
    sheet_data = next(_descend(root, "sheetData"), None)
    if sheet_data is None:
        return []
    sparse: dict[int, dict[int, str]] = {}
    max_column = -1
    for order, row in enumerate(_children(sheet_data, "row")):
        try:
            row_number = int(row.get("r") or (order + 1))
        except ValueError:
            row_number = order + 1
        if row_number > MAX_ROWS:
            break
        cells: dict[int, str] = {}
        for position, cell in enumerate(_children(row, "c")):
            column = _column_index(cell.get("r") or "", position)
            if column >= MAX_COLUMNS:
                continue
            cells[column] = _cell_text(cell, shared, date_styles)
            max_column = max(max_column, column)
        if cells:
            sparse[row_number] = cells
    if not sparse:
        return []
    height = max(sparse)
    width = max_column + 1
    rows: list[list[str]] = []
    for number in range(1, height + 1):
        cells = sparse.get(number) or {}
        rows.append([cells.get(column, "") for column in range(width)])
    return rows


def _column_index(ref: str, fallback: int) -> int:
    match = _CELL_REF.match(ref.strip().upper())
    if not match:
        return fallback
    letters = match.group(1)
    index = 0
    for char in letters:
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def _cell_text(cell, shared: Sequence[str], date_styles: set[int]) -> str:
    cell_type = (cell.get("t") or "").strip()
    value_node = next(_children(cell, "v"), None)
    raw = value_node.text if value_node is not None and value_node.text is not None else ""
    if cell_type == "s":
        try:
            return _clean(shared[int(raw)])
        except (ValueError, IndexError):
            return ""
    if cell_type == "inlineStr":
        inline = next(_children(cell, "is"), None)
        if inline is None:
            return ""
        return _clean("".join(node.text or "" for node in _descend(inline, "t")))
    if cell_type in ("str", "e"):
        return _clean(raw)
    if cell_type == "b":
        return "TRUE" if raw.strip() in ("1", "true", "TRUE") else "FALSE"
    if not raw:
        return ""
    number = parse_number(raw)
    if number is None:
        return _clean(raw)
    try:
        style = int(cell.get("s") or 0)
    except ValueError:
        style = 0
    if style in date_styles and 0 < number < 2_958_466:
        return _excel_date(number)
    return _format_number(number)


def _format_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return str(round(value, 6)).rstrip("0").rstrip(".")


def _excel_date(serial: float) -> str:
    base = datetime(1899, 12, 30)
    try:
        stamp = base + timedelta(days=float(serial))
    except (OverflowError, ValueError):
        return _format_number(serial)
    return stamp.date().isoformat()


# ---------------------------------------------------------------- 공개 API


def parse_estimate(path: str | Path, *, sheet: str | None = None) -> Estimate:
    """확장자에 따라 xlsx·csv·json 을 읽어 ``Estimate`` 로 돌려줍니다."""
    target = Path(path)
    if not target.is_file():
        raise EstimateError(f"파일이 없습니다: {target.name}")
    if target.stat().st_size > MAX_FILE_BYTES:
        raise EstimateError(f"파일이 너무 큽니다 (32MB 초과): {target.name}")
    suffix = target.suffix.lower()
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise EstimateError(f"파일을 읽지 못했습니다: {exc}") from None

    if suffix in (".xlsx", ".xlsm"):
        rows, sheet_name = read_xlsx_bytes(raw, sheet=sheet)
        return extract(rows, source=str(target), sheet=sheet_name)
    if suffix in (".csv", ".tsv", ".txt"):
        return extract(read_csv_bytes(raw), source=str(target), sheet=None)
    if suffix == ".json":
        return parse_json_bytes(raw, source=str(target))
    raise EstimateError(f"지원하지 않는 형식입니다: {suffix or '(확장자 없음)'} (.xlsx · .csv · .json)")


def parse_json_bytes(raw: bytes, *, source: str) -> Estimate:
    text, _encoding = decode_text(raw)
    try:
        payload = json.loads(text)
    except ValueError as exc:
        raise EstimateError(f"JSON 을 읽지 못했습니다: {exc}") from None

    if isinstance(payload, list):
        meta: Mapping[str, Any] = {}
        items_raw: Sequence[Any] = payload
    elif isinstance(payload, Mapping):
        meta = payload
        for key in ("estimate", "견적", "공사내역", "sheet", "work"):
            nested = payload.get(key)
            if isinstance(nested, Mapping):
                meta = {**payload, **nested}
                break
        items_raw = (
            meta.get("items")
            or meta.get("line_items")
            or meta.get("lines")
            or meta.get("품목")
            or meta.get("내역")
            or []
        )
        if not isinstance(items_raw, list):
            raise EstimateError("items 는 배열이어야 합니다")
    else:
        raise EstimateError("JSON 최상위가 객체나 배열이어야 합니다")

    estimate = Estimate(source=source)
    estimate.site_name = _text(
        meta.get("site_name")
        or meta.get("현장명")
        or meta.get("site")
        or meta.get("현장")
    )
    estimate.address = _text(meta.get("address") or meta.get("주소"))
    estimate.date = parse_date(meta.get("date") or meta.get("work_date") or meta.get("작성일"))
    estimate.work_type = _text(meta.get("work_type") or meta.get("공종"))
    estimate.subtotal = parse_number(meta.get("subtotal") or meta.get("공급가액"))
    estimate.vat = parse_number(meta.get("vat") or meta.get("부가세"))
    estimate.total = parse_number(meta.get("total") or meta.get("총액") or meta.get("합계"))

    for entry in items_raw[:MAX_ITEMS]:
        if not isinstance(entry, Mapping):
            continue
        name = _text(entry.get("name") or entry.get("품명") or entry.get("항목") or entry.get("내역"))
        if not name:
            continue
        estimate.items.append(
            LineItem(
                name=name[:120],
                spec=_text(entry.get("spec") or entry.get("규격")) or "",
                unit=_text(entry.get("unit") or entry.get("단위")) or "",
                qty=parse_number(entry.get("qty") or entry.get("수량")),
                unit_price=parse_number(entry.get("unit_price") or entry.get("단가")),
                amount=parse_number(entry.get("amount") or entry.get("금액")),
            )
        )
    if estimate.total is None and estimate.items_total is not None:
        estimate.total = estimate.items_total
    return estimate


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Mapping):
        value = value.get("name") or value.get("title") or ""
    text = _clean(value)
    return text or None


# ---------------------------------------------------------------- DB 반영


def site_key_for(name: str) -> str:
    return _make_key("site", name)


def case_key_for(site_key: str, estimate: Estimate) -> str:
    return _make_key("case", f"{site_key}|{estimate.date or ''}|{estimate.work_type or ''}")


def _make_key(prefix: str, text: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z가-힣]+", "-", text).strip("-").lower()[:40].strip("-")
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:6]
    return f"{prefix}-{cleaned}-{digest}" if cleaned else f"{prefix}-{digest}"


def case_title(estimate: Estimate) -> str:
    name = estimate.site_name or "현장"
    work_type = estimate.work_type or ""
    if work_type and name.endswith(work_type):
        work_type = ""
    elif work_type:
        parts = work_type.split()
        if len(parts) > 1 and name.endswith(parts[0]):
            work_type = " ".join(parts[1:])
    suffix = f" {work_type}" if work_type else ""
    return f"{name}{suffix} 공사내역"[:200]


def import_estimate(
    conn,
    estimate: Estimate,
    *,
    dry_run: bool = False,
    site_key: str | None = None,
    case_key: str | None = None,
    status: str = "draft",
) -> dict[str, Any]:
    """Estimate 를 ``sites`` · ``cases`` 에 추가·갱신합니다 (지우지 않음)."""
    site_name = _text(estimate.site_name)
    if not site_name:
        raise EstimateError("현장명을 찾지 못했습니다. 파일에 '현장명' 줄을 넣어 주세요")
    site_key = (site_key or "").strip() or site_key_for(site_name)
    case_key = (case_key or "").strip() or case_key_for(site_key, estimate)
    title = case_title(estimate)

    site_exists = db.get_site(conn, site_key) is not None
    case_row = conn.execute("SELECT id FROM cases WHERE case_key = ?", (case_key,)).fetchone()
    case_exists = case_row is not None

    data = {
        "source": Path(estimate.source).name,
        "sheet": estimate.sheet,
        "items": [item.as_dict() for item in estimate.items],
        "subtotal": _num(estimate.subtotal),
        "vat": _num(estimate.vat),
        "total": _num(estimate.total),
        "warnings": list(estimate.warnings),
    }
    notes_parts = [f"내역 {len(estimate.items)}건"]
    if estimate.total is not None:
        notes_parts.append(f"합계 {_num(estimate.total):,}원")
    notes = " · ".join(notes_parts)

    result: dict[str, Any] = {
        "ok": True,
        "dry_run": bool(dry_run),
        "site_key": site_key,
        "case_key": case_key,
        "site": {
            "key": site_key,
            "name": site_name,
            "created": not site_exists,
            "address": estimate.address,
        },
        "case": {
            "key": case_key,
            "title": title,
            "work_date": estimate.date,
            "work_type": estimate.work_type,
            "created": not case_exists,
            "status": status,
        },
        "items": len(estimate.items),
        "total": _num(estimate.total),
    }
    if dry_run:
        return result

    try:
        db.upsert_site(
            conn,
            site_key=site_key,
            name=site_name,
            address=estimate.address,
            notes=None,
            data={"source": Path(estimate.source).name},
        )
        db.upsert_case(
            conn,
            case_key=case_key,
            title=title,
            site_key=site_key,
            work_type=estimate.work_type,
            work_date=estimate.date,
            status=status,
            notes=notes,
            data=data,
        )
    except ValueError as exc:
        raise EstimateError(str(exc)) from None
    return result


def run_import(
    conn,
    estimate: Estimate,
    *,
    dry_run: bool = False,
    site_key: str | None = None,
    case_key: str | None = None,
    status: str = "draft",
    record: bool = True,
) -> dict[str, Any]:
    """가져오기를 실행하고 ``runs`` kind=``estimate`` 에 남깁니다."""
    if conn is None and not dry_run:
        raise EstimateError("DB 연결이 없어 반영할 수 없습니다 (미리보기만 가능)")
    run_id = None
    if record:
        run_id = db.start_run(
            conn,
            kind="estimate",
            mode="estimate",
            detail={
                "source": Path(estimate.source).name,
                "sheet": estimate.sheet,
                "items": len(estimate.items),
                "dry_run": bool(dry_run),
            },
        )
    try:
        result = import_estimate(
            conn,
            estimate,
            dry_run=dry_run,
            site_key=site_key,
            case_key=case_key,
            status=status,
        )
    except Exception as exc:
        if run_id is not None:
            db.finish_run(conn, run_id, "failed", exit_code=1, error=f"{type(exc).__name__}: {exc}")
        raise
    result["run_id"] = run_id
    if run_id is not None:
        counts = db.counts(conn)
        db.finish_run(
            conn,
            run_id,
            "completed",
            exit_code=0,
            detail={
                "source": Path(estimate.source).name,
                "site_key": result["site_key"],
                "case_key": result["case_key"],
                "site_created": result["site"]["created"],
                "case_created": result["case"]["created"],
                "items": result["items"],
                "total": result["total"],
                "dry_run": bool(dry_run),
                "sites": counts["sites"],
                "cases": counts["cases"],
            },
        )
    return result


def summarize(estimate: Estimate) -> str:
    """CLI 한 줄 요약."""
    parts = [estimate.site_name or "(현장명 없음)"]
    if estimate.date:
        parts.append(estimate.date)
    parts.append(f"품목 {len(estimate.items)}건")
    if estimate.total is not None:
        parts.append(f"합계 {_num(estimate.total):,}원")
    return " · ".join(parts)
