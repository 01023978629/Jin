#!/usr/bin/env python3
"""vendor/claudex-loop 사본이 원본 그대로인지 체크섬으로 확인합니다.

    python scripts/verify_vendor.py          # 검사 (다르면 종료 코드 1)
    python scripts/verify_vendor.py --write  # 사본을 새로 받은 뒤 체크섬 갱신

사본을 고치면 이 검사가 실패합니다. 업스트림을 올릴 때는 새 파일을 복사한 뒤
`--write --commit <sha>` 로 기록을 갱신하세요.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "claudex-loop"
MANIFEST = VENDOR / "CHECKSUMS.json"
UPSTREAM = VENDOR / "UPSTREAM.md"
SOURCE = "https://github.com/chaseai-yt/claudex-loop"
SKIP = {"CHECKSUMS.json", "NOTICE.md", "UPSTREAM.md"}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(root: Path = VENDOR) -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_dir() or path.name in SKIP:
            continue
        if any(part == "__pycache__" for part in path.relative_to(root).parts):
            continue
        files[path.relative_to(root).as_posix()] = digest(path)
    return files


def load_manifest(path: Path = MANIFEST) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def compare(actual: dict[str, str], expected: dict[str, str]) -> dict[str, list[str]]:
    return {
        "changed": sorted(name for name in actual if name in expected and actual[name] != expected[name]),
        "missing": sorted(name for name in expected if name not in actual),
        "extra": sorted(name for name in actual if name not in expected),
    }


def write_manifest(commit: str | None = None) -> dict:
    manifest = load_manifest() if MANIFEST.is_file() else {"source": SOURCE, "commit": None}
    manifest["source"] = SOURCE
    if commit:
        if not re.fullmatch(r"[0-9a-f]{7,40}", commit):
            raise SystemExit(f"커밋 해시 형식이 아닙니다: {commit}")
        manifest["commit"] = commit
        if UPSTREAM.is_file():
            text = UPSTREAM.read_text(encoding="utf-8")
            text = re.sub(r"`[0-9a-f]{40}`", f"`{commit}`", text, count=1)
            UPSTREAM.write_text(text, encoding="utf-8", newline="")
    manifest["files"] = snapshot()
    manifest["generated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="현재 사본으로 CHECKSUMS.json 을 다시 씁니다")
    parser.add_argument("--commit", help="--write 와 함께: 업스트림 커밋 해시 기록")
    args = parser.parse_args(argv)

    if not VENDOR.is_dir():
        print(f"vendor 폴더가 없습니다: {VENDOR}", file=sys.stderr)
        return 2
    if args.write:
        manifest = write_manifest(args.commit)
        print(f"CHECKSUMS.json 갱신 · 파일 {len(manifest['files'])}개 · 커밋 {manifest.get('commit')}")
        return 0
    if not MANIFEST.is_file():
        print("CHECKSUMS.json 이 없습니다. `--write` 로 만드세요.", file=sys.stderr)
        return 2

    manifest = load_manifest()
    diff = compare(snapshot(), manifest.get("files", {}))
    if not any(diff.values()):
        print(f"사본 일치 · 파일 {len(manifest['files'])}개 · 커밋 {manifest.get('commit')}")
        return 0
    for label, title in (("changed", "내용이 바뀐 파일"), ("missing", "사라진 파일"), ("extra", "추가된 파일")):
        if diff[label]:
            print(f"{title}:")
            for name in diff[label]:
                print(f"  - {name}")
    print("사본이 원본과 다릅니다. vendor 폴더는 직접 고치지 말고 업스트림을 다시 복사하세요.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
