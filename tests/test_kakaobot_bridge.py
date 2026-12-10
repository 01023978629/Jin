"""카톡봇 브리지 — 흡수·반영·백업·형식 보존·안전 중단."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, kakaobot_bridge as bridge  # noqa: E402


def todo(items, **extra):
    payload = {"items": items, "nextId": max([int(i.get("id") or 0) for i in items] + [0]) + 1}
    payload.update(extra)
    return payload


def item(id, text, status="waiting", **extra):
    base = {"id": id, "at": "2026-12-10T09:00", "text": text, "src": "claude",
            "status": status, "doneAt": "", "note": ""}
    base.update(extra)
    return base


class BridgeBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-bridge-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "codex_todo.json"
        self.conn = db.connect(self.root / "loop_runs.db")
        self.addCleanup(self.conn.close)

    def write(self, payload):
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return payload

    def read(self):
        return json.loads(self.path.read_text(encoding="utf-8"))


class DetectTests(unittest.TestCase):
    def test_kind_detection(self):
        cases = {
            "네이버 블로그 글 넣기 — 예시현장A": "naver_blog",
            "네이버 클립 올리기": "naver_clip",
            "플레이스 사진 바꾸기": "naver_place",
            "당근에 글 올리기": "danggeun_post",
            "메타 게시": "meta_post",
            "스레드 홍보": "threads_post",
            "내역서 정리": "other",
            "": "other",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(bridge.detect_kind(text), expected)

    def test_duplicates(self):
        items = [item(1, "a"), item(1, "b"), item(2, "c")]
        self.assertEqual(bridge.duplicates(items), ["1"])

    def test_open_items_skip_closed_and_empty(self):
        items = [item(1, "네이버 블로그"), item(2, "끝난 일", status="done"), item(3, " "), {"text": "id 없음"}]
        rows = bridge.open_items(items)
        self.assertEqual([row["id"] for row in rows], ["1"])


class AbsorbTests(BridgeBase):
    def test_absorbs_waiting_items_into_queue(self):
        self.write(todo([item(1, "네이버 블로그 글 넣기 — 예시현장A"), item(2, "당근 글", status="done")]))
        result = bridge.absorb(self.conn, self.path)
        self.assertTrue(result["ok"])
        self.assertEqual(result["absorbed"], 1)
        tasks = db.list_tasks(self.conn, limit=10)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["kind"], "naver_blog")
        self.assertEqual(tasks[0]["source"], "kakaobot")
        self.assertEqual(tasks[0]["payload"]["kakaobot_id"], "1")
        self.assertEqual(tasks[0]["payload"]["approval_kind"], "publish")

    def test_absorb_is_idempotent(self):
        self.write(todo([item(1, "네이버 블로그"), item(2, "스레드")]))
        first = bridge.absorb(self.conn, self.path)
        second = bridge.absorb(self.conn, self.path)
        self.assertEqual(first["absorbed"], 2)
        self.assertEqual(second["absorbed"], 0)
        self.assertEqual(second["already"], 2)
        self.assertEqual(len(db.list_tasks(self.conn, limit=10)), 2)

    def test_absorb_skips_duplicate_ids_with_warning(self):
        self.write(todo([item(1, "네이버 블로그"), item(1, "네이버 클립")]))
        result = bridge.absorb(self.conn, self.path)
        self.assertEqual(result["absorbed"], 0)
        self.assertTrue(result["warnings"])
        self.assertEqual(db.list_tasks(self.conn, limit=10), [])

    def test_absorb_uses_other_kind_for_unknown_text(self):
        self.write(todo([item(7, "창고 정리")]))
        bridge.absorb(self.conn, self.path)
        task = db.list_tasks(self.conn, limit=10)[0]
        self.assertEqual(task["kind"], "other")
        self.assertNotIn("approval_kind", task["payload"])


class ReflectTests(BridgeBase):
    def done_task(self, kakaobot_id="1"):
        db.enqueue_task(
            self.conn, task_key=f"kakaobot:{kakaobot_id}", kind="naver_blog",
            title="네이버 블로그 글", payload={"kakaobot_id": kakaobot_id}, source="kakaobot",
        )
        task = db.get_task_by_key(self.conn, f"kakaobot:{kakaobot_id}")
        db.claim_task(self.conn, worker="codex1", only_ids=[task["id"]])
        db.finish_task(self.conn, task["id"], result={"ok": True})

    def test_reflect_marks_done_and_keeps_fields(self):
        self.write(todo([item(1, "네이버 블로그 글", extra_field="그대로")], owner="kakaobot", note="top"))
        self.done_task("1")
        result = bridge.reflect(self.conn, self.path)
        self.assertTrue(result["ok"])
        self.assertEqual(result["reflected"], 1)
        self.assertTrue(result["backup"].startswith("codex_todo.json.bak-"))
        saved = self.read()
        self.assertEqual(saved["items"][0]["status"], "done")
        self.assertTrue(saved["items"][0]["doneAt"])
        self.assertEqual(saved["items"][0]["note"], bridge.DONE_NOTE)
        self.assertEqual(saved["items"][0]["extra_field"], "그대로")
        self.assertEqual(saved["owner"], "kakaobot")
        self.assertEqual(saved["note"], "top")
        self.assertEqual(saved["nextId"], 2)
        self.assertEqual(list(saved["items"][0])[:4], ["id", "at", "text", "src"])

    def test_backup_file_holds_original(self):
        self.write(todo([item(1, "네이버 블로그 글")]))
        self.done_task("1")
        result = bridge.reflect(self.conn, self.path)
        backup = self.root / result["backup"]
        self.assertTrue(backup.is_file())
        original = json.loads(backup.read_text(encoding="utf-8"))
        self.assertEqual(original["items"][0]["status"], "waiting")

    def test_reflect_skips_already_closed(self):
        self.write(todo([item(1, "네이버 블로그 글", status="done", doneAt="2026-12-01")]))
        self.done_task("1")
        result = bridge.reflect(self.conn, self.path)
        self.assertEqual(result["reflected"], 0)
        self.assertIsNone(result["backup"])

    def test_reflect_dry_run_does_not_write(self):
        self.write(todo([item(1, "네이버 블로그 글")]))
        before = self.path.read_text(encoding="utf-8")
        self.done_task("1")
        result = bridge.reflect(self.conn, self.path, dry_run=True)
        self.assertEqual(result["reflected"], 1)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertIsNone(result["backup"])

    def test_reflect_keeps_duplicate_ids_untouched(self):
        self.write(todo([item(1, "네이버 블로그 글"), item(1, "다른 글")]))
        self.done_task("1")
        result = bridge.reflect(self.conn, self.path)
        self.assertEqual(result["reflected"], 0)
        self.assertTrue(result["warnings"])
        self.assertEqual(self.read()["items"][0]["status"], "waiting")

    def test_reflect_ignores_unknown_tasks(self):
        self.write(todo([item(5, "네이버 블로그 글")]))
        self.done_task("1")
        result = bridge.reflect(self.conn, self.path)
        self.assertEqual(result["reflected"], 0)


class SafeFailureTests(BridgeBase):
    def test_broken_json_is_left_alone(self):
        self.path.write_text("{깨진 json", encoding="utf-8")
        result = bridge.sync(self.conn, self.path)
        self.assertFalse(result["ok"])
        self.assertTrue(result["warnings"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{깨진 json")

    def test_items_not_a_list_is_left_alone(self):
        self.write({"items": {"a": 1}, "nextId": 2})
        result = bridge.sync(self.conn, self.path)
        self.assertFalse(result["ok"])
        self.assertIn("items", result["warnings"][0])

    def test_top_level_not_object_is_left_alone(self):
        self.path.write_text("[1, 2, 3]", encoding="utf-8")
        result = bridge.sync(self.conn, self.path)
        self.assertFalse(result["ok"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), "[1, 2, 3]")

    def test_missing_file_is_skipped_not_error(self):
        result = bridge.sync(self.conn, self.root / "없음.json")
        self.assertTrue(result["ok"])
        self.assertTrue(result["skipped"])
        self.assertTrue(result["warnings"])

    def test_item_not_object_is_left_alone(self):
        self.write({"items": [item(1, "네이버 블로그"), "문자열"], "nextId": 2})
        result = bridge.sync(self.conn, self.path)
        self.assertFalse(result["ok"])
        self.assertIn("items[1]", result["warnings"][0])


class SyncTests(BridgeBase):
    def test_sync_both_directions(self):
        self.write(todo([item(1, "네이버 블로그 글"), item(2, "당근 글")]))
        first = bridge.sync(self.conn, self.path)
        self.assertEqual(first["absorbed"], 2)
        task = db.get_task_by_key(self.conn, "kakaobot:1")
        db.claim_task(self.conn, worker="codex1", only_ids=[task["id"]])
        db.finish_task(self.conn, task["id"], result={"ok": True})
        second = bridge.sync(self.conn, self.path)
        self.assertEqual(second["absorbed"], 0)
        self.assertEqual(second["reflected"], 1)
        saved = self.read()
        statuses = {entry["id"]: entry["status"] for entry in saved["items"]}
        self.assertEqual(statuses, {1: "done", 2: "waiting"})

    def test_sync_step_and_missing_path(self):
        self.write(todo([item(3, "스레드 글")]))
        given = {"db_path": str(self.root / "loop_runs.db"), "workdir": str(self.root)}
        result = bridge.sync_step({"path": "codex_todo.json"}, given)
        self.assertTrue(result["ok"])
        self.assertEqual(result["absorbed"], 1)
        empty = bridge.sync_step({"path": "없는파일.json"}, given)
        self.assertTrue(empty["ok"])
        self.assertTrue(empty["skipped"])


if __name__ == "__main__":
    unittest.main()
