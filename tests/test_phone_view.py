#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""휴대폰에서 Jin 화면 보기(보기 전용) — 실제 HTTP 서버를 띄워 확인합니다.

같은 와이파이의 휴대폰이 보내는 요청은, 서버가 여는 '보기 전용 문'(포트 + 1)에
127.0.0.1 로 붙되 Host 머리글을 휴대폰 주소창에 넣는 숫자 주소 꼴로 꾸며서 만듭니다.
(그 문은 어디서 온 요청이든 '다른 기기' 로 다루므로 결과가 같습니다.)

1. 기본은 꺼져 있고, 스위치(/api/phone-view)는 이 PC 의 Jin 화면에서만 켜고 끕니다.
2. 켜면 보기 전용 문이 열려 화면과 읽기 API 가 나오고, 끄면 바로 닫힙니다.
3. 그 문으로는 바꾸는 요청(POST)이 하나도 통하지 않고, 텔레그램 설정 · 계정 사용량 · PC 폴더 경로도 안 보입니다.
4. 남의 도메인 이름을 이 PC 로 돌린 요청(DNS 리바인딩)은 그 문에서 거절합니다.
5. 스위치는 저장되어 Jin 을 다시 켜도 그대로이고, /api/runtime 으로는 바꿀 수 없습니다.
6. 서버 전체를 와이파이에 열어도(--host 0.0.0.0) 다른 기기는 지시 · 승인 · 동기화 · 설정을 바꾸지 못합니다.
7. 막아 둔 파일은 이름만 바꿔 불러도(대소문자 · 끝의 점 · 짧은 이름) 그 문으로 나오지 않습니다.
8. 이 PC 에서만 다루는 작업방(휴대폰 공기계 답장 초안 — 손님 글이 든 방)은 그 문으로 목록에도 글에도 나오지 않습니다.
"""

import http.client
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import rooms  # noqa: E402
import server  # noqa: E402
import test_api  # noqa: E402
from test_static_guard import short_name  # noqa: E402

PHONE_HOST = "192.168.0.7"              # 휴대폰 주소창에 넣는 PC 주소 꼴 (실제로 붙는 곳은 127.0.0.1)
EXPECTED_PHONE_PORTS = 10              # 운영 상수가 바뀌어도 시험은 기본 포트 다음 10개를 기준으로 합니다.

# 보기 전용 문으로 보내 보는 '바꾸는 요청' — 하나도 통하면 안 됩니다
CHANGES = [
    ("/api/actions/command", {"text": "휴대폰에서 넣어 본 지시", "team": "lead"}),
    ("/api/actions/command/c-0000/cancel", {}),
    ("/api/actions/command/c-0000/retry", {}),
    ("/api/actions/decision", {"action": "approve", "targetId": "a-1"}),
    ("/api/sync", {}),
    ("/api/runtime", {"orders": [{"id": "o-1", "text": "덮어쓰기"}], "ui": {"theme": "dark"}}),
    ("/api/scheduler", {"enabled": True}),
    ("/api/rooms", {"title": "휴대폰 방", "request": "본문"}),
    ("/api/cards", {"title": "휴대폰 카드"}),
    ("/api/agent-settings", {"cliTimeoutSec": 1200}),
    ("/api/live-agents", {"allowLiveCli": True}),
    ("/api/telegram", {"action": "pair"}),
    ("/api/phone-view", {"on": False}),
]


def direct(ip, port, path, method="GET", body=None, headers=None, raw=False):
    """원하는 주소 · Host 로 직접 붙어 요청합니다."""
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
        payload = res.read()
    finally:
        conn.close()
    if raw:
        return res.status, payload
    try:
        return res.status, json.loads(payload.decode("utf-8"))
    except ValueError:
        return res.status, {}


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


class PhoneDoorCase(unittest.TestCase):
    """서버 하나를 띄워 두고, 검사마다 스위치를 끈 상태에서 시작합니다."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="jin-phone-"))
        cls.base = test_api.make_copy(cls.tmp)
        cls.srv = test_api.ServerProcess(cls.base, worker=False, phone_test=True)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def tearDown(self):
        self.srv.json("/api/phone-view", "POST", {"on": False})

    def turn_on(self):
        s, doc = self.srv.json("/api/phone-view", "POST", {"on": True})
        self.assertEqual(s, 200, doc)
        self.assertTrue(doc["ok"] and doc["on"], doc)
        return doc["port"]

    def phone(self, port, path, method="GET", body=None, host=None, headers=None, raw=False):
        hdrs = {"Host": host or "%s:%d" % (PHONE_HOST, port)}
        hdrs.update(headers or {})
        return direct("127.0.0.1", port, path, method, body, hdrs, raw)

    def assert_local_only(self, result):
        status, doc = result
        self.assertEqual(status, 403, doc)
        self.assertEqual(doc.get("error"), "local_only", doc)


class PhoneViewSwitchTest(PhoneDoorCase):
    def test_parallel_phone_port_ranges_are_disjoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = test_api.ServerProcess(test_api.make_copy(Path(tmp)), worker=False, phone_test=True)
            try:
                self.assertGreater(abs(self.srv.port - other.port), EXPECTED_PHONE_PORTS)
                port = self.turn_on()
                status, doc = other.json("/api/phone-view", "POST", {"on": True})
                self.assertEqual(status, 200, doc)
                self.assertNotEqual(port, doc["port"])
            finally:
                other.stop()

    def test_phone_health_cannot_stand_in_for_main_server(self):
        port = self.turn_on()
        with patch.object(self.srv, "port", port):
            with self.assertRaisesRegex(RuntimeError, "PID"):
                self.srv.get("/api/health")

    def test_off_by_default(self):
        s, health = self.srv.json("/api/health")
        self.assertEqual(s, 200, health)
        self.assertIs(health["viewOnly"], False)
        self.assertEqual(health["phoneView"], {"on": False, "fixed": False, "port": 0, "addresses": [], "error": ""})
        s, doc = self.srv.json("/api/phone-view")
        self.assertEqual(s, 200, doc)
        self.assertIs(doc["on"], False)
        s, rt = self.srv.json("/api/runtime")
        self.assertIs(rt["runtime"]["settings"]["phoneView"], False)

    def test_switch_needs_true_or_false(self):
        for bad in ({}, {"on": "yes"}, {"on": 1}, {"on": None}):
            with self.subTest(body=bad):
                s, doc = self.srv.json("/api/phone-view", "POST", bad)
                self.assertEqual((s, doc.get("error")), (400, "bad_setting"), doc)
        s, health = self.srv.json("/api/health")
        self.assertIs(health["phoneView"]["on"], False)

    def test_other_website_cannot_flip_the_switch(self):
        port = self.srv.port
        for headers in ({"Origin": "http://evil.example"},
                        {"Sec-Fetch-Site": "cross-site"},
                        {"Host": "example.invalid:%d" % port}):
            with self.subTest(headers=headers):
                s, doc = self.srv.json("/api/phone-view", "POST", {"on": True}, headers=headers)
                self.assertEqual(s, 403, doc)
        s, health = self.srv.json("/api/health")
        self.assertIs(health["phoneView"]["on"], False)

    def test_turning_on_opens_a_view_only_door(self):
        s, doc = self.srv.json("/api/phone-view", "POST", {"on": True})
        self.assertEqual(s, 200, doc)
        self.assertIs(doc["on"], True)
        port = doc["port"]
        self.assertGreater(port, self.srv.port)                 # 포트 + 1 부터 빈 번호
        self.assertLessEqual(port, self.srv.port + EXPECTED_PHONE_PORTS)
        for url in doc["addresses"]:                             # 휴대폰에 넣을 주소 — 숫자 주소 + 그 문의 포트
            self.assertRegex(url, r"^http://\d+\.\d+\.\d+\.\d+:%d/$" % port)
            self.assertNotIn("127.0.0.1", url)

        s, health = self.srv.json("/api/health")                 # 이 PC 화면은 그대로
        self.assertIs(health["viewOnly"], False)
        self.assertEqual(health["phoneView"]["port"], port)
        self.assertTrue(health["root"])
        s, rt = self.srv.json("/api/runtime")
        self.assertIs(rt["runtime"]["settings"]["phoneView"], True)

        s, seen = self.phone(port, "/api/health")                # 휴대폰이 보는 상태
        self.assertEqual(s, 200, seen)
        self.assertEqual(seen["mode"], "local-backend")
        self.assertIs(seen["viewOnly"], True)
        self.assertEqual(seen["root"], "")                       # PC 폴더 경로는 알리지 않습니다
        self.assertIsNone(seen["phoneView"])
        journal = self.base / "_home" / "Desktop" / "만물" / "사례 작성" / "홍보_게시기록.md"
        journal.parent.mkdir(parents=True, exist_ok=True)
        today = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
        journal.write_text("| 날짜 | 현장·공정 | 채널 | 링크 | 비고 |\n" +
                           "| %s | 욕실 방수 | 블로그 | https://example.org/private | |\n" % today,
                           encoding="utf-8")
        status, board = self.phone(port, "/api/manmul")
        self.assertEqual(status, 200)
        self.assertFalse(board["local"])
        self.assertNotIn("balance", board["sources"]["contracts"].get("value", {}))
        promo = board["sources"]["promo"].get("value", {})
        self.assertTrue(promo.get("items"))
        for item in promo["items"]:
            self.assertNotIn("line", item)
        self.assertNotIn("private", json.dumps(board, ensure_ascii=False))
        status, pc_board = self.srv.json("/api/manmul")
        self.assertEqual(status, 200)
        self.assertTrue(pc_board["local"])
        self.assertEqual(pc_board["sources"]["promo"]["value"]["items"][0]["line"], 2)

    def test_turning_on_twice_keeps_the_same_door(self):
        first = self.turn_on()
        self.assertEqual(self.turn_on(), first)
        s, _ = self.phone(first, "/api/health")
        self.assertEqual(s, 200)

    def test_turning_off_closes_the_door(self):
        port = self.turn_on()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)     # 끄기 전에 이어 둔 연결
        try:
            conn.request("GET", "/api/health", headers={"Host": "%s:%d" % (PHONE_HOST, port)})
            res = conn.getresponse()
            res.read()
            self.assertEqual(res.status, 200)

            s, doc = self.srv.json("/api/phone-view", "POST", {"on": False})
            self.assertEqual(s, 200, doc)
            self.assertEqual((doc["on"], doc["port"], doc["addresses"]), (False, 0, []))
            s, rt = self.srv.json("/api/runtime")
            self.assertIs(rt["runtime"]["settings"]["phoneView"], False)

            try:                                                 # 이어 둔 연결로도 더는 읽지 못합니다
                conn.request("GET", "/api/rooms", headers={"Host": "%s:%d" % (PHONE_HOST, port)})
                res = conn.getresponse()
                body = json.loads(res.read().decode("utf-8"))
                self.assertEqual((res.status, body.get("error")), (403, "phone_view_off"), body)
            except (OSError, http.client.HTTPException):
                pass                                             # 연결이 끊긴 것도 닫힌 것입니다
        finally:
            conn.close()
        with self.assertRaises(OSError):                         # 새로는 붙지도 못합니다
            self.phone(port, "/api/health")

    def test_no_free_port_is_reported_and_stays_off(self):
        self.assertEqual(server.PHONE_PORT_TRIES, EXPECTED_PHONE_PORTS)
        blockers = []
        try:
            for port in range(self.srv.port + 1, self.srv.port + EXPECTED_PHONE_PORTS + 1):
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                if os.name != "nt":
                    # 서버의 문과 같은 방식으로 잡습니다. 방금 닫힌 연결이 남은 번호는 이 옵션 없이는
                    # 못 잡는데 서버는 잡을 수 있어서, 비워 둔 줄 안 그 번호로 문이 열려 버립니다.
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    sock.bind(("0.0.0.0", port))
                    sock.listen(1)
                    blockers.append(sock)
                except OSError:
                    sock.close()                                 # 이미 다른 프로그램이 쓰는 번호
            s, doc = self.srv.json("/api/phone-view", "POST", {"on": True})
        finally:
            for sock in blockers:
                sock.close()
        self.assertEqual((s, doc.get("error")), (503, "phone_door_failed"), doc)
        self.assertIn("포트", doc["message"])
        self.assertEqual((doc["on"], doc["port"], doc["addresses"]), (False, 0, []))
        s, health = self.srv.json("/api/health")
        self.assertIs(health["phoneView"]["on"], False)
        self.assertIn("포트", health["phoneView"]["error"])       # PC 화면 카드에 까닭이 보입니다
        s, rt = self.srv.json("/api/runtime")
        self.assertIs(rt["runtime"]["settings"]["phoneView"], False)
        self.turn_on()                                           # 번호가 비면 다시 켤 수 있습니다
        s, health = self.srv.json("/api/health")
        self.assertEqual(health["phoneView"]["error"], "")

    def test_runtime_api_cannot_flip_the_switch(self):
        s, doc = self.srv.json("/api/runtime", "POST", {"settings": {"phoneView": True}})
        self.assertEqual(s, 200, doc)
        self.assertIs(doc["runtime"]["settings"]["phoneView"], False)
        s, health = self.srv.json("/api/health")
        self.assertIs(health["phoneView"]["on"], False)


class PhoneDoorReadOnlyTest(PhoneDoorCase):
    def test_door_shows_the_screen_and_reads(self):
        port = self.turn_on()
        s, page = self.phone(port, "/", raw=True)
        self.assertEqual(s, 200)
        self.assertIn(b'name="jin-backend"', page)               # 화면이 서버에 붙어 뜹니다
        for path in ("/app.js", "/styles.css", "/data/boot.js"):
            s, _ = self.phone(port, path, raw=True)
            self.assertEqual(s, 200, path)
        for path in ("/api/rooms", "/api/runtime", "/api/queue", "/api/runs", "/api/logs", "/api/scheduler"):
            s, doc = self.phone(port, path)
            self.assertEqual(s, 200, (path, doc))
            self.assertTrue(doc.get("ok"), (path, doc))

    def test_briefing_can_be_read_on_the_phone(self):
        """현장에서 폰으로 최근 아침 · 저녁 브리핑과 오늘 발송 상태를 읽습니다."""
        port = self.turn_on()
        s, doc = self.phone(port, "/api/briefing")
        self.assertEqual(s, 200, doc)
        self.assertTrue(doc.get("ok"), doc)
        for key in ("enabled", "times", "latest", "sentToday"):
            self.assertIn(key, doc["briefing"])
        s, health = self.phone(port, "/api/health")               # 카드는 /api/health 로도 그립니다
        self.assertEqual(s, 200, health)
        self.assertIn("briefing", health)
        self.assertIn("times", health["briefing"])

    def test_briefing_changes_are_refused_on_the_phone(self):
        port = self.turn_on()
        for body in ({"build": True, "slot": "morning"},
                     {"build": True, "slot": "morning", "send": True},
                     {"enabled": False}, {"morningAt": "08:30"}, {"sendKakao": False}):
            with self.subTest(body=body):
                self.assert_local_only(self.phone(port, "/api/briefing", "POST", body))
        s, doc = self.phone(port, "/api/briefing")
        self.assertIs(doc["briefing"]["enabled"], True)
        self.assertIs(doc["briefing"]["sendKakao"], True)
        self.assertEqual(doc["briefing"]["times"]["morning"], "06:17")
        self.assertIsNone(doc["briefing"]["latest"]["morning"])    # 미리보기도 만들어지지 않았습니다

    def test_door_keeps_private_files_closed(self):
        port = self.turn_on()
        for path in ("/data/runtime-state.json", "/data/command-queue.json", "/data/server-logs.json",
                     "/data/rooms.json", "/data/telegram.json", "/sources/anything.json", "/.git/config"):
            s, _ = self.phone(port, path, raw=True)
            self.assertNotEqual(s, 200, path)

    def test_door_refuses_every_change(self):
        s, room = self.srv.json("/api/rooms", "POST", {"title": "PC 에서 만든 방", "request": "본문"})
        self.assertEqual(s, 200, room)
        rid = room["room"]["id"]
        port = self.turn_on()
        before = {p: self.srv.json(p)[1] for p in ("/api/queue", "/api/rooms")}
        runtime_before = self.srv.json("/api/runtime")[1]["runtime"]
        room_before = self.srv.json("/api/rooms/" + rid)[1]["room"]
        extra = [("/api/rooms/%s/%s" % (rid, act), {}) for act in ("approve", "pause", "resume", "stop", "run")]
        extra += [("/api/rooms/%s/answer" % rid, {"text": "휴대폰에서 넣은 답", "step": 1}),
                  ("/api/rooms/%s/auto" % rid, {"on": True}),
                  ("/api/rooms/%s/revise" % rid, {"text": "고쳐 주세요"}),
                  ("/api/rooms/open-inbox", {})]
        hosts = ("%s:%d" % (PHONE_HOST, port), "127.0.0.1:%d" % port, "localhost:%d" % port)
        for path, body in CHANGES + extra:
            for host in hosts:                                   # 주소창을 PC 주소처럼 꾸며도 같습니다
                with self.subTest(path=path, host=host):
                    self.assert_local_only(self.phone(port, path, "POST", body, host=host))
        s, doc = self.phone(port, "/api/actions/command", "POST", headers={"Content-Type": "text/plain"})
        self.assertEqual(s, 403, doc)

        after = {p: self.srv.json(p)[1] for p in ("/api/queue", "/api/rooms")}
        self.assertEqual(len(after["/api/queue"]["items"]), len(before["/api/queue"]["items"]))
        self.assertEqual([r["id"] for r in after["/api/rooms"]["rooms"]],
                         [r["id"] for r in before["/api/rooms"]["rooms"]])
        self.assertEqual(self.srv.json("/api/rooms/" + rid)[1]["room"], room_before)
        runtime_after = self.srv.json("/api/runtime")[1]["runtime"]
        for key in ("orders", "decisions", "settings", "scheduler", "ui"):
            self.assertEqual(runtime_after[key], runtime_before[key], key)
        s, health = self.srv.json("/api/health")
        self.assertIs(health["phoneView"]["on"], True)           # 휴대폰이 스위치를 끄지도 못합니다
        self.assertIs(health["ai"]["allowLiveCli"], False)

    def test_door_hides_pc_only_things(self):
        port = self.turn_on()
        for path in ("/api/telegram", "/api/account-usage", "/api/phone-view"):
            with self.subTest(path=path):
                self.assert_local_only(self.phone(port, path))

    def test_door_wants_the_address_typed_on_the_phone(self):
        port = self.turn_on()
        pc = socket.gethostname()
        good = ["%s:%d" % (PHONE_HOST, port), "10.0.0.5:%d" % port, "localhost:%d" % port]
        if pc and re.fullmatch(r"[A-Za-z0-9.-]+", pc):
            good += ["%s:%d" % (pc, port), "%s.local:%d" % (pc.upper(), port)]
        for host in good:
            with self.subTest(good=host):
                s, doc = self.phone(port, "/api/health", host=host)
                self.assertEqual(s, 200, doc)
        bad = ["evil.example:%d" % port,                         # 남의 도메인을 이 PC 로 돌린 경우
               "%s.evil.example:%d" % (PHONE_HOST, port),
               "%s:%d" % (PHONE_HOST, self.srv.port),            # 다른 포트
               PHONE_HOST, "[::1]:%d" % port, ":%d" % port]
        for host in bad:
            with self.subTest(bad=host):
                s, doc = self.phone(port, "/api/health", host=host)
                self.assertEqual((s, doc.get("error")), (403, "phone_origin_required"), doc)
                s, _ = self.phone(port, "/", host=host, raw=True)
                self.assertEqual(s, 403)
        for headers in ({"Origin": "http://evil.example"}, {"Sec-Fetch-Site": "cross-site"},
                        {"Sec-Fetch-Site": "same-site"}):
            with self.subTest(headers=headers):
                s, doc = self.phone(port, "/api/rooms", headers=headers)
                self.assertEqual((s, doc.get("error")), (403, "phone_origin_required"), doc)
        s, doc = self.phone(port, "/api/rooms", headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(s, 200, doc)


MARK = "FAKE-SECRET-"
# 사본에만 두는 가짜 비밀 파일 — 내용이 한 글자라도 새면 MARK 로 알아챕니다
PRIVATE = {
    "data/telegram.json": '{"token": "' + MARK + 'TELEGRAM"}',
    "data/repo-paths.json": '{"note": "' + MARK + 'PATHS"}',
    "data/rooms-inbox/request.md": MARK + "INBOX",
    "sources/notes.txt": MARK + "SOURCES",
}


class PhoneDoorPrivateFilesTest(PhoneDoorCase):
    """막아 둔 파일은 이름을 바꿔 불러도 보기 전용 문으로 나오지 않습니다 (12/15 PC 시험에서 찾은 문제).

    윈도우는 대소문자 · 끝의 점과 공백 · 짧은 이름 · 숨은 스트림으로도 같은 파일을 엽니다.
    리눅스에서는 바꾼 이름이 다른 파일이라 원래 404 지만, 윈도우 검사에서는 실제로 막는지 봅니다.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="jin-phone-"))
        cls.base = test_api.make_copy(cls.tmp)
        for rel, text in PRIVATE.items():
            p = cls.base / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        cls.srv = test_api.ServerProcess(cls.base, worker=False, phone_test=True)

    def assert_hidden(self, port, path):
        s, raw = self.phone(port, path, raw=True)
        body = raw.decode("utf-8", "replace")
        self.assertIn(s, (403, 404), "%s → %s %s" % (path, s, body[:80]))
        self.assertNotIn(MARK, body, path)

    def test_exact_names_stay_closed(self):
        port = self.turn_on()
        for rel in PRIVATE:
            self.assert_hidden(port, "/" + rel)

    def test_renamed_requests_stay_closed(self):
        port = self.turn_on()
        for path in ("/data/Telegram.json", "/DATA/TELEGRAM.JSON", "/data/Repo-Paths.json",
                     "/data/Rooms-Inbox/request.md", "/Sources/notes.txt", "/SOURCES/notes.txt",
                     "/data/telegram.json.", "/data/telegram.json%20", "/data/telegram.json.%20.",
                     "/sources./notes.txt", "/sources%20/notes.txt",
                     "/data/telegram.json::$DATA", "/data/telegram.json:x"):
            self.assert_hidden(port, path)

    def test_windows_short_names_stay_closed(self):
        names = [(self.base / "data" / "telegram.json", "/data/%s"),
                 (self.base / "data" / "repo-paths.json", "/data/%s"),
                 (self.base / "data" / "rooms-inbox", "/data/%s/request.md")]
        port = self.turn_on()
        tried = 0
        for target, pattern in names:
            short = short_name(target)
            if short:
                tried += 1
                self.assert_hidden(port, pattern % short)
        if not tried:
            self.skipTest("이 폴더에는 윈도우 짧은 이름(8.3)이 없습니다")

    def test_screen_files_still_open(self):
        port = self.turn_on()
        for path in ("/", "/app.js", "/styles.css", "/data/boot.js", "/data/live-state.json"):
            s, _ = self.phone(port, path, raw=True)
            self.assertEqual(s, 200, path)


class AttachmentPhoneTest(PhoneDoorCase):
    def test_legacy_card_attachment_before_and_after_answer(self):
        store = rooms.RoomStore(self.base / "data")
        card = store.create_card({"title": "자료 카드"})
        docs = [dict(name="sample.txt", text="SAMPLE-ONLY", chars=11, truncated=False)]
        room = store.room_from_card(card["id"], attachments=docs)
        saved = json.loads(store.file.read_text(encoding="utf-8"))
        self.assertTrue(saved["rooms"][-1].pop("pcOnly"))
        store.file.write_text(json.dumps(saved), encoding="utf-8")
        port = self.turn_on()
        path = "/api/rooms/" + room["id"]
        for answered in (False, True):
            if answered:
                self.assertEqual(200, self.srv.json(path + "/answer", "POST", {"text": "SAMPLE-ONLY"})[0])
            local = self.srv.json(path)[1]["room"]
            self.assertTrue(local["pcOnly"])
            self.assertIn("sample.txt", str(local["activity"]))
            if answered:
                self.assertIn("SAMPLE-ONLY", str(local["outputs"]))
            status, listing = self.phone(port, "/api/rooms")
            self.assertEqual(200, status)
            self.assertEqual([], listing["rooms"])
            self.assertEqual([], listing["cards"])
            status, detail = self.phone(port, path)
            self.assertEqual(404, status)
            for marker in ("sample.txt", "SAMPLE-ONLY"):
                self.assertNotIn(marker, str((listing, detail)))


class PhoneDoorPcOnlyRoomsTest(PhoneDoorCase):
    """이 PC 에서만 다루는 작업방(pcOnly)은 보기 전용 문으로 목록에도 글에도 나오지 않습니다.

    휴대폰 공기계(DroidPod) 답장 초안 방은 요청 글에 손님이 보낸 글이 들어 있습니다.
    텔레그램으로 안 보내는 것과 같이, 같은 와이파이의 다른 기기에도 없는 방처럼 둡니다.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="jin-phone-"))
        cls.base = test_api.make_copy(cls.tmp)
        store = rooms.RoomStore(cls.base / "data")              # 서버를 띄우기 전에 방 두 개를 넣어 둡니다
        steps = [{"name": "답장 초안", "agent": "claude"}]
        cls.private = store.create_room("휴대폰 답장 초안 · 가짜", MARK + "손님글", steps, "auto",
                                        origin="휴대폰 공기계", pc_only=True)["id"]
        cls.public = store.create_room("보여도 되는 방", "보여도 되는 요청", steps, "auto")["id"]
        cls.srv = test_api.ServerProcess(cls.base, worker=False, phone_test=True)

    def test_this_pc_screen_still_sees_it(self):
        s, doc = self.srv.json("/api/rooms")
        self.assertEqual(s, 200, doc)
        self.assertEqual({r["id"] for r in doc["rooms"]}, {self.private, self.public})
        self.assertEqual(doc["waiting"], 2)
        s, doc = self.srv.json("/api/rooms/" + self.private)
        self.assertEqual(s, 200, doc)
        self.assertTrue(doc["room"]["pcOnly"])
        self.assertIn(MARK, doc["room"]["request"])

    def test_door_list_leaves_it_out(self):
        port = self.turn_on()
        s, raw = self.phone(port, "/api/rooms", raw=True)
        self.assertEqual(s, 200)
        self.assertNotIn(MARK.encode("utf-8"), raw)
        doc = json.loads(raw.decode("utf-8"))
        self.assertEqual([r["id"] for r in doc["rooms"]], [self.public])
        self.assertEqual(doc["waiting"], 1)                      # 숨긴 방은 세는 수에도 안 들어갑니다

    def test_door_cannot_open_it(self):
        port = self.turn_on()
        hosts = ("%s:%d" % (PHONE_HOST, port), "127.0.0.1:%d" % port, "localhost:%d" % port)
        for host in hosts:                                       # 주소창을 PC 주소처럼 꾸며도 같습니다
            s, raw = self.phone(port, "/api/rooms/" + self.private, host=host, raw=True)
            self.assertEqual(s, 404, host)
            self.assertNotIn(MARK.encode("utf-8"), raw)
            self.assertEqual(json.loads(raw.decode("utf-8")).get("error"), "not_found")
        s, missing = self.phone(port, "/api/rooms/r999")         # 정말 없는 방과 같은 답입니다
        self.assertEqual((s, missing.get("error")), (404, "not_found"))
        s, doc = self.phone(port, "/api/rooms/" + self.public)
        self.assertEqual(s, 200, doc)
        self.assertEqual(doc["room"]["request"], "보여도 되는 요청")


class RoomsForOthersTest(unittest.TestCase):
    """다른 기기에 보낼 작업방 목록 · 자동 실행 상태를 고르는 함수."""

    def test_list_drops_pc_only_and_recounts(self):
        doc = {"rooms": [{"id": "r1", "pcOnly": True, "needsApproval": True, "waiting": False},
                         {"id": "r2", "pcOnly": False, "needsApproval": True, "waiting": False},
                         {"id": "r3", "waiting": True}],
               "cards": [{"id": "k1"}], "pendingApprovals": 2, "waiting": 1}
        out = server.rooms_for_others(doc)
        self.assertEqual([r["id"] for r in out["rooms"]], ["r2", "r3"])
        self.assertEqual((out["pendingApprovals"], out["waiting"]), (1, 1))
        self.assertEqual(out["cards"], [{"id": "k1"}])
        self.assertEqual(len(doc["rooms"]), 3)                   # 받은 것은 바꾸지 않습니다

    def test_busy_pc_only_room_is_not_told(self):
        class Fake:
            def pc_only(self, room_id):
                return room_id == "r1"

        with patch.object(server, "ROOMS", Fake()):
            hidden = server.rooms_auto_for_others({"available": True, "busy": {"room": "r1", "step": 1}})
            shown = server.rooms_auto_for_others({"available": True, "busy": {"room": "r2", "step": 1}})
            idle = server.rooms_auto_for_others({"available": True, "busy": None})
        self.assertIsNone(hidden["busy"])
        self.assertTrue(hidden["available"])
        self.assertEqual(shown["busy"]["room"], "r2")
        self.assertIsNone(idle["busy"])


class PhoneViewRestartTest(unittest.TestCase):
    """스위치는 data/runtime-state.json 에 남아, Jin 을 다시 켜면 문도 같이 열립니다."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-phone-re-"))
        self.base = test_api.make_copy(self.tmp)
        self.srv = None

    def tearDown(self):
        if self.srv is not None:
            self.srv.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self):
        if self.srv is not None:
            self.srv.stop()
        self.srv = test_api.ServerProcess(self.base, worker=False, phone_test=True)
        return self.srv.json("/api/health")[1]

    def test_switch_survives_a_restart(self):
        self.assertIs(self.start()["phoneView"]["on"], False)
        s, doc = self.srv.json("/api/phone-view", "POST", {"on": True})
        self.assertEqual(s, 200, doc)

        health = self.start()                                    # 다시 켜면 누르지 않아도 열려 있습니다
        self.assertIs(health["phoneView"]["on"], True)
        port = health["phoneView"]["port"]
        self.assertGreater(port, self.srv.port)
        s, seen = direct("127.0.0.1", port, "/api/health", headers={"Host": "%s:%d" % (PHONE_HOST, port)})
        self.assertEqual((s, seen.get("viewOnly")), (200, True), seen)

        s, doc = self.srv.json("/api/phone-view", "POST", {"on": False})
        self.assertEqual(s, 200, doc)
        self.assertIs(self.start()["phoneView"]["on"], False)    # 끈 것도 그대로

    def test_odd_saved_value_means_off(self):
        path = self.base / "data" / "runtime-state.json"
        rt = json.loads(path.read_text(encoding="utf-8"))
        rt.setdefault("settings", {})["phoneView"] = "yes"       # 손으로 고친 이상한 값
        path.write_text(json.dumps(rt, ensure_ascii=False), encoding="utf-8")
        self.assertIs(self.start()["phoneView"]["on"], False)


class LanModeViewOnlyTest(unittest.TestCase):
    """서버 전체를 와이파이에 연 모드(--host 0.0.0.0) — 다른 기기는 보기만 됩니다."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="jin-phone-lan-"))
        cls.base = test_api.make_copy(cls.tmp)
        cls.srv = test_api.ServerProcess(cls.base, worker=False, extra=["--host", "0.0.0.0"])

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_this_pc_screen_keeps_working(self):
        s, health = self.srv.json("/api/health")
        self.assertIs(health["viewOnly"], False)
        self.assertEqual((health["phoneView"]["on"], health["phoneView"]["fixed"], health["phoneView"]["port"]),
                         (True, True, self.srv.port))
        s, doc = self.srv.json("/api/runtime", "POST", {"ui": {"theme": "dark"}})
        self.assertEqual(s, 200, doc)
        s, doc = self.srv.json("/api/actions/decision", "POST", {"action": "hold", "targetId": "a-1"})
        self.assertEqual(s, 200, doc)
        s, doc = self.srv.json("/api/phone-view", "POST", {"on": False})     # 이 모드에서는 스위치로 못 끕니다
        self.assertEqual((s, doc.get("error")), (409, "phone_view_fixed"), doc)
        self.assertIs(doc["on"], True)

    def test_other_website_cannot_change_anything(self):
        port = self.srv.port
        for headers in ({"Origin": "http://evil.example"}, {"Sec-Fetch-Site": "cross-site"},
                        {"Host": "example.invalid:%d" % port}, {"Content-Type": "text/plain"}):
            for path, body in CHANGES:
                with self.subTest(headers=headers, path=path):
                    s, doc = self.srv.json(path, "POST", body, headers=headers)
                    self.assertEqual((s, doc.get("error")), (403, "local_only"), doc)
        s, queue = self.srv.json("/api/queue")
        self.assertEqual(queue["items"], [])

    def test_other_device_can_look_but_not_change(self):
        ip = lan_address()
        if ip is None:
            self.skipTest("루프백이 아닌 주소가 없는 PC 입니다")
        port = self.srv.port
        try:
            s, seen = direct(ip, port, "/api/health")
        except OSError as e:
            self.skipTest("이 PC 의 랜 주소로 붙지 못했습니다 (%s)" % type(e).__name__)
        self.assertEqual(s, 200, seen)
        self.assertIs(seen["viewOnly"], True)
        self.assertEqual(seen["root"], "")
        self.assertIsNone(seen["phoneView"])
        for host in ("%s:%d" % (ip, port), "127.0.0.1:%d" % port, "localhost:%d" % port):
            for path, body in CHANGES:
                with self.subTest(host=host, path=path):
                    s, doc = direct(ip, port, path, "POST", body, {"Host": host})
                    self.assertEqual((s, doc.get("error")), (403, "local_only"), doc)
            s, doc = direct(ip, port, "/api/phone-view", headers={"Host": host})
            self.assertEqual((s, doc.get("error")), (403, "local_only"), doc)
        s, queue = self.srv.json("/api/queue")
        self.assertEqual(queue["items"], [])


class PhoneHostCheckTest(unittest.TestCase):
    """함수 단위 — 소켓을 열지 않습니다."""

    def test_host_must_be_a_number_address_or_this_pc_name(self):
        with patch.object(server.socket, "gethostname", return_value="Jin-PC"):
            for host in ("192.168.0.7:8766", "10.1.2.3:8766", "localhost:8766", "LOCALHOST:8766",
                         "jin-pc:8766", "JIN-PC.local:8766"):
                self.assertTrue(server.phone_host_ok(host, 8766), host)
            for host in ("192.168.0.7:8765", "192.168.0.7", "192.168.0.7:", ":8766", "", "evil.example:8766",
                         "jin-pc.evil.example:8766", "192.168.0.7.evil.example:8766", "[::1]:8766",
                         "::1:8766", "0x7f.1:8766", "192.168.0.7:8766:8766", "192.168.0.7:08766", None):
                self.assertFalse(server.phone_host_ok(host, 8766), host)
        with patch.object(server.socket, "gethostname", return_value=""):
            self.assertFalse(server.phone_host_ok(":8766", 8766))
            self.assertFalse(server.phone_host_ok(".local:8766", 8766))

    def test_lan_addresses_keep_only_home_network_numbers(self):
        class NoRoute:
            def __init__(self, *args, **kwargs):
                raise OSError("no network")

        names = ("pc", [], ["127.0.0.1", "192.168.0.7", "8.8.8.8", "169.254.1.2", "192.168.0.7", "10.0.0.5",
                            "0.0.0.0", "not-an-ip"])
        with patch.object(server.socket, "socket", NoRoute), \
                patch.object(server.socket, "gethostbyname_ex", return_value=names):
            self.assertEqual(server.lan_addresses(), ["192.168.0.7", "10.0.0.5"])
        with patch.object(server.socket, "socket", NoRoute), \
                patch.object(server.socket, "gethostbyname_ex", side_effect=OSError("no name")):
            self.assertEqual(server.lan_addresses(), [])


class ScreenViewOnlyListTest(unittest.TestCase):
    """화면(app.js)이 보기 전용에서 통과시키는 버튼 목록 — 보기 · 이동 · 복사, 그리고 테마처럼
    그 휴대폰 화면의 표시만 바꾸는 것(주간 스트립 · 화면 알림)만 있어야 합니다.
    서버의 무언가를 바꾸는 버튼을 이 목록에 넣으려면 이 검사도 같이 고쳐야 합니다."""

    SAFE_ACTS = {"manmul-refresh", "sheet-close", "log-open", "log-close", "theme-toggle", "run-round", "run-open",
                 "palette-open", "palette-close", "palette-go", "tab-open", "go", "go-close", "date",
                 "step-scroll", "step-view", "step-approve", "task-open", "team-open", "team-filter", "out-filter",
                 "out-copy", "out-edit", "pr-open", "bulk-open", "handoff-open", "doctor-run",
                 "fab-toggle", "fab-approve", "week-toggle", "notify-toggle"}
    SAFE_RACTS = {"mode", "pane", "sheet-close", "room-open", "card-open", "copy-open"}

    @classmethod
    def setUpClass(cls):
        cls.src = (ROOT / "app.js").read_text(encoding="utf-8")

    def keys(self, name):
        m = re.search(r"var %s = \{(.*?)\};" % name, self.src, re.S)
        self.assertIsNotNone(m, name)
        return set(re.findall(r"'([a-z0-9-]+)':\s*1", m.group(1)))

    def test_allow_lists_hold_only_looking_buttons(self):
        self.assertEqual(self.keys("VIEW_ACTS"), self.SAFE_ACTS)
        self.assertNotIn("manmul-retry", self.keys("VIEW_ACTS"))
        self.assertEqual(self.keys("VIEW_RACTS"), self.SAFE_RACTS)

    def test_screen_never_sends_changes_in_view_mode(self):
        self.assertIn("if (BK.viewOnly && opts && opts.method && opts.method !== 'GET')", self.src)
        self.assertIn("BK.viewOnly = doc.viewOnly === true;", self.src)
        self.assertRegex(self.src, r"if \(BK\.state !== 'server' \|\| !BK\.loaded \|\| BK\.viewOnly\) return;")

    def test_briefing_card_is_drawn_on_the_phone_read_only(self):
        """브리핑 카드는 휴대폰에서도 그려지고(예전에는 viewOnly 면 빈 글자), 바꾸는 버튼은 없습니다."""
        m = re.search(r"function briefingCard\(\) \{(.{0,160})", self.src, re.S)
        self.assertIsNotNone(m)
        self.assertNotIn("viewOnly()) return ''", m.group(1))     # 카드 자체를 숨기지 않습니다
        self.assertIn("var readOnly = viewOnly();", self.src)
        self.assertIn("보기만</b> 됩니다", self.src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
