#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""카톡봇 상태 요약 · 수집 · LIVE 반영 테스트 (이름이 밖으로 나가지 않는지 포함)."""

import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_live_state  # noqa: E402
import doctor  # noqa: E402
import kakaobot_status  # noqa: E402

ROOM_A = "테스트방가나다"
ROOM_B = "확인방라마바"
ERR_TEXT = "창을찾지못함사아자"


def make_bot(base, doc, age_sec=0, pause=False):
    data = Path(base) / "data"
    data.mkdir(parents=True, exist_ok=True)
    p = data / "status.json"
    if doc is not None:
        p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        t = time.time() - age_sec
        os.utime(p, (t, t))
    if pause:
        (data / "pause.json").write_text("{}", encoding="utf-8")
    return Path(base)


def leaks(obj):
    text = json.dumps(obj, ensure_ascii=False)
    return [w for w in (ROOM_A, ROOM_B, ERR_TEXT) if w in text]


class SummarizeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name) / "mm-kakaobot"

    def tearDown(self):
        self._tmp.cleanup()

    def diagnose(self, now=None):
        status = kakaobot_status.summarize(self.base, now=now)
        with mock.patch.object(doctor.kakaobot_status, "summarize", return_value=status):
            row = doctor.check_kakaobot()
        self.assertEqual(leaks([status, row]), [])
        return status, row

    def test_held_line_in_the_log_ends_when_the_bot_has_sent_everything(self):
        # 봇은 보낸 뒤 '보류 0건' 을 적지 않습니다. 밀린 알림이 다 나갔는데도 막힌 것으로 보면
        # 자동 감시와 브리핑이 카톡 알림을 넣지 않습니다.
        (self.base / "logs").mkdir(parents=True)
        (self.base / "logs/bot.log").write_text("알림 14건 보류: 창이 없어요\n다른 줄", encoding="utf8")
        for left, held in ((0, 0), (3, 3), (None, 14), ("0", 14), (True, 14), (-1, 14)):
            with self.subTest(outbox=left):
                make_bot(self.base, {"rooms": [{}], "running": True, "outbox": left})
                s, row = self.diagnose()
                self.assertEqual((s["heldNotices"], s["kakaoBlocked"]), (held, held > 0))
                self.assertEqual(s["state"], "check" if held else "on")
                self.assertEqual("보류" in row["detail"], bool(held))
        for doc, age in (({"rooms": [{}], "running": True, "outbox": 0}, 3600),
                         ({"rooms": [{}], "running": False, "outbox": 0}, 0)):
            with self.subTest(age=age):                  # 봇이 꺼졌거나 상태가 오래됐으면 로그를 믿습니다
                make_bot(self.base, doc, age_sec=age)
                self.assertEqual(self.diagnose()[0]["heldNotices"], 14)

    def test_held_only_and_latest_zero(self):
        make_bot(self.base, {"rooms": [{}]})
        (self.base / "logs").mkdir()
        log = self.base / "logs/bot.log"
        log.write_bytes("알림 14건 보류".encode("cp949"))
        s, row = self.diagnose()
        self.assertEqual((s["roomsErr"], s["roomsOk"], s["reason"]), (0, 1, ""))
        self.assertTrue(s["kakaoBlocked"])
        self.assertEqual(row["status"], "warn")
        self.assertIn("발송 보류", row["detail"])
        self.assertIn("나와의 채팅", row["hint"])
        log.write_bytes(log.read_bytes() + "\n알림 0건 보류".encode("utf8"))
        s, row = self.diagnose()
        self.assertFalse(s["kakaoBlocked"])
        self.assertEqual(s["state"], "on")
        self.assertNotIn("보류", row["detail"])

    def test_cut_multibyte_tail_and_mixed_encodings(self):
        make_bot(self.base, {"rooms": [{}]})
        (self.base / "logs").mkdir()
        log = self.base / "logs/bot.log"
        for encoding in ("utf8", "cp949"):
            with self.subTest(encoding=encoding):
                tail = "\n알림 3건 보류\n".encode("utf8") + "알림 14건 보류".encode(encoding)
                log.write_bytes(b"x" * 65536 + "한".encode(encoding) +
                                b"x" * (65535 - len(tail)) + tail)
                self.assertEqual(self.diagnose()[0]["heldNotices"], 14)

    def test_negated_hidden_does_not_block_copy_error(self):
        for rooms in ([{}], []):
            make_bot(self.base, {"rooms": rooms + [{"err": "복사 실패: 트레이에 숨어 있지 않습니다"}]})
            s, row = self.diagnose()
            self.assertEqual(s["reason"], "복사 실패")
            self.assertIn("복사", row["hint"])
            self.assertFalse(s["kakaoBlocked"])

    def test_hidden_all_rooms(self):
        rooms = {ROOM_A + str(i): {"err": "트레이에 숨어 " + ERR_TEXT,
                                   "okAt": "15:44:00" if i else "15:43:30"} for i in range(10)}
        make_bot(self.base, {"rooms": rooms})
        (self.base / "logs").mkdir()
        (self.base / "logs/bot.log").write_text("알림 7건 보류\n알림 14건 보류 " + ROOM_B, encoding="utf8")
        now = datetime.fromisoformat("2026-12-19T19:44:00+09:00").timestamp()
        os.utime(self.base / "data/status.json", (now, now))
        s, row = self.diagnose(now)
        self.assertEqual((s["reason"], s["reasonCount"], s["unreadMin"]), ("카톡 숨김·잠김", 10, 240))
        self.assertTrue(s["kakaoBlocked"])
        self.assertEqual(row["status"], "warn")
        self.assertEqual(row["detail"], "방 10곳 모두 못 읽음 · 15:43부터 · 알림 14건 보류")
        self.assertIn("본 창", row["hint"])
        self.assertIn("비밀번호", row["hint"])

    def test_partial_no_log(self):
        make_bot(self.base, {"rooms": [{"okAt": "2026-12-19T01:00"},
                                      {"error": "먼저 열려요", "okAt": "2026-12-19T06:44Z"},
                                      {"err": "먼저 열려요", "okAt": "2026-12-19T16:00"},
                                      {"err": "복사 실패", "okAt": "잘못된 시각"}]})
        s, row = self.diagnose()
        self.assertEqual(s["errorCounts"], {"검색에 다른 방": 2, "복사 실패": 1})
        self.assertEqual(s["heldNotices"], 0)
        self.assertFalse(s["kakaoBlocked"])
        self.assertEqual(row["status"], "warn")
        self.assertIn("먼저 열려요", row["hint"])
        self.assertEqual(row["detail"], "방 4곳 중 3곳 못 읽음 · 15:44부터")

    def test_down_marker_without_room_errors(self):
        make_bot(self.base, {"at": "2026-12-19T19:44:00", "rooms": [{}, {}]})
        (self.base / "data/kakao_down.json").write_text('{"seen":"2026-12-19T10:42:00Z"}', encoding="utf8")
        s, row = self.diagnose()
        self.assertEqual((s["reason"], s["roomsErr"]), ("카톡 꺼짐", 2))
        self.assertEqual(row["status"], "warn")
        self.assertIn("로그인", row["hint"])
        self.assertNotIn("부터", row["detail"])

    def test_iso_rooms_with_old_marker(self):
        rooms = {ROOM_A + str(i): {"okAt": "2026-12-19T15:44:17", "err": "트레이에 숨어 " + ERR_TEXT,
                                   "errAt": "2026-12-19T19:43:55"} for i in range(10)}
        make_bot(self.base, {"at": "2026-12-19T19:44:17", "rooms": rooms})
        marker = self.base / "data/kakao_down.json"
        old = '{"from":"2026-12-14T16:23:17","seen":"2026-12-14T16:23:17"}'
        marker.write_text(old, encoding="utf8")
        (self.base / "logs").mkdir()
        (self.base / "logs/bot.log").write_text("알림 14건 보류", encoding="utf8")
        now = datetime.fromisoformat("2026-12-19T19:44:17+09:00").timestamp()
        os.utime(self.base / "data/status.json", (now, now))
        s, row = self.diagnose(now)
        self.assertEqual(marker.read_text(encoding="utf8"), old)
        self.assertEqual(s["unreadSince"], "2026-12-19T15:44:17+09:00")
        self.assertEqual(s["unreadMin"], 240)
        self.assertEqual(s["reason"], "카톡 숨김·잠김")
        self.assertEqual(row["status"], "warn")
        self.assertEqual(row["detail"], "방 10곳 모두 못 읽음 · 15:44부터 · 알림 14건 보류")
        self.assertIn("비밀번호", row["hint"])

    def test_unconfirmed_down_does_not_mark_healthy_rooms(self):
        make_bot(self.base, {"at": "2026-12-19T19:44:00", "rooms": [{}]})
        for seen in (None, "bad", "2026-12-19T19:41:59", "2026-12-19T19:46:01"):
            with self.subTest(seen=seen):
                (self.base / "data/kakao_down.json").write_text(json.dumps({"seen": seen}), encoding="utf8")
                s, row = self.diagnose()
                self.assertEqual((s["roomsErr"], s["reason"], row["status"]), (0, "", "ok"))

    def test_hidden_overrides_fresh_marker_without_ok_at(self):
        make_bot(self.base, {"at": "2026-12-19T19:44:00", "rooms": [
            {"err": "꺼져 있거나 로그인 전 · 트레이에 숨어 있어요", "okAt": None,
             "errAt": "2026-12-19T19:43:30"}, {}, {}]})
        (self.base / "data/kakao_down.json").write_text('{"seen":"2026-12-19T19:44:00"}', encoding="utf8")
        s, row = self.diagnose()
        self.assertEqual((s["reason"], s["reasonCount"]), ("카톡 숨김·잠김", 1))
        self.assertEqual((s["unreadSince"], s["unreadMin"]), ("", None))
        self.assertEqual(row["detail"], "방 3곳 모두 못 읽음 · 최근 오류 19:43")
        self.assertIn("본 창", row["hint"])

    def test_hidden_overrides_more_down_errors_with_or_without_marker(self):
        make_bot(self.base, {"at": "2026-12-19T19:44:00", "rooms": [
            {"err": "꺼져 있거나 로그인 전"}, {"err": "꺼져 있거나 로그인 전"},
            {"err": "트레이에 숨어 있어요"}]})
        marker = self.base / "data/kakao_down.json"
        for seen in (None, "2026-12-14T19:44:00", "2026-12-19T19:44:00"):
            with self.subTest(seen=seen):
                if seen:
                    marker.write_text(json.dumps({"seen": seen}), encoding="utf8")
                s, row = self.diagnose()
                self.assertEqual((s["reason"], s["reasonCount"]), ("카톡 숨김·잠김", 1))
                self.assertEqual(s["errorCounts"], {"카톡 꺼짐": 2, "카톡 숨김·잠김": 1})
                self.assertIn("본 창", row["hint"])
                self.assertNotIn("로그인", row["hint"])

    def test_reasons_and_zero_held(self):
        (self.base / "logs").mkdir(parents=True)
        (self.base / "logs/bot.log").write_text("알림 14건 보류\n알림 0건 보류", encoding="utf8")
        for error, reason in [("꺼져 있거나 로그인 전", "카톡 꺼짐"), ("방 이름 확인", "방 이름"),
                              ("복사 실패", "복사 실패"), (ERR_TEXT, "그 밖")]:
            with self.subTest(reason=reason):
                make_bot(self.base, {"rooms": [{"err": error}]})
                s, row = self.diagnose()
                self.assertEqual(s["reason"], reason)
                self.assertEqual(s["heldNotices"], 0)
                self.assertNotIn("보류", row["detail"])

    def test_clock_across_midnight_and_old_log(self):
        make_bot(self.base, {"rooms": [{"err": ERR_TEXT, "okAt": "23:55"}]})
        (self.base / "logs").mkdir()
        (self.base / "logs/bot.log").write_text("알림 5건 보류\n" + "x\n" * 60, encoding="utf8")
        now = datetime.fromisoformat("2026-12-20T00:05+09:00").timestamp()
        s = kakaobot_status.summarize(self.base, now=now)
        self.assertEqual((s["unreadMin"], s["heldNotices"]), (10, 0))

    def test_missing_folder(self):
        s = kakaobot_status.summarize(self.base)
        self.assertFalse(s["found"])
        self.assertEqual(s["state"], "missing")

    def test_running_rooms_as_dict(self):
        make_bot(self.base, {"running": True, "paused": False,
                             "rooms": {ROOM_A: {"okAt": "2026-12-13T20:00"},
                                       ROOM_B: {"okAt": "2026-12-13T19:58", "err": ERR_TEXT}},
                             "photoJobs": [{"status": "done"}, {"status": "failed", "error": ERR_TEXT},
                                           {"status": "queued"}]})
        s = kakaobot_status.summarize(self.base)
        self.assertTrue(s["found"])
        self.assertTrue(s["running"])
        self.assertEqual(s["state"], "check")
        self.assertEqual((s["rooms"], s["roomsOk"], s["roomsErr"]), (2, 1, 1))
        self.assertEqual(s["photoJobs"], {"total": 3, "done": 1, "failed": 1, "waiting": 1})
        self.assertEqual(leaks(s), [])
        self.assertEqual(leaks(kakaobot_status.detail_text(s)), [])

    def test_running_rooms_as_list_all_ok(self):
        make_bot(self.base, {"running": True,
                             "rooms": [{"name": ROOM_A, "okAt": "2026-12-13T20:00"},
                                       {"name": ROOM_B, "okAt": "2026-12-13T20:01"}]})
        s = kakaobot_status.summarize(self.base)
        self.assertEqual(s["state"], "on")
        self.assertEqual(s["label"], "켜짐")
        self.assertEqual(s["lastOkAt"], "2026-12-13T20:01")
        self.assertIn("방 2곳 중 정상 2곳", kakaobot_status.detail_text(s))
        self.assertEqual(leaks(s), [])

    def test_stale_file_means_off(self):
        make_bot(self.base, {"running": True, "rooms": []}, age_sec=kakaobot_status.FRESH_SEC + 60)
        s = kakaobot_status.summarize(self.base)
        self.assertFalse(s["fresh"])
        self.assertFalse(s["running"])
        self.assertEqual(s["state"], "off")

    def test_running_false_means_off(self):
        make_bot(self.base, {"running": False, "rooms": []})
        self.assertEqual(kakaobot_status.summarize(self.base)["state"], "off")

    def test_pause_file(self):
        make_bot(self.base, {"running": True, "rooms": []}, pause=True)
        s = kakaobot_status.summarize(self.base)
        self.assertTrue(s["paused"])
        self.assertEqual(s["state"], "check")
        self.assertEqual(s["label"], "멈춤 중")

    def test_no_status_file(self):
        make_bot(self.base, None)
        s = kakaobot_status.summarize(self.base)
        self.assertTrue(s["found"])
        self.assertEqual(s["state"], "off")

    def test_broken_json(self):
        make_bot(self.base, None)
        (self.base / "data" / "status.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(kakaobot_status.summarize(self.base)["state"], "check")

    def test_run_dir_status_is_read(self):
        """v1.9.15 — status.json 은 %LOCALAPPDATA%\\mm-kakaobot\\run 에 있고 data 에는 없을 수 있습니다."""
        make_bot(self.base, None)
        run = Path(self._tmp.name) / "run"
        run.mkdir()
        (run / "status.json").write_text(json.dumps({
            "running": True, "paused": False,
            "rooms": [{"name": ROOM_A, "okAt": "2026-12-13T20:40", "err": ""},
                      {"name": ROOM_B, "okAt": "2026-12-13T20:41", "err": ""}],
            "photoJobs": {"pending": 2, "failed": 0}}, ensure_ascii=False), encoding="utf-8")
        s = kakaobot_status.summarize(self.base, run_dir=run)
        self.assertEqual(s["state"], "on")
        self.assertEqual(s["rooms"], 2)
        self.assertEqual(s["photoJobs"], {"total": 2, "done": 0, "failed": 0, "waiting": 2})
        self.assertEqual(leaks(s), [])
        self.assertEqual(leaks(kakaobot_status.detail_text(s)), [])

    def test_newer_status_wins(self):
        make_bot(self.base, {"running": False, "rooms": []}, age_sec=600)
        run = Path(self._tmp.name) / "run"
        run.mkdir()
        (run / "status.json").write_text(json.dumps({"running": True, "rooms": []}), encoding="utf-8")
        self.assertEqual(kakaobot_status.summarize(self.base, run_dir=run)["state"], "on")

    def test_pause_until_passed_is_not_paused(self):
        make_bot(self.base, {"running": True, "rooms": []})
        (self.base / "data" / "pause.json").write_text(json.dumps({"until": "2026-01-01T00:00:00"}), encoding="utf-8")
        s = kakaobot_status.summarize(self.base)
        self.assertFalse(s["paused"])
        self.assertEqual(s["state"], "on")
        (self.base / "data" / "pause.json").write_text(json.dumps({"until": "2999-01-01T00:00:00"}), encoding="utf-8")
        self.assertTrue(kakaobot_status.summarize(self.base)["paused"])

    def test_env_dir_is_found(self):
        make_bot(self.base, {"running": True, "rooms": []})
        old = os.environ.get("JIN_KAKAOBOT_DIR")
        os.environ["JIN_KAKAOBOT_DIR"] = str(self.base)
        try:
            self.assertEqual(kakaobot_status.find_bot_dir(), self.base)
        finally:
            if old is None:
                os.environ.pop("JIN_KAKAOBOT_DIR", None)
            else:
                os.environ["JIN_KAKAOBOT_DIR"] = old



CONTRACT_KEYS = {
    "found", "state", "label", "running", "paused", "fresh", "ageSec", "updatedAt",
    "rooms", "roomsOk", "roomsErr", "lastOkAt", "reason", "reasonCount", "errorCounts",
    "unreadSince", "unreadMin", "lastErrorAt", "heldNotices", "kakaoBlocked", "photoJobs",
}


class DefensiveInputTest(unittest.TestCase):
    """손상된 JSON · 비-dict · 누락 키 · 빈 파일 · cp949/비UTF-8 경계에서도 요약이 예외 없이 계약을 지킵니다."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name) / "mm-kakaobot"

    def tearDown(self):
        self._tmp.cleanup()

    def write_status_bytes(self, payload):
        make_bot(self.base, None)
        (self.base / "data" / "status.json").write_bytes(payload)

    def test_non_dict_json_is_unreadable_not_crash(self):
        for raw in ("[]", '"text"', "123", "null", "true"):
            with self.subTest(raw=raw):
                self.write_status_bytes(raw.encode("utf-8"))
                s = kakaobot_status.summarize(self.base)
                self.assertEqual(set(s), CONTRACT_KEYS)
                self.assertTrue(s["found"])
                self.assertEqual((s["state"], s["label"]), ("check", "상태 파일을 읽지 못함"))
                self.assertIn("상태 파일을 읽지 못함", kakaobot_status.detail_text(s))

    def test_empty_and_broken_status_file(self):
        cases = {
            "empty": b"",
            "whitespace": b"  \n\t",
            "truncated": b'{"running": true, "rooms": [',
            "invalid_bytes": b'"\xff\xff"',
            "nul": b"\x00\x00",
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                self.write_status_bytes(payload)
                s = kakaobot_status.summarize(self.base)
                self.assertEqual(set(s), CONTRACT_KEYS)
                self.assertEqual((s["state"], s["label"]), ("check", "상태 파일을 읽지 못함"))

    def test_cp949_status_file_is_read(self):
        doc = {"running": True, "at": "2026-12-24T12:00:00",
               "rooms": {ROOM_A: {"okAt": "2026-12-24T11:59:00"},
                         ROOM_B: {"err": "복사 실패 " + ERR_TEXT, "okAt": "2026-12-24T11:58:00"}}}
        self.write_status_bytes(json.dumps(doc, ensure_ascii=False).encode("cp949"))
        s = kakaobot_status.summarize(self.base)
        self.assertEqual((s["state"], s["rooms"], s["roomsOk"], s["roomsErr"]), ("check", 2, 1, 1))
        self.assertEqual(s["reason"], "복사 실패")
        self.assertEqual(leaks(s), [])
        self.assertEqual(leaks(kakaobot_status.detail_text(s)), [])

    def test_utf8_bom_status_file_is_read(self):
        self.write_status_bytes(b"\xef\xbb\xbf" + json.dumps({"running": True, "rooms": []}).encode("utf-8"))
        s = kakaobot_status.summarize(self.base)
        self.assertEqual((s["state"], s["label"]), ("on", "켜짐"))

    def test_bad_pause_file_counts_as_paused(self):
        bad = {"list": "[]", "text": '"x"', "null": "null", "empty_obj": "{}",
               "num_until": '{"until": 5}', "bad_until": '{"until": "어제"}',
               "empty_until": '{"until": ""}', "impossible": '{"until": "2026-13-40T99:99:99"}'}
        for name, payload in bad.items():
            with self.subTest(case=name):
                make_bot(self.base, {"running": True, "rooms": []})
                (self.base / "data" / "pause.json").write_text(payload, encoding="utf-8")
                s = kakaobot_status.summarize(self.base)
                self.assertTrue(s["paused"])
                self.assertEqual((s["state"], s["label"]), ("check", "멈춤 중"))
        make_bot(self.base, {"running": True, "rooms": []})
        (self.base / "data" / "pause.json").write_bytes(b"\xff\xff")
        self.assertTrue(kakaobot_status.summarize(self.base)["paused"])

    def test_rooms_of_odd_shapes(self):
        make_bot(self.base, {"running": True, "rooms": {"a": 1, "b": None, "c": ["x"],
                                                        "d": {"okAt": "2026-12-24T10:00"}}})
        s = kakaobot_status.summarize(self.base)
        self.assertEqual((s["rooms"], s["roomsOk"], s["roomsErr"], s["state"]), (1, 1, 0, "on"))

        make_bot(self.base, {"running": True, "rooms": "not-a-list"})
        s = kakaobot_status.summarize(self.base)
        self.assertEqual((s["rooms"], s["state"]), (0, "on"))

        make_bot(self.base, {"running": True, "rooms": [None, 3, "x", {"okAt": 5, "err": None},
                                                         {"okAt": None, "err": 7}]})
        s = kakaobot_status.summarize(self.base)
        self.assertEqual((s["rooms"], s["roomsOk"], s["roomsErr"]), (2, 1, 1))
        self.assertEqual(s["reason"], "그 밖")

    def test_photo_jobs_odd_shapes(self):
        empty = {"total": 0, "done": 0, "failed": 0, "waiting": 0}
        cases = [
            ("oops", empty),
            (None, empty),
            ({"pending": 2}, {"total": 2, "done": 0, "failed": 0, "waiting": 2}),
            ({"done": -1, "pending": -5, "failed": -2}, empty),
            ([None, "x", {"status": "done"}, {"state": "FAILED"}, {"error": "e"}, {"status": "queued"}],
             {"total": 4, "done": 1, "failed": 2, "waiting": 1}),
            ({"items": [{"done": True}, {"status": "success"}], "done": 5},
             {"total": 2, "done": 2, "failed": 0, "waiting": 0}),
            ({"a": {"status": "done"}, "b": {"status": "error"}},
             {"total": 2, "done": 1, "failed": 1, "waiting": 0}),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                make_bot(self.base, {"running": True, "rooms": [], "photoJobs": raw})
                s = kakaobot_status.summarize(self.base)
                self.assertEqual(s["photoJobs"], expected)

    def test_weird_timestamps_do_not_crash(self):
        make_bot(self.base, {"running": True, "at": 12345, "rooms": [
            {"err": ERR_TEXT, "okAt": "9999-99-99 99:99"},
            {"err": "복사 실패", "okAt": "25:99"},
            {"err": "복사 실패", "okAt": "2026-12-24 25:00", "errAt": 99},
            {"err": "복사 실패", "okAt": "2026-12-24T10:00:00+99:00"}]})
        s = kakaobot_status.summarize(self.base)
        self.assertEqual((s["rooms"], s["roomsErr"], s["reason"]), (4, 4, "복사 실패"))
        self.assertEqual((s["unreadSince"], s["lastErrorAt"], s["unreadMin"]), ("", "", None))
        self.assertEqual(kakaobot_status.detail_text(s), "방 4곳 모두 못 읽음")

    def test_bad_down_marker_does_not_mark_rooms(self):
        make_bot(self.base, {"running": True, "at": "2026-12-24T12:00:00", "rooms": [{}]})
        marker = self.base / "data" / "kakao_down.json"
        for payload in ("[]", '"text"', "not json", '{"seen": 5}', '{"seen": "9999-99-99"}'):
            with self.subTest(payload=payload):
                marker.write_text(payload, encoding="utf-8")
                s = kakaobot_status.summarize(self.base)
                self.assertEqual((s["roomsErr"], s["reason"], s["state"]), (0, "", "on"))

    def test_missing_keys_still_full_summary(self):
        for doc in ({}, {"running": True}):
            with self.subTest(doc=doc):
                make_bot(self.base, doc)
                s = kakaobot_status.summarize(self.base)
                self.assertEqual(set(s), CONTRACT_KEYS)
                self.assertEqual((s["state"], s["rooms"], s["photoJobs"]["total"]), ("on", 0, 0))
        s = kakaobot_status.summarize(Path(self._tmp.name) / "none")
        self.assertEqual(set(s), CONTRACT_KEYS)
        self.assertFalse(s["found"])

    def test_status_json_directory_is_off_not_crash(self):
        (self.base / "data" / "status.json").mkdir(parents=True)
        s = kakaobot_status.summarize(self.base)
        self.assertTrue(s["found"])
        self.assertEqual(set(s), CONTRACT_KEYS)
        self.assertEqual(s["state"], "off")

    def test_log_path_directory_is_zero_notices(self):
        make_bot(self.base, {"running": True, "rooms": []})
        (self.base / "logs" / "bot.log").mkdir(parents=True)
        s = kakaobot_status.summarize(self.base)
        self.assertEqual((s["heldNotices"], s["kakaoBlocked"], s["state"]), (0, False, "on"))

    def test_detail_text_tolerates_partial_summary(self):
        self.assertEqual(kakaobot_status.detail_text(None), "")
        self.assertEqual(kakaobot_status.detail_text([]), "")
        self.assertEqual(kakaobot_status.detail_text({}), "이 PC 에서 카톡봇 폴더를 찾지 못했습니다")
        self.assertEqual(kakaobot_status.detail_text({"found": True}), "")
        self.assertEqual(kakaobot_status.detail_text({"found": True, "label": "켜짐", "rooms": 2}),
                         "켜짐 · 방 2곳 중 정상 0곳")
        self.assertEqual(kakaobot_status.detail_text(
            {"found": True, "label": "켜짐", "rooms": 2, "roomsOk": 2, "photoJobs": "oops",
             "updatedAt": 5}), "켜짐 · 방 2곳 중 정상 2곳")
        self.assertEqual(kakaobot_status.detail_text(
            {"found": True, "label": "켜짐", "roomsErr": 1, "state": "check", "rooms": 1,
             "unreadSince": 123, "photoJobs": {"failed": "x"}}), "방 1곳 모두 못 읽음")
        self.assertEqual(kakaobot_status.detail_text(
            {"found": True, "label": "켜짐", "rooms": "2", "roomsOk": True, "heldNotices": "x"}),
            "켜짐")

    def test_helpers_tolerate_non_dict_inputs(self):
        self.assertEqual(kakaobot_status._rooms(None), [])
        self.assertEqual(kakaobot_status._rooms("x"), [])
        self.assertEqual(kakaobot_status._room_ok_at(None), "")
        self.assertEqual(kakaobot_status._jobs(None),
                         {"total": 0, "done": 0, "failed": 0, "waiting": 0})
        self.assertIsNone(kakaobot_status._read_json(self.base / "nope.json"))
        (self.base / "data").mkdir(parents=True)
        self.assertIsNone(kakaobot_status._read_json(self.base / "data"))

    def test_extreme_okat_timestamp_does_not_crash(self):
        for ok_at in ("0001-01-01T00:00:00", "9999-12-31T23:59:59"):
            with self.subTest(ok_at=ok_at):
                make_bot(self.base, {"running": True, "rooms": [
                    {"err": "복사 실패", "okAt": ok_at}]})
                s = kakaobot_status.summarize(self.base)
                self.assertEqual((s["roomsErr"], s["reason"]), (1, "복사 실패"))
                self.assertTrue(s["unreadMin"] is None or s["unreadMin"] >= 0)

        class BadTime(datetime):
            def timestamp(self):
                raise OverflowError("year out of range")

        make_bot(self.base, {"running": True, "rooms": [
            {"err": "복사 실패", "okAt": "2026-12-24T10:00:00"}]})
        with mock.patch.object(kakaobot_status, "datetime", BadTime):
            s = kakaobot_status.summarize(self.base)
        self.assertEqual(s["unreadSince"], "2026-12-24T10:00:00+09:00")
        self.assertIsNone(s["unreadMin"])

    def test_lowercase_z_timestamps_are_accepted(self):
        self.assertEqual(kakaobot_status._iso_kst("2026-12-24T10:00:00z"),
                         kakaobot_status._iso_kst("2026-12-24T10:00:00Z"))
        make_bot(self.base, {"running": True, "rooms": []})
        pause = self.base / "data" / "pause.json"
        pause.write_text('{"until": "2999-01-01T00:00:00z"}', encoding="utf-8")
        self.assertTrue(kakaobot_status.summarize(self.base)["paused"])
        pause.write_text('{"until": "2000-01-01T00:00:00z"}', encoding="utf-8")
        self.assertFalse(kakaobot_status.summarize(self.base)["paused"])

    def test_detail_text_non_string_label(self):
        self.assertEqual(kakaobot_status.detail_text(
            {"found": True, "label": 123, "rooms": 2, "roomsOk": 1, "updatedAt": 5}),
            "방 2곳 중 정상 1곳")
        self.assertEqual(kakaobot_status.detail_text(
            {"found": True, "label": ["켜짐"], "rooms": 1, "roomsOk": 1}),
            "방 1곳 중 정상 1곳")

    def test_filesystem_oserror_is_tolerated(self):
        make_bot(self.base, {"running": True, "rooms": []})
        pause = self.base / "data" / "pause.json"
        status = self.base / "data" / "status.json"
        real_exists, real_is_file = Path.exists, Path.is_file

        def bad_exists(p, *a, **k):
            if p == pause:
                raise OSError("denied")
            return real_exists(p, *a, **k)

        def bad_is_file(p, *a, **k):
            if p == status:
                raise OSError("denied")
            return real_is_file(p, *a, **k)

        with mock.patch.object(Path, "exists", bad_exists), \
                mock.patch.object(Path, "is_file", bad_is_file):
            s = kakaobot_status.summarize(self.base)
        self.assertEqual(set(s), CONTRACT_KEYS)
        self.assertTrue(s["paused"])
        self.assertEqual((s["state"], s["label"]),
                         ("off", "상태 파일 없음 · 꺼져 있거나 아직 한 번도 켜지지 않음"))


class LiveStateTest(unittest.TestCase):
    """sources/kakaobot.json 이 있으면 설정의 연결 목록과 live.sources 에 이름 없이 들어갑니다."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.src = Path(self._tmp.name)
        (self.src / "github.json").write_text(json.dumps({"collectedAt": "2026-12-13T20:00+09:00",
                                                          "repos": {}, "jinCommits": []}), encoding="utf-8")
        self.now = datetime.fromisoformat("2026-12-13T20:00:00+09:00")

    def tearDown(self):
        self._tmp.cleanup()

    def build(self):
        doc = build_live_state.build(str(self.src), "2026-12-13", self.now)
        text = json.dumps(doc, ensure_ascii=False)
        self.assertEqual(build_live_state.privacy_issues(text, []), [])
        return doc

    def test_without_kakaobot(self):
        doc = self.build()
        ids = [c["id"] for c in doc["settings"]["connections"]]
        self.assertEqual(ids, ["github"])

    def test_with_kakaobot(self):
        bot = make_bot(self.src / "bot", {"running": True,
                                          "rooms": {ROOM_A: {"okAt": "x"}, ROOM_B: {"err": ERR_TEXT}}})
        s = kakaobot_status.summarize(bot)
        (self.src / "kakaobot.json").write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
        doc = self.build()
        conn = [c for c in doc["settings"]["connections"] if c["id"] == "kakaobot"]
        self.assertEqual(len(conn), 1)
        self.assertEqual(conn[0]["state"], "check")
        self.assertEqual(conn[0]["group"], "PC")
        self.assertIn("kakaobot", [x["id"] for x in doc["live"]["sources"]])
        self.assertEqual(leaks(doc), [])

    def test_missing_bot_is_left_out(self):
        (self.src / "kakaobot.json").write_text(json.dumps({"found": False}), encoding="utf-8")
        doc = self.build()
        self.assertNotIn("kakaobot", [c["id"] for c in doc["settings"]["connections"]])


if __name__ == "__main__":
    unittest.main()
