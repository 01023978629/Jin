"""verify_page.py 테스트 — 브라우저 없이 인자 처리와 실패 기록을 확인합니다."""

import importlib.util
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db  # noqa: E402

SCRIPT = ROOT / "scripts" / "verify_page.py"
SPEC = importlib.util.spec_from_file_location("verify_page", SCRIPT)
verify_page = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verify_page)


class VerifyPageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-verify-")
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "loop_runs.db"

    def test_help_exits_cleanly(self):
        done = subprocess.run(
            [sys.executable, str(SCRIPT), "--help"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(done.returncode, 0)
        self.assertIn("--url", done.stdout)

    def test_requires_a_condition(self):
        done = subprocess.run(
            [sys.executable, str(SCRIPT), "--url", "https://example.com", "--no-shot"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn("--expect", done.stderr)

    def test_missing_playwright_is_recorded(self):
        with mock.patch.object(
            verify_page, "_load_sync_playwright",
            side_effect=verify_page.MissingDependency("playwright 가 없습니다"),
        ), contextlib.redirect_stderr(io.StringIO()):
            code = verify_page.main([
                "--url", "https://example.com", "--expect", "예시",
                "--no-shot", "--db", str(self.db_path), "--json",
            ])
        self.assertEqual(code, 3)
        conn = db.connect(self.db_path)
        try:
            row = db.recent_runs(conn, limit=1)[0]
        finally:
            conn.close()
        self.assertEqual(row["kind"], "verify")
        self.assertEqual(row["status"], "failed")
        self.assertIn("playwright", row["error"])

    def test_shot_path_is_sanitized(self):
        path = verify_page.default_shot_path(Path("shots"), "https://a.b.c/페이지?x=1")
        self.assertEqual(path.parent, Path("shots"))
        self.assertTrue(path.name.endswith(".png"))
        self.assertNotIn("/", path.name)
        self.assertNotIn("?", path.name)


if __name__ == "__main__":
    unittest.main()
