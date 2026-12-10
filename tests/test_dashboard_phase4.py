"""대시보드 4차 API — 릴레이·원싸이클·승인·게시·개발·패키지."""

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT), str(ROOT / "tests" / "fixtures")):
    if path not in sys.path:
        sys.path.insert(0, path)

from dashboard.server import create_server  # noqa: E402
from woocheol import approval_queue, db, publish_queue, work_queue  # noqa: E402

try:
    from PIL import Image

    PIL = True
except Exception:  # pragma: no cover
    PIL = False


class DashboardPhase4Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="woocheol-dash4-")
        cls.base = Path(cls.tmp.name)
        cls.db_path = cls.base / "loop_runs.db"
        cls.launched = []

        conn = db.connect(cls.db_path)
        work_queue.add(conn, kind="case_draft", title="사례 초안", subject="a")
        work_queue.add(conn, kind="dev_pr", title="PR 만들기", subject="b")
        cls.approval_ids = [
            approval_queue.request(conn, kind="publish", title="네이버 블로그 글", subject="p1")["id"],
            approval_queue.request(conn, kind="merge", title="PR 병합", subject="m1")["id"],
            approval_queue.request(conn, kind="billing", title="내역서 보내기", subject="b1")["id"],
        ]
        db.upsert_one_cycle_site(
            conn, site_key="○○아파트", name="○○아파트", partner="누수나라",
            work_date="2026-11-23", open_stages=["6_사례홍보"],
            blocked=[{"stage": "6_사례홍보", "label": "사례·홍보", "reason": "사례 초안 전", "owner": "클로드"}],
            stages={"6_사례홍보": {"closed": False, "reason": "사례 초안 전", "evidence": []}},
        )
        publish_queue.enqueue(conn, channel="danggeun", title="오늘 글", case_key="c0",
                              day=db.now_iso()[:10])
        conn.close()

        cls.case = cls.base / "2026-11-23_○○아파트_보일러노출밸브"
        cls.case.mkdir()
        if PIL:
            for name in ("1_작업전.jpg", "2_작업후.jpg"):
                Image.new("RGB", (800, 600), (50, 80, 110)).save(cls.case / name)

        (cls.base / "data").mkdir(exist_ok=True)
        (cls.base / "data" / "github_report.json").write_text(
            json.dumps({"summary": {"prs": 1, "failed_runs": 1, "repos": ["owner/repo"]},
                        "prs": [{"number": 1, "title": "PR 하나"}],
                        "failed_runs": [{"repo": "owner/repo", "workflow": "tests", "conclusion": "failure",
                                         "url": "https://example.invalid/run"}]}, ensure_ascii=False),
            encoding="utf-8",
        )
        (cls.base / "codex_todo.json").write_text(
            json.dumps({"items": [{"id": 1, "text": "네이버 블로그 글 넣기 — ○○아파트", "status": "waiting",
                                   "at": "2026-12-11T09:00", "src": "claude", "doneAt": "", "note": ""}],
                        "nextId": 2}, ensure_ascii=False),
            encoding="utf-8",
        )

        def launcher(path: Path, db_path: Path) -> int:
            cls.launched.append(("pipeline", path.name, str(db_path)))
            return 100

        def relay_launcher(db_path: Path, cycles: int, max_tasks: int) -> int:
            cls.launched.append(("relay", cycles, max_tasks, str(db_path)))
            return 200

        cls.server = create_server(
            db_path=cls.db_path, host="127.0.0.1", port=0, launcher=launcher,
            relay_launcher=relay_launcher, work_root=cls.base, config_root=ROOT,
        )
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def request(self, path, method="GET", payload=None, raw=False):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.url + path, data=data, headers=headers, method=method)
        try:
            response = urllib.request.urlopen(request, timeout=30)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            return exc.code, body if raw else json.loads(body)
        body = response.read().decode("utf-8", "replace")
        return response.status, body if raw else json.loads(body)

    # ------------------------------------------------------------ 화면

    def test_index_has_new_tabs(self):
        status, body = self.request("/", raw=True)
        self.assertEqual(status, 200)
        for label in ("24시간 릴레이", "원싸이클", "승인 큐", "게시·개발", "relay-start", "cycle-stages"):
            self.assertIn(label, body)

    def test_summary_counts_include_new_tables(self):
        conn = db.connect(self.db_path)
        try:
            work_queue.add(conn, kind="dev_test", title="시험 하나", subject=f"summary-{db.now_iso()}")
            db.upsert_one_cycle_site(
                conn, site_key="요약현장", name="요약현장", open_stages=["6_사례홍보"],
                stages={"6_사례홍보": {"closed": False}}, work_date="2026-11-30",
            )
        finally:
            conn.close()
        status, summary = self.request("/api/summary")
        self.assertEqual(status, 200)
        counts = summary["counts"]
        self.assertGreaterEqual(counts["work_queued"], 1)
        self.assertGreaterEqual(counts["approvals_pending"], 1)
        self.assertGreaterEqual(counts["one_cycle_open"], 1)
        self.assertGreaterEqual(counts["publish_queued"], 1)

    # ------------------------------------------------------------ 릴레이

    def test_relay_status(self):
        status, data = self.request("/api/relay")
        self.assertEqual(status, 200)
        self.assertIn("config", data)
        self.assertIn("codex1", data["config"]["workers"])
        self.assertIn("queue", data)
        self.assertIn("approvals", data)
        self.assertFalse(data["stop_requested"])

    def test_relay_start_dry_run(self):
        status, data = self.request("/api/relay/start", "POST", {"dry_run": True, "cycles": 1})
        self.assertEqual(status, 200)
        self.assertTrue(data["dry_run"])
        self.assertIn("summary", data)
        self.assertGreaterEqual(data["summary"]["tasks_done"], 1)

    def test_relay_start_uses_launcher(self):
        status, data = self.request("/api/relay/start", "POST", {"cycles": 0, "max_tasks": 4})
        self.assertEqual(status, 202)
        self.assertEqual(data["pid"], 200)
        self.assertTrue(any(item[0] == "relay" and item[1] == 0 and item[2] == 4 for item in self.launched))

    def test_relay_stop_writes_file(self):
        status, data = self.request("/api/relay/stop", "POST", {})
        self.assertEqual(status, 200)
        self.assertTrue((self.base / "data" / "relay.stop").is_file())
        _, again = self.request("/api/relay")
        self.assertTrue(again["stop_requested"])

    def test_relay_recover(self):
        status, data = self.request("/api/relay/recover", "POST", {"stale_minutes": 5})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("interrupted", data)

    def test_work_queue_endpoint(self):
        status, data = self.request("/api/work-queue?limit=10")
        self.assertEqual(status, 200)
        self.assertIn("queue", data)
        self.assertTrue(data["tasks"])
        status, filtered = self.request("/api/work-queue?kind=nope")
        self.assertEqual(filtered["tasks"], [])

    # ------------------------------------------------------------ 승인

    def test_approvals_list_and_decide(self):
        status, data = self.request("/api/approvals")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(data["pending"], 3)
        target = data["items"][0]["id"]
        status, decided = self.request(f"/api/approvals/{target}/approve", "POST", {"note": "좋아"})
        self.assertEqual(status, 200)
        self.assertTrue(decided["ok"])
        self.assertEqual(decided["item"]["status"], "approved")
        self.assertEqual(decided["item"]["decision_note"], "좋아")

        status, again = self.request(f"/api/approvals/{target}/reject", "POST", {})
        self.assertEqual(status, 200)
        self.assertFalse(again["changed"])

    def test_approvals_missing_item(self):
        status, data = self.request("/api/approvals/99999/approve", "POST", {})
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])

    def test_approvals_bad_id(self):
        status, data = self.request("/api/approvals/abc/approve", "POST", {})
        self.assertEqual(status, 400)

    # ------------------------------------------------------------ 원싸이클·수금

    def test_one_cycle_from_db(self):
        status, data = self.request("/api/one-cycle")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(data["count"], 1)
        self.assertTrue(data["stages"])
        self.assertTrue(data["open_loops"])
        self.assertTrue(data["channel_gap"])

    def test_one_cycle_refresh(self):
        status, data = self.request("/api/one-cycle/refresh", "POST", {})
        self.assertEqual(status, 200)
        self.assertTrue(data["refreshed"])
        self.assertEqual(set(data["by_stage"]), {"1_일감출처", "2_일정", "3_작업보고", "4_내역서",
                                                 "5_수금", "6_사례홍보", "7_후기AS"})

    def test_billing(self):
        status, data = self.request("/api/billing?month=2026-11")
        self.assertEqual(status, 200)
        self.assertEqual(data["month"], "2026-11")
        self.assertIn("missing", data)
        self.assertIn("unpaid", data)
        self.assertTrue(data["partners"])

    def test_billing_scan_notifies(self):
        status, data = self.request("/api/billing/scan", "POST", {"month": "2026-11"})
        self.assertEqual(status, 200)
        self.assertIn("counts", data)

    # ------------------------------------------------------------ 게시·개발

    def test_publish_queue_get_and_post(self):
        status, data = self.request("/api/publish-queue")
        self.assertEqual(status, 200)
        danggeun = next(channel for channel in data["channels"] if channel["channel"] == "danggeun")
        self.assertEqual(danggeun["limit"], 5)
        status, created = self.request(
            "/api/publish-queue", "POST",
            {"channel": "threads", "title": "스레드 글", "body": "본문", "case_key": "t1"},
        )
        self.assertEqual(status, 201)
        self.assertTrue(created["created"])
        item_id = created["item"]["id"]
        status, posted = self.request(f"/api/publish-queue/{item_id}/posted", "POST", {"url": "http://x"})
        self.assertEqual(status, 200)
        self.assertTrue(posted["ok"])

    def test_publish_queue_rolls_over_after_five(self):
        for index in range(6):
            self.request("/api/publish-queue", "POST",
                         {"channel": "danggeun", "title": f"글{index}", "body": "b", "case_key": f"r{index}"})
        _, data = self.request("/api/publish-queue")
        danggeun = next(channel for channel in data["channels"] if channel["channel"] == "danggeun")
        self.assertGreaterEqual(danggeun["used"], 5)
        self.assertTrue(data["upcoming"])

    def test_publish_queue_bad_channel(self):
        status, data = self.request("/api/publish-queue", "POST", {"channel": "", "title": "x"})
        self.assertEqual(status, 400)

    def test_web_dev_reads_report(self):
        status, data = self.request("/api/web-dev")
        self.assertEqual(status, 200)
        self.assertEqual(data["summary"]["prs"], 1)
        self.assertEqual(data["failed_runs"][0]["workflow"], "tests")
        self.assertTrue(any(task["kind"] == "dev_pr" for task in data["dev_tasks"]))

    def test_codex_todo(self):
        status, data = self.request("/api/codex-todo")
        self.assertEqual(status, 200)
        self.assertEqual(data["nextId"], 2)
        self.assertEqual(len(data["waiting_naver"]), 1)

    def test_codex_todo_rejects_outside_path(self):
        status, data = self.request("/api/codex-todo?path=../../etc/passwd")
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])

    # ------------------------------------------------------------ 사례 패키지

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_package_dry_run_and_build(self):
        status, data = self.request("/api/package", "POST", {"folder": self.case.name, "dry_run": True})
        self.assertEqual(status, 200)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["photos"]["total"], 2)
        self.assertFalse((self.case / "초안_채널별.json").exists())

    def test_package_missing_folder(self):
        status, data = self.request("/api/package", "POST", {"folder": "없는폴더", "dry_run": True})
        self.assertEqual(status, 400)

    def test_shorts_plan(self):
        status, data = self.request("/api/shorts", "POST", {"folder": self.case.name})
        self.assertEqual(status, 200)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["plan"]["aspect"], "9:16")

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_photo_dedup(self):
        status, data = self.request("/api/photo-dedup", "POST", {"folder": self.case.name})
        self.assertEqual(status, 200)
        self.assertEqual(data["files"], 2)
        self.assertIn("rows", data)

    def test_unknown_path(self):
        status, data = self.request("/api/nope")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
