"""백업·복원·정리 테스트와 자기 업그레이드(가짜 git) 테스트."""

import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import backup, db, upgrade  # noqa: E402

OLD_SHA = "a" * 40
NEW_SHA = "b" * 40


def make_db(path: Path):
    conn = db.connect(path)
    db.upsert_site(conn, site_key="s1", name="테스트 현장")
    return conn


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-backup-")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.db_path = self.dir / "data" / "loop_runs.db"
        self.db_path.parent.mkdir(parents=True)
        self.conn = make_db(self.db_path)
        self.addCleanup(self.conn.close)
        self.backup_dir = self.dir / "data" / "backups"

    def test_backup_creates_readable_copy(self):
        result = backup.backup_database(self.db_path, self.backup_dir)
        self.assertTrue(result["ok"], result.get("error"))
        target = Path(result["path"])
        self.assertTrue(target.is_file())
        self.assertEqual(result["integrity"], "ok")
        self.assertGreater(result["bytes"], 0)
        self.assertTrue(target.name.startswith("loop_runs-"))
        copy = db.connect(target)
        try:
            self.assertEqual(db.get_site(copy, "s1")["name"], "테스트 현장")
            self.assertEqual(db.schema_version(copy), db.SCHEMA_VERSION)
        finally:
            copy.close()

    def test_backup_records_row_in_db(self):
        backup.backup_database(self.db_path, self.backup_dir, label="unit")
        rows = db.list_backups(self.conn)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["kind"], "db")
        self.assertEqual(rows[0]["label"], "unit")

    def test_missing_db_reports_error(self):
        result = backup.backup_database(self.dir / "nope.db", self.backup_dir)
        self.assertFalse(result["ok"])
        self.assertIn("없습니다", result["error"])

    def test_rotation_keeps_newest(self):
        for index in range(3):
            result = backup.backup_database(self.db_path, self.backup_dir, keep=2, label=f"n{index}")
            self.assertTrue(result["ok"], result.get("error"))
            time.sleep(0.01)
        files = sorted(path.name for path in self.backup_dir.glob("loop_runs-*.db"))
        self.assertEqual(len(files), 2)
        self.assertIn("n2", files[0] + files[1])

    def test_list_backups_newest_first(self):
        first = backup.backup_database(self.db_path, self.backup_dir, label="one")
        time.sleep(0.01)
        second = backup.backup_database(self.db_path, self.backup_dir, label="two")
        listed = backup.list_backups(self.backup_dir)
        self.assertEqual(listed[0]["path"], second["path"])
        self.assertEqual(listed[1]["path"], first["path"])
        self.assertEqual(len(listed), 2)
        self.assertGreater(backup.total_bytes(self.backup_dir), 0)

    def test_restore_brings_back_previous_state(self):
        snap = backup.backup_database(self.db_path, self.backup_dir, label="snap")
        db.upsert_site(self.conn, site_key="s2", name="나중에 추가")
        self.assertIsNotNone(db.get_site(self.conn, "s2"))

        restored = backup.restore_database(snap["path"], self.db_path)
        self.assertTrue(restored["ok"], restored.get("error"))
        self.assertEqual(restored["integrity"], "ok")
        self.assertTrue(restored["safety"]["path"])
        check = db.connect(self.db_path)
        try:
            self.assertIsNone(db.get_site(check, "s2"))
            self.assertIsNotNone(db.get_site(check, "s1"))
        finally:
            check.close()

    def test_restore_missing_file(self):
        result = backup.restore_database(self.dir / "nope.db", self.db_path)
        self.assertFalse(result["ok"])

    def test_config_snapshot_copies_json(self):
        config = self.dir / "config"
        config.mkdir()
        (config / "budget.json").write_text(json.dumps({"usage_budget_daily": 10}), encoding="utf-8")
        (config / "repos.json").write_text(json.dumps({"repos": []}), encoding="utf-8")
        result = backup.config_snapshot(config, self.backup_dir, db_path=self.db_path)
        self.assertTrue(result["ok"])
        target = Path(result["path"])
        self.assertTrue((target / "budget.json").is_file())
        self.assertEqual(len(result["files"]), 2)

    def test_config_snapshot_without_folder_is_skipped(self):
        result = backup.config_snapshot(self.dir / "no-config", self.backup_dir, db_path=self.db_path)
        self.assertTrue(result["ok"])
        self.assertIn("skipped", result)

    def test_cli_backup_and_list(self):
        proc = subprocess.run(
            [
                sys.executable, str(ROOT / "scripts" / "backup_db.py"),
                "--db", str(self.db_path), "--out", str(self.backup_dir), "--json",
            ],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])

        listing = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "backup_db.py"),
             "--out", str(self.backup_dir), "--list", "--json"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertEqual(len(json.loads(listing.stdout)["backups"]), 1)

    def test_cli_restore_requires_yes(self):
        snap = backup.backup_database(self.db_path, self.backup_dir)
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "backup_db.py"),
             "--restore", snap["path"], "--db", str(self.db_path)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--yes", proc.stderr)


class FakeGit:
    """git·python 명령을 흉내 내는 러너 (실제 pull 없이 업그레이드 흐름만 확인)."""

    def __init__(self, *, pull_ok=True, vendor_code=0, test_code=0, reset_code=0, dirty=False):
        self.pull_ok = pull_ok
        self.vendor_code = vendor_code
        self.test_code = test_code
        self.reset_code = reset_code
        self.dirty = dirty
        self.pulled = False
        self.calls = []

    def __call__(self, argv, cwd=None, timeout=None):
        args = [str(part) for part in argv]
        joined = " ".join(args)
        self.calls.append(args)
        if args[:2] == ["git", "rev-parse"] and "--show-toplevel" in args:
            return upgrade.CommandResult(0, str(cwd) + "\n")
        if args[:2] == ["git", "rev-parse"] and "HEAD" in args:
            return upgrade.CommandResult(0, (NEW_SHA if self.pulled else OLD_SHA) + "\n")
        if args[:2] == ["git", "status"]:
            return upgrade.CommandResult(0, " M woocheol/db.py\n" if self.dirty else "")
        if args[:2] == ["git", "pull"]:
            if not self.pull_ok:
                return upgrade.CommandResult(1, "", "fatal: Not possible to fast-forward, aborting.")
            self.pulled = True
            return upgrade.CommandResult(0, "Updating aaa..bbb\nFast-forward\n")
        if args[:2] == ["git", "diff"]:
            return upgrade.CommandResult(0, "woocheol/db.py\nREADME.md\n")
        if args[:2] == ["git", "reset"]:
            return upgrade.CommandResult(self.reset_code, "HEAD is now at aaa\n")
        if any(str(part).endswith("verify_vendor.py") for part in args):
            return upgrade.CommandResult(self.vendor_code, "사본 일치\n" if self.vendor_code == 0 else "", "다름\n")
        if "unittest" in joined:
            return upgrade.CommandResult(self.test_code, "" if self.test_code == 0 else "", "FAILED (failures=1)")
        return upgrade.CommandResult(0, "")

    def ran(self, *needles):
        return any(all(needle in " ".join(args) for needle in needles) for args in self.calls)


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-upgrade-")
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        (self.repo / "data").mkdir(parents=True)
        (self.repo / "config").mkdir()
        (self.repo / "config" / "budget.json").write_text("{}", encoding="utf-8")
        self.db_path = self.repo / "data" / "loop_runs.db"
        self.conn = make_db(self.db_path)
        self.addCleanup(self.conn.close)
        self.backup_dir = self.repo / "data" / "backups"

    def run_upgrade(self, runner, **kwargs):
        return upgrade.upgrade(
            self.repo, db_path=self.db_path, backup_dir=self.backup_dir,
            config_dir=self.repo / "config", runner=runner, **kwargs,
        )

    def test_successful_upgrade(self):
        runner = FakeGit()
        result = self.run_upgrade(runner)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["old_sha"], OLD_SHA)
        self.assertEqual(result["new_sha"], NEW_SHA)
        self.assertEqual(result["changed_files"], ["woocheol/db.py", "README.md"])
        self.assertTrue(Path(result["backup"]["path"]).is_file())
        names = [step.name for step in result["steps"]]
        self.assertEqual(
            names,
            ["저장소 확인", "현재 커밋", "변경 사항 확인", "DB 백업", "설정 사본",
             "코드 받기", "바뀐 파일", "DB 스키마", "벤더 검사", "테스트"],
        )

    def test_pull_failure_keeps_code_and_points_to_backup(self):
        result = self.run_upgrade(FakeGit(pull_ok=False))
        self.assertFalse(result["ok"])
        self.assertIn("pull", result["error"])
        self.assertTrue(result["rollback"])
        self.assertTrue(any("reset --hard" in line for line in result["rollback"]))
        self.assertFalse(FakeGit().ran("reset"))

    def test_test_failure_without_rollback_prints_commands(self):
        runner = FakeGit(test_code=1)
        result = self.run_upgrade(runner)
        self.assertFalse(result["ok"])
        self.assertIn("테스트", result["error"])
        self.assertFalse(runner.ran("git", "reset"))
        self.assertTrue(any("backup_db.py --restore" in line for line in result["rollback"]))
        self.assertFalse(result.get("auto_rolled_back"))

    def test_auto_rollback_resets_git_and_restores_db(self):
        runner = FakeGit(vendor_code=1)

        def hooked(argv, cwd=None, timeout=None):
            outcome = runner(argv, cwd=cwd, timeout=timeout)
            if any(str(part).endswith("verify_vendor.py") for part in argv):
                # 검사 중에 DB 가 망가진 상황을 흔내 봅니다.
                conn = db.connect(self.db_path)
                conn.execute("DELETE FROM sites")
                conn.commit()
                conn.close()
            return outcome

        result = self.run_upgrade(hooked, auto_rollback=True)
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("auto_rolled_back"))
        self.assertTrue(runner.ran("git", "reset", "--hard", OLD_SHA))
        self.assertTrue(any(step.name == "DB 되돌리기" and step.status == "ok" for step in result["steps"]))
        check = db.connect(self.db_path)
        try:
            self.assertIsNotNone(db.get_site(check, "s1"))
        finally:
            check.close()

    def test_dry_run_makes_no_changes(self):
        runner = FakeGit()
        result = self.run_upgrade(runner, dry_run=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["dry_run"])
        self.assertFalse(self.backup_dir.exists() and any(self.backup_dir.glob("*.db")))
        self.assertFalse(runner.ran("git", "pull"))

    def test_not_a_git_repo(self):
        def runner(argv, cwd=None, timeout=None):
            return upgrade.CommandResult(128, "", "fatal: not a git repository")

        result = self.run_upgrade(runner)
        self.assertFalse(result["ok"])
        self.assertIn("git 저장소", result["error"])

    def test_rollback_hint_mentions_repo_and_backup(self):
        lines = upgrade._rollback_hint(self.repo, "/tmp/x.db", OLD_SHA)
        self.assertTrue(any("reset --hard " + OLD_SHA in line for line in lines))
        self.assertTrue(any("/tmp/x.db" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
