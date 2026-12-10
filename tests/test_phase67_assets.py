"""6·7차 산출물 — 파이프라인 단계·프로필·문서·대시보드 문법/참조·프라이버시."""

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
from woocheol import pipeline, profile_manager  # noqa: E402

PIPELINES = ROOT / "pipelines"
DASHBOARD = ROOT / "dashboard"
CONFIG = ROOT / "config"
DOCS = ROOT / "docs"


class PipelinePhase6Tests(unittest.TestCase):
    def test_pipeline_has_warranty_and_alerts_steps(self):
        definition = pipeline.load_pipeline(PIPELINES / "24h-autonomous-cycle.json")
        ids = [step.id for step in pipeline.topo_order(definition.steps)]
        self.assertIn("warranty_scan", ids)
        self.assertIn("alerts_collect", ids)
        self.assertLess(ids.index("warranty_scan"), ids.index("seed"))
        self.assertLess(ids.index("alerts_collect"), ids.index("daily_digest"))
        self.assertEqual(len(ids), 13)

    def test_optional_steps_are_mapped_to_features(self):
        steps = {step for feature in profile_manager.FEATURES for step in feature["steps"]}
        self.assertIn("warranty_scan", steps)
        self.assertIn("alerts_collect", steps)
        self.assertIn("invoice_reconcile", steps)
        self.assertIn("daily_digest", steps)

    def test_disabled_step_is_marked_skipped_but_others_run(self):
        import tempfile

        with tempfile.TemporaryDirectory(prefix="woocheol-skip-") as folder:
            base = Path(folder)
            config = {
                "name": "skip-check",
                "title": "건너뛰기 확인",
                "max_usage_pct": 70,
                "steps": [
                    {"id": "a", "name": "a", "type": "python", "callable": "woocheol.relay:recover_step"},
                    {"id": "b", "name": "b", "type": "python", "callable": "woocheol.relay:recover_step",
                     "needs": ["a"]},
                    {"id": "c", "name": "c", "type": "python", "callable": "woocheol.relay:recover_step",
                     "needs": ["b"]},
                ],
            }
            path = base / "pipeline.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            result = pipeline.run_pipeline(
                path, db_path=base / "loop_runs.db", workdir=base,
                disabled_steps=["b"], log=lambda message: None,
            )
            self.assertEqual(result["status"], "completed")
            statuses = {step["step_id"]: step["status"] for step in result["steps"]}
            self.assertEqual(statuses, {"a": "completed", "b": "skipped", "c": "completed"})
            skipped = next(step for step in result["steps"] if step["step_id"] == "b")
            self.assertIn("프로필", skipped["error"])

    def test_dry_run_marks_disabled(self):
        import tempfile

        with tempfile.TemporaryDirectory(prefix="woocheol-dry-") as folder:
            base = Path(folder)
            config = {
                "name": "dry-check", "title": "dry", "max_usage_pct": 70,
                "steps": [{"id": "a", "name": "a", "type": "python", "callable": "woocheol.relay:recover_step"}],
            }
            path = base / "p.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            result = pipeline.run_pipeline(path, workdir=base, dry_run=True, disabled_steps={"a"})
            self.assertEqual(result["status"], "dry-run")
            self.assertTrue(result["steps"][0]["disabled"])


class ProfileAssetTests(unittest.TestCase):
    def test_profiles_file_matches_code_defaults(self):
        data = json.loads((CONFIG / "profiles.json").read_text(encoding="utf-8"))
        profiles = data["profiles"]
        self.assertEqual(sorted(profiles), sorted(profile_manager.DEFAULT_PROFILES))
        for name, preset in profiles.items():
            self.assertEqual(sorted(preset), sorted(profile_manager.FEATURE_KEYS), name)

    def test_minimal_profile_is_light(self):
        data = json.loads((CONFIG / "profiles.json").read_text(encoding="utf-8"))
        minimal = data["profiles"]["minimal"]
        self.assertTrue(minimal["field_ops"])
        for key in ("warranty", "accounting", "marketing", "photos", "alerts"):
            self.assertFalse(minimal[key], key)

    def test_full_profile_enables_everything(self):
        data = json.loads((CONFIG / "profiles.json").read_text(encoding="utf-8"))
        self.assertTrue(all(data["profiles"]["full"].values()))


class DocPhase67Tests(unittest.TestCase):
    def test_work_order_doc_has_phase6_and_7_chapters(self):
        text = (DOCS / "클로드_코덱스_작업명령.md").read_text(encoding="utf-8").replace("\\", "/")
        for needle in (
            "## 12.", "## 13.", "warranty_tracker", "auto_publisher", "notifier",
            "profile_manager", "setup_wizard", "smoke_e2e", "data/warranty.json",
            "data/alerts.json", "data/publish_dispatch.json", "config/alerts.local.json",
            "--non-interactive", "--force", "13단계", "ready", "dispatched", "posted",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_readme_lists_phase6_7_modules(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        for needle in (
            "woocheol/warranty_tracker.py", "woocheol/auto_publisher.py", "woocheol/notifier.py",
            "woocheol/profile_manager.py", "scripts/setup_wizard.py", "scripts/smoke_e2e.py",
            "config/profiles.json", "config/warranty.json", "AS·보증", "모듈 설정",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_architecture_doc_covers_phase6_7(self):
        text = (DOCS / "아키텍처.md").read_text(encoding="utf-8")
        for needle in ("6차 확장", "warranty_tracker", "auto_publisher", "notifier",
                       "profile_manager", "13단계"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_dashboard_doc_lists_new_endpoints(self):
        text = (DOCS / "대시보드.md").read_text(encoding="utf-8")
        for needle in ("/api/warranty", "/api/warranty/scan", "/api/alerts/ack", "/api/profile",
                       "/api/publish-queue/prepare-approved", "AS·보증", "모듈 설정", "알림 벨"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)


class DashboardPhase67HtmlTests(unittest.TestCase):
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

    def test_phase67_ui_present(self):
        for label in ("bell-count", "bell-panel", "hub-list", "tab-warranty", "warranty-rows",
                      "warranty-scan", "profile-row", "feature-grid", "prepare-approved",
                      "AS·보증", "모듈 설정", "승인분 준비"):
            with self.subTest(label=label):
                self.assertIn(label, self.text)

    def test_phase67_endpoints_used(self):
        for endpoint in ("/api/warranty", "/api/warranty/scan", "/api/alerts/ack",
                         "/api/profile", "/api/publish-queue/prepare-approved"):
            with self.subTest(endpoint=endpoint):
                self.assertIn(endpoint, self.js)

    def test_js_parses_when_a_parser_is_available(self):
        try:
            import esprima  # type: ignore
        except Exception:  # pragma: no cover - 선택 도구
            self.skipTest("esprima 없음 (선택 도구)")
        esprima.parseScript(self.js.replace("?.", ".").replace("??", "||"))


class PrivacyPhase67Tests(unittest.TestCase):
    def test_new_modules_have_no_personal_literals(self):
        patterns = [
            re.compile(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"),
            re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        ]
        targets = [
            "woocheol/warranty_tracker.py",
            "woocheol/auto_publisher.py",
            "woocheol/notifier.py",
            "woocheol/profile_manager.py",
            "scripts/setup_wizard.py",
            "scripts/smoke_e2e.py",
            "config/profiles.json",
            "config/warranty.json",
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
