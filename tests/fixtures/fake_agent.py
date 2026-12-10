"""자동 전환 점검용 가짜 에이전트 (모델을 호출하지 않습니다).

`pipelines/quota-fallback-smoke.json` 이 이 파일을 claude/codex 대신 부릅니다.
claude 차례에는 사용량 한도 오류를 흉내 내고, codex 차례에는 성공합니다.
"""

from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    provider = argv[0] if argv else "unknown"
    if len(argv) > 1 and argv[1]:
        log = Path(argv[1])
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as handle:
            handle.write(provider + "\n")
    if provider == "claude":
        print("Error: usage limit reached (fake, 모델 호출 없음)", file=sys.stderr)
        return 1
    print(f"fake {provider} ok — 실제 모델을 부르지 않았습니다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
