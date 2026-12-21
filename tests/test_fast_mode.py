#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin 고속 모드(fast mode) 단위 + HTTP API 통합 테스트.

1) scripts/fast_mode.py: 기본값(꺼짐) · 켜기/끄기 · 프리셋/범위 검증 · 잘못된 입력 방어 ·
   UTF-8 원자 저장 · 간격 계산(하위 호환).
2) server.py 연결: run_cycle · LoopScheduler.tick 이 고속 모드일 때 짧은 간격으로 다음 실행을 잡고,
   끄면 원래 주기(sync_interval_min)로 돌아갑니다.
3) 실제 서버(GET/POST /api/fast-mode): 기본값 · 저장 · 400 입력 검증 · Origin 검사 ·
   스케줄러 nextAt 재계산 · 정적 파일 차단.
4) 화면 연결: index.html · app.js · styles.css 에 토글과 간격 선택이 실제로 연결돼 있는지.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(HERE))

import fast_mode  # noqa: E402
import server  # noqa: E402
import test_api  # noqa: E402

APP = (ROOT / "app.js").read_text(encoding="utf-8")
HTML = (ROOT / "index.html").read_text(encoding="utf-8")
CSS = (ROOT / "styles.css").read_text(encoding="utf-8")
NODE = shutil.which("node")


def js_function(name):
    """app.js 에서 맨 바깥 들여쓰기(2칸)의 함수 하나를 통째로 꺼냅니다."""
    match = re.search(r"\n  (function %s\(.*?\n  \})\r?\n" % re.escape(name), APP, re.S)
    if not match:
        raise AssertionError("app.js 에 함수가 없습니다: %s" % name)
    return match.group(1)


class FastModeUnitTest(unittest.TestCase):
    """scripts/fast_mode.py — 설정 검증 · 저장 · 간격 계산."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "fast-mode.json"

    def tearDown(self):
        self._tmp.cleanup()

    def test_defaults_are_off_and_backward_compatible(self):
        self.assertEqual(fast_mode.default_state(), {
            "schema": fast_mode.SCHEMA, "enabled": False,
            "interval_sec": fast_mode.DEFAULT_INTERVAL_SEC, "updatedAt": ""})
        self.assertEqual(fast_mode.read(self.path), fast_mode.default_state())
        # 파일이 깨져 있거나 이상한 값이어도 기본값(enabled=False · 60초)으로 읽습니다
        self.path.write_text("{broken", encoding="utf-8")
        self.assertEqual(fast_mode.read(self.path), fast_mode.default_state())
        self.path.write_text(json.dumps({"enabled": "yes", "interval_sec": "60"}), encoding="utf-8")
        self.assertEqual(fast_mode.read(self.path), fast_mode.default_state())
        self.path.write_text(json.dumps({"enabled": True, "interval_sec": 5}), encoding="utf-8")
        broken = fast_mode.read(self.path)
        self.assertIs(broken["enabled"], True)
        self.assertEqual(broken["interval_sec"], 60)
        # 고속 모드가 꺼져 있으면 일반 주기(sync_interval_min) 그대로입니다
        sch = {"sync_interval_min": 30}
        self.assertEqual(fast_mode.effective_interval_sec(sch, fast_mode.default_state()), 1800)
        self.assertEqual(fast_mode.normal_interval_sec({"sync_interval_min": 5}), 300)
        self.assertEqual(fast_mode.normal_interval_sec({"sync_interval_min": 9999}), 720 * 60)
        self.assertEqual(fast_mode.normal_interval_sec({"sync_interval_min": 1}), 5 * 60)
        self.assertEqual(fast_mode.normal_interval_sec(None), 30 * 60)
        self.assertEqual(fast_mode.normal_interval_sec({"sync_interval_min": "bad"}), 30 * 60)

    def test_write_read_roundtrip_utf8_atomic(self):
        state = {"enabled": True, "interval_sec": 180, "updatedAt": "한글시각"}
        fast_mode.write(self.path, state)
        raw = self.path.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        text = raw.decode("utf-8")
        self.assertIn("한글시각", text)                    # ensure_ascii=False 로 UTF-8 그대로 저장
        doc = json.loads(text)
        self.assertEqual(doc["schema"], fast_mode.SCHEMA)
        self.assertIs(doc["enabled"], True)
        self.assertEqual(doc["interval_sec"], 180)
        self.assertFalse((self.path.parent / (self.path.name + ".tmp")).exists())
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["fast-mode.json"])
        self.assertEqual(fast_mode.read(self.path), doc)

    def test_apply_update_toggles_and_validates(self):
        now = datetime(2026, 12, 21, 23, 0, 0, tzinfo=fast_mode.KST)
        cur = fast_mode.default_state()
        updated, changed = fast_mode.apply_update(cur, {"enabled": True, "interval_sec": 180}, now=now)
        self.assertIs(updated["enabled"], True)
        self.assertEqual(updated["interval_sec"], 180)
        self.assertEqual(changed, ["켬", "3분 간격"])
        self.assertEqual(updated["updatedAt"], now.isoformat(timespec="seconds"))
        self.assertIs(cur["enabled"], False)                # 원본은 그대로입니다
        # 같은 값을 다시 보내면 바뀐 것이 없습니다
        same, none_changed = fast_mode.apply_update(updated, {"enabled": True, "interval_sec": 180}, now=now)
        self.assertEqual(none_changed, [])
        self.assertEqual(same["enabled"], True)
        # 끄면 간격은 남아 있고 원래 주기로 돌아갑니다
        off, changed = fast_mode.apply_update(updated, {"enabled": False}, now=now)
        self.assertIs(off["enabled"], False)
        self.assertEqual(off["interval_sec"], 180)
        self.assertEqual(changed, ["껐음"])
        self.assertEqual(fast_mode.effective_interval_sec({"sync_interval_min": 30}, off), 1800)
        # 꺼진 상태에서 간격만 바꿔 둘 수 있습니다
        preset, changed = fast_mode.apply_update(cur, {"interval_sec": 300}, now=now)
        self.assertEqual(preset["interval_sec"], 300)
        self.assertIs(preset["enabled"], False)
        self.assertEqual(changed, ["5분 간격"])
        # 경계값과 프리셋은 받습니다
        for sec in (30, 60, 180, 300, 3600, 45):
            self.assertEqual(fast_mode.validate_interval(sec), sec)
            out, _ = fast_mode.apply_update(cur, {"interval_sec": sec}, now=now)
            self.assertEqual(out["interval_sec"], sec)

    def test_apply_update_rejects_bad_payloads(self):
        cur = fast_mode.default_state()
        bad_payloads = (
            None, [], "text", 60, {}, {"unknown": 1},
            {"enabled": "true"}, {"enabled": "true", "interval_sec": 60},
            {"enabled": 0}, {"enabled": 1}, {"enabled": None}, {"enabled": []},
            {"interval_sec": "60"}, {"interval_sec": 60.0}, {"interval_sec": True},
            {"interval_sec": None}, {"interval_sec": []},
            {"interval_sec": 0}, {"interval_sec": -60}, {"interval_sec": 29},
            {"interval_sec": 3601}, {"interval_sec": 9999},
            {"enabled": True, "interval_sec": 10},
        )
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    fast_mode.apply_update(cur, payload)
        self.assertEqual(cur, fast_mode.default_state())
        self.assertFalse(self.path.exists())

    def test_interval_labels_and_effective_interval(self):
        self.assertEqual(fast_mode.interval_label(60), "1분")
        self.assertEqual(fast_mode.interval_label(180), "3분")
        self.assertEqual(fast_mode.interval_label(300), "5분")
        self.assertEqual(fast_mode.interval_label(30), "30초")
        self.assertEqual(fast_mode.interval_label(45), "45초")
        sch = {"sync_interval_min": 30}
        self.assertEqual(fast_mode.effective_interval_sec(sch, {"enabled": True, "interval_sec": 60}), 60)
        self.assertEqual(fast_mode.effective_interval_sec(sch, {"enabled": True, "interval_sec": 300}), 300)
        # 켜져 있어도 저장된 간격이 잘못됐으면 일반 주기로 안전하게 돌아갑니다
        self.assertEqual(fast_mode.effective_interval_sec(sch, {"enabled": True, "interval_sec": 9999}), 1800)
        self.assertEqual(fast_mode.effective_interval_sec(sch, {"enabled": True, "interval_sec": True}), 1800)
        self.assertEqual(fast_mode.effective_interval_sec(sch, None), 1800)
        now = datetime(2026, 12, 21, 23, 0, 0, tzinfo=fast_mode.KST)
        self.assertEqual(fast_mode.next_at(now, sch, {"enabled": True, "interval_sec": 120}),
                         now + timedelta(seconds=120))
        self.assertEqual(fast_mode.next_at(now, sch, {"enabled": False, "interval_sec": 120}),
                         now + timedelta(minutes=30))


class ServerFastModeHookTest(unittest.TestCase):
    """server.py — run_cycle · LoopScheduler.tick 이 고속 모드를 따르는지."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._orig = (server.RUNTIME_FILE, server.LOGS_FILE, server.QUEUE_FILE,
                      server.FAST_MODE_FILE, server.jin_backup)
        server.RUNTIME_FILE = base / "runtime-state.json"
        server.LOGS_FILE = base / "server-logs.json"
        server.QUEUE_FILE = base / "command-queue.json"
        server.FAST_MODE_FILE = base / "fast-mode.json"
        server.jin_backup = None
        rt = server.runtime_default()
        rt["scheduler"]["enabled"] = True
        rt["scheduler"]["auto_stage_check"] = False
        rt["scheduler"]["sync_interval_min"] = 30
        rt["scheduler"]["nextAt"] = ""
        server.write_json(server.RUNTIME_FILE, rt)
        server.write_json(server.LOGS_FILE, {"schema": "jin-server-logs/1", "logs": []})

    def tearDown(self):
        (server.RUNTIME_FILE, server.LOGS_FILE, server.QUEUE_FILE,
         server.FAST_MODE_FILE, server.jin_backup) = self._orig
        self._tmp.cleanup()

    def _next_at(self):
        rt = server.read_json(server.RUNTIME_FILE, {})
        return datetime.fromisoformat(rt["scheduler"]["nextAt"])

    def _run_cycle(self):
        with patch.object(server, "_begin_sync", return_value=False):
            return server.run_cycle("auto")

    def test_run_cycle_uses_fast_interval_and_reverts(self):
        before = datetime.now(server.KST)
        self._run_cycle()
        after = datetime.now(server.KST)
        normal = self._next_at()
        self.assertGreaterEqual(normal, before + timedelta(minutes=29))
        self.assertLessEqual(normal, after + timedelta(minutes=31))

        fast_mode.write(server.FAST_MODE_FILE, {"enabled": True, "interval_sec": 60})
        before = datetime.now(server.KST)
        result = self._run_cycle()
        after = datetime.now(server.KST)
        fast_next = self._next_at()
        self.assertGreaterEqual(fast_next, before + timedelta(seconds=50))
        self.assertLessEqual(fast_next, after + timedelta(seconds=70))
        self.assertEqual(result["scheduler"]["nextAt"], fast_next.isoformat(timespec="seconds"))

        # 끄면 다시 일반 주기(sync_interval_min)로 돌아갑니다
        fast_mode.write(server.FAST_MODE_FILE, {"enabled": False, "interval_sec": 60})
        before = datetime.now(server.KST)
        self._run_cycle()
        after = datetime.now(server.KST)
        reverted = self._next_at()
        self.assertGreaterEqual(reverted, before + timedelta(minutes=29))
        self.assertLessEqual(reverted, after + timedelta(minutes=31))

    def test_tick_schedules_and_pulls_forward_for_fast_mode(self):
        fast_mode.write(server.FAST_MODE_FILE, {"enabled": True, "interval_sec": 180})
        # nextAt 이 비어 있으면 고속 간격으로 새로 잡습니다 (사이클은 아직 돌지 않음)
        with patch.object(server, "run_cycle") as mocked:
            server.SCHEDULER.tick()
            mocked.assert_not_called()
        scheduled = self._next_at()
        delta = (scheduled - datetime.now(server.KST)).total_seconds()
        self.assertGreaterEqual(delta, 165)
        self.assertLessEqual(delta, 195)
        # 일반 주기로 멀리 잡혀 있던 다음 실행도 고속 모드면 짧은 간격으로 당깁니다
        with server.STATE_LOCK:
            rt = server.load_runtime()
            rt["scheduler"]["nextAt"] = (datetime.now(server.KST) + timedelta(minutes=30)).isoformat(timespec="seconds")
            server.write_json(server.RUNTIME_FILE, rt)
        server.SCHEDULER.tick()
        pulled = self._next_at()
        delta = (pulled - datetime.now(server.KST)).total_seconds()
        self.assertGreaterEqual(delta, 165)
        self.assertLessEqual(delta, 195)
        # 시간이 되면 고속 간격 그대로 auto 사이클을 부릅니다
        with server.STATE_LOCK:
            rt = server.load_runtime()
            rt["scheduler"]["nextAt"] = (datetime.now(server.KST) - timedelta(seconds=1)).isoformat(timespec="seconds")
            server.write_json(server.RUNTIME_FILE, rt)
        with patch.object(server, "run_cycle") as mocked:
            server.SCHEDULER.tick()
            mocked.assert_called_once_with("auto")

    def test_tick_backward_compatible_when_off_or_disabled(self):
        # 고속 모드가 없으면 기존처럼 30분 뒤로 잡습니다
        with patch.object(server, "run_cycle") as mocked:
            server.SCHEDULER.tick()
            mocked.assert_not_called()
        scheduled = self._next_at()
        delta = (scheduled - datetime.now(server.KST)).total_seconds()
        self.assertGreaterEqual(delta, 29 * 60 - 10)
        self.assertLessEqual(delta, 31 * 60 + 10)
        # 스케줄러를 끄면 nextAt 을 건드리지 않고 사이클도 돌지 않습니다
        with server.STATE_LOCK:
            rt = server.load_runtime()
            rt["scheduler"]["enabled"] = False
            rt["scheduler"]["nextAt"] = ""
            server.write_json(server.RUNTIME_FILE, rt)
        fast_mode.write(server.FAST_MODE_FILE, {"enabled": True, "interval_sec": 60})
        with patch.object(server, "run_cycle") as mocked:
            server.SCHEDULER.tick()
            mocked.assert_not_called()
        rt = server.read_json(server.RUNTIME_FILE, {})
        self.assertEqual(rt["scheduler"]["nextAt"], "")


class FastModeApiTest(unittest.TestCase):
    """실제 서버를 임시 사본에서 띄워 GET/POST /api/fast-mode 를 HTTP 로 확인."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = test_api.make_copy(Path(cls._tmp.name))
        cls.srv = test_api.ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls._tmp.cleanup()

    def setUp(self):
        # 각 시험은 꺼진 기본값(스케줄러 · 고속 모드 모두 꺼짐)에서 시작합니다
        status, doc = self.srv.json("/api/scheduler", "POST", {"enabled": False})
        self.assertEqual(status, 200, doc)
        status, doc = self.srv.json("/api/fast-mode", "POST", {"enabled": False, "interval_sec": 60})
        self.assertEqual(status, 200, doc)

    def state(self):
        status, doc = self.srv.json("/api/fast-mode")
        self.assertEqual(status, 200, doc)
        return doc

    def delta_from_now(self, value):
        return (datetime.fromisoformat(value) - datetime.now(server.KST)).total_seconds()

    def test_get_defaults_and_post_roundtrip(self):
        doc = self.state()
        self.assertIs(doc["ok"], True)
        self.assertIs(doc["enabled"], False)
        self.assertEqual(doc["interval_sec"], 60)
        self.assertEqual(doc["presets"], [60, 180, 300])
        self.assertEqual(doc["min_sec"], 30)
        self.assertEqual(doc["max_sec"], 3600)
        self.assertEqual(doc["loop_interval_sec"], 1800)
        self.assertEqual(doc["effective_interval_sec"], 1800)
        self.assertIs(doc["scheduler_enabled"], False)

        status, doc = self.srv.json("/api/fast-mode", "POST", {"enabled": True, "interval_sec": 180})
        self.assertEqual(status, 200, doc)
        self.assertIs(doc["enabled"], True)
        self.assertEqual(doc["interval_sec"], 180)
        self.assertEqual(doc["interval_label"], "3분")
        self.assertEqual(doc["effective_interval_sec"], 180)
        self.assertEqual(doc["effective_interval_label"], "3분")
        self.assertEqual(doc["changed"], ["켬", "3분 간격"])
        self.assertTrue(doc["updatedAt"])
        again = self.state()
        self.assertIs(again["enabled"], True)
        self.assertEqual(again["interval_sec"], 180)
        self.assertEqual(again["effective_interval_sec"], 180)

        path = self.base / "data" / "fast-mode.json"
        self.assertTrue(path.is_file())
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertIs(saved["enabled"], True)
        self.assertEqual(saved["interval_sec"], 180)
        self.assertFalse((path.parent / (path.name + ".tmp")).exists())

    def test_bad_inputs_return_400_and_leave_state(self):
        status, doc = self.srv.json("/api/fast-mode", "POST", {"enabled": True, "interval_sec": 60})
        self.assertEqual(status, 200, doc)
        bad_bodies = (
            {}, {"unknown": 1}, {"enabled": "yes"}, {"enabled": 1}, {"enabled": None},
            {"interval_sec": "60"}, {"interval_sec": 60.0}, {"interval_sec": True},
            {"interval_sec": None}, {"interval_sec": []}, {"interval_sec": 0},
            {"interval_sec": -60}, {"interval_sec": 29}, {"interval_sec": 3601},
            {"enabled": True, "interval_sec": 10}, {"enabled": False, "interval_sec": "300"},
        )
        for body in bad_bodies:
            with self.subTest(body=body):
                status, doc = self.srv.json("/api/fast-mode", "POST", body)
                self.assertEqual(status, 400, doc)
                self.assertIs(doc["ok"], False)
        # JSON 객체가 아닌 본문도 400
        status, _ = self.srv.json("/api/fast-mode", "POST", "not-an-object")
        self.assertEqual(status, 400)
        doc = self.state()
        self.assertIs(doc["enabled"], True)
        self.assertEqual(doc["interval_sec"], 60)

    def test_scheduler_next_at_follows_fast_mode(self):
        status, doc = self.srv.json("/api/scheduler", "POST", {"enabled": True, "sync_interval_min": 30})
        self.assertEqual(status, 200, doc)
        self.assertGreaterEqual(self.delta_from_now(doc["scheduler"]["nextAt"]), 29 * 60)

        status, doc = self.srv.json("/api/fast-mode", "POST", {"enabled": True, "interval_sec": 120})
        self.assertEqual(status, 200, doc)
        self.assertGreaterEqual(self.delta_from_now(doc["nextAt"]), 105)
        self.assertLessEqual(self.delta_from_now(doc["nextAt"]), 135)
        status, sch = self.srv.json("/api/scheduler")
        self.assertEqual(status, 200)
        self.assertEqual(sch["scheduler"]["nextAt"], doc["nextAt"])
        self.assertEqual(sch["scheduler"]["sync_interval_min"], 30)
        self.assertIs(sch["scheduler"]["enabled"], True)

        # 켜져 있는 채로 간격만 바꾸면 다음 실행도 새 간격으로 다시 잡습니다
        status, doc = self.srv.json("/api/fast-mode", "POST", {"interval_sec": 300})
        self.assertEqual(status, 200, doc)
        self.assertGreaterEqual(self.delta_from_now(doc["nextAt"]), 285)
        self.assertLessEqual(self.delta_from_now(doc["nextAt"]), 315)
        self.assertEqual(doc["changed"], ["5분 간격"])

        # 끄면 원래 주기(30분)로 복귀합니다
        status, doc = self.srv.json("/api/fast-mode", "POST", {"enabled": False})
        self.assertEqual(status, 200, doc)
        self.assertIs(doc["enabled"], False)
        self.assertEqual(doc["effective_interval_sec"], 1800)
        self.assertGreaterEqual(self.delta_from_now(doc["nextAt"]), 1790)
        self.assertLessEqual(self.delta_from_now(doc["nextAt"]), 1810)

        # 스케줄러 주기를 바꿔도 고속 모드가 켜져 있으면 짧은 간격을 유지합니다
        self.srv.json("/api/fast-mode", "POST", {"enabled": True, "interval_sec": 180})
        status, sch = self.srv.json("/api/scheduler", "POST", {"sync_interval_min": 60})
        self.assertEqual(status, 200, sch)
        self.assertGreaterEqual(self.delta_from_now(sch["scheduler"]["nextAt"]), 165)
        self.assertLessEqual(self.delta_from_now(sch["scheduler"]["nextAt"]), 195)
        self.srv.json("/api/scheduler", "POST", {"enabled": False})

    def test_origin_and_content_type_guard(self):
        status, doc = self.srv.json("/api/fast-mode", headers={"Origin": "http://evil.example"})
        self.assertEqual(status, 403, doc)
        status, doc = self.srv.json("/api/fast-mode", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 403, doc)
        status, doc = self.srv.json("/api/fast-mode", "POST", {"enabled": True},
                                    headers={"Origin": "http://evil.example"})
        self.assertEqual(status, 403, doc)
        self.assertIs(self.state()["enabled"], False)
        status, doc = self.srv.json("/api/fast-mode", "POST", {"enabled": True},
                                    headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 403, doc)
        status, doc = self.srv.json("/api/fast-mode", "POST", {"enabled": True},
                                    headers={"Content-Type": "text/plain"})
        self.assertEqual(status, 415, doc)
        self.assertIs(self.state()["enabled"], False)

    def test_saved_file_is_not_served_statically(self):
        self.srv.json("/api/fast-mode", "POST", {"enabled": True, "interval_sec": 300})
        self.assertTrue((self.base / "data" / "fast-mode.json").is_file())
        for path in ("/data/fast-mode.json", "/data/Fast-Mode.json", "/data/fast-mode.json."):
            status, raw = self.srv.get(path)
            self.assertIn(status, (403, 404), (path, status))
            self.assertNotIn(b"interval_sec", raw, path)


class FastModeScreenWiringTest(unittest.TestCase):
    """app.js · index.html · styles.css — 토글과 간격 선택이 실제로 연결돼 있는지."""

    def test_header_controls_exist_in_html(self):
        for marker in ('id="fast-mode"', 'id="fast-toggle"', 'data-act="fast-toggle"',
                       'id="fast-interval"', 'data-act="fast-interval"',
                       '<option value="60">1분</option>', '<option value="180">3분</option>',
                       '<option value="300">5분</option>', '⚡'):
            self.assertIn(marker, HTML)
        self.assertIn('role="switch"', HTML)

    def test_app_wires_toggle_interval_and_loading(self):
        for marker in ("function bkRenderFastBadge()", "function bkLoadFastMode()",
                       "function bkFastToggle()", "function bkFastInterval(sec)",
                       "case 'fast-toggle': bkFastToggle(); break;",
                       "if (act === 'fast-interval')", "bkLoadFastMode();",
                       "'/api/fast-mode'", 'data-act="fast-toggle"', 'data-act="fast-interval"',
                       "bkFastModeNote()", "고속 모드"):
            self.assertIn(marker, APP)
        self.assertIn("if (Date.now() - BK.fastModeAt >= 30000) bkLoadFastMode();", APP)

    def test_fast_mode_is_pc_only_not_in_phone_view_allow_list(self):
        m = re.search(r"var VIEW_ACTS = \{(.*?)\};", APP, re.S)
        self.assertIsNotNone(m)
        self.assertNotIn("fast-toggle", m.group(1))
        self.assertNotIn("fast-interval", m.group(1))
        self.assertIn('body[data-view="1"] .fast-mode{display:none}', CSS)

    def test_styles_exist(self):
        for marker in (".fast-mode", ".fast-toggle", ".fast-select", ".fast-row", ".fast-row-select"):
            self.assertIn(marker, CSS)


@unittest.skipUnless(NODE, "node 가 없어 화면 함수 실행 검사는 건너뜁니다")
class FastModeJsHelpersTest(unittest.TestCase):
    """app.js 의 고속 모드 도우미(bkFastLabel · bkFastOptionsHtml · bkFastModeNote · bkRenderFastBadge)를 node 로 실행."""

    @classmethod
    def setUpClass(cls):
        lines = [
            "var BK = { state: 'server', viewOnly: false, fastModeAt: 0, fastModeBusy: false,",
            "  fastMode: { enabled: false, interval_sec: 60, presets: [60, 180, 300],",
            "    effective_interval_sec: 1800, loop_interval_sec: 1800, nextAt: '' } };",
            "var document = { createElement: function () { return { value: '', textContent: '' }; } };",
            "var nodes = {",
            "  'fast-mode': { hidden: true, attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; } },",
            "  'fast-toggle': { attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; } },",
            "  'fast-state': { textContent: '' },",
            "  'fast-interval': { value: '', disabled: false, attrs: {},",
            "    options: [{ value: '60' }, { value: '180' }, { value: '300' }], appended: [],",
            "    appendChild: function (o) { this.appended.push(o); this.options.push(o); },",
            "    setAttribute: function (k, v) { this.attrs[k] = v; } },",
            "};",
            "function el(id) { return nodes[id] || null; }",
            "function esc(s) { return String(s); }",
            "function bkSchedDoc() { return { enabled: true }; }",
            js_function("bkFastMode"),
            js_function("bkFastLabel"),
            js_function("bkFastPresets"),
            js_function("bkFastOptionsHtml"),
            js_function("bkFastModeNote"),
            js_function("bkRenderFastBadge"),
            "var out = {};",
            "out.label60 = bkFastLabel(60); out.label180 = bkFastLabel(180); out.label45 = bkFastLabel(45);",
            "out.opts60 = bkFastOptionsHtml();",
            "out.noteOff = bkFastModeNote();",
            "BK.fastMode = { enabled: true, interval_sec: 180, presets: [60, 180, 300],",
            "  effective_interval_sec: 180, loop_interval_sec: 1800, nextAt: '2026-12-21T23:30:00+09:00' };",
            "out.noteOn = bkFastModeNote();",
            "out.optsOn = bkFastOptionsHtml();",
            "bkRenderFastBadge();",
            "out.hidden = nodes['fast-mode'].hidden; out.state = nodes['fast-mode'].attrs['data-state'];",
            "out.checked = nodes['fast-toggle'].attrs['aria-checked'];",
            "out.stateText = nodes['fast-state'].textContent;",
            "out.selValue = nodes['fast-interval'].value; out.selDisabled = nodes['fast-interval'].disabled;",
            "BK.fastMode = { enabled: false, interval_sec: 300, presets: [60, 180, 300],",
            "  effective_interval_sec: 1800, loop_interval_sec: 1800, nextAt: '' };",
            "bkRenderFastBadge();",
            "out.offChecked = nodes['fast-toggle'].attrs['aria-checked'];",
            "out.offText = nodes['fast-state'].textContent; out.offSel = nodes['fast-interval'].value;",
            "BK.state = 'static';",
            "bkRenderFastBadge();",
            "out.staticHidden = nodes['fast-mode'].hidden;",
            "process.stdout.write(JSON.stringify(out));",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.js"
            path.write_text("\n".join(lines), encoding="utf-8")
            done = subprocess.run([NODE, str(path)], capture_output=True, timeout=60)
        if done.returncode != 0:
            raise AssertionError(done.stderr.decode("utf-8", "replace"))
        cls.out = json.loads(done.stdout.decode("utf-8"))

    def test_labels_and_options(self):
        self.assertEqual(self.out["label60"], "1분")
        self.assertEqual(self.out["label180"], "3분")
        self.assertEqual(self.out["label45"], "45초")
        self.assertIn('<option value="60" selected>1분</option>', self.out["opts60"])
        self.assertIn('<option value="180" selected>3분</option>', self.out["optsOn"])
        self.assertNotIn('<option value="60" selected>', self.out["optsOn"])
        self.assertIn('<option value="300">5분</option>', self.out["optsOn"])

    def test_notes_show_current_and_original_interval(self):
        self.assertIn("켜면 1분", self.out["noteOff"])
        self.assertIn("30분 주기로 돌아갑니다", self.out["noteOff"])
        self.assertIn("3분마다 반복 중", self.out["noteOn"])
        self.assertIn("23:30", self.out["noteOn"])

    def test_badge_reflects_on_off_and_static(self):
        self.assertIs(self.out["hidden"], False)
        self.assertEqual(self.out["state"], "on")
        self.assertEqual(self.out["checked"], "true")
        self.assertEqual(self.out["stateText"], "ON · 3분")
        self.assertEqual(self.out["selValue"], "180")
        self.assertIs(self.out["selDisabled"], False)
        self.assertEqual(self.out["offChecked"], "false")
        self.assertEqual(self.out["offText"], "OFF")
        self.assertEqual(self.out["offSel"], "300")
        self.assertIs(self.out["staticHidden"], True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
