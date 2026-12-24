#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin — 화면에서 바꾼 것이 서버의 실제 동작으로 이어지는지 확인합니다.

1) 설정 화면의 5단계 시간표(시작 시각 · 켜기/끄기)를 서버의 24시 루프가 그대로 따릅니다.
2) AI 팀 상세의 [일시정지] 는 서버가 새 지시를 그 팀에 맡기지 않게 합니다.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import build_live_state
from test_loop_buttons import NODE, js_function
import server  # noqa: E402
import test_api  # noqa: E402

LIVE_SCHEDULE = [
    {"n": 1, "on": True, "start": "00:00"},
    {"n": 2, "on": True, "start": "06:00"},
    {"n": 3, "on": True, "start": "09:00"},
    {"n": 4, "on": True, "start": "18:00"},
    {"n": 5, "on": True, "start": "21:00"},
]


def at(hhmm):
    h, m = hhmm.split(":")
    return datetime(2026, 12, 16, int(h), int(m), tzinfo=server.KST)


class UnitBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        live = base / "live-state.json"
        paths = patch.multiple(server, QUEUE_FILE=base / "command-queue.json",
                               RUNTIME_FILE=base / "runtime-state.json", LOGS_FILE=base / "server-logs.json",
                               AI_RUNS_DIR=base / "ai-runs", live_file=lambda: live)
        paths.start()
        self.addCleanup(paths.stop)
        # 교대 로그를 확인하는 두 시험에서도 finish_item이 실행기에 '기록만' 지시를 넘깁니다.
        files = patch.multiple(server.ai_runner, RUNS_DIR=server.AI_RUNS_DIR, RUNTIME_FILE=server.RUNTIME_FILE,
                               LIVE_FILE=live, LIVE_LOCAL=base / "live-state.local.json")
        files.start()
        self.addCleanup(files.stop)
        server.write_json(live, {
            "settings": {"schedule": LIVE_SCHEDULE},
            "teams": [{"id": "lead", "usage": 10}, {"id": "promo", "usage": 10},
                      {"id": "field", "usage": 10}, {"id": "publish", "usage": 10}],
        })
        server.write_json(server.RUNTIME_FILE, server.runtime_default())

    def set_settings(self, **kw):
        rt = server.load_runtime()
        rt["settings"].update(kw)
        server.write_json(server.RUNTIME_FILE, rt)


class RunnerIsolationTest(UnitBase):
    @patch.object(server.HEAVY, "memory", lambda: (50, 50))
    def test_dry_run_writes_to_temporary_directory(self):
        runs = Path(self._tmp.name) / "ai-runs"
        self.assertEqual(server.AI_RUNS_DIR, runs)
        self.assertEqual(server.ai_runner.RUNS_DIR, runs)
        item = {"id": "c1", "text": "기록만", "run_kind": "dry-run", "status": "running"}
        server.write_json(server.QUEUE_FILE, {"items": [item]})
        self.assertTrue(server.finish_item(item))
        run_id = server.queue_doc()["items"][0]["run_id"]
        saved = json.loads((runs / (run_id + ".json")).read_text(encoding="utf-8"))
        self.assertEqual((saved["queueId"], saved["mode"]), ("c1", "dry-run"))


class ScheduleTest(UnitBase):
    def test_without_screen_changes_live_schedule_is_used(self):
        st = server.compute_stage(at("10:30"))
        self.assertEqual((st["n"], st["start"], st["nextN"], st["nextAt"]), (3, "09:00", 4, "18:00"))
        self.assertEqual(st["off"], [])

    def test_start_time_changed_on_screen_moves_the_stage(self):
        sched = [dict(s) for s in LIVE_SCHEDULE]
        sched[2]["start"] = "11:00"                      # 3단계를 11시로 미룸
        self.set_settings(schedule=sched)
        st = server.compute_stage(at("10:30"))
        self.assertEqual((st["n"], st["nextN"], st["nextAt"]), (2, 3, "11:00"))

    def test_step_turned_off_on_screen_is_skipped(self):
        sched = [dict(s) for s in LIVE_SCHEDULE]
        sched[2]["on"] = False                           # 3단계 끔
        self.set_settings(schedule=sched)
        st = server.compute_stage(at("10:30"))
        self.assertEqual((st["n"], st["nextN"], st["nextAt"]), (2, 4, "18:00"))
        self.assertEqual(st["off"], [3])

    def test_all_steps_off_reports_no_stage(self):
        self.set_settings(schedule=[dict(s, on=False) for s in LIVE_SCHEDULE])
        st = server.compute_stage(at("10:30"))
        self.assertEqual(st["n"], 0)
        self.assertTrue(st["allOff"])
        self.assertEqual(st["off"], [1, 2, 3, 4, 5])

    def test_bad_time_from_screen_falls_back_to_live(self):
        self.set_settings(schedule=[{"n": 3, "start": "25:99", "on": True},
                                    {"n": 4, "start": "abc"}, "x", {"n": "?"}])
        rows = {r["n"]: r for r in server.effective_schedule()}
        self.assertEqual(rows[3]["start"], "09:00")
        self.assertEqual(rows[4]["start"], "18:00")
        self.assertTrue(rows[4]["on"])

    def test_24_00_is_read_as_midnight(self):
        self.set_settings(schedule=[{"n": 5, "start": "24:00", "on": True}])
        rows = {r["n"]: r for r in server.effective_schedule()}
        self.assertEqual(rows[5]["start"], "00:00")

    def test_before_first_step_wraps_to_last_on_step(self):
        sched = [dict(s) for s in LIVE_SCHEDULE]
        sched[0]["start"] = "02:00"
        sched[4]["on"] = False
        self.set_settings(schedule=sched)
        st = server.compute_stage(at("01:00"))
        self.assertEqual((st["n"], st["nextN"], st["nextAt"]), (4, 1, "02:00"))


class SixTeamTest(UnitBase):
    ids = ["lead", "promo", "field", "review", "meta", "publish"]

    def test_generated_and_preview_teams(self):
        folder = Path(self._tmp.name)
        generated = build_live_state.build(folder, "2026-12-16", at("09:00"), data_dir=folder)
        preview = json.loads((ROOT / "data" / "live-state.json").read_text(encoding="utf-8"))
        for doc in (generated, preview):
            self.assertEqual(next(l["blocks"] for l in doc["shiftPlan"]["lanes"] if l["team"] == "review"),
                             [{"start": "09:00", "end": "18:00", "label": "교차 검토 · 사본 시험", "tone": "live"}])
            teams = doc["teams"]
            self.assertEqual([t["id"] for t in teams], self.ids)
            review, meta, publish = teams[-3:]
            self.assertEqual((meta["who"], meta["name"]), ("뮤즈", "메타 AI팀"))
            self.assertNotIn('"team": "meta"', json.dumps(doc["loops"]))
            self.assertNotIn("meta", server.TEAM_CHAIN)
            self.assertEqual((review["name"], review["short"], review["who"], review["target"]),
                             ("검토·시험팀", "검토팀", "코덱스3", 6))
            self.assertEqual(review["area"], "교차 검토 · 사본 시험 · 설치 후보 점검")
            self.assertEqual(publish["who"], "피클 · 레몬")
            self.assertIn("피클이 일을 나누고 레몬 AI 도 함께 맡아요(협업)", publish["desc"])

    def test_old_live_and_runtime_keep_assignments_and_usage(self):
        live = server.read_json(server.live_file(), {})
        live["teams"][-1]["who"] = "피클"
        server.write_json(server.live_file(), live)
        day = datetime.now(server.KST).date().isoformat()
        rt = server.runtime_default()
        rt["teams"] = {t["id"]: {"day": day, "calls": 2} for t in live["teams"]}
        rt["settings"].update(pausedTeams=["promo"], agentAccounts={
            "lead": "claude", "promo": "none", "field": "codex2", "publish": "pickle1"})
        server.write_json(server.RUNTIME_FILE, rt)
        teams = server.team_usage()
        self.assertEqual([t["id"] for t in teams], self.ids)
        self.assertEqual(server.live_meta()["counts"]["teams"], 6)
        self.assertEqual([t["calls"] for t in teams], [2, 2, 2, 0, 0, 2])
        self.assertEqual(server.paused_teams(), ["promo"])
        self.assertEqual(teams[-1]["who"], "피클 · 레몬")
        saved = server.load_runtime()["settings"]["agentAccounts"]
        self.assertEqual([server.ai_runner.account_for(t["id"], t["who"], saved) for t in teams],
                         ["claude", "none", "codex2", "codex3", "muse", "pickle1"])

    @unittest.skipUnless(NODE, "node 필요")
    def test_five_team_upgrade_preserves_custom_meta(self):
        teams = self.run_demo("""
        const s = window.MOCK_STATE;
        s.teams = s.teams.filter(t => t.id !== 'meta');
        upgradeTeams(s);
        s.teams[4].who = '직접 지정';
        upgradeTeams(s);
        console.log(JSON.stringify(s.teams));
        """)
        self.assertEqual([t["id"] for t in teams], self.ids)
        self.assertEqual(teams[4]["who"], "직접 지정")

    def test_limit_hands_field_to_review_then_skips_paused_review(self):
        live = server.read_json(server.live_file(), {})
        live["teams"][2]["usage"] = 100
        server.write_json(server.live_file(), live)
        pick, handoff = server.pick_executor("field")
        self.assertEqual((pick["id"], pick["who"], handoff["from"]), ("review", "코덱스3", "field"))
        self.set_settings(pausedTeams=["review"])
        self.assertEqual(server.paused_teams(), ["review"])
        self.assertEqual(server.pick_executor("field")[0]["id"], "publish")

    def run_demo(self, script):
        code = "var window = {};\n" + (ROOT / "data" / "mock-state.js").read_text(encoding="utf-8")
        code += js_function("upgradeTeams") + "\n" + script
        return json.loads(subprocess.check_output([NODE, "-"], input=code.encode("utf-8")))

    @unittest.skipUnless(NODE, "node 필요")
    def test_average_excludes_request_only_team(self):
        result = self.run_demo(js_function("usagePctOf") + "\n" + js_function("averageTeamUsage") + """
        const teams = window.MOCK_STATE.teams.map(t => t.id === 'meta' ? t : {...t, count: 3, target: 5});
        console.log(JSON.stringify([averageTeamUsage(teams), averageTeamUsage([]),
                                    averageTeamUsage(teams.filter(t => t.id === 'meta'))]));
        """)
        self.assertEqual(result, [60, 0, 0])

    @unittest.skipUnless(NODE, "node 필요")
    def test_browser_upgrades_four_teams_only_once(self):
        saved = self.run_demo("""
        var state = JSON.parse(JSON.stringify(window.MOCK_STATE));
        state.teams = state.teams.filter(t => !['review', 'meta'].includes(t.id));
        state.teams[1].shift = '직접 지정';
        state.teams[2].shift = '70%에서 총괄(클로드)로 교대 · 매일 00:00 리셋';
        state.teams[3].who = '피클';
        state.teams[3].desc = '';
        const q = state.queue.find(item => item.id === 'q6');
        q.who = '피클';
        state.queue = [q, {...q, status:'완료'}, {...q, status:'진행 중'}, {...q, who:'직접 지정'}, {...q, team:'field'}];
        upgradeTeams(state);
        state.teams[3].usage = 13;
        upgradeTeams(state);
        console.log(JSON.stringify(state));
        """)
        teams = saved["teams"]
        self.assertEqual(teams[1]["shift"], "직접 지정")
        self.assertIn("코덱스3로 교대", teams[2]["shift"])
        self.assertEqual([q["who"] for q in saved["queue"]], ["피클 · 레몬", "피클", "피클", "직접 지정", "피클"])
        self.assertEqual([t["id"] for t in teams], self.ids)
        self.assertEqual((teams[3]["who"], teams[3]["usage"]), ("코덱스3", 13))
        self.assertEqual(teams[5]["who"], "피클 · 레몬")
        self.assertIn("레몬 AI", teams[5]["desc"])

    @unittest.skipUnless(NODE, "node 필요")
    def test_demo_limit_handoff_to_field(self):
        doc = self.run_demo("console.log(JSON.stringify(window.MOCK_STATE));")
        plan = doc["shiftPlan"]
        promo = next(lane for lane in plan["lanes"] if lane["team"] == "promo")
        block = next(b for b in promo["blocks"] if b["start"] == "22:40")
        shift, mark, handoff = [next(x for x in rows if x["at"] == "22:40")
                                for rows in (doc["shifts"], plan["limitMarks"], doc["handoffs"])]
        self.assertEqual((handoff["from"], handoff["to"]), ("promo", "field"))
        for text in (shift["text"], block["label"], mark["text"], handoff["detail"]):
            self.assertIn("코덱스2", text)

    @unittest.skipUnless(NODE, "node 필요")
    def test_review_timeline_and_missing_old_lane(self):
        current, old = self.run_demo(js_function("shiftTimeline") + """
        const S = window.MOCK_STATE, teamById = id => S.teams.find(t => t.id === id);
        const nowMin = () => 0, nowHM = () => '00:00', limitAuto = () => false;
        const esc = String, icon = () => '', shiftPct = time => parseInt(time) / 24 * 100;
        S.handoffs = [];
        const current = shiftTimeline();
        S.shiftPlan.lanes = S.shiftPlan.lanes.filter(l => l.team !== 'review');
        console.log(JSON.stringify([current, shiftTimeline()]));
        """)
        label = "09:00~18:00 교차 검토 · 사본 시험"
        fallback = "고정 시간 없음 · 요청 시 검토"
        self.assertIn("고정 시간 없음 · 요청 시</span>", current)
        self.assertIn(label, current)
        self.assertNotIn(fallback, current)
        self.assertNotIn(label, old)
        self.assertEqual(old.count(fallback), 1)

    def test_phone_header_wraps_at_button_content_width(self):
        css = (ROOT / "styles.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.sb-acts\{[^}]*flex-wrap:wrap")
        self.assertRegex(css, r"@media \(max-width:400px\)\{\s*\.sb-acts\{[^}]*\}\s*\.sb-acts \.btn\{flex:1 0 auto;")


class PausedTeamTest(UnitBase):
    def test_unknown_or_bad_entries_are_dropped(self):
        self.set_settings(pausedTeams=["promo", "nobody", 3, "promo"])
        self.assertEqual(server.paused_teams(), ["promo"])
        self.set_settings(pausedTeams="promo")
        self.assertEqual(server.paused_teams(), [])

    def test_no_pause_keeps_requested_team(self):
        pick, handoff = server.pick_executor("lead")
        self.assertEqual(pick["id"], "lead")
        self.assertIsNone(handoff)

    def test_paused_team_hands_new_work_to_next_team(self):
        self.set_settings(pausedTeams=["lead"])
        pick, handoff = server.pick_executor("lead")
        self.assertEqual(pick["id"], "promo")
        self.assertTrue(handoff["paused"])
        self.assertEqual((handoff["from"], handoff["to"]), ("lead", "promo"))

    def test_paused_team_is_skipped_when_it_is_the_next_in_chain(self):
        self.set_settings(pausedTeams=["promo"])
        server.write_json(server.live_file(), {
            "settings": {"schedule": LIVE_SCHEDULE},
            "teams": [{"id": "lead", "usage": 90}, {"id": "promo", "usage": 10},
                      {"id": "field", "usage": 10}, {"id": "publish", "usage": 10}]})
        pick, handoff = server.pick_executor("lead")
        self.assertEqual(pick["id"], "field")             # 한도 교대지만 멈춘 코덱스1 은 건너뜀
        self.assertFalse(handoff.get("paused"))

    def test_all_teams_paused_means_nobody_is_skipped(self):
        self.set_settings(pausedTeams=list(server.TEAM_CHAIN))
        pick, handoff = server.pick_executor("field")
        self.assertEqual(pick["id"], "field")
        self.assertIsNone(handoff)

    def test_paused_and_others_capped_still_goes_to_a_running_team(self):
        self.set_settings(pausedTeams=["lead"])
        server.write_json(server.live_file(), {
            "settings": {"schedule": LIVE_SCHEDULE},
            "teams": [{"id": "lead", "usage": 10}, {"id": "promo", "usage": 95},
                      {"id": "field", "usage": 95}, {"id": "review", "usage": 95},
                      {"id": "publish", "usage": 95}]})
        pick, handoff = server.pick_executor("lead")
        self.assertEqual(pick["id"], "promo")
        self.assertTrue(handoff["paused"])
        self.assertTrue(handoff["allCapped"])

    @patch.object(server.HEAVY, "memory", lambda: (50, 50))  # 시험 PC의 메모리 대기 제외
    def test_paused_handoff_is_logged_as_pause(self):
        item = {"id": "c1", "text": "기록만", "run_kind": "dry-run", "executor_who": "코덱스1",
                "handoff": {"from": "lead", "fromWho": "클로드", "to": "promo", "toWho": "코덱스1",
                            "paused": True, "fromPct": 10, "threshold": 70}}
        server.write_json(server.QUEUE_FILE, {"schema": "jin-command-queue/1", "items": [dict(item, status="running")]})
        self.assertTrue(server.finish_item(item))
        self.assertEqual(server.queue_doc()["items"][0]["mode"], "dry-run")
        logs = server.read_json(server.LOGS_FILE, {"logs": []}).get("logs") or []
        titles = [str(x.get("message") or "") for x in logs]
        self.assertTrue(any("일시정지 교대" in t for t in titles), titles)
        self.assertFalse(any("한도 교대" in t for t in titles), titles)


class ApiTest(unittest.TestCase):
    """실제 서버에 화면과 같은 꼴로 저장하면 /api/scheduler 의 '지금 단계' 가 따라옵니다."""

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

    def test_screen_schedule_and_pause_are_kept_and_used(self):
        status, doc = self.srv.json("/api/scheduler")
        self.assertEqual(status, 200)
        sched = [{"n": n, "start": "00:00" if n == 1 else "23:5%d" % n, "on": n != 1} for n in range(1, 6)]
        status, doc = self.srv.json("/api/runtime", "POST",
                                    {"settings": {"schedule": sched, "pausedTeams": ["promo"]}})
        self.assertEqual(status, 200)
        self.assertEqual(doc["runtime"]["settings"]["pausedTeams"], ["promo"])
        status, doc = self.srv.json("/api/scheduler")
        stage = doc["stage"]
        self.assertIn(1, stage["off"])
        self.assertNotEqual(stage["n"], 1)               # 끈 1단계는 '지금 단계' 가 되지 않습니다

        sched_off = [dict(s, on=False) for s in sched]
        self.srv.json("/api/runtime", "POST", {"settings": {"schedule": sched_off}})
        status, doc = self.srv.json("/api/scheduler")
        self.assertEqual(doc["stage"]["n"], 0)
        self.assertTrue(doc["stage"]["allOff"])


if __name__ == "__main__":
    unittest.main()
