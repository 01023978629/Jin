#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""카톡 '나와의 채팅' 에서 만든 작업방 → 피클1 답 → 카톡봇 알림 한 장(2026-12-17 대표 지시).

지키는 선을 확인합니다.
1) '카톡 나와의 채팅' 에서 만든 작업방(origin)에 **피클1 답**이 등록되면 카톡봇 요청 폴더(data/requests)에
   notify 요청 파일을 하나 씁니다 — 카톡봇 README '요청 파일' 절 꼴 그대로.
2) 한 답에 한 번만 — 보낸 기록을 남겨 Jin 을 다시 켜도(새 프로세스) 같은 답을 또 보내지 않습니다.
3) 화면 · 텔레그램 · 휴대폰 공기계에서 만든 방은 알리지 않습니다.
4) 카톡봇 폴더가 없거나 쓰지 못하면 로그 한 줄만 남기고 오류 없이 지나갑니다.
5) 실제 서버에서도 카톡봇이 보내는 꼴(mode · origin, JSON · 루프백)이 그대로 받아들여집니다.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import kakaobot_notify  # noqa: E402
import rooms  # noqa: E402
from rooms import RoomStore  # noqa: E402

ORIGIN = "카톡 나와의 채팅"
STEPS = [{"name": "피클 작업", "agent": "pickle1"}]
ANSWER = {"agent": "pickle1", "step": 1, "stepName": "피클 작업",
          "text": "규칙은 이렇습니다.\n1) 사진은 현장 폴더로\n2) 보고 글을 먼저 읽기", "via": "manual"}


def bot_home(tmp):
    """카톡봇 폴더(문서\\mm-kakaobot) 흉내 — data/requests 만 있으면 됩니다."""
    base = Path(tmp) / "mm-kakaobot"
    (base / "data" / "requests").mkdir(parents=True, exist_ok=True)
    return base


def request_files(base):
    return sorted((Path(base) / "data" / "requests").glob("*.json"))


class NotifyTextTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = bot_home(self.tmp.name)
        self.data = Path(self.tmp.name) / "jin-data"
        self.data.mkdir()
        self.logs = []
        self.room = {"id": "r4", "title": "카톡 · 사진 정리 규칙 확인", "origin": ORIGIN}

    def tearDown(self):
        self.tmp.cleanup()

    def notifier(self):
        return kakaobot_notify.Notifier(self.data, dirs=[self.base], log=self.logs.append)

    def test_one_file_with_bot_request_shape(self):
        res = self.notifier().send(self.room, ANSWER)
        self.assertTrue(res["ok"], res)
        files = request_files(self.base)
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].name.startswith("pickle1-r4-1-"))
        doc = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(doc["cmd"], "notify")
        text = doc["args"]["text"]
        self.assertEqual(text.splitlines()[0], "피클1 답 · r4 카톡 · 사진 정리 규칙 확인")
        self.assertIn("규칙은 이렇습니다. 1) 사진은 현장 폴더로 2) 보고 글을 먼저 읽기", text)
        self.assertTrue(text.endswith("\n전체는 Jin 작업방에서"))
        self.assertTrue(doc.get("id"))            # 카톡봇이 같은 요청을 두 번 하지 않게 하는 열쇠

    def test_preview_is_at_most_300_chars_and_marked(self):
        long_answer = dict(ANSWER, text="가" * 500)
        self.notifier().send(self.room, long_answer)
        doc = json.loads(request_files(self.base)[0].read_text(encoding="utf-8"))
        body = doc["args"]["text"].splitlines()[1]
        self.assertEqual(body, "가" * 300 + "…")

    def test_same_answer_is_sent_once_even_after_restart(self):
        self.assertTrue(self.notifier().send(self.room, ANSWER)["ok"])
        after = self.notifier().send(self.room, ANSWER)      # 새 프로세스(새 Notifier) = Jin 다시 켬
        self.assertEqual(after.get("skipped"), "seen")
        self.assertEqual(len(request_files(self.base)), 1)

    def test_changed_answer_is_a_new_notice(self):
        self.notifier().send(self.room, ANSWER)
        self.notifier().send(self.room, dict(ANSWER, text="다른 답"))
        self.assertEqual(len(request_files(self.base)), 2)

    def test_other_places_are_not_notified(self):
        for origin in ("", "텔레그램 휴대폰 010-****-8629", "휴대폰 공기계"):
            with self.subTest(origin=origin):
                res = self.notifier().send(dict(self.room, origin=origin), ANSWER)
                self.assertEqual(res["why"], "not_kakao")
        self.assertEqual(request_files(self.base), [])
        self.assertEqual(self.logs, [])

    def test_other_agents_are_not_notified(self):
        res = self.notifier().send(self.room, dict(ANSWER, agent="claude"))
        self.assertEqual(res["why"], "not_kakao")
        self.assertEqual(request_files(self.base), [])

    def test_missing_bot_folder_logs_one_line(self):
        missing = kakaobot_notify.Notifier(self.data, dirs=[Path(self.tmp.name) / "없음"], log=self.logs.append)
        res = missing.send(self.room, ANSWER)
        self.assertEqual(res["why"], "no_dir")
        self.assertEqual(len(self.logs), 1)
        self.assertIn("찾지 못해", self.logs[0])

    def test_write_failure_logs_one_line_and_sends_no_error(self):
        broken = Path(self.tmp.name) / "없는폴더" / "data" / "requests"
        with patch.object(kakaobot_notify, "requests_dir", lambda dirs=None: broken):
            res = self.notifier().send(self.room, ANSWER)
        self.assertEqual(res["why"], "write")
        self.assertEqual(len(self.logs), 1)
        self.assertIn("쓰지 못해", self.logs[0])


class RoomStoreKakaoTest(unittest.TestCase):
    """작업방에서 답이 등록될 때(화면 · API · 수신함) 알림이 나가는지."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = bot_home(self.tmp.name)
        self.data = Path(self.tmp.name) / "jin-data"
        self.store = RoomStore(self.data)
        self.logs = []
        self.store.log_fn = self.logs.append
        self.env = patch.dict(os.environ, {"JIN_KAKAOBOT_DIR": str(self.base)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_answer_from_self_chat_room_writes_notice(self):
        self.store.create_room("카톡 · 사진 정리", "사진 정리 규칙 확인", STEPS, "auto", origin=ORIGIN)
        self.store.submit_answer("r1", "첫 답", 1)
        files = request_files(self.base)
        self.assertEqual(len(files), 1)
        doc = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(doc["args"]["text"].splitlines()[0], "피클1 답 · r1 카톡 · 사진 정리")

    def test_answer_coming_through_inbox_also_notifies(self):
        self.store.create_room("카톡 · 사진 정리", "사진 정리 규칙 확인", STEPS, "auto", origin=ORIGIN)
        (self.store.inbox / "r1-1.answer.md").write_text("수신함으로 온 답\n", encoding="utf-8")
        self.assertEqual(self.store.ingest(), 1)
        self.assertEqual(len(request_files(self.base)), 1)

    def test_room_without_kakao_origin_is_silent(self):
        self.store.create_room("화면에서 만든 방", "본문", STEPS, "auto")
        self.store.submit_answer("r1", "답", 1)
        self.assertEqual(request_files(self.base), [])
        self.assertEqual(self.logs, [])

    def test_origin_is_kept_and_shown(self):
        view = self.store.create_room("카톡 · 제목", "본문", STEPS, "auto", origin=ORIGIN)
        self.assertEqual(view["origin"], ORIGIN)
        doc = json.loads((self.data / "rooms.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["rooms"][0]["origin"], ORIGIN)
        again = json.loads(json.dumps(self.store.detail("r1"), ensure_ascii=False))
        self.assertEqual(again["origin"], ORIGIN)

    def test_broken_bot_folder_does_not_stop_the_answer(self):
        with patch.object(kakaobot_notify, "requests_dir", lambda dirs=None: Path(self.tmp.name) / "x" / "requests"):
            self.store.create_room("카톡 · 사진 정리", "본문", STEPS, "auto", origin=ORIGIN)
            room = self.store.submit_answer("r1", "답", 1)
        self.assertEqual(room["status"], "done")           # 답은 그대로 등록
        self.assertEqual(len(self.logs), 1)


class RealServerKakaoRoomTest(unittest.TestCase):
    """실제 server.py — 카톡봇이 보내는 꼴(mode · origin)으로 방을 만들고 답을 넣어 봅니다."""

    @classmethod
    def setUpClass(cls):
        import test_api
        cls.tmp = Path(tempfile.mkdtemp(prefix="jin-kakao-srv-"))
        cls.base = test_api.make_copy(cls.tmp)
        cls.bot = cls.base / "_home" / "Documents" / "mm-kakaobot"
        (cls.bot / "data" / "requests").mkdir(parents=True, exist_ok=True)
        cls.srv = test_api.ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def files(self):
        return sorted((self.bot / "data" / "requests").glob("*.json"))

    def make_room(self, origin, title="카톡 · 사진 정리 규칙 확인"):
        status, doc = self.srv.json("/api/rooms", "POST", {
            "title": title, "request": "사진 정리 규칙 확인", "steps": STEPS,
            "mode": "auto", "origin": origin})
        self.assertEqual(status, 200, doc)
        return doc["room"]

    def test_bot_payload_makes_auto_room_that_keeps_origin(self):
        room = self.make_room(ORIGIN)
        self.assertEqual(room["approval"], "auto")          # 'mode': 'auto' 를 approval 로 읽는다
        self.assertEqual(room["origin"], ORIGIN)
        status, doc = self.srv.json("/api/rooms")
        self.assertEqual(status, 200)
        self.assertEqual(doc["rooms"][0]["origin"], ORIGIN)

    def test_pickle1_answer_writes_one_notice_only_for_kakao_room(self):
        kakao = self.make_room(ORIGIN)
        screen = self.make_room("", title="화면에서 만든 방")
        status, doc = self.srv.json("/api/rooms/%s/answer" % kakao["id"], "POST", {"text": "답입니다"})
        self.assertEqual(status, 200, doc)
        self.assertEqual(len(self.files()), 1)
        written = json.loads(self.files()[0].read_text(encoding="utf-8"))
        self.assertEqual(written["cmd"], "notify")
        self.assertIn("피클1 답 · %s 카톡 · 사진 정리 규칙 확인" % kakao["id"], written["args"]["text"])
        status, doc = self.srv.json("/api/rooms/%s/answer" % screen["id"], "POST", {"text": "화면 방 답"})
        self.assertEqual(status, 200, doc)
        self.assertEqual(len(self.files()), 1)              # 화면에서 만든 방은 알리지 않는다


if __name__ == "__main__":
    unittest.main()
