"""뮤즈 작업방 전용 실행. 실제 계정이나 CLI는 쓰지 않습니다."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ai_runner
import droidpod_link
import rooms_runner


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
        self.assertEqual(ai_runner.account_for("lead", "클로드", {"lead": "muse"}), "claude")
        self.assertEqual(ai_runner.account_for("meta"), "muse")
        with tempfile.TemporaryDirectory() as tmp, patch.object(ai_runner, "resolve_agent") as resolve:
            result = ai_runner._make_pass(Path(tmp), "Jin", "점검", account="muse", allow_live=True)
            resolve.assert_not_called()
            self.assertEqual(result["mode"], "local-check")
