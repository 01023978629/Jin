"""분리한 HTTP 믹스인, 라우트 의존성과 PC 가드를 검증합니다."""

import io
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_error_log import ErrorLogTestCase, server

import http_rooms
import server_helpers


class ServerSplitTests(ErrorLogTestCase):
    def test_mixin_contract(self):
        self.assertEqual(server.MAX_BODY, 2 * 1024 * 1024)
        for name in ("_send", "_json", "_err", "_read_body", "_body"):
            self.assertIs(getattr(server.Handler, name), getattr(server_helpers.ResponseMixin, name))

        handler = server.Handler.__new__(server.Handler)
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.wfile = io.BytesIO()
        handler.command = "POST"
        handler._err(400, "invalid_body", "JSON 객체가 아닙니다")
        self.assertEqual(json.loads(handler.wfile.getvalue()), {
            "ok": False, "error": "invalid_body", "message": "JSON 객체가 아닙니다",
        })
        for name, value in (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                            ("Content-Length", str(len(handler.wfile.getvalue())))):
            handler.send_header.assert_any_call(name, value)

    def test_invalid_body(self):
        handler = server.Handler.__new__(server.Handler)
        handler.path = "/api/runtime"
        handler._err = Mock()
        handler._local_guard = Mock(return_value=None)
        handler._is_this_pc = Mock(return_value=True)
        handler.headers = {"Content-Length": "2"}
        handler.rfile = io.BytesIO(b"[]")
        handler.do_POST()
        handler._err.assert_called_once_with(400, "invalid_body", "JSON 객체가 아닙니다")

        handler._err.reset_mock()
        handler.headers["Content-Length"] = str(server.MAX_BODY + 1)
        handler.do_POST()
        self.assertTrue(handler.close_connection)
        handler._err.assert_called_once_with(400, "invalid_body", "본문이 너무 큽니다", {"Connection": "close"})

    def test_delegate_reads_current_globals(self):
        handler = SimpleNamespace()
        for route, handler_name, args, patched in (
            ("api_rooms", "_api_rooms", ("GET", "/api/rooms"), {"ROOMS": object(), "SOURCES": object()}),
            ("api_watchdog", "_api_watchdog", ("GET",), {"WATCHDOG": object(), "add_log": Mock()}),
        ):
            with self.subTest(route=route), patch.object(http_rooms, route) as delegate:
                with patch.multiple(server, **patched):
                    result = getattr(server.Handler, handler_name)(handler, *args)
                *passed, ctx = delegate.call_args.args
                self.assertEqual(passed, [handler, *args])
                self.assertIs(result, delegate.return_value)
                for name, value in patched.items():
                    self.assertIs(getattr(ctx, name.lower()), value)

    def test_routes_and_non_pc_guard(self):
        handler = server.Handler.__new__(server.Handler)
        handler._err = Mock()
        handler._local_guard = Mock(return_value=None)
        handler._is_this_pc = Mock(return_value=False)
        handler.headers = {}
        for path, route, args in (
            ("/api/rooms", "_api_rooms", ("GET", "/api/rooms")),
            ("/api/watchdog", "_api_watchdog", ("GET",)),
        ):
            with self.subTest(path=path), patch.object(handler, route) as api:
                handler.path = path
                handler._route("GET")
                api.assert_called_once_with(*args)
                api.reset_mock()
                handler._route("POST")
                api.assert_not_called()
                self.assertEqual(handler._err.call_args.args[:2], (403, "local_only"))

    def test_delegate_preserves_local_only_messages(self):
        handler = SimpleNamespace(_this_pc=False, _err=Mock())
        with patch.multiple(server, ROOMS=object(), WATCHDOG=object()):
            server.Handler._api_rooms(handler, "POST", "/api/rooms")
            handler._err.assert_called_once_with(
                403, "local_only", "작업방은 이 PC 의 로컬 화면에서만 바꿀 수 있습니다")
            handler._err.reset_mock()
            server.Handler._api_watchdog(handler, "POST")
            handler._err.assert_called_once_with(
                403, "local_only", "자동 감시 설정은 이 PC 의 Jin 화면에서만 바꿀 수 있습니다")
