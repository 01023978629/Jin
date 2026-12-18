"""운영 저장소, GitHub, 허브에 연결하지 않는 설치 시험."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock

from scripts import install_prs as helper

PRS = [("46", "a" * 40), ("47", "b" * 40)]


class Fake:
    def __init__(self):
        self.calls = []
        self.local = self.remote = "old"
        self.fail = None
        self.bucket = "pass"
        self.changed = self.bad_sha = self.dead = False
        self.restarts = 0
        self.doctor_fail = 0

    def __call__(self, *args, cwd, encoding=None, launch=None):
        cmd = " ".join(args)
        self.calls.append(cmd)
        if self.fail and cmd.startswith(self.fail):
            raise RuntimeError("실패")
        if launch:
            return Mock(poll=lambda: None)
        if cmd.startswith("gh pr view"):
            n = args[3]
            merged = self.remote == n
            return json.dumps(dict(state="MERGED" if merged else "OPEN",
                                   headRefOid="wrong" if self.bad_sha else dict(PRS)[n],
                                   headRefName=n, isDraft=True, mergeCommit={"oid": n},
                                   baseRefName="main" if n == "46" or merged else "46"))
        if cmd.startswith("gh pr checks"):
            return json.dumps([{"bucket": self.bucket}])
        if cmd.startswith("gh pr merge"):
            self.remote = args[3]
        if cmd.startswith("git ls-remote"):
            return self.remote
        if cmd.startswith("git branch"):
            return "main"
        if cmd.startswith("git fetch"):
            self.fetched = dict(PRS)[args[-1].split("/")[2]]
        if cmd == "git rev-parse FETCH_HEAD":
            return self.fetched
        if cmd == "git rev-parse HEAD^{tree}":
            return "tree"
        if cmd.startswith("git rev-parse"):
            return self.local
        if cmd.startswith("git pull"):
            self.local = self.remote
        if cmd.startswith("git reset"):
            self.local = args[-1]
        if cmd.startswith("powershell"):
            if "-WhatIf" not in args:
                self.restarts += 1
                if self.restarts == 1 and self.dead:
                    return json.dumps({"ok": False, "message": "exit", "launch": {"exe": "test"}})
            return '{"ok":true}'
        if args[0] == "py":
            self.calls[-1] += " " + encoding
        return ""

    def api(self, name):
        return {
            "health": {"ok": True, "server": "jin-local-backend", "port": 8765},
            "briefing": {"briefing": {"times": {}, "morningAt": "", "eveningAt": ""}},
            "runtime": {"runtime": {"settings": {"allowLiveCli": self.changed and self.restarts > 0}}},
            "pickle-drive": {"status": {"enabled": False, "folder": ""}},
            "doctor": {"summary": {"fail": self.doctor_fail}},
        }[name]


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo"
        (self.root / "data").mkdir(parents=True)
        (self.root / "data/watchdog.json").write_text('{"enabled":true}')
        self.backup = self.root.parent / "backup"
        self.fake = Fake()

    def execute(self, apply=True):
        return helper.install(PRS, self.backup, apply, self.root, self.fake, self.fake.api)

    def test_dry_run(self):
        self.assertTrue(self.execute(False)["ok"])
        self.assertFalse(self.backup.exists())
        for cmd in self.fake.calls:
            self.assertTrue(cmd.startswith(("git branch", "git status", "git rev-parse", "git ls-remote",
                                            "gh auth status", "gh pr view", "gh pr checks")), cmd)

    def test_sha(self):
        self.fake.bad_sha = True
        self.assertFalse(self.execute()["ok"])
        self.assertFalse(any("worktree" in c for c in self.fake.calls))

    def test_failed_checks(self):
        self.fake.bucket = "fail"
        self.assertFalse(self.execute()["ok"])
        self.assertFalse(any("worktree" in c for c in self.fake.calls))

    def test_failed_tests_clean_up(self):
        self.fake.fail = "py -3"
        self.assertFalse(self.execute()["ok"])
        self.assertTrue(self.fake.calls[-1].startswith("git worktree remove"))
        self.assertEqual(self.fake.remote, "old")

    def test_stack(self):
        result = self.execute()
        self.assertTrue(result["ok"], result)
        self.assertEqual([c.split()[-1] for c in self.fake.calls if c.startswith("py ")],
                         ["utf-8", "cp949"] * 2)
        self.assertEqual([c for c in self.fake.calls if c.startswith(("gh pr edit", "gh pr ready", "gh pr merge"))],
                         ["gh pr ready 46", "gh pr merge 46 --merge --match-head-commit " + "a" * 40,
                          "gh pr edit 47 --base main", "gh pr ready 47",
                          "gh pr merge 47 --merge --match-head-commit " + "b" * 40])

    def test_merge_failure(self):
        self.fake.fail = "gh pr merge 47"
        result = self.execute()
        self.assertFalse(result["ok"])
        self.assertEqual(result["merged"], ["46"])
        self.assertIn("깃허브 main 은 앞서 있음", result["warnings"])
        self.assertFalse(any(c.startswith(("git pull", "git reset")) for c in self.fake.calls))

    def test_script_policy_blocked_before_merge(self):
        self.fake.fail = "powershell"
        self.assertFalse(self.execute()["ok"])
        self.assertEqual(self.fake.remote, "old")
        self.assertFalse(self.backup.exists())

    def test_pull_failure_without_local_change(self):
        self.fake.fail = "git pull"
        result = self.execute()
        self.assertFalse(result["ok"])
        self.assertFalse(result["rolledBack"])
        self.assertEqual(self.fake.restarts, 0)
        self.assertIn("깃허브 main 은 앞서 있음", result["warnings"])

    def test_dead_hub_rollback(self):
        self.fake.dead = True
        result = self.execute()
        self.assertTrue(result["rolledBack"])
        self.assertFalse(result["ok"])
        self.assertEqual(self.fake.local, "old")
        self.assertIn("이전 허브 정상 확인", result["steps"])

    def test_doctor_rollback(self):
        self.fake.doctor_fail = 1
        self.assertTrue(self.execute()["rolledBack"])
        self.assertEqual(self.fake.restarts, 2)

    def test_settings_warning(self):
        self.fake.changed = True
        result = self.execute()
        self.assertTrue(result["ok"])
        self.assertEqual(result["warnings"], ["allowLiveCli 설정 변경"])

    def test_backup(self):
        folder = Path(self.execute()["backup"])
        self.assertRegex(folder.name, r"^_보관_github-jin_\d{8}_\d{4}$")
        self.assertTrue((folder / "data/watchdog.json").exists())
        self.assertTrue(json.loads((folder / "snapshot.json").read_text(encoding="utf-8"))["watchdog"]["enabled"])
        self.assertIn("설치 및 재시작 확인", (folder / "설치결과.md").read_text(encoding="utf-8"))

    def test_restart_command(self):
        script = Path(helper.RESTART[-1])
        self.assertEqual(helper.RESTART[:-1], (
            "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
        ))
        self.assertTrue(script.is_absolute())
        self.assertEqual(script, helper.ROOT / "scripts" / "restart_jin.ps1")

    @unittest.skipUnless(shutil.which("powershell") or shutil.which("pwsh"), "PowerShell 없음")
    def test_restart_parser(self):
        out = helper.run(shutil.which("powershell") or shutil.which("pwsh"), "-NoProfile", "-Command",
                         "$e=$null; $t=$null; [void][System.Management.Automation.Language.Parser]::"
                         "ParseFile((Resolve-Path scripts/restart_jin.ps1).Path,[ref]$t,[ref]$e); $e.Count",
                         cwd=helper.ROOT)
        self.assertEqual(out, "0")
