"""일감 큐 — 종류·키·우선순위·집기·끝내기·승인 필요 여부."""

import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, work_queue  # noqa: E402


class KindTests(unittest.TestCase):
    def test_spec_for_known_kind(self):
        spec = work_queue.spec_for("case_draft")
        self.assertEqual(spec.label, "사례 초안")
        self.assertIsNone(spec.approval)
        self.assertEqual(spec.priority, 7)

    def test_unknown_kind_raises(self):
        with self.assertRaises(work_queue.WorkQueueError):
            work_queue.spec_for("teleport")

    def test_approval_kinds(self):
        for kind in ("naver_blog", "danggeun_post", "merge", "billing_send"):
            self.assertTrue(work_queue.needs_approval(kind), kind)
        for kind in ("case_draft", "dev_patch", "shorts", "statement", "collection"):
            self.assertFalse(work_queue.needs_approval(kind), kind)
        self.assertFalse(work_queue.needs_approval("nope"))
        self.assertEqual(work_queue.spec_for("merge").approval, "merge")

    def test_task_key_is_stable_and_readable(self):
        self.assertEqual(work_queue.task_key("case_draft", "2026-11-23_현장"), "case_draft:2026-11-23_현장")
        hashed = work_queue.task_key("dev_patch", None, extra="title")
        self.assertTrue(hashed.startswith("dev_patch:"))
        self.assertEqual(hashed, work_queue.task_key("dev_patch", None, extra="title"))
        self.assertNotEqual(hashed, work_queue.task_key("dev_patch", None, extra="other"))


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-wq2-")
        self.conn = db.connect(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_add_defaults_and_payload(self):
        task = work_queue.add(self.conn, kind="naver_blog", title="블로그 글", subject="사례1")
        self.assertEqual(task["status"], "queued")
        self.assertEqual(task["priority"], 6)
        self.assertEqual(task["payload"]["label"], "네이버 블로그")
        self.assertEqual(task["payload"]["approval_kind"], "publish")

    def test_add_priority_validation(self):
        with self.assertRaises(work_queue.WorkQueueError):
            work_queue.add(self.conn, kind="review", title="x", priority=0)
        with self.assertRaises(work_queue.WorkQueueError):
            work_queue.add(self.conn, kind="review", title="x", priority=11)

    def test_add_is_deduplicated_by_subject(self):
        first = work_queue.add(self.conn, kind="review", title="검토", subject="pr-1")
        second = work_queue.add(self.conn, kind="review", title="검토", subject="pr-1")
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])

    def test_add_many_and_missing_fields(self):
        items = work_queue.add_many(
            self.conn,
            [
                {"kind": "review", "title": "하나"},
                {"kind": "dev_test", "title": "둘"},
            ],
        )
        self.assertEqual(len(items), 2)
        with self.assertRaises(work_queue.WorkQueueError):
            work_queue.add_many(self.conn, [{"kind": "review"}])

    def test_claim_requires_worker(self):
        with self.assertRaises(work_queue.WorkQueueError):
            work_queue.claim(self.conn, worker="")

    def test_claim_complete_and_block(self):
        task = work_queue.add(self.conn, kind="dev_patch", title="고치기", subject="x")
        claimed = work_queue.claim(self.conn, worker="codex1")
        self.assertEqual(claimed["id"], task["id"])
        self.assertTrue(work_queue.complete(self.conn, claimed, {"ok": True}))
        self.assertEqual(db.get_task(self.conn, task["id"])["status"], "done")

        other = work_queue.add(self.conn, kind="merge", title="병합", subject="y")
        work_queue.claim(self.conn, worker="codex1")
        self.assertTrue(work_queue.block(self.conn, other, "대표 확인 필요"))
        row = db.get_task(self.conn, other["id"])
        self.assertEqual(row["status"], "blocked")
        self.assertEqual(row["result"], {"reason": "대표 확인 필요"})

    def test_fail_retries_with_backoff(self):
        task = work_queue.add(self.conn, kind="dev_test", title="시험", subject="z")
        work_queue.claim(self.conn, worker="codex1")
        updated = work_queue.fail(self.conn, task, "터짐", retry_backoff_s=60)
        self.assertEqual(updated["status"], "queued")
        self.assertIsNotNone(updated["not_before"])

    def test_assign_worker_records_actual_provider(self):
        task = work_queue.add(self.conn, kind="dev_patch", title="x")
        work_queue.claim(self.conn, worker="codex1")
        work_queue.assign_worker(self.conn, task["id"], "codex2")
        self.assertEqual(db.get_task(self.conn, task["id"])["worker"], "codex2")

    def test_open_tasks_and_due(self):
        a = work_queue.add(self.conn, kind="dev_patch", title="a")
        b = work_queue.add(self.conn, kind="dev_patch", title="b")
        claimed = work_queue.claim(self.conn, worker="codex1")
        self.assertEqual(claimed["id"], a["id"])
        work_queue.complete(self.conn, claimed)
        open_items = work_queue.open_tasks(self.conn)
        self.assertEqual({item["id"] for item in open_items}, {b["id"]})
        self.assertEqual(work_queue.due_count(self.conn), 1)

    def test_by_kind_validates(self):
        work_queue.add(self.conn, kind="review", title="검토")
        self.assertEqual(len(work_queue.by_kind(self.conn, "review")), 1)
        with self.assertRaises(work_queue.WorkQueueError):
            work_queue.by_kind(self.conn, "nope")

    def test_summary_shape(self):
        work_queue.add(self.conn, kind="case_draft", title="사례")
        work_queue.add(self.conn, kind="statement", title="내역서")
        summary = work_queue.summary(self.conn)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["due"], 2)
        self.assertEqual(summary["by_kind"]["case_draft"]["label"], "사례 초안")
        self.assertIsNotNone(summary["oldest_queued_at"])

    def test_seed_default_tasks_is_idempotent(self):
        first = work_queue.seed_default_tasks(self.conn, month="2026-11")
        second = work_queue.seed_default_tasks(self.conn, month="2026-11")
        self.assertEqual(sum(1 for item in first if item["created"]), 3)
        self.assertEqual(sum(1 for item in second if item["created"]), 0)
        self.assertEqual(db.task_stats(self.conn)["total"], 3)

    def test_seed_step_adapter(self):
        with tempfile.TemporaryDirectory() as folder:
            result = work_queue.seed_step({"month": "2026-11"}, {"db_path": str(Path(folder) / "t.db")})
        self.assertTrue(result["ok"])
        self.assertEqual(result["seeded"], 3)
        self.assertEqual(result["queued"], 3)


if __name__ == "__main__":
    unittest.main()
