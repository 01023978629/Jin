"""승인 기반 게시 준비기 — approved 만 실행, ready→dispatched→posted, 이력."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import approval_queue, auto_publisher, db, publish_queue  # noqa: E402


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-publish-")
        self.base = Path(self.tmp.name)
        self.conn = db.connect(self.base / "loop_runs.db")
        self.conn.execute("DELETE FROM approval_queue")
        self.conn.execute("DELETE FROM publish_queue")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def make(self, *, channel="danggeun", status="queued", approve=None, title=None):
        approval = approval_queue.request(
            self.conn,
            kind="publish",
            title=title or f"{channel} 글",
            subject=f"{channel}-{approve}-{status}-{title or ''}",
            payload={"channel": channel},
        )
        if approve is True:
            approval_queue.approve(self.conn, approval["id"])
        elif approve is False:
            approval_queue.reject(self.conn, approval["id"])
        row = publish_queue.enqueue(
            self.conn,
            channel=channel,
            title=title or f"{channel} 사례",
            body="예시 본문",
            case_key="예시현장A",
            approval_id=approval["id"],
        )
        return approval, row["item"]

    def test_only_approved_prepared(self):
        _, approved_row = self.make(channel="danggeun", approve=True, title="승인 글")
        _, pending_row = self.make(channel="meta", approve=None, title="대기 글")
        _, rejected_row = self.make(channel="threads", approve=False, title="거절 글")

        result = auto_publisher.prepare(self.conn, root=self.base)
        self.assertEqual(result["prepared"], 1)
        self.assertEqual([item["publish_id"] for item in result["items"]], [approved_row["id"]])
        skipped_ids = {item["publish_id"] for item in result["skipped_items"]}
        self.assertEqual(skipped_ids, {pending_row["id"], rejected_row["id"]})
        self.assertEqual(result["skipped"], 2)
        self.assertTrue((self.base / "data" / "publish_dispatch.json").is_file())

    def test_unapproved_rows_untouched(self):
        _, pending_row = self.make(channel="meta", approve=None)
        _, rejected_row = self.make(channel="threads", approve=False)
        auto_publisher.prepare(self.conn, root=self.base)
        statuses = {row["id"]: row["status"] for row in db.list_publish(self.conn, limit=10)}
        self.assertEqual(statuses[pending_row["id"]], "queued")
        self.assertEqual(statuses[rejected_row["id"]], "queued")
        history = auto_publisher.load_history(self.base / "data" / "publish_dispatch.json")
        self.assertEqual(history["items"], [])

    def test_package_files_for_each_channel(self):
        for channel in ("manmool", "danggeun", "kakaomap", "meta", "threads"):
            with self.subTest(channel=channel):
                self.make(channel=channel, approve=True, title=f"{channel} 사례")
        result = auto_publisher.prepare(self.conn, root=self.base)
        self.assertEqual(result["prepared"], 5)
        for item in result["items"]:
            files = item["package"]["files"]
            self.assertTrue(files)
            for name in files:
                self.assertTrue((self.base / name).is_file(), name)
        manmool = next(item for item in result["items"] if item["channel"] == "manmool")
        self.assertTrue(any(name.endswith("case.md") for name in manmool["package"]["files"]))
        self.assertTrue(any(name.endswith("index-entry.json") for name in manmool["package"]["files"]))

    def test_prepare_marks_publish_staged(self):
        _, row = self.make(approve=True, channel="danggeun")
        auto_publisher.prepare(self.conn, root=self.base)
        stored = next(item for item in db.list_publish(self.conn, limit=10) if item["id"] == row["id"])
        self.assertEqual(stored["status"], "staged")

    def test_prepare_is_idempotent(self):
        self.make(approve=True, channel="danggeun")
        first = auto_publisher.prepare(self.conn, root=self.base)
        second = auto_publisher.prepare(self.conn, root=self.base)
        self.assertEqual(first["prepared"], 1)
        self.assertEqual(second["prepared"], 0)
        self.assertEqual(second["skipped"], 1)
        history = auto_publisher.load_history(self.base / "data" / "publish_dispatch.json")
        self.assertEqual(len(history["items"]), 1)

    def test_dispatch_and_posted_transitions(self):
        self.make(approve=True, channel="danggeun")
        prepared = auto_publisher.prepare(self.conn, root=self.base)
        dispatch_id = prepared["items"][0]["id"]

        early = auto_publisher.mark_posted  # noqa: F841 - 이름만 확인
        with self.assertRaises(auto_publisher.PublisherError):
            auto_publisher.mark_posted(self.conn, dispatch_id, root=self.base)

        moved = auto_publisher.dispatch(self.conn, [dispatch_id], root=self.base)
        self.assertEqual(moved["dispatched"], 1)
        posted = auto_publisher.mark_posted(self.conn, dispatch_id, url="https://example.com/p/1", root=self.base)
        self.assertTrue(posted["changed"])
        self.assertEqual(posted["item"]["status"], "posted")

        history = auto_publisher.load_history(self.base / "data" / "publish_dispatch.json")
        item = history["items"][0]
        self.assertEqual(item["status"], "posted")
        self.assertEqual(item["url"], "https://example.com/p/1")
        rows = db.list_publish(self.conn, status="posted", limit=10)
        self.assertEqual(len(rows), 1)
        again = auto_publisher.mark_posted(self.conn, dispatch_id, root=self.base)
        self.assertFalse(again["changed"])

    def test_assert_approved_blocks_pending(self):
        approval, _ = self.make(approve=None)
        with self.assertRaises(auto_publisher.PublisherError):
            auto_publisher.assert_approved(self.conn, approval["id"])
        approval_queue.approve(self.conn, approval["id"])
        self.assertTrue(auto_publisher.is_approved(self.conn, approval["id"]))

    def test_blockers_lists_unapproved(self):
        self.make(approve=None, channel="meta")
        blocked = auto_publisher.blockers(self.conn)
        self.assertEqual(len(blocked), 1)
        self.assertIn("승인", blocked[0]["reason"])

    def test_match_by_payload_publish_id(self):
        approval = approval_queue.request(
            self.conn, kind="publish", title="payload 로 붙는 글", subject="payload-link",
            payload={"channel": "danggeun"},
        )
        row = publish_queue.enqueue(
            self.conn, channel="danggeun", title="payload 로 붙는 글", body="본문",
        )["item"]
        self.conn.execute(
            "UPDATE approval_queue SET payload = ? WHERE id = ?",
            (json.dumps({"publish_id": row["id"]}, ensure_ascii=False), approval["id"]),
        )
        self.conn.commit()
        approval_queue.approve(self.conn, approval["id"])
        result = auto_publisher.prepare(self.conn, root=self.base)
        self.assertEqual(result["prepared"], 1)
        self.assertEqual(result["items"][0]["approval_id"], approval["id"])

    def test_unknown_channel_rejected(self):
        approval = approval_queue.request(
            self.conn, kind="publish", title="이상한 채널", subject="bad-channel",
        )
        approval_queue.approve(self.conn, approval["id"])
        self.conn.execute(
            "INSERT INTO publish_queue (dedup_key, channel, title, body, status, created_at, updated_at, approval_id)"
            " VALUES ('bad', 'blogger', '제목', '본문', 'queued', ?, ?, ?)",
            (db.now_iso(), db.now_iso(), approval["id"]),
        )
        self.conn.commit()
        with self.assertRaises(auto_publisher.PublisherError):
            auto_publisher.prepare(self.conn, root=self.base)

    def test_summary_counts(self):
        self.make(approve=True, channel="danggeun")
        auto_publisher.prepare(self.conn, root=self.base)
        summary = auto_publisher.summary(self.conn, root=self.base)
        self.assertEqual(summary["counts"]["ready"], 1)
        self.assertEqual(summary["counts"]["posted"], 0)


if __name__ == "__main__":
    unittest.main()
