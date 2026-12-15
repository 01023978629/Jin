#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""조사 — 에이전트 이름의 받침에 맞게 붙는지 ('클로드 을(를)' 처럼 보이지 않게)."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import rooms  # noqa: E402


class Josa(unittest.TestCase):
    def test_follows_final_consonant(self):
        self.assertEqual([rooms.josa(w, "을", "를") for w in ("클로드", "코덱스1", "코덱스2", "코덱스3", "피클4")],
                         ["클로드를", "코덱스1을", "코덱스2를", "코덱스3을", "피클4를"])
        self.assertEqual(rooms.josa("클로드", "이", "가"), "클로드가")
        self.assertEqual(rooms.josa("코덱스1", "이", "가"), "코덱스1이")

    def test_unknown_ending_keeps_both(self):
        self.assertEqual(rooms.josa("title", "을", "를"), "title 을(를)")


if __name__ == "__main__":
    unittest.main()
