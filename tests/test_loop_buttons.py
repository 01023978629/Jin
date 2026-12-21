#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin — 일별 루프의 단계 버튼과, 새로 모은 데이터를 화면이 따라가는지 확인합니다.

1) LIVE 화면의 단계 버튼은 단계마다 실제로 있는 동작 하나에 이어집니다.
   보기 · 이동뿐인 단계만 휴대폰 보기(보기 전용)에서 통과합니다.
2) 서버는 /api/queue 에 LIVE 파일의 도장(liveAt)을 실어 보내고, 파일이 바뀌면 도장도 바뀝니다.
3) 화면은 새 LIVE 파일을 쓸 때 대표님이 바꿔 둔 설정 · 내린 지시를 이어 붙입니다.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import server  # noqa: E402
import test_api  # noqa: E402

APP = (ROOT / "app.js").read_text(encoding="utf-8")
NODE = shutil.which("node")


def js_function(name):
    """app.js 에서 맨 바깥 들여쓰기(2칸)의 함수 하나를 통째로 꺼냅니다."""
    m = re.search(r"\n  (function %s\(.*?\n  \})\r?\n" % re.escape(name), APP, re.S)
    if not m:
        raise AssertionError("app.js 에 함수가 없습니다: %s" % name)
    return m.group(1)


def view_acts():
    m = re.search(r"var VIEW_ACTS = \{(.*?)\};", APP, re.S)
    return set(re.findall(r"'([a-z0-9-]+)':\s*1", m.group(1)))


class LiveStampUnitTest(unittest.TestCase):
    """server.live_stamp — 파일을 읽지 않고도 '바뀌었는지' 를 알 수 있어야 합니다."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.live = Path(self._tmp.name) / "live-state.json"
        self._orig = server.live_file
        server.live_file = lambda: self.live

    def tearDown(self):
        server.live_file = self._orig
        self._tmp.cleanup()

    def test_missing_file_gives_empty_stamp(self):
        self.assertEqual(server.live_stamp(), "")

    def test_same_file_gives_same_stamp(self):
        self.live.write_text('{"a": 1}', encoding="utf-8")
        first = server.live_stamp()
        self.assertRegex(first, r"^\d+-\d+$")
        self.live.read_text(encoding="utf-8")          # 읽기만 해서는 바뀌지 않습니다
        self.assertEqual(server.live_stamp(), first)

    def test_new_content_changes_the_stamp(self):
        self.live.write_text('{"a": 1}', encoding="utf-8")
        first = server.live_stamp()
        self.live.write_text('{"a": 1, "b": 2}', encoding="utf-8")
        self.assertNotEqual(server.live_stamp(), first)

    def test_same_size_rewrite_changes_the_stamp(self):
        self.live.write_text('{"a": 1}', encoding="utf-8")
        st = self.live.stat()
        first = server.live_stamp()
        self.live.write_text('{"a": 2}', encoding="utf-8")   # 크기는 같고 내용만 다릅니다
        os.utime(self.live, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
        self.assertNotEqual(server.live_stamp(), first)


class QueueCarriesLiveStampTest(unittest.TestCase):
    """실제 서버 — 화면이 2.5초마다 받는 /api/queue 에 도장이 실려 옵니다."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls._tmp.name)
        test_api.make_copy(cls.base)
        cls.srv = test_api.ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls._tmp.cleanup()

    def stamp(self):
        status, doc = self.srv.json("/api/queue")
        self.assertEqual(status, 200)
        self.assertIn("liveAt", doc)
        return doc["liveAt"]

    def test_stamp_follows_the_live_file(self):
        repo_file = self.base / "data" / "live-state.json"
        first = self.stamp()
        self.assertRegex(first, r"^\d+-\d+$")
        self.assertEqual(self.stamp(), first)                 # 그대로면 도장도 그대로

        state = json.loads(repo_file.read_text(encoding="utf-8"))
        state["live"]["generatedLabel"] = "check-1"
        repo_file.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        second = self.stamp()
        self.assertNotEqual(second, first)                    # 파일이 바뀌면 도장이 바뀝니다

        # 이 PC 의 동기화 결과(live-state.local.json)가 생기면 그 파일을 따라갑니다
        local_file = self.base / "data" / "live-state.local.json"
        state["live"]["generatedLabel"] = "check-2-local"
        local_file.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        try:
            third = self.stamp()
            st = local_file.stat()
            self.assertEqual(third, "%d-%d" % (st.st_mtime_ns, st.st_size))
            self.assertNotEqual(third, second)
            status, served = self.srv.json("/data/live-state.json")
            self.assertEqual(status, 200)
            self.assertEqual(served["live"]["generatedLabel"], "check-2-local")
        finally:
            local_file.unlink()


class ScreenStepButtonsTest(unittest.TestCase):
    """app.js — LIVE 의 단계 버튼이 표시만 바꾸지 않고 실제 동작에 이어지는지."""

    def step_table(self):
        m = re.search(r"var STEP_LIVE = \{(.*?)\};", APP, re.S)
        self.assertIsNotNone(m, "STEP_LIVE")
        rows = re.findall(r"(\d):\s*\{\s*label:\s*'([^']+)',\s*icon:\s*'[a-z]+',\s*view:\s*(true|false)\s*\}",
                          m.group(1))
        return {int(n): (label, view == "true") for n, label, view in rows}

    def test_each_of_the_five_steps_has_a_button(self):
        table = self.step_table()
        self.assertEqual(sorted(table), [1, 2, 3, 4, 5])
        labels = [table[n][0] for n in sorted(table)]
        self.assertEqual(len(set(labels)), 5)

    def test_buttons_lead_to_features_that_exist(self):
        body = js_function("stepLiveRun")
        first = body.split("if (n === 1) {", 1)[1].split("if (n === 2)", 1)[0]
        self.assertIn("bkSync();", first)
        self.assertIn("if (BK.busy) { toast(", first)            # 이미 도는 중이면 조용히 넘기지 않고 알립니다
        self.assertIn("if (n === 2) { bkDoctorOpen(); return; }", body)
        self.assertIn("go('team');", body)
        self.assertIn("go('outputs', {", body)
        self.assertIn("if (n === 5) { bkSchedRun(); return; }", body)
        for name in ("bkSync", "bkDoctorOpen", "bkSchedRun", "go"):
            js_function(name)                                  # 없으면 여기서 실패합니다

    def test_only_looking_steps_pass_in_phone_view(self):
        table = self.step_table()
        self.assertEqual({n for n, (_, view) in table.items() if view}, {2, 4})
        acts = view_acts()
        self.assertIn("step-view", acts)
        self.assertNotIn("step-run", acts)                     # 동기화 · 지시 · 루프 돌리기는 PC 에서만
        self.assertNotIn("task-rerun", acts)
        # 버튼은 view 표시에 따라 갈리고, 'step-view' 는 view 로 표시된 단계만 실행합니다
        self.assertIn("data-act=\"' + (a.view ? 'step-view' : 'step-run') + '\"", js_function("stepLiveButton"))
        self.assertIn("if (va && va.view) stepLiveRun(vn);", APP)

    def test_demo_keeps_its_own_buttons(self):
        self.assertIn("function stepLive(n) { return MODE === 'live' ? (STEP_LIVE[n] || null) : null; }", APP)
        self.assertIn("if (stepLive(n)) { stepLiveRun(n); return; }", js_function("runStep"))
        self.assertIn('data-act="task-rerun"', APP)            # 데모의 재실행 버튼은 그대로 있습니다


class ScreenFollowsNewDataTest(unittest.TestCase):
    """app.js — 서버가 LIVE 파일을 새로 만들면 화면이 따라가는 길이 이어져 있는지."""

    def test_saved_copy_remembers_which_file_it_came_from(self):
        self.assertIn("base: BASE_SIG,", js_function("persist"))
        self.assertIn("if (MODE === 'live' && saved.base !== BASE_SIG) st = carryOwn(st, base);",
                      js_function("loadState"))

    def test_queue_poll_hands_over_the_stamp(self):
        self.assertIn("bkLiveCatchUp(doc.liveAt);", js_function("bkLoadQueue"))
        self.assertIn('"liveAt": live_stamp(),', (ROOT / "server.py").read_text(encoding="utf-8"))

    def test_catch_up_waits_and_skips_when_it_should(self):
        body = js_function("bkLiveCatchUp")
        self.assertIn("if (MODE !== 'live' || !stamp) return;", body)             # 데모는 건드리지 않습니다
        self.assertIn("if (!BK.livePending || BK.busy || BK.liveBusy) return;", body)
        self.assertIn("if (!sheet.hidden || bkTyping()) return;", body)           # 시트 · 글쓰기 중에는 미룹니다
        self.assertIn("if (baseSig(state) === BASE_SIG) { BK.livePending = false; return; }", body)
        self.assertIn("if (BK.liveFails >= 3)", body)                             # 못 읽으면 계속 조르지 않습니다

    def test_every_reload_path_carries_user_settings(self):
        self.assertIn("S = carryOwn(prev, JSON.parse(JSON.stringify(DEMO)));", js_function("bkUseLive"))
        self.assertIn("bkUseLive(state);", js_function("bkReloadLive"))
        self.assertIn("S = carryOwn(prev, JSON.parse(JSON.stringify(DEMO)));", js_function("refreshLive"))


@unittest.skipUnless(NODE, "PC 진단 화면 검사에 Node.js가 필요합니다")
class DoctorRefreshTest(unittest.TestCase):
    def test_failure_then_retry(self):
        functions = ("bkLoadDoctor", "bkRenderDoctor", "bkDoctorRow", "bkDoctorBadge")
        script = "\n".join(js_function(name) for name in functions) + """
const assert = require('node:assert/strict');
const host = {}, button = {};
const document = {querySelector: () => button};
const el = () => host, bkClock = () => '', esc = String, icon = () => '';
const bkRenderSched = () => {};
const BK = {state: 'server', doctor: {summary: {ok: 1}}};
let bkJson = () => Promise.reject(new Error('offline'));
async function check() {
  const pending = bkLoadDoctor(true);
  assert.equal(bkLoadDoctor(true), pending);
  assert.equal(button.disabled, true);
  await pending;
  assert.equal(button.disabled, false);
  assert.equal(BK.doctor, null);
  assert.match(host.innerHTML, /role="alert"/);
  assert.match(bkDoctorBadge(), /조회 실패/);

  const row = {id: 'disk', label: 'disk', status: 'warn', usedPct: 95};
  bkJson = async () => ({__status: 200, ok: false, summary: {warn: 1, fail: 1},
                         checks: [row, {id: 'guard', label: 'guard', status: 'fail'}]});
  await bkLoadDoctor(true);
  assert.match(host.innerHTML, /width:95%/);
  assert.match(bkDoctorBadge(), /실패 1/);
  assert.doesNotMatch(host.innerHTML, /role="alert"/);
  assert.doesNotMatch(bkDoctorRow({...row, usedPct: null}), /doc-meter/);
  bkJson = async () => ({__status: 200, summary: {}, checks: [null]});
  await bkLoadDoctor(true);
  assert.match(host.innerHTML, /role="alert"/);
  assert.doesNotMatch(host.innerHTML, /doc-meter/);
}
check().catch(error => { console.error(error); process.exitCode = 1; });
"""
        result = subprocess.run([NODE, "-"], input=script.encode("utf-8"), capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))


@unittest.skipUnless(NODE, "node 가 없어 화면 함수 실행 검사는 건너뜁니다")
class CarryOverBehaviourTest(unittest.TestCase):
    """app.js 의 baseSig · carryOwn 을 node 로 실제로 돌려 봅니다 (두 함수는 화면 없이도 도는 계산입니다)."""

    PREV = {
        "settings": {
            "weekStrip": False,
            "notify": {"start": False, "approve": True},
            "loop": {"enabled": False, "rounds": 3},
            "schedule": [{"n": 1, "start": "01:30", "on": False}, {"n": 2, "start": "07:00", "on": True}],
            "autonomy": [{"id": "lead", "mode": "ask"}, {"id": "gone", "mode": "auto"}],
            "limit": {"threshold": 55, "autoSwitch": False},
            "pausedTeams": ["promo", "gone"],
        },
        "teams": [{"id": "lead"}, {"id": "promo"}, {"id": "gone"}],
        "loops": {"2026-12-15": {"old": True}},
        "queue": [{"id": "rep-1", "origin": "rep", "text": "mine"},
                  {"id": "sys-1", "origin": "system", "text": "old system"},
                  {"id": "rep-2", "origin": "rep", "text": "also in new"}],
        "shifts": [{"at": "09:00", "text": "a"}, {"at": "10:00", "text": "b"}],
    }
    NEXT = {
        "settings": {
            "weekStrip": True,
            "notify": {"start": True, "approve": True},
            "schedule": [{"n": 1, "start": "00:00", "on": True}, {"n": 2, "start": "06:17", "on": True}],
            "autonomy": [{"id": "lead", "mode": "auto"}, {"id": "promo", "mode": "auto"}],
            "limit": {"threshold": 70, "autoSwitch": True},
        },
        "teams": [{"id": "lead"}, {"id": "promo"}],
        "loops": {"2026-12-16": {"new": True}},
        "queue": [{"id": "rep-2", "origin": "rep", "text": "from new"},
                  {"id": "sys-9", "origin": "system", "text": "new system"}],
        "shifts": [{"at": "10:00", "text": "b"}, {"at": "11:00", "text": "c"}],
    }

    @classmethod
    def setUpClass(cls):
        script = "\n".join([
            js_function("baseSig"),
            js_function("carryOwn"),
            "var prev = %s;" % json.dumps(cls.PREV),
            "var next = %s;" % json.dumps(cls.NEXT),
            "var sigA = baseSig(next), sigA2 = baseSig(JSON.parse(JSON.stringify(next)));",
            "var changed = JSON.parse(JSON.stringify(next)); changed.loops['2026-12-16'].new = false;",
            "var out = { sigA: sigA, sigA2: sigA2, sigB: baseSig(changed), sigNone: baseSig(undefined),",
            "  merged: carryOwn(prev, JSON.parse(JSON.stringify(next))),",
            "  noPrev: carryOwn(null, JSON.parse(JSON.stringify(next))) };",
            "process.stdout.write(JSON.stringify(out));",
        ])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "carry.js"
            path.write_text(script, encoding="utf-8")
            done = subprocess.run([NODE, str(path)], capture_output=True, timeout=60)
        if done.returncode != 0:
            raise AssertionError(done.stderr.decode("utf-8", "replace"))
        cls.out = json.loads(done.stdout.decode("utf-8"))
        cls.merged = cls.out["merged"]

    def test_stamp_tells_files_apart(self):
        self.assertEqual(self.out["sigA"], self.out["sigA2"])       # 같은 내용이면 같은 도장
        self.assertNotEqual(self.out["sigA"], self.out["sigB"])     # 한 글자만 달라도 다른 도장
        self.assertIsInstance(self.out["sigNone"], str)             # 빈 값에도 멈추지 않습니다

    def test_data_comes_from_the_new_file(self):
        self.assertEqual(self.merged["loops"], self.NEXT["loops"])
        self.assertEqual(self.merged["teams"], self.NEXT["teams"])

    def test_settings_the_user_changed_are_kept(self):
        s = self.merged["settings"]
        self.assertIs(s["weekStrip"], False)
        self.assertEqual(s["notify"], {"start": False, "approve": True})
        self.assertEqual(s["loop"], {"enabled": False, "rounds": 3})
        self.assertEqual(s["schedule"], [{"n": 1, "start": "01:30", "on": False},
                                         {"n": 2, "start": "07:00", "on": True}])
        self.assertEqual(s["limit"], {"threshold": 55, "autoSwitch": False})
        modes = {row["id"]: row["mode"] for row in s["autonomy"]}
        self.assertEqual(modes, {"lead": "ask", "promo": "auto"})   # 새 파일에 없는 팀은 생기지 않습니다

    def test_paused_teams_keep_only_teams_that_still_exist(self):
        self.assertEqual(self.merged["settings"]["pausedTeams"], ["promo"])

    def test_own_orders_are_kept_without_doubles(self):
        ids = [q["id"] for q in self.merged["queue"]]
        self.assertEqual(ids, ["rep-1", "rep-2", "sys-9"])          # 내린 지시는 남고, 옛 자동 항목은 빠집니다
        texts = {q["id"]: q["text"] for q in self.merged["queue"]}
        self.assertEqual(texts["rep-2"], "from new")                # 양쪽에 있으면 새 파일 것을 씁니다

    def test_shift_notes_are_joined_once(self):
        self.assertEqual([s["text"] for s in self.merged["shifts"]], ["a", "b", "c"])

    def test_first_open_uses_the_new_file_as_is(self):
        self.assertEqual(self.out["noPrev"], self.NEXT)


if __name__ == "__main__":
    unittest.main(verbosity=2)
