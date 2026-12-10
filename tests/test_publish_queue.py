"""게시 큐 — 당근 하루 5건·다음 날 예약·덧붙이기 금지(코덱스 할 일 파일)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, publish_queue  # noqa: E402


class LimitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-pub2-")
        self.conn = db.connect(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_load_limits_defaults_and_override(self):
        limits, warnings = publish_queue.load_limits(ROOT)
        self.assertEqual(limits["danggeun"], 5)
        self.assertEqual(warnings, [])
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config"
            config.mkdir()
            (config / "publish_limits.json").write_text('{"limits": {"danggeun": 2, "meta": 0}}', encoding="utf-8")
            limits, warnings = publish_queue.load_limits(folder)
        self.assertEqual(limits["danggeun"], 2)
        self.assertEqual(limits["meta"], 0)
        self.assertEqual(limits["threads"], publish_queue.DEFAULT_LIMITS["threads"])

    def test_dedup_key_stable(self):
        first = publish_queue.dedup_key("danggeun", "c1", "제목", "본문")
        second = publish_queue.dedup_key("danggeun", "c1", "제목", "본문")
        self.assertEqual(first, second)
        self.assertNotEqual(first, publish_queue.dedup_key("meta", "c1", "제목", "본문"))

    def test_usage_and_can_post(self):
        day = "2026-12-11"
        for index in range(5):
            publish_queue.enqueue(self.conn, channel="danggeun", title=f"글{index}", case_key=f"c{index}", day=day)
        info = publish_queue.usage(self.conn, "danggeun", day)
        self.assertEqual(info["used"], 5)
        self.assertEqual(info["remaining"], 0)
        self.assertTrue(info["full"])
        self.assertFalse(publish_queue.can_post(self.conn, "danggeun", day))
        self.assertTrue(publish_queue.can_post(self.conn, "meta", day))

    def test_sixth_post_rolls_to_next_day(self):
        day = "2026-12-11"
        for index in range(5):
            publish_queue.enqueue(self.conn, channel="danggeun", title=f"글{index}", case_key=f"c{index}", day=day)
        sixth = publish_queue.enqueue(self.conn, channel="danggeun", title="여섯째", case_key="c6", day=day)
        self.assertTrue(sixth["created"])
        self.assertTrue(sixth["rolled"])
        self.assertEqual(sixth["scheduled_for"], "2026-12-12")
        self.assertIn("넘겼습니다", sixth["reason"])

    def test_force_allows_same_day(self):
        day = "2026-12-11"
        for index in range(5):
            publish_queue.enqueue(self.conn, channel="danggeun", title=f"글{index}", case_key=f"c{index}", day=day)
        forced = publish_queue.enqueue(self.conn, channel="danggeun", title="강제", case_key="c9", day=day, force=True)
        self.assertFalse(forced["rolled"])
        self.assertEqual(forced["scheduled_for"], day)

    def test_duplicate_enqueue_is_not_created(self):
        first = publish_queue.enqueue(self.conn, channel="meta", title="글", body="본문", case_key="c")
        second = publish_queue.enqueue(self.conn, channel="meta", title="글", body="본문", case_key="c")
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertIn("이미", second["reason"])

    def test_next_free_day(self):
        day = "2026-12-11"
        for index in range(5):
            publish_queue.enqueue(self.conn, channel="danggeun", title=f"글{index}", case_key=f"c{index}", day=day)
        self.assertEqual(publish_queue.next_free_day(self.conn, "danggeun", start=day), "2026-12-12")
        self.assertEqual(publish_queue.next_free_day(self.conn, "meta", start=day), day)

    def test_mark_posted_and_summary(self):
        item = publish_queue.enqueue(self.conn, channel="danggeun", title="글", case_key="c")
        self.assertTrue(publish_queue.mark_posted(self.conn, item["item"]["id"], url="http://x"))
        summary = publish_queue.summary(self.conn)
        self.assertEqual(summary["day"], publish_queue.today())
        self.assertIn("limits", summary)
        self.assertTrue(any(channel["channel"] == "danggeun" for channel in summary["channels"]))
        posted = publish_queue.queue(self.conn, status="posted")
        self.assertEqual(posted[0]["url"], "http://x")

    def test_skip_marks_and_notes(self):
        item = publish_queue.enqueue(self.conn, channel="threads", title="글", case_key="c")
        self.assertTrue(publish_queue.skip(self.conn, item["item"]["id"], reason="중복"))
        row = publish_queue.queue(self.conn, status="skipped")[0]
        self.assertIn("중복", row["body"])

    def test_enqueue_drafts_skips_blocked(self):
        drafts = {
            "site": "○○아파트",
            "drafts": [
                {"channel": "danggeun", "title": "제목", "body": "본문", "status": "ok"},
                {"channel": "meta", "title": "제목", "body": "본문", "status": "blocked"},
            ],
        }
        result = publish_queue.enqueue_drafts(self.conn, drafts, case_key="○○아파트")
        self.assertFalse(result["ok"])
        self.assertEqual(result["queued"], 1)
        blocked = [item for item in result["items"] if not item.get("ok")]
        self.assertEqual(blocked[0]["channel"], "meta")

    def test_enqueue_drafts_channel_filter(self):
        drafts = {"site": "s", "drafts": [
            {"channel": "danggeun", "title": "t", "body": "b", "status": "ok"},
            {"channel": "threads", "title": "t", "body": "b", "status": "ok"},
        ]}
        result = publish_queue.enqueue_drafts(self.conn, drafts, channels=["threads"])
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["item"]["channel"], "threads")

    def test_enqueue_requires_channel(self):
        with self.assertRaises(ValueError):
            publish_queue.enqueue(self.conn, channel="", title="x")


class CodexTodoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-pub3-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_read_missing_returns_empty(self):
        data = publish_queue.read_codex_todo(self.base / "없음.json")
        self.assertEqual(data, {"items": [], "nextId": 1})

    def test_append_keeps_format_and_ids(self):
        path = self.base / "codex_todo.json"
        first = publish_queue.append_codex_task(path, "네이버 블로그 글 넣기 — ○○아파트")
        self.assertTrue(first["created"])
        self.assertEqual(first["item"]["id"], 1)
        self.assertEqual(first["nextId"], 2)
        second = publish_queue.append_codex_task(path, "네이버 클립 — ○○아파트", note="한도 뒤")
        self.assertEqual(second["item"]["id"], 2)
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(payload["nextId"], 3)
        self.assertEqual(len(payload["items"]), 2)
        self.assertEqual(set(payload["items"][0]), {"id", "at", "text", "src", "status", "doneAt", "note"})

    def test_append_is_deduplicated(self):
        path = self.base / "codex_todo.json"
        publish_queue.append_codex_task(path, "같은 글")
        again = publish_queue.append_codex_task(path, "같은 글")
        self.assertFalse(again["created"])
        self.assertEqual(len(json.loads(path.read_text(encoding="utf-8"))["items"]), 1)

    def test_existing_file_is_preserved(self):
        path = self.base / "codex_todo.json"
        path.write_text(json.dumps({"items": [
            {"id": 7, "at": "2026-12-03T13:38", "text": "옛 일", "src": "claude",
             "status": "waiting", "doneAt": "", "note": ""},
        ], "nextId": 8}, ensure_ascii=False, indent=1), encoding="utf-8")
        result = publish_queue.append_codex_task(path, "새 일")
        self.assertEqual(result["item"]["id"], 8)
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(payload["items"][0]["text"], "옛 일")

    def test_naver_tasks_filter(self):
        path = self.base / "codex_todo.json"
        publish_queue.append_codex_task(path, "네이버 블로그 글 넣기 — A")
        publish_queue.append_codex_task(path, "코드 검토 — B")
        waiting = publish_queue.naver_tasks(path)
        self.assertEqual(len(waiting), 1)
        self.assertIn("네이버", waiting[0]["text"])

    def test_naver_done(self):
        path = self.base / "codex_todo.json"
        publish_queue.append_codex_task(path, "네이버 블로그 글 넣기 — A")
        data = json.loads(path.read_text(encoding="utf-8"))
        data["items"][0]["status"] = "done"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(len(publish_queue.naver_done(path)), 1)

    def test_plan_naver_task_text(self):
        text = publish_queue.plan_naver_task("○○아파트", "보일러 밸브", "2026-11-23", draft_path="원고.md")
        self.assertIn("네이버 블로그 글 넣기", text)
        self.assertIn("○○아파트", text)
        self.assertIn("원고.md", text)
        clip = publish_queue.plan_naver_task("○○아파트", "배관", "2026-11-23", channel="네이버 클립")
        self.assertIn("네이버 클립", clip)

    def test_enqueue_codex(self):
        path = self.base / "codex_todo.json"
        result = publish_queue.enqueue_codex(path, case_name="○○아파트", work="배관", date_text="2026-11-23")
        self.assertTrue(result["created"])
        self.assertIn("코덱스", result["item"]["note"])


if __name__ == "__main__":
    unittest.main()
