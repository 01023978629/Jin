"""JinKeeper decisions and Windows PowerShell dry-run output."""
import json
from datetime import datetime, timezone
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import doctor
import keeper
import server


@unittest.skipUnless(sys.platform == "win32", "Windows PowerShell only")
class PowerShellPreviewTests(unittest.TestCase):
    def test_restart_removes_only_its_own_hold(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            shutil.copy(ROOT / "scripts" / "keeper_hold.ps1", root)
            subprocess.run([
                "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-Command", r"""
                $ErrorActionPreference = 'Stop'
                $root = $PWD.Path
                . .\keeper_hold.ps1
                (New-JinHold restart first).Dispose()
                Complete-JinRestart second
                if (!(Test-Path $holdPath)) { exit 1 }
                Complete-JinRestart first
                if (Test-Path $holdPath) { exit 2 }
                (New-JinHold stop).Dispose()
                Complete-JinRestart first
                if (!(Test-Path $holdPath)) { exit 3 }
                """,
            ], cwd=root, check=True, timeout=30)

    def test_stop_waits_for_keeper_start_and_blocks_next_launch(self):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", 8781)) == 0:
                self.skipTest("Test hub already running")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "scripts"
            scripts.mkdir()
            for name in ("keeper_hold", "stop_jin"):
                shutil.copy(ROOT / "scripts" / (name + ".ps1"), scripts)
            hold = root / "data" / "keeper-hold.local.json"
            # Observe actual lock contention before allowing startup to finish.
            helper = scripts / "keeper_hold.ps1"
            helper.write_text(helper.read_text().replace(
                "catch [IO.IOException] {", "catch [IO.IOException] {\n"
                "                [IO.File]::WriteAllText((Join-Path $root 'waiting'), '1')"))

            def wait_ready(child, port):
                self.stopper = subprocess.Popen([
                    "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                    "Bypass", "-File", str(scripts / "stop_jin.ps1"), "-Port", str(port),
                ], cwd=root, stdout=subprocess.DEVNULL)
                deadline = time.monotonic() + 20
                while not (root / "waiting").exists() and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertTrue((root / "waiting").exists())
                self.assertIsNone(self.stopper.poll())
                self.assertFalse(hold.exists())
                return True

            with patch.object(keeper, "probe", return_value="empty"), \
                    patch.object(keeper, "launch") as launch, \
                    patch.object(keeper, "wait_ready", side_effect=wait_ready):
                self.assertEqual(keeper.check(root, 8781), "started")
                self.assertEqual(self.stopper.wait(timeout=45), 0)
                self.assertEqual(json.loads(hold.read_bytes())["reason"], "stop")
                self.assertEqual(keeper.check(root, 8781), "held")
                launch.assert_called_once()

    def test_empty_port_previews_emit_only_json_without_writing_hold(self):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", 8781)) == 0:
                self.skipTest("Test hub already running")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            scripts = root / "scripts"
            scripts.mkdir()
            for name in ("keeper_hold", "restart_jin", "stop_jin"):
                shutil.copy(ROOT / "scripts" / (name + ".ps1"), scripts)
            for name, code in (("restart_jin", 1), ("stop_jin", 0)):
                with self.subTest(script=name):
                    result = subprocess.run([
                        "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                        "Bypass", "-File", str(scripts / (name + ".ps1")), "-Port", "8781", "-WhatIf",
                    ], cwd=root, capture_output=True, timeout=45)
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertEqual(len(result.stdout.splitlines()), 1)
                    preview = json.loads(result.stdout)
                    self.assertEqual(preview["ok"], code == 0)
                    self.assertIsNone(preview["oldPid"])
                    self.assertFalse((root / "data" / "keeper-hold.local.json").exists())


class KeeperTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.hold = self.data / "keeper-hold.local.json"
        self.state = self.data / "keeper-state.local.json"
        patcher = patch.object(keeper.http.client, "HTTPConnection")
        self.conn = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.conn.connect.side_effect = ConnectionRefusedError()
        patcher = patch.object(keeper.subprocess, "Popen")
        self.spawn = patcher.start()
        self.addCleanup(patcher.stop)

    def check(self, dry=False):
        return keeper.check(self.root, 8781, dry)

    def healthy(self):
        self.conn.connect.side_effect = None
        self.conn.getresponse.return_value = Mock(
            status=200, read=lambda size: b'{"ok":true,"server":"jin-local-backend","port":8781}')

    def test_healthy(self):
        self.healthy()
        self.assertEqual(self.check(), "healthy")
        self.spawn.assert_not_called()
        self.conn.request.assert_called_once_with("GET", "/api/health")

    def test_start_and_reset(self):
        self.spawn.return_value.poll.return_value = None
        self.spawn.side_effect = lambda *a, **kw: self.healthy() or self.spawn.return_value
        self.assertEqual(self.check(), "started")
        args, kwargs = self.spawn.call_args
        self.assertEqual(Path(args[0][0]).name, "pythonw.exe")
        self.assertEqual(args[0][1:], ["-X", "utf8", "-B", str(self.root / "server.py"),
                                      "--host", "127.0.0.1", "--port", "8781", "--quiet"])
        self.assertEqual(kwargs["cwd"], self.root)
        self.assertFalse(self.state.exists())

    def test_listener_timeout_reset_and_foreign_response(self):
        self.conn.connect.side_effect = None
        self.conn.getresponse.side_effect = [
            TimeoutError(), ConnectionResetError(), Mock(status=302),
            Mock(status=200, read=lambda size: b"invalid"),
            Mock(status=200, read=lambda size: b'{"ok":true,"port":8781}')]
        for _ in range(5):
            self.assertEqual(self.check(), "occupied")
        self.conn.connect.side_effect = TimeoutError()
        self.assertEqual(self.check(), "occupied")
        self.spawn.assert_not_called()

    def test_startup_deadline(self):
        child = Mock()
        child.poll.return_value = None
        with patch.object(keeper.time, "monotonic", side_effect=[0, 59, 60, 60]), \
                patch.object(keeper, "probe", return_value="occupied") as probe:
            self.assertFalse(keeper.wait_ready(child, 8781))
            probe.assert_called_once_with(8781, 1)
        child.terminate.assert_not_called()
        child.kill.assert_not_called()

    def test_hold(self):
        self.hold.touch()
        self.assertEqual(self.check(), "held")
        self.assertTrue(self.hold.exists())
        self.spawn.assert_not_called()

    def write_hold(self, reason, minutes):
        at = datetime.fromtimestamp(1800000000 - minutes * 60, timezone.utc)
        stamp = at.strftime("%Y-%m-%dT%H:%M:%S.1234567+00:00")
        self.hold.write_text(json.dumps(dict(reason=reason, at=stamp)), encoding="utf-8")

    def test_recent_restart_and_manual_stop(self):
        with patch.object(keeper.time, "time", return_value=1800000000):
            for reason, minutes in [("restart", 14), ("stop", 120)]:
                with self.subTest(reason=reason):
                    self.write_hold(reason, minutes)
                    self.assertEqual(self.check(), "held")
        self.spawn.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_stale_restart_starts_and_logs(self):
        self.write_hold("restart", 16)
        self.spawn.return_value.poll.return_value = None
        self.spawn.side_effect = lambda *a, **kw: self.healthy() or self.spawn.return_value
        with patch.object(keeper.time, "time", return_value=1800000000), \
                patch.object(sys, "argv", ["keeper", "--root", str(self.root), "--port", "8781"]), \
                patch("builtins.print"):
            self.assertEqual(keeper.main(), 0)
        self.spawn.assert_called_once()
        result = json.loads((self.data / "keeper.log").read_text().split(" ", 1)[1])
        self.assertEqual(result["action"], "started")
        self.assertEqual(result["reason"], "stale-restart-hold")

    def test_broken_or_locked_hold(self):
        for content in ['{"reason":', '{"reason":"restart","at":"bad"}', 'null']:
            self.hold.write_text(content, encoding="utf-8")
            self.assertEqual(self.check(), "held")
        with patch.object(Path, "read_text", side_effect=PermissionError):
            self.assertEqual(self.check(), "held")
        self.spawn.assert_not_called()

    def test_stop_during_reservation_blocks_launch(self):
        self.write_hold("restart", 16)
        with patch.object(keeper.time, "time", return_value=1800000000), \
                patch.object(Path, "replace", side_effect=lambda _: self.write_hold("stop", 0)):
            self.assertEqual(self.check(), "held")
        self.spawn.assert_not_called()

    def test_health_never_clears_manual_stop(self):
        self.write_hold("stop", 1)
        self.healthy()
        self.assertEqual(self.check(True), "healthy")
        self.assertTrue(self.hold.exists())
        self.assertEqual(self.check(), "healthy")
        self.assertTrue(self.hold.exists())

    def test_direct_start_clears_only_previous_stop(self):
        self.write_hold("stop", 2)
        previous = keeper.stop_snapshot(self.data)
        self.write_hold("stop", 1)
        keeper.clear_previous_stop(self.data, previous)
        self.assertTrue(self.hold.exists())
        keeper.clear_previous_stop(self.data, keeper.stop_snapshot(self.data))
        self.assertFalse(self.hold.exists())
        self.assertIn("cleared-stop-hold", (self.data / "keeper.log").read_text())
        self.write_hold("restart", 1)
        self.assertIsNone(keeper.stop_snapshot(self.data))

    def test_port_zero_skips_hub_lock(self):
        with patch.object(sys, "argv", ["server.py", "--port", "0"]), \
                patch.object(keeper, "hub_lock") as lock, \
                patch.object(server, "run_hub", return_value=0) as run:
            self.assertEqual(server.main(), 0)
            lock.assert_not_called()
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0].port, 0)

    def test_duplicate_exits_before_bind_and_workers(self):
        with keeper.hub_lock(self.data, 8781) as acquired, \
                patch.object(server, "DATA", self.data), patch.object(server, "say"), \
                patch.object(sys, "argv", ["server.py", "--port", "8781"]), \
                patch.object(server, "ThreadingHTTPServer") as bind, \
                patch.object(server.WORKER, "start") as worker, \
                patch.object(server.SCHEDULER, "start") as scheduler:
            self.assertTrue(acquired)
            self.assertEqual(server.main(), 0)
            bind.assert_not_called()
            worker.assert_not_called()
            scheduler.assert_not_called()
        self.assertIn("duplicate-hub", (self.data / "keeper.log").read_text())
        with keeper.hub_lock(self.data, 8781) as acquired:
            self.assertTrue(acquired)

    def test_batch_passes_absolute_server_path(self):
        self.assertIn('-B "%~dp0server.py" --port', (ROOT / "start_jin.bat").read_text())

    def test_locked_keeper_skips_probe_and_launch(self):
        with keeper.file_lock(self.data / "keeper.lock") as acquired:
            self.assertTrue(acquired)
            self.assertEqual(self.check(), "busy")
        self.conn.connect.assert_not_called()
        self.spawn.assert_not_called()

    def test_dry_run(self):
        self.assertEqual(self.check(True), "would-start")
        self.assertFalse(list(self.data.iterdir()))
        self.spawn.assert_not_called()

    def test_rolling_hour(self):
        self.spawn.return_value.poll.return_value = 1
        with patch.object(keeper.time, "time", side_effect=[0, 600, 1200, 3599, 3600]):
            for _ in range(3):
                self.assertEqual(self.check(), "start-failed")
            self.assertEqual(self.check(), "limited")
            self.assertEqual(self.spawn.call_count, 3)
            self.assertEqual(self.check(), "start-failed")
        self.assertEqual(json.loads(self.state.read_text()), [600, 1200, 3600])

    def test_spawn_errors_count(self):
        self.spawn.side_effect = FileNotFoundError()
        for _ in range(3):
            with self.assertRaises(FileNotFoundError):
                self.check()
        self.assertEqual(self.check(), "limited")

    def test_log_tail(self):
        log = self.data / "keeper.log"
        log.write_bytes(b"old\n" * (keeper.MAX_LOG // 4))
        keeper.log_result(log, "new")
        self.assertLessEqual(log.stat().st_size, keeper.MAX_LOG)
        self.assertTrue(log.read_bytes().endswith(b" new\n"))

    def test_http_guard(self):
        for name in [self.hold.name, self.state.name, "keeper.log", "keeper.lock", "hub-8781.lock"]:
            self.assertEqual(server.static_blocked(["data", name.upper() + "."])[0], 404)


class KeeperDoctorTests(unittest.TestCase):
    def test_doctor(self):
        with patch.object(doctor, "_run") as run:
            with patch.object(sys, "platform", "linux"):
                self.assertEqual(doctor.check_keeper()["status"], "skip")
                run.assert_not_called()
            with patch.object(sys, "platform", "win32"):
                for code, status in [(1, "warn"), (0, "ok")]:
                    run.return_value = (code, "", "")
                    self.assertEqual(doctor.check_keeper()["status"], status)
                run.assert_called_with(["schtasks.exe", "/Query", "/TN", "JinKeeper"])

    @patch.object(sys, "platform", "win32")
    def test_doctor_unregistered(self):
        for out, err in [
            ("", "오류: 지정된 파일을 찾을 수 없습니다."),
            ("", "ERROR: The system cannot find the file specified."),
            ('ERROR: The specified task name "JinKeeper" does not exist in the system.', ""),
            ("", '오류: 지정된 작업 이름 "JinKeeper"이(가) 시스템에 없습니다.'),
        ]:
            with self.subTest(out=out, err=err), patch.object(doctor, "_run", return_value=(1, out, err)) as run:
                row = doctor.check_keeper()
                self.assertEqual((row["status"], row["detail"]), ("warn", "JinKeeper 등록 안 됨"))
                run.assert_called_once_with(["schtasks.exe", "/Query", "/TN", "JinKeeper"])

    @patch.object(sys, "platform", "win32")
    def test_doctor_query_failed(self):
        for code, err, reason in [
            (1, r"ERROR: Access is denied. C:\Users\private", "종료 코드 1"),
            (5, "", "종료 코드 5"),
            (124, "timeout", "시간 초과"),
            (126, "지정된 파일을 찾을 수 없습니다.", "실행 실패"),
            (127, "not found", "실행 파일 없음"),
        ]:
            with self.subTest(code=code), patch.object(doctor, "_run", return_value=(code, "", err)):
                row = doctor.check_keeper()
                self.assertEqual(row["status"], "warn")
                self.assertIn("JinKeeper 조회 실패", row["detail"])
                self.assertIn(reason, row["detail"])
                self.assertNotIn("private", str(row))
                self.assertNotIn("등록하세요", row["hint"])
