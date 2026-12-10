"""내역서·수금 — 파일 이름 읽기·빠진 내역서·남은 돈·알림."""

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import billing_cycle, db  # noqa: E402


CONFIG = {
    "partners": [
        {"name": "누수나라", "aliases": ["누수"]},
        {"name": "더케이", "aliases": []},
        {"name": "집담", "aliases": []},
    ],
    "grace_days": 20,
    "statement_days": [1, 5],
}


class ConfigTests(unittest.TestCase):
    def test_builtin_config_parses(self):
        config, warnings = billing_cycle.load_config(ROOT / "config" / "partners.json")
        names = billing_cycle.partner_names(config)
        self.assertIn("누수나라", names)
        self.assertEqual(config["grace_days"], 20)
        self.assertEqual(warnings, [])

    def test_missing_partners_warns(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "partners.json"
            path.write_text('{"partners": []}', encoding="utf-8")
            config, warnings = billing_cycle.load_config(path)
        self.assertEqual(len(config["partners"]), 3)
        self.assertTrue(warnings)

    def test_partner_of_matches_alias(self):
        self.assertEqual(billing_cycle.partner_of("누수 작업", CONFIG), "누수나라")
        self.assertEqual(billing_cycle.partner_of("더케이 내역", CONFIG), "더케이")
        self.assertIsNone(billing_cycle.partner_of("아무 글", CONFIG))


class StatementNameTests(unittest.TestCase):
    def test_parse_compact_date(self):
        parsed = billing_cycle.parse_statement_name("작업내역서20261030_누수나라.xlsx", CONFIG)
        self.assertEqual(parsed["partner"], "누수나라")
        self.assertEqual(parsed["month"], "2026-10")
        self.assertEqual(parsed["kind"], "xlsx")

    def test_parse_loose_month_and_pdf(self):
        parsed = billing_cycle.parse_statement_name("공사내역서_2026-10_더케이.pdf", CONFIG)
        self.assertEqual(parsed["month"], "2026-10")
        self.assertEqual(parsed["kind"], "pdf")

    def test_ignore_unknown_partner_or_suffix(self):
        self.assertIsNone(billing_cycle.parse_statement_name("견적서.xlsx", CONFIG))
        self.assertIsNone(billing_cycle.parse_statement_name("작업내역서20261030_누수나라.jpg", CONFIG))

    def test_statement_filename(self):
        self.assertEqual(billing_cycle.statement_filename("누수나라", "2026-10"), "작업내역서20261030_누수나라.xlsx")
        self.assertEqual(billing_cycle.statement_filename("집담", "2026-01", ".pdf"), "작업내역서20260130_집담.pdf")

    def test_month_helpers(self):
        self.assertEqual(billing_cycle.month_of("2026-10-30"), "2026-10")
        self.assertEqual(billing_cycle.month_of("없음"), None)
        self.assertEqual(billing_cycle.shift_month("2026-01", -1), "2025-12")
        self.assertEqual(billing_cycle.shift_month("2026-12", 1), "2027-01")


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-bill-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_finds_statements(self):
        (self.base / "작업내역서20261030_누수나라.xlsx").write_bytes(b"x")
        (self.base / "sub").mkdir()
        (self.base / "sub" / "공사내역서_2026-10_더케이.pdf").write_bytes(b"x")
        (self.base / "메모.txt").write_text("x", encoding="utf-8")
        found = billing_cycle.scan_statements(self.base, CONFIG)
        self.assertEqual({item["partner"] for item in found}, {"누수나라", "더케이"})
        self.assertTrue(all(item["bytes"] > 0 for item in found))
        self.assertEqual(billing_cycle.scan_statements(self.base / "없음", CONFIG), [])

    def test_analyze_missing_statement(self):
        sites = [
            {"name": "○○아파트", "partner": "누수나라", "work_date": "2026-10-30", "open_stages": ["5_수금"]},
            {"name": "△△빌라", "partner": "더케이", "work_date": "2026-10-28", "open_stages": []},
        ]
        statements = [{"file": "작업내역서20261030_누수나라.xlsx", "partner": "누수나라", "month": "2026-10"}]
        report = billing_cycle.analyze(sites, statements, month="2026-10", config=CONFIG)
        missing = {item["partner"] for item in report["missing"]}
        self.assertEqual(missing, {"더케이"})
        self.assertEqual(report["unpaid"][0]["site"], "○○아파트")
        self.assertEqual(report["counts"]["statements"], 1)
        self.assertTrue(report["expected_files"])

    def test_analyze_no_jobs_no_missing(self):
        report = billing_cycle.analyze([], [], month="2026-10", config=CONFIG)
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["unpaid"], [])
        self.assertEqual(report["counts"]["partners"], 3)

    def test_analyze_unpaid_reason_without_statement(self):
        sites = [{"name": "○○아파트", "partner": "집담", "work_date": "2026-10-02", "open_stages": ["5_수금"]}]
        report = billing_cycle.analyze(sites, [], month="2026-10", config=CONFIG)
        self.assertIn("내역서·입금 기록이 없습니다", report["unpaid"][0]["reason"])

    def test_alerts_for_limits(self):
        report = {
            "missing": [{"partner": "더케이", "month": "2026-10", "reason": "없음"}],
            "unpaid": [{"site": "○○아파트", "reason": "미수"}],
        }
        alerts = billing_cycle.alerts_for(report)
        self.assertEqual(len(alerts), 2)
        self.assertTrue(all(alert["source"] == "billing" for alert in alerts))

    def test_run_adds_alerts(self):
        db_path = self.base / "t.db"
        conn = db.connect(db_path)
        try:
            db.upsert_one_cycle_site(
                conn, site_key="a", name="○○아파트", partner="누수나라",
                work_date="2026-09-30", open_stages=["5_수금"],
            )
            report = billing_cycle.run(conn, month="2026-09", folder=self.base, config=CONFIG)
            self.assertTrue(report["unpaid"])
            alerts = db.list_alerts(conn)
            self.assertTrue(any(alert["source"] == "billing" for alert in alerts))
        finally:
            conn.close()

    def test_scan_step(self):
        result = billing_cycle.scan_step(
            {"month": "2026-10", "folder": str(self.base), "out": str(self.base / "billing.json")},
            {"db_path": str(self.base / "t.db"), "workdir": str(self.base)},
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["month"], "2026-10")
        self.assertTrue(Path(result["report"]).is_file())

    def test_due_soon_and_overdue(self):
        self.assertTrue(billing_cycle.due_soon(datetime(2026, 1, 1), CONFIG))
        self.assertFalse(billing_cycle.due_soon(datetime(2026, 1, 9), CONFIG))
        self.assertEqual(billing_cycle.statement_deadline("2026-10", CONFIG), "2026-10-05")
        self.assertTrue(billing_cycle.is_overdue("2026-10", today="2026-10-06", config=CONFIG))
        self.assertFalse(billing_cycle.is_overdue("2026-10", today="2026-10-05", config=CONFIG))

    def test_payment_lag(self):
        lag = billing_cycle.payment_lag([
            {"statement_date": "2026-10-01", "paid_at": "2026-10-11"},
            {"statement_date": "2026-10-01", "paid_at": "2026-12-01"},
            {"statement_date": "깨짐", "paid_at": "2026-12-01"},
        ])
        self.assertEqual(lag["count"], 2)
        self.assertEqual(lag["average_days"], 35.5)
        self.assertEqual(lag["max_days"], 61)
        self.assertEqual(len(lag["overdue"]), 1)

    def test_unpaid_from_csv(self):
        path = self.base / "수금이력.csv"
        path.write_text("날짜,현장명,금액\n2026-10-05,○○아파트,300000\n2026-10-06,△△빌라,100000\n", encoding="utf-8")
        paid = billing_cycle.unpaid_from_csv(path, "2026-10", CONFIG)
        self.assertEqual(len(paid), 2)
        self.assertEqual(paid[0]["paid"], 300000)
        self.assertEqual(billing_cycle.unpaid_from_csv(self.base / "없음.csv", "2026-10", CONFIG), [])


if __name__ == "__main__":
    unittest.main()
