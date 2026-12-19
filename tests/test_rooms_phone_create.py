#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""휴대폰(텔레그램)에서 새 작업방 만들기 검사 — 가짜 텔레그램으로만 돕니다(네트워크 없음).

지키는 선을 확인합니다.
1) PC 화면에서 켜지 않은 휴대폰 · 연결 안 된 대화방은 만들지 못합니다.
2) `/새방` 은 미리보기만 보내고, [만들기] 를 눌러야 만들어집니다. 지난 · 오래된 미리보기는 듣지 않습니다.
3) 자동 실행으로 만들기는 휴대폰마다 따로 켜고, '실제 AI 실행 허용' 이 켜져 있을 때만 됩니다.
4) 한 휴대폰에서 한 시간에 만들 수 있는 수에 끝이 있습니다.
5) 켜고 끄는 설정 API 는 이 PC 화면에서만 받습니다(실제 서버).
"""

import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import rooms_telegram  # noqa: E402
import server  # noqa: E402
from rooms import KST, RoomError, RoomStore  # noqa: E402
from rooms_telegram import TelegramRelay, parse_new_room, parse_steps  # noqa: E402
from test_rooms_telegram import PHONE, STRANGER, TOKEN, FakeTelegram  # noqa: E402

PHONE2 = 5550002
READY = {"available": True, "allowed": True}


class ParseTest(unittest.TestCase):
    def test_steps_line(self):
        self.assertEqual(parse_steps("클로드 > 코덱스1"),
                         [{"name": "", "agent": "claude"}, {"name": "", "agent": "codex"}])
        self.assertEqual(parse_steps("기획 클로드, 검토 코덱스 2 → 최종 정리=피클1 -> codex3"),
                         [{"name": "기획", "agent": "claude"}, {"name": "검토", "agent": "codex2"},
                          {"name": "최종 정리", "agent": "pickle1"}, {"name": "", "agent": "codex3"}])
        self.assertEqual(parse_steps("코덱스")[0]["agent"], "codex")          # 숫자 없이 쓰면 코덱스1
        self.assertEqual(parse_steps("CLAUDE")[0]["agent"], "claude")
        for bad in ("", " > ", "제미니", "클로드 > 피클", "기획"):
            with self.subTest(bad=bad), self.assertRaises(RoomError):
                parse_steps(bad)

    def test_new_room_text(self):
        spec = parse_new_room("  행사   안내문 \n\n단계: 클로드 > 피클2\n승인： 자동\n\n첫 줄\n단계: 이 줄은 요청 글\n")
        self.assertEqual(spec["title"], "행사 안내문")
        self.assertEqual([s["agent"] for s in spec["steps"]], ["claude", "pickle2"])
        self.assertEqual(spec["approval"], "auto")
        self.assertEqual(spec["request"], "첫 줄\n단계: 이 줄은 요청 글")
        spec = parse_new_room("제목만")
        self.assertEqual((spec["title"], spec["request"], spec["steps"], spec["approval"]), ("제목만", "", None, "each"))
        self.assertEqual(parse_new_room("제목\n승인: 단계마다\n글")["approval"], "each")
        with self.assertRaises(RoomError):
            parse_new_room("제목\n승인: 가끔\n글")
        with self.assertRaises(RoomError):
            parse_new_room("제목\n단계: 제미니\n글")


class StoreOriginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-origin-"))
        self.store = RoomStore(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_origin_is_kept_in_activity_only_when_given(self):
        self.store.create_room("화면에서", "본문")
        self.store.create_room("휴대폰에서", "본문", origin="텔레그램 휴대폰 대표 폰")
        first = self.store.detail("r1")["activity"][0]["text"]
        second = self.store.detail("r2")["activity"][0]["text"]
        self.assertEqual(first, "작업방을 만들었어요 (단계마다 승인)")
        self.assertEqual(second, "작업방을 만들었어요 (단계마다 승인) — 텔레그램 휴대폰 대표 폰 에서")
        with self.assertRaises(RoomError):
            self.store.create_room("길다", "본문", origin="가" * 41)

    def test_check_room_uses_the_same_rules_without_creating(self):
        title, request, steps = self.store.check_room("  제목  둘 ", " 본문 ", [{"agent": "claude"}], "auto")
        self.assertEqual((title, request), ("제목 둘", "본문"))
        self.assertEqual((steps[0]["name"], steps[0]["agent"]), ("작업", "claude"))
        for args in (("", "본문"), ("제목", "본문", [{"agent": "gemini"}]), ("제목", "본문", None, "sometimes"),
                     ("가" * 121, "본문"), ("제목", "본문", [])):
            with self.subTest(args=args), self.assertRaises(RoomError):
                self.store.check_room(*args)
        self.assertEqual(self.store.overview()["rooms"], [])


class PhoneCreateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-tg-new-"))
        self.store = RoomStore(self.tmp)
        self.tg = FakeTelegram()
        self.relay = TelegramRelay(self.store, self.tmp, self.tg.factory)
        self.uid = 1
        self.relay.set_token(TOKEN)
        self.pair(PHONE)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ── 도우미 ──
    def push(self, chat_id, text, reply_to=None):
        msg = {"message_id": 9000 + self.uid, "chat": {"id": chat_id, "type": "private", "first_name": "대표 폰"},
               "text": text}
        if reply_to:
            msg["reply_to_message"] = {"message_id": reply_to}
        self.tg.updates.append({"update_id": self.uid, "message": msg})
        self.uid += 1

    def press(self, chat_id, data):
        self.tg.updates.append({"update_id": self.uid, "callback_query": {
            "id": "cb%d" % self.uid, "data": data, "message": {"message_id": 1, "chat": {"id": chat_id}}}})
        self.uid += 1

    def pair(self, chat_id):
        code = self.relay.start_pairing()["pairing"]["code"]
        self.push(chat_id, "/start " + code)
        self.relay.poll(0)

    def key(self, index=0):
        return self.relay.status()["chats"][index]["key"]

    def allow(self, auto=False, index=0):
        self.relay.update_chat(self.key(index), create=True)
        if auto:
            self.relay.update_chat(self.key(index), create_auto=True)

    def say(self, text, chat_id=PHONE, reply_to=None):
        self.push(chat_id, text, reply_to)
        self.relay.poll(0)

    def tap(self, data, chat_id=PHONE):
        self.press(chat_id, data)
        self.relay.poll(0)
        return self.tg.answered[-1].get("text", "")

    def texts(self, chat_id=PHONE):
        return [t for c, t, _ in self.tg.sent if c == chat_id]

    def buttons(self):
        """마지막으로 보낸 메시지의 버튼 — [(글, 값)]."""
        rows = (self.tg.sent[-1][2].get("reply_markup") or {}).get("inline_keyboard", [])
        return [(b["text"], b["callback_data"]) for row in rows for b in row]

    def button(self, label):
        return dict(self.buttons())[label]

    def rooms(self):
        return self.store.overview()["rooms"]

    def saved(self):
        return json.loads((self.tmp / "telegram.json").read_text(encoding="utf-8"))

    def resave(self, doc):
        (self.tmp / "telegram.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    # 1) 켜지 않은 휴대폰은 만들지 못합니다
    def test_off_by_default(self):
        chat = self.relay.status()["chats"][0]
        self.assertEqual((chat["create"], chat["createAuto"]), (False, False))
        self.say("/새방 행사 안내문\n본문")
        self.assertIn("꺼져 있어요", self.texts()[-1])
        self.assertIn("PC 화면", self.texts()[-1])
        self.assertEqual(self.buttons(), [])
        self.assertEqual(self.tap("new:0123abcd:go"), rooms_telegram.NEW_GONE)
        self.assertEqual(self.rooms(), [])

    def test_strangers_and_other_phones_cannot_create(self):
        self.allow()
        self.say("/새방 내 방\n본문")
        go = self.button("만들기")
        before = len(self.tg.sent)
        self.push(STRANGER, "/새방 남의 방\n본문")
        self.press(STRANGER, go)                                         # 연결 안 된 대화방이 버튼 값을 알아도
        self.relay.poll(0)
        self.assertEqual(len(self.tg.sent), before)
        self.assertNotIn("text", self.tg.answered[-1])
        self.pair(PHONE2)                                                # 연결은 됐지만 켜지 않은 다른 휴대폰
        self.assertEqual(self.tap(go, PHONE2), rooms_telegram.NEW_GONE)
        self.say("/새방 둘째 폰 방", PHONE2)
        self.assertIn("꺼져 있어요", self.texts(PHONE2)[-1])
        self.assertEqual(self.rooms(), [])
        self.assertEqual(self.tap(go), "만들었어요")                       # 미리보기를 받은 휴대폰만 만듭니다
        self.assertEqual([r["title"] for r in self.rooms()], ["내 방"])

    # 2) 미리보기 → [만들기]
    def test_preview_then_create(self):
        self.allow()
        self.say("/새방 행사 안내문\n이번 달 행사 안내 글을 써 주세요.")
        self.assertEqual(self.rooms(), [])                               # 버튼을 누르기 전에는 만들지 않습니다
        preview = self.texts()[-1]
        self.assertIn("새 작업방을 만들까요", preview)
        self.assertIn("「행사 안내문」", preview)
        self.assertIn("요청: 이번 달 행사 안내 글을 써 주세요.", preview)
        self.assertIn("단계: 기획(클로드) → 리서치(코덱스1) → 검토(코덱스2) → 최종 정리(피클1)", preview)
        self.assertIn("승인: 단계마다 승인", preview)
        self.assertNotIn("자동 실행", preview)
        self.assertEqual([t for t, _ in self.buttons()], ["만들기", "취소"])
        go = self.button("만들기")
        self.assertEqual(self.tap(go), "만들었어요")
        rooms = self.rooms()
        self.assertEqual(len(rooms), 1)
        room = self.store.detail(rooms[0]["id"])
        self.assertEqual((room["title"], room["request"]), ("행사 안내문", "이번 달 행사 안내 글을 써 주세요."))
        self.assertEqual((room["approval"], room["autoRun"], room["status"]), ("each", False, "running"))
        self.assertEqual([s["agent"] for s in room["steps"]], ["claude", "codex", "codex2", "pickle1"])
        self.assertEqual(room["steps"][0]["status"], "waiting")
        self.assertIn("텔레그램 휴대폰 대표 폰 에서", room["activity"][0]["text"])
        cards = self.store.overview()["cards"]
        self.assertEqual((len(cards), cards[0]["roomId"]), (1, room["id"]))  # PC 기본처럼 칸반 카드도 같이
        done = self.texts()[-1]
        self.assertIn("r1 「행사 안내문」 작업방을 만들었어요 (단계마다 승인)", done)
        self.assertIn("1단계 기획 — 담당 클로드", done)
        self.assertIn("클로드 의 답을 기다려요", done)
        self.assertEqual(self.tap(go), rooms_telegram.NEW_GONE)          # 같은 버튼을 두 번 눌러도 하나만
        self.assertEqual(len(self.rooms()), 1)
        self.assertEqual(self.relay.take_events(), [("작업방 만들기 · 행사 안내문", "텔레그램 휴대폰 …001")])
        self.assertEqual(self.relay.take_events(), [])

    def test_help_and_title_only(self):
        self.allow()
        self.say("/새방")
        self.assertIn("새 작업방 만드는 법", self.texts()[-1])
        self.assertIn("기획 클로드 → 리서치 코덱스1 → 검토 코덱스2 → 최종 정리 피클1", self.texts()[-1])
        self.assertEqual(self.buttons(), [])
        self.say("/도움")
        self.assertIn("/새방 제목", self.texts()[-1])
        self.say("그냥 글")
        self.assertIn("/새방 제목", self.texts()[-1])
        self.say("/new 제목만 있는 방")
        self.assertIn("요청: (제목과 같아요)", self.texts()[-1])
        self.assertEqual(self.tap(self.button("만들기")), "만들었어요")
        room = self.store.detail("r1")
        self.assertEqual((room["title"], room["request"]), ("제목만 있는 방", "제목만 있는 방"))

    def test_steps_and_approval_lines(self):
        self.allow()
        self.say("/새방 안내문\n단계: 기획 클로드 > 코덱스 2, 피클2\n승인: 자동\n본문 첫 줄\n단계: 이 줄은 요청 글")
        preview = self.texts()[-1]
        self.assertIn("단계: 기획(클로드) → 작업(코덱스2) → 작업(피클2)", preview)
        self.assertIn("승인: 자동 진행", preview)
        self.tap(self.button("만들기"))
        room = self.store.detail("r1")
        self.assertEqual([(s["name"], s["agent"]) for s in room["steps"]],
                         [("기획", "claude"), ("작업", "codex2"), ("작업", "pickle2")])
        self.assertEqual(room["approval"], "auto")
        self.assertEqual(room["request"], "본문 첫 줄\n단계: 이 줄은 요청 글")
        self.assertIn("(자동 진행)", self.texts()[-1])

    def test_bad_text_makes_no_preview(self):
        self.allow()
        for text, word in (("/새방 방\n단계: 제미니\n본문", "모르는 담당"),
                           ("/새방 방\n승인: 가끔\n본문", "'승인:'"),
                           ("/새방 " + "가" * 121 + "\n본문", "너무 깁니다"),
                           ("/새방 방\n단계: " + " > ".join(["클로드"] * 9), "단계는 1~8개")):
            with self.subTest(word=word):
                self.say(text)
                self.assertTrue(self.texts()[-1].startswith("⚠️"), self.texts()[-1])
                self.assertIn(word, self.texts()[-1])
                self.assertEqual(self.buttons(), [])
        self.assertEqual(self.saved()["newrooms"], {})
        self.assertEqual(self.rooms(), [])

    def test_first_request_comes_to_the_phone_that_takes_that_agent(self):
        self.allow()
        self.say("/새방 휴대폰 피클에게\n단계: 피클2\n본문")
        self.press(PHONE, self.button("만들기"))
        self.relay.step(0)                                               # 서버가 도는 한 바퀴 — 받고, 새 요청을 보냅니다
        texts = self.texts()
        self.assertTrue(any("곧 이 휴대폰으로 요청 글이 와요" in t for t in texts))
        self.assertTrue(any("작업방 요청 r1 · 1단계 작업 · 담당 피클2" in t for t in texts))

    def test_cancel(self):
        self.allow()
        self.say("/새방 그만둘 방\n본문")
        go, no = self.button("만들기"), self.button("취소")
        self.assertEqual(self.tap(no), "그만뒀어요")
        self.assertIn("그만뒀어요", self.texts()[-1])
        self.assertEqual(self.tap(go), rooms_telegram.NEW_GONE)
        self.assertEqual(self.rooms(), [])

    def test_newer_preview_replaces_the_older_one(self):
        self.allow()
        self.say("/새방 먼저 보낸 방\n본문")
        old = self.button("만들기")
        self.say("/새방 나중에 보낸 방\n본문")
        new = self.button("만들기")
        self.assertNotEqual(old, new)
        self.assertEqual(self.tap(old), rooms_telegram.NEW_GONE)
        self.assertEqual(self.rooms(), [])
        self.assertEqual(self.tap(new), "만들었어요")
        self.assertEqual([r["title"] for r in self.rooms()], ["나중에 보낸 방"])

    def test_preview_expires(self):
        self.allow()
        self.say("/새방 오래 둔 방\n본문")
        go = self.button("만들기")
        doc = self.saved()
        old = datetime.now(KST) - timedelta(minutes=rooms_telegram.NEW_KEEP_MIN + 1)
        doc["newrooms"][str(PHONE)]["at"] = old.isoformat(timespec="seconds")
        self.resave(doc)
        self.assertEqual(self.tap(go), rooms_telegram.NEW_GONE)
        self.assertEqual(self.rooms(), [])
        self.assertEqual(self.saved()["newrooms"], {})

    def test_reply_to_preview_adds_to_the_request(self):
        self.allow()
        self.say("/새방 긴 요청\n첫 문단")
        first = self.button("만들기")
        self.say("둘째 문단", reply_to=self.tg.next_id)                   # 미리보기 메시지에 답장
        preview = self.texts()[-1]
        self.assertIn("새 작업방을 만들까요", preview)
        self.assertIn("첫 문단\n\n둘째 문단", preview)
        self.assertEqual(self.button("만들기"), first)                    # 같은 미리보기가 이어집니다
        with patch.object(rooms_telegram, "NEW_BODY_MAX", 30):
            self.say("가" * 40, reply_to=self.tg.next_id)
        self.assertIn("너무 길어요", self.texts()[-1])
        self.tap(first)
        self.assertEqual(self.store.detail("r1")["request"], "첫 문단\n\n둘째 문단")
        self.say("늦은 답장", reply_to=self.tg.next_id - 1)                # 이미 만든 뒤의 답장
        self.assertEqual(len(self.rooms()), 1)

    def test_long_request_is_cut_only_in_the_preview(self):
        self.allow()
        body = "가" * 1000
        self.say("/새방 긴 글\n" + body)
        preview = self.texts()[-1]
        self.assertIn("가" * rooms_telegram.NEW_PREVIEW + "… (모두 1000자)", preview)
        self.assertNotIn("가" * (rooms_telegram.NEW_PREVIEW + 1), preview)
        self.tap(self.button("만들기"))
        self.assertEqual(self.store.detail("r1")["request"], body)

    # 3) 자동 실행으로 만들기
    def test_auto_run_needs_the_phone_switch(self):
        self.allow()                                                     # 만들기만 켬
        self.relay.auto_state = lambda: READY
        self.say("/새방 자동 방\n본문")
        self.assertEqual([t for t, _ in self.buttons()], ["만들기", "취소"])
        self.assertNotIn("자동 실행", self.texts()[-1])
        forged = self.button("만들기").replace(":go", ":auto")            # 버튼 값을 꾸며 보내도
        self.assertIn("자동 실행으로 만들기가 꺼져", self.tap(forged))
        self.assertEqual(self.rooms(), [])
        self.assertEqual(self.tap(self.button("만들기")), "만들었어요")     # [만들기] 는 자동 실행 없이
        self.assertFalse(self.store.detail("r1")["autoRun"])

    def test_auto_run_needs_the_pc_master_switch(self):
        self.allow(auto=True)
        for state, word in ((None, "돌고 있지 않아요"),
                            (lambda: {"available": False, "allowed": True}, "돌고 있지 않아요"),
                            (lambda: {"available": True, "allowed": False}, "실제 AI 실행 허용"),
                            (lambda: 1 / 0, "돌고 있지 않아요")):
            with self.subTest(word=word):
                self.relay.auto_state = state
                self.say("/새방 자동 방\n본문")
                self.assertEqual([t for t, _ in self.buttons()], ["만들기", "취소"])
                self.assertIn("자동 실행: 지금은 쓸 수 없어요", self.texts()[-1])
                self.assertIn(word, self.texts()[-1])
                note = self.tap(self.button("만들기").replace(":go", ":auto"))
                self.assertIn("지금은 자동 실행을 쓸 수 없어요", note)
                self.assertEqual(self.rooms(), [])

    def test_auto_run_room_from_phone(self):
        self.allow(auto=True)
        self.relay.auto_state = lambda: READY
        self.say("/새방 피클만\n단계: 피클2 > 피클1\n본문")                 # 클로드 · 코덱스가 없으면 버튼도 없음
        self.assertEqual([t for t, _ in self.buttons()], ["만들기", "취소"])
        self.assertNotIn("자동 실행", self.texts()[-1])
        self.say("/새방 뮤즈 방\n단계: 뮤즈\n본문")
        self.assertIn("요금이 발생", self.texts()[-1])
        self.say("/새방 자동 방\n본문")
        self.assertNotIn("뮤즈", self.texts()[-1])
        self.assertEqual([t for t, _ in self.buttons()], ["만들기", "자동 실행으로 만들기", "취소"])
        self.assertIn("구독 사용량", self.texts()[-1])
        self.assertEqual(self.tap(self.button("자동 실행으로 만들기")), "만들었어요")
        room = self.store.detail("r1")
        self.assertTrue(room["autoRun"])
        self.assertIn("자동 실행", room["activity"][0]["text"])
        self.assertIn("(단계마다 승인 · 자동 실행)", self.texts()[-1])
        self.assertIn("Jin 이 클로드를 직접 불러요", self.texts()[-1])
        self.assertEqual(self.store.auto_jobs()[0]["room"], "r1")         # 자동 실행이 집어 갈 일로 잡힙니다
        self.assertEqual(self.relay.take_events(), [("작업방 만들기 · 자동 방", "텔레그램 휴대폰 …001 · 자동 실행")])

    def test_auto_run_message_follows_the_final_consonant(self):
        self.allow(auto=True)
        self.relay.auto_state = lambda: READY
        self.say("/새방 코덱스부터\n단계: 코덱스1 > 클로드\n본문")
        self.assertEqual(self.tap(self.button("자동 실행으로 만들기")), "만들었어요")
        self.assertIn("Jin 이 코덱스1을 직접 불러요", self.texts()[-1])   # '코덱스1 을(를)' 이 아니라
        self.assertNotIn("을(를)", "\n".join(self.texts()))

    def test_switches_are_checked_again_when_the_button_is_pressed(self):
        self.allow(auto=True)
        self.relay.auto_state = lambda: READY
        self.say("/새방 그사이 꺼진 방\n본문")
        go, auto = self.button("만들기"), self.button("자동 실행으로 만들기")
        self.relay.auto_state = lambda: {"available": True, "allowed": False}   # PC 에서 실제 AI 실행을 끔
        self.assertIn("지금은 자동 실행을 쓸 수 없어요", self.tap(auto))
        self.relay.auto_state = lambda: READY
        self.relay.update_chat(self.key(), create_auto=False)                   # 그 휴대폰의 자동 실행 허용을 끔
        self.assertIn("자동 실행으로 만들기가 꺼져", self.tap(auto))
        self.assertEqual(self.rooms(), [])
        self.relay.update_chat(self.key(), create=False)                        # 만들기까지 끔 — 미리보기도 사라집니다
        self.assertEqual(self.saved()["newrooms"], {})
        self.assertEqual(self.tap(go), rooms_telegram.NEW_GONE)
        self.assertEqual(self.rooms(), [])

    def test_switch_turned_off_keeps_a_stale_preview_from_working(self):
        self.allow()
        self.say("/새방 방\n본문")
        go = self.button("만들기")
        preview_id = self.tg.next_id
        doc = self.saved()                                               # 파일에서 스위치만 꺼진 꼴(미리보기는 남음)
        doc["chats"][0]["create"] = False
        self.resave(doc)
        self.assertIn("꺼져 있어요", self.tap(go))
        self.say("더 붙일 글", reply_to=preview_id)
        self.assertIn("꺼져 있어요", self.texts()[-1])
        self.assertEqual(self.rooms(), [])

    # 4) 한 시간에 만들 수 있는 수
    def test_hourly_limit_per_phone(self):
        self.allow()
        with patch.object(rooms_telegram, "NEW_PER_HOUR", 2):
            for i in range(2):
                self.say("/새방 방 %d\n본문" % i)
                self.assertEqual(self.tap(self.button("만들기")), "만들었어요")
            self.say("/새방 셋째 방\n본문")
            go = self.button("만들기")
            self.assertIn("한 시간에 2개까지", self.tap(go))
            self.assertEqual(len(self.rooms()), 2)
            doc = self.saved()                                           # 한 시간이 지나면 다시 됩니다
            old = (datetime.now(KST) - timedelta(minutes=61)).isoformat(timespec="seconds")
            doc["chats"][0]["made"] = [old, old]
            self.resave(doc)
            self.assertEqual(self.tap(go), "만들었어요")
        self.assertEqual(len(self.rooms()), 3)
        self.assertEqual(len(self.saved()["chats"][0]["made"]), 1)        # 지난 기록은 버립니다

    def test_store_limits_still_apply(self):
        self.allow()
        self.say("/새방 방\n본문")
        with patch("rooms.MAX_ROOMS", 0):
            self.assertIn("작업방이 너무 많습니다", self.tap(self.button("만들기")))
        self.assertEqual(self.rooms(), [])
        self.assertEqual(self.tap(self.button("만들기")), "만들었어요")     # 미리보기는 남아 있어 다시 누를 수 있습니다

    # 설정 규칙
    def test_update_chat_rules(self):
        key = self.key()
        for bad in ("yes", 1, 0, [], {}):
            with self.subTest(bad=bad):
                with self.assertRaises(RoomError):
                    self.relay.update_chat(key, create=bad)
                with self.assertRaises(RoomError):
                    self.relay.update_chat(key, create_auto=bad)
        with self.assertRaises(RoomError) as ctx:                        # 만들기를 켜지 않고 자동 실행만 켤 수는 없음
            self.relay.update_chat(key, create_auto=True)
        self.assertEqual((ctx.exception.code, ctx.exception.status), ("create_off", 409))
        st = self.relay.update_chat(key, create=True, create_auto=True)["chats"][0]
        self.assertEqual((st["create"], st["createAuto"]), (True, True))
        st = self.relay.update_chat(key, approvals=False)["chats"][0]    # 다른 설정을 바꿔도 그대로
        self.assertEqual((st["create"], st["createAuto"], st["approvals"]), (True, True, False))
        st = self.relay.update_chat(key, create=False)["chats"][0]       # 만들기를 끄면 자동 실행 허용도 꺼짐
        self.assertEqual((st["create"], st["createAuto"]), (False, False))
        st = self.relay.update_chat(key, create=True)["chats"][0]
        self.assertEqual((st["create"], st["createAuto"]), (True, False))

    def test_status_shows_no_chat_id_or_history(self):
        self.allow()
        self.say("/새방 방\n본문")
        self.tap(self.button("만들기"))
        st = self.relay.status()
        self.assertNotIn(str(PHONE), json.dumps(st, ensure_ascii=False))
        self.assertNotIn("made", st["chats"][0])
        self.assertNotIn("newrooms", st)

    def test_removing_phone_or_changing_bot_drops_previews(self):
        self.allow()
        self.say("/새방 방\n본문")
        self.assertIn(str(PHONE), self.saved()["newrooms"])
        self.relay.remove_chat(self.key())
        self.assertEqual(self.saved()["newrooms"], {})
        self.pair(PHONE)
        self.allow()
        self.say("/새방 방\n본문")
        self.relay.set_token("987654321:" + "B" * 35)                     # 다른 봇으로 바꾸면 미리보기도 비움
        self.assertEqual(self.saved()["newrooms"], {})
        self.say("/새방 방\n본문")
        self.relay.clear_token()
        self.assertEqual(self.saved()["newrooms"], {})

    def test_old_settings_file_without_new_keys(self):
        doc = self.saved()                                               # 이 기능 전에 저장된 파일 꼴
        doc.pop("newrooms", None)
        for chat in doc["chats"]:
            chat.pop("create", None)
            chat.pop("createAuto", None)
        self.resave(doc)
        chat = self.relay.status()["chats"][0]
        self.assertEqual((chat["create"], chat["createAuto"]), (False, False))
        self.say("/새방 방\n본문")
        self.assertIn("꺼져 있어요", self.texts()[-1])
        self.allow()
        self.say("/새방 방\n본문")
        self.assertEqual(self.tap(self.button("만들기")), "만들었어요")

    def test_server_loop_hands_events_to_the_log(self):
        self.allow()
        self.push(PHONE, "/새방 로그에 남을 방\n본문")
        self.relay.poll(0)
        self.press(PHONE, self.button("만들기"))
        seen, stop = [], threading.Event()
        t = threading.Thread(target=rooms_telegram.run_forever,
                             args=(self.relay, stop, None, lambda title, detail: seen.append((title, detail))),
                             daemon=True)
        t.start()
        deadline = time.time() + 10
        while time.time() < deadline and not seen:
            time.sleep(0.02)
        stop.set()
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(seen, [("작업방 만들기 · 로그에 남을 방", "텔레그램 휴대폰 …001")])


class ServerWiringTest(unittest.TestCase):
    def test_relay_asks_the_server_whether_auto_run_can_be_used(self):
        self.assertIsNotNone(server.TELEGRAM)
        self.assertIs(server.TELEGRAM.auto_state, server.rooms_auto_view)
        view = server.rooms_auto_view()
        self.assertIn("available", view)
        self.assertIn("allowed", view)
        self.assertFalse(view["available"])                              # 검사에서는 자동 실행 스레드가 돌지 않습니다
        self.assertEqual(server.TELEGRAM._auto_ready()[0], False)


class PhoneCreateApiTest(unittest.TestCase):
    """실제 서버 — 휴대폰마다 켜고 끄는 설정은 /api/telegram 으로만, 이 PC 화면에서만 바꿉니다."""

    @classmethod
    def setUpClass(cls):
        import test_api
        cls.tmp = Path(tempfile.mkdtemp(prefix="jin-tg-new-api-"))
        cls.base = test_api.make_copy(cls.tmp)
        # 텔레그램에 닿지 않게 토큰 없이, 연결된 휴대폰 한 대만 미리 적어 둡니다.
        (cls.base / "data" / "telegram.json").write_text(json.dumps({
            "token": "", "chats": [{"id": PHONE, "name": "대표 폰", "agents": ["pickle2"], "approvals": True,
                                    "pairedAt": "2026-12-01T09:00:00+09:00"}]}, ensure_ascii=False), encoding="utf-8")
        cls.srv = test_api.ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def chat(self, **body):
        body.update({"action": "chat", "key": self.key})
        return self.srv.json("/api/telegram", "POST", body)

    def test_switches_over_the_api(self):
        s, doc = self.srv.json("/api/telegram")
        self.assertEqual(s, 200, doc)
        self.assertNotIn(str(PHONE), json.dumps(doc, ensure_ascii=False))
        first = doc["chats"][0]
        self.assertEqual((first["create"], first["createAuto"]), (False, False))
        type(self).key = first["key"]

        s, doc = self.chat(createAuto=True)
        self.assertEqual((s, doc.get("error")), (409, "create_off"), doc)
        for bad in ("yes", 1):
            with self.subTest(bad=bad):
                s, doc = self.chat(create=bad)
                self.assertEqual((s, doc.get("error")), (400, "bad_create"), doc)
                s, doc = self.chat(createAuto=bad)
                self.assertEqual((s, doc.get("error")), (400, "bad_create"), doc)
        s, doc = self.chat(create=True)
        self.assertEqual(s, 200, doc)
        self.assertEqual((doc["chats"][0]["create"], doc["chats"][0]["createAuto"]), (True, False))
        s, doc = self.chat(createAuto=True)
        self.assertEqual((doc["chats"][0]["create"], doc["chats"][0]["createAuto"]), (True, True))
        s, doc = self.chat(approvals=False)                               # 다른 설정만 바꾸면 그대로 둡니다
        self.assertEqual((doc["chats"][0]["create"], doc["chats"][0]["createAuto"]), (True, True))
        s, doc = self.chat(create=False)
        self.assertEqual((doc["chats"][0]["create"], doc["chats"][0]["createAuto"]), (False, False))

        # 다른 사이트 · 다른 주소에서 온 요청은 켜지 못합니다
        for headers in ({"Origin": "http://evil.example"}, {"Host": "example.invalid:%d" % self.srv.port}):
            with self.subTest(headers=headers):
                s, doc = self.srv.json("/api/telegram", "POST", {"action": "chat", "key": self.key, "create": True},
                                       headers=headers)
                self.assertEqual(s, 403, doc)
        s, doc = self.srv.json("/api/telegram")
        self.assertFalse(doc["chats"][0]["create"])
        status, _ = self.srv.get("/data/telegram.json")
        self.assertIn(status, (403, 404))


if __name__ == "__main__":
    unittest.main(verbosity=2)
