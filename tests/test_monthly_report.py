"""월간 경영 리포트 — 매출·수금·공정·마진·홍보·릴레이·승인·보증."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import approval_queue, db, monthly_report, publish_queue, work_queue  # noqa: E402


def write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class MonthlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-monthly-")
        self.base = Path(self.tmp.name)
        self.conn = db.connect(self.base / "loop_runs.db")
        write(self.base / "data" / "reconcile.json", {
            "month": "2026-11",
            "rows": [
                {"site": "예시현장A", "partner": "누수나라", "billed": 500000, "paid": 500000,
                 "receivable": 0, "status": "paid", "risk": "normal"},
                {"site": "예시현장B", "partner": "더케이", "billed": 400000, "paid": 100000,
                 "receivable": 300000, "status": "partial", "risk": "attention"},
            ],
            "overdue": [{"site": "예시현장B", "receivable": 300000, "days_open": 50}],
            "totals": {"billed": 900000, "paid": 600000, "receivable": 300000},
        })
        write(self.base / "data" / "warranty.json", {
            "counts": {"sites": 2, "expiring": 1, "expired": 0, "free_check": 1, "review_candidates": 2},
            "sites": [{"name": "예시현장A", "trades": ["방수"]}, {"name": "예시현장B", "trades": ["방수", "배관"]}],
        })
        publish_queue.enqueue(self.conn, channel="danggeun", title="예시현장A 글", day="2026-11-10")
        db.mark_publish(self.conn, 1, "posted", url="https://example.com/1", posted_at="2026-11-11T10:00:00+09:00")
        work_queue.add(self.conn, kind="case_draft", title="예시현장A 초안", subject="mq-a")
        task = work_queue.claim(self.conn, worker="codex1")
        if task:
            work_queue.complete(self.conn, task, "ok")
        approval_queue.request(self.conn, kind="publish", title="예시현장A 승인", subject="ma-a")
        relay_id = db.start_relay_run(self.conn, cycle_key="2026-11-01", workers=["codex1"])
        db.finish_relay_run(self.conn, relay_id, "completed")
        self.conn.execute("UPDATE relay_runs SET started_at = '2026-11-05T09:00:00+09:00' WHERE id = ?", (relay_id,))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_build_counts_and_sections(self):
        report = monthly_report.build(self.conn, month="2026-11", root=self.base)
        self.assertEqual(report["month"], "2026-11")
        self.assertEqual(report["money"]["billed"], 900000)
        self.assertEqual(report["money"]["paid"], 600000)
        self.assertEqual(report["money"]["receivable"], 300000)
        self.assertEqual(report["money"]["collection_pct"], 66.7)
        self.assertEqual(report["money"]["overdue_count"], 1)
        self.assertEqual(report["warranty"]["expiring"], 1)
        self.assertIn("방수", report["trades"])
        self.assertEqual(report["publish"]["total"], 1)
        self.assertGreaterEqual(report["margin"]["margin_pct"], 0)
        self.assertIn("2026-11 매출", report["headline"])

    def test_markdown_has_eight_sections(self):
        report = monthly_report.build(self.conn, month="2026-11", root=self.base)
        markdown = monthly_report.render_markdown(report)
        for needle in ("# 2026-11 월간 경영 리포트", "## 1. 요약", "## 2. 매출·수금", "## 3. 공정 분포",
                       "## 4. 마진", "## 5. 홍보", "## 6. 릴레이·일감", "## 7. 승인",
                       "## 8. 보증·알림", "비율 추정"):
            with self.subTest(needle=needle):
                self.assertIn(needle, markdown)

    def test_html_renders_tables_and_escapes(self):
        report = monthly_report.build(self.conn, month="2026-11", root=self.base)
        page = monthly_report.render_html(report)
        self.assertTrue(page.startswith("<!doctype html>"))
        self.assertIn("<table>", page)
        self.assertIn("</table>", page)
        self.assertIn("예시현장A", page)
        self.assertNotIn("<script>", page)

    def test_save_and_load(self):
        report = monthly_report.build(self.conn, month="2026-11", root=self.base)
        saved = monthly_report.save(report, root=self.base)
        self.assertEqual(saved["month"], "2026-11")
        for key in ("md", "html", "json"):
            self.assertTrue(Path(saved["files"][key]).is_file(), key)
        loaded = monthly_report.load("2026-11", root=self.base)
        self.assertTrue(loaded)
        summary = monthly_report.summary(self.conn, month="2026-11", root=self.base)
        self.assertFalse(summary["provisional"])

    def test_summary_provisional(self):
        summary = monthly_report.summary(self.conn, month="2026-11", root=self.base)
        self.assertTrue(summary["provisional"])
        self.assertIn("markdown", summary)
        refreshed = monthly_report.summary(self.conn, month="2026-11", root=self.base, refresh=True)
        self.assertTrue(refreshed["provisional"])

    def test_empty_month_does_not_crash(self):
        report = monthly_report.build(self.conn, month="2020-01", root=self.base)
        self.assertEqual(report["money"]["billed"], 0)
        self.assertEqual(report["money"]["collection_pct"], 0.0)
        self.assertIn("2020-01", monthly_report.render_markdown(report))

    def test_no_personal_data_literals(self):
        import re

        text = (ROOT / "woocheol" / "monthly_report.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)", text))
        self.assertIsNone(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text))


if __name__ == "__main__":
    unittest.main()
