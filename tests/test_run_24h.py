"""run_24h.py CLI — 일감 넣기·상태·멈춤·미리보기·복구 (실제 프로세스로 호출)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_24h.py"


class Run24hCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-cli-")
        self.db = str(Path(self.tmp.name) / "t.db")
        self.env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", WOOCHEOL_DB=self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args, expect=None):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), *args, "--db", self.db],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
            errors="replace", env=self.env, timeout=120,
        )
        if expect is not None:
            self.assertEqual(proc.returncode, expect, proc.stdout + proc.stderr)
        return proc

    def test_enqueue_and_status(self):
        proc = self.run_cli("enqueue", "--kind", "case_draft", "--title", "사례 초안", "--subject", "s1", expect=0)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["task"]["kind"], "case_draft")
        status = json.loads(self.run_cli("status", expect=0).stdout)
        self.assertEqual(status["queue"]["total"], 1)
        self.assertEqual(status["now"][:2], "20")

    def test_enqueue_rejects_unknown_kind(self):
        proc = self.run_cli("enqueue", "--kind", "nope", "--title", "x")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("알 수 없는 일 종류", proc.stderr)

    def test_seed_adds_monthly_tasks_once(self):
        first = json.loads(self.run_cli("seed", "--month", "2026-11", expect=0).stdout)
        second = json.loads(self.run_cli("seed", "--month", "2026-11", expect=0).stdout)
        self.assertEqual(len(first["added"]), 3)
        self.assertTrue(all(item["created"] for item in first["added"]))
        self.assertFalse(any(item["created"] for item in second["added"]))

    def test_dry_run_plan_exits_zero(self):
        self.run_cli("enqueue", "--kind", "dev_patch", "--title", "고치기", "--subject", "p", expect=0)
        proc = self.run_cli("run", "--cycles", "1", "--dry-run", expect=0)
        summary = json.loads(proc.stdout)
        self.assertTrue(summary["dry_run"])
        self.assertEqual(summary["tasks_done"], 1)
        self.assertEqual(summary["status"], "completed")

    def test_run_without_tasks_and_single_cycle(self):
        proc = self.run_cli("run", "--cycles", "1", "--dry-run", expect=0)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["tasks_done"], 0)

    def test_stop_and_clear_stop(self):
        stop_file = str(Path(self.tmp.name) / "relay.stop")
        proc = self.run_cli("stop", "--stop-file", stop_file, expect=0)
        self.assertTrue(Path(stop_file).is_file())
        cleared = json.loads(self.run_cli("clear-stop", "--stop-file", stop_file, expect=0).stdout)
        self.assertTrue(cleared["removed"])
        self.assertFalse(Path(stop_file).is_file())

    def test_run_stops_when_stop_file_exists(self):
        stop_file = str(Path(self.tmp.name) / "relay.stop")
        Path(stop_file).write_text("stop", encoding="utf-8")
        self.run_cli("enqueue", "--kind", "dev_patch", "--title", "고치기", "--subject", "p", expect=0)
        proc = self.run_cli("run", "--cycles", "2", "--dry-run", "--stop-file", stop_file, expect=0)
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["status"], "stopped")
        self.assertEqual(summary["tasks_done"], 0)

    def test_clear_stop_flag_before_run(self):
        stop_file = str(Path(self.tmp.name) / "relay.stop")
        Path(stop_file).write_text("stop", encoding="utf-8")
        self.run_cli("enqueue", "--kind", "dev_patch", "--title", "고치기", "--subject", "p", expect=0)
        proc = self.run_cli(
            "run", "--cycles", "1", "--dry-run", "--stop-file", stop_file, "--clear-stop", expect=0
        )
        self.assertEqual(json.loads(proc.stdout)["tasks_done"], 1)

    def test_recover_reports_counts(self):
        payload = json.loads(self.run_cli("recover", expect=0).stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["interrupted"], 0)
        self.assertIn("at", payload)

    def test_status_has_queue_fields(self):
        payload = json.loads(self.run_cli("status", expect=0).stdout)
        self.assertIn("queue", payload)
        self.assertIn("approvals", payload)
        self.assertIn("resumable", payload)
        self.assertIsNone(payload["relay"])


if __name__ == "__main__":
    unittest.main()
