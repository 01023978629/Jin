"""PC 세팅 마법사 — 로컬 설정 초안 생성·덮어쓰기 방지·미리보기."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

import setup_wizard  # noqa: E402


class WizardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-wizard-")
        self.base = Path(self.tmp.name)
        (self.base / "config").mkdir()
        for name in ("sources", "relay"):
            shutil.copy(ROOT / "config" / f"{name}.json", self.base / "config" / f"{name}.json")

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, name):
        return json.loads((self.base / "config" / f"{name}.json").read_text(encoding="utf-8"))

    def test_build_plan_non_interactive(self):
        plan = setup_wizard.build_plan(self.base, {"profile": "field_ops"})
        actions = {Path(item["path"]).name: item["action"] for item in plan["files"]}
        self.assertEqual(actions["sources.local.json"], "create")
        self.assertEqual(actions["relay.local.json"], "create")
        self.assertEqual(actions["features.local.json"], "create")
        features = next(item for item in plan["files"] if item["name"] == "features.local")["payload"]
        self.assertEqual(features["profile"], "field_ops")

    def test_apply_creates_files(self):
        plan = setup_wizard.build_plan(self.base, {"kakaobot": "C:/work/kakaobot", "field_app": "C:/work/현장.json"})
        result = setup_wizard.apply_plan(plan)
        self.assertEqual(len(result["written"]), 3)
        sources = self.read("sources.local")
        self.assertEqual(sources["kakaobot"]["path"], "C:/work/kakaobot")
        self.assertTrue(sources["kakaobot"]["enabled"])
        self.assertFalse(sources["manmool"]["enabled"])
        relay = self.read("relay.local")
        self.assertEqual(relay["workers"], ["codex1", "codex2"])
        self.assertIn("commands", relay)
        self.assertEqual(self.read("features.local")["profile"], "full")

    def test_existing_files_are_skipped(self):
        (self.base / "config" / "sources.local.json").write_text('{"kakaobot": {"path": "지킬 값"}}', encoding="utf-8")
        plan = setup_wizard.build_plan(self.base, {})
        result = setup_wizard.apply_plan(plan)
        self.assertEqual(len(result["written"]), 2)
        self.assertEqual(len(result["skipped"]), 1)
        self.assertEqual(self.read("sources.local")["kakaobot"]["path"], "지킬 값")

    def test_force_overwrites(self):
        (self.base / "config" / "sources.local.json").write_text('{"kakaobot": {"path": "옛 값"}}', encoding="utf-8")
        plan = setup_wizard.build_plan(self.base, {"kakaobot": "새 값"}, force=True)
        result = setup_wizard.apply_plan(plan)
        self.assertEqual(len(result["written"]), 3)
        self.assertEqual(self.read("sources.local")["kakaobot"]["path"], "새 값")

    def test_dry_run_writes_nothing(self):
        plan = setup_wizard.build_plan(self.base, {})
        result = setup_wizard.apply_plan(plan, dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertFalse((self.base / "config" / "sources.local.json").exists())
        self.assertTrue(all(item["action"].startswith("would-") for item in result["written"]))

    def test_bad_profile_rejected(self):
        with self.assertRaises(setup_wizard.WizardError):
            setup_wizard.build_plan(self.base, {"profile": "heavy"})

    def test_interactive_answers(self):
        answers = iter(["C:/k", "", "C:/m", "", "codex1,codex2", "minimal"])
        result = setup_wizard.interactive_answers(self.base, reader=lambda prompt: next(answers), writer=lambda text: None)
        self.assertEqual(result["kakaobot"], "C:/k")
        self.assertEqual(result["field_app"], "")
        self.assertEqual(result["workers"], "codex1,codex2")
        self.assertEqual(result["profile"], "minimal")

    def test_cli_non_interactive(self):
        result = subprocess.run(
            [sys.executable, "scripts/setup_wizard.py", "--root", str(self.base), "--non-interactive", "--json"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue((self.base / "config" / "features.local.json").is_file())

    def test_cli_bad_profile_exit_code(self):
        result = subprocess.run(
            [sys.executable, "scripts/setup_wizard.py", "--root", str(self.base), "--non-interactive",
             "--profile", "heavy"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(result.returncode, 2)

    def test_no_personal_data_in_templates(self):
        plan = setup_wizard.build_plan(self.base, {})
        text = json.dumps(plan, ensure_ascii=False)
        self.assertNotIn("010-", text)
        self.assertNotIn("@", text)


if __name__ == "__main__":
    unittest.main()
