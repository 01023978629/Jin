#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""런타임 상태 자동 백업 · 복구 (계획 12차) 경계 테스트.

1) 누락 · 깨진 JSON · 정상 JSON 이 섞여 있어도 정상만 백업하고 skipped 에 남깁니다.
2) 7일 보존 경계 — 8일 전 백업은 지우고 7일 경계 · 6일 23시간 전 · 비정규 이름 폴더는 남깁니다.
3) --restore 안전장치 — 잘못된 이름(../) 거부 · 손상된 백업이 하나라도 있으면 덮어쓰지 않고 중단 ·
   manifest.json 은 data/ 로 되돌리지 않음 · 미리 보기(dry-run)는 파일을 바꾸지 않음.
4) CLI --json · --restore · --dry-run 이 동작하고 실패는 종료 코드 1 입니다.
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import state_backup  # noqa: E402

KST = timezone(timedelta(hours=9))
NOW = datetime(2026, 12, 18, 22, 0, tzinfo=KST)


class StateBackupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="jin-backup-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.data = self.base / "data"
        self.data.mkdir()
        self.backups = self.data / "backups"

    def put_json(self, name, obj):
        (self.data / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    def put_text(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def make_backup_dir(self, name, files=None):
        d = self.backups / name
        d.mkdir(parents=True, exist_ok=True)
        for fname, text in (files or {}).items():
            (d / fname).write_text(text, encoding="utf-8")
        return d

    # ── 백업 ────────────────────────────────────────────────────────────────
    def worker(self, now, enabled=False):
        import server
        self.put_json("runtime-state.json", {"scheduler": {"enabled": enabled}})
        with patch.object(server, "RUNTIME_FILE", self.data / "runtime-state.json"), \
                patch.object(server, "STOP") as stop, patch.object(state_backup, "_now_kst", return_value=now):
            stop.is_set.side_effect = [False, True]
            server.daily_backup_worker()
            stop.wait.assert_called_once()

    def test_start_and_daily_boundary(self):
        start = NOW + timedelta(seconds=45)
        self.worker(start)
        self.assertEqual(len(state_backup.list_backups(self.backups)), 1)
        self.worker(start + timedelta(days=1, seconds=-1))
        self.assertEqual(len(state_backup.list_backups(self.backups)), 1)
        self.worker(start + timedelta(days=1))
        self.assertEqual(len(state_backup.list_backups(self.backups)), 2)

    def test_enabled_loop_owns_backup(self):
        self.worker(NOW, enabled=True)
        self.assertFalse(self.backups.exists())

    def test_worker_keeps_seven_day_boundary(self):
        for days in (8, 7, 2):
            self.make_backup_dir((NOW - timedelta(days=days)).strftime("%Y%m%d-%H%M"))
        self.worker(NOW)
        self.assertEqual([p.name for p in state_backup.list_backups(self.backups)],
                         ["20261218-2200", "20261216-2200", "20261211-2200"])

    def test_failure_logged_once_and_doctor_recovers(self):
        import doctor
        import server
        with patch.object(doctor, "DATA", self.data), patch.object(server, "add_log") as log, \
                patch.object(server, "record_swallowed_error"):
            self.worker(NOW)
            with patch.object(state_backup, "run_backup", side_effect=OSError):
                self.worker(NOW + timedelta(days=1))
            log.assert_called_once()
            self.assertEqual(doctor.check_backup()["status"], doctor.WARN)
            self.assertIn("실패", doctor.check_backup()["detail"])
            self.worker(NOW + timedelta(days=1, hours=1))
            self.assertFalse((self.backups / ".failed").exists())

    def test_backup_skips_missing_and_invalid_json(self):
        self.put_json("rooms.json", {"rooms": []})
        self.put_json("runtime-state.json", {"savedAt": "now"})
        self.put_text(self.data / "watchdog-state.json", "{bad")

        result = state_backup.run_backup(self.data, keep_days=7, now=NOW)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["name"], "20261218-2200")
        self.assertEqual(result["files"], ["rooms.json", "runtime-state.json"])
        self.assertEqual(result["skipped"], [{"file": "watchdog-state.json", "reason": "invalid_json"}])
        self.assertEqual(result["removed"], [])

        target = self.backups / "20261218-2200"
        self.assertTrue(target.is_dir())
        self.assertEqual(sorted(p.name for p in target.iterdir()), ["manifest.json", "rooms.json", "runtime-state.json"])
        manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], "jin-backup/1")
        self.assertEqual(manifest["files"], ["rooms.json", "runtime-state.json"])
        self.assertEqual(manifest["skipped"], [{"file": "watchdog-state.json", "reason": "invalid_json"}])
        self.assertIn("createdAt", manifest)
        self.assertEqual([p.name for p in self.backups.iterdir()], ["20261218-2200"])   # .tmp 남지 않음

    def test_backup_with_no_state_files_still_records_manifest(self):
        result = state_backup.run_backup(self.data, now=NOW)
        self.assertTrue(result["ok"])
        self.assertEqual(result["files"], [])
        self.assertTrue((self.backups / "20261218-2200" / "manifest.json").is_file())

    def test_same_minute_backup_replaces_previous(self):
        self.put_json("rooms.json", {"v": 1})
        state_backup.run_backup(self.data, now=NOW)
        self.put_json("rooms.json", {"v": 2})
        state_backup.run_backup(self.data, now=NOW)
        saved = json.loads((self.backups / "20261218-2200" / "rooms.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"v": 2})

    def test_backup_distinguishes_read_error_and_cleans_tmp_on_write_failure(self):
        self.put_json("rooms.json", {"v": 1})
        self.put_json("runtime-state.json", {"v": 2})
        real_reader = state_backup._read_valid_json_bytes

        def flaky_reader(path):
            if Path(path).name == "runtime-state.json":
                raise PermissionError("locked")
            return real_reader(path)

        with patch.object(state_backup, "_read_valid_json_bytes", side_effect=flaky_reader):
            result = state_backup.run_backup(self.data, now=NOW)
        self.assertEqual(result["files"], ["rooms.json"])
        self.assertEqual(result["skipped"], [{"file": "runtime-state.json", "reason": "read_error"}])

        with patch.object(state_backup.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                state_backup.run_backup(self.data, now=NOW + timedelta(minutes=1))
        self.assertFalse(any(p.name.startswith(".tmp-") for p in self.backups.iterdir()))

    # ── 7일 보존 ────────────────────────────────────────────────────────────
    def test_prune_keeps_boundary_and_nonstandard_folders(self):
        old = self.make_backup_dir("20261210-2200", {"rooms.json": "{}"})       # 8일 전 → 삭제
        edge = self.make_backup_dir("20261211-2200", {"rooms.json": "{}"})      # 정확히 7일 전 → 유지
        recent = self.make_backup_dir("20261211-2300", {"rooms.json": "{}"})    # 6일 23시간 전 → 유지
        manual = self.make_backup_dir("manual-note", {"note.txt": "keep"})       # 비정규 이름 → 유지
        bad_name = self.make_backup_dir("keep-me-too", {})

        removed = state_backup.prune_backups(self.backups, keep_days=7, now=NOW)
        self.assertEqual(removed, ["20261210-2200"])
        self.assertFalse(old.exists())
        self.assertTrue(edge.is_dir())
        self.assertTrue(recent.is_dir())
        self.assertTrue(manual.is_dir())
        self.assertTrue(bad_name.is_dir())

    def test_run_backup_prunes_old_folders(self):
        self.make_backup_dir("20261210-2200", {"rooms.json": "{}"})
        self.put_json("rooms.json", {"v": 1})
        result = state_backup.run_backup(self.data, keep_days=7, now=NOW)
        self.assertEqual(result["removed"], ["20261210-2200"])
        self.assertFalse((self.backups / "20261210-2200").exists())

    def test_prune_exact_minute_boundary_and_failed_removal(self):
        expired = self.make_backup_dir("20261211-2159", {"rooms.json": "{}"})  # 7일 1분 전 → 삭제
        exact = self.make_backup_dir("20261211-2200", {"rooms.json": "{}"})    # 정확히 7일 전 → 유지
        locked = self.make_backup_dir("20261209-2200", {"rooms.json": "{}"})
        real_rmtree = state_backup.shutil.rmtree

        def flaky_rmtree(path, *args, **kwargs):
            if Path(path).name == "20261209-2200":
                return None
            return real_rmtree(path, *args, **kwargs)

        with patch.object(state_backup.shutil, "rmtree", side_effect=flaky_rmtree):
            removed = state_backup.prune_backups(self.backups, keep_days=7, now=NOW)
        self.assertEqual(removed, ["20261211-2159"])
        self.assertFalse(expired.exists())
        self.assertTrue(exact.is_dir())
        self.assertTrue(locked.is_dir())

    # ── 복구 안전장치 ──────────────────────────────────────────────────────
    def test_restore_rejects_bad_name_and_missing_backup(self):
        self.put_json("rooms.json", {"v": "current"})
        for name, err in (("../server.py", "bad_name"), ("../../etc", "bad_name"),
                          ("20261218-2200", "not_found"), ("latest", "no_backups")):
            with self.subTest(name=name):
                result = state_backup.restore_backup(name, data_dir=self.data)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"], err, result)
        current = json.loads((self.data / "rooms.json").read_text(encoding="utf-8"))
        self.assertEqual(current, {"v": "current"})

    def test_restore_aborts_on_corrupted_backup_without_touching_current(self):
        self.put_json("rooms.json", {"v": "current"})
        self.put_json("runtime-state.json", {"v": "current"})
        self.make_backup_dir("20261218-2200", {
            "rooms.json": json.dumps({"v": "old"}),
            "runtime-state.json": "{bad",
        })

        result = state_backup.restore_backup("20261218-2200", data_dir=self.data)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "corrupted_backup")
        self.assertEqual(result["file"], "runtime-state.json")
        for fname in ("rooms.json", "runtime-state.json"):
            doc = json.loads((self.data / fname).read_text(encoding="utf-8"))
            self.assertEqual(doc, {"v": "current"}, fname)                # 하나도 덮어쓰지 않음
        self.assertEqual(list(self.data.glob("*.tmp")), [])

    def test_restore_empty_backup_is_refused(self):
        self.make_backup_dir("20261218-2200", {"manifest.json": json.dumps({"files": []})})
        result = state_backup.restore_backup("20261218-2200", data_dir=self.data)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "empty_backup")

    def test_restore_only_state_json_and_not_manifest(self):
        self.put_json("rooms.json", {"v": "current"})
        self.put_json("runtime-state.json", {"v": "current"})
        backup = self.make_backup_dir("20261218-2200", {
            "rooms.json": json.dumps({"v": "old"}),
            "runtime-state.json": json.dumps({"v": "old"}),
            "manifest.json": json.dumps({"schema": "jin-backup/1"}),
            "note.txt": "not a state file",
        })

        dry = state_backup.restore_backup("20261218-2200", data_dir=self.data, dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertTrue(dry["dryRun"])
        self.assertEqual(dry["files"], ["rooms.json", "runtime-state.json"])
        # 미리 보기는 현재 파일을 바꾸지 않습니다
        self.assertEqual(json.loads((self.data / "rooms.json").read_text(encoding="utf-8")), {"v": "current"})

        result = state_backup.restore_backup("20261218-2200", data_dir=self.data)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["from"], "20261218-2200")
        self.assertEqual(result["files"], ["rooms.json", "runtime-state.json"])
        for fname in ("rooms.json", "runtime-state.json"):
            doc = json.loads((self.data / fname).read_text(encoding="utf-8"))
            self.assertEqual(doc, {"v": "old"}, fname)
        self.assertFalse((self.data / "manifest.json").exists())          # manifest 는 되돌리지 않음
        self.assertFalse((self.data / "note.txt").exists())
        self.assertEqual(list(self.data.glob("*.tmp")), [])
        self.assertTrue(backup.is_dir())

    def test_restore_latest_picks_newest(self):
        self.put_json("rooms.json", {"v": "current"})
        self.make_backup_dir("20261217-2200", {"rooms.json": json.dumps({"v": "older"})})
        self.make_backup_dir("20261218-2200", {"rooms.json": json.dumps({"v": "newest"})})
        result = state_backup.restore_backup("latest", data_dir=self.data)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["from"], "20261218-2200")
        saved = json.loads((self.data / "rooms.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"v": "newest"})

    def test_restore_aborts_on_invalid_utf8_backup(self):
        self.put_json("rooms.json", {"v": "current"})
        d = self.make_backup_dir("20261218-2200")
        (d / "rooms.json").write_bytes(b"\xff\xfe{bad")
        result = state_backup.restore_backup("20261218-2200", data_dir=self.data)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "corrupted_backup")
        self.assertEqual(json.loads((self.data / "rooms.json").read_text(encoding="utf-8")), {"v": "current"})

    def test_restore_rolls_back_and_cleans_tmp_when_replace_fails(self):
        self.put_json("rooms.json", {"v": "current"})
        self.put_json("runtime-state.json", {"v": "current"})
        self.make_backup_dir("20261218-2200", {
            "rooms.json": json.dumps({"v": "old"}),
            "runtime-state.json": json.dumps({"v": "old"}),
        })
        real_replace = state_backup.os.replace
        calls = {"n": 0}

        def fail_second(src, dst):
            calls["n"] += 1
            if calls["n"] == 2:
                raise PermissionError("file in use")
            return real_replace(src, dst)

        out = io.StringIO()
        with patch.object(state_backup.os, "replace", side_effect=fail_second), \
                patch.object(state_backup, "DATA", self.data), contextlib.redirect_stdout(out):
            rc = state_backup.main(["--restore", "20261218-2200", "--json"])
        self.assertEqual(rc, 1)
        doc = json.loads(out.getvalue())
        self.assertFalse(doc["ok"])
        self.assertEqual(doc["error"], "replace_failed")
        self.assertEqual(doc["file"], "runtime-state.json")
        self.assertEqual(json.loads((self.data / "rooms.json").read_text(encoding="utf-8")), {"v": "current"})
        self.assertEqual(json.loads((self.data / "runtime-state.json").read_text(encoding="utf-8")), {"v": "current"})
        self.assertEqual(list(self.data.glob("*.tmp")), [])

    def test_restore_stops_before_touching_anything_when_current_file_is_unreadable(self):
        self.put_json("rooms.json", {"v": "current"})
        self.put_json("runtime-state.json", {"v": "current"})
        self.make_backup_dir("20261218-2200", {
            "rooms.json": json.dumps({"v": "old"}),
            "runtime-state.json": json.dumps({"v": "old"}),
        })
        real_read = Path.read_bytes

        def locked(path):
            if path == self.data / "runtime-state.json":
                raise PermissionError("file in use")
            return real_read(path)

        with patch.object(Path, "read_bytes", locked):
            doc = state_backup.restore_backup("20261218-2200", data_dir=self.data)
        self.assertEqual((doc["ok"], doc["error"], doc["file"]), (False, "read_failed", "runtime-state.json"))
        for name in ("rooms.json", "runtime-state.json"):
            self.assertEqual(json.loads((self.data / name).read_text(encoding="utf-8")), {"v": "current"})
        self.assertEqual(list(self.data.glob("*.tmp")), [])

    def test_restore_names_files_it_could_not_roll_back(self):
        self.put_json("rooms.json", {"v": "current"})
        self.put_json("runtime-state.json", {"v": "current"})
        self.make_backup_dir("20261218-2200", {
            "rooms.json": json.dumps({"v": "old"}),
            "runtime-state.json": json.dumps({"v": "old"}),
        })
        real_replace, real_write = state_backup.os.replace, Path.write_bytes

        def fail_second(src, dst):
            if Path(dst).name == "runtime-state.json":
                raise PermissionError("file in use")
            return real_replace(src, dst)

        def locked(path, data):
            if path == self.data / "rooms.json":
                raise PermissionError("file in use")
            return real_write(path, data)

        with patch.object(state_backup.os, "replace", side_effect=fail_second), \
                patch.object(Path, "write_bytes", locked):
            doc = state_backup.restore_backup("20261218-2200", data_dir=self.data)
        self.assertEqual((doc["error"], doc["notRolledBack"]), ("replace_failed", ["rooms.json"]))
        self.assertIn("되돌리지 못한 파일: rooms.json", doc["message"])

    # ── CLI ────────────────────────────────────────────────────────────────
    def test_cli_json_backup_and_restore_dry_run(self):
        self.put_json("rooms.json", {"v": "cli"})
        out = io.StringIO()
        with patch.object(state_backup, "DATA", self.data), contextlib.redirect_stdout(out):
            rc = state_backup.main(["--json"])
        self.assertEqual(rc, 0)
        doc = json.loads(out.getvalue())
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["files"], ["rooms.json"])

        out = io.StringIO()
        with patch.object(state_backup, "DATA", self.data), contextlib.redirect_stdout(out):
            rc = state_backup.main(["--restore", "latest", "--dry-run", "--json"])
        self.assertEqual(rc, 0)
        doc = json.loads(out.getvalue())
        self.assertTrue(doc["dryRun"])

        out = io.StringIO()
        with patch.object(state_backup, "DATA", self.data), contextlib.redirect_stdout(out):
            rc = state_backup.main(["--restore", "../server.py", "--json"])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out.getvalue())["error"], "bad_name")


if __name__ == "__main__":
    unittest.main(verbosity=2)
