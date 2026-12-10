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


class ExtendedSchemaTests(unittest.TestCase):
    """v2 표 — 파이프라인 체크포인트·현장·사례·알림·사용량."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-db2-")
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "loop_runs.db"
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)

    def test_new_tables_and_version(self):
        tables = {
            row["name"]
            for row in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        self.assertTrue(
            {"runs", "findings", "meta", "pipeline_steps", "sites", "cases", "alerts", "usage",
             "watcher_state", "backups"}
            <= tables
        )
        self.assertEqual(db.schema_version(self.conn), db.SCHEMA_VERSION)

    def test_v1_database_migrates_without_losing_rows(self):
        run_id = db.start_run(self.conn, kind="review", mode="review")
        db.finish_run(self.conn, run_id, "completed", verdict="APPROVED")
        self.conn.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
        self.conn.commit()
        db.ensure_schema(self.conn)
        self.assertEqual(db.schema_version(self.conn), db.SCHEMA_VERSION)
        self.assertEqual(db.get_run(self.conn, run_id)["verdict"], "APPROVED")
        # v2·v3·v4 표도 새로 생깁니다.
        self.conn.execute("SELECT COUNT(*) FROM pipeline_steps").fetchone()
        self.conn.execute("SELECT COUNT(*) FROM watcher_state").fetchone()

    def test_v2_database_migrates_to_latest(self):
        run_id = db.start_run(self.conn, kind="pipeline", mode="pipeline")
        self.conn.execute("UPDATE meta SET value = '2' WHERE key = 'schema_version'")
        self.conn.commit()
        db.ensure_schema(self.conn)
        self.assertEqual(db.schema_version(self.conn), db.SCHEMA_VERSION)
        self.assertEqual(db.get_run(self.conn, run_id)["kind"], "pipeline")
        db.upsert_watcher_state(
            self.conn, watch_key="w", path="/tmp/a.jpg", size=3, mtime=1.5, sha256="abc"
        )
        self.assertEqual(db.watcher_rows(self.conn, "w")["/tmp/a.jpg"]["sha256"], "abc")

    def test_step_checkpoints_and_resume_set(self):
        run_id = db.start_run(self.conn, kind="pipeline", mode="pipeline")
        db.begin_step(self.conn, run_id, "build", name="구현", idx=1, kind="agent", provider="claude", attempt=1)
        db.finish_step(
            self.conn, run_id, "build", "completed", exit_code=0, output="ok",
            checkpoint={"files": ["a.py"]}, duration_s=1.5,
        )
        db.begin_step(self.conn, run_id, "review", name="검토", idx=2, kind="agent", attempt=1)
        db.finish_step(self.conn, run_id, "review", "failed", exit_code=1, error="한도", duration_s=0.5)

        rows = db.step_rows(self.conn, run_id)
        self.assertEqual([row["step_id"] for row in rows], ["build", "review"])
        self.assertEqual(rows[0]["checkpoint"], {"files": ["a.py"]})
        self.assertEqual(rows[0]["idx"], 1)
        self.assertEqual(rows[1]["status"], "failed")
        self.assertEqual(db.completed_step_ids(self.conn, run_id), {"build"})

        # 다시 시작하면 같은 행을 갱신합니다 (중복 없음).
        db.begin_step(self.conn, run_id, "review", name="검토", idx=2, kind="agent", provider="codex", attempt=2)
        db.finish_step(self.conn, run_id, "review", "completed", output="다시", duration_s=0.2)
        rows = db.step_rows(self.conn, run_id)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["attempt"], 2)
        self.assertEqual(rows[1]["provider"], "codex")
        self.assertEqual(db.completed_step_ids(self.conn, run_id), {"build", "review"})

    def test_sites_upsert_keeps_old_values(self):
        site_id = db.upsert_site(
            self.conn, site_key="s1", name="첫 이름", address="대전 서구", contact="010", status="active"
        )
        same = db.upsert_site(self.conn, site_key="s1", name="바뀐 이름", status="paused")
        self.assertEqual(site_id, same)
        site = db.get_site(self.conn, "s1")
        self.assertEqual(site["name"], "바뀐 이름")
        self.assertEqual(site["address"], "대전 서구")
        self.assertEqual(site["status"], "paused")
        self.assertEqual(len(db.list_sites(self.conn)), 1)
        self.assertEqual(len(db.list_sites(self.conn, status="paused")), 1)
        with self.assertRaises(ValueError):
            db.upsert_site(self.conn, site_key="", name="x")
        with self.assertRaises(ValueError):
            db.upsert_site(self.conn, site_key="s2", name="x", status="nope")

    def test_cases_upsert_and_filter(self):
        db.upsert_site(self.conn, site_key="s1", name="현장")
        db.upsert_case(
            self.conn, case_key="c1", title="욕실 방수", site_key="s1",
            work_type="방수", work_date="2026-11-20", status="draft", photo_count=2,
            data={"memo": "x"},
        )
        db.upsert_case(self.conn, case_key="c1", title="욕실 방수 (수정)", status="ready")
        case = db.list_cases(self.conn)[0]
        self.assertEqual(case["title"], "욕실 방수 (수정)")
        self.assertEqual(case["status"], "ready")
        self.assertEqual(case["photo_count"], 2)
        self.assertEqual(case["data"], {"memo": "x"})
        self.assertEqual(len(db.list_cases(self.conn, site_key="s1")), 1)
        self.assertEqual(len(db.list_cases(self.conn, status="draft")), 0)
        with self.assertRaises(ValueError):
            db.upsert_case(self.conn, case_key="c2", title="x", status="nope")

    def test_alerts_queue_and_ack(self):
        first = db.add_alert(
            self.conn, "quota", "한도 도달", message="70%", severity="warning", source="pipeline:x", run_id=None
        )
        db.add_alert(self.conn, "completed", "완료")
        self.assertEqual(len(db.list_alerts(self.conn)), 2)
        self.assertEqual(len(db.list_alerts(self.conn, kind="quota")), 1)
        self.assertTrue(db.ack_alert(self.conn, first))
        self.assertFalse(db.ack_alert(self.conn, first))
        open_alerts = db.list_alerts(self.conn)
        self.assertEqual([alert["title"] for alert in open_alerts], ["완료"])
        all_alerts = db.list_alerts(self.conn, status=None)
        acked = [alert for alert in all_alerts if alert["id"] == first][0]
        self.assertEqual(acked["status"], "ack")
        self.assertTrue(acked["acked_at"])
        with self.assertRaises(ValueError):
            db.add_alert(self.conn, "nope", "x")

    def test_usage_today_and_counts(self):
        db.record_usage(self.conn, provider="claude", kind="agent")
        db.record_usage(self.conn, provider="claude", kind="agent")
        db.record_usage(self.conn, provider="codex", kind="loop")
        usage = db.usage_today(self.conn, budget=10)
        self.assertEqual(usage["calls"], 3)
        self.assertEqual(usage["units"], 3)
        self.assertEqual(usage["pct"], 30.0)
        self.assertEqual(usage["by_provider"], {"claude": 2, "codex": 1})
        self.assertIsNone(db.usage_today(self.conn)["pct"])

        run_id = db.start_run(self.conn, kind="pipeline", mode="pipeline")
        db.upsert_site(self.conn, site_key="s1", name="현장")
        db.upsert_case(self.conn, case_key="c1", title="사례")
        db.add_alert(self.conn, "error", "오류")
        db.add_findings(self.conn, run_id, [{"id": "F1", "severity": "high"}])
        counts = db.counts(self.conn)
        self.assertEqual(counts["runs"], 1)
        self.assertEqual(counts["findings"], 1)
        self.assertEqual(counts["sites"], 1)
        self.assertEqual(counts["cases"], 1)
        self.assertEqual(counts["open_alerts"], 1)


if __name__ == "__main__":
    unittest.main()
