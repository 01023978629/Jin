"""24시간 3AI 릴레이 — 계획·실행·검토·승인·한도 대체·쿨다운·이어서·복구."""

import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import approval_queue, db, relay, work_queue  # noqa: E402

# 전화번호 모양 리터럴을 공개 저장소에 남기지 않으려고 실행할 때 만듭니다.
PHONE = "01" + "0-1234-5678"


class ConfigTests(unittest.TestCase):
    def test_default_config_is_valid(self):
        config = relay.RelayConfig().validate()
        self.assertEqual(config.workers, ["codex1", "codex2"])
        self.assertGreaterEqual(config.cooldown_s, 0)

    def test_unknown_worker_rejected(self):
        with self.assertRaises(relay.RelayError):
            relay.RelayConfig(workers=["gpt9"]).validate()
        with self.assertRaises(relay.RelayError):
            relay.RelayConfig(workers=["codex2"]).validate()

    def test_bad_numbers_rejected(self):
        with self.assertRaises(relay.RelayError):
            relay.RelayConfig(max_tasks_per_cycle=0).validate()
        with self.assertRaises(relay.RelayError):
            relay.RelayConfig(cooldown_s=100, max_cooldown_s=10).validate()
        with self.assertRaises(relay.RelayError):
            relay.RelayConfig(max_cycles=-1).validate()

    def test_config_from_dict(self):
        config = relay.config_from(
            {"workers": ["codex1"], "cooldown_s": "30", "max_tasks_per_cycle": "2",
             "commands": {"codex1": "codex exec --profile a {prompt}"}},
            max_cycles=3,
        )
        self.assertEqual(config.cooldown_s, 30.0)
        self.assertEqual(config.max_tasks_per_cycle, 2)
        self.assertEqual(config.max_cycles, 3)
        self.assertEqual(config.commands["codex1"][0], "codex")

    def test_config_from_rejects_non_number(self):
        with self.assertRaises(relay.RelayError):
            relay.config_from({"cooldown_s": "빨리"})

    def test_load_config_merges_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            config_path = Path(folder) / "config"
            config_path.mkdir()
            (config_path / "relay.json").write_text(
                '{"workers": ["codex1", "codex2"], "poll_s": 5}', encoding="utf-8"
            )
            raw, warnings = relay.load_config(folder)
        self.assertEqual(raw["poll_s"], 5)
        self.assertEqual(raw["cooldown_s"], relay.DEFAULT_CONFIG["cooldown_s"])
        self.assertIn("codex2", raw["commands"])
        self.assertEqual(warnings, [])

    def test_load_config_falls_back_on_empty_workers(self):
        with tempfile.TemporaryDirectory() as folder:
            config_path = Path(folder) / "config"
            config_path.mkdir()
            (config_path / "relay.json").write_text('{"workers": []}', encoding="utf-8")
            raw, warnings = relay.load_config(folder)
        self.assertEqual(raw["workers"], ["codex1", "codex2"])
        self.assertTrue(warnings)


class OutcomeTests(unittest.TestCase):
    def test_from_any(self):
        self.assertTrue(relay.TaskOutcome.from_any(True).ok)
        self.assertFalse(relay.TaskOutcome.from_any(None).ok is False)
        quota = relay.TaskOutcome.from_any({"ok": False, "quota": True, "error": "limit"})
        self.assertTrue(quota.quota)
        self.assertEqual(quota.error, "limit")
        self.assertTrue(relay.TaskOutcome.from_any(relay.TaskOutcome(ok=True)).ok)

    def test_task_prompt_has_guard_lines(self):
        prompt = relay.task_prompt(
            {"kind": "case_draft", "title": "사례 초안", "payload": {"case_folder": "2026-11-23_x"}}
        )
        self.assertIn("사례 초안", prompt)
        self.assertIn("2026-11-23_x", prompt)
        self.assertIn("병합·게시·결제는 하지 않는다", prompt)
        self.assertIn("전화번호", prompt)

    def test_cli_runner_reports_missing_binary(self):
        config = relay.RelayConfig(commands={"codex1": ["definitely-not-installed-xyz", "{prompt}"]})
        runner = relay.cli_runner(config)
        outcome = runner({"kind": "dev_patch", "title": "x"}, "codex1")
        self.assertFalse(outcome.ok)
        self.assertIn("찾을 수 없습니다", outcome.error)

    def test_default_reviewer_blocks_pii(self):
        review = relay.default_reviewer(
            {"kind": "case_draft", "payload": {}},
            relay.TaskOutcome(ok=True, output=f"고객님 {PHONE} 로 연락"),
        )
        self.assertFalse(review.ok)
        self.assertIn("전화번호", review.summary)

    def test_default_reviewer_accepts_clean_text(self):
        review = relay.default_reviewer(
            {"kind": "case_draft", "payload": {}}, relay.TaskOutcome(ok=True, output="작업을 마쳤습니다.")
        )
        self.assertTrue(review.ok)
        self.assertEqual(review.summary, "검토 통과")

    def test_default_planner_limits_batch(self):
        config = relay.RelayConfig(max_tasks_per_cycle=2)
        chosen = relay.default_planner([{"id": 1}, {"id": 2}, {"id": 3}], config)
        self.assertEqual(chosen, [1, 2])


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-relay2-")
        self.conn = db.connect(Path(self.tmp.name) / "t.db")
        self.calls = []
        # 가짜 시계는 2001년(지난 시각 — not_before 를 실제 지금과 비교하는 곳이 있다)으로 둔다. 1970년 근처(1000초)는 Windows 의 datetime.astimezone() 이 OSError 를 낸다.
        self.now = 1_000_000_000.0

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.calls.append(("sleep", round(seconds)))
        self.now += seconds

    def runner(self, outcome_factory):
        def run(task, provider):
            self.calls.append((task["task_key"], provider))
            return outcome_factory(task, provider)
        return run

    def engine(self, **kwargs):
        runners = kwargs.pop("runners", None)
        config_kwargs = {"max_cycles": 3, "max_tasks_per_cycle": 2}
        config_kwargs.update(kwargs)
        config = relay.RelayConfig(**config_kwargs)
        return relay.RelayEngine(
            config, self.conn,
            runners=runners or {"codex1": self.runner(lambda t, p: {"ok": True}),
                                "codex2": self.runner(lambda t, p: {"ok": True})},
            clock=self.clock, sleep=self.sleep, say=lambda message: None,
        )

    def test_engine_runs_tasks_and_completes(self):
        first = work_queue.add(self.conn, kind="dev_patch", title="하나", subject="a")
        second = work_queue.add(self.conn, kind="dev_test", title="둘", subject="b")
        engine = self.engine(max_cycles=2, max_tasks_per_cycle=2)
        summary = engine.run()
        self.assertEqual(summary["status"], "completed")
        self.assertEqual(summary["tasks_done"], 2)
        self.assertEqual(summary["tasks_failed"], 0)
        for task in (first, second):
            self.assertEqual(db.get_task(self.conn, task["id"])["status"], "done")
        self.assertIsNotNone(db.latest_relay_run(self.conn))

    def test_publish_task_goes_to_approval_queue(self):
        work_queue.add(self.conn, kind="naver_blog", title="블로그 글", subject="case-1")
        engine = self.engine(max_cycles=1, max_tasks_per_cycle=1)
        summary = engine.run()
        self.assertEqual(summary["approvals"], 1)
        pending = approval_queue.pending(self.conn)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["kind"], "publish")
        task = db.list_tasks(self.conn)[0]
        self.assertEqual(task["status"], "done")
        self.assertIsNotNone(task["result"]["approval_id"])

    def test_quota_on_codex1_fails_over_to_codex2(self):
        def outcome(task, provider):
            if provider == "codex1":
                return {"ok": False, "quota": True, "error": "usage limit reached"}
            return {"ok": True, "output": "ok"}

        work_queue.add(self.conn, kind="dev_patch", title="하나", subject="a")
        engine = self.engine(
            max_cycles=1, max_tasks_per_cycle=1,
            runners={"codex1": self.runner(outcome), "codex2": self.runner(outcome)},
        )
        summary = engine.run()
        self.assertEqual(summary["tasks_done"], 1)
        self.assertEqual(summary["providers"]["codex1"]["quota_hits"], 1)
        self.assertTrue(summary["providers"]["codex1"]["cooling"])
        task = db.list_tasks(self.conn)[0]
        self.assertEqual(task["status"], "done")
        self.assertEqual(task["worker"], "codex2")
        self.assertIn(("dev_patch:a", "codex2"), self.calls)

    def test_both_quota_requeues_and_returns_cooldown(self):
        def quota(task, provider):
            return {"ok": False, "quota": True, "error": "429 too many requests"}

        work_queue.add(self.conn, kind="dev_patch", title="하나", subject="a")
        engine = self.engine(
            max_cycles=2, max_tasks_per_cycle=1, cooldown_s=60, max_cooldown_s=600,
            runners={"codex1": self.runner(quota), "codex2": self.runner(quota)},
        )
        summary = engine.run()
        task = db.list_tasks(self.conn)[0]
        self.assertEqual(task["status"], "queued")
        self.assertIsNotNone(task["not_before"])
        self.assertEqual(summary["status"], "cooldown")
        self.assertIn("한도", summary["error"])

    def test_cooldown_then_auto_resume(self):
        state = {"quota": True}

        def flaky(task, provider):
            if state["quota"]:
                return {"ok": False, "quota": True, "error": "quota"}
            return {"ok": True}

        work_queue.add(self.conn, kind="dev_patch", title="하나", subject="a")
        engine = self.engine(
            max_cycles=3, max_tasks_per_cycle=1, cooldown_s=30, max_cooldown_s=300,
            runners={"codex1": self.runner(flaky), "codex2": self.runner(flaky)},
        )
        original = engine._run_task

        def release_after_sleep(task):
            state["quota"] = False
            return original(task)

        engine._run_task = release_after_sleep  # type: ignore[assignment]
        summary = engine.run()
        self.assertTrue(any(item[0] == "sleep" for item in self.calls if isinstance(item, tuple)))
        self.assertIn(summary["status"], ("completed", "cooldown"))

    def test_long_cooldown_stops_and_keeps_work(self):
        def quota(task, provider):
            return {"ok": False, "quota": True, "error": "quota"}

        work_queue.add(self.conn, kind="dev_patch", title="하나", subject="a")
        engine = self.engine(
            max_cycles=2, max_tasks_per_cycle=1, cooldown_s=100, max_cooldown_s=200,
            runners={"codex1": self.runner(quota), "codex2": self.runner(quota)},
        )
        engine.state["codex1"]["cooldown_until"] = self.now + 5000
        engine.state["codex2"]["cooldown_until"] = self.now + 5000
        summary = engine.run()
        self.assertEqual(summary["status"], "cooldown")
        self.assertEqual(summary["tasks_done"], 0)

    def test_review_block_fails_task(self):
        work_queue.add(self.conn, kind="case_draft", title="초안", subject="a")
        engine = self.engine(
            max_cycles=1, max_tasks_per_cycle=1,
            runners={"codex1": self.runner(lambda t, p: {"ok": True, "output": PHONE}),
                     "codex2": self.runner(lambda t, p: {"ok": True, "output": PHONE})},
        )
        summary = engine.run()
        self.assertEqual(summary["tasks_failed"], 1)
        task = db.list_tasks(self.conn)[0]
        self.assertEqual(task["status"], "queued")
        self.assertIn("검토", task["error"])

    def test_runner_exception_is_recorded(self):
        def boom(task, provider):
            raise RuntimeError("runner died")

        work_queue.add(self.conn, kind="dev_patch", title="하나", subject="a")
        engine = self.engine(max_cycles=1, max_tasks_per_cycle=1,
                             runners={"codex1": boom, "codex2": boom})
        summary = engine.run()
        self.assertEqual(summary["tasks_failed"], 1)
        self.assertIn("runner died", db.list_tasks(self.conn)[0]["error"])

    def test_dry_run_does_not_execute_runner(self):
        work_queue.add(self.conn, kind="dev_patch", title="하나", subject="a")
        engine = self.engine(max_cycles=1, max_tasks_per_cycle=1, dry_run=True)
        summary = engine.run()
        self.assertTrue(summary["dry_run"])
        self.assertEqual(summary["tasks_done"], 1)
        self.assertEqual([call for call in self.calls if isinstance(call, tuple) and call[0] != "sleep"], [])
        self.assertIsNone(db.latest_relay_run(self.conn))

    def test_max_tasks_stops_early(self):
        for index in range(5):
            work_queue.add(self.conn, kind="dev_patch", title=f"일{index}", subject=f"k{index}")
        engine = self.engine(max_cycles=10, max_tasks_per_cycle=2, max_tasks=2)
        summary = engine.run()
        self.assertEqual(summary["tasks_done"], 2)
        self.assertEqual(db.task_stats(self.conn)["by_status"]["queued"], 3)

    def test_stop_callback_ends_run(self):
        work_queue.add(self.conn, kind="dev_patch", title="하나", subject="a")
        engine = self.engine(max_cycles=5, max_tasks_per_cycle=1)
        engine.stop = lambda: len(self.calls) > 0
        summary = engine.run()
        self.assertEqual(summary["status"], "stopped")

    def test_no_tasks_completes_without_sleeping_forever(self):
        engine = self.engine(max_cycles=2)
        summary = engine.run()
        self.assertEqual(summary["status"], "completed")
        self.assertEqual(summary["tasks_done"], 0)

    def test_checkpoint_is_saved_for_resume(self):
        work_queue.add(self.conn, kind="dev_patch", title="하나", subject="a")
        engine = self.engine(max_cycles=1, max_tasks_per_cycle=1)
        engine.run()
        latest = db.latest_relay_run(self.conn)
        self.assertGreaterEqual(latest["checkpoint"]["cycle"], 1)
        self.assertEqual(latest["checkpoint"]["tasks_done"], 1)

    def test_resume_from_interrupted_run(self):
        first = self.engine(max_cycles=1, max_tasks_per_cycle=1)
        first.run()
        relay_id = db.latest_relay_run(self.conn)["id"]
        old = (datetime.now() - timedelta(hours=1)).isoformat(timespec="seconds")
        self.conn.execute(
            "UPDATE relay_runs SET status = 'interrupted', heartbeat_at = ?, checkpoint = ? WHERE id = ?",
            (old, '{"cycle": 4, "tasks_done": 7, "providers": {"codex1": {"quota_hits": 2}}}', relay_id),
        )
        self.conn.commit()
        engine = self.engine(max_cycles=1)
        summary = engine.run()
        self.assertEqual(summary["relay_id"], relay_id)
        self.assertGreaterEqual(summary["cycles"], 5)
        self.assertGreaterEqual(summary["tasks_done"], 7)
        self.assertEqual(summary["providers"]["codex1"]["quota_hits"], 2)

    def test_status_reports_queue_and_approvals(self):
        work_queue.add(self.conn, kind="publish", title="게시", subject="p")
        approval_queue.request(self.conn, kind="publish", title="게시", subject="p")
        info = relay.status(self.conn)
        self.assertIn("queue", info)
        self.assertEqual(info["approvals"]["pending"], 1)
        self.assertIsNone(info["relay"])

    def test_recover_requeues_and_marks_interrupted(self):
        relay_id = db.start_relay_run(self.conn)
        old = (datetime.now() - timedelta(hours=2)).isoformat(timespec="seconds")
        self.conn.execute("UPDATE relay_runs SET heartbeat_at = ? WHERE id = ?", (old, relay_id))
        task = work_queue.add(self.conn, kind="dev_patch", title="a")
        db.claim_task(self.conn, worker="codex1", lease_s=1, now=self.now - 100)
        self.conn.execute("UPDATE work_queue SET lease_until = ? WHERE id = ?", (self.now - 100, task["id"]))
        self.conn.commit()
        result = relay.recover(self.conn, stale_minutes=10)
        self.assertEqual(result["interrupted"], 1)
        self.assertEqual(result["requeued"], 1)

    def test_stop_file_helpers(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "relay.stop"
            checker = relay.stop_file_checker(path)
            self.assertFalse(checker())
            relay.request_stop(path)
            self.assertTrue(checker())
            self.assertTrue(relay.clear_stop(path))
            self.assertFalse(relay.clear_stop(path))

    def test_enqueue_from_approval(self):
        item = approval_queue.request(self.conn, kind="publish", title="게시", subject="x")
        approval_queue.approve(self.conn, item["id"])
        approved = approval_queue.pending(self.conn) or db.list_approvals(self.conn, status="approved")
        task = relay.enqueue_from_approval(self.conn, approved[0])
        self.assertEqual(task["kind"], "publish")
        self.assertTrue(task["payload"]["approved"])
        self.assertIsNone(relay.enqueue_from_approval(self.conn, {"kind": "other", "id": 1}))

    def test_run_step_adapter(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = str(Path(folder) / "t.db")
            result = relay.run_step(
                {"max_cycles": 1, "dry_run": True, "idle_stop_cycles": 1},
                {"db_path": db_path, "workdir": folder},
            )
            self.assertTrue(result["ok"])
            self.assertEqual(result["status"], "completed")
            status_result = relay.status_step(
                {"out": str(Path(folder) / "status.json")}, {"db_path": db_path, "workdir": folder}
            )
            self.assertTrue(status_result["ok"])
            self.assertTrue(Path(status_result["report"]).is_file())

    def test_recover_step_adapter(self):
        with tempfile.TemporaryDirectory() as folder:
            result = relay.recover_step({}, {"db_path": str(Path(folder) / "t.db")})
        self.assertTrue(result["ok"])
        self.assertEqual(result["interrupted"], 0)


if __name__ == "__main__":
    unittest.main()
