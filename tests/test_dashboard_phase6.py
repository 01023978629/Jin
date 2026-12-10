"""대시보드 6·7차 API — 보증·알림 허브·모듈 프로필·승인 게시 준비."""

import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dashboard.server import create_server  # noqa: E402
from woocheol import approval_queue, auto_publisher, db, notifier, publish_queue  # noqa: E402


class DashboardPhase6Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-dash6-")
        self.base = Path(self.tmp.name)
        (self.base / "config").mkdir()
        (self.base / "data").mkdir()
        shutil.copy(ROOT / "config" / "profiles.json", self.base / "config" / "profiles.json")

        self.db_path = self.base / "loop_runs.db"
        conn = db.connect(self.db_path)
        try:
            db.upsert_one_cycle_site(
                conn, site_key="예시현장A", name="예시현장A", partner=None,
                work_date="2025-12-20",
                stages={"7_후기AS": {"closed": False, "reason": "확인 전", "evidence": []},
                        "3_작업보고": {"closed": True, "evidence": [{"detail": "욕실 방수"}]}},
                open_stages=["7_후기AS"], blocked=[],
            )
            (self.base / "data" / "reconcile.json").write_text(
                json.dumps({"overdue": [{"site": "예시현장A", "partner": "누수나라",
                                         "receivable": 300000, "days_open": 50}],
                            "totals": {"receivable": 300000}}, ensure_ascii=False),
                encoding="utf-8",
            )
            notifier.collect_and_save(conn, root=self.base, notify=False)
            approved = approval_queue.request(
                conn, kind="publish", title="승인된 글", subject="dash-approved",
                payload={"channel": "danggeun"},
            )
            pending = approval_queue.request(
                conn, kind="publish", title="대기 글", subject="dash-pending",
                payload={"channel": "meta"},
            )
            publish_queue.enqueue(
                conn, channel="danggeun", title="승인된 글", body="본문", case_key="예시현장A",
                approval_id=approved["id"],
            )
            publish_queue.enqueue(
                conn, channel="meta", title="대기 글", body="승인 전", case_key="예시현장A",
                approval_id=pending["id"],
            )
            approval_queue.approve(conn, approved["id"])
        finally:
            conn.close()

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

    def test_index_has_phase6_ui(self):
        status, body = self.request("/", raw=True)
        self.assertEqual(status, 200)
        for label in ("bell-count", "bell-panel", "hub-list", "tab-warranty", "warranty-rows",
                      "warranty-scan", "profile-row", "feature-grid", "prepare-approved",
                      "AS·보증", "모듈 설정"):
            with self.subTest(label=label):
                self.assertIn(label, body)

    def test_warranty_get_provisional(self):
        status, data = self.request("/api/warranty")
        self.assertEqual(status, 200)
        self.assertTrue(data["provisional"])
        self.assertGreaterEqual(data["counts"]["sites"], 1)
        self.assertTrue(data["sites"])

    def test_warranty_scan_writes_file(self):
        status, data = self.request("/api/warranty/scan", "POST", {})
        self.assertEqual(status, 200)
        self.assertFalse(data["provisional"])
        self.assertTrue((self.base / "data" / "warranty.json").is_file())
        status, again = self.request("/api/warranty")
        self.assertFalse(again["provisional"])

    def test_alerts_include_hub_and_ack(self):
        status, data = self.request("/api/alerts")
        self.assertEqual(status, 200)
        self.assertIn("hub", data)
        hub = data["hub"]
        self.assertGreaterEqual(hub["counts"]["unread"], 1)
        keys = [item["key"] for item in hub["open"]]
        status, result = self.request("/api/alerts/ack", "POST", {"keys": keys[:1]})
        self.assertEqual(status, 200)
        self.assertEqual(result["changed"], 1)
        status, again = self.request("/api/alerts")
        self.assertEqual(again["hub"]["counts"]["unread"], len(keys) - 1)

    def test_alerts_ack_all_and_bad_mode(self):
        status, data = self.request("/api/alerts")
        self.assertGreaterEqual(data["hub"]["counts"]["unread"], 1)
        status, result = self.request("/api/alerts/ack", "POST", {"all": True, "mode": "read"})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(result["changed"], 1)
        status, error = self.request("/api/alerts/ack", "POST", {"all": True, "mode": "done"})
        self.assertEqual(status, 400)
        self.assertIn("mode", error["error"])

    def test_profile_get_and_switch(self):
        status, data = self.request("/api/profile")
        self.assertEqual(status, 200)
        self.assertEqual(data["profile"], "full")
        self.assertTrue(data["tabs"]["publish"])
        self.assertTrue((self.base / "config" / "profiles.json").is_file())

        status, changed = self.request("/api/profile", "POST", {"profile": "minimal"})
        self.assertEqual(status, 200)
        self.assertEqual(changed["profile"], "minimal")
        self.assertFalse(changed["tabs"]["publish"])
        self.assertFalse(changed["tabs"]["warranty"])
        self.assertIn("warranty_scan", changed["steps_disabled"])
        stored = json.loads((self.base / "config" / "features.local.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["profile"], "minimal")

        status, again = self.request("/api/profile")
        self.assertEqual(again["profile"], "minimal")

    def test_profile_feature_toggle_and_reset(self):
        status, data = self.request("/api/profile", "POST", {"features": {"marketing": False}})
        self.assertEqual(status, 200)
        self.assertFalse(data["tabs"]["publish"])
        status, data = self.request("/api/profile", "POST", {"reset": True})
        self.assertEqual(status, 200)
        self.assertEqual(data["profile"], "full")
        self.assertTrue(data["tabs"]["publish"])

    def test_profile_bad_name(self):
        status, error = self.request("/api/profile", "POST", {"profile": "heavy"})
        self.assertEqual(status, 400)
        self.assertIn("프로필", error["error"])

    def test_prepare_approved_only(self):
        status, data = self.request("/api/publish-queue/prepare-approved", "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(data["prepared"], 1)
        self.assertEqual(data["items"][0]["channel"], "danggeun")
        self.assertGreaterEqual(len(data["blocked"]), 1)
        history = auto_publisher.load_history(self.base / "data" / "publish_dispatch.json")
        self.assertEqual(len(history["items"]), 1)
        status, second = self.request("/api/publish-queue/prepare-approved", "POST", {})
        self.assertEqual(second["prepared"], 0)


if __name__ == "__main__":
    unittest.main()
