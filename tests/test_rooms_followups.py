#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""작업방 · 텔레그램 뒷손질 검사 — 가짜 텔레그램 · 실제 HTTP 서버로만 돕니다(네트워크 없음).

1. 한 휴대폰으로 보내기가 계속 실패해도(봇 차단 등) 다른 휴대폰으로 가는 요청과 받기가 멈추지 않습니다.
2. Jin 화면을 열어 두지 않아도 서버가 수신함의 답 파일을 반영합니다.
3. 한글 윈도우 콘솔(cp949)이 못 찍는 글자가 있어도 서버 · 진단 스크립트가 멈추지 않습니다.
4. '이 PC 인가' 판단은 요청을 보낸 주소로 합니다.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import console  # noqa: E402
import rooms  # noqa: E402
import rooms_telegram  # noqa: E402
import server  # noqa: E402
from rooms import RoomStore  # noqa: E402
from rooms_telegram import TelegramError, TelegramRelay  # noqa: E402
from test_rooms_telegram import TOKEN, FakeTelegram  # noqa: E402

PHONE_A = 5550001          # 먼저 연결한 휴대폰 — 이 휴대폰이 막힙니다
PHONE_B = 5550002
BLOCKED = "텔레그램: Forbidden: bot was blocked by the user"


class PickyTelegram(FakeTelegram):
    """휴대폰(대화방)마다 보내기를 따로 실패시킬 수 있는 가짜 텔레그램."""

    def __init__(self):
        super().__init__()
        self.block = {}                                 # {대화방 id: TelegramError}
        self.tries = {}                                 # {대화방 id: 보내려고 한 횟수}

    def call(self, method, params, timeout=30):
        if method == "sendMessage":
            chat_id = params["chat_id"]
            self.tries[chat_id] = self.tries.get(chat_id, 0) + 1
            if chat_id in self.block:
                raise self.block[chat_id]
        return super().call(method, params, timeout)

    def texts(self, chat_id):
        return [text for cid, text, _params in self.sent if cid == chat_id]

    def requests(self, chat_id, room="r1"):
        return [t for t in self.texts(chat_id) if t.startswith("📮 작업방 요청 " + room)]


class OnePhoneBlockedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-tg-hold-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = RoomStore(self.tmp)
        self.tg = PickyTelegram()
        self.relay = TelegramRelay(self.store, self.tmp, self.tg.factory)
        self.now = [1000.0]
        self.relay.clock = lambda: self.now[0]
        self.uid = 1
        self.relay.set_token(TOKEN)
        for phone in (PHONE_A, PHONE_B):
            code = self.relay.start_pairing()["pairing"]["code"]
            self.push(phone, "/start " + code)
            self.relay.poll(0)
        self.tg.tries.clear()

    # ── 도우미 ──
    def push(self, chat_id, text):
        self.tg.updates.append({"update_id": self.uid, "message": {
            "message_id": 9000 + self.uid, "chat": {"id": chat_id, "type": "private", "first_name": "폰"},
            "text": text}})
        self.uid += 1

    def block(self, chat_id, code=403, message=BLOCKED, retry_after=None):
        self.tg.block[chat_id] = TelegramError(message, code, retry_after)

    def room(self):
        return self.store.create_room("막힌 휴대폰", "본문", [{"name": "기획", "agent": "pickle2"}])

    def send_errors(self):
        return {c["mask"]: c["sendError"] for c in self.relay.status()["chats"]}

    # 1) 막힌 휴대폰이 먼저 있어도 다른 휴대폰은 요청을 받습니다
    def test_blocked_phone_does_not_stop_the_other_phone(self):
        self.block(PHONE_A)
        self.room()
        self.relay.sync_outbox()                         # 예전에는 여기서 오류가 나 B 로 가지 않았습니다
        self.assertEqual(self.tg.requests(PHONE_A), [])
        self.assertEqual(len(self.tg.requests(PHONE_B)), 1)
        errors = self.send_errors()
        self.assertIn("/start", errors["…001"])          # 화면에 그 휴대폰만 막혔다고 알려 줍니다
        self.assertEqual(errors["…002"], "")

    # 1-2) 막힌 휴대폰이 있어도 받기(답 · 승인 · 명령)는 계속됩니다
    def test_receiving_continues_while_one_phone_is_blocked(self):
        self.block(PHONE_A)
        self.room()
        self.push(PHONE_B, "/목록")
        handled = self.relay.step(0)                     # 예전에는 보내기 오류로 받기까지 가지 못했습니다
        self.assertEqual(handled, 1)
        self.assertTrue(any(t.startswith("📋") for t in self.tg.texts(PHONE_B)))
        self.assertEqual(len(self.tg.requests(PHONE_B)), 1)

    # 1-3) 승인 대기 알림도 다른 휴대폰으로는 갑니다
    def test_review_notice_reaches_the_other_phone(self):
        self.room()
        self.store.submit_answer("r1", "기획 답")
        self.block(PHONE_A)
        self.relay.sync_outbox()
        self.assertTrue(any(t.startswith("✅ 승인 대기 r1") for t in self.tg.texts(PHONE_B)))
        self.assertFalse(any(t.startswith("✅") for t in self.tg.texts(PHONE_A)))

    # 1-4) 막힌 휴대폰은 점점 길게 쉬었다가 다시 해 보고, 풀리면 한 번만 보냅니다
    def test_blocked_phone_waits_longer_each_time_then_recovers(self):
        self.block(PHONE_A)
        self.room()
        self.relay.sync_outbox()
        self.assertEqual(self.tg.tries.get(PHONE_A), 1)
        self.relay.sync_outbox()
        self.assertEqual(self.tg.tries.get(PHONE_A), 1)  # 쉬는 동안에는 다시 두드리지 않습니다
        self.now[0] += rooms_telegram.HOLD_FIRST + 1
        self.relay.sync_outbox()
        self.assertEqual(self.tg.tries.get(PHONE_A), 2)
        self.now[0] += rooms_telegram.HOLD_FIRST + 1     # 두 번째는 두 배를 쉽니다
        self.relay.sync_outbox()
        self.assertEqual(self.tg.tries.get(PHONE_A), 2)
        self.now[0] += rooms_telegram.HOLD_FIRST
        self.relay.sync_outbox()
        self.assertEqual(self.tg.tries.get(PHONE_A), 3)

        del self.tg.block[PHONE_A]                       # 차단이 풀렸습니다
        self.now[0] += rooms_telegram.HOLD_MAX + 1
        self.relay.sync_outbox()
        self.relay.sync_outbox()
        self.assertEqual(len(self.tg.requests(PHONE_A)), 1)
        self.assertEqual(len(self.tg.requests(PHONE_B)), 1)   # B 는 그동안 한 번만 받았습니다
        self.assertEqual(self.send_errors(), {"…001": "", "…002": ""})

    # 1-5) 텔레그램이 '몇 초 뒤에 다시' 라고 하면 그만큼 기다립니다
    def test_wait_time_from_telegram_is_followed(self):
        self.block(PHONE_A, 429, "텔레그램: Too Many Requests: retry after 7", retry_after=7)
        self.room()
        self.relay.sync_outbox()
        self.now[0] += 5
        self.relay.sync_outbox()
        self.assertEqual(self.tg.tries.get(PHONE_A), 1)
        self.assertNotEqual(self.send_errors()["…001"], "")
        self.now[0] += 3.5
        del self.tg.block[PHONE_A]
        self.relay.sync_outbox()
        self.assertEqual(len(self.tg.requests(PHONE_A)), 1)

    # 1-6) 막혔던 휴대폰이 말을 걸어 오면 쉬는 시간을 기다리지 않고 바로 다시 보냅니다
    def test_message_from_the_blocked_phone_reopens_it(self):
        self.block(PHONE_A)
        self.room()
        self.relay.sync_outbox()
        del self.tg.block[PHONE_A]                       # 그 휴대폰에서 차단을 풀고 /start 를 보냅니다
        self.push(PHONE_A, "/start")
        self.relay.step(0)
        self.assertEqual(len(self.tg.requests(PHONE_A)), 1)
        self.assertEqual(self.send_errors()["…001"], "")

    # 1-7) 모두에게 해당하는 오류(네트워크 · 토큰)는 예전처럼 올려 보내고, 풀리면 한 번씩 보냅니다
    def test_network_and_token_errors_still_stop_the_round(self):
        self.room()
        self.tg.fail = True                              # 텔레그램에 닿지 못함 — 오류 번호 없음
        with self.assertRaises(TelegramError):
            self.relay.sync_outbox()
        self.tg.fail = False
        self.assertEqual(self.send_errors(), {"…001": "", "…002": ""})
        self.block(PHONE_A, 401, "텔레그램: Unauthorized")
        with self.assertRaises(TelegramError):
            self.relay.sync_outbox()
        del self.tg.block[PHONE_A]
        self.relay.sync_outbox()
        self.assertEqual(len(self.tg.requests(PHONE_A)), 1)
        self.assertEqual(len(self.tg.requests(PHONE_B)), 1)

    # 1-8) 서버 로그에는 한 번만, 대화방 번호 없이 남깁니다
    def test_notice_is_written_once_without_the_chat_id(self):
        self.block(PHONE_A)
        self.room()
        self.relay.sync_outbox()
        self.now[0] += rooms_telegram.HOLD_FIRST + 1
        self.relay.sync_outbox()
        notes = self.relay.take_notices()
        self.assertEqual(len(notes), 1, notes)
        self.assertIn("…001", notes[0])
        self.assertNotIn(str(PHONE_A), notes[0])
        self.assertEqual(self.relay.take_notices(), [])

    # 1-9) 연결을 끊으면 쉬는 기록도 지웁니다
    def test_removing_the_phone_forgets_the_hold(self):
        self.block(PHONE_A)
        self.room()
        self.relay.sync_outbox()
        key = next(c["key"] for c in self.relay.status()["chats"] if c["mask"] == "…001")
        self.relay.remove_chat(key)
        self.assertEqual(self.relay._hold, {})

    # 1-10) 서버 스레드(run_forever)가 한 휴대폰 때문에 오류 상태가 되지 않습니다
    def test_run_forever_stays_healthy_with_one_blocked_phone(self):
        self.block(PHONE_A)
        self.room()
        stop = threading.Event()
        logged = []
        real_step = self.relay.step

        def one_step(timeout=10):
            try:
                return real_step(0)
            finally:
                stop.set()

        self.relay.step = one_step
        with patch.object(rooms_telegram.time, "sleep", lambda _s: None):
            rooms_telegram.run_forever(self.relay, stop, logged.append)
        self.assertEqual(self.relay.last_error, "")
        self.assertEqual(len(logged), 1, logged)          # '한 휴대폰이 막혔다' 한 줄만
        self.assertEqual(len(self.tg.requests(PHONE_B)), 1)


class TransportErrorTest(unittest.TestCase):
    """실제 호출기(http_transport)가 오류 번호와 기다릴 시간을 읽어 주는지 — urlopen 만 가짜로 바꿉니다."""

    def call(self, effect):
        with patch.object(rooms_telegram.urllib.request, "urlopen", side_effect=effect):
            with self.assertRaises(TelegramError) as ctx:
                rooms_telegram.http_transport(TOKEN)("sendMessage", {"chat_id": 1, "text": "x"}, 5)
        self.assertNotIn(TOKEN, str(ctx.exception))
        return ctx.exception

    @staticmethod
    def http_error(code, doc):
        body = doc if isinstance(doc, bytes) else json.dumps(doc).encode("utf-8")
        return urllib.error.HTTPError("https://api.telegram.org/x", code, "err", None, io.BytesIO(body))

    def test_blocked_by_user_has_code_403(self):
        e = self.call(self.http_error(403, {"ok": False, "error_code": 403,
                                            "description": "Forbidden: bot was blocked by the user"}))
        self.assertEqual((e.code, e.retry_after), (403, None))

    def test_too_many_requests_has_wait_seconds(self):
        e = self.call(self.http_error(429, {"ok": False, "error_code": 429, "description": "Too Many Requests",
                                            "parameters": {"retry_after": 12}}))
        self.assertEqual((e.code, e.retry_after), (429, 12))

    def test_unreadable_error_body_keeps_http_code(self):
        self.assertEqual(self.call(self.http_error(502, b"<html>bad gateway</html>")).code, 502)

    def test_network_error_has_no_code(self):
        self.assertIsNone(self.call(urllib.error.URLError("down")).code)


class WatchInboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-inbox-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.stop = threading.Event()
        self.addCleanup(self.stop.set)

    def watch(self, store, log=None):
        t = threading.Thread(target=rooms.watch_inbox, args=(store, self.stop, 0.02, log), daemon=True)
        t.start()
        return t

    # 2) 아무도 화면을 읽지 않아도 답 파일이 들어가 승인 대기가 됩니다
    def test_answer_file_is_taken_without_the_screen(self):
        store = RoomStore(self.tmp)
        store.create_room("파일 답", "본문")
        self.assertEqual(store.pending_reviews(), [])
        (store.inbox / "r1-1.answer.md").write_text("<!-- jin-via: mcp -->\n파일로 온 답\n", encoding="utf-8")
        t = self.watch(store)
        deadline = time.time() + 10
        while time.time() < deadline and not store.pending_reviews():   # pending_reviews 는 수신함을 읽지 않습니다
            time.sleep(0.02)
        self.stop.set()
        t.join(5)
        self.assertFalse(t.is_alive())
        reviews = store.pending_reviews()
        self.assertEqual([(r["room"], r["step"], r["preview"]) for r in reviews], [("r1", 1, "파일로 온 답")])

    # 2-2) 확인하다 오류가 나도 멈추지 않고, 같은 오류는 한 번만 알립니다
    def test_errors_do_not_stop_the_watch_and_are_logged_once(self):
        calls = []

        class Flaky:
            def ingest(self):
                calls.append(1)
                if len(calls) <= 3:
                    raise RuntimeError("디스크 오류")
                return 0

        logged = []
        t = self.watch(Flaky(), logged.append)
        deadline = time.time() + 10
        while time.time() < deadline and len(calls) < 6:
            time.sleep(0.02)
        self.stop.set()
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertGreaterEqual(len(calls), 6)
        self.assertEqual(logged, ["RuntimeError"])


class InboxServerTest(unittest.TestCase):
    """실제 서버(워커 켬) — 화면이 /api/rooms 를 읽지 않아도 답 파일이 반영되는지."""

    @classmethod
    def setUpClass(cls):
        import test_api
        cls.tmp = Path(tempfile.mkdtemp(prefix="jin-inbox-srv-"))
        cls.base = test_api.make_copy(cls.tmp)
        cls.srv = test_api.ServerProcess(cls.base, worker=True)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def step_status(self):
        try:
            doc = json.loads((self.base / "data" / "rooms.json").read_text(encoding="utf-8"))
            return doc["rooms"][0]["steps"][0]["status"]
        except (OSError, ValueError, LookupError):
            return ""

    def test_server_takes_answer_file_while_screen_is_closed(self):
        s, doc = self.srv.json("/api/rooms", "POST", {"title": "화면 닫음", "request": "본문"})
        self.assertEqual(s, 200, doc)
        rid = doc["room"]["id"]
        self.assertEqual(self.step_status(), "waiting")
        inbox = self.base / "data" / "rooms-inbox"
        (inbox / ("%s-1.answer.md" % rid)).write_text("화면 없이 온 답\n", encoding="utf-8")
        # 여기서부터 /api/rooms 를 부르지 않습니다 — 저장 파일만 봅니다.
        deadline = time.time() + server.ROOMS_INBOX_POLL * 4 + 10
        while time.time() < deadline and self.step_status() != "review":
            time.sleep(0.2)
        self.assertEqual(self.step_status(), "review")


class ConsoleTest(unittest.TestCase):
    """한글 윈도우에서 출력을 파일 · 다른 프로그램으로 넘기면 글자판이 cp949 가 됩니다."""

    TEXT = "다음 — 완료 ✓"

    @staticmethod
    def cp949_out():
        buf = io.BytesIO()
        return buf, io.TextIOWrapper(buf, encoding="cp949", newline="\n")

    # 3) 서버가 콘솔에 쓰다가 멈추지 않습니다
    def test_server_say_survives_cp949_console(self):
        buf, out = self.cp949_out()
        with patch.object(sys, "stdout", out):
            server.say(self.TEXT)
        out.flush()
        self.assertEqual(buf.getvalue().decode("cp949"), "다음 ? 완료 ?\n")

    def test_server_say_without_a_console(self):
        with patch.object(sys, "stdout", None):          # pythonw · 서비스로 띄운 때
            server.say(self.TEXT)
        closed = io.StringIO()
        closed.close()
        with patch.object(sys, "stdout", closed):
            server.say(self.TEXT)

    def test_server_log_line_survives_cp949_console(self):
        buf, out = self.cp949_out()
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(server, "LOGS_FILE", Path(tmp) / "server-logs.json"), \
                patch.object(sys, "stdout", out):
            server.add_log("command", "다음 — 실행", "✓ 끝")
        out.flush()
        self.assertIn("다음 ? 실행", buf.getvalue().decode("cp949"))

    # 3-2) 스크립트용 도우미
    def test_safe_console_replaces_only_unprintable_letters(self):
        buf, out = self.cp949_out()
        with patch.object(sys, "stdout", out):
            self.assertEqual(console.fits("✓", "OK"), "OK")
            self.assertEqual(console.fits("정상", "OK"), "정상")
            console.safe_console()
            print(self.TEXT)
            sys.stdout.flush()
        self.assertEqual(buf.getvalue().decode("cp949"), "다음 ? 완료 ?\n")
        with patch.object(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):
            self.assertEqual(console.fits("✓", "OK"), "✓")
        with patch.object(sys, "stdout", None):
            console.safe_console()                       # 출력이 없어도 조용히 넘어갑니다

    # 3-3) 진단 스크립트를 cp949 로 띄워도 끝까지 돕니다
    def test_doctor_script_runs_on_cp949_console(self):
        env = dict(os.environ)
        env.update({"PYTHONIOENCODING": "cp949", "PYTHONDONTWRITEBYTECODE": "1"})
        for extra in ([], ["--json"]):
            with self.subTest(extra=extra):
                p = subprocess.run([sys.executable, str(ROOT / "scripts" / "doctor.py"), "--port", "9"] + extra,
                                   cwd=str(ROOT), env=env, capture_output=True, timeout=180)
                err = p.stderr.decode("utf-8", "replace")
                self.assertNotIn("UnicodeEncodeError", err)
                self.assertIn(p.returncode, (0, 2), err[-400:])
                out = p.stdout.decode("cp949")           # cp949 로 읽히는 글만 나와야 합니다
                self.assertIn("Jin" if not extra else '"checks"', out)


class ThisPcTest(unittest.TestCase):
    # 4) 이 PC 자신(루프백)에서 온 요청만 '이 PC' 입니다
    def test_only_loopback_addresses_are_this_pc(self):
        for addr in ("127.0.0.1", "127.8.9.10", "::1", "::ffff:127.0.0.1"):
            self.assertTrue(server.is_loopback_peer(addr), addr)
        for addr in ("192.168.0.23", "10.0.0.5", "172.16.3.4", "169.254.1.1", "::ffff:192.168.0.23",
                     "fe80::1%eth0", "8.8.8.8", "0.0.0.0", "", "localhost", None):
            self.assertFalse(server.is_loopback_peer(addr), addr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
