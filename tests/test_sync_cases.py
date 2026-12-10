"""현장·사례 JSON 동기화 테스트."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db  # noqa: E402

CLI = ROOT / "scripts" / "sync_cases.py"


class SyncCasesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-sync-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "loop_runs.db"
        self.source = self.root / "현장데이터.json"

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def payload(self):
        return {
            "sites": [
                {"key": "s1", "name": "둔산동 현장", "address": "대전 서구", "status": "active"},
                {"key": "s2", "name": "월평동 현장", "status": "paused"},
            ],
            "cases": [
                {
                    "key": "c1",
                    "site_key": "s1",
                    "title": "욕실 방수",
                    "work_type": "방수",
                    "work_date": "2026-11-20",
                    "status": "draft",
                    "photos": [
                        {"file": "b.jpg", "phase": "before"},
                        {"file": "a.jpg", "phase": "after"},
                    ],
                }
            ],
        }

    def write(self, payload):
        self.source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def counts(self):
        conn = db.connect(self.db_path)
        try:
            return db.counts(conn)
        finally:
            conn.close()

    def test_import_is_upsert_and_idempotent(self):
        self.write(self.payload())
        first = self.cli("import", str(self.source), "--db", str(self.db_path))
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("현장 2건", first.stdout)
        counts = self.counts()
        self.assertEqual((counts["sites"], counts["cases"]), (2, 1))

        second = self.cli("import", str(self.source), "--db", str(self.db_path), "--json")
        self.assertEqual(second.returncode, 0, second.stderr)
        payload = json.loads(second.stdout)
        self.assertEqual(payload["created_sites"], 0)
        self.assertEqual(payload["created_cases"], 0)
        self.assertEqual(self.counts()["sites"], 2)

        conn = db.connect(self.db_path)
        try:
            case = db.list_cases(conn)[0]
            self.assertEqual(case["photo_count"], 2)
            self.assertEqual(case["site_key"], "s1")
        finally:
            conn.close()

    def test_dry_run_writes_nothing(self):
        self.write(self.payload())
        done = self.cli("import", str(self.source), "--db", str(self.db_path), "--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("미리보기", done.stdout)
        counts = self.counts()
        self.assertEqual((counts["sites"], counts["cases"], counts["open_alerts"]), (0, 0, 0))

    def test_invalid_payload_writes_nothing(self):
        payload = self.payload()
        payload["cases"][0]["site_key"] = "missing"
        payload["cases"].append({"key": "c2", "title": "제목"})
        self.write(payload)
        done = self.cli("import", str(self.source), "--db", str(self.db_path))
        self.assertEqual(done.returncode, 1)
        self.assertIn("아무것도 쓰지 않았습니다", done.stderr)
        counts = self.counts()
        self.assertEqual((counts["sites"], counts["cases"]), (0, 0))

    def test_duplicate_keys_rejected(self):
        payload = self.payload()
        payload["sites"].append({"key": "s1", "name": "중복"})
        self.write(payload)
        done = self.cli("import", str(self.source), "--db", str(self.db_path))
        self.assertEqual(done.returncode, 1)
        self.assertIn("중복", done.stderr)

    def test_export_round_trip(self):
        self.write(self.payload())
        self.assertEqual(self.cli("import", str(self.source), "--db", str(self.db_path)).returncode, 0)
        out = self.root / "export.json"
        done = self.cli("export", str(out), "--db", str(self.db_path))
        self.assertEqual(done.returncode, 0, done.stderr)
        exported = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(len(exported["sites"]), 2)
        self.assertEqual(exported["cases"][0]["title"], "욕실 방수")
        self.assertEqual(exported["cases"][0]["photo_count"], 2)

        other_db = self.root / "other.db"
        done = self.cli("import", str(out), "--db", str(other_db))
        self.assertEqual(done.returncode, 0, done.stderr)
        conn = db.connect(other_db)
        try:
            self.assertEqual(db.list_cases(conn)[0]["photo_count"], 2)
        finally:
            conn.close()

    def test_export_to_stdout_and_stats(self):
        self.write(self.payload())
        self.cli("import", str(self.source), "--db", str(self.db_path))
        done = self.cli("export", "-", "--db", str(self.db_path))
        self.assertEqual(done.returncode, 0)
        self.assertIn("둔산동 현장", done.stdout)

        stats = self.cli("stats", "--db", str(self.db_path), "--json")
        self.assertEqual(stats.returncode, 0)
        payload = json.loads(stats.stdout)
        self.assertEqual(payload["counts"]["sites"], 2)

    def test_bad_file_exits_two(self):
        done = self.cli("import", str(self.root / "nope.json"), "--db", str(self.db_path))
        self.assertEqual(done.returncode, 2)

    def test_malformed_json_exits_two(self):
        self.source.write_text("{bad", encoding="utf-8")
        done = self.cli("import", str(self.source), "--db", str(self.db_path))
        self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
