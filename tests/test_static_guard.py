#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""정적 파일 막기 — 막아 둔 파일을 이름만 바꿔 부르면 열리던 문제 (12/15 PC 시험에서 찾음).

윈도우는 이름의 대소문자를 가리지 않고, 끝에 붙은 점 · 공백을 떼고, 짧은 이름(TELEGR~1.JSO)과
NTFS 숨은 스트림(telegram.json::$DATA)으로도 같은 파일을 엽니다. 서버를 와이파이에 열면
(--host 0.0.0.0 · 휴대폰 보기) 같은 와이파이의 기기가 이렇게 텔레그램 설정 · 원천 자료를 읽을 수 있었습니다.

저장소 사본에 가짜 비밀 파일만 두고 서버를 실제로 띄워 HTTP 로 확인합니다.
리눅스에서는 바꾼 이름이 다른 파일이라 원래 404 지만, 윈도우 · 맥에서는 이 검사가 실제로 비켜 읽기를 막는지 봅니다.
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

import test_api  # noqa: E402

MARK = "FAKE-SECRET-"
SECRETS = {
    "data/keepawake.local.json": '{"note": "' + MARK + 'KEEP"}',
    "data/routines.local.json": '{"note": "' + MARK + 'ROUTINE"}',
    "data/routine-state.local.json": '{"note": "' + MARK + 'ROUTINE-STATE"}',
    "data/fast-mode.json": '{"note": "' + MARK + 'FAST"}',
    "data/fast-mode.json.tmp": MARK + "FAST-TMP",
    "data/routine-prompts/x.md": MARK + "ROUTINE-PROMPT",
    "data/telegram.json": '{"token": "' + MARK + 'TELEGRAM"}',
    "data/t3.json": '{"note": "' + MARK + 'T3"}',
    "data/rooms.json.tmp": MARK + "ROOMS-TEMP",
    "data/rooms.json": '{"note": "' + MARK + 'ROOMS", "rooms": []}',
    "data/repo-paths.json": '{"note": "' + MARK + 'PATHS"}',
    "data/ai-runs/run-fake.json": '{"note": "' + MARK + 'AIRUN"}',
    "data/rooms-inbox/request.md": MARK + "INBOX",
    "sources/customer.txt": MARK + "SOURCES 101동 1001호",
}


def short_name(path):
    """윈도우 짧은 이름(8.3). 없거나 윈도우가 아니면 None."""
    if os.name != "nt":
        return None
    import ctypes
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, len(buf))
    if not n or buf.value.lower() == str(path).lower():
        return None
    return Path(buf.value).name


class StaticGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = test_api.make_copy(Path(cls._tmp.name))
        for rel, text in SECRETS.items():
            p = cls.base / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        cls.srv = test_api.ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls._tmp.cleanup()

    def assertHidden(self, path):
        status, raw = self.srv.get(path)
        body = raw.decode("utf-8", "replace")
        self.assertIn(status, (403, 404), "%s → %s %s" % (path, status, body[:80]))
        self.assertNotIn(MARK, body, path)

    def test_exact_names_blocked(self):
        for rel in SECRETS:
            self.assertHidden("/" + rel)

    def test_pc_status(self):
        status, state = self.srv.json("/api/keepawake")
        self.assertEqual(status, 200)
        self.assertEqual(state, {"on": False, "reason": "꺼짐", "nextWindow": None})
        status, health = self.srv.json("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(set(health["pc"]), {"freeMemoryPct", "commitPct", "keepawake"})
        self.assertIs(health["pc"]["keepawake"], False)
        self.assertIn(self.srv.json("/api/keepawake", "POST", {})[0], (404, 405))

    def test_case_variants_blocked(self):
        for path in ("/data/Telegram.json", "/DATA/TELEGRAM.JSON", "/data/T3.json", "/data/Rooms.json",
                     "/data/Repo-Paths.json", "/data/Runtime-State.json", "/data/AI-Runs/run-fake.json",
                     "/data/Rooms-Inbox/request.md", "/Sources/customer.txt", "/SOURCES/customer.txt"):
            self.assertHidden(path)

    def test_trailing_dot_and_space_blocked(self):
        for path in ("/data/telegram.json.", "/data/telegram.json%20", "/data/telegram.json.%20.",
                     "/sources./customer.txt", "/sources%20/customer.txt", "/data/ai-runs./run-fake.json"):
            self.assertHidden(path)

    def test_stream_and_drive_names_blocked(self):
        for path in ("/data/telegram.json::$DATA", "/data/telegram.json:x", "/C:/Windows/win.ini"):
            self.assertHidden(path)

    def test_windows_short_names_blocked(self):
        names = [(self.base / "data" / "telegram.json", "/data/%s"),
                 (self.base / "data" / "repo-paths.json", "/data/%s"),
                 (self.base / "data" / "routines.local.json", "/data/%s"),
                 (self.base / "data" / "routine-state.local.json", "/data/%s"),
                 (self.base / "data" / "routine-prompts", "/data/%s/x.md"),
                 (self.base / "data" / "rooms-inbox", "/data/%s/request.md")]
        tried = 0
        for target, pattern in names:
            short = short_name(target)
            if short:
                tried += 1
                self.assertHidden(pattern % short)
        if not tried:
            self.skipTest("이 폴더에는 윈도우 짧은 이름(8.3)이 없습니다")

    def test_public_files_still_served(self):
        for path in ("/", "/app.js", "/styles.css", "/data/boot.js", "/data/live-state.json"):
            status, _ = self.srv.get(path)
            self.assertEqual(status, 200, path)


if __name__ == "__main__":
    unittest.main()
