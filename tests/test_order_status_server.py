"""실제 서버를 띄우지 않고 임시 큐와 화면 저장 파일을 대조합니다."""
import os
from threading import Event
from unittest.mock import Mock, patch

from test_ux_flow import UnitBase, server


class OrderStatusTest(UnitBase):
    def setUp(self):
        super().setUp()
        isolated = patch.multiple(server, WAKE=Event(), RUNTIME_SIG={"sig": None}, say=Mock())
        isolated.start()
        self.addCleanup(isolated.stop)

    def request(self, endpoint, body=None):
        handler = Mock(spec=server.Handler)
        handler._body.return_value = body
        if endpoint == "command":
            server.Handler._api_command(handler)
        else:
            server.Handler._api_runtime(handler, "GET" if body is None else "POST")
        handler._err.assert_not_called()
        handler._json.assert_called_once()
        return handler._json.call_args.args[0]

    def submit(self, ident="a"):
        self.request("command", {"id": ident, "text": "원문 " + ident, "kind": "dry-run"})

    def assert_statuses(self, **expected):
        # GET이 응답할 때만 보정해도 통과하는 일이 없도록 파일을 직접 확인합니다.
        for path, key in [(server.QUEUE_FILE, "items"), (server.RUNTIME_FILE, "orders")]:
            rows = server.read_json(path, {})[key]
            self.assertEqual({r["id"]: r["status"] for r in rows}, expected, path)

    def test_submit_claim_finish_retry_and_cancel(self):
        self.submit()
        self.assert_statuses(a="queued")
        for status in ("done", "failed", "wait_timeout"):
            item = server.claim_next()
            self.assert_statuses(a="running")
            mode = "wait_timeout" if status == "wait_timeout" else "dry-run"
            with patch.object(server, "run_command_action", return_value=(status == "done", mode, "", {})):
                server.finish_item(item)
            self.assert_statuses(a=status)
            server.retry_item("a")
            self.assert_statuses(a="queued")
        server.cancel_item("a")
        self.assert_statuses(a="canceled")

    def test_worker_is_not_woken_until_order_is_saved_and_followups_are_not_orders(self):
        with patch.object(server.WAKE, "set", side_effect=lambda: self.assert_statuses(a="queued")):
            self.submit()
        server.enqueue_command("후속", kind="후속", item_id="follow")
        self.assertEqual([r["id"] for r in server.load_runtime()["orders"]], ["a"])
        self.assertEqual([r["id"] for r in server.queue_doc()["items"]], ["follow", "a"])

    def test_batch_orders_and_an_older_local_copy_survive_post(self):
        rows = server.revise_commands({"mode": "create", "team": "lead", "loop": False,
                                       "rows": [{"text": text, "repo": "Jin"} for text in ("가", "나")]})
        server.cancel_item(rows[0]["id"])
        rt = self.request("runtime", {"orders": [{"id": "browser", "status": "진행 중"}]})["runtime"]
        self.assertEqual([(o["text"], o["status"]) for o in rt["orders"][:2]], [("나", "queued"), ("가", "canceled")])
        self.assertEqual(rt["orders"][2], {"id": "browser", "status": "진행 중"})

    def test_phone_and_pc_get_same_order_step_and_status(self):
        self.request("command", {"id": "a", "text": "원문", "step": 2, "stepDate": "2026-12-22"})
        self.request("command", {"id": "b", "text": "다른 지시", "step": 6, "stepDate": "2026-12-22"})
        server.cancel_item("a")
        for cls in (server.Handler, server.PhoneHandler):
            handler = Mock(spec=cls)
            cls._api_queue(handler)
            queue = handler._json.call_args.args[0]["items"]
            cls._api_runtime(handler, "GET")
            orders = handler._json.call_args.args[0]["runtime"]["orders"]
            for rows in (queue, orders):
                other, item = rows
                self.assertNotIn("step", other)
                self.assertEqual((item["step"], item["stepDate"], item["status"]), (2, "2026-12-22", "canceled"))

    def test_health_reports_briefing_override_without_exposing_the_path(self):
        handler = Mock(spec=server.PhoneHandler)
        handler._this_pc = False
        handler.server = Mock(server_address=("example", 0))
        with patch.multiple(server, BRIEFING=None, PICKLE_DRIVE=None, WATCHDOG=None,
                            sources_summary=lambda: {}, agent_settings_view=lambda settings: {}):
            for off, path, expected in [("1", "private-path", "company"), ("1", "", "server"), ("", "", "")]:
                with patch.dict(os.environ, JIN_BRIEFING_OFF=off, JIN_COMPANY_CONFIG=path):
                    server.PhoneHandler._api_health(handler)
                    doc = handler._json.call_args.args[0]
                    self.assertEqual(doc["briefingDisabledBy"], expected)
                    self.assertNotIn("private-path", str(doc))

    def test_restart_restores_waiters_and_closes_interrupted_commands(self):
        for ident in ("waiting", "stopped", "running", "cancel"):
            self.submit(ident)
            server.claim_next()
        for ident in ("waiting", "stopped"):
            server.queue_wait(ident, "메모리 대기")
        for ident in ("stopped", "cancel"):
            server.cancel_item(ident)
        server.recover_waiters()
        self.assert_statuses(waiting="queued", stopped="canceled", running="running", cancel="running")
        server.recover_interrupted_commands()
        self.assert_statuses(waiting="queued", stopped="canceled", running="failed", cancel="canceled")

    def test_restart_repairs_finished_order_even_without_interruption(self):
        server.write_json(server.QUEUE_FILE, {"items": [{"id": "a", "status": "done"}]})
        rt = {"orders": [{"id": "a", "status": "진행 중"}], "settings": {"custom": 1},
              "decisions": [{"id": "d"}], "other": True}
        server.write_json(server.RUNTIME_FILE, rt)
        server.recover_interrupted_commands()
        rt["orders"][0]["status"] = "done"
        self.assertEqual(server.read_json(server.RUNTIME_FILE, {}), rt)

    def test_stale_tab_cannot_remove_or_rewrite_commands_but_can_save_decisions_and_settings(self):
        self.submit("a")
        self.submit("b")
        server.revise_commands({"mode": "edit", "rows": [{"id": "a", "original": "원문 a", "text": "수정"}]})
        server.cancel_item("a")
        self.request("runtime", {"decisions": [{"id": "d1"}], "settings": {"limit": {"threshold": 80}}})
        self.request("runtime", {"orders": [{"id": "a", "text": "원문 a", "status": "진행 중"}],
                                 "decisions": [{"id": "d2"}], "settings": {"limit": {"autoSwitch": False}}})
        self.assert_statuses(a="canceled", b="queued")
        rt = server.read_json(server.RUNTIME_FILE, {})
        self.assertEqual({r["id"]: r["text"] for r in rt["orders"]}, {"a": "수정", "b": "원문 b"})
        self.assertEqual([d["id"] for d in rt["decisions"]], ["d2", "d1"])
        self.assertEqual(rt["settings"]["limit"], {"threshold": 80, "autoSwitch": False})

    def test_runtime_write_failure_preserves_queue_and_get_shows_actual_status(self):
        self.submit()
        write = server.write_json

        def fail_runtime(path, doc):
            if path == server.RUNTIME_FILE:
                raise OSError("저장 실패")
            write(path, doc)

        with patch.object(server, "record_swallowed_error") as log, patch.object(server, "write_json", fail_runtime):
            server.cancel_item("a")
            log.assert_called_once()
        self.assertEqual(server.queue_doc()["items"][0]["status"], "canceled")
        self.assertEqual(server.read_json(server.RUNTIME_FILE, {})["orders"][0]["status"], "queued")
        self.assertEqual(self.request("runtime")["runtime"]["orders"][0]["status"], "canceled")

    def test_runtime_post_takes_routines_lock_before_state_lock(self):
        acquired = []
        with patch.object(server.ROUTINES, "lock") as routines, patch.object(server, "STATE_LOCK") as state:
            routines.__enter__.side_effect = lambda: acquired.append("routines")
            state.__enter__.side_effect = lambda: acquired.append("state")
            self.request("runtime", {"orders": []})
        self.assertEqual(acquired[:2], ["routines", "state"])
