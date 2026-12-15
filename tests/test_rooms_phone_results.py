#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""휴대폰(텔레그램)에서 결과 받기 검사 — 가짜 텔레그램으로만 돕니다(네트워크 없음).

지키는 선을 확인합니다.
1) 작업방이 모든 단계를 마치면 결과 받기를 켠 휴대폰으로 알림이 한 번 갑니다. 알림에는 답 앞부분만 싣습니다.
2) 답 전체는 휴대폰에서 달라고 할 때만(`/결과` · 버튼) 보내고, 긴 답은 몇 개씩 나눠 [이어서 받기]로 잇습니다.
3) 끈 휴대폰 · 연결 안 된 대화방에는 알림도 답도 가지 않습니다.
4) 지난 일을 몰아 보내지 않습니다 — 기능을 처음 쓴 때 · 연결한 때 · 켠 때보다 전에 끝난 방, 24시간 넘은 방.
5) 켜고 끄는 설정 API 는 이 PC 화면에서만 받습니다(실제 서버).
"""

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import rooms  # noqa: E402
import rooms_telegram  # noqa: E402
from rooms import KST, RoomError, RoomStore  # noqa: E402
from rooms_telegram import (DONE_PREVIEW, RESULT_PARTS, RESULT_USAGE, RESULTS_OFF, TelegramError,  # noqa: E402
                            TelegramRelay, _u16, chunks)
from test_rooms_followups import PickyTelegram  # noqa: E402
from test_rooms_telegram import PHONE, STRANGER, TOKEN, FakeTelegram  # noqa: E402

PHONE2 = 5550002
ONE_STEP = [{"name": "기획", "agent": "claude"}]
TWO_STEPS = [{"name": "기획", "agent": "claude"}, {"name": "정리", "agent": "codex"}]


def ago(**delta):
    return (datetime.now(KST) - timedelta(**delta)).isoformat(timespec="seconds")


class ChunksTest(unittest.TestCase):
    def test_plain_text_is_split_at_line_ends(self):
        text = "\n".join("줄 %d " % i + "가" * 200 for i in range(60))
        parts = chunks(text, 1000)
        self.assertTrue(all(len(p) <= 1000 for p in parts))
        self.assertEqual("\n".join(parts), text)
        self.assertEqual(chunks(""), [""])

    def test_length_is_counted_the_way_telegram_counts(self):
        self.assertEqual((_u16("가나다"), _u16("😀"), _u16("가😀a")), (3, 2, 4))
        text = "\n".join("😀" * 300 for _ in range(10))                   # 줄마다 텔레그램 길이 600
        parts = chunks(text, 1000)
        self.assertEqual(len(parts), 10)
        self.assertTrue(all(_u16(p) <= 1000 for p in parts))
        self.assertEqual("\n".join(parts), text)
        long_line = "😀" * 1200                                           # 한 줄이 길이 2400
        parts = chunks(long_line, 1000)
        self.assertEqual([_u16(p) for p in parts], [1000, 1000, 400])
        self.assertEqual("".join(parts), long_line)
        self.assertEqual(chunks("😀😀", 1), ["😀", "😀"])                  # 한 글자가 size 보다 길어도 멈추지 않음

    def test_no_empty_piece_when_a_line_fits_exactly(self):
        # 길이가 꼭 size 의 배수인 줄이 있으면 빈 조각이 나와 텔레그램이 '빈 메시지' 로 거절하던 일을 막습니다.
        for text in ("가" * 1000, "가" * 2000, "앞\n" + "가" * 1000, "가" * 1000 + "\n뒤", "가" * 3000 + "\n" + "나" * 1000):
            with self.subTest(length=len(text)):
                parts = chunks(text, 1000)
                self.assertTrue(all(parts), parts)
                self.assertTrue(all(len(p) <= 1000 for p in parts))
                self.assertEqual("".join(parts).replace("\n", ""), text.replace("\n", ""))


class StoreAnswerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-answer-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = RoomStore(self.tmp)

    def test_latest_answer_and_answer_of_one_step(self):
        self.store.create_room("안내문", "본문", TWO_STEPS)
        with self.assertRaises(RoomError) as ctx:
            self.store.answer("r1")
        self.assertEqual((ctx.exception.code, ctx.exception.status), ("no_answer", 404))
        self.store.submit_answer("r1", "기획 초안", 1)
        got = self.store.answer("r1")
        self.assertEqual((got["room"], got["title"], got["step"], got["stepName"], got["agentName"], got["text"]),
                         ("r1", "안내문", 1, "기획", "클로드", "기획 초안"))
        self.assertEqual((got["status"], got["statusLabel"], got["steps"], got["others"]), ("running", "승인 대기", 2, []))
        self.store.revise("r1", "더 짧게")
        self.store.submit_answer("r1", "기획 고친 글", 1)
        self.assertEqual(self.store.answer("r1", 1)["text"], "기획 고친 글")     # 같은 단계는 가장 늦게 온 답
        self.store.approve("r1")
        self.store.submit_answer("r1", "최종본", 2)
        self.assertEqual(self.store.answer("r1")["text"], "최종본")              # 승인 전이어도 가장 늦게 온 답
        self.store.approve("r1")
        got = self.store.answer("r1")
        self.assertEqual((got["step"], got["agentName"], got["text"], got["status"], got["statusLabel"], got["others"]),
                         (2, "코덱스1", "최종본", "done", "완료", [1]))
        self.assertEqual(self.store.answer("r1", 1)["others"], [2])
        for room, step, code in (("r1", 3, "no_answer"), ("r9", None, "not_found"), ("../x", None, "bad_id")):
            with self.subTest(room=room, step=step), self.assertRaises(RoomError) as ctx:
                self.store.answer(room, step)
            self.assertEqual(ctx.exception.code, code)

    def test_answered_rooms_latest_first(self):
        for title in ("첫째", "둘째", "셋째", "답 없는 방"):
            self.store.create_room(title, "본문", ONE_STEP)
        self.assertEqual(self.store.answered_rooms(), [])
        for room, at in (("r2", "2026-12-15T09:00:00+09:00"), ("r1", "2026-12-15T09:05:00+09:00"),
                         ("r3", "2026-12-15T09:03:00+09:00")):
            with patch.object(rooms, "now_iso", return_value=at):
                self.store.submit_answer(room, "답", 1)
        self.store.set_state("r3", "stop")
        got = self.store.answered_rooms()
        self.assertEqual([(r["room"], r["title"], r["statusLabel"]) for r in got],
                         [("r1", "첫째", "승인 대기"), ("r3", "셋째", "중단"), ("r2", "둘째", "승인 대기")])
        self.assertEqual([r["room"] for r in self.store.answered_rooms(2)], ["r1", "r3"])

    def test_finished_rooms_only_done_ones_with_a_preview(self):
        self.store.create_room("끝난 방", "본문", ONE_STEP, "auto")
        self.store.create_room("도는 방", "본문", ONE_STEP)
        self.store.create_room("중단한 방", "본문", ONE_STEP)
        self.store.submit_answer("r1", "가" * 700, 1)
        self.store.submit_answer("r2", "나" * 700, 1)
        self.store.submit_answer("r3", "다" * 700, 1)
        self.store.set_state("r3", "stop")
        fins = self.store.finished_rooms()
        self.assertEqual([f["room"] for f in fins], ["r1"])
        fin = fins[0]
        self.assertEqual((fin["title"], fin["steps"], fin["step"], fin["stepName"], fin["agentName"], fin["length"]),
                         ("끝난 방", 1, 1, "기획", "클로드", 700))
        self.assertEqual(fin["preview"], "가" * 600)
        self.assertNotIn("text", fin)                                    # 알림에는 답 전체를 싣지 않습니다
        self.assertEqual(self.store.finished_rooms(fin["doneAt"]), fins)  # 꼭 그때 끝난 방은 들어갑니다
        self.assertEqual(self.store.finished_rooms("9999"), [])
        review = self.store.pending_reviews()[0]
        self.assertEqual((review["room"], review["length"], len(review["preview"])), ("r2", 700, 600))


class PhoneResultsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-tg-result-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = RoomStore(self.tmp)
        self.tg = PickyTelegram()
        self.relay = TelegramRelay(self.store, self.tmp, self.tg.factory)
        self.now = [1000.0]
        self.relay.clock = lambda: self.now[0]
        self.uid = 1
        self.relay.set_token(TOKEN)
        self.pair(PHONE)

    # ── 도우미 ──
    def push(self, chat_id, text, name="대표 폰"):
        chat = {"id": chat_id, "type": "private"}
        if name:
            chat["first_name"] = name
        self.tg.updates.append({"update_id": self.uid, "message": {"message_id": 9000 + self.uid, "chat": chat,
                                                                   "text": text}})
        self.uid += 1

    def press(self, chat_id, data):
        self.tg.updates.append({"update_id": self.uid, "callback_query": {
            "id": "cb%d" % self.uid, "data": data, "message": {"message_id": 1, "chat": {"id": chat_id}}}})
        self.uid += 1

    def pair(self, chat_id, name="대표 폰"):
        code = self.relay.start_pairing()["pairing"]["code"]
        self.push(chat_id, "/start " + code, name)
        self.relay.poll(0)

    def key(self, index=0):
        return self.relay.status()["chats"][index]["key"]

    def say(self, text, chat_id=PHONE):
        """보내고, 그 뒤로 그 휴대폰에 온 글을 돌려줍니다."""
        before = len(self.tg.sent)
        self.push(chat_id, text)
        self.relay.poll(0)
        return [t for c, t, _ in self.tg.sent[before:] if c == chat_id]

    def tap(self, data, chat_id=PHONE):
        self.press(chat_id, data)
        self.relay.poll(0)
        return self.tg.answered[-1].get("text", "")

    def texts(self, chat_id=PHONE):
        return self.tg.texts(chat_id)

    def done(self, chat_id=PHONE):
        return [t for t in self.texts(chat_id) if t.startswith("🏁")]

    def buttons(self, index=-1):
        rows = (self.tg.sent[index][2].get("reply_markup") or {}).get("inline_keyboard", [])
        return [(b["text"], b["callback_data"]) for row in rows for b in row]

    def button(self, label, index=-1):
        return dict(self.buttons(index))[label]

    def finish(self, text="최종본", title="안내문", steps=ONE_STEP):
        """자동 진행 작업방을 만들어 모든 단계에 답을 넣습니다 — 마친 작업방의 id."""
        room = self.store.create_room(title, "본문", steps, "auto")["id"]
        for no in range(1, len(steps) + 1):
            self.store.submit_answer(room, text if no == len(steps) else "%d단계 답" % no, no)
        self.assertEqual(self.store.detail(room)["status"], "done")
        return room

    def saved(self):
        return json.loads((self.tmp / "telegram.json").read_text(encoding="utf-8"))

    def resave(self, doc):
        (self.tmp / "telegram.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def backdate(self, **delta):
        """휴대폰을 연결한 때와 이 기능을 처음 쓴 때를 옛날로 돌립니다(기본 한 시간 전)."""
        doc = self.saved()
        old = ago(**(delta or {"hours": 1}))
        doc["doneFrom"] = old
        for chat in doc["chats"]:
            chat["pairedAt"] = old
            chat.pop("resultsFrom", None)
        self.resave(doc)

    def age(self, room_id, **delta):
        """그 작업방이 끝난 때를 옛날로 돌립니다."""
        path = self.tmp / "rooms.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        for room in doc["rooms"]:
            if room["id"] == room_id:
                room["doneAt"] = ago(**delta)
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    # 1) 완료 알림
    def test_done_notice_comes_once_and_a_short_answer_is_whole(self):
        self.finish("짧은 최종본")
        self.assertEqual(self.relay.sync_outbox(), 1)
        note = self.texts()[-1]
        self.assertTrue(note.startswith("🏁 r1 「안내문」 작업을 마쳤어요 (1단계)."), note)
        self.assertIn("마지막 답 — 1단계 기획 (클로드) · 6자\n짧은 최종본", note)
        self.assertNotIn("…", note)
        self.assertEqual(self.buttons(), [])                             # 다 실렸으면 버튼이 없습니다
        self.assertEqual(self.relay.sync_outbox(), 0)                    # 두 번 알리지 않음
        self.assertEqual(len(self.done()), 1)

    def test_done_notice_carries_only_the_head_of_a_long_answer(self):
        text = "\n".join("%d번째 줄 " % i + "가" * 80 for i in range(1, 31))
        self.finish(text, steps=TWO_STEPS)
        self.relay.sync_outbox()
        note = self.texts()[-1]
        self.assertTrue(note.startswith("🏁 r1 「안내문」 작업을 마쳤어요 (2단계)."), note)
        self.assertIn("마지막 답 — 2단계 정리 (코덱스1) · %s자" % format(len(text), ","), note)
        self.assertIn(text[:DONE_PREVIEW] + "…", note)
        self.assertNotIn(text[:DONE_PREVIEW + 1], note)                  # 앞부분만 실립니다
        self.assertIn("/결과 r1 로 답 전체를", note)
        self.assertEqual([label for label, _ in self.buttons()], ["답 전체 받기"])
        before = len(self.tg.sent)
        self.assertEqual(self.tap(self.button("답 전체 받기")), "보냈어요")
        got = self.texts()[before:]
        self.assertEqual(len(got), 1)                                    # 메시지 하나에 들어가면 머리글과 같이
        self.assertTrue(got[0].startswith("📄 r1 「안내문」 · 2단계 정리 (코덱스1) · 완료\n"), got[0])
        self.assertIn("받음 · %s자\n다른 단계 답: /결과 r1 1\n\n" % format(len(text), ","), got[0])
        self.assertTrue(got[0].endswith("\n\n" + text))

    def test_done_after_approval_from_the_phone(self):
        self.store.create_room("승인하는 방", "본문", ONE_STEP)
        self.store.submit_answer("r1", "초안", 1)
        self.relay.sync_outbox()
        self.assertEqual(self.done(), [])                                # 승인 전에는 끝난 게 아닙니다
        self.press(PHONE, self.button("승인 · 마치기"))
        self.relay.step(0)
        self.assertIn("✅ r1 1단계 승인 — 완료", self.texts())
        self.assertEqual(len(self.done()), 1)

    def test_stopped_room_is_not_announced_but_its_answer_can_be_asked_for(self):
        self.store.create_room("중단할 방", "본문", TWO_STEPS, "auto")
        self.store.submit_answer("r1", "1단계 답", 1)
        self.store.set_state("r1", "stop")
        self.assertEqual(self.relay.sync_outbox(), 0)
        got = self.say("/결과 r1")
        self.assertTrue(got[0].startswith("📄 r1 「중단할 방」 · 1단계 기획 (클로드) · 중단\n"), got[0])
        self.assertTrue(got[0].endswith("\n\n1단계 답"))

    # 2) 달라고 할 때만 답 전체
    def test_result_command(self):
        self.assertEqual(self.say("/결과"), ["📄 아직 답을 받은 작업방이 없어요."])
        self.store.create_room("견적 안내", "본문", TWO_STEPS)
        self.assertEqual(self.say("/결과 r1"), ["⚠️ 그 작업방은 아직 받은 답이 없어요"])
        self.store.submit_answer("r1", "기획 글", 1)
        listing = self.say("/결과")[0]
        self.assertIn("· r1 「견적 안내」 — 승인 대기", listing)
        self.assertIn("/결과 r1 — 그 방에 가장 늦게 온 답 전체", listing)
        got = self.say("/결과 r1")
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("📄 r1 「견적 안내」 · 1단계 기획 (클로드) · 승인 대기\n"), got[0])
        self.assertNotIn("다른 단계", got[0])
        self.assertTrue(got[0].endswith("자\n\n기획 글"))
        self.store.approve("r1")
        self.store.submit_answer("r1", "정리 글", 2)
        self.store.approve("r1")
        got = self.say("/결과 1")                                         # 번호만 적어도 됩니다
        self.assertTrue(got[0].startswith("📄 r1 「견적 안내」 · 2단계 정리 (코덱스1) · 완료\n"), got[0])
        self.assertIn("다른 단계 답: /결과 r1 1", got[0])
        self.assertTrue(got[0].endswith("\n\n정리 글"))
        for cmd in ("/결과 R1 1", "/result r1 1", "/결과   r1   1"):
            with self.subTest(cmd=cmd):
                got = self.say(cmd)
                self.assertTrue(got[0].startswith("📄 r1 「견적 안내」 · 1단계 기획 (클로드) · 완료\n"), got[0])
                self.assertIn("다른 단계 답: /결과 r1 2", got[0])
                self.assertTrue(got[0].endswith("\n\n기획 글"))
        for bad in ("/결과 r1 0", "/결과 r1 둘", "/결과 r1 1 2", "/결과 r1 10"):
            with self.subTest(bad=bad):
                self.assertEqual(self.say(bad), ["⚠️ " + RESULT_USAGE])
        self.assertEqual(self.say("/결과 r1 3"), ["⚠️ 그 단계는 아직 받은 답이 없어요"])
        self.assertTrue(self.say("/결과 r9")[0].startswith("⚠️ 없는 작업방"))
        self.assertTrue(self.say("/결과 ../x")[0].startswith("⚠️"))
        self.assertIn("/결과 r1 — 그 방의 답 전체", self.say("/도움")[0])

    def test_result_list_shows_the_ten_latest(self):
        for i in range(1, 13):
            with patch.object(rooms, "now_iso", return_value="2026-12-15T09:%02d:00+09:00" % i):
                self.store.create_room("방 %d" % i, "본문", ONE_STEP)
                self.store.submit_answer("r%d" % i, "답", 1)
        listing = self.say("/결과")[0].split("\n")
        self.assertEqual(listing[0], "📄 답을 받은 작업방 (늦게 온 순서로 10개)")
        self.assertEqual(listing[1], "· r12 「방 12」 — 승인 대기")
        self.assertEqual(listing[10], "· r3 「방 3」 — 승인 대기")
        self.assertNotIn("r2 ", "\n".join(listing[1:11]))
        self.assertIn("/결과 r12 2 — 그 방의 2단계 답", listing)

    def test_long_answer_comes_in_pages(self):
        text = "\n".join("가" * 99 for _ in range(1000))                  # 99,999자
        total = len(chunks(text))
        self.assertEqual(total, 27)
        self.finish(text)
        got = self.say("/결과 r1")
        self.assertEqual(len(got), 1 + RESULT_PARTS)                     # 머리글 + 8개
        self.assertTrue(got[0].startswith("📄 r1 「안내문」 · 1단계 기획 (클로드) · 완료\n"), got[0])
        self.assertTrue(got[0].endswith("받음 · 99,999자\n27개로 나눠 보내요."), got[0])
        pieces = got[1:]
        labels = []
        while self.buttons():
            (label, data), = self.buttons()
            labels.append(label)
            before = len(self.tg.sent)
            self.assertEqual(self.tap(data), "보냈어요")
            pieces += self.texts()[before:]
        self.assertEqual(labels, ["이어서 받기 (9~16/27)", "이어서 받기 (17~24/27)", "이어서 받기 (25~27/27)"])
        self.assertEqual(len(pieces), total)
        for i, piece in enumerate(pieces, 1):
            self.assertTrue(piece.startswith("(%d/%d)\n" % (i, total)), piece[:20])
        self.assertEqual("\n".join(p.split("\n", 1)[1] for p in pieces), text)
        self.assertTrue(all(_u16(t) <= 4096 for t in self.texts()))
        tag = data.rsplit(":", 1)[1]
        self.assertEqual(self.tap("res:r1:1:%d:%s" % (total + 1, tag)), "더 보낼 글이 없어요")
        # 어느 휴대폰이 받아 갔는지는 처음 한 번만 서버 로그에 남깁니다(이어 받기마다 남기지 않음).
        self.assertEqual(self.relay.take_events(), [("답 전체 보내기 · 안내문", "텔레그램 휴대폰 …001 · r1 1단계")])

    def test_head_and_answer_go_apart_when_one_message_cannot_hold_both(self):
        text = "가" * 3800                                                # 조각은 하나지만 머리글과 같이는 못 싣습니다
        self.assertEqual(chunks(text), [text])
        steps = [{"name": "단계 이름 " + "가" * 30, "agent": "claude"} for _ in range(4)]
        self.finish(text, title="제" * 120, steps=steps)
        got = self.say("/결과 r1")
        self.assertEqual(len(got), 2)
        self.assertGreater(_u16(got[0]) + 2 + _u16(text), rooms_telegram.ONE_MESSAGE)
        self.assertTrue(got[0].startswith("📄 r1 「"), got[0])
        self.assertNotIn("나눠 보내요", got[0])
        self.assertEqual(got[1], text)
        self.assertTrue(all(_u16(t) <= 4096 for t in got))

    def test_emoji_answer_stays_inside_the_telegram_limit(self):
        text = "😀" * 5000
        self.finish(text)
        got = self.say("/결과 r1")
        self.assertEqual(len(got), 4)                                    # 머리글 + 3개 (텔레그램 길이 10,000)
        self.assertTrue(all(_u16(t) <= 4096 for t in got))
        self.assertEqual("".join(p.split("\n", 1)[1] for p in got[1:]), text)

    def test_review_notice_offers_the_whole_answer_only_when_it_was_cut(self):
        for i, (length, cut) in enumerate(((10, False), (600, False), (601, True), (1234, True)), 1):
            with self.subTest(length=length):
                room = "r%d" % i
                self.store.create_room("검토 %d" % i, "본문", TWO_STEPS)
                self.store.submit_answer(room, "가" * length, 1)
                self.relay.sync_outbox()
                note = self.texts()[-1]
                self.assertTrue(note.startswith("✅ 승인 대기 %s · 1단계 기획 (클로드)" % room), note)
                labels = [label for label, _ in self.buttons()]
                if not cut:
                    self.assertNotIn("…", note)
                    self.assertEqual(labels, ["승인 · 다음 단계"])
                    continue
                self.assertIn("가" * 600 + "… (모두 %s자)" % format(length, ","), note)
                self.assertEqual(labels, ["승인 · 다음 단계", "답 전체 보기"])
                before = len(self.tg.sent)
                self.assertEqual(self.tap(self.button("답 전체 보기")), "보냈어요")
                got = self.texts()[before:]
                self.assertTrue(got[0].startswith("📄 %s 「검토 %d」 · 1단계 기획 (클로드) · 승인 대기\n" % (room, i)), got[0])
                self.assertTrue(got[0].endswith("\n\n" + "가" * length))
                self.assertEqual(self.store.detail(room)["steps"][0]["status"], "review")   # 읽기만 — 승인은 따로

    def test_button_of_a_replaced_answer_is_refused(self):
        self.store.create_room("고치는 방", "본문", ONE_STEP)
        with patch.object(rooms, "now_iso", return_value="2026-12-15T09:00:00+09:00"):
            self.store.submit_answer("r1", "가" * 700, 1)
        self.relay.sync_outbox()
        data = self.button("답 전체 보기")
        self.store.revise("r1", "더 짧게")
        with patch.object(rooms, "now_iso", return_value="2026-12-15T09:10:00+09:00"):
            self.store.submit_answer("r1", "나" * 700, 1)
        before = len(self.tg.sent)
        self.assertEqual(self.tap(data), "그사이 답이 바뀌었어요. /결과 r1 1 로 다시 받아 주세요.")
        self.assertEqual(len(self.tg.sent), before)
        self.assertTrue(self.say("/결과 r1 1")[0].endswith("\n\n" + "나" * 700))
        for bad in ("res:r1:1:1:zzzzzz", "res:r1:1:0:000000", "res:r9:1:1:000000", "res:r1:2:1:000000", "res:r1:1:1"):
            with self.subTest(bad=bad):
                before = len(self.tg.sent)
                self.assertNotEqual(self.tap(bad), "보냈어요")
                self.assertEqual(len(self.tg.sent), before)

    # 3) 끈 휴대폰 · 연결 안 된 대화방
    def test_switched_off_phone_gets_no_notice_and_no_answer(self):
        self.backdate()
        self.relay.update_chat(self.key(), results=False)
        self.assertFalse(self.relay.status()["chats"][0]["results"])
        self.finish("가" * 700)
        self.age("r1", minutes=2)
        self.assertEqual(self.relay.sync_outbox(), 0)
        self.assertEqual(self.say("/결과"), [RESULTS_OFF])
        self.assertEqual(self.say("/결과 r1"), [RESULTS_OFF])
        tag = rooms_telegram._answer_tag(self.store.answer("r1")["answerAt"])
        before = len(self.tg.sent)
        self.assertEqual(self.tap("res:r1:1:1:" + tag), RESULTS_OFF)
        self.assertEqual(len(self.tg.sent), before)
        self.store.create_room("검토", "본문", ONE_STEP)                  # 승인 대기 알림은 그대로 오되 [답 전체 보기]는 없습니다
        self.store.submit_answer("r2", "나" * 700, 1)
        self.assertEqual(self.relay.sync_outbox(), 1)
        self.assertIn("… (모두 700자)", self.texts()[-1])
        self.assertEqual([label for label, _ in self.buttons()], ["승인 · 마치기"])
        # 다시 켜도 켜기 전에 끝난 방은 몰아 보내지 않고, 그 뒤에 끝난 방부터 알립니다.
        self.relay.update_chat(self.key(), results=True)
        self.assertEqual(self.relay.sync_outbox(), 0)
        self.assertEqual(self.done(), [])
        self.assertTrue(self.say("/결과 r1")[0].endswith("\n\n" + "가" * 700))   # 달라고 하면 받습니다
        self.finish("새 답", title="켠 뒤에 끝난 방")
        self.assertEqual(self.relay.sync_outbox(), 1)
        self.assertEqual(len(self.done()), 1)
        self.assertIn("「켠 뒤에 끝난 방」", self.done()[0])

    def test_strangers_get_nothing(self):
        self.finish("가" * 700)
        self.relay.sync_outbox()
        data = self.button("답 전체 받기")
        before = len(self.tg.sent)
        self.push(STRANGER, "/결과")
        self.push(STRANGER, "/결과 r1")
        self.press(STRANGER, data)                                       # 연결 안 된 대화방이 버튼 값을 알아도
        self.relay.step(0)
        self.assertEqual(len(self.tg.sent), before)
        self.assertNotIn("text", self.tg.answered[-1])
        self.assertEqual(self.tg.texts(STRANGER), [])

    def test_each_phone_follows_its_own_switches(self):
        self.pair(PHONE2, "둘째 폰")
        self.relay.update_chat(self.key(1), approvals=False)              # 둘째 폰: 승인 알림 끔 · 결과 받기는 켜진 채
        st = self.relay.status()["chats"]
        self.assertEqual([(c["approvals"], c["results"]) for c in st], [(True, True), (False, True)])
        self.store.create_room("둘이 보는 방", "본문", ONE_STEP)
        self.store.submit_answer("r1", "초안", 1)
        self.relay.sync_outbox()
        self.assertTrue(any(t.startswith("✅ 승인 대기 r1") for t in self.texts(PHONE)))
        self.assertEqual(self.texts(PHONE2)[1:], [])                     # 연결 인사 말고는 온 게 없습니다
        self.store.approve("r1")
        self.assertEqual(self.relay.sync_outbox(), 2)
        self.assertEqual((len(self.done(PHONE)), len(self.done(PHONE2))), (1, 1))
        self.relay.update_chat(self.key(1), results=False)
        self.finish(title="첫째 폰만")
        self.assertEqual(self.relay.sync_outbox(), 1)
        self.assertEqual((len(self.done(PHONE)), len(self.done(PHONE2))), (2, 1))

    def test_phones_paired_before_this_feature_follow_the_approval_switch(self):
        self.pair(PHONE2, "둘째 폰")
        self.relay.update_chat(self.key(1), approvals=False)
        doc = self.saved()                                               # 이 기능 전에 저장된 파일 꼴
        for chat in doc["chats"]:
            chat.pop("results", None)
            chat.pop("resultsFrom", None)
        self.resave(doc)
        self.assertEqual([c["results"] for c in self.relay.status()["chats"]], [True, False])
        self.finish()
        self.assertEqual(self.relay.sync_outbox(), 1)
        self.assertEqual((len(self.done(PHONE)), len(self.done(PHONE2))), (1, 0))
        self.assertEqual(self.say("/결과 r1", PHONE2), [RESULTS_OFF])
        # 승인 알림을 바꿔도 결과 받기는 따라 바뀌지 않습니다.
        st = self.relay.update_chat(self.key(0), approvals=False)["chats"][0]
        self.assertEqual((st["approvals"], st["results"]), (False, True))
        st = self.relay.update_chat(self.key(1), approvals=True)["chats"][1]
        self.assertEqual((st["approvals"], st["results"]), (True, False))

    def test_update_chat_rules(self):
        key = self.key()
        for bad in ("yes", 1, 0, [], {}):
            with self.subTest(bad=bad), self.assertRaises(RoomError) as ctx:
                self.relay.update_chat(key, results=bad)
            self.assertEqual(ctx.exception.code, "bad_results")
        st = self.relay.update_chat(key, results=False)["chats"][0]
        self.assertEqual((st["results"], st["approvals"], st["create"]), (False, True, False))
        st = self.relay.update_chat(key, name="새 이름", agents=["pickle3"])["chats"][0]   # 다른 설정을 바꿔도 그대로
        self.assertFalse(st["results"])
        st = self.relay.update_chat(key, results=True)["chats"][0]
        self.assertTrue(st["results"])
        shown = json.dumps(self.relay.status(), ensure_ascii=False)
        for hidden in (str(PHONE), "resultsFrom", "doneFrom", "pairedFrom"):
            self.assertNotIn(hidden, shown)

    def test_new_phone_is_told_about_done_notices(self):
        self.assertIn("작업방 완료 알림이 와요", self.texts()[0])
        self.assertIs(self.saved()["chats"][0]["results"], True)

    # 4) 지난 일을 몰아 보내지 않습니다
    def test_rooms_finished_before_the_phone_was_paired_are_not_announced(self):
        doc = self.saved()
        doc["doneFrom"] = ago(hours=1)
        self.resave(doc)
        self.finish()
        self.age("r1", minutes=2)                                        # 휴대폰을 연결하기 2분 전에 끝난 방
        self.assertEqual(self.relay.sync_outbox(), 0)
        self.finish(title="연결한 뒤")
        self.assertEqual(self.relay.sync_outbox(), 1)
        self.assertIn("「연결한 뒤」", self.done()[0])

    def test_first_run_after_the_update_does_not_flood(self):
        self.backdate()
        self.finish()
        self.age("r1", minutes=2)                                        # 업데이트 전에 이미 끝나 있던 방
        doc = self.saved()                                               # 이 기능 전에 저장된 파일 꼴
        doc.pop("doneFrom", None)
        for chat in doc["chats"]:
            chat.pop("results", None)
        self.resave(doc)
        self.assertEqual(self.relay.sync_outbox(), 0)
        self.assertTrue(self.saved()["doneFrom"])                        # 처음 돈 때를 기준으로 적어 둡니다
        self.assertEqual(self.done(), [])
        self.finish(title="업데이트 뒤")
        self.assertEqual(self.relay.sync_outbox(), 1)
        self.assertEqual(len(self.done()), 1)

    def test_rooms_finished_more_than_a_day_ago_are_not_announced(self):
        self.backdate(days=3)
        self.finish(title="어제보다 전")
        self.age("r1", hours=25)
        self.finish(title="어젯밤")
        self.age("r2", hours=23)
        self.assertEqual(self.relay.sync_outbox(), 1)
        self.assertEqual(len(self.done()), 1)
        self.assertIn("「어젯밤」", self.done()[0])

    def test_changing_the_bot_does_not_announce_old_rooms_again(self):
        self.backdate()
        self.finish()
        self.age("r1", minutes=2)
        self.assertEqual(self.relay.sync_outbox(), 1)
        self.relay.set_token("987654321:" + "B" * 35)                     # 보낸 기록이 비워져도
        self.assertEqual(self.saved()["sent"], {})
        self.assertEqual(self.relay.sync_outbox(), 0)                    # 그 전에 끝난 방을 다시 알리지 않습니다
        self.relay.clear_token()
        self.assertEqual(self.saved()["doneFrom"], "")

    def test_blocked_phone_gets_the_notice_later_and_the_other_phone_now(self):
        self.pair(PHONE2, "둘째 폰")
        self.tg.block[PHONE] = TelegramError("텔레그램: Forbidden: bot was blocked by the user", 403)
        self.finish()
        self.assertEqual(self.relay.sync_outbox(), 1)                    # 막힌 휴대폰이 있어도 다른 휴대폰은 받습니다
        self.assertEqual((len(self.done(PHONE)), len(self.done(PHONE2))), (0, 1))
        self.tg.block.clear()
        self.assertEqual(self.relay.sync_outbox(), 0)                    # 쉬는 동안에는 다시 두드리지 않고
        self.now[0] += 3600
        self.assertEqual(self.relay.sync_outbox(), 1)                    # 풀리면 그때 받습니다
        self.assertEqual((len(self.done(PHONE)), len(self.done(PHONE2))), (1, 1))

    def test_network_error_keeps_the_notice_for_the_next_round(self):
        self.finish()
        self.tg.fail = True
        with self.assertRaises(TelegramError):
            self.relay.sync_outbox()
        self.tg.fail = False
        self.assertEqual(self.relay.sync_outbox(), 1)
        self.assertEqual(self.relay.sync_outbox(), 0)

    # 덤) 이름을 따로 짓지 않은 휴대폰에서 만든 작업방의 활동 기록
    def test_origin_of_a_phone_without_its_own_name(self):
        self.pair(PHONE2, name="")                                       # 텔레그램 이름이 없는 계정 — Jin 은 '휴대폰'으로 적습니다
        self.assertEqual(self.relay.status()["chats"][1]["name"], "휴대폰")
        for index in (0, 1):
            self.relay.update_chat(self.key(index), create=True)
        for chat_id, title in ((PHONE, "이름 있는 폰 방"), (PHONE2, "이름 없는 폰 방")):
            self.say("/새방 %s\n본문" % title, chat_id)
            self.assertEqual(self.tap(self.button("만들기"), chat_id), "만들었어요")
        made = {r["title"]: r["id"] for r in self.store.overview()["rooms"]}
        first, second = (self.store.detail(made[t])["activity"][0]["text"] for t in ("이름 있는 폰 방", "이름 없는 폰 방"))
        self.assertTrue(first.endswith("— 텔레그램 휴대폰 대표 폰 에서"), first)
        self.assertTrue(second.endswith("— 텔레그램 휴대폰 …002 에서"), second)   # '휴대폰 휴대폰' 이 아닙니다


class ResultsApiTest(unittest.TestCase):
    """실제 서버 — 휴대폰마다 켜고 끄는 설정은 /api/telegram 으로만, 이 PC 화면에서만 바꿉니다."""

    @classmethod
    def setUpClass(cls):
        import test_api
        cls.tmp = Path(tempfile.mkdtemp(prefix="jin-tg-result-api-"))
        cls.base = test_api.make_copy(cls.tmp)
        # 텔레그램에 닿지 않게 토큰 없이, 이 기능 전에 연결된 휴대폰 두 대를 미리 적어 둡니다.
        (cls.base / "data" / "telegram.json").write_text(json.dumps({"token": "", "chats": [
            {"id": PHONE, "name": "대표 폰", "agents": ["pickle2"], "approvals": True,
             "pairedAt": "2026-12-01T09:00:00+09:00"},
            {"id": PHONE2, "name": "둘째 폰", "agents": ["pickle3"], "approvals": False,
             "pairedAt": "2026-12-01T09:00:00+09:00"}]}, ensure_ascii=False), encoding="utf-8")
        cls.srv = test_api.ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def chat(self, key, **body):
        body.update({"action": "chat", "key": key})
        return self.srv.json("/api/telegram", "POST", body)

    def test_switch_over_the_api(self):
        s, doc = self.srv.json("/api/telegram")
        self.assertEqual(s, 200, doc)
        self.assertEqual([c["results"] for c in doc["chats"]], [True, False])   # 승인 알림 설정을 따릅니다
        first, second = (c["key"] for c in doc["chats"])
        for bad in ("yes", 1, 0):
            with self.subTest(bad=bad):
                s, doc = self.chat(first, results=bad)
                self.assertEqual((s, doc.get("error")), (400, "bad_results"), doc)
        s, doc = self.chat(first, results=False)
        self.assertEqual(s, 200, doc)
        self.assertEqual([c["results"] for c in doc["chats"]], [False, False])
        s, doc = self.chat(second, results=True)
        self.assertEqual([(c["approvals"], c["results"]) for c in doc["chats"]], [(True, False), (False, True)])
        s, doc = self.chat(first, approvals=False)                        # 다른 설정만 바꾸면 그대로 둡니다
        self.assertEqual([(c["approvals"], c["results"]) for c in doc["chats"]], [(False, False), (False, True)])
        # 다른 사이트 · 다른 주소에서 온 요청은 켜지 못합니다
        for headers in ({"Origin": "http://evil.example"}, {"Host": "example.invalid:%d" % self.srv.port}):
            with self.subTest(headers=headers):
                s, doc = self.srv.json("/api/telegram", "POST", {"action": "chat", "key": first, "results": True},
                                       headers=headers)
                self.assertEqual(s, 403, doc)
        s, doc = self.srv.json("/api/telegram")
        self.assertFalse(doc["chats"][0]["results"])
        shown = json.dumps(doc, ensure_ascii=False)
        for hidden in (str(PHONE), str(PHONE2), "resultsFrom", "doneFrom"):
            self.assertNotIn(hidden, shown)


if __name__ == "__main__":
    unittest.main(verbosity=2)
