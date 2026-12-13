#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""카톡봇 상태 요약 · 수집 · LIVE 반영 테스트 (이름이 밖으로 나가지 않는지 포함)."""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_live_state  # noqa: E402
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
