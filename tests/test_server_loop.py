#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin v5.6 — 서버 쪽 루프 규칙 · 일시정지/재개 단위 테스트.

server.py 를 모듈로 불러 오지만 실제 data/ 파일은 건드리지 않습니다
(setUp 에서 경로를 임시 폴더로 바꿔치기하고 tearDown 에서 되돌립니다).
HTTP 서버는 띄우지 않습니다 — 여기서는 함수 단위만 검증합니다.
"""

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import server  # noqa: E402


class ServerStateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._orig = (server.QUEUE_FILE, server.RUNTIME_FILE, server.LOGS_FILE)
        server.QUEUE_FILE = base / "command-queue.json"
        server.RUNTIME_FILE = base / "runtime-state.json"
        server.LOGS_FILE = base / "server-logs.json"
        server.write_json(server.QUEUE_FILE, {
            "schema": "jin-command-queue/1", "updatedAt": "", "items": [
                {"id": "c-run", "status": "running", "text": "실행 중 루프", "team": "lead"},
                {"id": "c-wait", "status": "queued", "text": "대기 작업", "team": "lead"},
                {"id": "c-done", "status": "done", "text": "끝난 작업", "team": "lead"},
            ]})
        server.write_json(server.RUNTIME_FILE, server.runtime_default())
        with server.PAUSE_LOCK:
            server.PAUSE_EVENTS.clear()

    def tearDown(self):
        server.QUEUE_FILE, server.RUNTIME_FILE, server.LOGS_FILE = self._orig
        with server.PAUSE_LOCK:
            server.PAUSE_EVENTS.clear()
        self._tmp.cleanup()

    def item(self, iid):
        for it in server.queue_doc()["items"]:
            if it["id"] == iid:
                return it
        return None

    def test_restart_recovers_only_waiters(self):
        server.queue_wait("c-run", "메모리 대기 · 물리 여유")
        server.recover_waiters()
        self.assertEqual(self.item("c-run")["status"], "queued")
        self.assertNotIn("heavyWait", self.item("c-run"))
        self.assertEqual(self.item("c-done")["status"], "done")

    def test_wait_timeout_can_retry(self):
        from unittest.mock import patch
        with patch.object(server.HEAVY, "slot", side_effect=server.heavy_queue.WaitExpired):
            server.finish_item(self.item("c-run"))
        item = self.item("c-run")
        self.assertEqual(item["status"], "wait_timeout")
        self.assertEqual(server.queue_stats([item])["failed"], 0)
        self.assertEqual(server.retry_item("c-run")["item"]["status"], "queued")

    def test_loop_rules_default_and_saved(self):
        rt = server.load_runtime()
        self.assertEqual(rt["loop_rules"]["maxRounds"], 3)
        self.assertTrue(rt["loop_rules"]["ask_before_commit_pr"])

        rt["loop_rules"] = server.normalize_loop_rules({"require_zero_issues": False, "maxRounds": 5})
        server.write_json(server.RUNTIME_FILE, rt)
        again = server.load_runtime()["loop_rules"]
        self.assertFalse(again["require_zero_issues"])
        self.assertEqual(again["maxRounds"], 5)
        # 범위를 벗어난 값은 잘라서 저장합니다
        self.assertEqual(server.normalize_loop_rules({"maxRounds": 9})["maxRounds"], 5)
        self.assertEqual(server.normalize_loop_rules({"maxRounds": -1})["maxRounds"], 1)

    def test_normalize_loop_request(self):
        self.assertEqual(server.normalize_loop_request({"enabled": False, "maxRounds": 2}),
                         {"enabled": False, "maxRounds": 2})
        self.assertEqual(server.normalize_loop_request(True), {"enabled": True, "maxRounds": 3})
        self.assertIsNone(server.normalize_loop_request("nope"))
        self.assertEqual(server.normalize_loop_request({"maxRounds": 99})["maxRounds"], 5)

    def test_enqueue_keeps_loop_config(self):
        item = server.enqueue_command("T3 루프 지시", run_kind="coding", repo="Jin",
                                      loop={"enabled": True, "maxRounds": 2}, item_id="c-loop")
        self.assertEqual(item["loop"], {"enabled": True, "maxRounds": 2})
        self.assertEqual(self.item("c-loop")["loop"]["maxRounds"], 2)

    def test_pause_only_running(self):
        res = server.pause_item("c-wait", True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "not_running")
        res = server.pause_item("c-done", True)
        self.assertFalse(res["ok"])

        res = server.pause_item("c-run", True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "paused")
        self.assertTrue(self.item("c-run")["paused"])
        ev = server.pause_event("c-run")
        self.assertIsNotNone(ev)
        self.assertTrue(ev.is_set())

        res = server.pause_item("c-run", False)
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "resumed")
        self.assertFalse(self.item("c-run")["paused"])
        self.assertFalse(server.pause_event("c-run").is_set())

    def test_pause_gate_waits_until_resumed(self):
        """pause_gate 는 이벤트가 풀릴 때까지 기다렸다가 돌아옵니다 (짧게 확인)."""
        import threading
        import time
        ev = server.pause_event("c-run", create=True)
        ev.set()
        done = {"at": 0.0}

        def worker():
            server.pause_gate("c-run", "검토하기")
            done["at"] = time.time()

        t0 = time.time()
        th = threading.Thread(target=worker)
        th.start()
        time.sleep(0.35)
        self.assertTrue(self.item("c-run")["paused"])
        self.assertEqual(done["at"], 0.0)
        server.pause_event("c-run").clear()
        th.join(timeout=3)
        self.assertFalse(th.is_alive())
        self.assertGreaterEqual(done["at"] - t0, 0.3)
        self.assertFalse(self.item("c-run").get("paused"))

    def test_queue_stats_counts_paused(self):
        server.set_item_flag("c-run", paused=True)
        st = server.queue_stats(server.queue_doc()["items"])
        self.assertEqual(st["paused"], 1)
        self.assertEqual(st["running"], 1)
        self.assertEqual(st["queued"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
