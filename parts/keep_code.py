"""코드를 묶음 파일 하나로 보관하고, 그 파일만으로 되살아나는지 바로 해 봅니다.

쓰는 법: python keep_code.py <코드 폴더> <보관 폴더>
"""

import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

KEEP = 14  # 남겨 둘 묶음 수


def git(*words, cwd=None) -> str:
    done = subprocess.run(
        ["git", *words], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if done.returncode:
        raise RuntimeError(done.stderr.strip()[-300:] or "git 이 멈췄어요")
    return done.stdout.strip()


def keep(repo, shelf, now=None) -> dict:
    repo, shelf = Path(repo).resolve(), Path(shelf)
    shelf.mkdir(parents=True, exist_ok=True)
    head = git("rev-parse", "HEAD", cwd=repo)
    made = shelf / f"{repo.name}-{now or datetime.now():%Y%m%d-%H%M%S}.bundle"
    part = made.with_suffix(".part").resolve()
    try:
        git("bundle", "create", str(part), "--all", cwd=repo)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            git("clone", "-q", "--no-checkout", str(part), "back", cwd=folder)
            git("cat-file", "-e", head + "^{tree}", cwd=Path(folder) / "back")
        part.replace(made)
    finally:
        part.unlink(missing_ok=True)
    old = sorted(shelf.glob(f"{repo.name}-{'[0-9]' * 8}-{'[0-9]' * 6}.bundle"))[:-KEEP]
    for file in old:
        file.unlink()
    loose = len(git("status", "--porcelain", cwd=repo).splitlines())
    return {"file": made.name, "head": head, "not_committed": loose, "removed": len(old)}


if __name__ == "__main__":
    try:
        got = keep(*sys.argv[1:3])
    except (RuntimeError, OSError, TypeError) as error:
        sys.exit(f"보관하지 못했어요: {error}")
    print(f"보관하고 되살려 봤어요: {got['file']}")
    if got["not_committed"]:
        print(f"커밋하지 않은 파일 {got['not_committed']}개는 들어가지 않았어요")
