#!/usr/bin/env python3
"""현장사진 EXIF · GPS 정리 — JPEG 메타데이터만 떼어 낸 사본을 만듭니다.

    python scripts/sanitize_photos.py 현장사진
    python scripts/sanitize_photos.py 현장사진 --dry-run
    python scripts/sanitize_photos.py 현장사진 --out-dir data/사진_정리
    python scripts/sanitize_photos.py 현장사진 --inplace          # 원본 덮어쓰기 (주의)
    python scripts/sanitize_photos.py 현장사진 --strip all        # APPn 전부 + 주석
    python scripts/sanitize_photos.py 현장사진 --recursive --json

- 기본값은 **사본**입니다. 원본은 건드리지 않고 ``<폴더>_clean`` 에 씁니다.
- ``--inplace`` 는 원본을 덮어씁니다. 되돌릴 수 없으니 사본을 먼저 떠 두세요.
- ``--dry-run`` 은 무엇이 지워질지만 보여 주고 파일을 쓰지 않습니다.
- 정리 결과는 ``runs``(kind=sanitize) 에, GPS 위치 태그를 찾으면 ``alerts`` 에 남깁니다.

종료 코드: 0 완료 · 1 정리하지 못한 파일 있음 · 2 사용법·폴더 오류
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db, photo_sanitizer  # noqa: E402


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def _size(value: int) -> str:
    if value >= 1024 * 1024:
        return f"{value / 1024 / 1024:.1f}MB"
    if value >= 1024:
        return f"{value / 1024:.0f}KB"
    return f"{value}B"


def main(argv: list[str] | None = None) -> int:
    _init_console()
    parser = argparse.ArgumentParser(
        prog="sanitize_photos.py", description="JPEG EXIF · GPS · XMP 메타데이터 정리"
    )
    parser.add_argument("folder", help="사진 폴더")
    parser.add_argument("--out-dir", help="정리본을 쓸 폴더 (기본 <폴더>_clean)")
    parser.add_argument("--inplace", action="store_true", help="원본을 덮어씁니다 (되돌릴 수 없음)")
    parser.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 결과만 보기")
    parser.add_argument("--no-recursive", action="store_true", help="하위 폴더는 보지 않습니다")
    parser.add_argument("--pattern", action="append", help="파일 패턴 (기본 *.jpg, *.jpeg)")
    parser.add_argument(
        "--strip", default="default", choices=sorted(photo_sanitizer.STRIP_PRESETS),
        help="default: APP1·APP13·COM / all: APP0~APP15·COM",
    )
    parser.add_argument("--db", help="SQLite 경로 (기본 data/loop_runs.db)")
    parser.add_argument("--no-record", action="store_true", help="DB 에 실행 기록을 남기지 않음")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 으로 출력")
    args = parser.parse_args(argv)

    folder = Path(args.folder).expanduser()
    if not folder.is_dir():
        print(f"폴더가 없습니다: {folder}", file=sys.stderr)
        return 2

    conn = None
    try:
        if not args.no_record:
            conn = db.connect(args.db)
        summary = photo_sanitizer.sanitize_folder(
            conn,
            folder,
            out_dir=args.out_dir,
            inplace=args.inplace,
            dry_run=args.dry_run,
            recursive=not args.no_recursive,
            patterns=tuple(args.pattern) if args.pattern else photo_sanitizer.DEFAULT_PATTERNS,
            strip=args.strip,
            record=not args.no_record,
        )
    except ValueError as exc:
        print(f"설정 오류: {exc}", file=sys.stderr)
        return 2
    finally:
        if conn is not None:
            conn.close()

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    else:
        counts = summary["counts"]
        mode = "미리보기" if summary["dry_run"] else ("원본 덮어쓰기" if summary["inplace"] else "사본")
        print(f"사진 정리 · {summary['folder_name']} · {mode} · 범위 {summary['strip']}")
        for item in summary["files"]:
            if not item["ok"]:
                print(f"  실패  {item['path']}  {item['error']}")
                continue
            marks = []
            if item["stripped"]:
                marks.append(", ".join(sorted({part["kind"] for part in item["stripped"]})))
            else:
                marks.append("지울 메타데이터 없음")
            if item["gps"]:
                marks.append("GPS")
            flag = "미리보기" if summary["dry_run"] else ("정리" if item["changed"] else "사본")
            print(
                f"  {flag}  {item['path']}  {_size(item['bytes_in'])} → {_size(item['bytes_out'])}  "
                + " · ".join(marks)
            )
        print(
            f"합계 {counts['scanned']}장 · 정리 {counts['sanitized']} · 사본 {counts['copied']} · "
            f"건너뜀 {counts['skipped']} · 실패 {counts['failed']} · GPS {counts['gps']} · "
            f"지운 구간 {counts['stripped_segments']}개 ({_size(counts['stripped_bytes'])})"
        )
        if summary["out_dir"]:
            print(f"  출력 폴더: {summary['out_dir']}")
        if summary["gps_files"]:
            print("  GPS 위치 태그가 있던 사진: " + ", ".join(summary["gps_files"]))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
