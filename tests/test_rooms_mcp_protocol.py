#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""작업방 MCP(stdio) 프로토콜 입력 검증 — 잘못된 params · 처리기 예외에도 서버가 죽지 않는지.

scripts/rooms_mcp.py 는 Claude Code · 코덱스가 stdio 로 띄우는 서버입니다.
입력 한 줄이 잘못됐다고 예외로 프로세스가 끝나면, 그 뒤의 정상 요청까지 모두 끊깁니다.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import rooms_mcp  # noqa: E402
from rooms import RoomStore  # noqa: E402

SCRIPT = str(ROOT / "scripts" / "rooms_mcp.py")


class RoomsMcpProtocolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-rooms-mcp-proto-"))
        self.store = RoomStore(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def req(self, method, params=None, mid=1):
        msg = {"jsonrpc": "2.0", "id": mid, "method": method}
        if params is not None:
            msg["params"] = params
        return rooms_mcp.handle(self.store, msg)

    def test_non_object_params_returns_invalid_params(self):
        for params in (["x"], "x", 3, True, [{"name": "rooms_requests"}]):
            for method in ("tools/call", "tools/list", "initialize", "ping"):
                reply = self.req(method, params, mid=7)
                self.assertEqual(reply["jsonrpc"], "2.0")
                self.assertEqual(reply["id"], 7)
                self.assertEqual(reply["error"]["code"], -32602, (method, params))
                self.assertNotIn("result", reply)

    def test_missing_or_null_params_is_empty_object(self):
        self.assertEqual(self.req("ping")["result"], {})
        self.assertEqual(self.req("ping", None)["result"], {})
        names = [t["name"] for t in self.req("tools/list")["result"]["tools"]]
        self.assertEqual(names, ["rooms_requests", "rooms_read_request", "rooms_answer"])

    def test_notification_with_bad_params_gets_no_reply(self):
        msg = {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": ["x"]}
        self.assertIsNone(rooms_mcp.handle(self.store, msg))

    def test_falsy_and_null_ids_are_requests(self):
        self.assertEqual(self.req("ping", mid=0)["id"], 0)
        self.assertEqual(self.req("ping", mid="")["id"], "")
        null_id = rooms_mcp.handle(self.store, {"jsonrpc": "2.0", "id": None, "method": "ping"})
        self.assertEqual(null_id, {"jsonrpc": "2.0", "id": None, "result": {}})
        self.assertIsNone(rooms_mcp.handle(self.store, {"jsonrpc": "2.0", "method": "ping"}))

    def test_boolean_step_is_not_step_one(self):
        self.store.create_room("MCP 답", "본문", [{"name": "기획", "agent": "codex3"}])
        read = self.req("tools/call", {"name": "rooms_read_request", "arguments": {"room": "r1", "step": True}})
        self.assertTrue(read["result"]["isError"])
        ans = self.req("tools/call", {"name": "rooms_answer",
                                      "arguments": {"room": "r1", "step": True, "text": "x"}})
        self.assertTrue(ans["result"]["isError"])
        self.assertEqual(self.store.ingest(), 0)
        ok = self.req("tools/call", {"name": "rooms_read_request", "arguments": {"room": "r1", "step": 1}})
        self.assertIn("대표 요청", ok["result"]["content"][0]["text"])

    def test_invalid_message_and_method(self):
        self.assertEqual(rooms_mcp.handle(self.store, ["batch"])["error"]["code"], -32600)
        self.assertEqual(rooms_mcp.handle(self.store, "x")["error"]["code"], -32600)
        self.assertEqual(self.req(123)["error"]["code"], -32600)
        self.assertEqual(self.req("nope")["error"]["code"], -32601)

    def test_initialize_protocol_version_must_be_string(self):
        ok = self.req("initialize", {"protocolVersion": "2025-06-18"})
        self.assertEqual(ok["result"]["protocolVersion"], "2025-06-18")
        for bad in (123, "", ["2025-06-18"], {}):
            reply = self.req("initialize", {"protocolVersion": bad})
            self.assertEqual(reply["result"]["protocolVersion"], rooms_mcp.DEFAULT_PROTOCOL, bad)

    def test_non_object_arguments_still_work_as_before(self):
        reply = self.req("tools/call", {"name": "rooms_requests", "arguments": ["x"]})
        self.assertNotIn("isError", reply["result"])
        self.assertEqual(reply["result"]["content"][0]["text"], "답을 기다리는 요청이 없습니다.")

    def test_unknown_tool_is_tool_error_not_crash(self):
        reply = self.req("tools/call", {"name": "nope", "arguments": {}})
        self.assertTrue(reply["result"]["isError"])
        missing = self.req("tools/call", {})
        self.assertTrue(missing["result"]["isError"])

    def test_unhashable_room_returns_internal_error(self):
        args = {"room": [], "step": 1, "text": "x"}
        reply = self.req("tools/call", {"name": "rooms_answer", "arguments": args}, mid=9)
        self.assertEqual(reply["id"], 9)
        self.assertEqual(reply["error"]["code"], -32603)

    def test_handler_exception_returns_internal_error(self):
        with patch.object(rooms_mcp, "call_tool", side_effect=RuntimeError("boom")):
            reply = self.req("tools/call", {"name": "rooms_requests"}, mid=4)
        self.assertEqual(reply["id"], 4)
        self.assertEqual(reply["error"]["code"], -32603)
        self.assertNotIn("result", reply)

    def test_main_loop_survives_bad_params_and_handler_exception(self):
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": ["x"]}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                        "params": {"name": "rooms_answer", "arguments": {"room": [], "step": 1, "text": "x"}}}),
            "{not json",
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                        "params": {"name": "rooms_requests", "arguments": {}}}),
        ]
        stdin, stdout = io.BytesIO(("\n".join(lines) + "\n").encode("utf-8")), io.BytesIO()
        with patch.dict(os.environ, {"JIN_DATA": str(self.tmp)}), \
                patch.object(sys, "stdin", stdin), patch.object(sys, "stdout", stdout):
            rooms_mcp.main()
        replies = [json.loads(x) for x in stdout.getvalue().decode("utf-8").splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, None, 3, 4])
        self.assertEqual(replies[0]["error"]["code"], -32602)
        self.assertEqual(replies[1]["error"]["code"], -32603)
        self.assertEqual(replies[2]["error"]["code"], -32700)
        self.assertEqual(replies[3]["result"], {})
        self.assertNotIn("isError", replies[4]["result"])

    def test_main_survives_handle_raising(self):
        data = (json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n"
                + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
                + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}) + "\n").encode("utf-8")
        seen = []
        real_handle = rooms_mcp.handle

        def flaky(store, msg):
            seen.append(msg.get("id"))
            if len(seen) == 1:
                raise RuntimeError("boom")
            return real_handle(store, msg)

        stdin, stdout = io.BytesIO(data), io.BytesIO()
        with patch.dict(os.environ, {"JIN_DATA": str(self.tmp)}), \
                patch.object(rooms_mcp, "handle", side_effect=flaky), \
                patch.object(sys, "stdin", stdin), patch.object(sys, "stdout", stdout):
            rooms_mcp.main()
        replies = [json.loads(x) for x in stdout.getvalue().decode("utf-8").splitlines()]
        self.assertEqual(len(replies), 2)            # 알림에는 답하지 않습니다
        self.assertEqual(replies[0]["id"], 1)
        self.assertEqual(replies[0]["error"]["code"], -32603)
        self.assertEqual(replies[1], {"jsonrpc": "2.0", "id": 2, "result": {}})
        self.assertEqual(seen, [1, None, 2])

    def test_main_skips_blank_lines_and_bad_bytes(self):
        data = (b"\n   \n\xff\xfe\n"
                + json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8") + b"\n")
        stdin, stdout = io.BytesIO(data), io.BytesIO()
        with patch.dict(os.environ, {"JIN_DATA": str(self.tmp)}), \
                patch.object(sys, "stdin", stdin), patch.object(sys, "stdout", stdout):
            rooms_mcp.main()
        replies = [json.loads(x) for x in stdout.getvalue().decode("utf-8").splitlines()]
        self.assertEqual([r["id"] for r in replies], [None, 1])
        self.assertEqual(replies[0]["error"]["code"], -32700)
        self.assertEqual(replies[1]["result"], {})

    def test_stdio_process_stays_alive_in_cp949_env(self):
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": "x"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                        "params": {"name": "rooms_requests", "arguments": {}}}),
        ]
        env = dict(os.environ, JIN_DATA=str(self.tmp), PYTHONIOENCODING="cp949", PYTHONUTF8="0")
        proc = subprocess.run([sys.executable, SCRIPT], input=("\n".join(lines) + "\n").encode("utf-8"),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        replies = [json.loads(x) for x in proc.stdout.decode("utf-8").splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3])
        self.assertEqual(replies[0]["error"]["code"], -32602)
        self.assertEqual(replies[1]["result"], {})
        self.assertIn("요청이 없습니다", replies[2]["result"]["content"][0]["text"])

    def test_cp949_console_korean_roundtrip(self):
        self.store.create_room("한글 방", "본문", [{"name": "기획", "agent": "codex3"}])
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": "rooms_answer",
                                   "arguments": {"room": "r1", "step": 1, "text": "한글 답변 — ✓"}}},
                       ensure_ascii=False),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                        "params": {"name": "rooms_read_request",
                                   "arguments": {"room": "r1", "step": 1}}}, ensure_ascii=False),
        ]
        env = dict(os.environ, JIN_DATA=str(self.tmp), PYTHONIOENCODING="cp949", PYTHONUTF8="0")
        proc = subprocess.run([sys.executable, SCRIPT], input=("\n".join(lines) + "\n").encode("utf-8"),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        replies = [json.loads(x) for x in proc.stdout.decode("utf-8").splitlines()]
        self.assertIn("답을 수신함에 넣었습니다", replies[0]["result"]["content"][0]["text"])
        self.assertIn("대표 요청", replies[1]["result"]["content"][0]["text"])
        self.assertEqual(RoomStore(self.tmp).ingest(), 1)
        saved = list((self.tmp / "rooms-inbox" / "_받음").glob("*r1-1.answer.md"))
        self.assertEqual(len(saved), 1)
        self.assertIn("한글 답변 — ✓", saved[0].read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
