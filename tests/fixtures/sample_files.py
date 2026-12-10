"""테스트용 최소 파일 만들기 — 진짜 JPEG(헤더+압축 데이터)와 진짜 xlsx(zip+xml).

외부 패키지 없이 사진 정리·내역서 파서를 시험하려고 바이트를 직접 조립합니다.
화소는 16×16 회색 JPEG 한 줄짜리 압축 데이터라 뷰어에서 볼 수는 없지만,
구조(SOI · APPn · DQT · SOF0 · SOS · 스캔 · EOI)는 실제와 같습니다.
"""

from __future__ import annotations

import io
import struct
import zipfile
from datetime import date

SOI = b"\xff\xd8"
EOI = b"\xff\xd9"


def segment(marker: int, payload: bytes) -> bytes:
    return bytes([0xFF, marker]) + (len(payload) + 2).to_bytes(2, "big") + payload


def build_exif(*, gps: bool = True, byte_order: str = "II") -> bytes:
    """APP1 에 넣을 EXIF 블록. ``gps`` 면 GPS IFD 에 위·경도까지 넣습니다."""
    endian = "<" if byte_order == "II" else ">"
    entry_count = 3 if gps else 2
    ifd0_size = 2 + entry_count * 12 + 4
    make = b"SampleCam\x00"
    model = b"SN-100\x00"
    make_offset = 8 + ifd0_size
    model_offset = make_offset + len(make)
    gps_ifd = model_offset + len(model)
    gps_size = 2 + 4 * 12 + 4
    gps_data = gps_ifd + gps_size
    latitude = struct.pack(endian + "6I", 36, 1, 21, 1, 0, 1)
    longitude = struct.pack(endian + "6I", 127, 1, 23, 1, 0, 1)
    lat_offset = gps_data
    lon_offset = lat_offset + len(latitude)

    def entry(tag: int, kind: int, count: int, value: bytes) -> bytes:
        return struct.pack(endian + "HHI", tag, kind, count) + value

    ifd0 = struct.pack(endian + "H", entry_count)
    ifd0 += entry(0x010F, 2, len(make), struct.pack(endian + "I", make_offset))
    ifd0 += entry(0x0110, 2, len(model), struct.pack(endian + "I", model_offset))
    if gps:
        ifd0 += entry(0x8825, 4, 1, struct.pack(endian + "I", gps_ifd))
    ifd0 += struct.pack(endian + "I", 0)
    assert len(ifd0) == ifd0_size

    gps_block = b""
    if gps:
        gps_block = struct.pack(endian + "H", 4)
        gps_block += entry(0x0001, 2, 2, b"N\x00\x00\x00")
        gps_block += entry(0x0002, 5, 3, struct.pack(endian + "I", lat_offset))
        gps_block += entry(0x0003, 2, 2, b"E\x00\x00\x00")
        gps_block += entry(0x0004, 5, 3, struct.pack(endian + "I", lon_offset))
        gps_block += struct.pack(endian + "I", 0)
        assert len(gps_block) == gps_size

    tiff = (
        byte_order.encode("ascii")
        + struct.pack(endian + "H", 42)
        + struct.pack(endian + "I", 8)
        + ifd0
        + make
        + model
        + gps_block
    )
    if gps:
        tiff += latitude + longitude
    return b"Exif\x00\x00" + tiff


def build_xmp(*, gps: bool = False) -> bytes:
    body = (
        b"http://ns.adobe.com/xap/1.0/\x00"
        b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description'
        b' xmlns:dc="http://purl.org/dc/elements/1.1/">'
        b"<dc:creator><rdf:Seq><rdf:li>Sample</rdf:li></rdf:Seq></dc:creator>"
    )
    if gps:
        body += b'<exif:GPSLatitude>36,21.0N</exif:GPSLatitude>'
    return body + b"</rdf:Description></rdf:RDF></x:xmpmeta>"


SCAN_DATA = b"\x12\x34\x56\xff\x00\x78\x9a\xbc\xff\xd0\x11\x22"


def jpeg_bytes(app1: bytes | None = None, *, app13: bytes | None = None, comment: bytes | None = None) -> bytes:
    """구조가 온전한 최소 JPEG. ``app1``·``app13``·``comment`` 를 넣을 수 있습니다."""
    parts = [SOI, segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")]
    if app1:
        parts.append(segment(0xE1, app1))
    if app13:
        parts.append(segment(0xED, app13))
    if comment:
        parts.append(segment(0xFE, comment))
    parts.append(segment(0xDB, b"\x00" + bytes([1] * 64)))
    parts.append(segment(0xC0, b"\x08\x00\x10\x00\x10\x01\x01\x11\x00"))
    parts.append(segment(0xC4, b"\x00" + bytes(range(16)) + bytes(16)))
    parts.append(segment(0xDA, b"\x01\x01\x00\x00\x3f\x00"))
    parts.append(SCAN_DATA)
    parts.append(EOI)
    return b"".join(parts)


def scan_bytes(data: bytes) -> bytes:
    """파싱 없이 SOS 헤더 뒤부터 EOI 앞까지(압축 데이터)를 잘라 냅니다."""
    start = data.index(b"\xff\xda")
    length = int.from_bytes(data[start + 2 : start + 4], "big")
    body = data[start + 2 + length :]
    return body[: -len(EOI)] if body.endswith(EOI) else body


# ---------------------------------------------------------------- xlsx

_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>"""

_WORKBOOK = """<?xml version="1.0" encoding="UTF-8"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
          xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="{name}" sheetId="1" r:id="rId1"/></sheets></workbook>"""

_RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>
</Relationships>"""

_STYLES = """<?xml version="1.0" encoding="UTF-8"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy-mm-dd"/></numFmts>
<cellXfs count="3"><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="164"/></cellXfs>
</styleSheet>"""


def column_name(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _xml_text(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def make_xlsx(rows, sheet_name: str = "내역서") -> bytes:
    """행 목록 → xlsx 바이트. 문자열은 공유 문자열, 숫자는 숫자, ("date", date) 는 날짜 서식."""
    shared: list[str] = []
    sheet_rows: list[str] = []
    for row_number, row in enumerate(rows, start=1):
        cells: list[str] = []
        for column, value in enumerate(row):
            ref = f"{column_name(column)}{row_number}"
            if value is None or value == "":
                continue
            if isinstance(value, tuple) and value and value[0] == "date":
                serial = (value[1] - date(1899, 12, 30)).days
                cells.append(f'<c r="{ref}" s="1"><v>{serial}</v></c>')
            elif isinstance(value, (int, float)):
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            else:
                shared.append(str(value))
                cells.append(f'<c r="{ref}" t="s"><v>{len(shared) - 1}</v></c>')
        sheet_rows.append(f'<row r="{row_number}">' + "".join(cells) + "</row>")

    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>" + "".join(sheet_rows) + "</sheetData></worksheet>"
    )
    sst = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        f' count="{len(shared)}" uniqueCount="{len(shared)}">'
        + "".join("<si><t>%s</t></si>" % _xml_text(item) for item in shared)
        + "</sst>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("xl/workbook.xml", _WORKBOOK.format(name=sheet_name))
        archive.writestr("xl/_rels/workbook.xml.rels", _RELS)
        archive.writestr("xl/sharedStrings.xml", sst)
        archive.writestr("xl/styles.xml", _STYLES)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
    return buffer.getvalue()


def estimate_rows() -> list[list[object]]:
    """현장명·날짜·품목 3건·소계/부가세/합계가 있는 표준 공사내역서."""
    return [
        ["공사내역서"],
        ["현장명", "둔산동 101동 욕실", "", "작성일", ("date", date(2026, 12, 5))],
        ["공종", "욕실 방수"],
        [],
        ["No", "품명", "규격", "수량", "단가", "금액"],
        [1, "우레탄 방수", "1.5mm", 12, 25000, 300000],
        [2, "배관 교체", "15A", 4, 45000, 180000],
        [3, "미장", "", 2, 60000, 120000],
        ["", "소계", "", "", "", 600000],
        ["", "부가세", "", "", "", 60000],
        ["", "합계", "", "", "", 660000],
    ]
