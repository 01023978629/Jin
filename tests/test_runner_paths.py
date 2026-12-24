"""윈도우 CLI 및 검토용 PATH 검사. 실제 계정이나 설치된 프로그램은 쓰지 않습니다."""

import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ai_runner
import rooms_runner


def fake_file(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return path


class RunnerPathTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.bin = self.root / "도구"
        self.stack.enter_context(patch.dict(os.environ, PATH=str(self.bin), PATHEXT=".EXE"))
        # pathlib은 테스트를 돌리는 OS의 경로를 그대로 쓰게 합니다.
        self.platform = SimpleNamespace(name="nt", environ=os.environ, path=os.path, pathsep=os.pathsep)
        self.stack.enter_context(patch.object(ai_runner, "os", self.platform))
        self.stack.enter_context(patch.object(ai_runner, "allowed_contact", return_value=""))
        self.run_cmd = self.stack.enter_context(patch.object(ai_runner, "run_cmd", return_value=(0, "ok", "", 1)))


class CodexPathTest(RunnerPathTest):
    def setUp(self):
        super().setUp()
        self.alias = self.root / "Microsoft" / "WindowsApps"
        self.ps7 = self.root / "PowerShell" / "7"
        self.agent = {"account": "codex2", "label": "코덱스2", "cli": "codex", "exe": "codex.exe",
                      "ready": True, "env": {"CODEX_HOME": str(self.root / ".codex-2")}}

    def test_both_runners_hide_store_pwsh_and_keep_codex_resources(self):
        fake_file(self.alias / "pwsh.exe")
        fake_file(self.ps7 / "pwsh.exe")
        ps5 = fake_file(self.root / "WindowsPowerShell/v1.0/powershell.exe").parent
        app = self.root / "WindowsApps/OpenAI.Codex_1/app/resources"
        original = os.pathsep.join([str(self.ps7), str(ps5), f'"{self.alias}{os.sep}"', str(app)])
        os.environ["PATH"] = original
        with patch.object(ai_runner, "resolve_agent", return_value=self.agent):
            ai_runner._make_pass(self.root, "Jin", "점검", allow_live=True, account="codex2")
            rooms_runner.execute("codex2", "점검", 60, self.root)
        calls = [c for c in self.run_cmd.call_args_list if c.args[0][0] == "codex.exe"]
        self.assertEqual(len(calls), 2)
        for call in calls:
            env = call.kwargs["env"]
            self.assertEqual(env["PATH"], os.pathsep.join([str(ps5), str(app)]))
            self.assertEqual(env["CODEX_HOME"], self.agent["env"]["CODEX_HOME"])
        self.assertEqual(os.environ["PATH"], original)
        self.assertNotIn("PATH", self.agent["env"])

    def test_direct_store_package_without_alias(self):
        package = self.root / "windowsapps/Microsoft.PowerShell_7.5_x64__example"
        fake_file(package / "pwsh.exe")
        os.environ["PATH"] = os.pathsep.join([str(package), str(self.bin)])
        self.assertEqual(ai_runner.cli_env(self.agent)["PATH"], str(self.bin))

    def test_standalone_pwsh_and_windowsapps_without_alias_are_kept(self):
        fake_file(self.ps7 / "pwsh.exe")
        fake_file(self.alias / "other.exe")
        os.environ["PATH"] = os.pathsep.join([str(self.alias), str(self.ps7)])
        self.assertNotIn("PATH", ai_runner.cli_env(self.agent))

    def test_claude_and_non_windows_codex_keep_path(self):
        fake_file(self.alias / "pwsh.exe")
        os.environ["PATH"] = str(self.alias)
        self.assertNotIn("PATH", ai_runner.cli_env({"cli": "claude", "env": {}}))
        self.platform.name = "posix"
        self.assertNotIn("PATH", ai_runner.cli_env(self.agent))


class ReviewPythonTest(RunnerPathTest):
    def setUp(self):
        super().setUp()
        self.pythonw = fake_file(self.bin / "pythonw.exe")
        self.runtime = SimpleNamespace(executable=str(self.pythonw), _base_executable=str(self.pythonw),
                                       prefix=str(self.bin), base_prefix=str(self.bin))
        self.stack.enter_context(patch.object(ai_runner, "sys", self.runtime))

    def test_pythonw_uses_sibling_console_python(self):
        console = fake_file(self.bin / "python.exe")
        self.assertEqual(ai_runner._test_python(), (str(console), {}))

    def test_pythonw_without_console_keeps_executable(self):
        fake_file(self.root / "other" / "python.exe")
        self.assertEqual(ai_runner._test_python(), (str(self.pythonw), {}))

    def test_venv_uses_base_console_and_prepends_site_packages(self):
        venv = self.root / "venv"
        self.runtime.prefix = str(venv)
        self.runtime.executable = str(fake_file(venv / "Scripts" / "python.exe"))
        site = venv / "Lib" / "site-packages"
        site.mkdir(parents=True)
        os.environ["PYTHONPATH"] = "existing"
        expected = {"PYTHONPATH": os.pathsep.join([str(site), "existing"])}
        self.assertEqual(ai_runner._test_python(), (str(self.pythonw), expected))
        console = fake_file(self.bin / "python.exe")
        self.assertEqual(ai_runner._test_python(), (str(console), expected))
        self.assertEqual(os.environ["PYTHONPATH"], "existing")

    def test_venv_with_console_base_and_no_site_packages(self):
        venv = self.root / "venv"
        self.runtime.prefix = str(venv)
        self.runtime.executable = str(fake_file(venv / "Scripts" / "pythonw.exe"))
        console = fake_file(self.bin / "python.exe")
        self.runtime._base_executable = str(console)
        self.assertEqual(ai_runner._test_python(), (str(console), {}))

    def test_non_windows_keeps_executable(self):
        self.platform.name = "posix"
        fake_file(self.bin / "python.exe")
        self.assertEqual(ai_runner._test_python(), (str(self.pythonw), {}))


class ReviewNodeTest(RunnerPathTest):
    def setUp(self):
        super().setUp()
        self.runtime = self.root / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe"
        self.app = self.root / "WindowsApps/OpenAI.Codex_1/app/resources"
        self.bundled = self.app / "cua_node/bin/node.exe"
        (self.root / "tests").mkdir()
        self.js = fake_file(self.root / "app.js")
        self.home = self.stack.enter_context(patch.object(Path, "home", return_value=self.root))
        self.lookup = self.stack.enter_context(patch.object(ai_runner, "codex_app_dir", return_value=str(self.app)))

    def test_runtime_node_is_shared_by_unittest_and_js_check(self):
        fake_file(self.runtime)
        fake_file(self.bundled)
        with patch.object(ai_runner, "_test_python", return_value=("python", {"PYTHONPATH": "site"})):
            review = ai_runner._review_pass(self.root, "Jin")
        self.assertTrue(review["ok"])
        self.lookup.assert_not_called()
        test, = [c for c in self.run_cmd.call_args_list if "unittest" in c.args[0]]
        check, = [c for c in self.run_cmd.call_args_list if "--check" in c.args[0]]
        expected = os.pathsep.join([str(self.bin), str(self.runtime.parent)])
        self.assertEqual(test.kwargs["env"]["PATH"], expected)
        self.assertEqual(test.kwargs["env"]["PYTHONPATH"], "site")
        self.assertEqual(test.kwargs["env"]["PYTHONDONTWRITEBYTECODE"], "1")
        self.assertEqual(check.args[0], [str(self.runtime), "--check", str(self.js)])
        self.assertEqual(check.kwargs["env"]["PATH"], expected)
        self.assertEqual(os.environ["PATH"], str(self.bin))

    def test_app_node_when_runtime_is_missing_and_path_empty(self):
        fake_file(self.bundled)
        os.environ["PATH"] = ""
        self.assertEqual(ai_runner._review_node(), (str(self.bundled), {"PATH": str(self.bundled.parent)}))

    def test_unknown_home_and_no_app_leave_path_alone(self):
        self.home.side_effect = RuntimeError("홈 폴더 없음")
        self.lookup.return_value = ""
        self.assertEqual(ai_runner._review_node(), (None, {}))
        self.lookup.assert_called_once_with()

    def test_node_already_on_path_wins(self):
        node = fake_file(self.bin / ("node.exe" if os.name == "nt" else "node"))
        node.chmod(0o755)
        fake_file(self.runtime)
        exe, env = ai_runner._review_node()
        self.assertEqual(Path(exe), node)
        self.assertEqual(env, {})
        self.lookup.assert_not_called()

    def test_missing_node_keeps_simple_js_check_and_unittest(self):
        review = ai_runner._review_pass(self.root, "Jin")
        self.assertIn("JS 구조 검사(node 없음)", [c["name"] for c in review["checks"]])
        test, = [c for c in self.run_cmd.call_args_list if "unittest" in c.args[0]]
        self.assertNotIn("PATH", test.kwargs["env"])
        self.assertFalse(any("--check" in c.args[0] for c in self.run_cmd.call_args_list))

    def test_non_windows_ignores_windows_runtime(self):
        self.platform.name = "posix"
        fake_file(self.runtime)
        self.assertEqual(ai_runner._review_node(), (None, {}))
        self.lookup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
