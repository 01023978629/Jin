"""스크립트의 대체 반환값과 실제 HTTP 상태 응답의 공용 예외 기록을 확인합니다."""

import json
import tempfile
import threading
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_error_log import ErrorLogTestCase, error_log, server

import ai_runner
import daily_briefing
import rooms
import watchdog


def broken(*args, **kwargs):
    raise RuntimeError("읽기 실패 /home/operator/private.json")


class ErrorWiringTests(ErrorLogTestCase):
    def test_script_fallbacks_and_health(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            broken_rooms = SimpleNamespace(watch_rooms=broken)
            wd = watchdog.Watchdog(data, rooms=broken_rooms, kakaobot={})
            self.assertEqual(wd.scan(), [])
            # 되풀이 로그를 생략해도 예외 건수에는 두 번 모두 포함합니다.
            self.assertEqual(wd.scan(), [])

            br = daily_briefing.Briefing(data, live=broken, rooms=broken_rooms,
                                         watchdog_obj=SimpleNamespace(status=broken))
            self.assertEqual(br._live_doc(), {})
            self.assertIsNone(br._room_items())
            self.assertIsNone(br._wd_status())
            store = rooms.RoomStore(data)
            with patch.object(rooms, "kakaobot_notify", SimpleNamespace(send=broken)):
                self.assertIsNone(store._kakao_notify({"origin": rooms.KAKAO_ORIGIN},
                                                      {"agent": rooms.PICKLE_AGENT}))
            self.assertFalse(ai_runner._call_stop(broken))
            bad = data / "bad.json"
            bad.write_text("{", encoding="utf-8")
            default = object()
            self.assertIs(ai_runner.read_json(bad, default), default)
            self.assertIs(ai_runner.read_json(data / "missing.json", default), default)

        report = error_log.swallowed_errors_summary(recent_limit=100)
        self.assertEqual(report["last24h"], 8)
        self.assertEqual([item["where"] for item in reversed(report["recent"])], [
            "watchdog.scan_rooms", "watchdog.scan_rooms", "briefing.live", "briefing.rooms",
            "briefing.watchdog_status", "rooms.notify", "ai_runner.stop_check", "ai_runner.read_json",
        ])
        for item in report["recent"][1:]:
            self.assertEqual(item["message"], "읽기 실패 (경로 가림)")
        self.assertIn("watchdog.scan_rooms 2", report["summary"])

        report["recent"] = report["recent"][:5]
        with patch.multiple(server, WATCHDOG=None, BRIEFING=None, PICKLE_DRIVE=None, QUIET=True):
            with server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                client = HTTPConnection(*httpd.server_address, timeout=5)
                try:
                    client.request("GET", "/api/health")
                    response = client.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(json.load(response)["errors"], report)
                finally:
                    client.close()
                    httpd.shutdown()
                    thread.join()
