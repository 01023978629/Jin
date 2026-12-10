"""모듈 프로필 — 프리셋·개별 토글·탭 숨김·파이프라인 단계 건너뛰기."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import profile_manager as pm  # noqa: E402


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-profile-")
        self.base = Path(self.tmp.name)
        (self.base / "config").mkdir()
        shutil.copy(ROOT / "config" / "profiles.json", self.base / "config" / "profiles.json")

    def tearDown(self):
        self.tmp.cleanup()

    def local(self):
        path = self.base / "config" / "features.local.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def test_default_profile_is_full(self):
        info = pm.resolve(self.base)
        self.assertEqual(info["profile"], "full")
        self.assertEqual(info["disabled"], [])
        self.assertEqual(info["steps_disabled"], [])
        self.assertTrue(all(value for value in info["tabs"].values()))

    def test_minimal_hides_marketing_report_warranty(self):
        info = pm.resolve(self.base, profile="minimal")
        self.assertFalse(info["tabs"]["publish"])
        self.assertFalse(info["tabs"]["report"])
        self.assertFalse(info["tabs"]["warranty"])
        self.assertTrue(info["tabs"]["home"])
        self.assertTrue(info["tabs"]["approval"])
        self.assertTrue(info["tabs"]["settings"])
        self.assertIn("invoice_reconcile", info["steps_disabled"])
        self.assertIn("warranty_scan", info["steps_disabled"])
        self.assertIn("alerts_collect", info["steps_disabled"])
        self.assertNotIn("one_cycle", info["steps_disabled"])

    def test_field_ops_profile(self):
        info = pm.resolve(self.base, profile="field_ops")
        self.assertTrue(info["tabs"]["cases"])
        self.assertTrue(info["tabs"]["warranty"])
        self.assertFalse(info["tabs"]["report"])
        self.assertFalse(info["tabs"]["publish"])
        self.assertTrue(info["tabs"]["relay"])

    def test_local_override_wins_over_preset(self):
        (self.base / "config" / "features.local.json").write_text(
            json.dumps({"profile": "minimal", "features": {"marketing": True}}), encoding="utf-8"
        )
        info = pm.resolve(self.base)
        self.assertEqual(info["profile"], "minimal")
        self.assertTrue(info["tabs"]["publish"])
        self.assertEqual(info["overrides"], {"marketing": True})
        feature = next(item for item in info["features"] if item["key"] == "marketing")
        self.assertEqual(feature["source"], "override")

    def test_unknown_local_feature_warns(self):
        (self.base / "config" / "features.local.json").write_text(
            json.dumps({"profile": "full", "features": {"없는기능": True}}), encoding="utf-8"
        )
        info = pm.resolve(self.base)
        self.assertTrue(any("없는기능" in warning for warning in info["warnings"]))

    def test_unknown_profile_falls_back_with_warning(self):
        (self.base / "config" / "features.local.json").write_text(
            json.dumps({"profile": "heavy"}), encoding="utf-8"
        )
        info = pm.resolve(self.base)
        self.assertEqual(info["profile"], "full")
        self.assertTrue(info["warnings"])

    def test_steps_to_skip(self):
        info = pm.resolve(self.base, profile="minimal")
        steps = ["recover", "one_cycle", "invoice_reconcile", "warranty_scan", "summary"]
        self.assertEqual(pm.steps_to_skip(steps, info), ["invoice_reconcile", "warranty_scan"])
        self.assertTrue(pm.step_disabled("billing", info))
        self.assertFalse(pm.step_disabled("recover", info))

    def test_set_profile_writes_local_only(self):
        before = (self.base / "config" / "profiles.json").read_bytes()
        result = pm.set_profile("field_ops", self.base)
        self.assertTrue(result["ok"])
        self.assertEqual(self.local()["profile"], "field_ops")
        self.assertEqual((self.base / "config" / "profiles.json").read_bytes(), before)
        self.assertEqual(pm.resolve(self.base)["profile"], "field_ops")

    def test_set_profile_clears_overrides_by_default(self):
        pm.set_feature("marketing", False, self.base)
        pm.set_profile("full", self.base)
        self.assertEqual(self.local()["features"], {})
        pm.set_feature("marketing", False, self.base)
        pm.set_profile("marketing", self.base, keep_overrides=True)
        self.assertEqual(self.local()["features"], {"marketing": False})

    def test_set_feature_keeps_profile(self):
        pm.set_profile("field_ops", self.base)
        result = pm.set_feature("warranty", False, self.base)
        self.assertTrue(result["ok"])
        self.assertEqual(self.local()["profile"], "field_ops")
        self.assertFalse(pm.resolve(self.base)["tabs"]["warranty"])
        self.assertTrue(pm.step_disabled("warranty_scan", pm.resolve(self.base)))

    def test_bad_names_raise(self):
        with self.assertRaises(pm.ProfileError):
            pm.set_profile("없는프로필", self.base)
        with self.assertRaises(pm.ProfileError):
            pm.set_feature("없는기능", True, self.base)

    def test_apply_profile_and_features_together(self):
        result = pm.apply(self.base, profile="marketing", features={"reports": False})
        self.assertTrue(result["ok"])
        stored = self.local()
        self.assertEqual(stored["profile"], "marketing")
        self.assertEqual(stored["features"], {"reports": False})
        self.assertFalse(pm.resolve(self.base)["tabs"]["warranty"])
        self.assertTrue(pm.step_disabled("daily_digest", pm.resolve(self.base)))

    def test_reset_returns_default(self):
        pm.set_profile("minimal", self.base)
        pm.reset(self.base)
        self.assertEqual(pm.resolve(self.base)["profile"], "full")

    def test_summary_has_catalog_and_labels(self):
        summary = pm.summary(self.base)
        self.assertTrue(summary["ok"])
        self.assertEqual(len(summary["catalog"]), len(pm.FEATURES))
        self.assertEqual(summary["tab_labels"]["warranty"], "AS·보증")
        self.assertIn("minimal", summary["available_profiles"])

    def test_describe_steps(self):
        info = pm.resolve(self.base, profile="minimal")
        described = pm.describe_steps(["one_cycle", "billing"], info)
        self.assertEqual(described[0]["enabled"], True)
        self.assertEqual(described[1]["enabled"], False)

    def test_defaults_when_config_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            info = pm.resolve(folder)
            self.assertEqual(info["profile"], "full")
            self.assertEqual(info["available_profiles"], list(pm.DEFAULT_PROFILES))


if __name__ == "__main__":
    unittest.main()
