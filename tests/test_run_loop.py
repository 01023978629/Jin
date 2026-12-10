"""run_loop.py 래퍼 테스트 — 가짜 러너로 CLI 계약과 SQLite 기록을 확인합니다."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db  # noqa: E402

WRAPPER = ROOT / "scripts" / "run_loop.py"
FAKE = ROOT / "tests" / "fixtures" / "fake_runner.py"


class RunLoopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-run-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "loop_runs.db"
        self.artifacts = self.root / "artifacts"
        self.plan = self.root / "PLAN.md"
        self.plan.write_text("# 계획\n복사를 확인한 뒤 원본을 지운다.\n", encoding="utf-8")

    def cli(self, *args, case="ok"):
        environment = dict(os.environ)
        environment["FAKE_CASE"] = case
        return subprocess.run(
            [sys.executable, str(WRAPPER), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
            timeout=120,
        )

    def common(self):
        return [
            "--runner", str(FAKE),
            "--db", str(self.db_path),
            "--artifacts", str(self.artifacts),
        ]

    def rows(self):
        conn = db.connect(self.db_path)
        try:
            return db.recent_runs(conn, limit=10)
        finally:
            conn.close()

    def test_review_records_completed_run(self):
        done = self.cli("review", "--host", "claude", "--plan", str(self.plan), *self.common())
        self.assertEqual(done.returncode, 0, done.stderr)
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["kind"], "review")
        self.assertEqual(row["host"], "claude")
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["verdict"], "APPROVED")
        self.assertEqual(row["plan_path"], str(self.plan.resolve()))
        self.assertEqual(
            row["plan_sha256"], hashlib.sha256(self.plan.read_bytes()).hexdigest()
        )
        self.assertEqual(row["detail"]["cli_version"], "fake-cli 1.0")
        self.assertIn("run #", done.stdout)
        self.assertIn("APPROVED", done.stdout)

    def test_unknown_options_reach_the_runner(self):
        done = self.cli("review", "--host", "codex", "--plan", str(self.plan),
                        "--rounds", "3", *self.common())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--rounds", done.stdout)
        self.assertIn("--host", done.stdout)

    def test_failed_record_is_stored_as_failed(self):
        done = self.cli("review", "--host", "claude", "--plan", str(self.plan),
                        *self.common(), case="failed")
        self.assertEqual(done.returncode, 1)
        row = self.rows()[0]
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["error"], "가짜 러너 실패")
        self.assertEqual(row["exit_code"], 1)

    def test_missing_result_file_is_reported(self):
        done = self.cli("review", "--host", "claude", "--plan", str(self.plan),
                        *self.common(), case="crash")
        self.assertEqual(done.returncode, 3)
        row = self.rows()[0]
        self.assertEqual(row["status"], "failed")
        self.assertIn("result.json", row["error"])
        self.assertIn("가짜 러너 충돌", row["error"])

    def test_revise_stores_findings(self):
        done = self.cli("review", "--host", "claude", "--plan", str(self.plan),
                        *self.common(), case="revise")
        self.assertEqual(done.returncode, 0, done.stderr)
        conn = db.connect(self.db_path)
        try:
            row = db.recent_runs(conn, limit=1)[0]
            findings = db.run_findings(conn, row["id"])
        finally:
            conn.close()
        self.assertEqual(row["verdict"], "REVISE")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["severity"], "high")

    def test_status_json_and_table(self):
        self.cli("review", "--host", "claude", "--plan", str(self.plan), *self.common())
        payload = self.cli("status", "--db", str(self.db_path), "--json")
        self.assertEqual(payload.returncode, 0, payload.stderr)
        data = json.loads(payload.stdout)
        self.assertEqual(data["stats"]["total"], 1)
        self.assertEqual(data["runs"][0]["verdict"], "APPROVED")

        table = self.cli("status", "--db", str(self.db_path), "--limit", "5")
        self.assertEqual(table.returncode, 0, table.stderr)
        self.assertIn("총 1회", table.stdout)
        self.assertIn("review", table.stdout)

    def test_status_on_empty_database(self):
        done = self.cli("status", "--db", str(self.db_path))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("아직 실행 기록이 없습니다", done.stdout)

    def test_doctor_records_environment_check(self):
        done = self.cli("doctor", "--db", str(self.db_path))
        self.assertIn(done.returncode, (0, 1), done.stderr)
        self.assertIn("환경 점검", done.stdout)
        rows = self.rows()
        self.assertEqual(rows[0]["kind"], "env")
        self.assertEqual(len(rows[0]["detail"]["checks"]), 8)

    def test_invalid_mode_exits_with_usage_error(self):
        done = self.cli("frobnicate", "--db", str(self.db_path))
        self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
