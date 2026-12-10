"""8·9·10차 산출물 — 견적·체크리스트·검색·월간·복구·문서·대시보드."""

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_phase5_assets import scan_js  # noqa: E402
from woocheol import customer_templates, monthly_report, profile_manager, quote_engine, site_checklist  # noqa: E402

CONFIG = ROOT / "config"
DOCS = ROOT / "docs"
DASHBOARD = ROOT / "dashboard"


class ConfigPhase10Tests(unittest.TestCase):
    def test_unit_prices_config(self):
        data = json.loads((CONFIG / "unit_prices.json").read_text(encoding="utf-8"))
        for trade in ("방수", "배관", "미장", "단열", "수전"):
            self.assertIn(trade, data["items"])
            self.assertGreater(data["items"][trade]["material"], 0)
            self.assertGreater(data["items"][trade]["labor"], 0)
        self.assertEqual(data["default_margin_pct"], 30)
        self.assertEqual(data["vat_pct"], 10)
        self.assertGreater(data["fallback_cost_ratio_pct"], 0)

    def test_quote_matches_config(self):
        config, _ = quote_engine.load_config(ROOT)
        result = quote_engine.calc([{"trade": "욕실 방수", "qty": 10}], config=config)
        self.assertEqual(result["totals"]["cost"], 270000)
        self.assertEqual(result["totals"]["recommended"], 351000)
        self.assertGreater(result["totals"]["vat"], 0)

    def test_business_feature_and_tab(self):
        keys = profile_manager.FEATURE_KEYS
        self.assertIn("business", keys)
        info = profile_manager.resolve(ROOT, profile="full")
        self.assertTrue(info["tabs"]["business"])
        minimal = profile_manager.resolve(ROOT, profile="minimal")
        self.assertFalse(minimal["tabs"]["business"])

    def test_checklist_definitions_cover_stages(self):
        for trade in ("방수", "배관"):
            definition = site_checklist.definitions(trade)
            stages = {shot["stage"] for shot in definition["shots"]}
            self.assertEqual(stages, {"before", "during", "after"})

    def test_template_kinds_and_no_send(self):
        kinds = {item["kind"] for item in customer_templates.kinds()}
        self.assertEqual(kinds, {"booking_confirmed", "before_work", "after_work", "warranty",
                                 "payment_request", "review_request"})
        rendered = customer_templates.render("after_work", {"site": "예시현장A"})
        self.assertFalse(rendered["auto_send"])


class DocPhase10Tests(unittest.TestCase):
    def test_work_order_doc_has_phase14(self):
        text = (DOCS / "클로드_코덱스_작업명령.md").read_text(encoding="utf-8").replace("\\", "/")
        for needle in ("## 14.", "quote_engine", "unit_prices", "customer_templates", "site_checklist",
                       "global_search", "monthly_report", "restore_db", "unit_prices.local.json",
                       "data/monthly_report", "--yes", "before-restore", "비율 추정", "11단계"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_readme_lists_phase10_modules(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        for needle in ("woocheol/quote_engine.py", "woocheol/customer_templates.py",
                       "woocheol/site_checklist.py", "woocheol/global_search.py",
                       "woocheol/monthly_report.py", "scripts/restore_db.py",
                       "config/unit_prices.json", "경영·검색", "월간 경영 리포트"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_architecture_doc_covers_phase10(self):
        text = (DOCS / "아키텍처.md").read_text(encoding="utf-8")
        for needle in ("8·9·10차 확장", "quote_engine", "site_checklist", "global_search",
                       "monthly_report", "restore_db"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_dashboard_doc_lists_phase10_endpoints(self):
        text = (DOCS / "대시보드.md").read_text(encoding="utf-8")
        for needle in ("/api/quotes", "/api/quotes/calc", "/api/checklists", "/api/search",
                       "/api/monthly-report", "/api/monthly-report/generate",
                       "/api/templates/render", "경영·검색"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)


class DashboardPhase10HtmlTests(unittest.TestCase):
    def setUp(self):
        self.text = (DASHBOARD / "index.html").read_text(encoding="utf-8")
        match = re.search(r"<script>(.*?)</script>", self.text, re.S)
        self.assertIsNotNone(match)
        self.js = match.group(1)

    def test_script_brackets_balance(self):
        self.assertEqual(scan_js(self.js), "")

    def test_every_referenced_id_exists(self):
        ids = re.findall(r'id="([^"]+)"', self.text)
        refs = set(re.findall(r'\$\("#([A-Za-z0-9_-]+)', self.js))
        self.assertEqual(sorted(ref for ref in refs if ref not in set(ids)), [])

    def test_no_duplicate_ids(self):
        ids = re.findall(r'id="([^"]+)"', self.text)
        self.assertEqual(sorted({value for value in ids if ids.count(value) > 1}), [])

    def test_business_ui_present(self):
        for label in ("tab-business", "search-q", "search-results", "quote-items", "quote-lines",
                      "margin-rows", "check-site", "check-body", "tpl-kind", "tpl-body" if False else "tpl-result",
                      "monthly-body", "monthly-generate", "경영·검색"):
            with self.subTest(label=label):
                self.assertIn(label, self.text)

    def test_business_endpoints_used(self):
        for endpoint in ("/api/search?", "/api/quotes/calc", "/api/quotes?", "/api/checklists",
                         "/api/templates/render", "/api/monthly-report"):
            with self.subTest(endpoint=endpoint):
                self.assertIn(endpoint, self.js)

    def test_js_parses_when_a_parser_is_available(self):
        try:
            import esprima  # type: ignore
        except Exception:  # pragma: no cover
            self.skipTest("esprima 없음")
        esprima.parseScript(self.js.replace("?.", ".").replace("??", "||"))


class PrivacyPhase10Tests(unittest.TestCase):
    def test_new_modules_have_no_personal_literals(self):
        patterns = [
            re.compile(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"),
            re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        ]
        targets = [
            "woocheol/quote_engine.py",
            "woocheol/customer_templates.py",
            "woocheol/site_checklist.py",
            "woocheol/global_search.py",
            "woocheol/monthly_report.py",
            "scripts/restore_db.py",
            "config/unit_prices.json",
        ]
        for name in targets:
            text = (ROOT / name).read_text(encoding="utf-8")
            for pattern in patterns:
                with self.subTest(name=name):
                    self.assertIsNone(pattern.search(text), name)

    def test_secret_tests_still_pass(self):
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "tests.test_repo.RepositoryTests.test_no_secrets_in_public_files"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])



if __name__ == "__main__":
    unittest.main()
