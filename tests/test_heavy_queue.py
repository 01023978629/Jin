import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import heavy_queue
import doctor


class HeavyTest(unittest.TestCase):
    def setUp(self):
        self.settings = dict(heavy_queue.DEFAULTS)
        self.memory = Mock(return_value=(30, 60))
        self.gate = heavy_queue.HeavyQueue(lambda: self.settings, memory=self.memory, poll=0.01)

    def test_full_then_fifo(self):
        order = []

        def run(n, waiting):
            with self.gate.slot(report=lambda msg: waiting.set()):
                order.append(n)

        with ThreadPoolExecutor(2) as pool, self.gate.slot():
            with self.gate.slot():
                futures = []
                for i in (3, 4):
                    waiting = threading.Event()
                    futures.append(pool.submit(run, i, waiting))
                    self.assertTrue(waiting.wait(2))
                self.assertEqual(self.gate.snapshot(), dict(running=2, waiting=2, max=2))
                self.assertEqual(order, [])
            for future in futures:
                future.result(2)
            self.assertEqual(order, [3, 4])

    def test_pressure_then_recovery_including_thresholds(self):
        self.memory.side_effect = [(11, 60), (12, 91), (12, 90)]
        messages = []
        with self.gate.slot(report=messages.append):
            self.assertEqual(self.gate.snapshot()["running"], 1)
        self.assertIn("메모리 대기 · 물리 여유", messages[0])
        self.assertIn("커밋 사용", messages[1])
        self.assertEqual(messages[-1], "")

    def test_timeout(self):
        self.settings["heavyWaitMin"] = 0.001
        self.memory.return_value = (1, 98)
        with self.assertRaises(heavy_queue.WaitExpired), self.gate.slot():
            self.fail()
        self.assertEqual(self.gate.snapshot()["waiting"], 0)

    def test_cancel_waiter(self):
        self.memory.return_value = (1, 10)
        cancel = threading.Event()
        with self.assertRaises(heavy_queue.Canceled):
            with self.gate.slot(cancel.is_set, lambda msg: cancel.set()):
                self.fail()
        self.assertEqual(self.gate.snapshot()["waiting"], 0)

    def test_error_releases_slot(self):
        with self.assertRaises(ValueError), self.gate.slot():
            raise ValueError()
        self.assertEqual(self.gate.snapshot()["running"], 0)

    def test_doctor_backlog(self):
        stats = dict(running=2, waiting=2, max=2)
        self.assertEqual(doctor.check_heavy({"heavy": stats})["status"], "warn")
        stats["waiting"] = 0
        self.assertEqual(doctor.check_heavy({"heavy": stats})["status"], "ok")

    def test_valid_and_normalize_edge_cases(self):
        self.assertFalse(heavy_queue.valid("unknownKey", 10))
        self.assertFalse(heavy_queue.valid("heavyMax", True))
        self.assertFalse(heavy_queue.valid("heavyMax", 1.5))
        self.assertFalse(heavy_queue.valid("heavyMax", 0))
        self.assertFalse(heavy_queue.valid("heavyMax", 1441))
        self.assertTrue(heavy_queue.valid("heavyMax", 1))
        self.assertTrue(heavy_queue.valid("heavyMinFreePct", 0))
        self.assertTrue(heavy_queue.valid("heavyMaxCommitPct", 100))
        self.assertFalse(heavy_queue.valid("heavyMinFreePct", -1))
        self.assertFalse(heavy_queue.valid("heavyMaxCommitPct", 101))

        self.assertEqual(heavy_queue.normalize(None), heavy_queue.DEFAULTS)
        self.assertEqual(heavy_queue.normalize(["bad"]), heavy_queue.DEFAULTS)
        self.assertEqual(
            heavy_queue.normalize({"heavyMax": 4, "heavyMinFreePct": "bad", "heavyWaitMin": True}),
            dict(heavy_queue.DEFAULTS, heavyMax=4),
        )

    def test_wait_false_raises_without_reporting(self):
        self.memory.return_value = (1, 98)
        messages = []
        with self.assertRaises(heavy_queue.WaitExpired):
            with self.gate.slot(report=messages.append, wait=False):
                self.fail()
        self.assertEqual(messages, [])
        self.assertEqual(self.gate.snapshot()["waiting"], 0)

    def test_callback_exceptions_cleanup_queue(self):
        self.memory.side_effect = RuntimeError("mem fail")
        with self.assertRaises(RuntimeError):
            with self.gate.slot():
                self.fail()
        self.assertEqual(self.gate.snapshot(), dict(running=0, waiting=0, max=2))

        self.memory.side_effect = None
        self.memory.return_value = (1, 10)
        with self.assertRaises(RuntimeError):
            with self.gate.slot(report=lambda msg: (_ for _ in ()).throw(RuntimeError("report fail"))):
                self.fail()
        self.assertEqual(self.gate.snapshot(), dict(running=0, waiting=0, max=2))

        self.memory.side_effect = [(1, 10), (50, 50)]
        calls = []

        def flaky_report(msg):
            calls.append(msg)
            if msg == "":
                raise RuntimeError("clear fail")

        with self.assertRaises(RuntimeError):
            with self.gate.slot(report=flaky_report):
                self.fail()
        self.assertEqual(calls[-1], "")
        self.assertEqual(self.gate.snapshot(), dict(running=0, waiting=0, max=2))

    def test_invalid_runtime_settings_fallback(self):
        bad_gate = heavy_queue.HeavyQueue(
            lambda: {
                "heavyMax": 0,
                "heavyWaitMin": True,
                "heavyMinFreePct": 12.5,
                "heavyMaxCommitPct": "bad",
            },
            stopped=None,
            memory=Mock(return_value=(30, 60)),
            poll=0,
        )
        self.assertEqual(bad_gate.snapshot(), dict(running=0, waiting=0, max=2))
        with bad_gate.slot(canceled=None):
            self.assertEqual(bad_gate.snapshot()["running"], 1)
        self.assertEqual(bad_gate.snapshot()["running"], 0)

        float_gate = heavy_queue.HeavyQueue(lambda: {"heavyMax": 1.5}, memory=Mock(return_value=(30, 60)), poll=0)
        self.assertEqual(float_gate.snapshot()["max"], 2)
