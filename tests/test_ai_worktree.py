#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""임시 Git worktree의 실행 격리와 정리를 검사합니다. AI CLI는 모의합니다."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import ai_runner  # noqa: E402
import server  # noqa: E402


class RunnerWorktreeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="jin-ai-test-")
        # TemporaryDirectory는 Windows의 읽기 전용 .git 파일도 정리합니다.
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = self.base / "repo"
        self.worktrees = self.base / "worktrees"
        self.home = self.base / "agent-home"
        self.runs = self.base / "runs"
        templates = self.base / "git-templates"
        for folder in (self.repo, self.worktrees, self.home, templates):
            folder.mkdir()
        git_config = self.base / "gitconfig"
        git_config.touch()

        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update({"JIN_AI_WORKTREE_ROOT": str(self.worktrees), "JIN_AGENT_HOME_ROOT": str(self.home),
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(git_config),
                    "GIT_TEMPLATE_DIR": str(templates), "GIT_CEILING_DIRECTORIES": str(self.base),
                    "GIT_ALLOW_PROTOCOL": ""})
        env_patch = patch.dict(os.environ, env, clear=True)
        env_patch.start()
        self.addCleanup(env_patch.stop)

        files = patch.multiple(ai_runner, RUNS_DIR=self.runs,
                               _pycache_env=lambda: {"PYTHONPYCACHEPREFIX": str(self.base / "pycache"),
                                                     "PYTHONDONTWRITEBYTECODE": "1"})
        files.start()
        self.addCleanup(files.stop)
        agent = patch.object(ai_runner, "resolve_agent", return_value={
            "account": "codex2", "label": "코덱스2", "cli": "codex", "exe": "codex-test.exe",
            "env": {"CODEX_HOME": str(self.home)}, "ready": True, "reason": "",
        })
        self.resolve_agent = agent.start()
        self.addCleanup(agent.stop)
        self.real_run_cmd = ai_runner.run_cmd
        commands = patch.object(ai_runner, "run_cmd", side_effect=self.fake_run_cmd)
        self.run_cmd = commands.start()
        self.addCleanup(commands.stop)

    def fake_run_cmd(self, args, cwd, timeout=30, env=None, input_text=None):
        cwd = Path(cwd).resolve()
        self.assertEqual(os.path.commonpath([str(cwd), str(self.base)]), str(self.base), cwd)
        if "codex-test.exe" in args:
            (cwd / "ai-change.py").write_bytes(b"value = 1\n")
            return 0, "ok", "", 5
        if args[0] not in ("git", sys.executable) and Path(args[0]).name not in ("node", "node.exe"):
            self.fail("예상하지 못한 명령: %r" % args)
        return self.real_run_cmd(args, cwd, timeout=timeout, env=env, input_text=input_text)

    def git(self, *args):
        rc, out, err, _ms = self.run_cmd(["git", *args], self.repo)
        self.assertEqual(rc, 0, err or out)
        return out

    def init_repo(self):
        self.git("init", "-q")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "--allow-empty", "-qm", "base")

    def run_coding(self, allow_live):
        with patch.object(ai_runner, "repo_path", return_value=self.repo):
            return ai_runner.run(kind="coding", text="점검", account="codex2", allow_live=allow_live,
                                 loop={"enabled": True, "maxRounds": 1})

    def cli_calls(self):
        return [call for call in self.run_cmd.call_args_list if "codex-test.exe" in call.args[0]]

    def test_make_and_finish_clean_worktree(self):
        self.init_repo()
        wt = ai_runner.make_worktree(self.repo, "Jin", "clean")
        folder = self.worktrees / "Jin-clean"
        branch = "jin-ai/clean"
        base = self.git("rev-parse", "HEAD")[:12]
        self.assertEqual(wt, {"ok": True, "path": folder, "branch": branch, "base": base,
                              "label": "jin-ai-worktrees/Jin-clean"})
        self.assertTrue((folder / ".git").is_file())
        self.assertEqual(self.git("branch", "--list", branch).lstrip("+ "), branch)

        self.assertEqual(ai_runner.finish_worktree(self.repo, wt), {
            "used": True, "ok": True, "branch": branch, "base": base, "label": wt["label"],
            "changed": 0, "kept": False, "removed": True, "reason": "",
        })
        self.assertFalse(folder.exists())
        self.assertEqual(self.git("branch", "--list", branch), "")

    def test_finish_keeps_changed_worktree_and_branch(self):
        self.init_repo()
        wt = ai_runner.make_worktree(self.repo, "Jin", "changed")
        self.assertTrue(wt["ok"], wt)
        changed = wt["path"] / "change.txt"
        changed.write_bytes(b"test change\n")

        result = ai_runner.finish_worktree(self.repo, wt)
        self.assertTrue(result["kept"], result)
        self.assertFalse(result["removed"])
        self.assertGreaterEqual(result["changed"], 1)
        self.assertEqual(changed.read_bytes(), b"test change\n")
        self.assertEqual(self.git("branch", "--list", wt["branch"]).lstrip("+ "), wt["branch"])

    def test_live_run_uses_worktree_and_saves_masked_metadata(self):
        self.init_repo()
        doc = self.run_coding(allow_live=True)

        self.assertTrue(doc["ok"], doc["summary"])
        self.assertEqual(doc["loop"]["roundsRun"], 1)
        folder = self.worktrees / ("Jin-" + doc["id"])
        self.resolve_agent.assert_called_once_with("codex2")
        cli_call, = self.cli_calls()
        args, cwd = cli_call.args
        self.assertEqual(cwd, folder)
        self.assertEqual(Path(args[args.index("--cd") + 1]), folder)
        self.assertEqual(args[args.index("--sandbox") + 1], "workspace-write")
        compile_cwds = [call.args[1] for call in self.run_cmd.call_args_list
                        if call.args[0][:3] == [sys.executable, "-m", "py_compile"]]
        self.assertEqual(compile_cwds, [folder])
        self.assertEqual((folder / "ai-change.py").read_bytes(), b"value = 1\n")
        self.assertEqual(self.git("status", "--porcelain"), "")

        wt = doc["worktree"]
        self.assertTrue(wt["used"] and wt["ok"] and wt["kept"], wt)
        self.assertEqual(wt["branch"], "jin-ai/" + doc["id"])
        saved = (self.runs / (doc["id"] + ".json")).read_text(encoding="utf-8")
        self.assertEqual(json.loads(saved)["worktree"], wt)
        for path in (str(self.base), self.base.as_posix()):
            self.assertNotIn(json.dumps(path, ensure_ascii=False)[1:-1].casefold(), saved.casefold())

    def test_disabled_run_skips_worktree_and_cli(self):
        self.init_repo()
        with patch.object(ai_runner, "make_worktree", wraps=ai_runner.make_worktree) as make:
            doc = self.run_coding(allow_live=False)

        self.assertTrue(doc["ok"], doc["summary"])
        self.assertEqual(doc["worktree"], {"used": False, "ok": True, "reason": ""})
        self.assertEqual(list(self.worktrees.iterdir()), [])
        make.assert_not_called()
        self.resolve_agent.assert_not_called()
        self.assertEqual(self.cli_calls(), [])

    def test_missing_git_repo_falls_back_without_cli(self):
        doc = self.run_coding(allow_live=True)

        self.assertTrue(doc["summary"].startswith("작업 폴더를 만들지 못해 AI 를 부르지 않았습니다"), doc["summary"])
        self.assertEqual(doc["worktree"], {"used": False, "ok": False,
                                           "reason": "git 저장소가 아니거나 커밋이 없습니다"})
        self.assertEqual(doc["loop"]["rounds"][0]["make"]["mode"], "local-check")
        self.assertEqual(list(self.worktrees.iterdir()), [])
        self.resolve_agent.assert_not_called()
        self.assertEqual(self.cli_calls(), [])

    def test_loop_exception_still_removes_clean_worktree(self):
        self.init_repo()
        with patch.object(ai_runner, "_coding_loop", side_effect=RuntimeError("테스트용 오류")), \
                patch.object(ai_runner, "finish_worktree", wraps=ai_runner.finish_worktree) as finish:
            doc = self.run_coding(allow_live=True)

        finish.assert_called_once()
        origin, wt = finish.call_args.args
        self.assertEqual(origin, self.repo)
        self.assertFalse(wt["path"].exists())
        self.assertEqual(self.git("branch", "--list", wt["branch"]), "")
        self.assertFalse(doc["ok"])
        self.assertTrue(doc["worktree"]["removed"], doc["worktree"])
        self.assertFalse(doc["worktree"]["kept"])


class ServerWorktreeTest(unittest.TestCase):
    def test_run_command_action_copies_worktree_to_detail(self):
        item = {"id": "fake-command", "text": "점검", "run_kind": "coding"}
        wt = {"used": True, "ok": True, "branch": "jin-ai/test", "base": "0123456789ab",
              "label": "jin-ai-worktrees/Jin-test", "changed": 1, "kept": True, "removed": False, "reason": ""}
        for fields, expected in (({"worktree": wt}, wt), ({}, {})):
            with self.subTest(fields=fields):
                with patch.object(server, "load_runtime", return_value={"settings": {}}), \
                        patch.object(server.ai_runner, "run", return_value={"ok": True, **fields}) as run:
                    _, _, _, detail = server.run_command_action(item)
                run.assert_called_once()
                self.assertEqual(detail["worktree"], expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
