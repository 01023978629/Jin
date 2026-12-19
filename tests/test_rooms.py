#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""작업방(Agents Room) · 칸반 · MCP 검사 — 임시 폴더에서만 돌고 AI CLI · 네트워크는 쓰지 않습니다."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import rooms  # noqa: E402
import rooms_mcp  # noqa: E402
from rooms import RoomError, RoomStore  # noqa: E402


class RoomStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-rooms-"))
        self.store = RoomStore(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def inbox_names(self, sub=""):
        d = self.store.inbox / sub if sub else self.store.inbox
        return sorted(p.name for p in d.iterdir() if p.is_file()) if d.is_dir() else []

    def test_create_writes_first_request(self):
        room = self.store.create_room("파트너 안내문 초안", "다음 주 행사 일정 안내 글")
        self.assertEqual(room["id"], "r1")
        self.assertEqual([s["agent"] for s in room["steps"]], ["claude", "codex", "codex2", "pickle1"])
        self.assertEqual(room["steps"][0]["status"], "waiting")
        self.assertTrue(room["waiting"])
        self.assertEqual(self.inbox_names(), ["r1-1.request.md"])
        text = (self.store.inbox / "r1-1.request.md").read_text(encoding="utf-8")
        self.assertIn("다음 주 행사 일정 안내 글", text)
        self.assertIn("r1-1.answer.md", text)
        self.assertIn(room["currentRequest"][:20], text)

    def test_each_approval_flow_and_outputs_carry_forward(self):
        self.store.create_room("안내문", "요청 본문")
        room = self.store.submit_answer("r1", "기획 결과", 1)
        self.assertEqual(room["steps"][0]["status"], "review")
        self.assertTrue(room["needsApproval"])
        self.assertIn("r1-1.request.md", self.inbox_names("_지난요청")[0])
        with self.assertRaises(RoomError):
            self.store.submit_answer("r1", "또 답", 1)
        room = self.store.approve("r1")
        self.assertEqual(room["steps"][0]["status"], "done")
        self.assertEqual(room["steps"][1]["status"], "waiting")
        req2 = (self.store.inbox / "r1-2.request.md").read_text(encoding="utf-8")
        self.assertIn("기획 결과", req2)
        for no in (2, 3, 4):
            self.store.submit_answer("r1", "결과 %d" % no, no)
            room = self.store.approve("r1")
        self.assertEqual(room["status"], "done")
        self.assertEqual(room["statusLabel"], "완료")
        self.assertEqual(room["outputCount"], 4)
        with self.assertRaises(RoomError):
            self.store.approve("r1")

    def test_auto_approval_moves_on_without_owner(self):
        steps = [{"name": "기획", "agent": "claude"}, {"name": "최종 정리", "agent": "pickle2"}]
        self.store.create_room("자동", "본문", steps, "auto")
        room = self.store.submit_answer("r1", "하나", 1)
        self.assertEqual(room["steps"][0]["status"], "done")
        self.assertEqual(room["current"], 2)
        room = self.store.submit_answer("r1", "둘")
        self.assertEqual(room["status"], "done")

    def test_file_answer_is_ingested_and_archived(self):
        self.store.create_room("파일 답", "본문")
        (self.store.inbox / "r1-1.answer.md").write_text("<!-- jin-via: mcp -->\n파일로 온 답\n", encoding="utf-8")
        (self.store.inbox / "r9-1.answer.md").write_text("없는 방", encoding="utf-8")
        (self.store.inbox / "메모.answer.md").write_text("이름이 틀림", encoding="utf-8")
        self.assertEqual(self.store.ingest(), 1)
        room = self.store.detail("r1")
        self.assertEqual(room["outputs"][0]["text"], "파일로 온 답")
        self.assertEqual(room["outputs"][0]["via"], "mcp")
        self.assertEqual(room["steps"][0]["status"], "review")
        self.assertEqual([n for n in self.inbox_names() if n.endswith(".answer.md")], [])
        self.assertEqual(len(self.inbox_names("_받음")), 1)
        self.assertEqual(len(self.inbox_names("_무시")), 2)

    def test_empty_answer_file_waits(self):
        self.store.create_room("빈 답", "본문")
        (self.store.inbox / "r1-1.answer.md").write_text("  \n", encoding="utf-8")
        self.assertEqual(self.store.ingest(), 0)
        self.assertIn("r1-1.answer.md", self.inbox_names())

    def test_paused_room_keeps_answer_until_resume(self):
        self.store.create_room("멈춤", "본문")
        self.store.set_state("r1", "pause")
        (self.store.inbox / "r1-1.answer.md").write_text("답", encoding="utf-8")
        self.assertEqual(self.store.ingest(), 0)
        self.assertIn("r1-1.answer.md", self.inbox_names())
        self.store.set_state("r1", "resume")
        self.assertEqual(self.store.ingest(), 1)

    def test_revise_rewrites_request_with_feedback(self):
        self.store.create_room("수정", "본문")
        self.store.submit_answer("r1", "첫 답", 1)
        room = self.store.revise("r1", "날짜를 더 크게 써 주세요")
        self.assertEqual(room["steps"][0]["status"], "waiting")
        text = (self.store.inbox / "r1-1.request.md").read_text(encoding="utf-8")
        self.assertIn("날짜를 더 크게 써 주세요", text)
        self.assertIn("첫 답", text)
        self.store.submit_answer("r1", "고친 답", 1)
        room = self.store.approve("r1")
        finals = [o["text"] for o in room["outputs"] if o.get("final")]
        self.assertEqual(finals, ["고친 답"])

    def test_stop_moves_request_aside_and_blocks_answers(self):
        self.store.create_room("중단", "본문")
        room = self.store.set_state("r1", "stop")
        self.assertEqual(room["status"], "stopped")
        self.assertEqual([n for n in self.inbox_names() if n.endswith(".request.md")], [])
        with self.assertRaises(RoomError):
            self.store.submit_answer("r1", "늦은 답")
        with self.assertRaises(RoomError):
            self.store.set_state("r1", "resume")

    def test_validation(self):
        with self.assertRaises(RoomError):
            self.store.create_room("", "본문")
        with self.assertRaises(RoomError):
            self.store.create_room("t", "b", [{"name": "x", "agent": "gemini"}])
        with self.assertRaises(RoomError):
            self.store.create_room("t", "b", [], "each")
        with self.assertRaises(RoomError):
            self.store.create_room("t", "b", None, "sometimes")
        with self.assertRaises(RoomError):
            self.store.detail("../etc")
        with self.assertRaises(RoomError):
            self.store.submit_answer("r1", "x" * (rooms.MAX_TEXT + 1))

    def test_cards_follow_linked_room(self):
        card = self.store.create_card({"title": "스토어 소개 문구 검토", "priority": "high", "due": "2026-12-18"})
        self.assertEqual(card["column"], "todo")
        self.assertFalse(card["linked"])
        card = self.store.update_card(card["id"], {"column": "review"})
        self.assertEqual(card["column"], "review")
        room = self.store.room_from_card(card["id"])
        ov = self.store.overview()
        linked = ov["cards"][0]
        self.assertEqual(linked["roomId"], room["id"])
        self.assertEqual(linked["column"], "doing")
        self.assertEqual(linked["roomStatus"], "응답 대기")
        with self.assertRaises(RoomError):
            self.store.update_card(card["id"], {"column": "done"})
        self.store.submit_answer(room["id"], "답", 1)
        self.assertEqual(self.store.overview()["cards"][0]["column"], "review")
        self.assertEqual(self.store.overview()["pendingApprovals"], 1)
        with self.assertRaises(RoomError):
            self.store.create_card({"title": "x", "priority": "max"})
        with self.assertRaises(RoomError):
            self.store.create_card({"title": "x", "due": "12/18"})

    def test_new_card_with_room(self):
        self.store.create_room("새 카드 같이", "본문", new_card=True)
        ov = self.store.overview()
        self.assertEqual(len(ov["cards"]), 1)
        self.assertTrue(ov["cards"][0]["linked"])


class RoomsMcpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-rooms-mcp-"))
        self.store = RoomStore(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def call(self, method, params=None, mid=1):
        return rooms_mcp.handle(self.store, {"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}})

    def test_protocol_and_tools(self):
        init = self.call("initialize", {"protocolVersion": "2025-06-18"})
        self.assertEqual(init["result"]["serverInfo"]["name"], "jin-rooms")
        self.assertIsNone(rooms_mcp.handle(self.store, {"jsonrpc": "2.0", "method": "notifications/initialized"}))
        names = [t["name"] for t in self.call("tools/list")["result"]["tools"]]
        self.assertEqual(names, ["rooms_requests", "rooms_read_request", "rooms_answer"])
        self.assertEqual(self.call("nope")["error"]["code"], -32601)

    def test_answer_through_mcp_reaches_room(self):
        self.store.create_room("MCP 답", "본문", [{"name": "기획", "agent": "codex3"}])
        listed = self.call("tools/call", {"name": "rooms_requests", "arguments": {"agent": "codex3"}})
        items = json.loads(listed["result"]["content"][0]["text"])
        self.assertEqual(items[0]["room"], "r1")
        read = self.call("tools/call", {"name": "rooms_read_request", "arguments": {"room": "r1", "step": 1}})
        self.assertIn("대표 요청", read["result"]["content"][0]["text"])
        ans = self.call("tools/call", {"name": "rooms_answer", "arguments": {"room": "r1", "step": 1, "text": "MCP 결과"}})
        self.assertNotIn("isError", ans["result"])
        self.assertEqual(self.store.ingest(), 1)
        room = self.store.detail("r1")
        self.assertEqual(room["outputs"][0]["via"], "mcp")
        bad = self.call("tools/call", {"name": "rooms_answer", "arguments": {"room": "r1", "step": 1, "text": "또"}})
        self.assertTrue(bad["result"]["isError"])


class RoomsApiTest(unittest.TestCase):
    """server.py 를 실제로 띄워 /api/rooms · /api/cards 를 HTTP 로 확인합니다."""

    @classmethod
    def setUpClass(cls):
        import test_api
        cls.tmp = Path(tempfile.mkdtemp(prefix="jin-rooms-api-"))
        base = test_api.make_copy(cls.tmp)
        cls.srv = test_api.ServerProcess(base, worker=False)
        cls.base = base

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_room_api_flow(self):
        s, doc = self.srv.json("/api/rooms")
        self.assertEqual(s, 200)
        self.assertEqual(len(doc["agents"]), 12)
        self.assertIn("lemon", {a["id"] for a in doc["agents"]})
        self.assertEqual({a["id"] for a in doc["agents"]} & {"dots1", "dots2", "dots3",
                                                             "pickle1", "pickle2", "pickle3", "pickle4"},
                         {"dots1", "dots2", "dots3", "pickle1", "pickle2", "pickle3", "pickle4"})
        s, doc = self.srv.json("/api/rooms", "POST", {"title": "API 방", "request": "본문", "newCard": True})
        self.assertEqual(s, 200, doc)
        rid = doc["room"]["id"]
        s, doc = self.srv.json("/api/rooms/%s/answer" % rid, "POST", {"text": "화면에서 넣은 답", "step": 1})
        self.assertEqual(doc["room"]["steps"][0]["status"], "review")
        s, doc = self.srv.json("/api/rooms/%s/answer" % rid, "POST", {"text": "x", "step": "1"})
        self.assertEqual(s, 400)
        s, doc = self.srv.json("/api/rooms/%s/approve" % rid, "POST", {})
        self.assertEqual(doc["room"]["current"], 2)
        (self.base / "data" / "rooms-inbox" / ("%s-2.answer.md" % rid)).write_text("파일 답", encoding="utf-8")
        s, doc = self.srv.json("/api/rooms/" + rid)
        self.assertEqual(doc["room"]["steps"][1]["status"], "review")
        s, doc = self.srv.json("/api/rooms/%s/revise" % rid, "POST", {"text": "더 짧게"})
        self.assertEqual(doc["room"]["steps"][1]["status"], "waiting")
        s, doc = self.srv.json("/api/rooms/%s/pause" % rid, "POST", {})
        self.assertEqual(doc["room"]["status"], "paused")
        s, doc = self.srv.json("/api/rooms/%s/stop" % rid, "POST", {})
        self.assertEqual(doc["room"]["status"], "stopped")
        s, doc = self.srv.json("/api/rooms/zz9/approve", "POST", {})
        self.assertEqual(s, 404)
        s, doc = self.srv.json("/api/rooms/%s/explode" % rid, "POST", {})
        self.assertEqual(s, 404)

    def test_cards_api_and_privacy(self):
        s, doc = self.srv.json("/api/cards", "POST", {"title": "카드", "priority": "urgent", "column": "todo"})
        self.assertEqual(s, 200, doc)
        cid = doc["card"]["id"]
        s, doc = self.srv.json("/api/cards/" + cid, "POST", {"column": "done"})
        self.assertEqual(doc["card"]["column"], "done")
        s, doc = self.srv.json("/api/cards/%s/room" % cid, "POST", {"approval": "auto"})
        self.assertEqual(doc["room"]["approval"], "auto")
        s, doc = self.srv.json("/api/cards/" + cid, "POST", {"column": "todo"})
        self.assertEqual(s, 409)
        # 요청 · 답 글은 정적 파일로 새지 않습니다
        for p in ("/data/rooms.json", "/data/rooms-inbox/r1-1.request.md"):
            status, _ = self.srv.get(p)
            self.assertIn(status, (403, 404), p)

    def test_telegram_api_without_network(self):
        s, doc = self.srv.json("/api/telegram")
        self.assertEqual(s, 200)
        self.assertFalse(doc["configured"])
        self.assertNotIn("token", doc)
        s, doc = self.srv.json("/api/telegram", "POST", {"action": "token", "token": "nope"})
        self.assertEqual(s, 400)
        s, doc = self.srv.json("/api/telegram", "POST", {"action": "pair"})
        self.assertEqual(s, 409)
        s, doc = self.srv.json("/api/telegram", "POST", {"action": "explode"})
        self.assertEqual(s, 400)
        status, _ = self.srv.get("/data/telegram.json")
        self.assertIn(status, (403, 404))

    def test_cross_site_write_blocked(self):
        s, doc = self.srv.json("/api/rooms", "POST", {"title": "x"}, headers={"Origin": "http://evil.example"})
        self.assertEqual(s, 403)


if __name__ == "__main__":
    unittest.main()
