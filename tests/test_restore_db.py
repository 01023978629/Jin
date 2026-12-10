"""DB 안전 복구 — 사전 점검·자동 스냅샷·CLI 확인 절차."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

import restore_db  # noqa: E402
from woocheol import backup, db  # noqa: E402


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-restore-")
        self.base = Path(self.tmp.name)
        self.db_path = self.base / "loop_runs.db"
        self.backups = self.base / "backups"
        conn = db.connect(self.db_path)
        try:
            db.upsert_site(conn, site_key="예시현장A", name="예시현장A")
        finally:
            conn.close()
        self.snapshot = backup.backup_database(self.db_path, self.backups, label="test")
        self.assertTrue(self.snapshot["ok"], self.snapshot)

    def tearDown(self):
        self.tmp.cleanup()

    def site_count(self):
        conn = db.connect(self.db_path)
        try:
            return len(db.list_sites(conn, limit=100))
        finally:
            conn.close()

    def test_inspect_ok(self):
        result = restore_db.inspect_backup(self.snapshot["path"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["integrity"], "ok")
        self.assertEqual(result["schema_version"], db.SCHEMA_VERSION)
        self.assertEqual(result["missing_tables"], [])

    def test_inspect_rejects_garbage(self):
        junk = self.base / "junk.db"
        junk.write_text("not a sqlite file", encoding="utf-8")
        result = restore_db.inspect_backup(junk)
        self.assertFalse(result["ok"])
        self.assertTrue(result["error"])

    def test_restore_takes_snapshot_and_recovers(self):
        conn = db.connect(self.db_path)
        try:
            db.upsert_site(conn, site_key="예시현장B", name="예시현장B")
        finally:
            conn.close()
        self.assertEqual(self.site_count(), 2)
        result = restore_db.restore(self.snapshot["path"], db_path=self.db_path, snapshot=True)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["after"]["ok"])
        safety = result.get("safety") or {}
        self.assertTrue(safety.get("path"))
        self.assertTrue(Path(safety["path"]).is_file())
        self.assertEqual(self.site_count(), 1)

    def test_restore_force_on_bad_file(self):
        junk = self.base / "junk.db"
        junk.write_text("not a sqlite file", encoding="utf-8")
        result = restore_db.restore(junk, db_path=self.db_path, force=False)
        self.assertFalse(result["ok"])
        self.assertEqual(self.site_count(), 1)  # 그대로

    def test_latest_pick(self):
        latest = restore_db.pick_latest(self.backups)
        self.assertIsNotNone(latest)
        self.assertTrue(Path(latest).is_file())

    def test_cli_check_and_confirm(self):
        code = restore_db.main(["--check", self.snapshot["path"], "--json"])
        self.assertEqual(code, 0)
        code = restore_db.main(["--db", str(self.db_path), "restore", "latest", "--out", str(self.backups)])
        self.assertEqual(code, 2)  # --yes 없음
        code = restore_db.main(
            ["--db", str(self.db_path), "restore", self.snapshot["path"], "--out", str(self.backups), "--yes", "--json"]
        )
        self.assertEqual(code, 0)

    def test_cli_list(self):
        code = restore_db.main(["--list", "--out", str(self.backups)])
        self.assertEqual(code, 0)

    def test_cli_missing_command(self):
        code = restore_db.main([])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
