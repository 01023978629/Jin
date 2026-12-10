"""환경 진단기 — 항목·상태·fix_hint·CLI."""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, doctor  # noqa: E402

CLI = ROOT / "scripts" / "doctor.py"


class FakeDisk:
    def __init__(self, free_mb: int):
        self.free = int(free_mb) * 1024 * 1024
        self.total = self.free * 10
        self.used = self.total - self.free


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-doctor-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "config").mkdir()
        (self.root / "data").mkdir()

    def which(self, found=("git", "claude", "codex", "ffmpeg")):
        return lambda name: (f"/usr/bin/{name}" if name in found else None)

    def run_doctor(self, **kwargs):
        options = {
            "which": self.which(),
            "disk_usage": lambda path: FakeDisk(50000),
            "probe_versions": False,
        }
        options.update(kwargs)
        return doctor.run_doctor(self.root, **options)

    def statuses(self, report):
        return {item["id"]: item["status"] for item in report["items"]}

    # ------------------------------------------------------------ 항목

    def test_python_and_git_are_ok_on_this_machine(self):
        report = self.run_doctor()
        statuses = self.statuses(report)
        self.assertEqual(statuses["python"], doctor.OK)
        self.assertEqual(statuses["git"], doctor.OK)
        self.assertIn(report["status"], (doctor.OK, doctor.WARN, doctor.FAIL))

    def test_missing_git_fails_and_has_fix_hint(self):
        report = self.run_doctor(which=self.which(found=()))
        item = next(item for item in report["items"] if item["id"] == "git")
        self.assertEqual(item["status"], doctor.FAIL)
        self.assertIn("winget install", item["fix_hint"])
        self.assertFalse(report["ok"])

    def test_missing_optional_program_only_warns(self):
        report = self.run_doctor(which=self.which(found=("git",)))
        for key in ("claude", "codex", "ffmpeg"):
            with self.subTest(key=key):
                self.assertEqual(self.statuses(report)[key], doctor.WARN)
        self.assertTrue(report["ok"])

    def test_probe_reports_version_line(self):
        report = self.run_doctor(
            which=self.which(), probe=lambda argv: f"{argv[0]} 9.9.9", probe_versions=True
        )
        item = next(item for item in report["items"] if item["id"] == "claude")
        self.assertEqual(item["status"], doctor.OK)
        self.assertIn("9.9.9", item["detail"])

    def test_probe_failure_warns_for_cli(self):
        report = self.run_doctor(which=self.which(), probe=lambda argv: "", probe_versions=True)
        item = next(item for item in report["items"] if item["id"] == "codex")
        self.assertEqual(item["status"], doctor.WARN)
        self.assertIn("로그인", item["detail"])

    # ------------------------------------------------------------ 설정·경로

    def test_missing_local_config_warns_with_copy_hint(self):
        (self.root / "config" / "sensors.json").write_text("{}", encoding="utf-8")
        report = self.run_doctor()
        item = next(item for item in report["items"] if item["id"] == "config:sources.local.json")
        self.assertEqual(item["status"], doctor.WARN)
        self.assertIn("sources.local.json", item["fix_hint"])

    def test_broken_config_json_fails(self):
        (self.root / "config" / "sources.local.json").write_text("{깨진", encoding="utf-8")
        report = self.run_doctor()
        item = next(item for item in report["items"] if item["id"] == "config:sources.local.json")
        self.assertEqual(item["status"], doctor.FAIL)
        self.assertIn("json.tool", item["fix_hint"])
        self.assertFalse(report["ok"])

    def test_valid_config_is_ok(self):
        (self.root / "config" / "site_aliases.local.json").write_text("{}", encoding="utf-8")
        report = self.run_doctor()
        item = next(item for item in report["items"] if item["id"] == "config:site_aliases.local.json")
        self.assertEqual(item["status"], doctor.OK)

    def test_enabled_source_path_missing_fails(self):
        folder = self.root / "카톡봇"
        (self.root / "config" / "sources.local.json").write_text(
            json.dumps({"kakaobot": {"path": str(folder), "enabled": True}}, ensure_ascii=False),
            encoding="utf-8",
        )
        report = self.run_doctor()
        item = next(item for item in report["items"] if item["id"] == "source:kakaobot")
        self.assertEqual(item["status"], doctor.FAIL)
        self.assertIn("sources.local.json", item["fix_hint"])

    def test_source_path_present_is_ok(self):
        folder = self.root / "카톡봇"
        folder.mkdir()
        (self.root / "config" / "sources.local.json").write_text(
            json.dumps({"kakaobot": {"path": "카톡봇", "enabled": True}}, ensure_ascii=False),
            encoding="utf-8",
        )
        report = self.run_doctor()
        item = next(item for item in report["items"] if item["id"] == "source:kakaobot")
        self.assertEqual(item["status"], doctor.OK)

    def test_unset_source_warns_with_short_hint(self):
        report = self.run_doctor()
        item = next(item for item in report["items"] if item["id"] == "source:field_app")
        self.assertEqual(item["status"], doctor.WARN)
        self.assertIn("field_app.path", item["fix_hint"])

    # ------------------------------------------------------------ DB·디스크·백업

    def test_missing_db_warns(self):
        report = self.run_doctor(db_path=self.root / "data" / "loop_runs.db")
        item = next(item for item in report["items"] if item["id"] == "db")
        self.assertEqual(item["status"], doctor.WARN)

    def test_current_schema_is_ok(self):
        path = self.root / "data" / "loop_runs.db"
        conn = db.connect(path)
        conn.close()
        report = self.run_doctor(db_path=path)
        item = next(item for item in report["items"] if item["id"] == "db")
        self.assertEqual(item["status"], doctor.OK)
        self.assertIn(f"v{db.SCHEMA_VERSION}", item["detail"])

    def test_old_schema_warns_about_auto_migration(self):
        path = self.root / "data" / "loop_runs.db"
        conn = db.connect(path)
        conn.execute("UPDATE meta SET value = '3' WHERE key = 'schema_version'")
        conn.commit()
        conn.close()
        report = self.run_doctor(db_path=path)
        item = next(item for item in report["items"] if item["id"] == "db")
        self.assertEqual(item["status"], doctor.WARN)
        self.assertIn("자동", item["detail"])

    def test_unknown_schema_fails(self):
        path = self.root / "data" / "loop_runs.db"
        conn = db.connect(path)
        conn.execute("UPDATE meta SET value = '99' WHERE key = 'schema_version'")
        conn.commit()
        conn.close()
        report = self.run_doctor(db_path=path)
        item = next(item for item in report["items"] if item["id"] == "db")
        self.assertEqual(item["status"], doctor.FAIL)
        self.assertFalse(report["ok"])

    def test_low_disk_fails(self):
        report = self.run_doctor(disk_usage=lambda path: FakeDisk(50))
        item = next(item for item in report["items"] if item["id"] == "disk")
        self.assertEqual(item["status"], doctor.FAIL)

    def test_narrow_disk_warns(self):
        report = self.run_doctor(disk_usage=lambda path: FakeDisk(500))
        item = next(item for item in report["items"] if item["id"] == "disk")
        self.assertEqual(item["status"], doctor.WARN)

    def test_no_backup_warns(self):
        report = self.run_doctor()
        item = next(item for item in report["items"] if item["id"] == "backup")
        self.assertEqual(item["status"], doctor.WARN)

    def test_fresh_backup_is_ok_and_old_backup_warns(self):
        folder = self.root / "data" / "backups"
        folder.mkdir(parents=True)
        target = folder / "loop_runs-20261211.db"
        target.write_bytes(b"backup")
        report = self.run_doctor()
        item = next(item for item in report["items"] if item["id"] == "backup")
        self.assertEqual(item["status"], doctor.OK)

        old = datetime.now().astimezone() - timedelta(days=30)
        old_stamp = old.timestamp()
        import os

        os.utime(target, (old_stamp, old_stamp))
        report = self.run_doctor()
        item = next(item for item in report["items"] if item["id"] == "backup")
        self.assertEqual(item["status"], doctor.WARN)
        self.assertIn("30일", item["detail"])

    # ------------------------------------------------------------ 모양

    def test_report_shape_and_fix_hints(self):
        report = self.run_doctor()
        for key in ("ok", "status", "label", "counts", "items", "fix_hints", "root", "db", "at", "notes"):
            self.assertIn(key, report)
        self.assertEqual(
            sum(report["counts"].values()), len(report["items"])
        )
        for item in report["items"]:
            self.assertIn(item["status"], (doctor.OK, doctor.WARN, doctor.FAIL))
            self.assertTrue(item["label"])
        for hint in report["fix_hints"]:
            self.assertNotEqual(hint["command"], "")

    def test_skip_option_removes_items(self):
        report = self.run_doctor(
            config={"skip": ["ffmpeg", "playwright", "backup", "disk", "sources", "config"]}
        )
        ids = {item["id"] for item in report["items"]}
        self.assertNotIn("ffmpeg", ids)
        self.assertNotIn("backup", ids)
        self.assertIn("python", ids)

    def test_format_lines_marks_problems(self):
        report = self.run_doctor(which=self.which(found=()))
        lines = doctor.format_lines(report, only_problems=True)
        self.assertTrue(any("✘" in line for line in lines))
        self.assertFalse(any("✔" in line for line in lines))

    # ------------------------------------------------------------ CLI

    def test_cli_json_prints_report(self):
        result = subprocess.run(
            [sys.executable, str(CLI), "--root", str(self.root), "--json", "--no-probe", "--no-record"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        payload = json.loads(result.stdout)
        self.assertIn("items", payload)
        self.assertIn("counts", payload)
        self.assertEqual(result.returncode, 0 if payload["ok"] else 1)

    def test_cli_fix_hints_lists_commands(self):
        result = subprocess.run(
            [sys.executable, str(CLI), "--root", str(self.root), "--fix-hints", "--no-probe", "--no-record"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        self.assertIn("sources.local.json", result.stdout)
        self.assertIn("→", result.stdout)


if __name__ == "__main__":
    unittest.main()
