"""화면 글자를 한 번에 키웁니다. 10px 는 13px, 12px 는 14.5px, 15px 는 17px 이 되고 22px 부터는 그대로입니다.

쓰는 법: python raise_text.py styles.css office.css inbox.css   (바꾸기 전에 커밋해 두세요)
"""

import re
import sys
from pathlib import Path

DONE = "/* 글자 키움 */"


def raised(css: str) -> str:
    """이미 키운 파일은 그대로 둡니다. 두 번 돌려도 더 커지지 않습니다."""
    if css.startswith(DONE):
        return css

    def bigger(found):
        size = float(found[2])
        size = max(size, 13, round((13 + (size - 10) * 0.75) * 2) / 2)
        return f"{found[1]}{size:g}px"

    return f"{DONE}\n" + re.sub(r"(font-size:\s*)(\d+(?:\.\d+)?)px", bigger, css)


if __name__ == "__main__":
    for name in sys.argv[1:]:
        file = Path(name)
        file.write_bytes(raised(file.read_bytes().decode("utf-8")).encode("utf-8"))
        print(f"{name}: 글자를 키웠어요")
