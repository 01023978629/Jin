"""DB v4 — 일감·승인·릴레이·원싸이클·게시 큐 표와 기존 DB 올리기."""

import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db  # noqa: E402


class DbSchemaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-db4-")
        self.path = Path(self.tmp.name) / "t.db"
        self.conn = db.connect(self.path)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_schema_version_is_four_and_tables_exist(self):
        self.assertEqual(db.schema_version(self.conn), "4")
        names = {
            row["name"]
            for row in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        for table in ("work_queue", "approval_queue", "relay_runs", "one_cycle_sites", "publish_queue"):
            self.assertIn(table, names)

    def test_v3_database_is_migrated_without_losing_rows(self):
        legacy = Path(self.tmp.name) / "v3.db"
        conn = sqlite3.connect(legacy)
        conn.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            "CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,"
            " status TEXT NOT NULL, started_at TEXT NOT NULL, started_epoch REAL NOT NULL);"
        )
        conn.execute("INSERT INTO meta VALUES ('schema_version', '3')")
        conn.execute("INSERT INTO runs (kind, status, started_at, started_epoch) VALUES ('review','completed','2026-12-01T00:00:00+09:00', 1.0)")
        conn.commit()
        conn.close()
        upgraded = db.connect(legacy)
        try:
            self.assertEqual(db.schema_version(upgraded), "4")
            row = upgraded.execute("SELECT kind FROM runs").fetchone()
            self.assertEqual(row["kind"], "review")
        finally:
            upgraded.close()

    def test_future_schema_is_refused(self):
        other = Path(self.tmp.name) / "future.db"
        conn = sqlite3.connect(other)
        conn.executescript("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);")
        conn.execute("INSERT INTO meta VALUES ('schema_version', '99')")
        conn.commit()
        conn.close()
        with self.assertRaises(db.SchemaError):
            db.connect(other)


class WorkQueueDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-wq-")
        self.conn = db.connect(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def enqueue(self, key, **kwargs):
        kind = kwargs.pop("kind", "dev_patch")
        return db.enqueue_task(self.conn, task_key=key, kind=kind, title=f"일 {key}", **kwargs)

    def test_enqueue_is_idempotent(self):
        first = self.enqueue("a")
        second = self.enqueue("a")
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(db.task_stats(self.conn)["total"], 1)

    def test_enqueue_requires_key_and_title(self):
        with self.assertRaises(ValueError):
            db.enqueue_task(self.conn, task_key="", kind="dev_patch", title="x")
        with self.assertRaises(ValueError):
            db.enqueue_task(self.conn, task_key="k", kind="dev_patch", title=" ")

    def test_claim_prefers_priority_then_age(self):
        low = self.enqueue("low", priority=2)
        high = self.enqueue("high", priority=9)
        same1 = self.enqueue("same1", priority=5)
        claimed = db.claim_task(self.conn, worker="codex1")
        self.assertEqual(claimed["id"], high["id"])
        self.assertEqual(claimed["status"], "running")
        self.assertEqual(claimed["attempts"], 1)
        next_one = db.claim_task(self.conn, worker="codex2")
        self.assertEqual(next_one["id"], same1["id"])
        self.assertEqual(db.get_task(self.conn, low["id"])["status"], "queued")

    def test_claim_skips_not_before(self):
        future = (datetime.now().astimezone() + timedelta(hours=2)).isoformat(timespec="seconds")
        self.enqueue("later", not_before=future)
        self.assertIsNone(db.claim_task(self.conn, worker="codex1"))

    def test_claim_can_be_limited_to_kinds_or_ids(self):
        a = self.enqueue("a", kind="review")
        b = self.enqueue("b", kind="dev_patch")
        picked = db.claim_task(self.conn, worker="codex1", kinds=["dev_patch"])
        self.assertEqual(picked["id"], b["id"])
        picked2 = db.claim_task(self.conn, worker="codex1", only_ids=[a["id"]])
        self.assertEqual(picked2["id"], a["id"])

    def test_expired_lease_returns_to_queue(self):
        task = self.enqueue("a")
        db.claim_task(self.conn, worker="codex1", lease_s=10, now=datetime.now().timestamp() - 100)
        self.assertEqual(db.expire_leases(self.conn), 1)
        row = db.get_task(self.conn, task["id"])
        self.assertEqual(row["status"], "queued")
        self.assertIsNone(row["worker"])

    def test_finish_task_only_from_running(self):
        task = self.enqueue("a")
        self.assertFalse(db.finish_task(self.conn, task["id"], status="done"))
        db.claim_task(self.conn, worker="codex1")
        self.assertTrue(db.finish_task(self.conn, task["id"], result={"ok": True}))
        row = db.get_task(self.conn, task["id"])
        self.assertEqual(row["status"], "done")
        self.assertEqual(row["result"], {"ok": True})
        with self.assertRaises(ValueError):
            db.finish_task(self.conn, task["id"], status="running")

    def test_fail_task_retries_then_fails(self):
        task = self.enqueue("a", max_attempts=2)
        db.claim_task(self.conn, worker="codex1")
        after_first = db.fail_task(self.conn, task["id"], "boom", retry_backoff_s=0)
        self.assertEqual(after_first["status"], "queued")
        self.assertEqual(after_first["attempts"], 1)
        db.claim_task(self.conn, worker="codex1")
        after_second = db.fail_task(self.conn, task["id"], "boom again", retry_backoff_s=0)
        self.assertEqual(after_second["status"], "failed")
        self.assertIn("boom again", after_second["error"])

    def test_requeue_and_cancel(self):
        task = self.enqueue("a")
        db.claim_task(self.conn, worker="codex1")
        db.finish_task(self.conn, task["id"], status="done")
        self.assertTrue(db.requeue_task(self.conn, task["id"]))
        self.assertEqual(db.get_task(self.conn, task["id"])["status"], "queued")
        self.assertTrue(db.cancel_task(self.conn, task["id"], reason="안 함"))
        self.assertEqual(db.get_task(self.conn, task["id"])["status"], "cancelled")

    def test_list_and_stats(self):
        self.enqueue("a")
        self.enqueue("b", kind="review")
        self.enqueue("c")
        db.claim_task(self.conn, worker="codex1")
        stats = db.task_stats(self.conn)
        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["by_status"], {"queued": 2, "running": 1})
        self.assertEqual(stats["due"], 2)
        self.assertEqual(len(db.list_tasks(self.conn, status="queued")), 2)
        self.assertEqual(len(db.list_tasks(self.conn, kind="review")), 1)


class ApprovalDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-appr-")
        self.conn = db.connect(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def request(self, key="m1", **kwargs):
        return db.request_approval(
            self.conn, item_key=key, kind=kwargs.pop("kind", "merge"),
            title=kwargs.pop("title", "병합"), **kwargs
        )

    def test_request_validation(self):
        with self.assertRaises(ValueError):
            db.request_approval(self.conn, item_key="", kind="merge", title="x")
        with self.assertRaises(ValueError):
            db.request_approval(self.conn, item_key="k", kind="nope", title="x")
        with self.assertRaises(ValueError):
            db.request_approval(self.conn, item_key="k", kind="merge", title="x", risk="huge")
        with self.assertRaises(ValueError):
            db.request_approval(self.conn, item_key="k", kind="merge", title=" ")

    def test_request_is_idempotent(self):
        first = self.request()
        second = self.request()
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertEqual(first["id"], second["id"])

    def test_decision_changes_once(self):
        item = self.request()
        approved = db.decide_approval(self.conn, item["id"], approve=True, note="좋아")
        self.assertTrue(approved["changed"])
        self.assertEqual(approved["status"], "approved")
        again = db.decide_approval(self.conn, item["id"], approve=False)
        self.assertFalse(again["changed"])
        self.assertEqual(again["status"], "approved")
        self.assertEqual(again["decision_note"], "좋아")

    def test_missing_item_returns_none(self):
        self.assertIsNone(db.decide_approval(self.conn, 999, approve=True))

    def test_list_and_stats(self):
        self.request("m1", kind="merge")
        self.request("p1", kind="publish", risk="medium")
        item = self.request("b1", kind="billing", risk="high")
        db.decide_approval(self.conn, item["id"], approve=False)
        self.assertEqual(len(db.list_approvals(self.conn)), 2)
        self.assertEqual(len(db.list_approvals(self.conn, status="rejected")), 1)
        stats = db.approval_stats(self.conn)
        self.assertEqual(stats["pending"], 2)
        self.assertEqual(stats["pending_by_kind"]["merge"], 1)

    def test_expire_old_pending(self):
        item = self.request()
        old = (datetime.now().astimezone() - timedelta(days=10)).isoformat(timespec="seconds")
        self.conn.execute("UPDATE approval_queue SET created_at = ? WHERE id = ?", (old, item["id"]))
        self.conn.commit()
        self.assertEqual(db.expire_approvals(self.conn, hours=72), 1)
        self.assertEqual(db.get_approval(self.conn, item["id"])["status"], "expired")


class RelayDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-relay-")
        self.conn = db.connect(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_start_heartbeat_finish(self):
        relay_id = db.start_relay_run(self.conn, workers=["codex1", "codex2"])
        db.heartbeat_relay(
            self.conn, relay_id, stage="execute", provider="codex1",
            checkpoint={"cycle": 2}, cycles_completed=2, tasks_done=3,
        )
        row = db.get_relay_run(self.conn, relay_id)
        self.assertEqual(row["status"], "running")
        self.assertEqual(row["stage"], "execute")
        self.assertEqual(row["active_provider"], "codex1")
        self.assertEqual(row["checkpoint"], {"cycle": 2})
        self.assertEqual(row["tasks_done"], 3)
        self.assertEqual(row["workers"], ["codex1", "codex2"])
        self.assertIsNotNone(row["heartbeat_at_age_s"])
        db.finish_relay_run(self.conn, relay_id, "completed")
        self.assertEqual(db.latest_relay_run(self.conn)["status"], "completed")

    def test_unknown_stage_or_status_rejected(self):
        relay_id = db.start_relay_run(self.conn)
        with self.assertRaises(ValueError):
            db.heartbeat_relay(self.conn, relay_id, stage="nope")
        with self.assertRaises(ValueError):
            db.heartbeat_relay(self.conn, relay_id, status="nope")
        with self.assertRaises(ValueError):
            db.finish_relay_run(self.conn, relay_id, "nope")

    def test_stale_relay_is_marked_interrupted(self):
        relay_id = db.start_relay_run(self.conn)
        old = (datetime.now() - timedelta(hours=2)).isoformat(timespec="seconds")
        self.conn.execute("UPDATE relay_runs SET heartbeat_at = ?, started_at = ? WHERE id = ?",
                          (old, old, relay_id))
        self.conn.commit()
        self.assertEqual(db.mark_relay_interrupted(self.conn, minutes=10), 1)
        self.assertEqual(db.get_relay_run(self.conn, relay_id)["status"], "interrupted")
        self.assertIsNotNone(db.resumable_relay_run(self.conn))

    def test_cooldown_run_is_resumable(self):
        relay_id = db.start_relay_run(self.conn)
        db.heartbeat_relay(self.conn, relay_id, status="cooldown", stage="cooldown")
        self.assertEqual(db.resumable_relay_run(self.conn)["id"], relay_id)


class OneCycleDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-oc-")
        self.conn = db.connect(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_upsert_and_list(self):
        db.upsert_one_cycle_site(
            self.conn, site_key="s1", name="현장 하나", aliases=["별칭"],
            sources=["field_app"], stages={"1_일감출처": {"closed": True}},
            open_stages=["4_내역서"], blocked=[{"stage": "4_내역서", "reason": "없음"}],
            work_date="2026-11-23", partner="누수나라",
        )
        rows = db.list_one_cycle_sites(self.conn)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["aliases"], ["별칭"])
        self.assertEqual(rows[0]["open_stages"], ["4_내역서"])
        self.assertEqual(rows[0]["stages"]["1_일감출처"]["closed"], True)
        self.assertEqual(len(db.list_one_cycle_sites(self.conn, only_open=True)), 1)

    def test_upsert_requires_key(self):
        with self.assertRaises(ValueError):
            db.upsert_one_cycle_site(self.conn, site_key="", name="x")

    def test_prune_keeps_named_keys(self):
        for key in ("a", "b", "c"):
            db.upsert_one_cycle_site(self.conn, site_key=key, name=key, open_stages=[])
        self.assertEqual(db.prune_one_cycle_sites(self.conn, ["a", "c"]), 1)
        self.assertEqual({row["site_key"] for row in db.list_one_cycle_sites(self.conn)}, {"a", "c"})


class PublishDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-pub-")
        self.conn = db.connect(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_enqueue_dedup_and_counts(self):
        day = "2026-12-11"
        first = db.enqueue_publish(self.conn, channel="danggeun", title="글", dedup_key="k1",
                                   scheduled_for=day)
        second = db.enqueue_publish(self.conn, channel="danggeun", title="글", dedup_key="k1",
                                    scheduled_for=day)
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(db.publish_counts(self.conn, day), {"danggeun": 1})

    def test_publish_status_validation_and_mark(self):
        with self.assertRaises(ValueError):
            db.enqueue_publish(self.conn, channel="", title="x")
        item = db.enqueue_publish(self.conn, channel="meta", title="x", dedup_key="m")
        self.assertTrue(db.mark_publish(self.conn, item["id"], "posted", url="http://x"))
        row = db.list_publish(self.conn, status="posted")[0]
        self.assertEqual(row["url"], "http://x")
        self.assertIsNotNone(row["posted_at"])
        with self.assertRaises(ValueError):
            db.mark_publish(self.conn, item["id"], "nope")

    def test_list_filters(self):
        db.enqueue_publish(self.conn, channel="danggeun", title="a", dedup_key="1", scheduled_for="2026-12-11")
        db.enqueue_publish(self.conn, channel="threads", title="b", dedup_key="2", scheduled_for="2026-12-12")
        self.assertEqual(len(db.list_publish(self.conn, day="2026-12-11")), 1)
        self.assertEqual(len(db.list_publish(self.conn, channel="threads")), 1)

    def test_counts_include_only_live_statuses(self):
        item = db.enqueue_publish(self.conn, channel="danggeun", title="a", dedup_key="1",
                                  scheduled_for="2026-12-11")
        db.mark_publish(self.conn, item["id"], "skipped")
        self.assertEqual(db.publish_counts(self.conn, "2026-12-11"), {})


if __name__ == "__main__":
    unittest.main()
