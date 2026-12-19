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
