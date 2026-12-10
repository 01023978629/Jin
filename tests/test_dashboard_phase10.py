"""대시보드 8·9·10차 API — 견적·체크리스트·검색·월간 리포트·안내문."""

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dashboard.server import create_server  # noqa: E402
from woocheol import approval_queue, db, publish_queue  # noqa: E402


class DashboardPhase10Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-dash10-")
        self.base = Path(self.tmp.name)
        (self.base / "config").mkdir()
        (self.base / "data").mkdir()
        self.db_path = self.base / "loop_runs.db"
        conn = db.connect(self.db_path)
        try:
            db.upsert_site(conn, site_key="예시현장A", name="예시현장A", address="대전 예시로 1")
            db.upsert_case(conn, case_key="case-a", title="예시현장A 욕실 방수", site_key="예시현장A",
                           work_type="방수", work_date="2026-11-20")
            publish_queue.enqueue(conn, channel="danggeun", title="예시현장A 글", body="욕실 방수",
                                  case_key="예시현장A", day="2026-11-10")
            approval_queue.request(conn, kind="publish", title="예시현장A 승인", subject="dash10")
        finally:
            conn.close()
        (self.base / "data" / "reconcile.json").write_text(
            json.dumps({"month": "2026-11", "rows": [
                {"site": "예시현장A", "partner": "누수나라", "billed": 500000, "paid": 300000,
                 "receivable": 200000, "status": "partial", "risk": "attention"}
            ], "overdue": [{"site": "예시현장A", "receivable": 200000, "days_open": 50}]},
                ensure_ascii=False),
            encoding="utf-8",
        )
        (self.base / "data" / "warranty.json").write_text(
            json.dumps({"counts": {"sites": 1, "expiring": 1, "expired": 0, "free_check": 0,
                                    "review_candidates": 0},
                        "sites": [{"name": "예시현장A", "trades": ["방수"], "overall_status": "due_d30",
                                   "nearest_days_left": 20, "warranty_end": "2026-12-31"}]},
                       ensure_ascii=False),
            encoding="utf-8",
        )
        self.server = create_server(
            db_path=self.db_path, host="127.0.0.1", port=0,
            launcher=lambda path, db_path: 100,
            work_root=self.base, config_root=self.base,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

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

    def test_quotes_summary(self):
        status, data = self.request("/api/quotes?month=2026-11")
        self.assertEqual(status, 200)
        self.assertTrue(data["prices"])
        self.assertGreaterEqual(data["totals"]["revenue"], 500000)
        self.assertTrue(data["sites"])

    def test_quote_calc(self):
        status, data = self.request("/api/quotes/calc", "POST", {
            "items": [{"trade": "욕실 방수", "qty": 10}], "margin_pct": 30, "vat": True,
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["totals"]["cost"], 270000)
        self.assertGreater(data["totals"]["recommended"], 0)

    def test_quote_calc_bad_items(self):
        status, error = self.request("/api/quotes/calc", "POST", {"items": []})
        self.assertEqual(status, 400)

    def test_checklist_get_and_update(self):
        site = urllib.parse.quote("예시현장A")
        status, board = self.request(f"/api/checklists?site={site}&trade={urllib.parse.quote('방수')}")
        self.assertEqual(status, 200)
        self.assertTrue(board["tasks"])
        self.assertTrue(any(issue["code"] == "photo_missing" for issue in board["warnings"]))

        status, board = self.request("/api/checklists", "POST", {
            "site": "예시현장A", "trade": "방수", "kind": "task", "item": "dry", "done": True,
        })
        self.assertEqual(status, 200)
        self.assertTrue(board["tasks"][0]["done"])

        status, board = self.request("/api/checklists", "POST", {
            "site": "예시현장A", "trade": "방수", "photos": {"before": 2, "during": 3, "after": 2},
        })
        self.assertEqual(status, 200)
        self.assertFalse(any(issue["code"] == "photo_missing" for issue in board["warnings"]))

    def test_checklist_bad_request(self):
        status, error = self.request("/api/checklists", "POST", {"site": "예시현장A"})
        self.assertEqual(status, 400)
        status, error = self.request("/api/checklists", "POST", {
            "site": "예시현장A", "trade": "방수", "kind": "task", "item": "없음",
        })
        self.assertEqual(status, 400)

    def test_search(self):
        status, data = self.request("/api/search?q=" + urllib.parse.quote("예시현장A"))
        self.assertEqual(status, 200)
        self.assertGreaterEqual(data["total"], 1)
        types = {group["type"] for group in data["groups"]}
        self.assertIn("site", types)

    def test_monthly_report(self):
        status, data = self.request("/api/monthly-report?month=2026-11")
        self.assertEqual(status, 200)
        self.assertTrue(data["provisional"])
        self.assertIn("## 1. 요약", data["markdown"])
        status, markdown = self.request("/api/monthly-report?month=2026-11&format=md", raw=True)
        self.assertEqual(status, 200)
        self.assertIn("월간 경영 리포트", markdown)

    def test_monthly_generate_writes_files(self):
        status, data = self.request("/api/monthly-report/generate", "POST", {"month": "2026-11"})
        self.assertEqual(status, 201)
        self.assertTrue(Path(data["files"]["md"]).is_file())
        self.assertTrue(Path(data["files"]["html"]).is_file())
        status, again = self.request("/api/monthly-report?month=2026-11")
        self.assertFalse(again["provisional"])

    def test_template_render(self):
        status, data = self.request("/api/templates/render", "POST", {
            "kind": "booking_confirmed",
            "values": {"site": "예시현장A", "date": "2026-12-20", "time": "09:00"},
        })
        self.assertEqual(status, 200)
        self.assertTrue(data["safe"])
        self.assertFalse(data["auto_send"])
        self.assertIn("예시현장A", data["body"])

    def test_template_approval_creates_candidate(self):
        status, data = self.request("/api/templates/render", "POST", {
            "kind": "after_work",
            "values": {"site": "예시현장A", "work": "욕실 방수", "trades": ["방수"]},
            "approval": True,
            "channel": "kakao",
        })
        self.assertEqual(status, 200)
        self.assertIn("approval_item", data)
        self.assertEqual(data["approval_item"]["kind"], "other")

    def test_template_bad_kind(self):
        status, error = self.request("/api/templates/render", "POST", {"kind": "없는안내문"})
        self.assertEqual(status, 400)

    def test_index_has_business_tab(self):
        status, body = self.request("/", raw=True)
        self.assertEqual(status, 200)
        for label in ("tab-business", "search-run", "quote-run", "check-load", "tpl-run",
                      "monthly-generate", "경영·검색"):
            with self.subTest(label=label):
                self.assertIn(label, body)


if __name__ == "__main__":
    unittest.main()
