#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin — 설정 화면의 스위치가 화면에만 남지 않고 실제 동작으로 이어지는지 확인합니다.

1) '한도에 닿으면 다음 모델로 교대' 스위치를 끄면 서버도 한도를 보지 않고 요청한 팀에 그대로 맡깁니다.
   일시정지한 팀을 비켜 가는 것은 스위치와 상관없이 그대로입니다.
2) 화면이 이상한 값을 보내도 서버가 넘어지지 않고, 받은 스위치를 /api/queue · /api/scheduler 로 돌려줍니다.
3) 알림 스위치 두 개는 열어 둔 화면에 실제로 알림을 띄웁니다 — 처음 본 것만, 한 번만.
4) 연결 상태는 스위치가 아니라 상태 표시이고, 데모 화면의 동기화는 화면 내용을 바꾸지 않습니다.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import server  # noqa: E402
import test_api  # noqa: E402
import test_ux_flow  # noqa: E402

APP = (ROOT / "app.js").read_text(encoding="utf-8")
NODE = shutil.which("node")

LIVE_SCHEDULE = test_ux_flow.LIVE_SCHEDULE


def js_function(name):
    """app.js 에서 맨 바깥 들여쓰기(2칸)의 함수 하나를 통째로 꺼냅니다."""
    m = re.search(r"\n  (function %s\(.*?\n  \})\r?\n" % re.escape(name), APP, re.S)
    if not m:
        raise AssertionError("app.js 에 함수가 없습니다: %s" % name)
    return m.group(1)


def js_case(name):
    """클릭 처리의 case 'name' 한 덩어리 — 다음 case 가 나오기 전까지."""
    m = re.search(r"\n      case '%s':(.*?)\n      case '" % re.escape(name), APP, re.S)
    if not m:
        raise AssertionError("app.js 에 case 가 없습니다: %s" % name)
    return m.group(1)


def view_acts():
    m = re.search(r"var VIEW_ACTS = \{(.*?)\};", APP, re.S)
    return set(re.findall(r"'([a-z0-9-]+)':\s*1", m.group(1)))


def run_node(lines):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "run.js"
        path.write_text("\n".join(lines), encoding="utf-8")
        done = subprocess.run([NODE, str(path)], capture_output=True, timeout=60)
    if done.returncode != 0:
        raise AssertionError(done.stderr.decode("utf-8", "replace"))
    return json.loads(done.stdout.decode("utf-8"))


class LimitSwitchUnitTest(test_ux_flow.UnitBase):
    """server.limit_auto_switch · pick_executor — 스위치를 서버가 실제로 따르는지."""

    def set_usage(self, lead=10, promo=10, field=10, publish=10, limit=None):
        settings = {"schedule": LIVE_SCHEDULE}
        if limit is not None:
            settings["limit"] = limit
        server.write_json(server.live_file(), {
            "settings": settings,
            "teams": [{"id": "lead", "usage": lead}, {"id": "promo", "usage": promo},
                      {"id": "field", "usage": field}, {"id": "publish", "usage": publish}]})

    def test_switch_is_on_when_nothing_is_saved(self):
        self.assertIs(server.limit_auto_switch(), True)

    def test_screen_value_wins_over_live_file(self):
        self.set_usage(limit={"threshold": 70, "autoSwitch": True})
        self.set_settings(limit={"autoSwitch": False})
        self.assertIs(server.limit_auto_switch(), False)
        self.set_usage(limit={"threshold": 70, "autoSwitch": False})
        self.set_settings(limit={"autoSwitch": True})
        self.assertIs(server.limit_auto_switch(), True)

    def test_live_file_value_is_used_when_screen_saved_none(self):
        self.set_usage(limit={"threshold": 70, "autoSwitch": False})
        self.assertIs(server.limit_auto_switch(), False)
        self.set_settings(limit={"threshold": 60})            # 기준만 저장한 경우에도
        self.assertIs(server.limit_auto_switch(), False)

    def test_odd_values_do_not_break_the_server(self):
        for bad in ("off", 0, 1, None, [], ["x"], {"autoSwitch": "false"}, {"autoSwitch": 0}):
            self.set_settings(limit=bad)
            self.assertIs(server.limit_auto_switch(), True, bad)
            self.assertEqual(server.limit_threshold(), 70, bad)
            pick, handoff = server.pick_executor("lead")
            self.assertEqual(pick["id"], "lead", bad)
            self.assertIsNone(handoff, bad)

    def test_bool_is_not_read_as_a_threshold(self):
        self.set_settings(limit={"threshold": True})
        self.assertEqual(server.limit_threshold(), 70)
        self.set_usage(limit={"threshold": False})
        self.set_settings(limit={})
        self.assertEqual(server.limit_threshold(), 70)

    def test_threshold_from_screen_still_works(self):
        self.set_settings(limit={"threshold": 55})
        self.assertEqual(server.limit_threshold(), 55)
        self.set_settings(limit={"threshold": 5})
        self.assertEqual(server.limit_threshold(), 10)
        self.set_settings(limit={"threshold": 400})
        self.assertEqual(server.limit_threshold(), 100)

    def test_switch_on_hands_capped_team_to_next(self):
        self.set_usage(lead=90)
        pick, handoff = server.pick_executor("lead")
        self.assertEqual(pick["id"], "promo")
        self.assertEqual((handoff["from"], handoff["to"]), ("lead", "promo"))
        self.assertNotIn("switchOff", handoff)

    def test_switch_off_keeps_capped_team(self):
        self.set_usage(lead=90)
        self.set_settings(limit={"autoSwitch": False})
        pick, handoff = server.pick_executor("lead")
        self.assertEqual(pick["id"], "lead")
        self.assertTrue(handoff["switchOff"])
        self.assertEqual((handoff["from"], handoff["to"]), ("lead", "lead"))
        self.assertEqual(handoff["toPct"], 90)
        self.assertEqual(handoff["threshold"], 70)
        self.assertNotIn("paused", handoff)

    def test_switch_off_under_limit_leaves_no_note(self):
        self.set_settings(limit={"autoSwitch": False})
        pick, handoff = server.pick_executor("lead")
        self.assertEqual(pick["id"], "lead")
        self.assertIsNone(handoff)

    def test_switch_off_still_steps_around_a_paused_team(self):
        self.set_usage(lead=10, promo=95)
        self.set_settings(limit={"autoSwitch": False}, pausedTeams=["lead"])
        pick, handoff = server.pick_executor("lead")
        self.assertEqual(pick["id"], "promo")                 # 멈춘 팀은 비켜 가고
        self.assertTrue(handoff["paused"])
        self.assertTrue(handoff["switchOff"])                 # 한도를 넘긴 채 맡았다는 것도 남깁니다
        self.assertEqual((handoff["from"], handoff["to"]), ("lead", "promo"))
        self.assertEqual(handoff["toPct"], 95)

    def test_switch_off_paused_handoff_under_limit_is_a_plain_pause(self):
        self.set_settings(limit={"autoSwitch": False}, pausedTeams=["lead"])
        pick, handoff = server.pick_executor("lead")
        self.assertEqual(pick["id"], "promo")
        self.assertTrue(handoff["paused"])
        self.assertNotIn("switchOff", handoff)

    def test_claimed_job_carries_the_note(self):
        self.set_usage(lead=90)
        self.set_settings(limit={"autoSwitch": False})
        server.write_json(server.QUEUE_FILE, {"schema": "jin-command-queue/1", "items": [
            {"id": "c1", "text": "기록만", "team": "lead", "status": "queued", "at": "2026-12-16T09:00:00+09:00"}]})
        head = server.claim_next()
        self.assertEqual(head["executor"], "lead")
        self.assertTrue(head["handoff"]["switchOff"])
        saved = server.read_json(server.QUEUE_FILE, {})["items"][0]
        self.assertEqual(saved["executor"], "lead")
        self.assertTrue(saved["handoff"]["switchOff"])

    @patch.object(server.HEAVY, "memory", lambda: (50, 50))  # 시험 PC의 메모리 대기 제외
    def test_switch_off_is_logged(self):
        item = {"id": "c1", "text": "기록만", "executor_who": "클로드",
                "handoff": {"from": "lead", "fromWho": "클로드", "to": "lead", "toWho": "클로드",
                            "fromPct": 90, "toPct": 90, "threshold": 70, "switchOff": True}}
        server.write_json(server.QUEUE_FILE, {"schema": "jin-command-queue/1", "items": [dict(item, status="running")]})
        try:
            server.finish_item(item)
        except Exception:                                 # noqa: BLE001 — 실행기는 이 시험의 대상이 아닙니다
            pass
        logs = server.read_json(server.LOGS_FILE, {"logs": []}).get("logs") or []
        titles = [str(x.get("message") or "") for x in logs]
        self.assertTrue(any("한도 교대 꺼짐" in t for t in titles), titles)
        self.assertFalse(any(t.startswith("한도 교대 ·") for t in titles), titles)

    def test_scheduler_state_reports_the_switch(self):
        self.assertIs(server.scheduler_state()["autoSwitch"], True)
        self.set_settings(limit={"autoSwitch": False})
        self.assertIs(server.scheduler_state()["autoSwitch"], False)


class LimitSwitchApiTest(unittest.TestCase):
    """실제 서버에 화면과 같은 꼴로 저장하면 스위치가 남고, 이상한 값은 받지 않습니다."""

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

    def switch(self):
        status, doc = self.srv.json("/api/queue")
        self.assertEqual(status, 200)
        return doc["scheduler"]["autoSwitch"]

    def test_switch_is_saved_served_and_survives_odd_values(self):
        self.assertIs(self.switch(), True)

        status, doc = self.srv.json("/api/runtime", "POST",
                                    {"settings": {"limit": {"threshold": 65, "autoSwitch": False}}})
        self.assertEqual(status, 200)
        self.assertIs(doc["runtime"]["settings"]["limit"]["autoSwitch"], False)
        self.assertIs(self.switch(), False)
        status, doc = self.srv.json("/api/scheduler")
        self.assertIs(doc["autoSwitch"], False)
        self.assertEqual(doc["threshold"], 65)

        # 기준만 다시 보내도 스위치는 그대로 남습니다
        self.srv.json("/api/runtime", "POST", {"settings": {"limit": {"threshold": 80}}})
        status, doc = self.srv.json("/api/scheduler")
        self.assertIs(doc["autoSwitch"], False)
        self.assertEqual(doc["threshold"], 80)

        # 사전이 아닌 값은 받지 않습니다 — 저장된 설정도, 서버도 그대로
        for bad in ("off", 0, None, [], True):
            status, doc = self.srv.json("/api/runtime", "POST", {"settings": {"limit": bad}})
            self.assertEqual(status, 200, bad)
            self.assertEqual(doc["runtime"]["settings"]["limit"], {"threshold": 80, "autoSwitch": False}, bad)
        self.assertIs(self.switch(), False)

        status, doc = self.srv.json("/api/runtime", "POST", {"settings": {"limit": {"autoSwitch": True}}})
        self.assertEqual(status, 200)
        self.assertIs(self.switch(), True)

        status, doc = self.srv.json("/api/runtime")
        self.assertEqual(status, 200)
        self.assertEqual(doc["runtime"]["settings"]["limit"], {"threshold": 80, "autoSwitch": True})


class ScreenSourceTest(unittest.TestCase):
    """app.js — 스위치마다 실제 동작에 이어져 있는지 글로 확인합니다."""

    def test_limit_switch_default_is_on_and_reaches_the_server(self):
        self.assertIn("autoSwitch === false", js_function("limitAuto"))
        self.assertIn("S.settings.limit.autoSwitch = !limitAuto();", js_case("limit-toggle"))
        self.assertIn("persist()", js_case("limit-toggle"))
        self.assertIn("limit: st.limit || {},", js_function("bkRuntimePayload"))

    def test_limit_switch_comes_back_from_the_server(self):
        body = js_function("bkApplyRuntime")
        self.assertIn("typeof s.limit.autoSwitch === 'boolean'", body)
        self.assertIn("S.settings.limit.autoSwitch = s.limit.autoSwitch;", body)

    def test_screen_does_not_hold_orders_back_when_switch_is_off(self):
        self.assertIn("var limited = limitAuto() && team.usage >= teamLimitPct();", js_function("pushOrder"))

    def test_queue_row_says_when_a_capped_team_kept_the_job(self):
        self.assertIn("it.handoff.switchOff", js_function("bkQueueRow"))

    def test_fixed_70_percent_wording_is_gone(self):
        self.assertNotIn("70%에서 바통", APP)
        self.assertNotIn("70% 한도 교대 규칙", APP)

    def test_connection_rows_are_status_not_switches(self):
        self.assertNotIn("conn-toggle", APP)
        m = re.search(r"function connRow\(c\) \{(.*?)\n    \}", APP, re.S)
        self.assertIsNotNone(m)
        self.assertNotIn('role="switch"', m.group(1))
        self.assertIn("state-tag", m.group(1))
        self.assertIn("연결됨", m.group(1))
        css = (ROOT / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".state-tag.on", css)
        self.assertIn(".state-tag.off", css)

    def test_notice_switches_are_wired_to_real_notices(self):
        self.assertIn("\n  noteStart();", APP)
        step = js_function("noteStepCheck")
        self.assertIn("S.settings.notify.start", step)
        self.assertIn("render();", step)                         # 스위치가 꺼져 있어도 지금 단계 표시는 따라갑니다
        self.assertLess(step.index("render();"), step.index("S.settings.notify.start"))
        self.assertIn("sig !== NOTE.sig", step)                  # 시간표를 직접 바꾼 것은 알림이 아닙니다
        self.assertIn("bkTyping()", step)                        # 글을 쓰는 중에는 화면을 다시 그리지 않습니다
        wait = js_function("noteWaitCheck")
        self.assertIn("S.settings.notify.approve", wait)
        self.assertIn("document.hidden", js_function("noteTick"))
        self.assertIn("visibilitychange", js_function("noteStart"))

    def test_notice_wording_no_longer_promises_the_phone(self):
        self.assertNotIn("폰으로 알려 줍니다", APP)
        self.assertNotIn("때만 울립니다", APP)
        self.assertIn("알림은 Jin 화면을 열어 둔 동안 그 화면에만 뜹니다.", APP)

    def test_save_hint_no_longer_says_browser_only(self):
        self.assertNotIn("바꾼 설정은 이 브라우저에만 저장됩니다.", APP)
        self.assertIn("PC 서버에도 남습니다", APP)

    def test_phone_may_change_its_own_display_switches_only(self):
        acts = view_acts()
        self.assertIn("week-toggle", acts)
        self.assertIn("notify-toggle", acts)
        for act in ("limit-toggle", "limit-threshold", "sync-now", "save-settings", "reset-demo", "sched-toggle"):
            self.assertNotIn(act, acts, act)
        for act in ("week-toggle", "notify-toggle"):
            body = js_case(act)
            self.assertNotIn("bkFetch", body, act)
            self.assertNotIn("rmPost", body, act)

    def test_any_day_opens_from_the_date_buttons(self):
        body = js_case("date")
        self.assertIn("ensureLoop(d);", body)
        self.assertNotIn("이 날짜 루프는 아직 없어요", APP)
        self.assertIn(r"/^\d{4}-\d{2}-\d{2}$/", body)

    def test_demo_sync_does_not_swap_the_screen_to_live_data(self):
        body = js_function("bkSync")
        self.assertIn("if (BK.state !== 'server' && MODE !== 'live') {", body)
        self.assertIn("var live = MODE === 'live';", body)
        self.assertIn("(live ? bkReloadLive() : Promise.resolve())", body)
        self.assertEqual(body.count("bkReloadLive()"), 2)       # 서버 없는 LIVE 미리보기 · 서버 있는 LIVE 둘뿐


@unittest.skipUnless(NODE, "node 가 없어 화면 함수 실행 검사는 건너뜁니다")
class NoticeBehaviourTest(unittest.TestCase):
    """app.js 의 알림 계산(noteFresh · noteWaitRows · noteQueueRows)과 한도 문구를 node 로 실제로 돌려 봅니다."""

    @classmethod
    def setUpClass(cls):
        cls.out = run_node([
            "var NOTE = { seenA: null, seenQ: null };",
            "var S = { settings: { limit: { threshold: 60 } }, approvals: [], outputs: [] };",
            "var BK = { queue: null };",
            js_function("teamLimitPct"),
            js_function("limitAuto"),
            js_function("limitRuleText"),
            js_function("noteFresh"),
            js_function("noteWaitRows"),
            js_function("noteQueueRows"),
            "var out = {};",
            # 한도 문구 — 저장값이 없으면 켜짐
            "out.autoDefault = limitAuto(); out.textOn = limitRuleText();",
            "S.settings.limit.autoSwitch = false; out.autoOff = limitAuto(); out.textOff = limitRuleText();",
            "S.settings.limit.autoSwitch = true; out.autoOn = limitAuto();",
            "S.settings.limit = null; out.autoNoLimit = limitAuto(); out.pctNoLimit = teamLimitPct();",
            # 승인 알림 — 화면을 열 때 있던 것은 세지 않습니다
            "S.approvals = [{ id: 'a1', status: 'pending', outputId: 'o1' }, { id: 'a2', status: 'approved' }];",
            "S.outputs = [{ id: 'o1', status: 'pending' }, { id: 'o2', status: 'pending' }];",
            "out.first = noteFresh('seenA', noteWaitRows());",
            "out.again = noteFresh('seenA', noteWaitRows());",
            # 새 승인 건 + 거기 딸린 결과 → 한 건으로 셉니다
            "S.approvals.push({ id: 'a3', status: 'pending', outputId: 'o3' });",
            "S.outputs.push({ id: 'o3', status: 'pending' });",
            "out.linked = noteFresh('seenA', noteWaitRows());",
            # 승인 건 없이 들어온 검수 대기 결과 하나, 이미 끝난 결과 하나
            "S.outputs.push({ id: 'o4', status: 'pending' }, { id: 'o5', status: 'approved' });",
            "out.loose = noteFresh('seenA', noteWaitRows());",
            # 보류했다가 되돌린 건은 다시 알리지 않습니다
            "S.approvals[1].status = 'pending';",
            "out.reverted = noteFresh('seenA', noteWaitRows());",
            # id 없는 줄 · 빈 줄은 건너뜁니다
            "S.approvals.push(null, { status: 'pending' }); S.outputs.push(null, {});",
            "out.broken = noteFresh('seenA', noteWaitRows());",
            # 큐 — 승인 대기로 바뀐 순간 한 번만
            "out.qNone = noteQueueRows().length;",
            "BK.queue = { at: 'x', items: [{ id: 'q1', loop: { status: 'pending_approval' } },",
            "  { id: 'q2', loop: { status: 'running' } }, { id: 'q3' }, null] };",
            "out.qRows = noteQueueRows().map(function (r) { return r.k; });",
            "out.qFirst = noteFresh('seenQ', noteQueueRows());",
            "BK.queue.items[1].loop.status = 'pending_approval';",
            "out.qNew = noteFresh('seenQ', noteQueueRows());",
            "out.qAgain = noteFresh('seenQ', noteQueueRows());",
            "process.stdout.write(JSON.stringify(out));",
        ])

    def test_limit_text_follows_the_switch(self):
        self.assertIs(self.out["autoDefault"], True)
        self.assertEqual(self.out["textOn"], "60%에서 다음 모델로 교대")
        self.assertIs(self.out["autoOff"], False)
        self.assertIn("한도 교대 꺼짐", self.out["textOff"])
        self.assertIn("60%", self.out["textOff"])
        self.assertIs(self.out["autoOn"], True)
        self.assertIs(self.out["autoNoLimit"], True)
        self.assertEqual(self.out["pctNoLimit"], 70)

    def test_what_was_already_there_is_not_announced(self):
        self.assertEqual(self.out["first"], 0)
        self.assertEqual(self.out["again"], 0)

    def test_new_wait_is_counted_once(self):
        self.assertEqual(self.out["linked"], 1)       # 승인 건과 거기 딸린 결과는 한 건
        self.assertEqual(self.out["loose"], 1)        # 끝난 결과는 세지 않습니다
        self.assertEqual(self.out["reverted"], 0)
        self.assertEqual(self.out["broken"], 0)

    def test_queue_item_is_announced_when_it_starts_waiting(self):
        self.assertEqual(self.out["qNone"], 0)
        self.assertEqual(self.out["qRows"], ["q:q1"])
        self.assertEqual(self.out["qFirst"], 0)
        self.assertEqual(self.out["qNew"], 1)
        self.assertEqual(self.out["qAgain"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
