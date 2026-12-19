#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""다츠1~3 · 피클1~4 — 작업방 단계 담당 · 팀 AI 계정 · 수신함 넘김 검사.

실제 AI CLI 는 부르지 않습니다.
1) 다츠 · 피클을 작업방 단계 담당과 팀 AI 계정으로 고를 수 있습니다.
2) 이 계정들은 '실제 AI 실행 허용' 이 켜져 있어도 CLI 를 부르지 않습니다.
3) 그 팀에 지시가 가면 CLI 대신 지시 글로 단계 하나짜리 작업방을 만들어 그 에이전트 수신함에 넣습니다.
4) 텔레그램 /새방 의 '단계: 다츠1' 을 읽습니다.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import ai_runner  # noqa: E402
import rooms  # noqa: E402
import rooms_mcp  # noqa: E402
import rooms_telegram  # noqa: E402
import server  # noqa: E402

APP_ACCOUNTS = ("dots1", "dots2", "dots3", "pickle1", "pickle2", "pickle3", "pickle4")
APP_AGENTS = ("dots1", "dots2", "dots3", "pickle1", "pickle2", "pickle3", "pickle4")


def git_only(args, cwd, timeout=30, env=None, input_text=None):
    if args[0] != "git":
        raise AssertionError("CLI 를 부르면 안 됩니다: %r" % (args,))
    return 0, "", "", 1


class AgentChoicesTest(unittest.TestCase):
    def test_dots_and_pickle_are_step_agents(self):
        for agent_id, name, short, where in (
            ("dots1", "다츠1", "다1", "코덱스1 앱 '다츠'"),
            ("dots2", "다츠2", "다2", "코덱스2 앱 '다츠'"),
            ("dots3", "다츠3", "다3", "코덱스3 앱 '다츠'"),
        ):
            with self.subTest(agent_id=agent_id):
                item = next(a for a in rooms.AGENTS if a["id"] == agent_id)
                self.assertEqual((item["name"], item["short"], item["where"]), (name, short, where))
                self.assertFalse(item.get("cli"))
        for agent_id in ("pickle1", "pickle2", "pickle3", "pickle4"):
            self.assertIn(agent_id, rooms.AGENT_IDS)
            self.assertNotIn(agent_id, rooms.CLI_AGENTS)
        for agent_id in APP_AGENTS:
            self.assertIn(agent_id, rooms.AGENT_IDS)
            self.assertNotIn(agent_id, rooms.CLI_AGENTS)
        self.assertEqual(rooms.CLI_AGENTS, ("claude", "codex", "codex2", "codex3", "muse"))

    def test_room_can_be_created_with_dots_or_pickle_step(self):
        tmp = tempfile.mkdtemp(prefix="jin-dots-room-")
        self.addCleanup(shutil.rmtree, tmp, True)
        store = rooms.RoomStore(tmp)
        for agent_id in ("dots1", "dots2", "dots3", "pickle1", "pickle2", "pickle3", "pickle4"):
            with self.subTest(agent_id=agent_id):
                room = store.create_room("단계 담당 시험", "요청 글", [{"name": "작업", "agent": agent_id}])
                self.assertEqual(room["steps"][0]["agent"], agent_id)
                self.assertEqual(room["steps"][0]["status"], "waiting")

    def test_dots_and_pickle_are_team_accounts(self):
        for account in APP_ACCOUNTS:
            with self.subTest(account=account):
                self.assertIn(account, ai_runner.AGENT_ACCOUNTS)
                self.assertTrue(ai_runner.is_app_account(account))
                self.assertEqual(ai_runner.app_agent_id(account), account)
                self.assertEqual(ai_runner.normalize_agent_accounts({"publish": account}),
                                 {"publish": account})
                self.assertEqual(ai_runner.account_for("publish", "피클", {"publish": account}), account)
                agent = ai_runner.resolve_agent(account)
                self.assertTrue(agent["ready"])
                self.assertEqual(agent["cli"], "")
                self.assertEqual(agent["reason"], ai_runner.APP_ACCOUNT_REASON)
        self.assertFalse(ai_runner.is_app_account("claude"))
        self.assertFalse(ai_runner.is_app_account("none"))

    def test_mcp_description_lists_dots_and_pickle(self):
        desc = next(t["description"] for t in rooms_mcp.TOOLS if t["name"] == "rooms_requests")
        self.assertIn("dots1~3", desc)
        self.assertIn("pickle1~4", desc)


class NoCliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="jin-dots-cli-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.base = Path(tmp)
        (self.base / "repo").mkdir()
        self.runs = self.base / "runs"
        files = patch.multiple(ai_runner, RUNS_DIR=self.runs, ROOT=self.base)
        files.start()
        self.addCleanup(files.stop)

    def test_make_pass_does_not_call_cli_even_when_live_allowed(self):
        for account in APP_ACCOUNTS:
            with self.subTest(account=account):
                with patch.object(ai_runner, "run_cmd", side_effect=git_only):
                    make = ai_runner._make_pass(self.base / "repo", "Jin", "점검 지시",
                                                allow_live=True, account=account)
                self.assertEqual(make["mode"], "local-check")
                self.assertEqual(make["cli"], "")
                self.assertIn(ai_runner.APP_ACCOUNT_REASON, make["stdout"])
                self.assertEqual(make["account"], account)

    def test_run_with_app_account_skips_cli_worktree_and_loop(self):
        for account in ("dots1", "pickle1"):
            with self.subTest(account=account):
                with patch.object(ai_runner, "_coding", side_effect=AssertionError("작업 사본 · 루프 금지")), \
                        patch.object(ai_runner, "run_cmd", side_effect=AssertionError("CLI 금지")):
                    doc = ai_runner.run(kind="coding", repo="Jin", text="고쳐 주세요",
                                        allow_live=True, account=account,
                                        loop={"enabled": True, "maxRounds": 3})
                label = ai_runner.AGENT_ACCOUNTS[account]["label"]
                self.assertEqual(doc["mode"], "app-inbox")
                self.assertEqual(doc["worktree"], {})
                self.assertFalse(doc["loop"]["enabled"])
                self.assertTrue(doc["summary"].endswith("%s에게 넘김(앱에서 답 받기)" % label))


@patch.object(server.HEAVY, "memory", lambda: (50, 50))  # 시험 PC의 메모리 대기 제외
class InboxHandoffTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="jin-dots-handoff-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.base = Path(tmp)
        self.store = rooms.RoomStore(self.base / "data")
        self.runtime = {
            "settings": {"allowLiveCli": True,
                         "agentAccounts": {"promo": "dots1", "field": "dots2", "publish": "pickle1"}},
            "loop_rules": ai_runner.normalize_loop_rules(None),
            "teams": {},
        }
        patches = patch.multiple(server, ROOMS=self.store,
                                 RUNTIME_FILE=self.base / "data" / "runtime-state.json",
                                 QUEUE_FILE=self.base / "data" / "command-queue.json",
                                 LOGS_FILE=self.base / "data" / "server-logs.json",
                                 WORKER=server.WORKER, RUNNER=None)
        patches.start()
        self.addCleanup(patches.stop)
        rt = patch.object(server, "load_runtime", side_effect=lambda: json.loads(json.dumps(self.runtime)))
        rt.start()
        self.addCleanup(rt.stop)

    def test_instruction_is_handed_to_single_step_inbox_room(self):
        item = {"id": "c-dots", "text": "현장 사진 목록을 정리해 주세요\n두 번째 줄", "executor": "promo",
                "executor_who": "코덱스1", "run_kind": "generic"}
        with patch.object(ai_runner, "run", side_effect=AssertionError("CLI 실행 금지")), \
                patch.object(ai_runner, "run_cmd", side_effect=AssertionError("CLI 실행 금지")):
            ok, mode, summary, detail = server.run_command_action(item)
        self.assertTrue(ok)
        self.assertEqual(mode, "app-inbox")
        self.assertTrue(summary.endswith("다츠1에게 넘김(앱에서 답 받기)"), summary)
        room_id = detail["roomId"]
        self.assertEqual(detail["appAgent"], "dots1")
        view = self.store.detail(room_id)
        self.assertEqual(view["title"], "현장 사진 목록을 정리해 주세요")
        self.assertEqual(view["request"], item["text"])
        self.assertEqual(len(view["steps"]), 1)
        self.assertEqual(view["steps"][0]["agent"], "dots1")
        self.assertEqual(view["steps"][0]["status"], "waiting")
        self.assertEqual(view["origin"], "팀 지시")
        request_file = self.store.inbox / ("%s-1.request.md" % room_id)
        self.assertTrue(request_file.is_file())
        self.assertIn(item["text"], request_file.read_text(encoding="utf-8"))
        waiting = self.store.open_requests("dots1")
        self.assertEqual([(r["room"], r["step"], r["agent"]) for r in waiting],
                         [(room_id, 1, "dots1")])

    def test_coding_instruction_also_goes_to_inbox_without_loop(self):
        item = {"id": "c-code", "text": "테스트 코드를 고쳐 주세요", "executor": "field",
                "executor_who": "코덱스2", "run_kind": "coding", "repo": "Jin",
                "loop": {"enabled": True, "maxRounds": 3}}
        with patch.object(ai_runner, "run", side_effect=AssertionError("CLI · 루프 금지")), \
                patch.object(ai_runner, "_coding", side_effect=AssertionError("작업 사본 금지")):
            ok, mode, summary, detail = server.run_command_action(item)
        self.assertTrue(ok)
        self.assertEqual(mode, "app-inbox")
        self.assertTrue(summary.endswith("다츠2에게 넘김(앱에서 답 받기)"), summary)
        view = self.store.detail(detail["roomId"])
        self.assertEqual([(s["agent"], s["name"]) for s in view["steps"]], [("dots2", "작업")])
        self.assertEqual(view["steps"][0]["status"], "waiting")

    def test_finish_item_records_handoff_summary_in_queue(self):
        self.store.create_room  # keep reference tidy
        item = {"id": "c-queue", "text": "피클1에게 맡길 기록 정리", "team": "publish",
                "executor": "publish", "executor_who": "피클", "source": "api", "kind": "지시",
                "status": "running", "attempts": 1, "at": "2026-12-17T09:00:00+09:00"}
        server.write_json(server.QUEUE_FILE, {"schema": "jin-command-queue/1", "items": [dict(item)]})
        with patch.object(ai_runner, "run", side_effect=AssertionError("CLI 실행 금지")):
            ok = server.finish_item(item)
        self.assertTrue(ok)
        saved = server.read_json(server.QUEUE_FILE, {})["items"][0]
        self.assertEqual(saved["status"], "done")
        self.assertEqual(saved["mode"], "app-inbox")
        self.assertTrue(saved["result_summary"].endswith("피클1에게 넘김(앱에서 답 받기)"),
                        saved["result_summary"])
        self.assertTrue(saved["result"]["roomId"])
        self.assertEqual(self.store.detail(saved["result"]["roomId"])["steps"][0]["agent"], "pickle1")


class TelegramDotsTest(unittest.TestCase):
    def test_parse_steps_reads_dots_and_pickle(self):
        self.assertEqual(rooms_telegram.parse_steps("다츠1"), [{"name": "", "agent": "dots1"}])
        self.assertEqual(rooms_telegram.parse_steps("기획 다츠2 > 검토 피클3"), [
            {"name": "기획", "agent": "dots2"}, {"name": "검토", "agent": "pickle3"}])
        self.assertEqual(rooms_telegram.parse_steps("다츠3"), [{"name": "", "agent": "dots3"}])

    def test_parse_new_room_reads_stage_dots1(self):
        parsed = rooms_telegram.parse_new_room("점검 작업방\n단계: 다츠1\n이번 주 기록을 정리해 주세요")
        self.assertEqual(parsed["title"], "점검 작업방")
        self.assertEqual(parsed["steps"], [{"name": "", "agent": "dots1"}])
        self.assertEqual(parsed["request"], "이번 주 기록을 정리해 주세요")
        self.assertEqual(parsed["approval"], "each")


if __name__ == "__main__":
    unittest.main()
