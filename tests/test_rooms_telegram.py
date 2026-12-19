#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""작업방 ↔ 텔레그램 중계 검사 — 가짜 텔레그램으로만 돕니다(네트워크 없음)."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import rooms_telegram  # noqa: E402
from rooms import RoomError, RoomStore  # noqa: E402
from rooms_telegram import TelegramRelay, chunks  # noqa: E402

TOKEN = "123456789:" + "A" * 35
PHONE = 5550001
STRANGER = 777


class FakeTelegram:
    def __init__(self):
        self.sent = []          # (chat_id, text, params)
        self.updates = []
        self.answered = []
        self.next_id = 100
        self.fail = False

    def factory(self, token):
        self.token = token
        return self.call

    def call(self, method, params, timeout=30):
        if self.fail:
            raise rooms_telegram.TelegramError("텔레그램에 닿지 못했습니다 (URLError)")
        if method == "getMe":
            return {"id": 1, "username": "manmul_jin_bot"}
        if method == "sendMessage":
            self.next_id += 1
            self.sent.append((params["chat_id"], params["text"], params))
            return {"message_id": self.next_id}
        if method == "getUpdates":
            ups = [u for u in self.updates if u["update_id"] >= params.get("offset", 0)]
            self.updates = []
            return ups
        if method == "answerCallbackQuery":
            self.answered.append(params)
            return True
        raise AssertionError(method)


class TelegramRelayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-tg-"))
        self.store = RoomStore(self.tmp)
        self.tg = FakeTelegram()
        self.relay = TelegramRelay(self.store, self.tmp, self.tg.factory)
        self.uid = 1

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def push(self, chat_id, text, reply_to=None, chat_type="private"):
        msg = {"message_id": 9000 + self.uid, "chat": {"id": chat_id, "type": chat_type, "first_name": "대표 폰"}, "text": text}
        if reply_to:
            msg["reply_to_message"] = {"message_id": reply_to}
        self.tg.updates.append({"update_id": self.uid, "message": msg})
        self.uid += 1

    def press(self, chat_id, data):
        self.tg.updates.append({"update_id": self.uid, "callback_query": {
            "id": "cb%d" % self.uid, "data": data, "message": {"message_id": 1, "chat": {"id": chat_id}}}})
        self.uid += 1

    def pair(self):
        self.relay.set_token(TOKEN)
        code = self.relay.start_pairing()["pairing"]["code"]
        self.push(PHONE, "/start " + code)
        self.relay.poll(0)

    def texts(self, chat_id=PHONE):
        return [t for c, t, _ in self.tg.sent if c == chat_id]

    def test_attachment_never_relayed(self):
        self.pair()
        docs = [dict(name="sample.txt", text="SAMPLE-ONLY", chars=11, truncated=False)]
        room = self.store.create_room("자료", steps=[dict(name="검토", agent="pickle2")], attachments=docs)
        rid = room["id"]
        self.assertTrue(room["pcOnly"])
        self.assertEqual(0, self.relay.sync_outbox())
        with self.assertRaises(RoomError):
            self.relay.store.request_text(rid, 1)
        self.store.submit_answer(rid, "SAMPLE-ONLY")
        self.assertEqual(0, self.relay.sync_outbox())
        with self.assertRaises(RoomError):
            self.relay.store.approve(rid)
        self.store.approve(rid)
        self.assertEqual(0, self.relay.sync_outbox())
        self.assertEqual([], self.relay.store.answered_rooms())
        with self.assertRaises(RoomError):
            self.relay.store.answer(rid)
        self.assertNotIn("SAMPLE-ONLY", str(self.tg.sent))

    def test_token_is_validated_and_never_shown(self):
        with self.assertRaises(RoomError):
            self.relay.set_token("not-a-token")
        st = self.relay.set_token(TOKEN)
        self.assertEqual(st["bot"], "manmul_jin_bot")
        self.assertNotIn(TOKEN, str(st))
        self.assertTrue(self.relay.configured())
        self.assertFalse(self.relay.clear_token()["configured"])

    def test_pairing_needs_code_and_ignores_strangers(self):
        self.relay.set_token(TOKEN)
        code = self.relay.start_pairing()["pairing"]["code"]
        self.push(STRANGER, "/start 000000" if code != "000000" else "/start 111111")
        self.push(STRANGER, "/목록")
        self.push(PHONE, "/start " + code, chat_type="group")
        self.relay.poll(0)
        self.assertEqual(self.relay.status()["chats"], [])
        self.assertEqual(self.texts(STRANGER), [])
        self.push(PHONE, "/start " + code)
        self.relay.poll(0)
        st = self.relay.status()
        self.assertEqual(len(st["chats"]), 1)
        self.assertEqual(st["chats"][0]["agents"], ["pickle2", "pickle3", "pickle4"])
        self.assertIsNone(st["pairing"])
        self.assertNotIn(str(PHONE), str(st))

    def test_request_answer_register_and_approve_from_phone(self):
        self.pair()
        self.store.create_room("안내문", "행사 안내 글", [{"name": "리서치", "agent": "pickle2"},
                                                     {"name": "최종 정리", "agent": "claude"}])
        self.assertEqual(self.relay.sync_outbox(), 1)
        self.assertEqual(self.relay.sync_outbox(), 0)                    # 두 번 보내지 않음
        head_id = 100 + len(self.tg.sent) - 1                            # 머리글 메시지 id
        self.assertIn("r1 · 1단계 리서치 · 담당 피클2", self.texts()[-2])
        self.assertIn("행사 안내 글", self.texts()[-1])
        self.push(PHONE, "첫째 줄 답", reply_to=head_id)
        self.push(PHONE, "둘째 줄 답", reply_to=head_id + 1)
        self.relay.poll(0)
        self.assertIn("답 2개", self.texts()[-1])
        self.press(PHONE, "reg:r1:1")
        self.relay.step(0)
        room = self.store.detail("r1")
        self.assertEqual(room["outputs"][0]["text"], "첫째 줄 답\n\n둘째 줄 답")
        self.assertEqual(room["outputs"][0]["via"], "telegram")
        self.assertEqual(room["steps"][0]["status"], "review")
        self.assertTrue(any("승인 대기 r1" in t for t in self.texts()))
        self.press(PHONE, "apv:r1:1")
        self.relay.poll(0)
        room = self.store.detail("r1")
        self.assertEqual(room["current"], 2)
        self.press(PHONE, "apv:r1:1")                                     # 같은 승인 두 번은 막힘
        self.relay.poll(0)
        self.assertEqual(self.tg.answered[-1]["text"], "이미 처리된 승인이에요")

    def test_reply_to_review_is_revision(self):
        self.pair()
        self.store.create_room("수정", "본문", [{"name": "기획", "agent": "claude"}])
        self.store.submit_answer("r1", "초안", 1)
        self.relay.sync_outbox()
        review_id = 100 + len(self.tg.sent)
        self.push(PHONE, "더 짧게 써 주세요", reply_to=review_id)
        self.relay.step(0)
        room = self.store.detail("r1")
        self.assertEqual(room["steps"][0]["status"], "waiting")
        self.assertEqual(room["messages"][-1]["text"], "더 짧게 써 주세요")

    def test_agent_routing_and_commands(self):
        self.pair()
        key = self.relay.status()["chats"][0]["key"]
        self.relay.update_chat(key, agents=["pickle3"], approvals=False)
        self.store.create_room("A", "본문", [{"name": "기획", "agent": "pickle2"}])
        self.store.create_room("B", "본문", [{"name": "기획", "agent": "pickle3"}])
        before = len(self.tg.sent)
        self.relay.sync_outbox()
        sent = self.texts()[before:]
        self.assertTrue(any("r2 · 1단계" in t for t in sent))
        self.assertFalse(any("r1 · 1단계" in t for t in sent))
        self.push(PHONE, "/목록")
        self.push(PHONE, "/수정 r9 x")
        self.push(PHONE, "그냥 글")
        self.relay.poll(0)
        self.assertIn("답 기다리는 요청 2", self.texts()[-3])
        self.assertTrue(self.texts()[-2].startswith("⚠️"))
        self.assertIn("답장", self.texts()[-1])
        with self.assertRaises(RoomError):
            self.relay.update_chat(key, agents=["gemini"])

    def test_failed_send_is_retried_and_error_kept(self):
        self.pair()
        self.store.create_room("재시도", "본문", [{"name": "기획", "agent": "pickle2"}])
        self.tg.fail = True
        with self.assertRaises(rooms_telegram.TelegramError):
            self.relay.sync_outbox()
        self.tg.fail = False
        self.assertEqual(self.relay.sync_outbox(), 1)

    def test_chunks(self):
        text = "\n".join("줄 %d " % i + "가" * 200 for i in range(60))
        parts = chunks(text, 1000)
        self.assertTrue(all(len(p) <= 1000 for p in parts))
        self.assertEqual("\n".join(parts), text)
        self.assertEqual(chunks(""), [""])


if __name__ == "__main__":
    unittest.main()
