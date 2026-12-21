#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""팀별 AI 계정 선택 · 실행 기록 · 설정 API 검사. 실제 AI CLI 는 실행하지 않습니다."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import ai_runner  # noqa: E402
import server  # noqa: E402
from test_api import ServerProcess, make_copy  # noqa: E402

DEFAULT_ACCOUNTS = {"lead": "claude", "promo": "codex", "field": "codex2", "review": "codex3", "meta": "muse", "publish": "none"}
AGENT_SETTINGS = "/api/agent-settings"


def fake_auth(root, folder):
    auth = root / folder / "auth.json"
    auth.parent.mkdir(parents=True, exist_ok=True)
    auth.touch()
    return auth


def git_only(args, cwd, timeout=30, env=None, input_text=None):
    if args[0] != "git":
        raise AssertionError("로컬 검사에서 예상하지 못한 명령: %r" % args)
    return 0, "", "", 1


class AccountSelectionTest(unittest.TestCase):
    def test_account_for_defaults(self):
        for team, who in (("lead", "클로드"), ("promo", "코덱스1"),
                          ("field", "코덱스2"), ("review", "코덱스3"), ("publish", "피클 · 레몬")):
            with self.subTest(team=team):
                self.assertEqual(ai_runner.account_for(team, who), DEFAULT_ACCOUNTS[team])

    def test_account_for_uses_valid_saved_override(self):
        self.assertEqual(ai_runner.account_for("promo", "코덱스1", {"promo": "codex3"}), "codex3")
        self.assertEqual(ai_runner.account_for("promo", "코덱스1", {"promo": "none"}), "none")
        self.assertEqual(ai_runner.account_for("promo", " 코덱스1 ", {"promo": "unknown"}), "codex")
        self.assertEqual(ai_runner.account_for("promo", "미정"), "none")

    def test_normalize_cli_timeout(self):
        for value, expected in ((None, 600), ("abc", 600), (True, 600), (5, 60),
                                (99999, 3600), ("1200", 1200), (300.9, 300),
                                ("300.9", 600), (60, 60), (3600, 3600)):
            with self.subTest(value=value):
                actual = ai_runner.normalize_cli_timeout(value)
                self.assertIs(type(actual), int)
                self.assertEqual(actual, expected)

    def test_normalize_agent_accounts(self):
        self.assertEqual(ai_runner.normalize_agent_accounts([("promo", "codex")]), {})
        self.assertEqual(ai_runner.normalize_agent_accounts({
            "promo": "codex", "p": "none", "x" * 32: "codex3", "x" * 33: "claude",
            "": "codex", 42: "codex2", "lead": "unknown", "field": ["codex2"],
        }), {"promo": "codex", "p": "none", "x" * 32: "codex3"})


class RunnerAccountTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.home = self.base / "agent-home"
        self.home.mkdir()
        self.repo = self.base / "repo"
        self.repo.mkdir()

        env = patch.dict(os.environ, {"JIN_AGENT_HOME_ROOT": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        files = patch.multiple(ai_runner, ROOT=self.base, LIVE_FILE=self.base / "live.json",
                               LIVE_LOCAL=self.base / "live.local.json", RUNS_DIR=self.base / "runs",
                               RUNTIME_FILE=self.base / "runtime.json")
        files.start()
        self.addCleanup(files.stop)
        which = patch.object(ai_runner.shutil, "which", side_effect=self.fake_which)
        self.which = which.start()
        self.addCleanup(which.stop)
        run_cmd = patch.object(ai_runner, "run_cmd", side_effect=git_only)
        self.run_cmd = run_cmd.start()
        self.addCleanup(run_cmd.stop)

    @staticmethod
    def fake_which(cli):
        return {"codex": "codex-test.exe", "claude": "claude-test.exe"}.get(cli)

    def test_resolve_codex2_checks_auth_without_opening_it(self):
        auth = fake_auth(self.home, ".codex-2")
        with patch("builtins.open", side_effect=AssertionError("로그인 파일 열기 금지")) as builtin_open, \
                patch("io.open", side_effect=AssertionError("로그인 파일 열기 금지")) as io_open:
            agent = ai_runner.resolve_agent("codex2")
        builtin_open.assert_not_called()
        io_open.assert_not_called()
        self.which.assert_called_once_with("codex")
        self.assertEqual(agent, {"account": "codex2", "label": "코덱스2", "cli": "codex",
                                 "exe": "codex-test.exe", "env": {"CODEX_HOME": str(auth.parent)},
                                 "ready": True, "reason": ""})

    def test_resolve_reports_missing_auth_or_executable(self):
        agent = ai_runner.resolve_agent("codex2")
        self.assertFalse(agent["ready"])
        self.assertEqual(agent["reason"], "코덱스2 로그인 정보가 없습니다 (codex login 필요)")

        fake_auth(self.home, ".codex-2")
        self.which.side_effect = None
        self.which.return_value = None
        agent = ai_runner.resolve_agent("codex2")
        self.assertFalse(agent["ready"])
        self.assertEqual(agent["exe"], "")
        self.assertEqual(agent["reason"], "codex CLI 를 찾지 못했습니다")

    def test_resolve_none_and_unknown_skip_cli_lookup(self):
        for account in ("none", "unknown"):
            with self.subTest(account=account):
                self.assertEqual(ai_runner.resolve_agent(account), {
                    "account": "none", "label": "부르지 않음", "cli": "", "exe": "", "env": {},
                    "ready": False, "reason": "이 팀에는 부를 AI 계정이 정해져 있지 않습니다",
                })
        self.which.assert_not_called()

    def test_resolve_claude_has_no_codex_home(self):
        agent = ai_runner.resolve_agent("claude")
        self.which.assert_called_once_with("claude")
        self.assertTrue(agent["ready"])
        self.assertEqual(agent["env"], {})

    @patch.dict(os.environ, PATH="")
    def test_make_pass_passes_prompt_and_account_environment(self):
        prompt = "작업 지시\n한글과 공백을 확인"
        cases = (("codex", "코덱스1", "codex", ".codex"), ("codex2", "코덱스2", "codex", ".codex-2"),
                 ("codex3", "코덱스3", "codex", ".codex-3"), ("claude", "클로드", "claude", ""))
        for account, label, cli, folder in cases:
            with self.subTest(account=account):
                env = {"CI": "1", "NO_COLOR": "1", "PYTHONDONTWRITEBYTECODE": "1"}
                if folder:
                    env["CODEX_HOME"] = str(fake_auth(self.home, folder).parent)
                    args = ["codex-test.exe", "exec", "--cd", str(self.repo), "--sandbox",
                            "workspace-write", "--color", "never", "-"]
                else:
                    args = ["claude-test.exe", "-p"]

                def fake_run(command, cwd, timeout=30, env=None, input_text=None):
                    if command == args:
                        home = env.get("CODEX_HOME", "")
                        return 0, "테스트 출력 " + home, "테스트 오류 " + home, 12300
                    return git_only(command, cwd, timeout, env, input_text)

                self.run_cmd.reset_mock()
                self.run_cmd.side_effect = fake_run
                make = ai_runner._make_pass(self.repo, "Jin", prompt, allow_live=True,
                                            account=account, cli_timeout=1200)
                cli_calls = [call for call in self.run_cmd.call_args_list if call.args[0][0] != "git"]
                self.assertEqual(len(cli_calls), 1)
                cli_call = cli_calls[0]
                self.assertEqual(cli_call.args, (args, self.repo))
                self.assertEqual(cli_call.kwargs["timeout"], 1200)
                self.assertEqual(cli_call.kwargs["env"], env)
                self.assertIn(prompt, cli_call.kwargs["input_text"])
                self.assertEqual(make["mode"], "live-cli")
                self.assertEqual((make["account"], make["accountLabel"], make["cli"], make["timeoutSec"]),
                                 (account, label, cli, 1200))
                self.assertEqual(make["summary"], "만들기 · %s(%s) · 성공 · 12.3초" % (label, cli))
                if folder:
                    for stream in ("stdout", "stderr"):
                        self.assertNotIn(env["CODEX_HOME"], make[stream])
                        self.assertNotIn(folder, make[stream])

    def test_cli_wait_expires_before_process_launch(self):
        import heavy_queue
        fake_auth(self.home, ".codex")
        gate = heavy_queue.HeavyQueue(lambda: dict(heavy_queue.DEFAULTS, heavyWaitMin=0.001),
                                      memory=lambda: (5, 50))
        with self.assertRaises(heavy_queue.WaitExpired):
            ai_runner._make_pass(self.repo, "Jin", "check", allow_live=True,
                                 account="codex", cli_slot=gate.slot)
        self.run_cmd.assert_not_called()

    def test_no_assignment_stays_local(self):
        make = ai_runner._make_pass(self.repo, "Jin", "점검", allow_live=True, account="none")
        self.assertEqual((make["mode"], make["cli"]), ("local-check", ""))
        self.assertIn("[부르지 않음] 이 팀에는 부를 AI 계정이 정해져 있지 않습니다", make["stdout"])
        self.which.assert_not_called()

    def test_run_records_actual_subscription_without_changing_assignment(self):
        fake_auth(self.home, ".codex")  # 코덱스1도 쓸 수 있지만 클로드가 먼저입니다.

        def fake_run(args, cwd, **kwargs):
            if args == ["claude-test.exe", "-p"]:
                return 0, "검토 결과", "", 12
            return git_only(args, cwd, **kwargs)

        self.run_cmd.side_effect = fake_run
        with patch.object(ai_runner, "repo_path", return_value=self.repo), \
                patch.object(ai_runner, "make_worktree", return_value={"ok": True, "path": self.repo}), \
                patch.object(ai_runner, "finish_worktree", return_value={}):
            doc = ai_runner.run(kind="coding", text="검토", allow_live=True, account="codex3")
        self.assertTrue(doc["ok"], doc["summary"])
        saved = json.loads((self.base / "runs" / (doc["id"] + ".json")).read_text(encoding="utf-8"))
        self.assertEqual(saved["account"], "codex3")
        make = saved["loop"]["rounds"][0]["make"]
        self.assertEqual((make["account"], make["accountLabel"], make["cli"]), ("claude", "클로드", "claude"))
        self.assertEqual(make["hits"], [])
        self.assertIn("코덱스3 로그인 정보가 없습니다", make["skipped"]["codex3"])
        self.assertIn(make["skipped"]["codex3"], make["stdout"])
        self.assertIn("→ 클로드", make["stdout"])
        self.assertIn("코덱스3 로그인 정보가 없습니다", make["summary"])
        self.assertIn("→ 클로드", make["summary"])
        self.assertNotIn("한도 소진", make["stdout"])

    def test_skips_and_limits_use_the_replacement_home_and_separate_logs(self):
        home = str(fake_auth(self.home, ".codex-2").parent)

        def fake_run(args, cwd, **kwargs):
            if args[0] == "claude-test.exe":
                return 1, "You've hit your session limit", "", 2
            if args[0] == "codex-test.exe":
                self.assertEqual(kwargs["env"]["CODEX_HOME"], home)
                return 0, home, "", 3
            return git_only(args, cwd, **kwargs)

        self.run_cmd.side_effect = fake_run
        slot = MagicMock()
        with patch.object(ai_runner, "paid_run") as paid:
            make = ai_runner._make_pass(self.repo, "Jin", "점검", allow_live=True, account="codex3", cli_slot=slot)
        slot.assert_called_once_with()
        self.assertEqual((make["account"], make["hits"]), ("codex2", ["claude"]))
        self.assertEqual(list(make["skipped"]), ["codex3", "codex"])
        self.assertIn("한도 소진 · claude → codex2", make["stdout"])
        self.assertIn("<home>", make["stdout"])
        self.assertNotIn(".codex-2", make["stdout"])
        paid.assert_not_called()

    def test_no_ready_subscription_stops_with_assigned_reason_before_review(self):
        self.which.side_effect = {"codex": "codex-test.exe"}.get
        slot = MagicMock()
        with patch.object(ai_runner, "_review_pass") as review, patch.object(ai_runner, "paid_run") as paid:
            result = ai_runner._coding_loop(self.repo, "Jin", "점검", ai_runner.normalize_loop(),
                                            allow_live=True, account="codex2", cli_slot=slot)
        self.assertEqual((result["ok"], result["exit_code"]), (False, 126))
        self.assertIn("코덱스2 로그인 정보가 없습니다", result["stderr"])
        self.assertEqual(result["loop"]["stoppedReason"], "subscription_unavailable")
        self.assertEqual(result["loop"]["roundsRun"], 1)
        slot.assert_not_called()
        review.assert_not_called()
        paid.assert_not_called()

    def test_run_records_and_passes_along_account_and_timeout(self):
        for loop_enabled, options, expected in (
            (True, {"cli_timeout": "1200"}, ("codex2", "코덱스2", 1200)),
            (False, {"account": "codex3"}, ("codex3", "코덱스3", 600)),
        ):
            with self.subTest(loop_enabled=loop_enabled):
                with patch.object(ai_runner, "repo_path", return_value=self.repo):
                    doc = ai_runner.run(kind="coding", text="점검", executor="field", executor_who="코덱스2",
                                        loop={"enabled": loop_enabled, "maxRounds": 1}, **options)
                self.assertTrue(doc["ok"], doc["summary"])
                saved = json.loads((self.base / "runs" / (doc["id"] + ".json")).read_text(encoding="utf-8"))
                self.assertEqual((saved["executor"], saved["executorWho"]), ("field", "코덱스2"))
                self.assertEqual((saved["account"], saved["accountLabel"], saved["cliTimeoutSec"]), expected)
                make = saved["loop"]["rounds"][0]["make"]
                self.assertEqual((make["account"], make["accountLabel"], make["timeoutSec"]), expected)


class AgentSettingsApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = make_copy(Path(tmp.name))
        cls.runtime = cls.base / "data" / "runtime-state.json"
        cls.initial_runtime = cls.runtime.read_bytes()
        (cls.base / "data" / "live-state.json").write_bytes(b'{"teams": []}\n')
        home = cls.base / "agent-settings-home"
        fake_auth(home, ".codex-2")

        # 사본 서버 프로세스 안에서도 계정 확인만 모의하고 외부 명령은 막습니다.
        bootstrap = r"""
import runpy
import subprocess
import sys
from unittest.mock import patch

sys.path.insert(0, 'scripts')
import ai_runner

with patch.object(ai_runner.shutil, 'which', side_effect={'codex': 'codex-test.exe', 'claude': 'claude-test.exe'}.get), \
     patch.object(ai_runner, 'run_cmd', side_effect=AssertionError('unexpected command')), \
     patch.object(subprocess, 'Popen', side_effect=AssertionError('unexpected subprocess')):
    runpy.run_path(sys.argv.pop(1), run_name='__main__')
"""
        popen = subprocess.Popen

        def start_with_mocks(args, **kwargs):
            return popen([args[0], "-B", "-c", bootstrap, *args[1:]], **kwargs)

        with patch.dict(os.environ, {"JIN_AGENT_HOME_ROOT": str(home), "NO_PROXY": "127.0.0.1"}), \
                patch.object(subprocess, "Popen", side_effect=start_with_mocks):
            cls.srv = ServerProcess(cls.base, worker=False)
        cls.addClassCleanup(cls.srv.stop)

    def setUp(self):
        self.runtime.write_bytes(self.initial_runtime)
        env = patch.dict(os.environ, {"NO_PROXY": "127.0.0.1"})
        env.start()
        self.addCleanup(env.stop)

    def test_stall_and_heavy_settings_together_and_separately(self):
        for body, expected in [({"heavyMax": 1, "cliStallMin": 7}, (1, 7)),
                               ({"heavyMax": 3}, (3, 7)), ({"cliStallMin": 5}, (3, 5))]:
            status, doc = self.srv.json(AGENT_SETTINGS, "POST", body)
            self.assertEqual(status, 200, doc)
            saved = self.srv.json(AGENT_SETTINGS)[1]
            self.assertEqual((saved["heavyMax"], saved["cliStallMin"]), expected)

    def test_stall_minutes_are_independent_and_persisted(self):
        self.assertEqual(self.srv.json(AGENT_SETTINGS)[1]["cliStallMin"], 20)
        for bad in (True, 0, -1, None, "5", 1.5):
            self.assertEqual(self.srv.json(AGENT_SETTINGS, "POST", {"cliStallMin": bad})[0], 400)
        status, doc = self.srv.json(AGENT_SETTINGS, "POST", {"cliStallMin": 4})
        self.assertEqual((status, doc["cliTimeoutSec"], doc["cliStallMin"]), (200, 600, 4))
        self.srv.json("/api/runtime", "POST", {"settings": {"cliStallMin": 9}})
        self.assertEqual(self.srv.json(AGENT_SETTINGS)[1]["cliStallMin"], 4)

    def test_muse_model_runtime_cannot_override_or_load_invalid_id(self):
        self.assertEqual(self.srv.json(AGENT_SETTINGS, "POST", {"museModel": "meta/test"})[0], 200)
        for bad in ("bad id", {"id": "other"}, "a" * 129, "other"):
            self.assertEqual(self.srv.json("/api/runtime", "POST", {"settings": {"museModel": bad}})[0], 200)
            self.assertEqual(self.srv.json(AGENT_SETTINGS)[1]["museModel"], "meta/test")
        for bad in ("bad id", {}, "a" * 129):
            self.runtime.write_text(json.dumps({"settings": {"museModel": bad}}), encoding="utf-8")
            self.assertEqual(self.srv.json(AGENT_SETTINGS)[1]["museModel"], "")

    def test_muse_model_and_room_only_account(self):
        for model in ("meta/example-1.0", ""):
            status, doc = self.srv.json(AGENT_SETTINGS, "POST", {"museModel": model})
            self.assertEqual((status, doc["museModel"]), (200, model))
            self.assertEqual(self.srv.json(AGENT_SETTINGS)[1]["museModel"], model)
        for bad in ({"museModel": "%bad%"}, {"agentAccounts": {"lead": "muse"}}):
            self.assertEqual(self.srv.json(AGENT_SETTINGS, "POST", bad)[0], 400)

    def test_get_defaults_and_account_status(self):
        status, doc = self.srv.json(AGENT_SETTINGS)
        self.assertEqual(status, 200, doc)
        self.assertTrue(doc["ok"])
        self.assertIs(type(doc["cliTimeoutSec"]), int)
        self.assertEqual(doc["cliTimeoutSec"], 600)
        self.assertEqual(doc["agentAccounts"], DEFAULT_ACCOUNTS)
        self.assertEqual([(a["id"], a["label"], a["cli"], a["ready"]) for a in doc["accounts"]], [
            ("claude", "클로드", "claude", True),
            ("claude-api", "클로드 API (사용량 과금)", "claude", ai_runner.claude_api_credential.is_registered()),
            ("codex", "코덱스1", "codex", False),
            ("codex2", "코덱스2", "codex", True), ("codex3", "코덱스3", "codex", False),
            ("muse", "뮤즈", "muse", False),
            ("dots1", "다츠1", "", True), ("dots2", "다츠2", "", True), ("dots3", "다츠3", "", True),
            ("pickle1", "피클1", "", True), ("pickle2", "피클2", "", True),
            ("pickle3", "피클3", "", True), ("pickle4", "피클4", "", True),
            ("none", "부르지 않음", "", False),
        ])
        for entry in doc["accounts"]:
            self.assertEqual(set(entry), {"id", "label", "cli", "ready", "reason"})
            if ai_runner.is_app_account(entry["id"]):
                self.assertTrue(entry["ready"])
                self.assertEqual(entry["reason"], ai_runner.APP_ACCOUNT_REASON)
            else:
                self.assertEqual(bool(entry["reason"]), not entry["ready"])
        response_text = json.dumps(doc)
        for private in ("agent-settings-home", "codex-test.exe", "claude-test.exe", "auth.json"):
            self.assertNotIn(private, response_text)

    def test_post_saves_merges_and_updates_health(self):
        status, before = self.srv.json("/api/logs")
        self.assertEqual(status, 200, before)
        status, doc = self.srv.json(AGENT_SETTINGS, "POST", {"cliTimeoutSec": 1200,
                                                           "agentAccounts": {"promo": "codex3"}})
        self.assertEqual(status, 200, doc)
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["cliTimeoutSec"], 1200)
        self.assertEqual(doc["agentAccounts"], dict(DEFAULT_ACCOUNTS, promo="codex3"))
        status, after = self.srv.json("/api/logs")
        self.assertEqual(status, 200, after)
        self.assertEqual(len(after["logs"]), len(before["logs"]) + 1)
        self.assertEqual(after["logs"][0]["kind"], "settings")

        status, doc = self.srv.json(AGENT_SETTINGS, "POST", {"agentAccounts": {"field": "none"}})
        self.assertEqual(status, 200, doc)
        self.assertEqual(doc["cliTimeoutSec"], 1200)
        self.assertEqual(doc["agentAccounts"], dict(DEFAULT_ACCOUNTS, promo="codex3", field="none"))
        self.assertEqual(self.srv.json(AGENT_SETTINGS), (200, doc))
        saved = json.loads(self.runtime.read_text(encoding="utf-8"))["settings"]
        self.assertEqual(saved["cliTimeoutSec"], 1200)
        self.assertEqual(saved["agentAccounts"], {"promo": "codex3", "field": "none"})
        status, health = self.srv.json("/api/health")
        self.assertEqual(status, 200, health)
        for key in ("cliTimeoutSec", "agentAccounts", "accounts"):
            self.assertEqual(health["ai"][key], doc[key])

    def test_heavy_settings(self):
        limits = dict(heavyMax=1, heavyMinFreePct=15, heavyMaxCommitPct=85, heavyWaitMin=10)
        self.assertEqual(self.srv.json(AGENT_SETTINGS, "POST", limits)[0], 200)
        settings = self.srv.json("/api/runtime")[1]["runtime"]["settings"]
        self.assertEqual({k: settings[k] for k in limits}, limits)
        self.assertEqual(self.srv.json("/api/health")[1]["heavy"]["max"], 1)
        for key, value in (("heavyMax", True), ("heavyMinFreePct", -1),
                           ("heavyMaxCommitPct", 101), ("heavyWaitMin", 0)):
            self.assertEqual(self.srv.json(AGENT_SETTINGS, "POST", {key: value})[0], 400)

    def test_post_rejects_invalid_settings(self):
        for body in ({"cliTimeoutSec": 30}, {"cliTimeoutSec": True}, {"cliTimeoutSec": 3601},
                     {"cliTimeoutSec": "1200"}, {"agentAccounts": {"unknown-team": "codex"}},
                     {"agentAccounts": {"promo": "unknown-account"}}, {},
                     {"cliTimeoutSec": 1200, "agentAccounts": {"promo": "unknown-account"}}):
            with self.subTest(body=body):
                status, doc = self.srv.json(AGENT_SETTINGS, "POST", body)
                self.assertEqual(status, 400, doc)
                self.assertEqual(doc.get("error"), "bad_setting")
        self.assertEqual(self.runtime.read_bytes(), self.initial_runtime)

    def test_post_ignores_allow_live_cli(self):
        status, doc = self.srv.json(AGENT_SETTINGS, "POST", {"cliTimeoutSec": 300, "allowLiveCli": True})
        self.assertEqual(status, 200, doc)
        self.assertEqual(doc["cliTimeoutSec"], 300)
        status, health = self.srv.json("/api/health")
        self.assertEqual(status, 200, health)
        self.assertIs(health["ai"]["allowLiveCli"], False)

    def test_runtime_post_cannot_change_agent_settings(self):
        initial = json.loads(self.initial_runtime)
        saved = {"cliTimeoutSec": 300, "agentAccounts": {"promo": "codex2"}}
        initial["settings"].update(saved)
        self.runtime.write_bytes(json.dumps(initial).encode("utf-8"))
        status, doc = self.srv.json("/api/runtime", "POST", {
            "settings": {"cliTimeoutSec": 1200, "agentAccounts": {"promo": "codex3"}},
        })
        self.assertEqual(status, 200, doc)
        status, doc = self.srv.json("/api/runtime")
        self.assertEqual(status, 200, doc)
        settings = doc["runtime"]["settings"]
        for key, value in saved.items():
            self.assertEqual(settings[key], value)

    def test_post_rejects_foreign_host_header(self):
        status, doc = self.srv.json(AGENT_SETTINGS, "POST", {"cliTimeoutSec": 1200},
                                    headers={"Host": "example.invalid:%d" % self.srv.port})
        self.assertEqual(status, 403, doc)


class AgentSettingsServerTest(unittest.TestCase):
    def test_post_requires_this_pc(self):
        # 와이파이에 연 서버(0.0.0.0)에 다른 기기가 보낸 요청입니다. 실제 소켓은 열지 않습니다.
        handler = server.Handler.__new__(server.Handler)
        handler.server = SimpleNamespace(server_address=("0.0.0.0", 49152))
        handler.client_address = ("192.168.0.23", 50000)
        handler.path = AGENT_SETTINGS
        with patch.object(handler, "_read_body", return_value=b'{"cliTimeoutSec": 1200}'), \
                patch.object(handler, "_body", side_effect=AssertionError("설정을 저장하면 안 됩니다")), \
                patch.object(handler, "_err") as error:
            handler._route("POST")
        error.assert_called_once()
        self.assertEqual(error.call_args.args[:2], (403, "local_only"))

    @patch.object(server.HEAVY, "memory", lambda: (50, 50))  # 시험 PC의 메모리 대기 제외
    def test_run_command_action_passes_saved_account_and_timeout(self):
        item = {"id": "fake-command", "text": "점검", "executor": "promo", "executor_who": "코덱스1"}
        for settings, account, seconds in (({}, "codex", 600),
                                           ({"agentAccounts": {"promo": "codex3"}, "cliTimeoutSec": 1200},
                                            "codex3", 1200),
                                           ({"agentAccounts": {"promo": "unknown"}, "cliTimeoutSec": 5},
                                            "codex", 60)):
            with self.subTest(settings=settings):
                with patch.object(server, "load_runtime", return_value={"settings": settings}), \
                        patch.object(server.ai_runner, "run", return_value={"ok": True}) as run:
                    server.run_command_action(item)
                run.assert_called_once()
                self.assertEqual((run.call_args.kwargs.get("account"), run.call_args.kwargs.get("cli_timeout")),
                                 (account, seconds))


if __name__ == "__main__":
    unittest.main(verbosity=2)
