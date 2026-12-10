"""공정 단가표 · 빠른 견적 · 현장 마진."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import quote_engine as qe  # noqa: E402


class PriceTests(unittest.TestCase):
    def test_known_and_alias(self):
        water = qe.price_for("욕실 방수")
        self.assertTrue(water["known"])
        self.assertEqual(water["trade"], "방수")
        self.assertEqual(water["unit_cost"], 27000)
        pipe = qe.price_for("급수 배관 교체")
        self.assertEqual(pipe["trade"], "배관")

    def test_unknown_trade(self):
        result = qe.price_for("지붕 청소")
        self.assertFalse(result["known"])
        self.assertEqual(result["unit_cost"], 0)

    def test_load_config_local_override(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "config").mkdir()
            (base / "config" / "unit_prices.local.json").write_text(
                json.dumps({"items": {"방수": {"unit": "㎡", "material": 14000, "labor": 16000}},
                            "default_margin_pct": 25}),
                encoding="utf-8",
            )
            config, warnings = qe.load_config(base)
            self.assertEqual(config["items"]["방수"]["material"], 14000)
            self.assertEqual(config["default_margin_pct"], 25)
            self.assertEqual(warnings, [])


class CalcTests(unittest.TestCase):
    def test_totals(self):
        result = qe.calc([{"trade": "욕실 방수", "qty": 10}])
        totals = result["totals"]
        self.assertEqual(totals["cost"], 270000)
        self.assertEqual(totals["recommended"], 351000)
        self.assertEqual(totals["margin"], 81000)
        self.assertEqual(totals["margin_pct"], 23.1)
        self.assertEqual(totals["vat"], 35100)
        self.assertEqual(totals["total_with_vat"], 386100)

    def test_zero_margin_and_no_vat(self):
        result = qe.calc([{"trade": "배관", "qty": 10}], margin_pct=0, vat=False)
        self.assertEqual(result["totals"]["margin"], 0)
        self.assertEqual(result["totals"]["vat"], 0)
        self.assertEqual(result["totals"]["recommended"], result["totals"]["cost"])

    def test_custom_unit_cost_and_unknown_price_fallback(self):
        custom = qe.calc([{"trade": "방수", "qty": 2, "material": 10000, "labor": 5000}])
        self.assertEqual(custom["totals"]["cost"], 30000)
        unknown = qe.calc([{"trade": "특수공정", "qty": 1, "unit_price": 200000}])
        self.assertEqual(unknown["totals"]["cost"], 200000)
        self.assertIn("특수공정", unknown["unknown_trades"])

    def test_bad_input(self):
        with self.assertRaises(qe.QuoteError):
            qe.calc([])
        with self.assertRaises(qe.QuoteError):
            qe.calc([{"trade": "방수", "qty": 1}], margin_pct=900)

    def test_lines_have_recommended(self):
        result = qe.calc([{"trade": "방수", "qty": 3}, {"trade": "수전", "qty": 2}])
        self.assertEqual(len(result["lines"]), 2)
        self.assertTrue(all(line["recommended"] > 0 for line in result["lines"]))
        self.assertEqual(result["totals"]["items"], 2)


class DummyItem:
    def __init__(self, name, qty=None, amount=None, unit_price=None):
        self.name = name
        self.qty = qty
        self.amount = amount
        self.unit_price = unit_price


class DummyEstimate:
    def __init__(self, items):
        self.items = items


class MarginTests(unittest.TestCase):
    def test_estimate_cost(self):
        estimate = DummyEstimate([DummyItem("욕실 방수", qty=10), DummyItem("배관", amount=100000, unit_price=10000)])
        result = qe.estimate_cost(estimate)
        self.assertEqual(result["items"], 2)
        self.assertGreater(result["cost"], 0)

    def test_margin_report_with_statement_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            statements = base / "작업내역서"
            statements.mkdir()
            (statements / "작업내역서20251120_누수나라.json").write_text(
                json.dumps(
                    {
                        "site_name": "예시현장A",
                        "date": "2025-11-20",
                        "items": [{"name": "욕실 방수", "qty": 10, "unit_price": 30000, "amount": 300000}],
                        "total": 300000,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            reconcile = {
                "month": "2025-11",
                "rows": [{"site": "예시현장A", "billed": 300000, "paid": 300000, "receivable": 0,
                          "partner": "누수나라", "status": "paid"}],
            }
            report = qe.margin_report(root=base, folder=statements, reconcile=reconcile)
        self.assertEqual(report["counts"]["sites"], 1)
        site = report["sites"][0]
        self.assertEqual(site["cost_source"], "unit_prices")
        self.assertEqual(site["cost"], 270000)
        self.assertEqual(site["margin"], 30000)
        self.assertEqual(site["margin_pct"], 10.0)

    def test_margin_report_ratio_fallback(self):
        reconcile = {"month": "2025-11", "rows": [
            {"site": "예시현장B", "billed": 1000000, "paid": 0, "receivable": 1000000, "status": "unpaid"}
        ]}
        report = qe.margin_report(reconcile=reconcile)
        site = report["sites"][0]
        self.assertEqual(site["cost_source"], "ratio")
        self.assertEqual(site["cost"], 650000)
        self.assertEqual(site["margin_pct"], 35.0)
        self.assertEqual(report["totals"]["margin"], 350000)

    def test_summary_includes_prices(self):
        summary = qe.summary(reconcile={"month": "2025-11", "rows": []})
        trades = {item["trade"] for item in summary["prices"]}
        self.assertIn("방수", trades)
        self.assertIn("배관", trades)
        self.assertEqual(summary["config"]["default_margin_pct"], 30)

    def test_save_and_load(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data" / "quotes.json"
            qe.save({"ok": True, "sites": []}, path)
            self.assertEqual(qe.load_report(path)["ok"], True)
            self.assertIsNone(qe.load_report(Path(folder) / "none.json"))


if __name__ == "__main__":
    unittest.main()
