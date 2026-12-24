import ctypes
import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import doctor
import keepawake


class KeepAwakeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "keepawake.local.json"
        self.kernel = Mock()
        self.kernel.GlobalMemoryStatusEx.return_value = 0
        self.busy = Mock(return_value=False)
        self.log = Mock()
        self.monitor = keepawake.Monitor(self.path, self.busy, self.log, self.kernel)

    def save(self, days, start, end, enabled=True):
        self.path.write_text(json.dumps({"enabled": enabled, "windows": [
            {"days": days, "start": start, "end": end}]}), encoding="utf-8")

    def at(self, stamp):
        return keepawake.schedule(self.path, datetime.fromisoformat(stamp))

    def test_midnight_uses_start_weekday(self):
        self.save(["sun"], "23:00", "01:00")
        self.assertTrue(self.at("2026-01-04T23:00")[0])
        active, upcoming = self.at("2026-01-05T00:59")
        self.assertTrue(active)
        self.assertEqual(upcoming, {"start": "2026-01-11T23:00", "end": "2026-01-12T01:00"})
        self.assertFalse(self.at("2026-01-05T01:00")[0])
        self.assertFalse(self.at("2026-01-05T23:30")[0])

    def test_daily_and_disabled(self):
        self.save("daily", "11:00", "12:00")
        self.assertTrue(self.at("2026-01-05T11:00")[0])
        self.assertFalse(self.at("2026-01-05T12:00")[0])
        self.save("daily", "11:00", "12:00", False)
        self.assertEqual(self.at("2026-01-05T11:00"), (False, None))

    def test_missing_and_invalid(self):
        self.assertEqual(self.at("2026-01-05T11:00"), (False, None))
        for bad in ("{", "[]", '{"enabled":true,"windows":[null,{}]}'):
            self.path.write_text(bad, encoding="utf-8")
            self.assertEqual(self.at("2026-01-05T11:00"), (False, None))
        self.save("daily", "25:00", "12:00")
        self.assertEqual(self.at("2026-01-05T11:00"), (False, None))

    def test_only_transitions_and_cached_health(self):
        m = self.monitor
        m.tick()
        self.busy.return_value = True
        m.tick()
        self.assertEqual(m.status["reason"], "일 중")
        self.busy.return_value = False
        with patch.object(keepawake, "_schedule", return_value=(True, None, None)):
            m.tick()
            self.assertEqual(m.status["reason"], "시간대")
            self.assertTrue(m.pc["keepawake"])
            self.assertEqual(self.kernel.GlobalMemoryStatusEx.call_count, 3)
        m.tick()
        m.tick()
        self.assertFalse(m.pc["keepawake"])
        self.assertEqual(self.kernel.SetThreadExecutionState.call_args_list,
                         [call(0x80000001), call(0x80000000)])
        self.assertEqual(self.log.call_count, 2)

    def test_window_limits_wait_on_both_edges(self):
        self.save("daily", "06:17", "06:18")
        with patch.object(keepawake, "datetime") as clock:
            for minute, active in ((16, False), (17, True)):
                clock.now.return_value = datetime(2026, 1, 5, 6, minute, 59, 500000)
                self.assertEqual(self.monitor.tick(), 0.5)
                self.assertEqual(self.monitor.status["on"], active)

    def test_idle_monitor_wakes_for_work(self):
        idle, active, stop = threading.Event(), threading.Event(), threading.Event()
        self.kernel.GlobalMemoryStatusEx.side_effect = lambda *_: idle.set()
        self.kernel.SetThreadExecutionState.side_effect = lambda flags: active.set() or 1
        thread = threading.Thread(target=self.monitor.run, args=(stop, Mock()), daemon=True)
        thread.start()
        try:
            self.assertTrue(idle.wait(2))
            self.busy.return_value = True
            self.monitor.wake()
            self.assertTrue(active.wait(2))
        finally:
            stop.set()
            self.monitor.wake()
            thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_work_start_signals_monitor(self):
        import server
        stop = threading.Event()
        worker = server.CommandWorker()
        with patch.multiple(server, PC=self.monitor, WORKER=worker, STOP=stop), \
             patch.object(server, "load_runtime", return_value={"settings": {}}), \
             patch.object(server, "team_roster", return_value=[]), \
             patch.object(server, "claim_next", return_value={"id": "job"}), \
             patch.object(server, "finish_item", side_effect=lambda item: stop.set()), \
             patch.object(server, "do_sync", return_value={"ok": True}), \
             patch.object(self.monitor, "wake") as wake:
            server._room_run_called("sample")
            wake.assert_called_once()
            wake.reset_mock()
            states = []
            wake.side_effect = lambda: states.append(server.pc_working())
            worker.run()
            self.assertEqual(states, [True, False])
            states.clear()
            self.assertTrue(server.briefing_sync(2)["ok"])
            self.assertEqual(states, [True, False])

    def test_stop_releases_on_same_thread(self):
        stop = threading.Event()
        self.busy.return_value = True
        calls = []

        def change(flags):
            calls.append((threading.get_ident(), flags))
            stop.set()
            return 1

        self.kernel.SetThreadExecutionState.side_effect = change
        report = Mock()
        worker = threading.Thread(target=self.monitor.run, args=(stop, report), daemon=True)
        worker.start()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        report.assert_not_called()
        self.assertEqual(calls, [(worker.ident, 0x80000001), (worker.ident, 0x80000000)])

    def test_failed_request_is_retried(self):
        self.busy.return_value = True
        self.kernel.SetThreadExecutionState.side_effect = [0, 1]
        with self.assertRaises(OSError):
            self.monitor.tick()
        self.assertFalse(self.monitor.status["on"])
        self.log.assert_not_called()
        self.monitor.tick()
        self.assertTrue(self.monitor.status["on"])
        self.log.assert_called_once()

    def test_non_windows(self):
        m = keepawake.Monitor(self.path, lambda: True, self.log, None)
        m.tick()
        self.assertFalse(m.status["on"])
        self.log.assert_not_called()

    def test_server_work_sources(self):
        import server
        with patch.object(server, "WORKER", SimpleNamespace(current="")), \
             patch.object(server, "RUNNER", SimpleNamespace(busy=None)), \
             patch.object(server, "SYNC_STATE", {"running": False}):
            self.assertFalse(server.pc_working())
            server.WORKER.current = "job"
            self.assertTrue(server.pc_working())
            server.WORKER.current = ""
            server.RUNNER.busy = {"step": 1}
            self.assertTrue(server.pc_working())
            server.RUNNER.busy = None
            server.SYNC_STATE["running"] = True
            self.assertTrue(server.pc_working())


class ResourceTest(unittest.TestCase):
    def test_memory_numbers(self):
        def fill(ptr):
            m = ctypes.cast(ptr, ctypes.POINTER(keepawake.MemoryStatus)).contents
            self.assertEqual(m.length, 64)
            m.totalPhys, m.availPhys = 8 << 30, 2 << 30
            m.totalPageFile, m.availPageFile = 20 << 30, 2 << 30
            return 1
        self.assertEqual(keepawake.memory_percent(SimpleNamespace(GlobalMemoryStatusEx=fill)), (25, 90))

    def test_memory_warning(self):
        for free, used, status in [(1500, 9000, "ok"), (1499, 8000, "warn"), (5000, 9001, "warn")]:
            memory = keepawake.MemoryStatus(totalPhys=10000, availPhys=free,
                                            totalPageFile=10000, availPageFile=10000 - used)
            with patch.object(keepawake, "memory_status", return_value=memory):
                row = doctor.check_memory()
                self.assertEqual(row["status"], status)
                self.assertEqual(bool(row["hint"]), status == "warn")

    def test_memory_capacity_uses_one_sample(self):
        memory = keepawake.MemoryStatus(totalPhys=8 << 30, availPhys=1 << 30,
                                        totalPageFile=20 << 30, availPageFile=5 << 30)
        with patch.object(keepawake, "memory_status", return_value=memory) as probe:
            row = doctor.check_memory()
        probe.assert_called_once_with()
        self.assertEqual(row["usedPct"], 87.5)
        self.assertIn("전체 8.00 GB 중 1.00 GB 여유", row["detail"])
        self.assertIn("커밋 사용 75.0%", row["detail"])

    def test_memory_unavailable(self):
        with patch.object(keepawake, "memory_status", return_value=None):
            row = doctor.check_memory()
            self.assertEqual(row["status"], "skip")
            self.assertNotIn("usedPct", row)
            self.assertEqual(keepawake.memory_percent(), (None, None))

    def test_disk_warning(self):
        for delta, status in [(0, "ok"), (-1, "warn")]:
            usage = SimpleNamespace(total=20 << 30, free=(5 << 30) + delta)
            with patch.object(doctor.shutil, "disk_usage", return_value=usage) as probe:
                row = doctor.check_disk()
                probe.assert_called_once_with(doctor.ROOT)
                self.assertEqual(row["status"], status)
                self.assertEqual(row["usedPct"], 75)
                self.assertEqual(bool(row["hint"]), status == "warn")
                self.assertNotIn(str(doctor.ROOT), str(row))

    def test_disk_without_capacity(self):
        for usage in (SimpleNamespace(total=0, free=0), SimpleNamespace(total=1, free=2)):
            with patch.object(doctor.shutil, "disk_usage", return_value=usage):
                row = doctor.check_disk()
                self.assertEqual(row["status"], "skip")
                self.assertNotIn("usedPct", row)
