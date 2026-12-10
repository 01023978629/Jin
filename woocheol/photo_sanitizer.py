"""사진 EXIF · GPS 정리 — 표준 라이브러리만으로 JPEG 메타데이터를 지웁니다.

현장사진에는 찍은 위치(GPS)·기기 이름·촬영 시각이 EXIF 로 들어 있습니다. 그대로
게시하면 집 주소나 동·호수가 드러날 수 있어서, **화소는 그대로 두고 메타데이터
구간만** 떼어 낸 사본을 만듭니다.

- JPEG 구간(segment)을 직접 읽습니다: `FFD8`(SOI) … `FFDA`(SOS)+압축 데이터 …
  `FFD9`(EOI). APP1(EXIF·XMP), APP13(IPTC), COM(주석) 을 지웁니다.
- 기본값은 **APP0(JFIF)·APP2(ICC 색상)·APP14(Adobe 색상)** 을 남겨 화면 색이
  바뀌지 않게 합니다. `strip="all"` 이면 APP0~APP15 + COM 을 모두 지웁니다
  (색 프로파일이 빠져 일부 뷰어에서 색이 달라 보일 수 있습니다).
- 정리한 결과는 **다시 파싱해 원본과 같은 구간이 바이트 단위로 남았는지** 확인한
  뒤에만 씁니다. 확인에 실패하면 파일을 쓰지 않고 오류로 남깁니다.
- EOI 뒤에 붙는 꼬리(삼성·구글 모션포토의 **내장 JPEG**)는 지우지 않고 그 안의
  메타데이터만 한 번 더 정리합니다. 꼬리 이미지의 화소는 그대로입니다.
  (내장 이미지 위치를 가리키는 MPF 색인은 그대로 두므로, 모션포토 재생은
  안 될 수 있습니다.)

실행 기록:

- ``runs``     kind=``sanitize`` — 폴더 한 번 정리 = 한 줄 (개수·바이트·미리보기 여부)
- ``alerts``   kind=``info`` / severity=``warning`` — GPS 위치 태그가 있는 사진을
  발견했을 때. 어떤 파일인지는 ``runs.detail`` 과 결과 목록에 남기고, GPS 좌표
  값 자체는 저장하지 않습니다.

파일 이름·상대 경로만 기록하고 사용자 홈 폴더 같은 절대 경로는 남기지 않습니다.

    from woocheol import photo_sanitizer
    summary = photo_sanitizer.sanitize_folder(conn, "현장사진", out_dir="현장사진_clean")
"""

from __future__ import annotations

import fnmatch
import os
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from woocheol import db

# ---------------------------------------------------------------- 상수

SOI = 0xD8
EOI = 0xD9
SOS = 0xDA
COM = 0xFE
APP0 = 0xE0
APP1 = 0xE1
APP13 = 0xED
APP14 = 0xEE
APP15 = 0xEF
SCAN = -2
TRAILER = -1
STANDALONE = frozenset({0x01, SOI, EOI, *range(0xD0, 0xD8)})

DEFAULT_STRIP_MARKERS = frozenset({APP1, APP13, COM})
ALL_STRIP_MARKERS = frozenset({*range(APP0, APP15 + 1), COM})

STRIP_PRESETS = {
    "default": DEFAULT_STRIP_MARKERS,
    "all": ALL_STRIP_MARKERS,
}

MARKER_NAMES = {
    0x00: "STUFF",
    0x01: "TEM",
    SOI: "SOI",
    EOI: "EOI",
    SOS: "SOS",
    0xDB: "DQT",
    0xC4: "DHT",
    0xDD: "DRI",
    0xFE: "COM",
    0xCC: "DAC",
    0xDA: "SOS",
    SCAN: "SCAN",
    TRAILER: "TRAILER",
}
for _n in range(16):
    MARKER_NAMES[APP0 + _n] = f"APP{_n}"
for _n in range(0xD0, 0xD8):
    MARKER_NAMES[_n] = f"RST{_n - 0xD0}"
for _n in range(0xC0, 0xD0):
    if _n not in (0xC8,):
        MARKER_NAMES.setdefault(_n, f"SOF{_n - 0xC0}")

IMAGE_SUFFIXES = (".jpg", ".jpeg", ".jpe", ".jfif")
DEFAULT_PATTERNS = ("*.jpg", "*.jpeg")
MAX_FILES = 100_000
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_METADATA_LABELS = 40
MAX_EMBED_DEPTH = 2

# EXIF 태그 → 사람이 읽는 이름 (값은 저장하지 않습니다)
_IFD0_NAMES = {
    0x010E: "ImageDescription",
    0x010F: "Make",
    0x0110: "Model",
    0x0112: "Orientation",
    0x0131: "Software",
    0x0132: "DateTime",
    0x013B: "Artist",
    0x8298: "Copyright",
    0x9C9B: "XPTitle",
    0x9C9C: "XPComment",
    0x9C9D: "XPAuthor",
    0x9C9E: "XPKeywords",
    0x9C9F: "XPSubject",
}
_EXIF_NAMES = {
    0x9003: "DateTimeOriginal",
    0x9004: "DateTimeDigitized",
    0x9286: "UserComment",
    0xA430: "CameraOwnerName",
    0xA431: "BodySerialNumber",
    0xA432: "LensSpecification",
    0xA433: "LensMake",
    0xA434: "LensModel",
    0xA435: "LensSerialNumber",
}
_GPS_NAMES = {
    0x0000: "GPSVersionID",
    0x0001: "GPSLatitudeRef",
    0x0002: "GPSLatitude",
    0x0003: "GPSLongitudeRef",
    0x0004: "GPSLongitude",
    0x0005: "GPSAltitudeRef",
    0x0006: "GPSAltitude",
    0x0007: "GPSTimeStamp",
    0x0009: "GPSStatus",
    0x0012: "GPSMapDatum",
    0x001D: "GPSDateStamp",
}
_TYPE_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}


class JpegError(ValueError):
    """JPEG 구조를 읽을 수 없을 때."""


# ---------------------------------------------------------------- 구간


@dataclass
class Segment:
    """JPEG 구간 하나 — 파일 안의 위치와 원본 바이트."""

    marker: int
    offset: int
    length: int
    raw: bytes = b""

    @property
    def name(self) -> str:
        return MARKER_NAMES.get(self.marker, f"0x{self.marker:02X}")

    @property
    def payload(self) -> bytes:
        """마커(2바이트)와 길이(2바이트)를 뺀 내용. 길이 표시가 없는 마커는 빈 값."""
        if self.marker < 0 or self.marker in STANDALONE or len(self.raw) < 4:
            return b""
        return self.raw[4:]


@dataclass
class SanitizeReport:
    """한 장을 정리한 결과 (파일 쓰기 전 단계)."""

    bytes_in: int = 0
    bytes_out: int = 0
    stripped: list[dict[str, Any]] = field(default_factory=list)
    metadata: list[str] = field(default_factory=list)
    gps: bool = False
    kept: int = 0
    warnings: list[str] = field(default_factory=list)
    unverified: bool = False

    @property
    def stripped_bytes(self) -> int:
        return sum(int(item.get("bytes") or 0) for item in self.stripped)

    def as_dict(self) -> dict[str, Any]:
        return {
            "bytes_in": self.bytes_in,
            "bytes_out": self.bytes_out,
            "stripped": list(self.stripped),
            "stripped_bytes": self.stripped_bytes,
            "metadata": list(self.metadata),
            "gps": bool(self.gps),
            "kept": self.kept,
            "warnings": list(self.warnings),
            "unverified": bool(self.unverified),
        }


def normalize_strip(value: Any = "default") -> str:
    """``default`` · ``all`` 이름을 확인하고 돌려줍니다."""
    name = str(value or "default").strip().lower()
    if name not in STRIP_PRESETS:
        raise ValueError(f"알 수 없는 정리 범위: {value!r} (default · all)")
    return name


def strip_markers(value: Any = "default") -> frozenset[int]:
    return STRIP_PRESETS[normalize_strip(value)]


def parse_segments(data: bytes) -> list[Segment]:
    """JPEG 구간을 순서대로 읽습니다. ``raw`` 에 원본 바이트를 담습니다."""
    if len(data) < 4:
        raise JpegError("파일이 너무 작습니다")
    if data[0] != 0xFF or data[1] != SOI:
        raise JpegError("JPEG 가 아닙니다 (FF D8 로 시작하지 않음)")

    segments = [Segment(SOI, 0, 2, data[0:2])]
    pos = 2
    total = len(data)
    seen_scan = False
    while pos < total:
        if data[pos] != 0xFF:
            # 구간 사이에 0xFF 가 아닌 바이트 — 잘린 파일이거나 꼬리입니다.
            segments.append(Segment(TRAILER, pos, total - pos, data[pos:total]))
            break
        start = pos
        while pos < total and data[pos] == 0xFF:
            pos += 1
        if pos >= total:
            raise JpegError("마커가 파일 끝에서 잘렸습니다")
        marker = data[pos]
        pos += 1
        if marker == 0x00:
            raise JpegError("마커 자리에 FF 00 이 있습니다 (손상된 파일)")

        if marker in STANDALONE:
            segments.append(Segment(marker, start, pos - start, data[start:pos]))
            if marker == EOI:
                if pos < total:
                    segments.append(Segment(TRAILER, pos, total - pos, data[pos:total]))
                break
            continue

        if pos + 2 > total:
            raise JpegError("구간 길이가 잘렸습니다")
        length = int.from_bytes(data[pos : pos + 2], "big")
        if length < 2:
            raise JpegError(f"구간 길이가 잘못됐습니다: {length}")
        end = pos + length
        if end > total:
            raise JpegError("구간이 파일 끝을 넘습니다")
        segments.append(Segment(marker, start, end - start, data[start:end]))
        pos = end
        if marker == SOS:
            seen_scan = True
            scan_end = _scan_end(data, pos)
            segments.append(Segment(SCAN, pos, scan_end - pos, data[pos:scan_end]))
            pos = scan_end
            if pos >= total:
                break

    if not seen_scan:
        raise JpegError("압축 데이터(SOS)가 없습니다")
    return segments


def _scan_end(data: bytes, start: int) -> int:
    """SOS 뒤 압축 데이터가 끝나는 위치(다음 마커의 0xFF)."""
    index = start
    total = len(data)
    while index < total - 1:
        if data[index] != 0xFF:
            index += 1
            continue
        nxt = data[index + 1]
        if nxt == 0x00 or 0xD0 <= nxt <= 0xD7:
            index += 2  # 스터핑(FF00) · 재시작 마커(RSTn)
            continue
        if nxt == 0xFF:
            index += 1  # 채움 바이트
            continue
        return index
    return total


def _should_strip(segment: Segment, strip: frozenset[int] | set[int]) -> bool:
    return segment.marker in strip and segment.marker >= 0


# ---------------------------------------------------------------- 메타데이터 종류


def _inspect_app(segment: Segment) -> dict[str, Any]:
    body = segment.payload
    labels: list[str] = []
    gps = False
    kind = segment.name

    if segment.marker == APP1:
        if body.startswith(b"Exif\x00\x00"):
            kind = "exif"
            labels.append("EXIF")
            try:
                info = inspect_exif(body[6:])
            except (ValueError, struct.error):
                labels.append("EXIF(읽지 못함)")
            else:
                labels.extend(info["labels"])
                gps = bool(info["gps"])
        elif body.startswith(b"http://ns.adobe.com/xap/1.0/") or body.startswith(
            b"http://ns.adobe.com/xmp/extension/"
        ):
            kind = "xmp"
            labels.append("XMP")
            if b"GPSLatitude" in body or b"GPSLongitude" in body or b"exif:GPS" in body:
                gps = True
                labels.append("XMP GPS")
        else:
            labels.append("APP1")
    elif segment.marker == APP13:
        if body.startswith(b"Photoshop 3.0\x00"):
            kind = "iptc"
            labels.append("IPTC")
        else:
            labels.append("APP13")
    elif segment.marker == COM:
        kind = "comment"
        labels.append("Comment")
    elif segment.marker == APP0:
        kind = "jfif"
        labels.append("JFIF")
    elif segment.marker == 0xE2:
        if body.startswith(b"ICC_PROFILE\x00"):
            kind = "icc"
            labels.append("ICC")
        else:
            labels.append("APP2")
    elif segment.marker == APP14:
        if body.startswith(b"Adobe"):
            kind = "adobe"
            labels.append("Adobe")
        else:
            labels.append("APP14")
    else:
        labels.append(segment.name)

    return {
        "kind": kind,
        "labels": [label for label in labels if label],
        "gps": gps,
        "marker": segment.name,
        "bytes": segment.length,
    }


def inspect_exif(tiff: bytes) -> dict[str, Any]:
    """EXIF(TIFF) 헤더에서 태그 **이름만** 읽습니다. 값은 저장하지 않습니다."""
    if len(tiff) < 8:
        raise ValueError("EXIF 헤더가 짧습니다")
    endian = {b"II": "<", b"MM": ">"}.get(tiff[:2])
    if not endian:
        raise ValueError("TIFF 바이트 순서를 알 수 없습니다")
    if struct.unpack(endian + "H", tiff[2:4])[0] != 42:
        raise ValueError("TIFF 매직(42)이 아닙니다")
    ifd0_offset = struct.unpack(endian + "I", tiff[4:8])[0]
    ifd0 = _read_ifd(tiff, ifd0_offset, endian)

    labels: list[str] = []
    gps = False
    for tag, name in _IFD0_NAMES.items():
        if tag in ifd0:
            labels.append(name)

    if 0x8769 in ifd0:  # Exif IFD
        try:
            exif_ifd = _read_ifd(tiff, _pointer(tiff, ifd0[0x8769], endian), endian)
        except (ValueError, struct.error):
            exif_ifd = {}
        for tag, name in _EXIF_NAMES.items():
            if tag in exif_ifd:
                labels.append(name)

    if 0x8825 in ifd0:  # GPS IFD
        gps = True
        labels.append("GPS")
        try:
            gps_ifd = _read_ifd(tiff, _pointer(tiff, ifd0[0x8825], endian), endian)
        except (ValueError, struct.error):
            gps_ifd = {}
        for tag, name in _GPS_NAMES.items():
            if tag in gps_ifd:
                labels.append(name)
    return {"gps": gps, "labels": _dedupe(labels)[:MAX_METADATA_LABELS]}


def _pointer(tiff: bytes, entry: tuple[int, int, int], endian: str) -> int:
    """IFD 포인터 값을 읽습니다. 4바이트 이하는 항목 안에 값이 들어 있습니다."""
    _typ, count, location = entry
    if _TYPE_SIZES.get(_typ, 0) * count <= 4:
        if location + 4 > len(tiff):
            raise ValueError("IFD 포인터가 잘렸습니다")
        return struct.unpack(endian + "I", tiff[location : location + 4])[0]
    return location


def _read_ifd(tiff: bytes, offset: int, endian: str) -> dict[int, tuple[int, int, int]]:
    """IFD 하나를 ``{tag: (type, count, 값 위치)}`` 로 읽습니다."""
    if offset < 8 or offset + 2 > len(tiff):
        raise ValueError("IFD 위치가 범위를 벗어났습니다")
    count = struct.unpack(endian + "H", tiff[offset : offset + 2])[0]
    if count > 512:
        raise ValueError("IFD 항목이 너무 많습니다")
    entries: dict[int, tuple[int, int, int]] = {}
    base = offset + 2
    for index in range(count):
        pos = base + index * 12
        if pos + 12 > len(tiff):
            raise ValueError("IFD 항목이 잘렸습니다")
        tag, typ, item_count = struct.unpack(endian + "HHI", tiff[pos : pos + 8])
        size = _TYPE_SIZES.get(typ, 0) * item_count
        if size <= 4:
            value_pos = pos + 8
        else:
            value_pos = struct.unpack(endian + "I", tiff[pos + 8 : pos + 12])[0]
        entries[tag] = (typ, item_count, value_pos)
    return entries


def _dedupe(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


# ---------------------------------------------------------------- 정리


def sanitize_bytes(
    data: bytes,
    strip: str | frozenset[int] | set[int] = "default",
    *,
    _depth: int = 0,
) -> tuple[bytes, SanitizeReport]:
    """바이트에서 메타데이터 구간만 지운 새 바이트를 돌려줍니다. (화소 불변 확인 포함)"""
    markers = strip_markers(strip) if isinstance(strip, str) else frozenset(strip)
    segments = parse_segments(data)
    report = SanitizeReport(bytes_in=len(data))

    kept: list[Segment] = []
    metadata: list[str] = []
    trailer_changed = False
    for segment in segments:
        if _should_strip(segment, markers):
            info = _inspect_app(segment)
            report.stripped.append(
                {"marker": info["marker"], "kind": info["kind"], "bytes": info["bytes"]}
            )
            metadata.extend(info["labels"])
            report.gps = report.gps or bool(info["gps"])
            continue
        if segment.marker == TRAILER and _depth < MAX_EMBED_DEPTH and segment.raw.startswith(b"\xff\xd8"):
            inner_raw, inner = _sanitize_embedded(segment.raw, markers, report, _depth + 1)
            if inner is not None:
                metadata.extend(inner.metadata)
                report.gps = report.gps or inner.gps
                if inner_raw != segment.raw:
                    report.stripped.extend(
                        {**item, "where": "inner"} for item in inner.stripped
                    )
                    report.warnings.append(
                        "EOI 뒤 내장 이미지의 메타데이터도 정리했습니다 (모션포토 재생이 안 될 수 있음)"
                    )
                    segment = Segment(TRAILER, segment.offset, len(inner_raw), inner_raw)
                    trailer_changed = True
        kept.append(segment)

    cleaned = b"".join(segment.raw for segment in kept)
    problems = verify_clean(data, cleaned, markers, allow_trailer_change=trailer_changed)
    if problems:
        raise JpegError("정리 결과 검증 실패: " + "; ".join(problems))

    report.metadata = _dedupe(metadata)[:MAX_METADATA_LABELS]
    report.bytes_out = len(cleaned)
    report.kept = len(kept)
    if not report.stripped:
        report.warnings.append("지울 메타데이터 구간이 없습니다")
    return cleaned, report


def _sanitize_embedded(
    raw: bytes, markers: frozenset[int], report: SanitizeReport, depth: int
) -> tuple[bytes, SanitizeReport | None]:
    """꼬리에 붙은 JPEG(모션포토 내장 이미지)의 메타데이터를 한 번 더 정리합니다."""
    try:
        return sanitize_bytes(raw, markers, _depth=depth)
    except JpegError:
        report.warnings.append("내장 이미지를 읽지 못했습니다 (메타데이터가 남아 있을 수 있습니다)")
        if b"Exif" in raw or b"GPSLatitude" in raw:
            report.unverified = True
            report.gps = True
            report.warnings.append("내장 이미지에 EXIF·GPS 로 보이는 값이 남아 있습니다")
        return raw, None


def verify_clean(
    original: bytes,
    cleaned: bytes,
    strip: str | frozenset[int] | set[int] = "default",
    *,
    allow_trailer_change: bool = False,
) -> list[str]:
    """정리본이 원본의 나머지 구간과 **바이트 단위로 같은지** 확인합니다."""
    markers = strip_markers(strip) if isinstance(strip, str) else frozenset(strip)
    problems: list[str] = []
    try:
        before = parse_segments(original)
        after = parse_segments(cleaned)
    except JpegError as exc:
        return [f"정리본을 다시 읽지 못했습니다: {exc}"]

    expected = [segment for segment in before if not _should_strip(segment, markers)]
    if len(expected) != len(after):
        problems.append(f"구간 수가 다릅니다 ({len(expected)} → {len(after)})")
    for old, new in zip(expected, after):
        if old.marker != new.marker:
            problems.append(f"{old.name} 자리에 {new.name} 가 있습니다")
            continue
        if old.marker == TRAILER and allow_trailer_change:
            continue
        if old.raw != new.raw:
            problems.append(f"{old.name} 구간 내용이 달라졌습니다")
    if before and before[0].marker == SOI and (not after or after[0].marker != SOI):
        problems.append("SOI 가 사라졌습니다")
    if any(segment.marker == EOI for segment in before) and not any(
        segment.marker == EOI for segment in after
    ):
        problems.append("EOI 가 사라졌습니다")
    return problems


@dataclass
class FileResult:
    """파일 한 장 결과."""

    path: str
    name: str
    ok: bool
    changed: bool = False
    written: str | None = None
    bytes_in: int = 0
    bytes_out: int = 0
    stripped: list[dict[str, Any]] = field(default_factory=list)
    metadata: list[str] = field(default_factory=list)
    gps: bool = False
    error: str | None = None
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "name": self.name,
            "ok": self.ok,
            "changed": self.changed,
            "written": self.written,
            "bytes_in": self.bytes_in,
            "bytes_out": self.bytes_out,
            "stripped": list(self.stripped),
            "stripped_bytes": sum(int(item.get("bytes") or 0) for item in self.stripped),
            "metadata": list(self.metadata),
            "gps": self.gps,
            "error": self.error,
            "warnings": list(self.warnings),
        }


def sanitize_file(
    path: str | os.PathLike[str],
    *,
    out_path: str | os.PathLike[str] | None = None,
    inplace: bool = False,
    dry_run: bool = False,
    strip: str = "default",
    display_path: str | None = None,
) -> FileResult:
    """파일 한 장을 정리합니다. ``inplace`` 가 아니면 원본은 건드리지 않습니다."""
    target = Path(path)
    result = FileResult(
        path=display_path or target.name,
        name=target.name,
        ok=False,
    )
    try:
        size = target.stat().st_size
        if size > MAX_FILE_BYTES:
            raise JpegError(f"파일이 너무 큽니다 ({size} bytes, 64MB 제한)")
        data = target.read_bytes()
    except OSError as exc:
        result.error = f"읽지 못했습니다: {exc}"
        return result
    except JpegError as exc:
        result.error = str(exc)
        return result

    result.bytes_in = len(data)
    try:
        cleaned, report = sanitize_bytes(data, strip=strip)
    except JpegError as exc:
        result.error = str(exc)
        return result

    result.ok = True
    result.changed = cleaned != data
    result.bytes_out = len(cleaned)
    result.stripped = report.stripped
    result.metadata = report.metadata
    result.gps = report.gps
    result.warnings = report.warnings
    if report.unverified:
        result.ok = False
        result.error = "꼬리 이미지를 읽지 못해 메타데이터가 남았을 수 있습니다 (파일을 쓰지 않음)"
        result.written = None
        return result

    if dry_run:
        result.written = None
        return result
    if not result.changed and not out_path:
        result.written = None
        return result

    destination = Path(out_path) if out_path else (target if inplace else None)
    if destination is None:
        result.ok = False
        result.error = "저장할 위치가 없습니다 (out_path 또는 inplace)"
        return result
    if inplace and destination.resolve() == target.resolve() and not result.changed:
        return result
    try:
        _write_atomic(destination, cleaned)
    except OSError as exc:
        result.ok = False
        result.error = f'저장하지 못했습니다: {exc}'
        return result
    result.written = str(destination)
    return result


def _write_atomic(destination: Path, payload: bytes) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(f".{destination.name}.jin-tmp")
    try:
        temp.write_bytes(payload)
        os.replace(temp, destination)
    finally:
        if temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------- 폴더


def collect_images(
    folder: str | os.PathLike[str],
    *,
    recursive: bool = True,
    patterns: Sequence[str] = DEFAULT_PATTERNS,
    limit: int = MAX_FILES,
) -> list[Path]:
    """폴더에서 JPEG 파일을 모읍니다 (이름순, 대소문자 무시)."""
    root = Path(folder)
    if not root.is_dir():
        raise FileNotFoundError(f"폴더가 없습니다: {root}")
    lowered = tuple(str(pattern).lower() for pattern in patterns)
    found: list[Path] = []
    iterator = root.rglob("*") if recursive else root.glob("*")
    for path in sorted(iterator):
        if not path.is_file():
            continue
        if not any(fnmatch.fnmatch(path.name.lower(), pattern) for pattern in lowered):
            continue
        found.append(path)
        if len(found) >= int(limit):
            break
    return found


def sanitize_folder(
    conn,
    folder: str | os.PathLike[str],
    *,
    out_dir: str | os.PathLike[str] | None = None,
    inplace: bool = False,
    dry_run: bool = False,
    recursive: bool = True,
    patterns: Sequence[str] = DEFAULT_PATTERNS,
    strip: str = "default",
    record: bool = True,
) -> dict[str, Any]:
    """폴더의 JPEG 을 정리하고 `runs`(kind=sanitize)·`alerts` 에 남깁니다."""
    root = Path(folder).expanduser()
    strip_name = normalize_strip(strip)
    if record and conn is None:
        raise ValueError("DB 연결이 없어 실행 기록을 남길 수 없습니다 (record=False 로 실행하세요)")
    if inplace and out_dir:
        raise ValueError("inplace 와 out_dir 는 함께 쓸 수 없습니다")
    destination_root = Path(out_dir).expanduser() if out_dir else None
    if destination_root is not None and destination_root.resolve() == root.resolve():
        raise ValueError("출력 폴더가 원본 폴더와 같습니다 (원본을 덮어쓰려면 inplace)")

    files = collect_images(root, recursive=recursive, patterns=patterns)
    run_id = None
    if record:
        run_id = db.start_run(
            conn,
            kind="sanitize",
            mode="sanitize",
            detail={
                "folder": root.name,
                "dry_run": bool(dry_run),
                "recursive": bool(recursive),
                "inplace": bool(inplace),
                "strip": strip_name,
                "files": len(files),
            },
        )

    results: list[FileResult] = []
    try:
        for path in files:
            relative = path.relative_to(root)
            out_path = None
            if not inplace:
                base = destination_root if destination_root is not None else root.parent / f"{root.name}_clean"
                out_path = base / relative
            results.append(
                sanitize_file(
                    path,
                    out_path=out_path,
                    inplace=inplace,
                    dry_run=dry_run,
                    strip=strip_name,
                    display_path=relative.as_posix(),
                )
            )
    except Exception as exc:  # noqa: BLE001 - 실행 기록을 남기고 다시 올립니다
        if run_id is not None:
            db.finish_run(conn, run_id, "failed", exit_code=1, error=f"{type(exc).__name__}: {exc}")
        raise

    summary = _summarize(root, destination_root, inplace, dry_run, strip_name, results)
    summary["run_id"] = run_id
    if record:
        _record(conn, run_id, summary)
    return summary


def _summarize(
    root: Path,
    out_dir: Path | None,
    inplace: bool,
    dry_run: bool,
    strip_name: str,
    results: Sequence[FileResult],
) -> dict[str, Any]:
    counts = {
        "scanned": len(results),
        "sanitized": 0,
        "copied": 0,
        "skipped": 0,
        "failed": 0,
        "gps": 0,
        "stripped_segments": 0,
        "stripped_bytes": 0,
        "bytes_in": 0,
        "bytes_out": 0,
    }
    gps_files: list[str] = []
    for result in results:
        counts["bytes_in"] += result.bytes_in
        counts["bytes_out"] += result.bytes_out
        if not result.ok:
            counts["failed"] += 1
            continue
        counts["stripped_segments"] += len(result.stripped)
        counts["stripped_bytes"] += sum(int(item.get("bytes") or 0) for item in result.stripped)
        if result.gps:
            counts["gps"] += 1
            gps_files.append(result.path)
        if result.written:
            counts["sanitized" if result.changed else "copied"] += 1
        else:
            counts["skipped"] += 1

    return {
        "ok": counts["failed"] == 0,
        "folder": str(root),
        "folder_name": root.name,
        "out_dir": str(out_dir) if out_dir else None,
        "inplace": bool(inplace),
        "dry_run": bool(dry_run),
        "strip": strip_name,
        "counts": counts,
        "gps_files": gps_files,
        "files": [result.as_dict() for result in results],
        "errors": [
            {"path": result.path, "error": result.error}
            for result in results
            if not result.ok and result.error
        ],
    }


def _record(conn, run_id: int | None, summary: Mapping[str, Any]) -> None:
    counts = summary.get("counts") or {}
    if summary.get("gps_files"):
        preview = bool(summary.get("dry_run"))
        db.add_alert(
            conn,
            "info",
            f"사진 GPS 위치 정보 발견 · {len(summary['gps_files'])}장" + (" (미리보기)" if preview else ""),
            message=(
                f"{summary.get('folder_name')} · 위치 태그가 있는 사진 "
                f"{len(summary['gps_files'])}장"
                + ("이 정리 대상입니다 (아직 쓰지 않음)" if preview else "을 정리했습니다")
            ),
            severity="warning",
            source="photo_sanitizer",
            run_id=run_id,
        )
    if run_id is None:
        return
    db.finish_run(
        conn,
        run_id,
        "completed" if summary.get("ok") else "failed",
        exit_code=0 if summary.get("ok") else 1,
        error=None if summary.get("ok") else f"정리하지 못한 파일 {counts.get('failed', 0)}장",
        detail={
            "folder": summary.get("folder_name"),
            "dry_run": bool(summary.get("dry_run")),
            "inplace": bool(summary.get("inplace")),
            "strip": summary.get("strip"),
            "scanned": counts.get("scanned", 0),
            "sanitized": counts.get("sanitized", 0),
            "copied": counts.get("copied", 0),
            "skipped": counts.get("skipped", 0),
            "failed": counts.get("failed", 0),
            "gps": counts.get("gps", 0),
            "stripped_segments": counts.get("stripped_segments", 0),
            "stripped_bytes": counts.get("stripped_bytes", 0),
        },
    )
