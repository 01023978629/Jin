"""뮤즈 작업방 · 코딩 루프 실행. 실제 계정이나 CLI는 쓰지 않습니다."""
import os
from contextlib import nullcontext
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ai_runner
import droidpod_link
import rooms_runner
import server


class MuseTest(unittest.TestCase):
    def test_health_does_not_wait_for_cold_muse_probe(self):
        from test_api import ServerProcess, make_copy
        with tempfile.TemporaryDirectory() as tmp:
            base = make_copy(Path(tmp))
            srv = ServerProcess(base, worker=False, extra=["--slow-muse"])
            try:
                for url in ("/api/health", "/api/agent-settings"):
                    start = time.monotonic()
                    status, doc = srv.json(url)
                    self.assertLess(time.monotonic() - start, 4.5)
                    self.assertEqual(status, 200)
                    muse = next(a for a in doc.get("ai", doc)["accounts"] if a["id"] == "muse")
                    self.assertIn("확인 중", muse["reason"])
                (base / "release").touch()
                end = time.monotonic() + 3
                while time.monotonic() < end:
                    accounts = srv.json("/api/health")[1]["ai"]["accounts"]
                    if any(a["id"] == "muse" and a["ready"] for a in accounts):
                        break
                    time.sleep(0.05)
                else:
                    self.fail("상태 캐시 갱신 실패")
                self.assertEqual((base / "probes").read_text(), "1")
            finally:
                srv.stop()

    def test_prompt_cleanup_reports_delay_and_failure(self):
        with patch.object(rooms_runner.shutil, "rmtree", side_effect=PermissionError()), \
                patch.object(time, "monotonic", side_effect=[1, 2]), \
                patch.object(ai_runner, "record_swallowed_error") as log:
            rooms_runner._clean_prompt("fake")
            self.assertEqual([c.args[0] for c in log.call_args_list],
                             ["rooms_runner.prompt_cleanup", "rooms_runner.prompt_delay"])

    def test_lookup_login_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp), \
                patch.object(ai_runner.shutil, "which", return_value=None) as which, \
                patch.object(ai_runner, "_muse_cache", ("", 0, "")), \
                patch.object(ai_runner, "run_cmd", return_value=(1, "", "Not logged in", 5)) as run:
            self.assertEqual(ai_runner.resolve_agent("muse")["reason"], "뮤즈 코드가 설치돼 있지 않아요")
            path = Path(tmp) / "Programs" / "muse" / "muse.cmd"
            path.parent.mkdir(parents=True)
            path.touch()
            for _ in range(2):
                agent = ai_runner.resolve_agent("muse")
                self.assertEqual(agent["exe"], str(path))
                self.assertFalse(agent["ready"])
                self.assertEqual(agent["reason"], "뮤즈 로그인 필요 — 대표님이 터미널에서 muse login")
            run.assert_called_once()
            self.assertIn("usage", str(run.call_args.args[0]))
            which.return_value = "fake-muse"
            run.return_value = (0, "usage available", "", 5)
            self.assertTrue(ai_runner.resolve_agent("muse")["ready"])
            self.assertEqual(run.call_args.args[0], ["fake-muse", "usage"])

    def test_usage_without_plan_blocks_room(self):
        for output in ('{"allowance":null,"reason":"no_allowance"}', '{"allowance":null}', '{}',
                       "No subscription allowance (no_allowance)"):
            with patch.object(ai_runner, "muse_executable", return_value="fake-muse"), \
                    patch.object(ai_runner, "_muse_cache", ("", 0, "")), \
                    patch.object(ai_runner, "run_cmd", return_value=(0, output, "", 1)) as run:
                result = rooms_runner.execute("muse", "시험", 60, ".")
                self.assertFalse(result["ok"])
                self.assertEqual(result["reason"], "뮤즈 요금제 없음 — 대표님이 요금제를 고르면 켜져요")
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0], ["fake-muse", "usage", "--json"])
                self.assertEqual(run.call_args.kwargs["timeout"], 15)

    def test_usage_text_fallback_no_plan(self):
        with patch.object(ai_runner, "_muse_cache", ("", 0, "")), \
                patch.object(ai_runner, "run_cmd", side_effect=[
                    (2, "", "unknown flag", 1), (0, "No subscription allowance", "", 1)]) as run:
            self.assertEqual(ai_runner.muse_reason("fake-muse"), ai_runner.MUSE_NO_PLAN)
            self.assertEqual(run.call_args.args[0], ["fake-muse", "usage"])

    def test_prompt_file_stdout_cleanup_and_exit_codes(self):
        agent = dict(cli="muse", exe="fake-muse", ready=True, label="뮤즈", env={})
        paths = []

        def fake(args, cwd, **kwargs):
            self.assertEqual(args[:3], ["fake-muse", "exec", "--prompt-file"])
            path = Path(args[3])
            paths.append(path)
            self.assertEqual(path.read_bytes(), prompt.encode("utf-8"))
            self.assertEqual(kwargs["input_text"], "")
            self.assertNotIn(prompt, args)
            self.assertEqual(args[4:6], ["--workspace", str(cwd)])
            for option in ("--disable-write", "--disable-shell", "--disable-web-tools",
                           "--disable-request-user-input", "--no-session-log"):
                self.assertIn(option, args)
            self.assertEqual(args[args.index("--approval-mode") + 1], "never")
            self.assertEqual(args[args.index("--max-model-steps") + 1], "2")
            self.assertEqual(args[-2:], ["--model", "example"])
            return code, "답변", "비공개", 1

        prompt = "한글 요청 & %문자%"
        with tempfile.TemporaryDirectory() as tmp, patch.object(ai_runner, "resolve_agent", return_value=agent), \
                patch.object(ai_runner, "run_cmd", side_effect=fake):
            for code in (0, 1, 2, 130, 143):
                result = rooms_runner.execute("muse", prompt, 60, tmp, model="example")
                self.assertEqual(result["ok"], code == 0)
                self.assertEqual(result["text"], "" if code else "답변")
                self.assertFalse(paths[-1].exists())
                if code:
                    self.assertIn(str(code), result["reason"])
                    self.assertNotIn("비공개", result["reason"])

    def test_cmd_quoting_and_default_model(self):
        agent = {"cli": "muse", "exe": "fake dir/muse.cmd"}
        with patch.object(os, "name", "nt"):
            args = rooms_runner.cli_args(agent, "work & dir", "temp file")
            self.assertTrue(args.startswith('cmd /d /s /c ""fake dir/muse.cmd" "exec" "--prompt-file" "temp file"'))
            self.assertIn('"--workspace" "work & dir"', args)
            self.assertNotIn("--model", args)
            for char in '"\r\n%':
                with self.assertRaises(ValueError):
                    rooms_runner.cli_args(agent, "work" + char, "temp")

    @unittest.skipUnless(os.name == "nt", "Windows 배치 실행")
    def test_fake_batch_reads_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "fake cli"
            folder.mkdir()
            exe = folder / "muse.cmd"
            exe.write_bytes(b'@echo off\r\nif "%~1"=="usage" (echo ready & exit /b 0)\r\ntype "%~3"\r\n')
            with patch.object(ai_runner, "muse_executable", return_value=str(exe)), \
                    patch.object(ai_runner, "_muse_cache", ("", 0, "")):
                result = rooms_runner.execute("muse", "한글 & %요청%", 30, folder)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["text"], "한글 & %요청%")

    def test_no_customer_drafts_or_automatic_assignments(self):
        self.assertNotIn("muse", droidpod_link.DRAFT_AGENTS)
        self.assertEqual(ai_runner.account_for("lead", "클로드", {"lead": "muse"}), "muse")
        self.assertEqual(ai_runner.account_for("lead", "클로드", {"lead": "codex"}), "codex")
        self.assertEqual(ai_runner.account_for("meta"), "muse")

    def test_any_team_can_be_assigned_muse(self):
        saved = {"lead": "muse", "promo": "muse", "field": "codex2", "review": "codex3",
                 "meta": "muse", "publish": "none"}
        self.assertEqual(ai_runner.normalize_agent_accounts(saved), saved)
        self.assertEqual(ai_runner.account_for("promo", "코덱스1", saved), "muse")

    def test_team_account_settings_marks_muse_as_paid(self):
        app = (Path(__file__).resolve().parents[1] / "app.js").read_text(encoding="utf-8")
        self.assertIn("a.id === 'muse' && a.label.indexOf('유료') < 0 ? a.label + ' (유료)' : a.label", app)
        self.assertIn("뮤즈는 유료 요금제를 씁니다", app)

    def test_make_pass_runs_muse_cli_with_prompt_file_and_model(self):
        agent = dict(account="muse", cli="muse", exe="fake-muse", ready=True, label="뮤즈", env={}, reason="")
        seen = {}

        def fake(args, cwd, **kwargs):
            seen["args"], seen["kwargs"] = args, kwargs
            prompt_path = Path(args[args.index("--prompt-file") + 1])
            seen["prompt"] = prompt_path.read_bytes()
            seen["promptPath"] = prompt_path
            return 0, "뮤즈 작업 완료", "경고: " + str(prompt_path), 1500

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(ai_runner, "resolve_agent", return_value=agent), \
                patch.object(ai_runner, "_git_snapshot", return_value={}), \
                patch.object(ai_runner, "_python_files", return_value=[]), \
                patch.object(ai_runner, "run_cmd", side_effect=fake):
            make = ai_runner._make_pass(Path(tmp), "Jin", "점검 지시", allow_live=True,
                                        account="muse", muse_model="meta/example-1.0")
            self.assertFalse(seen["promptPath"].exists())
        args, kwargs = seen["args"], seen["kwargs"]
        self.assertEqual(args[:2], ["fake-muse", "exec"])
        self.assertEqual(args[args.index("--workspace") + 1], tmp)
        self.assertIn("점검 지시", seen["prompt"].decode("utf-8"))
        self.assertEqual(kwargs["input_text"], "")
        # 코딩 루프는 작업 폴더에 쓰고 명령을 돌릴 수 있게 두지만 웹 도구는 끈다.
        self.assertNotIn("--disable-write", args)
        self.assertNotIn("--disable-shell", args)
        for option in ("--disable-web-tools", "--disable-request-user-input", "--disable-reminders",
                       "--no-foreign-personal-context", "--no-session-log"):
            self.assertIn(option, args)
        self.assertEqual(args[args.index("--approval-mode") + 1], "never")
        self.assertEqual(args[args.index("--max-model-steps") + 1], str(ai_runner.MUSE_CODE_MAX_STEPS))
        self.assertGreater(ai_runner.MUSE_CODE_MAX_STEPS, ai_runner.MUSE_READ_MAX_STEPS)
        self.assertEqual(args[-2:], ["--model", "meta/example-1.0"])
        self.assertEqual((make["mode"], make["cli"], make["accountLabel"], make["exitCode"]),
                         ("live-cli", "muse", "뮤즈", 0))
        self.assertIn("뮤즈(muse)", make["summary"])
        self.assertIn("성공", make["summary"])
        self.assertIn("뮤즈 작업 완료", make["stdout"])
        # CLI 오류 출력에 임시 프롬프트 경로가 찍혀도 실행 기록에는 마스킹합니다.
        self.assertIn("<prompt>", make["stderr"])
        self.assertNotIn(str(seen["promptPath"].parent), make["stderr"])

    def test_make_pass_muse_default_model_and_off_switch(self):
        agent = dict(account="muse", cli="muse", exe="fake-muse", ready=True, label="뮤즈", env={}, reason="")
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(ai_runner, "resolve_agent", return_value=agent), \
                patch.object(ai_runner, "_git_snapshot", return_value={}), \
                patch.object(ai_runner, "_python_files", return_value=[]), \
                patch.object(ai_runner, "run_cmd", return_value=(0, "ok", "", 5)) as run:
            make = ai_runner._make_pass(Path(tmp), "Jin", "점검", allow_live=True, account="muse")
        self.assertEqual(make["mode"], "live-cli")
        args = run.call_args.args[0]
        self.assertNotIn("--model", args)

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(ai_runner, "resolve_agent") as resolve, \
                patch.object(ai_runner, "_git_snapshot", return_value={"changed": []}), \
                patch.object(ai_runner, "_python_files", return_value=[]), \
                patch.object(ai_runner, "run_cmd") as run:
            make = ai_runner._make_pass(Path(tmp), "Jin", "점검", allow_live=False, account="muse")
        resolve.assert_not_called()
        run.assert_not_called()
        self.assertEqual((make["mode"], make["cli"]), ("local-check", ""))
        self.assertIn(ai_runner.CLI_DISABLED_MESSAGE, make["stdout"])

    def test_make_pass_muse_unavailable_stays_local_check(self):
        for reason in ("뮤즈 코드가 설치돼 있지 않아요", ai_runner.MUSE_LOGIN, ai_runner.MUSE_NO_PLAN):
            agent = {"account": "muse", "label": "뮤즈", "cli": "muse", "exe": "", "env": {},
                     "ready": False, "reason": reason}
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(ai_runner, "resolve_agent", return_value=agent) as resolve, \
                    patch.object(ai_runner, "_git_snapshot", return_value={"changed": []}), \
                    patch.object(ai_runner, "_python_files", return_value=[]), \
                    patch.object(ai_runner, "run_cmd") as run:
                make = ai_runner._make_pass(Path(tmp), "Jin", "점검", allow_live=True, account="muse")
            resolve.assert_called_once_with("muse")
            run.assert_not_called()
            self.assertEqual((make["mode"], make["cli"]), ("local-check", ""))
            self.assertIn(reason, make["stdout"])

    def test_coding_loop_runs_muse_assigned_to_general_team(self):
        agent = {"account": "muse", "label": "뮤즈", "cli": "muse", "exe": "fake-muse",
                 "env": {}, "ready": True, "reason": ""}
        calls = []

        def fake(args, cwd, **kwargs):
            calls.append((args, kwargs))
            return 0, "고쳤습니다", "", 900

        review = {"phase": "review", "label": "2 · 검토하기", "ok": True, "exitCode": 0,
                  "durationMs": 5, "issues": [], "issues_found": 0, "tests_passed": 0,
                  "tests_total": 0, "tests_ok": True, "checks": [], "stdout": "", "stderr": "",
                  "diffStat": "", "gitStatus": "", "changed": [], "clean": True}
        with tempfile.TemporaryDirectory() as tmp:
            base, repo = Path(tmp), Path(tmp) / "repo"
            repo.mkdir()
            account = ai_runner.account_for("promo", "코덱스1", {"promo": "muse"})
            with patch.multiple(
                    ai_runner, RUNS_DIR=base / "runs", repo_path=lambda name: repo,
                    make_worktree=lambda path, r, rid: {"ok": True, "path": path, "branch": "b",
                                                        "base": "x", "label": "l"},
                    finish_worktree=lambda path, wt: {"used": True, "ok": True}), \
                    patch.object(ai_runner, "resolve_agent", return_value=agent) as resolve, \
                    patch.object(ai_runner, "_review_pass", return_value=dict(review)), \
                    patch.object(ai_runner, "_git_snapshot", return_value={}), \
                    patch.object(ai_runner, "_python_files", return_value=[]), \
                    patch.object(ai_runner, "run_cmd", side_effect=fake):
                doc = ai_runner.run(kind="coding", repo="Jin", text="점검 고치기", executor="promo",
                                    executor_who="코덱스1", account=account, allow_live=True,
                                    loop={"enabled": True, "maxRounds": 1}, muse_model="meta/example-1.0")
        resolve.assert_called_once_with("muse")
        self.assertEqual(len(calls), 1)
        args, kwargs = calls[0]
        self.assertEqual(args[:2], ["fake-muse", "exec"])
        self.assertEqual(args[-2:], ["--model", "meta/example-1.0"])
        self.assertEqual(kwargs["input_text"], "")
        make = doc["loop"]["rounds"][0]["make"]
        self.assertEqual((make["mode"], make["cli"], make["account"]), ("live-cli", "muse", "muse"))
        self.assertEqual((doc["account"], doc["mode"]), ("muse", "t3-loop"))
        self.assertEqual(doc["loop"]["roundsRun"], 1)
        self.assertTrue(doc["ok"], doc["summary"])

    def test_command_action_passes_saved_muse_model(self):
        item = {"id": "fake-command", "text": "점검", "executor": "promo", "executor_who": "코덱스1"}
        cases = (({}, "codex", ""),
                 ({"agentAccounts": {"promo": "muse"}, "museModel": "meta/example-1.0"},
                  "muse", "meta/example-1.0"),
                 ({"agentAccounts": {"promo": "muse"}}, "muse", ""))
        for settings, account, model in cases:
            with self.subTest(settings=settings), \
                    patch.object(server, "load_runtime", return_value={"settings": settings}), \
                    patch.object(server.ai_runner, "run", return_value={"ok": True}) as run:
                server._command_action(item, nullcontext)
            run.assert_called_once()
            self.assertEqual((run.call_args.kwargs.get("account"),
                              run.call_args.kwargs.get("muse_model")), (account, model))
