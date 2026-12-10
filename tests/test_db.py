"""SQLite 실행 기록 테스트."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db  # noqa: E402


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-db-")
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "records" / "loop_runs.db"
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)

    def test_schema_created_and_version_recorded(self):
        tables = {
            row["name"]
            for row in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        self.assertTrue({"runs", "findings", "meta"} <= tables)
        self.assertEqual(db.schema_version(self.conn), db.SCHEMA_VERSION)
        # 두 번 열어도 같은 스키마를 다시 만들 뿐입니다.
        again = db.connect(self.path)
        self.addCleanup(again.close)
        self.assertEqual(db.schema_version(again), db.SCHEMA_VERSION)

    def test_start_and_finish_round_trip(self):
        run_id = db.start_run(
            self.conn,
            kind="review",
            mode="review",
            host="claude",
            provider="codex",
            plan_path=Path("docs/계획.md"),
            plan_sha256="a" * 64,
            artifacts=Path("data/artifacts/1"),
            detail={"command": ["python", "runner.py", "review"]},
        )
        self.assertGreater(run_id, 0)
        row = db.get_run(self.conn, run_id)
        self.assertEqual(row["status"], "running")
        self.assertIsNone(row["finished_at"])
        self.assertEqual(row["detail"]["command"][0], "python")

        db.finish_run(
            self.conn,
            run_id,
            "completed",
            exit_code=0,
            verdict="APPROVED",
            detail={"cli_version": "1.2.3", "session_id": "abc"},
            duration_s=4.5,
        )
        row = db.get_run(self.conn, run_id)
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["verdict"], "APPROVED")
        self.assertEqual(row["duration_s"], 4.5)
        self.assertTrue(row["finished_at"])
        self.assertEqual(row["detail"]["cli_version"], "1.2.3")

    def test_finish_without_detail_keeps_existing_detail(self):
        run_id = db.start_run(self.conn, kind="env", mode="doctor", detail={"checks": [1, 2]})
        db.finish_run(self.conn, run_id, "completed", exit_code=0)
        self.assertEqual(db.get_run(self.conn, run_id)["detail"], {"checks": [1, 2]})

    def test_findings_are_stored_and_cascade(self):
        run_id = db.start_run(self.conn, kind="review", mode="review")
        stored = db.add_findings(
            self.conn,
            run_id,
            [
                {"id": "R1", "severity": "high", "path": "a.py", "evidence": "근거", "fix": "고침"},
                {"id": "R2", "severity": "low", "path": "b.py", "evidence": "근거", "fix": "고침"},
                "잘못된 항목은 무시",
            ],
        )
        self.assertEqual(stored, 2)
        rows = db.run_findings(self.conn, run_id)
        self.assertEqual([row["finding_id"] for row in rows], ["R1", "R2"])
        self.assertEqual(rows[0]["severity"], "high")

        self.conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
        self.conn.commit()
        self.assertEqual(db.run_findings(self.conn, run_id), [])

    def test_recent_runs_and_stats(self):
        first = db.start_run(self.conn, kind="review", mode="review")
        db.finish_run(self.conn, first, "completed", verdict="REVISE")
        second = db.start_run(self.conn, kind="verify", mode="verify")
        db.finish_run(self.conn, second, "failed", error="타임아웃")

        rows = db.recent_runs(self.conn, limit=1)
        self.assertEqual(rows[0]["id"], second)
        self.assertEqual(len(db.recent_runs(self.conn, kind="review")), 1)

        summary = db.stats(self.conn)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["by_status"]["completed"], 1)
        self.assertEqual(summary["by_verdict"]["REVISE"], 1)

    def test_close_stale_marks_forgotten_runs(self):
        run_id = db.start_run(self.conn, kind="review", mode="review")
        # 오래 전에 시작한 것처럼 되돌립니다.
        self.conn.execute("UPDATE runs SET started_epoch = started_epoch - 7200 WHERE id = ?", (run_id,))
        self.conn.commit()
        self.assertEqual(db.close_stale(self.conn, minutes=60), 1)
        row = db.get_run(self.conn, run_id)
        self.assertEqual(row["status"], "abandoned")
        self.assertTrue(row["duration_s"] >= 7000)

    def test_unknown_status_rejected(self):
        run_id = db.start_run(self.conn, kind="review", mode="review")
        with self.assertRaises(ValueError):
            db.finish_run(self.conn, run_id, "done")

    def test_schema_version_mismatch_is_reported(self):
        self.conn.execute("UPDATE meta SET value = '0' WHERE key = 'schema_version'")
        self.conn.commit()
        with self.assertRaises(db.SchemaError):
            db.ensure_schema(self.conn)

    def test_summarize_result(self):
        record = {
            "status": "completed",
            "provider": "claude",
            "artifacts": "/tmp/run",
            "cli_version": "2.0.0",
            "response": {"verdict": "APPROVED", "findings": [], "summary": "ok"},
        }
        summary = db.summarize_result(record)
        self.assertEqual(summary["status"], "completed")
        self.assertEqual(summary["verdict"], "APPROVED")
        self.assertEqual(summary["findings"], [])
        self.assertEqual(summary["detail"]["cli_version"], "2.0.0")
        failed = db.summarize_result({"status": "failed", "error": "x"})
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error"], "x")


if __name__ == "__main__":
    unittest.main()
