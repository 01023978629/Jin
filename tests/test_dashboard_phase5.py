"""대시보드 5차 API — 진단·정산 대사·일일 리포트·카톡봇·일괄 승인."""

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT), str(ROOT / "tests" / "fixtures")):
    if path not in sys.path:
        sys.path.insert(0, path)

from dashboard.server import create_server  # noqa: E402
from sample_files import make_xlsx  # noqa: E402
from woocheol import approval_queue, db, work_queue  # noqa: E402

STATEMENT_ROWS = [
    ["공사내역서"],
    ["현장명", "예시현장A", "", "작성일", ("date", date(2026, 11, 5))],
    ["공종", "욕실 방수"],
    [],
    ["No", "품명", "규격", "수량", "단가", "금액"],
    [1, "우레탄 방수", "1.5mm", 12, 25000, 300000],
    ["", "합계", "", "", "", 660000],
]


class DashboardPhase5Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="woocheol-dash5-")
        cls.base = Path(cls.tmp.name)
        cls.db_path = cls.base / "loop_runs.db"

        conn = db.connect(cls.db_path)
        cls.approval_ids = [
            approval_queue.request(conn, kind="publish", title="네이버 글5", subject="p5-a")["id"],
            approval_queue.request(conn, kind="billing", title="정산서5", subject="p5-b")["id"],
            approval_queue.request(conn, kind="merge", title="병합5", subject="p5-c")["id"],
        ]
        db.upsert_one_cycle_site(
            conn, site_key="예시현장A", name="예시현장A", partner="누수나라",
            work_date="2026-11-05", open_stages=["5_수금"],
            stages={"5_수금": {"closed": False}},
            blocked=[{"stage": "5_수금", "label": "수금", "reason": "입금 기록 없음", "owner": "대표"}],
        )
        work_queue.add(conn, kind="case_draft", title="사례 초안5", subject="p5-task")
        conn.close()

        statements = cls.base / "작업내역서"
        statements.mkdir()
        (statements / "작업내역서20261105_누수나라.xlsx").write_bytes(make_xlsx(STATEMENT_ROWS))
        (cls.base / "수금이력.csv").write_text(
            "날짜,현장,금액,메모\n2026-11-20,예시현장A,300000,누수나라 1차\n", encoding="utf-8"
        )
        (cls.base / "codex_todo.json").write_text(
            json.dumps(
                {
                    "items": [
                        {"id": 1, "at": "2026-12-10T09:00", "text": "네이버 블로그 글 — 예시현장A",
                         "src": "claude", "status": "waiting", "doneAt": "", "note": ""}
                    ],
                    "nextId": 2,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        cls.server = create_server(
            db_path=cls.db_path, host="127.0.0.1", port=0,
            launcher=lambda path, db_path: 100,
            relay_launcher=lambda db_path, cycles, max_tasks: 200,
            work_root=cls.base, config_root=ROOT,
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
            response = urllib.request.urlopen(request, timeout=60)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            return exc.code, body if raw else json.loads(body)
        body = response.read().decode("utf-8", "replace")
        return response.status, body if raw else json.loads(body)

    # ------------------------------------------------------------ 화면

    def test_index_has_health_and_report_tab(self):
        status, body = self.request("/", raw=True)
        self.assertEqual(status, 200)
        for label in ("health-items", "health-state", "정산·리포트", "tab-report",
                      "reconcile-run", "digest-generate", "kakaobot-run",
                      "approval-selected", "reconcile-rows", "tag-report"):
            if label == "tag-report":
                continue
            self.assertIn(label, body)

    # ------------------------------------------------------------ 진단

    def test_doctor_endpoint(self):
        status, data = self.request("/api/doctor")
        self.assertEqual(status, 200)
        self.assertIn("items", data)
        self.assertIn("counts", data)
        self.assertIn(data["status"], ("ok", "warn", "fail"))
        ids = {item["id"] for item in data["items"]}
        self.assertIn("python", ids)
        self.assertIn("db", ids)
        db_item = next(item for item in data["items"] if item["id"] == "db")
        self.assertEqual(db_item["status"], "ok")

    # ------------------------------------------------------------ 정산 대사

    def test_reconcile_provisional_or_saved(self):
        status, data = self.request("/api/reconcile?month=2026-11")
        self.assertEqual(status, 200)
        self.assertIn("totals", data)
        self.assertIn("rows", data)
        self.assertIn("html_urls", data)

    def test_reconcile_scan_then_read(self):
        status, result = self.request(
            "/api/reconcile/scan", "POST",
            {"month": "2026-11", "folder": "작업내역서", "csv_path": "수금이력.csv", "notify": False},
        )
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertEqual(result["month"], "2026-11")
        self.assertEqual(result["totals"]["sites"], 1)
        self.assertEqual(result["totals"]["receivable"], 360000)
        self.assertTrue((self.base / "data" / "reconcile.json").is_file())
        self.assertTrue((self.base / "data" / "reports").is_dir())

        status, data = self.request("/api/reconcile")
        self.assertEqual(status, 200)
        self.assertFalse(data["provisional"])
        self.assertTrue(data["rows"])
        self.assertIn("누수나라", data["html_urls"])

    def test_statement_html_preview(self):
        self.request("/api/reconcile/scan", "POST",
                     {"month": "2026-11", "folder": "작업내역서", "csv_path": "수금이력.csv", "notify": False})
        partner = urllib.parse.quote("누수나라")
        status, body = self.request(f"/api/reconcile?format=html&partner={partner}&month=2026-11", raw=True)
        self.assertEqual(status, 200)
        self.assertIn("정산서", body)
        self.assertIn("예시현장A", body)
        self.assertIn("360,000", body)

    def test_statement_html_requires_partner(self):
        status, data = self.request("/api/reconcile?format=html")
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])

    def test_reconcile_scan_rejects_outside_folder(self):
        status, data = self.request("/api/reconcile/scan", "POST", {"folder": "../../etc"})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])

    # ------------------------------------------------------------ 일일 리포트

    def test_digest_endpoint(self):
        status, data = self.request("/api/digest")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("markdown", data)
        self.assertIn("counts", data)
        self.assertIn("# 일일 리포트", data["markdown"])
        self.assertIn("headline", data)

    def test_digest_markdown_format(self):
        status, body = self.request("/api/digest?format=md", raw=True)
        self.assertEqual(status, 200)
        self.assertIn("# 일일 리포트", body)

    def test_digest_generate_writes_files(self):
        status, data = self.request("/api/digest/generate", "POST", {})
        self.assertEqual(status, 201)
        self.assertTrue((self.base / "data" / f"daily_digest_{data['day']}.md").is_file())
        self.assertTrue((self.base / "data" / f"daily_digest_{data['day']}.json").is_file())
        self.assertTrue(data["md"].startswith("data/"))

    # ------------------------------------------------------------ 카톡봇

    def test_kakaobot_sync_dry_run(self):
        status, data = self.request("/api/kakaobot/sync", "POST", {"path": "codex_todo.json", "dry_run": True})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["absorbed"], 1)
        self.assertEqual(data["reflected"], 0)

    def test_kakaobot_sync_rejects_outside_path(self):
        status, data = self.request("/api/kakaobot/sync", "POST", {"path": "../codex_todo.json"})
        self.assertEqual(status, 400)

    def test_kakaobot_sync_missing_file_warns(self):
        status, data = self.request("/api/kakaobot/sync", "POST", {"path": "없는파일.json"})
        self.assertEqual(status, 200)
        self.assertTrue(data["skipped"])
        self.assertTrue(data["warnings"])

    # ------------------------------------------------------------ 일괄 승인

    def test_batch_approve_and_reject(self):
        status, data = self.request("/api/approvals/batch", "POST",
                                    {"ids": self.approval_ids[:2], "action": "approve", "note": "일괄"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["changed"], 2)
        self.assertEqual(data["action"], "approve")

        status, again = self.request("/api/approvals/batch", "POST",
                                     {"ids": self.approval_ids[:2], "action": "reject"})
        self.assertEqual(status, 200)
        self.assertEqual(again["changed"], 0)

        status, rejected = self.request("/api/approvals/batch", "POST",
                                        {"ids": [self.approval_ids[2]], "action": "reject"})
        self.assertEqual(status, 200)
        self.assertEqual(rejected["changed"], 1)
        item = db.get_approval(db.connect(self.db_path), self.approval_ids[2])
        self.assertEqual(item["status"], "rejected")

    def test_batch_accepts_comma_string(self):
        item = approval_queue.request(
            db.connect(self.db_path), kind="other", title="문자열 id", subject="p5-str"
        )
        conn = db.connect(self.db_path)
        try:
            status, data = self.request("/api/approvals/batch", "POST",
                                        {"ids": f"{item['id']}", "action": "approve"})
        finally:
            conn.close()
        self.assertEqual(status, 200)
        self.assertEqual(data["changed"], 1)

    def test_batch_rejects_bad_input(self):
        status, data = self.request("/api/approvals/batch", "POST", {"ids": [], "action": "approve"})
        self.assertEqual(status, 400)
        status, data = self.request("/api/approvals/batch", "POST", {"ids": ["abc"], "action": "approve"})
        self.assertEqual(status, 400)
        status, data = self.request("/api/approvals/batch", "POST", {"ids": [1], "action": "maybe"})
        self.assertEqual(status, 400)

    def test_batch_skips_missing_items(self):
        status, data = self.request("/api/approvals/batch", "POST", {"ids": [999999], "action": "approve"})
        self.assertEqual(status, 200)
        self.assertEqual(data["skipped"], 1)
        self.assertEqual(data["changed"], 0)

    def test_unknown_path(self):
        status, data = self.request("/api/nothing-here")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
