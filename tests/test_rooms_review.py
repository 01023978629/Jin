#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PR #9·#10(작업방 · 텔레그램) 검토에서 찾은 문제의 재현 검사 — 가짜 텔레그램 · 실제 HTTP 서버로만 돕니다.

1. 답장 보내기가 실패했을 때 텔레그램이 같은 메시지를 다시 보내도 두 번 처리하지 않습니다.
2. 그사이 단계가 닫혀 요청 글을 만들 수 없을 때, 그 표시가 남아 요청이 영영 안 가는 일이 없습니다.
3. 끝 세 자리가 같은 휴대폰이 둘 있어도 화면이 돌려보내는 열쇠가 서로 달라 다른 휴대폰을 건드리지 않습니다.
4. 서버를 와이파이에 열어도(--host 0.0.0.0) 텔레그램 설정 · 연결 코드는 이 PC 화면에서만 읽힙니다.
   이 PC 의 Jin 화면에서는 그대로 열리고, 같은 와이파이의 다른 기기는 Host 를 꾸며도 막힙니다.
"""

import http.client
import json
import shutil
import socket
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import rooms_telegram  # noqa: E402
from rooms import RoomError, RoomStore  # noqa: E402
from rooms_telegram import TelegramRelay  # noqa: E402
from test_rooms_telegram import PHONE, TOKEN, FakeTelegram  # noqa: E402

PHONE_A = 5550001          # 끝 세 자리 001
PHONE_B = 5551001          # 끝 세 자리 001 — 이름표(_mask)가 같습니다


class RedeliveringTelegram(FakeTelegram):
    """진짜 텔레그램처럼, 서버가 offset 으로 확인하기 전까지 같은 업데이트를 다시 보내 줍니다."""

    def __init__(self):
        super().__init__()
        self.fail_send = False
        self.ids = []                                   # 보낸 메시지 id (보낸 순서대로)

    def call(self, method, params, timeout=30):
        if method == "getUpdates":
            return [u for u in self.updates if u["update_id"] >= params.get("offset", 0)]
        if self.fail_send and method == "sendMessage":
            raise rooms_telegram.TelegramError("텔레그램에 닿지 못했습니다 (URLError)")
        result = super().call(method, params, timeout)
        if method == "sendMessage":
            self.ids.append(result["message_id"])
        return result


class TelegramReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-tg-review-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = RoomStore(self.tmp)
        self.tg = RedeliveringTelegram()
        self.relay = TelegramRelay(self.store, self.tmp, self.tg.factory)
        self.uid = 1

    # ── 도우미 ──
    def push(self, chat_id, text, reply_to=None, chat_type="private"):
        msg = {"message_id": 9000 + self.uid, "chat": {"id": chat_id, "type": chat_type, "first_name": "대표 폰"},
               "text": text}
        if reply_to:
            msg["reply_to_message"] = {"message_id": reply_to}
        self.tg.updates.append({"update_id": self.uid, "message": msg})
        self.uid += 1

    def press(self, chat_id, data):
        self.tg.updates.append({"update_id": self.uid, "callback_query": {
            "id": "cb%d" % self.uid, "data": data, "message": {"message_id": 1, "chat": {"id": chat_id}}}})
        self.uid += 1

    def pair(self, chat_id=PHONE):
        code = self.relay.start_pairing()["pairing"]["code"]
        self.push(chat_id, "/start " + code)
        self.relay.poll(0)

    def request_message_id(self, room="r1"):
        for index, (_chat_id, text, _params) in enumerate(self.tg.sent):
            if text.startswith("📮 작업방 요청 " + room):
                return self.tg.ids[index]
        raise AssertionError("요청 메시지를 찾지 못했습니다")

    # 1) 답장 보내기 실패 → 같은 명령이 두 번 처리되지 않음
    def test_failed_reply_does_not_apply_the_same_command_twice(self):
        self.relay.set_token(TOKEN)
        self.pair()
        self.store.create_room("수정", "본문", [{"name": "기획", "agent": "pickle2"}])

        self.push(PHONE, "/수정 r1 더 짧게 써 주세요")
        self.tg.fail_send = True                       # 이 순간 텔레그램 답장이 실패합니다
        with self.assertRaises(rooms_telegram.TelegramError):
            self.relay.poll(0)
        self.tg.fail_send = False

        # offset 을 확인받지 못하면 진짜 텔레그램은 같은 메시지를 다시 보냅니다.
        self.relay.poll(0)
        room = self.store.detail("r1")
        self.assertEqual([m["text"] for m in room["messages"] if m["kind"] == "revise"], ["더 짧게 써 주세요"])
        self.assertEqual(len(room["steps"][0]["feedback"]), 1)

    # 1-2) 답장 보내기가 실패해도 그 답은 한 번 들어갑니다 (잃지도, 겹치지도 않음)
    def test_failed_reply_keeps_the_answer_once(self):
        self.relay.set_token(TOKEN)
        self.pair()
        self.store.create_room("중복", "본문", [{"name": "기획", "agent": "pickle2"}])
        self.relay.sync_outbox()
        head = self.request_message_id()

        self.push(PHONE, "답 내용", reply_to=head)
        self.tg.fail_send = True
        with self.assertRaises(rooms_telegram.TelegramError):
            self.relay.poll(0)
        self.tg.fail_send = False

        self.relay.poll(0)
        self.press(PHONE, "reg:r1:1")
        self.relay.poll(0)
        self.assertEqual(self.store.detail("r1")["outputs"][0]["text"], "답 내용")

    # 2) 그사이 닫힌 단계가 남은 요청을 막지 않음
    def test_closed_step_does_not_leave_a_request_unsent(self):
        self.relay.set_token(TOKEN)
        self.pair()
        self.store.create_room("첫째", "본문", [{"name": "기획", "agent": "pickle2"}])
        self.store.create_room("둘째", "본문", [{"name": "기획", "agent": "pickle2"}])

        original = self.store.request_text
        calls = {"n": 0}

        def flaky(room_id, step_no):
            calls["n"] += 1
            if calls["n"] == 1:                        # 목록을 읽은 뒤 그 단계가 닫힌 경우
                raise RoomError("not_waiting", "그 단계는 지금 답을 기다리지 않습니다", 409)
            return original(room_id, step_no)

        self.store.request_text = flaky
        self.assertEqual(self.relay.sync_outbox(), 1)   # 하나가 닫혀도 나머지는 보냅니다
        self.store.request_text = original
        self.assertEqual(self.relay.sync_outbox(), 1)   # 닫혔던 요청의 표시가 남지 않아 다시 보냅니다

    # 3) 이름표가 같아도 열쇠는 다름 — 다른 휴대폰을 건드리지 않음
    def test_same_tail_phones_get_different_keys(self):
        self.relay.set_token(TOKEN)
        self.pair(PHONE_A)
        self.pair(PHONE_B)
        chats = self.relay.status()["chats"]
        keys = [c["key"] for c in chats]
        self.assertEqual(len(set(keys)), 2, "끝 세 자리가 같으면 열쇠도 같아져 다른 휴대폰을 건드립니다")
        self.assertEqual(sorted(c["mask"] for c in chats), ["…001", "…001"])
        self.assertEqual(chats[0]["agents"], ["pickle2", "pickle3", "pickle4"])

        self.relay.update_chat(keys[1], agents=["pickle2"])
        chats = self.relay.status()["chats"]
        self.assertEqual(chats[0]["agents"], ["pickle2", "pickle3", "pickle4"])   # 첫째는 그대로
        self.assertEqual(chats[1]["agents"], ["pickle2"])

        self.relay.remove_chat(keys[1])
        left = self.relay.status()["chats"]
        self.assertEqual(len(left), 1)
        self.assertEqual(left[0]["key"], keys[0])        # 남은 것은 첫째


def lan_address():
    """이 PC 의 와이파이 · 랜 주소(루프백이 아닌 IPv4). 없으면 None — 아무것도 보내지 않고 길만 묻습니다."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        ip = s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()
    return None if ip.startswith("127.") or ip == "0.0.0.0" else ip


def direct(ip, port, path, method="GET", body=None, headers=None):
    """원하는 주소로 직접 붙어 요청합니다 — 같은 와이파이의 다른 기기가 보내는 꼴을 만듭니다."""
    hdrs = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    conn = http.client.HTTPConnection(ip, port, timeout=10)
    try:
        conn.request(method, path, body=data, headers=hdrs)
        res = conn.getresponse()
        raw = res.read()
    finally:
        conn.close()
    try:
        return res.status, json.loads(raw.decode("utf-8"))
    except ValueError:
        return res.status, {}


class TelegramLanApiTest(unittest.TestCase):
    """와이파이 공개 모드(--host 0.0.0.0) — '이 PC 화면에서만' 인 API 가 이 PC 화면에서는 열리고
    같은 와이파이의 다른 기기 · 다른 웹사이트에는 닫혀 있는지 실제 서버로 확인."""

    @classmethod
    def setUpClass(cls):
        import test_api
        cls.tmp = Path(tempfile.mkdtemp(prefix="jin-tg-lan-"))
        cls.base = test_api.make_copy(cls.tmp)
        cls.srv = test_api.ServerProcess(cls.base, worker=False, extra=["--host", "0.0.0.0"])

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def assert_local_only(self, result):
        status, doc = result
        self.assertEqual(status, 403, doc)
        self.assertEqual(doc.get("error"), "local_only")

    # 4-1) 이 PC 의 Jin 화면(주소창 127.0.0.1)에서는 와이파이에 열어도 그대로 됩니다
    def test_this_pc_screen_still_works_when_opened_to_lan(self):
        s, doc = self.srv.json("/api/telegram")
        self.assertEqual(s, 200, doc)
        self.assertFalse(doc.get("configured"))
        s, doc = self.srv.json("/api/account-usage")
        self.assertEqual(s, 200, doc)
        s, doc = self.srv.json("/api/rooms", "POST", {"title": "와이파이 모드", "request": "본문"})
        self.assertEqual(s, 200, doc)
        self.assertEqual(doc["room"]["title"], "와이파이 모드")
        s, doc = self.srv.json("/api/telegram", "POST", {"action": "pair"})
        self.assertEqual((s, doc.get("error")), (409, "no_token"), doc)   # 문은 열렸고, 토큰이 없어 거절

    # 4-2) 이 PC 브라우저의 다른 웹사이트 · 꾸민 도메인은 여전히 막힙니다
    def test_other_website_in_this_pc_browser_is_blocked(self):
        port = self.srv.port
        for headers in ({"Origin": "http://evil.example"},
                        {"Sec-Fetch-Site": "cross-site"},
                        {"Host": "example.invalid:%d" % port}):
            with self.subTest(headers=headers):
                self.assert_local_only(self.srv.json("/api/telegram", headers=headers))
                self.assert_local_only(self.srv.json("/api/rooms", "POST", {"title": "x", "request": "y"},
                                                     headers=headers))
        # 폼 · text/plain 처럼 사전 확인 없이 보낼 수 있는 요청도 막습니다
        self.assert_local_only(self.srv.json("/api/rooms", "POST", {"title": "x", "request": "y"},
                                             headers={"Content-Type": "text/plain"}))

    # 4-3) 같은 와이파이의 다른 기기는 Host 를 127.0.0.1 로 꾸며도 막힙니다
    def test_other_device_on_wifi_is_blocked_even_with_faked_host(self):
        ip = lan_address()
        if ip is None:
            self.skipTest("루프백이 아닌 주소가 없는 PC 입니다")
        port = self.srv.port
        try:
            s, doc = direct(ip, port, "/api/health")
        except OSError as e:
            self.skipTest("이 PC 의 랜 주소로 붙지 못했습니다 (%s)" % type(e).__name__)
        self.assertEqual(s, 200, doc)                    # 와이파이로 화면 보기는 그대로 됩니다
        s, doc = direct(ip, port, "/api/rooms")
        self.assertEqual(s, 200, doc)
        self.assertFalse(doc.get("pairing"))
        for host in ("%s:%d" % (ip, port), "127.0.0.1:%d" % port, "localhost:%d" % port):
            with self.subTest(host=host):
                headers = {"Host": host}
                self.assert_local_only(direct(ip, port, "/api/telegram", headers=headers))
                self.assert_local_only(direct(ip, port, "/api/account-usage", headers=headers))
                self.assert_local_only(direct(ip, port, "/api/telegram", "POST", {"action": "pair"}, headers))
                self.assert_local_only(direct(ip, port, "/api/rooms", "POST", {"title": "x", "request": "y"},
                                              headers))
                self.assert_local_only(direct(ip, port, "/api/agent-settings", "POST",
                                              {"cliTimeoutSec": 1200}, headers))
                self.assert_local_only(direct(ip, port, "/api/live-agents", "POST",
                                              {"allowLiveCli": True}, headers))

    def test_workroom_reads_still_work(self):
        s, doc = self.srv.json("/api/rooms")
        self.assertEqual(s, 200, doc)
        self.assertFalse(doc.get("pairing"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
