"""원클릭 E2E 스모크 — scripts/smoke_e2e.py 가 실제로 도는지."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

import smoke_e2e  # noqa: E402


class SmokeTests(unittest.TestCase):
    def test_run_smoke_passes(self):
        result = smoke_e2e.run_smoke(keep=False, verbose=False)
        self.assertTrue(result["ok"], result.get("error"))
        self.assertTrue(result["steps"])
        self.assertTrue(all(step["ok"] for step in result["steps"]), result["steps"])
        self.assertGreaterEqual(result["counts"]["sites"], 2)
        self.assertGreaterEqual(result["counts"]["warranty"], 2)
        self.assertGreaterEqual(result["counts"]["packages"], 1)
        self.assertGreaterEqual(result["counts"]["alerts"], 1)
        self.assertGreater(result["counts"]["digest_chars"], 100)
        self.assertLess(result["total_ms"], 15000)

    def test_smoke_uses_only_example_names(self):
        result = smoke_e2e.run_smoke(keep=True, verbose=False)
        try:
            self.assertTrue(result["ok"], result.get("error"))
            folder = Path(result["dir"])
            text = " ".join(
                path.read_text(encoding="utf-8", errors="ignore")
                for path in folder.rglob("*") if path.is_file() and path.suffix in (".json", ".md", ".csv", ".py", ".html")
            )
            self.assertIn("예시현장A", text)
            import re

            self.assertIsNone(re.search(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)", text))
            self.assertIsNone(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text))
        finally:
            if result.get("dir"):
                import shutil

                shutil.rmtree(result["dir"], ignore_errors=True)

    def test_cli_json(self):
        result = subprocess.run(
            [sys.executable, "scripts/smoke_e2e.py", "--json"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["steps"]), 11)


if __name__ == "__main__":
    unittest.main()
