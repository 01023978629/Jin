"""공용 예외 기록의 형식과 서버와의 연결을 확인합니다."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import error_log
import server


class ErrorLogTestCase(unittest.TestCase):
    def setUp(self):
        with error_log.SWALLOWED_LOCK:
            saved = list(error_log.SWALLOWED_ERRORS)
            error_log.SWALLOWED_ERRORS.clear()

        def restore():
            with error_log.SWALLOWED_LOCK:
                error_log.SWALLOWED_ERRORS.clear()
                error_log.SWALLOWED_ERRORS.extend(saved)

        self.addCleanup(restore)


class ErrorLogTests(ErrorLogTestCase):
    def test_masks_paths_before_truncating(self):
        error_log.record_swallowed_error(
            "test.mask", ValueError("실패\n C:\\secret\\a \\\\host\\share /home/me/file " + "가" * 140))
        item, = error_log.SWALLOWED_ERRORS
        self.assertEqual(set(item), {"at", "ts", "where", "type", "message"})
        self.assertTrue(item["at"].endswith("+09:00"))
        self.assertEqual(item["type"], "ValueError")
        self.assertTrue(item["message"].startswith("실패 " + "(경로 가림) " * 3))
        self.assertEqual(len(item["message"]), 120)

    def test_keeps_latest_hundred_and_shows_latest_five(self):
        for i in range(105):
            error_log.record_swallowed_error("test.count", RuntimeError(str(i)))
        self.assertEqual(error_log.SWALLOWED_ERRORS[0]["message"], "5")
        report = error_log.swallowed_errors_summary()
        self.assertEqual(report["last24h"], 100)
        self.assertEqual([e["message"] for e in report["recent"]], ["104", "103", "102", "101", "100"])
        self.assertTrue(all("ts" not in item for item in report["recent"]))

    def test_day_boundary_top_three_and_phone_view(self):
        now = 100_000
        entries = [(now - 86401, "old"), (now - 86400, "third")]
        entries += [(now, where) for where in ["other", "third"] + ["second"] * 3 + ["first"] * 4]
        with patch.object(error_log.time, "time", side_effect=[ts for ts, _ in entries]):
            for _, where in entries:
                error_log.record_swallowed_error(where, RuntimeError(where))
        self.assertEqual(error_log.swallowed_errors_summary(now, include_recent=False), {
            "last24h": 10, "summary": "최근 24시간 예외 10건 (first 4 · second 3 · third 2)",
        })
        self.assertEqual(error_log.swallowed_errors_summary(now * 2), {
            "last24h": 0, "recent": [], "summary": "최근 24시간 삼켜진 예외 없음",
        })

    def test_server_reexports_same_objects(self):
        for name in ("SWALLOWED_ERRORS", "SWALLOWED_LOCK", "record_swallowed_error", "swallowed_errors_summary"):
            with self.subTest(name=name):
                self.assertIs(getattr(server, name), getattr(error_log, name))
