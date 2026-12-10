"""사진 중복 찾기 — 같은 사진이 여러 번 올라간 것을 찾아 ``photo-dups.csv`` 로 남깁니다.

현장 사진은 카톡으로 여러 번 오가면서 같은 장면이 이름만 바꿔 쌓입니다. 두 가지로 봅니다.

1. **똑같은 파일** — SHA-256 이 같은 것 (완전 중복).
2. **거의 같은 사진** — 크기(픽셀)가 같고, 파일 크기가 2% 안쪽이며, 8×8 밝기 지문
   (dHash) 거리가 ``threshold`` 이하인 것. 카톡이 다시 압축한 사본을 잡습니다.

**지우지 않습니다.** CSV 로 '남길 것(keep)'과 '중복(dup)'을 적고, 실제로 옮길 때는
``_중복정리_보관_YYYYMMDD`` 폴더로 **옮기기만** 합니다 (``apply=True``).

Pillow 가 없으면 지문 계산을 건너뛰고 SHA-256·크기만으로 봅니다(계획은 그대로 나옵니다).

    from woocheol import photo_dedup
    result = photo_dedup.find_duplicates("현장사진")
    photo_dedup.write_csv(photo_dedup.to_rows(result), "data/photo-dups.csv")

CSV 열: ``group, kind, path, bytes, sha256, dhash, distance, keep, action``
"""

from __future__ import annotations

import csv
import hashlib
import os
import shutil
import struct
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

PHOTO_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".heic")
CHUNK = 1024 * 1024
DEFAULT_THRESHOLD = 6
CSV_COLUMNS = ("group", "kind", "path", "bytes", "sha256", "dhash", "distance", "keep", "action")


def _pillow():
    try:  # pragma: no cover - 설치 여부에 따라 갈립니다
        from PIL import Image  # noqa: F401

        return Image
    except Exception:  # noqa: BLE001
        return None


def pillow_available() -> bool:
    return _pillow() is not None


def sha256_file(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def image_size(path: str | os.PathLike[str]) -> tuple[int, int] | None:
    """가로·세로 크기. Pillow 가 있으면 Pillow 로, 없으면 JPEG/PNG 머리를 읽습니다."""
    image = _pillow()
    if image is not None:
        try:
            with image.open(path) as opened:  # type: ignore[union-attr]
                return int(opened.width), int(opened.height)
        except Exception:  # noqa: BLE001
            return None
    try:
        data = Path(path).read_bytes()[:65536]
    except OSError:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    index = 2
    while index + 9 < len(data):
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3):
            height, width = struct.unpack(">HH", data[index + 5 : index + 9])
            return int(width), int(height)
        if marker in (0xD8, 0xD9):
            index += 2
            continue
        length = struct.unpack(">H", data[index + 2 : index + 4])[0]
        index += 2 + length
    return None


def dhash(path: str | os.PathLike[str], size: int = 8) -> int | None:
    """8×8 밝기 지문(dHash). Pillow 가 없으면 None."""
    image = _pillow()
    if image is None:
        return None
    try:
        with image.open(path) as opened:  # type: ignore[union-attr]
            gray = opened.convert("L").resize((size + 1, size))
            pixels = list(gray.tobytes())
    except Exception:  # noqa: BLE001
        return None
    bits = 0
    for row in range(size):
        for column in range(size):
            left = pixels[row * (size + 1) + column]
            right = pixels[row * (size + 1) + column + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


def hamming(left: int | None, right: int | None) -> int:
    if left is None or right is None:
        return 999
    return bin(int(left) ^ int(right)).count("1")


def hamming(left: int | None, right: int | None) -> int:
    if left is None or right is None:
        return 999
    return bin(int(left) ^ int(right)).count("1")


def mean_brightness(path: str | os.PathLike[str]) -> float | None:
    """평균 밝기(0~255). 밋밋한 단색 사진끼리 지문이 같아지는 것을 막습니다."""
    image = _pillow()
    if image is None:
        return None
    try:
        with image.open(path) as opened:  # type: ignore[union-attr]
            gray = opened.convert("L").resize((32, 32))
            pixels = list(gray.tobytes())
    except Exception:  # noqa: BLE001
        return None
    return round(sum(pixels) / max(1, len(pixels)), 1)


@dataclass
class Photo:
    path: Path
    rel: str
    bytes: int
    sha256: str
    size: tuple[int, int] | None = None
    dhash: int | None = None
    mean: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.rel,
            "bytes": self.bytes,
            "sha256": self.sha256,
            "dhash": f"{self.dhash:016x}" if self.dhash is not None else "",
            "size": list(self.size) if self.size else None,
        }


@dataclass
class DupGroup:
    group: int
    kind: str  # exact · near
    keep: Photo
    dups: list[tuple[Photo, int]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "group": self.group,
            "kind": self.kind,
            "keep": self.keep.rel,
            "keep_bytes": self.keep.bytes,
            "dups": [{"path": photo.rel, "distance": distance, "bytes": photo.bytes}
                     for photo, distance in self.dups],
            "bytes": sum(photo.bytes for photo, _ in self.dups),
        }


def collect_photos(folder: str | os.PathLike[str], *, recursive: bool = True) -> list[Photo]:
    root = Path(folder).expanduser()
    if not root.is_dir():
        raise FileNotFoundError(f"폴더가 없습니다: {root}")
    iterator = root.rglob("*") if recursive else root.glob("*")
    photos: list[Photo] = []
    for path in sorted(iterator):
        if not path.is_file() or path.suffix.lower() not in PHOTO_SUFFIXES:
            continue
        try:
            size = path.stat().st_size
            digest = sha256_file(path)
        except OSError:
            continue
        photos.append(
            Photo(path=path, rel=path.relative_to(root).as_posix(), bytes=size,
                  sha256=digest, size=image_size(path), dhash=dhash(path),
                  mean=mean_brightness(path))
        )
    return photos


def find_duplicates(
    folder: str | os.PathLike[str],
    *,
    recursive: bool = True,
    threshold: int = DEFAULT_THRESHOLD,
    exact_only: bool = False,
) -> dict[str, Any]:
    """폴더에서 완전 중복·거의 중복을 찾습니다 (지우지 않음)."""
    photos = collect_photos(folder, recursive=recursive)
    groups: list[DupGroup] = []
    used: set[str] = set()
    number = 0

    by_hash: dict[str, list[Photo]] = {}
    for photo in photos:
        by_hash.setdefault(photo.sha256, []).append(photo)
    for digest, items in by_hash.items():
        if len(items) < 2:
            continue
        items.sort(key=lambda item: (len(item.rel), item.rel))
        number += 1
        group = DupGroup(number, "exact", items[0])
        for photo in items[1:]:
            group.dups.append((photo, 0))
            used.add(photo.rel)
        used.add(items[0].rel)
        groups.append(group)

    if not exact_only:
        remaining = [photo for photo in photos if photo.rel not in used and photo.dhash is not None]
        remaining.sort(key=lambda item: (len(item.rel), item.rel))
        for index, photo in enumerate(remaining):
            if photo.rel in used:
                continue
            twins: list[tuple[Photo, int]] = []
            for other in remaining[index + 1 :]:
                if other.rel in used or other.size != photo.size:
                    continue
                if not _size_close(photo.bytes, other.bytes):
                    continue
                if photo.mean is not None and other.mean is not None and abs(photo.mean - other.mean) > 12:
                    continue
                distance = hamming(photo.dhash, other.dhash)
                if distance <= int(threshold):
                    twins.append((other, distance))
            if not twins:
                continue
            number += 1
            group = DupGroup(number, "near", photo)
            group.dups.extend(twins)
            used.add(photo.rel)
            for twin, _ in twins:
                used.add(twin.rel)
            groups.append(group)

    total_bytes = sum(sum(photo.bytes for photo, _ in group.dups) for group in groups)
    return {
        "folder": Path(folder).name,
        "files": len(photos),
        "groups": [group.as_dict() for group in groups],
        "exact_groups": sum(1 for group in groups if group.kind == "exact"),
        "near_groups": sum(1 for group in groups if group.kind == "near"),
        "duplicates": sum(len(group.dups) for group in groups),
        "bytes_saved": total_bytes,
        "pillow": pillow_available(),
        "threshold": int(threshold),
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def _size_close(left: int, right: int, *, ratio: float = 0.02) -> bool:
    if left <= 0 or right <= 0:
        return False
    bigger = max(left, right)
    return abs(left - right) <= bigger * ratio


def to_rows(result: Mapping[str, Any]) -> list[dict[str, str]]:
    """결과 → ``photo-dups.csv`` 행."""
    rows: list[dict[str, str]] = []
    for group in result.get("groups") or []:
        rows.append(
            {
                "group": str(group["group"]),
                "kind": str(group["kind"]),
                "path": str(group["keep"]),
                "bytes": str(_bytes_of(result, group["keep"])),
                "sha256": "",
                "dhash": "",
                "distance": "0",
                "keep": "1",
                "action": "keep",
            }
        )
        for duplicate in group.get("dups") or []:
            rows.append(
                {
                    "group": str(group["group"]),
                    "kind": str(group["kind"]),
                    "path": str(duplicate["path"]),
                    "bytes": str(int(duplicate.get("bytes") or 0)),
                    "sha256": "",
                    "dhash": "",
                    "distance": str(duplicate.get("distance") or 0),
                    "keep": "0",
                    "action": "move",
                }
            )
    return rows


def _bytes_of(result: Mapping[str, Any], rel: str) -> int:
    for group in result.get("groups") or []:
        if group.get("keep") == rel:
            return int(group.get("keep_bytes") or 0)
    return 0


def write_csv(rows: Sequence[Mapping[str, Any]], path: str | os.PathLike[str]) -> Path:
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(CSV_COLUMNS), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in CSV_COLUMNS})
    return target


def read_csv(path: str | os.PathLike[str]) -> list[dict[str, str]]:
    target = Path(path).expanduser()
    if not target.is_file():
        return []
    with target.open("r", encoding="utf-8-sig", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def plan_moves(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """CSV 에서 '옮길 것'만 뽑습니다 (dry-run 미리보기)."""
    return [
        {"path": str(row.get("path")), "group": str(row.get("group")), "kind": str(row.get("kind"))}
        for row in rows
        if str(row.get("action") or "").lower() in ("move", "dup", "delete") and str(row.get("keep")) != "1"
    ]


def move_duplicates(
    folder: str | os.PathLike[str],
    rows: Sequence[Mapping[str, Any]],
    *,
    apply: bool = False,
    keep_folder: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """중복을 보관 폴더로 옮깁니다. ``apply=False`` 면 계획만 돌려줍니다 (원본 그대로)."""
    root = Path(folder).expanduser()
    plan = plan_moves(rows)
    target = (
        Path(keep_folder).expanduser()
        if keep_folder
        else root.parent / f"_중복정리_보관_{datetime.now():%Y%m%d}"
    )
    moved: list[str] = []
    errors: list[dict[str, str]] = []
    if apply:
        for item in plan:
            source = root / item["path"]
            if not source.is_file():
                errors.append({"path": item["path"], "error": "파일이 없습니다"})
                continue
            destination = target / item["path"]
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source), str(destination))
                moved.append(item["path"])
            except OSError as exc:
                errors.append({"path": item["path"], "error": str(exc)})
    return {
        "applied": bool(apply),
        "plan": plan,
        "moved": moved,
        "errors": errors,
        "keep_folder": str(target.name),
        "note": "지우지 않습니다 — 보관 폴더로 옮기기만 합니다" if apply else "미리보기입니다 (원본 그대로)",
    }


def run(
    conn,
    folder: str | os.PathLike[str],
    *,
    out_csv: str | os.PathLike[str] | None = None,
    apply: bool = False,
    threshold: int = DEFAULT_THRESHOLD,
) -> dict[str, Any]:
    """폴더 → 중복 찾기 → CSV → (선택) 보관 폴더로 옮기기. ``runs`` 에 한 줄 남깁니다."""
    from woocheol import db

    result = find_duplicates(folder, threshold=threshold)
    rows = to_rows(result)
    target = Path(out_csv) if out_csv else Path(folder).expanduser().parent / "photo-dups.csv"
    write_csv(rows, target)
    move = move_duplicates(folder, rows, apply=apply)
    run_id = db.start_run(conn, kind="check", mode="photo-dedup", host="claude",
                          detail={"folder": Path(folder).name, "files": result["files"]})
    db.finish_run(
        conn, run_id, "completed", exit_code=0,
        detail={**{key: result[key] for key in ("files", "duplicates", "exact_groups", "near_groups",
                                                "bytes_saved", "pillow")},
                "csv": str(target.name), "moved": len(move["moved"])},
    )
    return {**result, "csv": str(target), "move": move}


def dedup_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 사진 중복 정리(계획만)."""
    conn = db_connect(params, given)
    try:
        result = run(
            conn,
            params.get("folder") or "",
            out_csv=params.get("out_csv"),
            apply=bool(params.get("apply")),
            threshold=int(params.get("threshold") or DEFAULT_THRESHOLD),
        )
    finally:
        conn.close()
    return {
        "ok": True,
        "files": result["files"],
        "duplicates": result["duplicates"],
        "bytes_saved": result["bytes_saved"],
        "csv": result["csv"],
        "applied": result["move"]["applied"],
    }


def db_connect(params: Mapping[str, Any], given: Mapping[str, Any]):
    from woocheol import db

    return db.connect(given.get("db_path") or params.get("db"))
