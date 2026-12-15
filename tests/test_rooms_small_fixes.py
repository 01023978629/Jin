#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12/15 PC 시험에서 본 자잘한 것 — 이름 없는 단계 · '없는 작업방입니다' 띄어쓰기 · 휴대폰 답 조각 잇기."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import rooms  # noqa: E402
import rooms_telegram  # noqa: E402
from rooms import RoomError  # noqa: E402
from rooms_telegram import joiner, join_parts  # noqa: E402


class SmallFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = rooms.RoomStore(Path(self.tmp.name))

    def test_unnamed_step_is_not_doubled(self):
        view = self.store.create_room("방", "본문", [{"agent": "pickle2"}, {"name": "검토", "agent": "codex2"}])
        self.assertEqual([s["name"] for s in view["steps"]], ["작업", "검토"])
        self.assertFalse(any("단계 단계" in a["text"] for a in self.store.detail(view["id"])["activity"]))

    def test_not_found_message_spacing(self):
        with self.assertRaises(RoomError) as cm:
            self.store.detail("r99")
        self.assertEqual(cm.exception.message, "없는 작업방입니다: r99")


class JoinParts(unittest.TestCase):
    def test_separate_replies_keep_blank_line(self):
        self.assertEqual(join_parts(["첫째 답", "둘째 답"]), "첫째 답\n\n둘째 답")
        self.assertEqual(join_parts(["하나"]), "하나")
        self.assertEqual(join_parts([]), "")

    def test_app_split_long_message(self):
        hard = "가" * 4096                               # 글자 수로 딱 끊긴 조각 → 그대로 붙임
        self.assertEqual(join_parts([hard, "나머지"]), hard + "나머지")
        soft = "가" * 3500                               # 줄 · 띄어쓰기에서 나뉜 긴 조각 → 줄바꿈 하나
        self.assertEqual(join_parts([soft, "다음 문단"]), soft + "\n다음 문단")
        self.assertEqual(join_parts([soft, hard, "끝"]), soft + "\n" + hard + "끝")

    def test_counts_like_telegram(self):
        emoji = "✅" * 10 + "😀" * 2048                    # 😀 은 텔레그램이 둘로 셉니다 → 4106
        self.assertEqual(joiner(rooms_telegram._u16(emoji)), "")
        self.assertEqual(joiner(2999), "\n\n")
        self.assertEqual(joiner(3000), "\n")


if __name__ == "__main__":
    unittest.main()
