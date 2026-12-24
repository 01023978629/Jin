#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""작업방 · 자동 감시 HTTP 응답 계층(scripts/http_rooms.py) 방어 검사.

1) 방 데이터가 어긋나 있어도(_drive_wait) GET /api/rooms · /api/rooms/<id> 가 500 없이 응답합니다.
2) GET/HEAD/POST 가 아닌 요청 방식은 405 로 거절하고 저장소 · 감시 설정을 바꾸지 않습니다.
3) 다른 기기에서 반복 예약 방을 볼 때 본문은 가려지고, 항목 모양이 망가져도 GET 은 살아남습니다.
4) 기존 정상 동작(승인 · 설정 변경 · 이 PC 전용 403)은 그대로입니다.
"""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import http_rooms
import rooms


class _Handler:
    """_json · _err · _body 만 흉내 내는 가짜 요청 처리기."""

    def __init__(self, this_pc=True, body=None, body_error=None):
        self._this_pc = this_pc
        self.body = body if body is not None else {}
        self.body_error = body_error
        self.body_reads = 0

    def _json(self, doc, status=200):
        return status, doc

    def _err(self, status, code, message, extra=None):
        doc = {"ok": False, "error": code, "message": message}
        if extra:
            doc.update(extra)
        return status, doc

    def _body(self):
        self.body_reads += 1
        if self.body_error is not None:
            raise self.body_error
        return self.body


def _rooms_ctx(store, drive=None):
    return SimpleNamespace(
        rooms=store, drive=drive, room_error=rooms.RoomError,
        add_log=Mock(), rooms_wake=Mock(),
        with_pr_ci=lambda room: room,
        rooms_auto_view=lambda: {"enabled": False},
        rooms_for_others=lambda doc: doc,
        rooms_auto_for_others=lambda auto: auto,
    )


class _FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 22, 1, 30, tzinfo=tz or timezone.utc)


class DriveWaitTests(unittest.TestCase):
    def wait(self, room, drive=None):
        with patch.object(http_rooms, "datetime", _FixedDatetime):
            return http_rooms._drive_wait(room, drive)

    def test_parses_aware_and_Z_timestamps(self):
        for sent in ("2026-12-22T01:00:00+00:00", "2026-12-22T01:00:00Z", "2026-12-22T01:00:00z",
                     " 2026-12-22T01:00:00+00:00 "):
            with self.subTest(sent=sent):
                room = {"waiting": True, "current": 1, "steps": [{"no": 1, "agent": "pickle1", "driveSentAt": sent}]}
                self.assertEqual(self.wait(room)["driveWait"]["minutes"], 30)

    def test_future_timestamp_clamps_to_zero(self):
        room = {"waiting": True, "current": 1, "steps": [{"no": 1, "agent": "pickle1", "driveSentAt": "2026-12-22T01:35:00+00:00"}]}
        self.assertEqual(self.wait(room)["driveWait"]["minutes"], 0)

    def test_bad_or_naive_timestamp_means_unknown_not_crash(self):
        for sent in ("2026-12-22T01:00:00", "어제쯤", 12345, "", None):
            with self.subTest(sent=sent):
                room = {"waiting": True, "current": 1,
                        "steps": [{"no": 1, "agent": "pickle1", "driveSentAt": sent}]}
                self.assertEqual(self.wait(room)["driveWait"], {"minutes": None, "lastAt": ""})

    def test_last_at_comes_from_drive(self):
        drive = SimpleNamespace(last_at="2026-12-22T01:20:00+00:00")
        room = {"waiting": True, "current": 1, "steps": [{"no": 1, "agent": "pickle1"}]}
        self.assertEqual(self.wait(room, drive)["driveWait"], {"minutes": None, "lastAt": drive.last_at})

    def test_matches_step_by_number_not_position(self):
        room = {"waiting": True, "current": 2, "steps": [
            {"no": 1, "agent": "codex", "status": "done"},
            {"no": 2, "agent": "pickle1", "status": "waiting", "driveSentAt": "2026-12-22T01:00:00+00:00"},
        ]}
        self.assertEqual(self.wait(room)["driveWait"]["minutes"], 30)

    def test_broken_or_missing_current_step_returns_room_without_wait(self):
        cases = (
            {"waiting": True, "current": 7, "steps": [{"no": 1, "agent": "pickle1"}]},
            {"waiting": True, "current": None, "steps": [{"no": 1, "agent": "pickle1"}]},
            {"waiting": True, "current": 1, "steps": []},
            {"waiting": True, "current": 1, "steps": None},
            {"waiting": True, "current": 1, "steps": [{"agent": "pickle1"}]},
            {"waiting": True, "current": True, "steps": [{"no": 1, "agent": "pickle1"}]},
            {"waiting": True, "current": 1, "steps": [{"no": 1}]},
            {"waiting": True, "current": 1, "steps": [{"no": 1, "agent": "codex"}]},
        )
        for room in cases:
            with self.subTest(room=room):
                self.assertIs(self.wait(room), room)
                self.assertNotIn("driveWait", room)

    def test_not_waiting_is_left_alone(self):
        room = {"waiting": False, "current": 1, "steps": [{"no": 1, "agent": "pickle1"}]}
        self.assertIs(self.wait(room), room)
        self.assertNotIn("driveWait", room)

    def test_non_dict_room_is_returned_untouched(self):
        for room in (None, [], "r1"):
            self.assertIs(self.wait(room), room)


class RoomsHttpTests(unittest.TestCase):
    def test_get_overview_survives_corrupt_rooms(self):
        corrupt = {"id": "r1", "waiting": True, "current": 7,
                   "steps": [{"no": 1, "agent": "pickle1"}]}
        store = SimpleNamespace(overview=lambda: {"rooms": [corrupt, {"id": "r2", "waiting": False}]})
        status, doc = http_rooms.api_rooms(_Handler(), "GET", "/api/rooms", _rooms_ctx(store))
        self.assertEqual((status, doc["ok"]), (200, True))
        self.assertEqual([room["id"] for room in doc["rooms"]], ["r1", "r2"])
        self.assertNotIn("driveWait", doc["rooms"][0])

    def test_get_detail_masks_recurring_room_and_survives_bad_entries(self):
        corrupt = {"id": "r1", "origin": "반복 예약", "waiting": True, "current": 1,
                   "steps": [{"no": 1, "agent": "pickle1", "driveSentAt": "어제쯤"}],
                   "messages": [{"text": "비밀", "kind": "note"}, "깨진 항목", None],
                   "outputs": None}
        store = SimpleNamespace(detail=lambda rid: dict(corrupt), pc_only=lambda rid: False)
        status, doc = http_rooms.api_rooms(_Handler(this_pc=False), "GET", "/api/rooms/r1", _rooms_ctx(store))
        self.assertEqual((status, doc["ok"]), (200, True))
        room = doc["room"]
        self.assertEqual(room["messages"], [{"text": "", "kind": "note"}])
        self.assertEqual(room["outputs"], [])
        self.assertNotIn("비밀", repr(doc))
        self.assertEqual(room["driveWait"]["minutes"], None)

    def test_get_detail_on_this_pc_keeps_text(self):
        room = {"id": "r1", "origin": "반복 예약", "waiting": False,
                "messages": [{"text": "비밀"}], "outputs": [{"text": "결과"}]}
        store = SimpleNamespace(detail=lambda rid: dict(room), pc_only=lambda rid: False)
        status, doc = http_rooms.api_rooms(_Handler(this_pc=True), "GET", "/api/rooms/r1", _rooms_ctx(store))
        self.assertEqual(status, 200)
        self.assertEqual(doc["room"]["messages"], [{"text": "비밀"}])
        self.assertEqual(doc["room"]["outputs"], [{"text": "결과"}])

    def test_pc_only_room_is_still_hidden_from_other_devices(self):
        store = SimpleNamespace(pc_only=lambda rid: True)
        status, doc = http_rooms.api_rooms(_Handler(this_pc=False), "GET", "/api/rooms/r1", _rooms_ctx(store))
        self.assertEqual((status, doc["error"]), (404, "not_found"))

    def test_head_requests_and_missing_store(self):
        store = SimpleNamespace(overview=lambda: {"rooms": []},
                                detail=lambda rid: {"id": rid, "waiting": False}, pc_only=lambda rid: False)
        ctx = _rooms_ctx(store)
        self.assertEqual(http_rooms.api_rooms(_Handler(), "HEAD", "/api/rooms", ctx)[0], 200)
        self.assertEqual(http_rooms.api_rooms(_Handler(), "HEAD", "/api/rooms/r1", ctx)[0], 200)
        ctx_off = SimpleNamespace(rooms=None)
        status, doc = http_rooms.api_rooms(_Handler(), "GET", "/api/rooms", ctx_off)
        self.assertEqual((status, doc["error"]), (503, "rooms_off"))

    def test_answer_step_must_be_integer(self):
        for step in ("1", True, 1.5, []):
            with self.subTest(step=step):
                store = Mock()
                handler = _Handler(body={"text": "답", "step": step})
                status, doc = http_rooms.api_rooms(handler, "POST", "/api/rooms/r1/answer", _rooms_ctx(store))
                self.assertEqual((status, doc["error"]), (400, "bad_step"))
                store.submit_answer.assert_not_called()
        store = Mock()
        store.submit_answer.return_value = {"title": "검토"}
        handler = _Handler(body={"text": "답"})
        status, doc = http_rooms.api_rooms(handler, "POST", "/api/rooms/r1/answer", _rooms_ctx(store))
        self.assertEqual((status, doc["ok"]), (200, True))
        store.submit_answer.assert_called_once_with("r1", "답", None, "manual")

    def test_rejects_non_post_methods_without_side_effects(self):
        store = Mock()
        ctx = _rooms_ctx(store)
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS"):
            for path in ("/api/rooms", "/api/rooms/r1/approve", "/api/cards"):
                with self.subTest(method=method, path=path):
                    handler = _Handler(this_pc=True, body={"text": "변경"})
                    status, doc = http_rooms.api_rooms(handler, method, path, ctx)
                    self.assertEqual((status, doc["error"]), (405, "method_not_allowed"))
                    self.assertEqual(handler.body_reads, 0)
        self.assertEqual(store.method_calls, [])
        status, doc = http_rooms.api_rooms(_Handler(this_pc=False), "PUT", "/api/rooms", ctx)
        self.assertEqual((status, doc["error"]), (405, "method_not_allowed"))

    def test_unknown_paths_keep_their_errors(self):
        store = Mock()
        ctx = _rooms_ctx(store)
        self.assertEqual(http_rooms.api_rooms(_Handler(), "GET", "/api/cards", ctx)[0], 405)
        self.assertEqual(http_rooms.api_rooms(_Handler(), "GET", "/api/rooms/r1/approve", ctx)[0], 405)
        status, doc = http_rooms.api_rooms(_Handler(body={}), "POST", "/api/rooms/unknown/action", ctx)
        self.assertEqual((status, doc["error"]), (404, "not_found"))

    def test_unchecked_request_is_treated_as_another_device(self):
        # 이 PC 인지 아직 확인하지 않은 요청이면 바꾸기를 막습니다(막는 쪽이 기본).
        handler = _Handler()
        del handler._this_pc
        store = Mock()
        status, doc = http_rooms.api_rooms(handler, "POST", "/api/rooms/r1/approve", SimpleNamespace(rooms=store))
        self.assertEqual((status, doc["error"]), (403, "local_only"))
        store.approve.assert_not_called()

    def test_post_approve_still_works_and_non_pc_stays_403(self):
        store = Mock()
        store.approve.return_value = {"title": "검토"}
        ctx = _rooms_ctx(store)
        status, doc = http_rooms.api_rooms(_Handler(this_pc=True, body={}), "POST", "/api/rooms/r1/approve", ctx)
        self.assertEqual((status, doc["ok"]), (200, True))
        store.approve.assert_called_once_with("r1")
        ctx.add_log.assert_called_once()
        ctx.rooms_wake.assert_called_once()
        store2 = Mock()
        status, doc = http_rooms.api_rooms(_Handler(this_pc=False), "POST", "/api/rooms/r1/approve", _rooms_ctx(store2))
        self.assertEqual((status, doc["error"]), (403, "local_only"))
        store2.approve.assert_not_called()

    def test_bad_body_and_bad_attachment_are_still_400(self):
        handler = _Handler(body_error=ValueError("JSON 객체가 아닙니다"))
        status, doc = http_rooms.api_rooms(handler, "POST", "/api/rooms", _rooms_ctx(Mock()))
        self.assertEqual((status, doc["error"]), (400, "bad_body"))
        handler = _Handler(body={"attachments": [{"path": None}]})
        status, doc = http_rooms.api_rooms(handler, "POST", "/api/rooms", _rooms_ctx(Mock()))
        self.assertEqual((status, doc["error"]), (400, "bad_attachment"))


class _WatchdogError(Exception):
    status = 400
    code = "bad_settings"
    message = "설정이 올바르지 않습니다"


class WatchdogHttpTests(unittest.TestCase):
    def setUp(self):
        self.watchdog = Mock()
        self.watchdog.status.return_value = {"enabled": True}
        self.watchdog.update_settings.return_value = {
            "enabled": True, "quietOn": False, "quietStart": "23", "quietEnd": "7",
            "staleMin": 30, "pickleStaleMin": 60, "alertStreak": 2, "cooldownMin": 60, "maxPerHour": 3,
        }
        self.watchdog.detail_text.return_value = "점검"
        self.ctx = SimpleNamespace(watchdog=self.watchdog, watchdog_error=_WatchdogError, add_log=Mock())

    def test_rejects_non_post_methods_without_side_effects(self):
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS"):
            with self.subTest(method=method):
                handler = _Handler(body={"tick": True})
                status, doc = http_rooms.api_watchdog(handler, method, self.ctx)
                self.assertEqual((status, doc["error"]), (405, "method_not_allowed"))
                self.assertEqual(handler.body_reads, 0)
        self.watchdog.update_settings.assert_not_called()
        self.watchdog.tick.assert_not_called()
        self.ctx.add_log.assert_not_called()

    def test_get_and_head_stay_read_only(self):
        for method in ("GET", "HEAD"):
            status, doc = http_rooms.api_watchdog(_Handler(), method, self.ctx)
            self.assertEqual((status, doc), (200, {"ok": True, "watchdog": {"enabled": True}}))
        self.watchdog.update_settings.assert_not_called()

    def test_post_tick_and_settings_work(self):
        self.watchdog.tick.return_value = {"notified": 1}
        status, doc = http_rooms.api_watchdog(_Handler(body={"tick": True}), "POST", self.ctx)
        self.assertEqual(status, 200)
        self.watchdog.tick.assert_called_once_with()
        self.assertEqual(doc["tick"], {"notified": 1})
        status, doc = http_rooms.api_watchdog(_Handler(body={"enabled": True}), "POST", self.ctx)
        self.assertEqual((status, doc["ok"]), (200, True))
        self.watchdog.update_settings.assert_called_once()

    def test_settings_error_is_reported_with_current_status(self):
        self.watchdog.update_settings.side_effect = _WatchdogError()
        status, doc = http_rooms.api_watchdog(_Handler(body={"staleMin": 1}), "POST", self.ctx)
        self.assertEqual((status, doc["error"]), (400, "bad_settings"))
        self.assertEqual(doc["watchdog"], {"enabled": True})

    def test_non_pc_tick_post_is_403_and_does_not_tick(self):
        handler = _Handler(this_pc=False, body={"tick": True})
        status, doc = http_rooms.api_watchdog(handler, "POST", self.ctx)
        self.assertEqual((status, doc["error"]), (403, "local_only"))
        self.watchdog.tick.assert_not_called()
        self.assertEqual(handler.body_reads, 0)

    def test_non_pc_and_bad_body_keep_their_errors(self):
        status, doc = http_rooms.api_watchdog(_Handler(this_pc=False), "POST", self.ctx)
        self.assertEqual((status, doc["error"]), (403, "local_only"))
        status, doc = http_rooms.api_watchdog(_Handler(body_error=ValueError("bad")), "POST", self.ctx)
        self.assertEqual((status, doc["error"]), (400, "bad_json"))
        self.watchdog.update_settings.assert_not_called()

    def test_missing_watchdog_is_still_503(self):
        ctx = SimpleNamespace(watchdog=None, watchdog_error=_WatchdogError, add_log=Mock())
        status, doc = http_rooms.api_watchdog(_Handler(), "GET", ctx)
        self.assertEqual((status, doc["error"]), (503, "watchdog_off"))


if __name__ == "__main__":
    unittest.main()
