"""승인 큐 — 위험도·한 번 결정·일감에서 옮기기·만료."""

import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import approval_queue, db, work_queue  # noqa: E402


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-appr2-")
        self.conn = db.connect(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_request_default_risk(self):
        merge = approval_queue.request(self.conn, kind="merge", title="병합", subject="pr-7")
        publish = approval_queue.request(self.conn, kind="publish", title="게시", subject="post-1")
        other = approval_queue.request(self.conn, kind="other", title="기타", subject="o")
        self.assertEqual(merge["risk"], "high")
        self.assertEqual(publish["risk"], "medium")
        self.assertEqual(other["risk"], "low")
        self.assertEqual(merge["item_key"], "merge:pr-7")

    def test_request_rejects_unknown_kind_or_risk(self):
        with self.assertRaises(approval_queue.ApprovalError):
            approval_queue.request(self.conn, kind="teleport", title="x")
        with self.assertRaises(approval_queue.ApprovalError):
            approval_queue.request(self.conn, kind="merge", title="x", risk="extreme")

    def test_approve_and_reject(self):
        item = approval_queue.request(self.conn, kind="publish", title="게시", subject="a")
        approved = approval_queue.approve(self.conn, item["id"], note="올려")
        self.assertEqual(approved["status"], "approved")
        self.assertTrue(approved["changed"])
        self.assertIn("채널", approved["next"])
        self.assertTrue(approval_queue.is_approved(self.conn, item["item_key"]))

        other = approval_queue.request(self.conn, kind="merge", title="병합", subject="b")
        rejected = approval_queue.reject(self.conn, other["id"], note="아직")
        self.assertEqual(rejected["status"], "rejected")
        self.assertFalse(approval_queue.is_approved(self.conn, other["item_key"]))
        self.assertEqual(approval_queue.status_of(self.conn, other["item_key"]), "rejected")

    def test_second_decision_is_noop_with_reason(self):
        item = approval_queue.request(self.conn, kind="merge", title="병합", subject="c")
        approval_queue.approve(self.conn, item["id"])
        again = approval_queue.reject(self.conn, item["id"])
        self.assertFalse(again["changed"])
        self.assertIn("이미", again["reason"])
        self.assertEqual(again["status"], "approved")

    def test_missing_item(self):
        self.assertIsNone(approval_queue.approve(self.conn, 999))

    def test_pending_and_summary(self):
        approval_queue.request(self.conn, kind="billing", title="청구", subject="x")
        approval_queue.request(self.conn, kind="publish", title="게시", subject="y")
        summary = approval_queue.summary(self.conn)
        self.assertEqual(summary["pending"], 2)
        self.assertEqual(summary["high_risk"], 1)
        self.assertIsNotNone(summary["oldest_pending_at"])
        self.assertEqual(len(summary["items"]), 2)
        self.assertEqual(len(approval_queue.pending(self.conn, kind="billing")), 1)

    def test_decide_many(self):
        items = [
            approval_queue.request(self.conn, kind="publish", title=f"게시{i}", subject=f"k{i}")
            for i in range(3)
        ]
        results = approval_queue.decide_many(self.conn, [item["id"] for item in items], approve=True)
        self.assertEqual(len(results), 3)
        self.assertEqual(db.approval_stats(self.conn)["pending"], 0)

    def test_request_for_task_maps_kind(self):
        blog = work_queue.add(self.conn, kind="naver_blog", title="블로그 글", subject="case-1")
        item = approval_queue.request_for_task(self.conn, blog, summary="검토 통과", payload={"url": "x"})
        self.assertIsNotNone(item)
        self.assertEqual(item["kind"], "publish")
        self.assertEqual(item["payload"]["task_key"], blog["task_key"])
        self.assertEqual(item["id"], db.request_approval(
            self.conn, item_key=item["item_key"], kind="publish", title="x"
        )["id"])

        code = work_queue.add(self.conn, kind="dev_patch", title="코드", subject="case-2")
        self.assertIsNone(approval_queue.request_for_task(self.conn, code))

        merge = work_queue.add(self.conn, kind="merge", title="병합", subject="pr-2")
        merge_item = approval_queue.request_for_task(self.conn, merge)
        self.assertEqual(merge_item["kind"], "merge")

    def test_expire(self):
        item = approval_queue.request(self.conn, kind="publish", title="게시", subject="old")
        old = (datetime.now().astimezone() - timedelta(days=5)).isoformat(timespec="seconds")
        self.conn.execute("UPDATE approval_queue SET created_at = ? WHERE id = ?", (old, item["id"]))
        self.conn.commit()
        self.assertEqual(approval_queue.expire(self.conn, hours=48), 1)
        self.assertEqual(approval_queue.status_of(self.conn, item["item_key"]), "expired")

    def test_summary_step_writes_json(self):
        approval_queue.request(self.conn, kind="merge", title="병합", subject="z")
        with tempfile.TemporaryDirectory() as folder:
            db_path = str(Path(folder) / "t.db")
            conn = db.connect(db_path)
            try:
                approval_queue.request(conn, kind="merge", title="병합2", subject="z2")
            finally:
                conn.close()
            result = approval_queue.summary_step(
                {"out": str(Path(folder) / "approvals.json")}, {"db_path": db_path, "workdir": folder}
            )
            self.assertTrue(result["ok"])
            self.assertEqual(result["pending"], 1)
            self.assertTrue(Path(result["report"]).is_file())


if __name__ == "__main__":
    unittest.main()
