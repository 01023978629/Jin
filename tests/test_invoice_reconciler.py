"""내역서-수금 대사 — 판정·위험도·정산서·파일·승인 요청."""

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
for path in (str(ROOT), str(FIXTURES)):
    if path not in sys.path:
        sys.path.insert(0, path)

from sample_files import make_xlsx  # noqa: E402
from woocheol import db, invoice_reconciler as rec  # noqa: E402


def statement_rows(site="예시현장A", total=660000, day=(2026, 11, 5)):
    return [
        ["공사내역서"],
        ["현장명", site, "", "작성일", ("date", date(*day))],
        ["공종", "욕실 방수"],
        [],
        ["No", "품명", "규격", "수량", "단가", "금액"],
        [1, "우레탄 방수", "1.5mm", 12, 25000, 300000],
        [2, "배관 교체", "15A", 4, 45000, 180000],
        ["", "소계", "", "", "", 600000],
        ["", "합계", "", "", "", total],
    ]


class ReconcilerBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-rec-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def xlsx(self, name, site="예시현장A", total=660000, day=(2026, 11, 5)):
        path = self.root / name
        path.write_bytes(make_xlsx(statement_rows(site=site, total=total, day=day)))
        return path


class StatementReadTests(ReconcilerBase):
    def test_reads_xlsx_amount_site_partner_month(self):
        path = self.xlsx("작업내역서20261105_누수나라.xlsx")
        row = rec.read_statement(path)
        self.assertEqual(row["site"], "예시현장A")
        self.assertEqual(row["partner"], "누수나라")
        self.assertEqual(row["amount"], 660000)
        self.assertEqual(row["month"], "2026-11")
        self.assertTrue(row["amount_known"])
        self.assertEqual(row["error"], "")

    def test_reads_csv_statement(self):
        path = self.root / "2026-11_더케이_내역서.csv"
        path.write_text(
            "현장명,작성일,품명,수량,단가,금액\n예시현장B,2026-11-09,도배,1,250000,250000\n", encoding="utf-8"
        )
        row = rec.read_statement(path)
        self.assertEqual(row["site"], "예시현장B")
        self.assertEqual(row["partner"], "더케이")
        self.assertEqual(row["amount"], 250000)

    def test_reads_json_statement(self):
        path = self.root / "집담_2026-11_내역서.json"
        path.write_text(
            json.dumps({"site_name": "예시현장C", "date": "2026-11-12", "total": 120000}, ensure_ascii=False),
            encoding="utf-8",
        )
        row = rec.read_statement(path)
        self.assertEqual(row["site"], "예시현장C")
        self.assertEqual(row["amount"], 120000)

    def test_skips_other_files(self):
        path = self.root / "사진.jpg"
        path.write_bytes(b"x")
        self.assertIsNone(rec.read_statement(path))

    def test_broken_file_still_returns_row_with_error(self):
        path = self.root / "작업내역서20261105_누수나라.xlsx"
        path.write_bytes(b"not a zip")
        row = rec.read_statement(path)
        self.assertIsNotNone(row)
        self.assertTrue(row["error"])
        self.assertFalse(row["amount_known"])

    def test_load_statements_walks_folder(self):
        self.xlsx("작업내역서20261105_누수나라.xlsx")
        self.xlsx("2026-11_더케이_내역서.xlsx", site="예시현장B", total=100000)
        (self.root / "메모.txt").write_text("무시", encoding="utf-8")
        rows = rec.load_statements(self.root)
        self.assertEqual(len(rows), 2)
        sites = {row["site"] for row in rows}
        self.assertEqual(sites, {"예시현장A", "예시현장B"})

    def test_missing_folder_returns_empty(self):
        self.assertEqual(rec.load_statements(self.root / "없음"), [])


class PaymentLoadTests(ReconcilerBase):
    def test_reads_payment_csv(self):
        path = self.root / "수금이력.csv"
        path.write_text(
            "날짜,현장,금액,메모\n2026-11-20,예시현장A,300000,누수나라 1차\n2026-11-25,예시현장A,360000,잔금\n",
            encoding="utf-8",
        )
        payments = rec.load_payments(csv_path=path)
        self.assertEqual(len(payments), 2)
        self.assertEqual(sum(row["amount"] for row in payments), 660000)
        self.assertEqual(payments[0]["partner"], "누수나라")
        self.assertEqual(payments[0]["source"], "수금이력")

    def test_reads_field_app_paylog(self):
        path = self.root / "현장데이터.json"
        path.write_text(
            json.dumps(
                {
                    "payLog": [
                        {"project": "예시현장B", "d": "2026-11-21", "amt": 120000, "memo": "1차", "stmt": ""}
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        payments = rec.load_payments(field_app=path)
        self.assertEqual(len(payments), 1)
        self.assertEqual(payments[0]["site"], "예시현장B")
        self.assertEqual(payments[0]["amount"], 120000)
        self.assertEqual(payments[0]["source"], "현장앱")

    def test_missing_sources_are_empty(self):
        self.assertEqual(rec.load_payments(csv_path=self.root / "없음.csv"), [])


class ReconcileTests(ReconcilerBase):
    def statements(self, amount, site="예시현장A", partner="누수나라", day="2026-11-05", month="2026-11"):
        return [
            {
                "file": "작업내역서.xlsx",
                "site": site,
                "partner": partner,
                "date": day,
                "month": month,
                "amount": amount,
                "amount_known": amount is not None,
                "error": "",
            }
        ]

    def payments(self, amount, site="예시현장A", day="2026-11-20"):
        return [{"site": site, "date": day, "amount": amount, "memo": "", "partner": None, "source": "수금이력"}]

    def test_paid_in_full(self):
        result = rec.reconcile(self.statements(660000), self.payments(660000), month="2026-11", today="2026-12-01")
        row = result["rows"][0]
        self.assertEqual(row["status"], "paid")
        self.assertEqual(row["balance"], 0)
        self.assertEqual(row["receivable"], 0)
        self.assertEqual(row["risk"], "normal")

    def test_partial_payment_shows_balance(self):
        result = rec.reconcile(self.statements(660000), self.payments(300000), month="2026-11", today="2026-12-01")
        row = result["rows"][0]
        self.assertEqual(row["status"], "partial")
        self.assertEqual(row["balance"], 360000)
        self.assertEqual(row["receivable"], 360000)

    def test_unpaid(self):
        result = rec.reconcile(self.statements(660000), [], month="2026-11", today="2026-12-01")
        self.assertEqual(result["rows"][0]["status"], "unpaid")
        self.assertEqual(result["totals"]["receivable"], 660000)

    def test_overpaid(self):
        result = rec.reconcile(self.statements(300000), self.payments(350000), month="2026-11", today="2026-12-01")
        row = result["rows"][0]
        self.assertEqual(row["status"], "overpaid")
        self.assertEqual(row["overpaid"], 50000)
        self.assertEqual(row["risk"], "normal")

    def test_payment_without_statement_is_missing_statement(self):
        result = rec.reconcile([], self.payments(300000), month="2026-11", today="2026-12-01")
        row = result["rows"][0]
        self.assertEqual(row["status"], "missing_statement")
        self.assertTrue(result["missing"])

    def test_site_from_one_cycle_without_anything_is_missing(self):
        result = rec.reconcile(
            [], [], sites=[{"name": "예시현장C", "partner": "집담", "work_date": "2026-11-02"}],
            month="2026-11", today="2026-12-01",
        )
        self.assertEqual(result["rows"][0]["status"], "missing_statement")
        self.assertEqual(result["rows"][0]["partner"], "집담")

    def test_risk_thresholds(self):
        result = rec.reconcile(
            self.statements(660000, day="2026-11-05"),
            [],
            month="2026-11",
            today="2026-12-11",
            config={"grace_days": 20, "attention_days": 30, "overdue_days": 45},
        )
        self.assertEqual(result["rows"][0]["risk"], "attention")  # 36일
        late = rec.reconcile(
            self.statements(660000, day="2026-10-01", month="2026-10"),
            [],
            month="2026-10",
            today="2026-12-11",
        )
        self.assertEqual(late["rows"][0]["risk"], "overdue")
        fresh = rec.reconcile(
            self.statements(660000, day="2026-12-05"),
            [],
            month="2026-11",
            today="2026-12-11",
        )
        self.assertEqual(fresh["rows"][0]["risk"], "normal")

    def test_paid_site_is_not_overdue(self):
        result = rec.reconcile(
            self.statements(100000, day="2026-09-01", month="2026-09"),
            self.payments(100000, day="2026-09-10"),
            month="2026-09",
            today="2026-12-11",
        )
        self.assertEqual(result["rows"][0]["risk"], "normal")

    def test_month_filter_keeps_only_that_month(self):
        rows = self.statements(100000) + self.statements(200000, site="예시현장B", month="2026-10")
        result = rec.reconcile(rows, [], month="2026-11", today="2026-12-01")
        self.assertEqual([row["site"] for row in result["rows"]], ["예시현장A"])

    def test_later_payment_still_counts_for_last_month(self):
        result = rec.reconcile(
            self.statements(660000, day="2026-10-31", month="2026-10"),
            [{"site": "예시현장A", "date": "2026-11-15", "amount": 660000, "memo": "", "partner": None}],
            month="2026-10",
            today="2026-11-30",
        )
        self.assertEqual(result["rows"][0]["status"], "paid")

    def test_payment_for_another_month_statement_is_skipped(self):
        result = rec.reconcile(
            self.statements(660000, day="2026-12-02", month="2026-12"),
            self.payments(300000, day="2026-12-05"),
            month="2026-11",
            today="2026-12-11",
        )
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["totals"]["receivable"], 0)

    def test_payment_before_month_start_is_ignored(self):
        result = rec.reconcile(
            self.statements(660000, day="2026-11-20"),
            self.payments(100000, day="2026-10-10"),
            month="2026-11",
            today="2026-12-01",
        )
        self.assertEqual(result["rows"][0]["paid"], 0)
        self.assertEqual(result["rows"][0]["status"], "unpaid")

    def test_aliases_merge_same_site(self):
        result = rec.reconcile(
            self.statements(100000, site="○○로9번길"),
            self.payments(100000, site="○○동 주택"),
            month="2026-11",
            today="2026-12-01",
            aliases={"○○로9번길": "○○동 주택"},
        )
        self.assertEqual(len(result["rows"]), 1)
        self.assertEqual(result["rows"][0]["status"], "paid")
        self.assertEqual(result["rows"][0]["site"], "○○동 주택")

    def test_partner_summary_totals(self):
        rows = self.statements(660000) + self.statements(300000, site="예시현장B", partner="더케이")
        payments = self.payments(300000) + self.payments(100000, site="예시현장B")
        result = rec.reconcile(rows, payments, month="2026-11", today="2026-12-01")
        partners = {item["partner"]: item for item in result["partners"]}
        self.assertEqual(partners["누수나라"]["billed"], 660000)
        self.assertEqual(partners["누수나라"]["receivable"], 360000)
        self.assertEqual(partners["누수나라"]["unpaid"], 1)
        self.assertEqual(partners["더케이"]["receivable"], 200000)
        self.assertEqual(result["totals"]["billed"], 960000)
        self.assertEqual(result["totals"]["paid"], 400000)
        self.assertEqual(result["totals"]["receivable"], 560000)

    def test_by_status_counts(self):
        rows = self.statements(100000, site="A현장") + self.statements(100000, site="B현장")
        payments = self.payments(100000, site="A현장")
        result = rec.reconcile(rows, payments, month="2026-11", today="2026-12-01")
        self.assertEqual(result["totals"]["by_status"]["paid"], 1)
        self.assertEqual(result["totals"]["by_status"]["unpaid"], 1)

    def test_status_helpers(self):
        self.assertEqual(rec.status_for(billed=None, paid=0), "missing_statement")
        self.assertEqual(rec.status_for(billed=100, paid=0), "unpaid")
        self.assertEqual(rec.status_for(billed=100, paid=50), "partial")
        self.assertEqual(rec.status_for(billed=100, paid=100), "paid")
        self.assertEqual(rec.status_for(billed=100, paid=150), "overpaid")
        self.assertEqual(rec.risk_for(None), "normal")
        self.assertEqual(rec.risk_for(5), "normal")
        self.assertEqual(rec.risk_for(25), "attention")
        self.assertEqual(rec.risk_for(60), "overdue")


class StatementHtmlTests(ReconcilerBase):
    def test_html_has_title_rows_and_totals(self):
        result = rec.reconcile(
            [{"file": "a.xlsx", "site": "예시현장A", "partner": "누수나라", "date": "2026-11-05",
              "month": "2026-11", "amount": 660000, "amount_known": True, "error": ""}],
            [{"site": "예시현장A", "date": "2026-11-20", "amount": 300000, "memo": "", "partner": None}],
            month="2026-11", today="2026-12-01",
        )
        page = rec.render_partner_statement_html("누수나라", result["rows"], month="2026-11")
        self.assertIn("<!doctype html>", page)
        self.assertIn("누수나라 정산서", page)
        self.assertIn("예시현장A", page)
        self.assertIn("660,000원", page)
        self.assertIn("360,000원", page)
        self.assertIn("@media print", page)
        self.assertIn("viewport", page)

    def test_html_escapes_customer_text(self):
        page = rec.render_partner_statement_html(
            "누수나라",
            [{"site": "<script>alert(1)</script>", "billed": 1, "paid": 0, "balance": 1,
              "status": "unpaid", "status_label": "미입금", "risk": "normal", "risk_label": "정상"}],
            month="2026-11",
        )
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)

    def test_empty_statement_says_no_sites(self):
        page = rec.render_partner_statement_html("누수나라", [], month="2026-11")
        self.assertIn("해당 현장이 없습니다", page)

    def test_write_reports_writes_json_and_html(self):
        result = rec.reconcile(
            [{"file": "a.xlsx", "site": "예시현장A", "partner": "누수나라", "date": "2026-11-05",
              "month": "2026-11", "amount": 100000, "amount_known": True, "error": ""}],
            [],
            month="2026-11", today="2026-12-01",
        )
        out = rec.write_reports(result, self.root / "reports")
        self.assertTrue(Path(out["json"]).is_file())
        self.assertIn("누수나라", out["html"])
        self.assertTrue(Path(out["html"]["누수나라"]).is_file())
        saved = json.loads(Path(out["json"]).read_text(encoding="utf-8"))
        self.assertEqual(saved["totals"]["receivable"], 100000)

    def test_load_report_reads_or_none(self):
        self.assertIsNone(rec.load_report(self.root / "없음.json"))
        path = self.root / "r.json"
        path.write_text("{깨짐", encoding="utf-8")
        self.assertIsNone(rec.load_report(path))
        path.write_text(json.dumps({"month": "2026-11"}), encoding="utf-8")
        self.assertEqual(rec.load_report(path)["month"], "2026-11")


class ScanTests(ReconcilerBase):
    def setUp(self):
        super().setUp()
        self.conn = db.connect(self.root / "loop_runs.db")
        self.addCleanup(self.conn.close)
        self.statements = self.root / "작업내역서"
        self.statements.mkdir()
        self.xlsx_name = self.statements / "작업내역서20261105_누수나라.xlsx"
        self.xlsx_name.write_bytes(make_xlsx(statement_rows()))
        self.csv = self.root / "수금이력.csv"
        self.csv.write_text(
            "날짜,현장,금액,메모\n2026-11-20,예시현장A,300000,누수나라 1차\n", encoding="utf-8"
        )

    def test_scan_links_files_and_db(self):
        db.upsert_one_cycle_site(
            self.conn, site_key="예시현장A", name="예시현장A", partner="누수나라",
            work_date="2026-11-05", open_stages=["5_수금"],
        )
        result = rec.scan(
            self.conn, month="2026-11", folder=self.statements, csv_path=self.csv,
            notify=False, write=False, root=self.root, today="2026-12-11",
        )
        self.assertEqual(result["sources"]["statements"], 1)
        self.assertEqual(result["sources"]["payments"], 1)
        self.assertEqual(result["totals"]["receivable"], 360000)
        self.assertEqual(result["rows"][0]["status"], "partial")

    def test_scan_notifies_and_requests_approval(self):
        result = rec.scan(
            self.conn, month="2026-11", folder=self.statements, csv_path=self.csv,
            notify=True, write=False, root=self.root, today="2026-12-11",
            config={"grace_days": 1, "attention_days": 2, "overdue_days": 3},
        )
        self.assertTrue(result["overdue"])
        self.assertTrue(result.get("approvals"))
        alerts = db.list_alerts(self.conn, status="open", limit=50)
        self.assertTrue(any(alert["source"] == "reconcile" for alert in alerts))
        pending = db.list_approvals(self.conn, status="pending", kind="billing", limit=10)
        self.assertTrue(pending)
        self.assertIn("정산서", pending[0]["title"])

    def test_scan_writes_reports(self):
        result = rec.scan(
            self.conn, month="2026-11", folder=self.statements, csv_path=self.csv,
            notify=False, write=True, root=self.root, out_dir=self.root / "reports",
            today="2026-12-11",
        )
        self.assertTrue(Path(result["report"]["json"]).is_file())

    def test_approval_keys_do_not_duplicate(self):
        first = rec.scan(self.conn, month="2026-11", folder=self.statements, csv_path=self.csv,
                         notify=True, write=False, root=self.root, today="2026-12-11")
        second = rec.scan(self.conn, month="2026-11", folder=self.statements, csv_path=self.csv,
                          notify=True, write=False, root=self.root, today="2026-12-11")
        self.assertEqual(first["approvals"][0]["id"], second["approvals"][0]["id"])
        pending = db.list_approvals(self.conn, status="pending", kind="billing", limit=20)
        self.assertEqual(len(pending), 1)

    def test_summary_from_one_cycle_is_provisional(self):
        db.upsert_one_cycle_site(
            self.conn, site_key="예시현장D", name="예시현장D", partner="집담",
            work_date="2026-11-02", open_stages=["4_내역서"],
        )
        info = rec.summary(self.conn)
        self.assertTrue(info["provisional"])
        self.assertEqual(info["rows"][0]["status"], "missing_statement")

    def test_scan_step_writes_out_file(self):
        db.upsert_one_cycle_site(
            self.conn, site_key="예시현장A", name="예시현장A", partner="누수나라", work_date="2026-11-05",
        )
        given = {"db_path": str(self.root / "loop_runs.db"), "workdir": str(self.root)}
        result = rec.scan_step(
            {"month": "2026-11", "folder": "작업내역서", "csv_path": "수금이력.csv",
             "out": "data/reconcile.json", "no_notify": True},
            given,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["month"], "2026-11")
        self.assertTrue((self.root / "data" / "reconcile.json").is_file())
        self.assertEqual(result["receivable"], 360000)

    def test_config_thresholds(self):
        config, warnings = rec.load_config(None, self.root)
        self.assertEqual(config["grace_days"], 20)
        self.assertIsInstance(warnings, list)
        custom = self.root / "partners.json"
        custom.write_text(json.dumps({"grace_days": 10, "overdue_days": 40}), encoding="utf-8")
        loaded, _ = rec.load_config(custom)
        self.assertEqual(loaded["grace_days"], 10)
        self.assertEqual(loaded["overdue_days"], 40)


if __name__ == "__main__":
    unittest.main()
