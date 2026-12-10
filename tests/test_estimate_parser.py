"""공사내역서 파서 테스트 — xlsx 는 zip+xml 로 직접 만들고, csv·json 도 함께 봅니다."""

import json
import subprocess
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

from sample_files import estimate_rows, make_xlsx  # noqa: E402
from woocheol import db, estimate_parser  # noqa: E402

CLI = ROOT / "scripts" / "parse_estimate.py"


class ParseValueTests(unittest.TestCase):
    def test_parse_number(self):
        cases = {
            "1,200,000": 1200000,
            "₩ 35,000": 35000,
            "25000원": 25000,
            12.5: 12.5,
            "(5000)": -5000,
            "수량": None,
            "": None,
            None: None,
            True: None,
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(estimate_parser.parse_number(raw), expected)

    def test_parse_date(self):
        self.assertEqual(estimate_parser.parse_date("2026-12-05"), "2026-12-05")
        self.assertEqual(estimate_parser.parse_date("2026.12.05"), "2026-12-05")
        self.assertEqual(estimate_parser.parse_date("2026년 12월 5일"), "2026-12-05")
        self.assertEqual(estimate_parser.parse_date("2026/12/05 10:30"), "2026-12-05")
        self.assertEqual(estimate_parser.parse_date(date(2026, 7, 1)), "2026-07-01")
        self.assertIsNone(estimate_parser.parse_date("2026-02-31"))
        self.assertIsNone(estimate_parser.parse_date("내일"))
        self.assertTrue(estimate_parser.parse_date("12/05").endswith("-12-05"))

    def test_keys_are_deterministic_and_readable(self):
        first = estimate_parser.site_key_for("둔산동 101동 욕실")
        second = estimate_parser.site_key_for("둔산동 101동 욕실")
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("site-둔산동"))
        self.assertNotEqual(first, estimate_parser.site_key_for("월평동 202호"))



class ParseXlsxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-est-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write_xlsx(self, rows=None, name="견적서.xlsx") -> Path:
        path = self.root / name
        path.write_bytes(make_xlsx(rows if rows is not None else estimate_rows()))
        return path

    def test_reads_site_date_items_and_totals(self):
        estimate = estimate_parser.parse_estimate(self.write_xlsx())
        self.assertEqual(estimate.site_name, "둔산동 101동 욕실")
        self.assertEqual(estimate.date, "2026-12-05")
        self.assertEqual(estimate.work_type, "욕실 방수")
        self.assertEqual(estimate.sheet, "내역서")
        self.assertEqual(len(estimate.items), 3)
        first = estimate.items[0]
        self.assertEqual(first.name, "우레탄 방수")
        self.assertEqual(first.spec, "1.5mm")
        self.assertEqual((first.qty, first.unit_price, first.amount), (12, 25000, 300000))
        self.assertEqual(estimate.subtotal, 600000)
        self.assertEqual(estimate.vat, 60000)
        self.assertEqual(estimate.total, 660000)
        self.assertEqual(estimate.items_total, 600000)
        self.assertEqual(estimate.warnings, [])

    def test_sheet_can_be_chosen_by_name_and_number(self):
        path = self.write_xlsx()
        self.assertEqual(estimate_parser.parse_estimate(path, sheet="내역서").sheet, "내역서")
        self.assertEqual(estimate_parser.parse_estimate(path, sheet="1").sheet, "내역서")
        with self.assertRaises(estimate_parser.EstimateError):
            estimate_parser.parse_estimate(path, sheet="없는시트")

    def test_total_row_missing_sums_items(self):
        rows = [
            ["현장명", "관저동 상가"],
            ["품명", "수량", "단가"],
            ["타일", 10, 20000],
            ["방수", 1, 300000],
        ]
        estimate = estimate_parser.parse_estimate(self.write_xlsx(rows, "합계없음.xlsx"))
        self.assertEqual(len(estimate.items), 2)
        self.assertEqual(estimate.total, 500000)
        self.assertTrue(any("합계 줄이 없어" in warning for warning in estimate.warnings))

    def test_total_mismatch_warns(self):
        rows = [
            ["현장명", "월평동 202호"],
            ["품명", "수량", "단가", "금액"],
            ["도배", 1, 200000, 200000],
            ["합계", "", "", 900000],
        ]
        estimate = estimate_parser.parse_estimate(self.write_xlsx(rows, "불일치.xlsx"))
        self.assertEqual(estimate.total, 900000)
        self.assertTrue(any("차이" in warning for warning in estimate.warnings))

    def test_site_name_falls_back_to_title(self):
        rows = [
            ["둔산동 101동 공사내역서"],
            ["품명", "금액"],
            ["줄눈", 150000],
        ]
        estimate = estimate_parser.parse_estimate(self.write_xlsx(rows, "제목만.xlsx"))
        self.assertEqual(estimate.site_name, "둔산동 101동")
        self.assertTrue(any("제목에서" in warning for warning in estimate.warnings))

    def test_label_words_are_not_taken_as_values(self):
        rows = [
            ["현장 주소", "", "작성일", "날짜"],
            ["현장명", "관저동 상가"],
            ["공종", "규격", "수량", "단가", "금액"],
            ["방수", "", 1, 300000, 300000],
            ["합계", "", "", "", 300000],
        ]
        estimate = estimate_parser.parse_estimate(self.write_xlsx(rows, "머리글섞임.xlsx"))
        self.assertEqual(estimate.site_name, "관저동 상가")
        self.assertNotEqual(estimate.work_type, "규격")
        self.assertEqual(estimate.total, 300000)

    def test_customer_label_is_fallback_only(self):
        rows = [
            ["고객명", "김고객"],
            ["현장명", "월평동 202호"],
            ["품명", "금액"],
            ["도배", 200000],
        ]
        estimate = estimate_parser.parse_estimate(self.write_xlsx(rows, "고객명먼저.xlsx"))
        self.assertEqual(estimate.site_name, "월평동 202호")

    def test_unknown_sheet_parts_are_tolerated(self):
        rows = [["현장명", "테스트 현장"], ["품 명", "수 량", "단 가", "금 액"], ["자재", 2, 1000, 2000]]
        estimate = estimate_parser.parse_estimate(self.write_xlsx(rows, "공백헤더.xlsx"))
        self.assertEqual(len(estimate.items), 1)

    def test_corrupt_xlsx_raises(self):
        path = self.root / "깨진.xlsx"
        path.write_bytes(b"this is not a zip")
        with self.assertRaises(estimate_parser.EstimateError):
            estimate_parser.parse_estimate(path)

    def test_missing_file_and_bad_extension(self):
        with self.assertRaises(estimate_parser.EstimateError):
            estimate_parser.parse_estimate(self.root / "없음.xlsx")
        other = self.root / "메모.docx"
        other.write_bytes(b"x")
        with self.assertRaises(estimate_parser.EstimateError):
            estimate_parser.parse_estimate(other)


class ParseCsvJsonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-est2-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_csv_utf8_with_thousands(self):
        path = self.root / "내역.csv"
        path.write_text(
            "현장명,둔산동 101동 욕실\n"
            "작성일,2026.12.05\n"
            "품명,규격,수량,단가,금액\n"
            "우레탄 방수,1.5mm,12,\"25,000\",\"300,000\"\n"
            "배관 교체,15A,4,\"45,000\",\"180,000\"\n"
            "합계,,,,480000\n",
            encoding="utf-8-sig",
        )
        estimate = estimate_parser.parse_estimate(path)
        self.assertEqual(estimate.site_name, "둔산동 101동 욕실")
        self.assertEqual(estimate.date, "2026-12-05")
        self.assertEqual(len(estimate.items), 2)
        self.assertEqual(estimate.items[0].unit_price, 25000)
        self.assertEqual(estimate.total, 480000)

    def test_csv_cp949_and_tab_delimiter(self):
        path = self.root / "내역.tsv"
        path.write_bytes(
            "현장명\t관저동 상가\n품명\t수량\t단가\n간판\t1\t500000\n합계\t\t500000\n".encode("cp949")
        )
        estimate = estimate_parser.parse_estimate(path)
        self.assertEqual(estimate.site_name, "관저동 상가")
        self.assertEqual(len(estimate.items), 1)
        self.assertEqual(estimate.total, 500000)

    def test_json_nested_and_flat(self):
        nested = self.root / "nested.json"
        nested.write_text(
            json.dumps(
                {
                    "site": {"name": "월평동 202호"},
                    "estimate": {
                        "date": "2026-12-06",
                        "items": [{"품명": "도배", "수량": 1, "단가": 200000, "금액": 200000}],
                        "합계": 200000,
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        estimate = estimate_parser.parse_estimate(nested)
        self.assertEqual(estimate.site_name, "월평동 202호")
        self.assertEqual(estimate.date, "2026-12-06")
        self.assertEqual(estimate.items[0].name, "도배")
        self.assertEqual(estimate.total, 200000)

        flat = self.root / "flat.json"
        flat.write_text(
            json.dumps(
                [{"name": "줄눈", "qty": 2, "unit_price": 30000}],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        estimate = estimate_parser.parse_estimate(flat)
        self.assertEqual(len(estimate.items), 1)
        self.assertEqual(estimate.items[0].amount, None)
        self.assertEqual(estimate.items_total, None)

    def test_bad_json_raises(self):
        path = self.root / "bad.json"
        path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(estimate_parser.EstimateError):
            estimate_parser.parse_estimate(path)


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-est3-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "loop_runs.db"
        self.source = self.root / "견적서.xlsx"
        self.source.write_bytes(make_xlsx(estimate_rows()))
        self.conn = db.connect(self.db_path)
        self.addCleanup(self.conn.close)

    def test_dry_run_writes_nothing(self):
        estimate = estimate_parser.parse_estimate(self.source)
        result = estimate_parser.run_import(self.conn, estimate, dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertTrue(result["site"]["created"])
        self.assertEqual(db.counts(self.conn)["sites"], 0)
        self.assertEqual(db.counts(self.conn)["cases"], 0)
        run = db.get_run(self.conn, result["run_id"])
        self.assertEqual(run["kind"], "estimate")
        self.assertEqual(run["detail"]["dry_run"], True)

    def test_import_creates_then_updates(self):
        estimate = estimate_parser.parse_estimate(self.source)
        first = estimate_parser.run_import(self.conn, estimate)
        self.assertTrue(first["site"]["created"])
        self.assertTrue(first["case"]["created"])
        site = db.get_site(self.conn, first["site_key"])
        self.assertEqual(site["name"], "둔산동 101동 욕실")
        self.assertEqual(site["data"], {"source": "견적서.xlsx"})
        case = db.list_cases(self.conn)[0]
        self.assertEqual(case["work_date"], "2026-12-05")
        self.assertEqual(case["work_type"], "욕실 방수")
        self.assertIn("내역 3건", case["notes"])
        self.assertEqual(case["data"]["total"], 660000)
        self.assertEqual(len(case["data"]["items"]), 3)

        second = estimate_parser.run_import(self.conn, estimate)
        self.assertFalse(second["site"]["created"])
        self.assertFalse(second["case"]["created"])
        self.assertEqual(db.counts(self.conn)["sites"], 1)
        self.assertEqual(db.counts(self.conn)["cases"], 1)
        run = db.get_run(self.conn, second["run_id"])
        self.assertEqual(run["detail"]["case_created"], False)

    def test_import_requires_site_name(self):
        estimate = estimate_parser.parse_estimate(self.source)
        estimate.site_name = None
        with self.assertRaises(estimate_parser.EstimateError):
            estimate_parser.import_estimate(self.conn, estimate)

    def test_site_and_case_keys_can_be_given(self):
        estimate = estimate_parser.parse_estimate(self.source)
        result = estimate_parser.run_import(
            self.conn, estimate, site_key="s-custom", case_key="c-custom"
        )
        self.assertEqual(result["site_key"], "s-custom")
        self.assertEqual(result["case_key"], "c-custom")
        self.assertEqual(db.get_site(self.conn, "s-custom")["name"], "둔산동 101동 욕실")

    def test_stored_notes_have_no_contact_details(self):
        estimate = estimate_parser.parse_estimate(self.source)
        estimate_parser.run_import(self.conn, estimate)
        case = db.list_cases(self.conn)[0]
        self.assertNotIn("@", case["notes"])
        self.assertNotRegex(case["notes"], r"01[016789]")


class EstimateCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-estcli-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "loop_runs.db"
        self.source = self.root / "견적서.xlsx"
        self.source.write_bytes(make_xlsx(estimate_rows()))

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def test_cli_dry_run_prints_summary(self):
        result = self.cli(str(self.source), "--dry-run", "--db", str(self.db_path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("둔산동 101동 욕실", result.stdout)
        self.assertIn("660,000원", result.stdout)
        self.assertIn("미리보기", result.stdout)
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(db.counts(conn)["sites"], 0)
        finally:
            conn.close()

    def test_cli_json_and_real_import(self):
        result = self.cli(str(self.source), "--json", "--db", str(self.db_path))
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["estimate"]["site_name"], "둔산동 101동 욕실")
        self.assertFalse(payload["import"]["dry_run"])
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(db.counts(conn)["cases"], 1)
        finally:
            conn.close()

    def test_cli_unsupported_extension(self):
        other = self.root / "메모.docx"
        other.write_bytes(b"x")
        result = self.cli(str(other), "--db", str(self.db_path))
        self.assertEqual(result.returncode, 2)
        self.assertIn("지원하지 않는 형식", result.stderr)

    def test_cli_broken_file(self):
        broken = self.root / "깨진.xlsx"
        broken.write_bytes(b"not a zip")
        result = self.cli(str(broken), "--db", str(self.db_path))
        self.assertEqual(result.returncode, 1)
        self.assertIn("읽지 못했습니다", result.stderr)


if __name__ == "__main__":
    unittest.main()
