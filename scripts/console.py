#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""콘솔 출력 도우미 — 콘솔이 못 찍는 글자가 있어도 스크립트가 멈추지 않게 합니다.

한글 윈도우에서 출력을 파일이나 다른 프로그램으로 넘기면(> log.txt · 파이프) 글자판이 cp949 가 됩니다.
그때 '—' · '✓' 같은 글자를 찍으면 UnicodeEncodeError 로 스크립트가 멈춥니다.
safe_console() 을 한 번 부르면 못 찍는 글자만 '?' 로 바뀌고 나머지는 그대로 나옵니다.

표준 라이브러리만 씁니다.
"""

import sys


def safe_console():
    """표준 출력이 못 찍는 글자를 만나도 멈추지 않게 합니다. main() 맨 앞에서 한 번 부릅니다."""
    out = sys.stdout
    try:
        out.reconfigure(errors="replace")
    except (AttributeError, ValueError, OSError):
        pass                                   # 출력이 없거나(pythonw) 바꿀 수 없는 꼴이면 그대로 둡니다


def fits(text, fallback):
    """표준 출력이 text 를 그대로 찍을 수 있으면 text, 아니면 fallback 을 돌려줍니다."""
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(enc)
        return text
    except (UnicodeEncodeError, LookupError):
        return fallback
