"""운영 저장소, GitHub, 허브에 연결하지 않는 설치 시험."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import install_prs as helper

PRS = [("46", "a" * 40), ("47", "b" * 40)]
PASS = "Ran 2 tests in 0.012s\n\nOK\n"
FAIL = ("FAIL: test_a (test_one.C.test_a)\nERROR: test_b (test_two.D)\n"
        "Ran 2 tests in 0.023s\n\nFAILED (failures=1, errors=1)\n")
NAMES = ["test_one.C.test_a", "test_two.D.test_b"]


class Fake:
    def __init__(self):
        self.calls = []
        self.local = self.remote = "old"
        self.fail = None
        self.bucket = "pass"
        self.changed = self.bad_sha = self.dead = False
        self.restarts = 0
        self.doctor_fail = 0
        self.failures = []
        self.merged = set()
        self.compare = "ahead"
        self.helper_sha = "c" * 40
        self.outputs = []
        self.tests = []

    def __call__(self, *args, cwd, encoding=None, launch=None):
        cmd = " ".join(args)
        self.calls.append(cmd)
        if self.fail and cmd.startswith(self.fail):
            raise RuntimeError("실패")
        if launch:
            return Mock(poll=lambda: None)
        if cmd.startswith("gh pr view"):
            n = args[3]
            merged = self.remote == n or n in self.merged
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
            self.fetched = self.remote if args[-1] == "main" else dict(PRS)[args[-1].split("/")[2]]
        if cmd.startswith("gh api repos/{owner}/{repo}/compare/"):
            return self.compare
        if cmd.startswith("gh api repos/{owner}/{repo}/contents/"):
            return self.helper_sha
        if cmd.startswith("git hash-object "):
            return "c" * 40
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
        if args[:3] == (sys.executable, "-m", "unittest"):
            self.tests.append((encoding, *args[3:]))
            output = self.outputs.pop(0) if self.outputs else PASS
            return subprocess.CompletedProcess(args, int("FAILED" in output), "", output)
        return ""

    def api(self, name):
        return {
            "health": {"ok": True, "server": "jin-local-backend", "port": 8765},
            "briefing": {"briefing": {"times": {}, "morningAt": "", "eveningAt": ""}},
            "runtime": {"runtime": {"settings": {"allowLiveCli": self.changed and self.restarts > 0}}},
            "pickle-drive": {"status": {"enabled": False, "folder": ""}},
            "doctor": {"summary": {"fail": self.doctor_fail + len(self.failures)},
                       "checks": [dict(id=k, status="fail", detail=d) for k, d in self.failures]},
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

    def execute(self, apply=True, prs=PRS, **options):
        return helper.install(prs, self.backup, apply, self.root, self.fake, self.fake.api, **options)

    def test_external_failures_only_warn(self):
        self.fake.failures = [("kakaobot", "읽기 실패"), ("memory", "부족")]
        result = self.execute()
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["rolledBack"])
        report = (Path(result["backup"]) / "설치결과.md").read_text(encoding="utf-8")
        for name in ("카톡봇", "메모리"):
            self.assertIn("경고 " + name + " 진단 실패(바깥 사정)", report)

    def test_ahead_with_new_pr(self):
        self.fake.remote = "ahead"
        result = self.execute(prs=[helper.pr_arg("46")])
        self.assertTrue(result["ok"], result)
        self.assertIn("git merge-base --is-ancestor old ahead", self.fake.calls)
        self.assertTrue(any(c.startswith("git worktree add") and c.endswith(" ahead")
                            for c in self.fake.calls))
        self.assertIn("gh pr merge 46 --merge --match-head-commit " + PRS[0][1], self.fake.calls)
        self.assertEqual(len(self.fake.tests), 2)
        self.assertEqual(self.fake.restarts, 1)
        self.assertEqual(self.fake.local, "46")

    def test_ahead_rollback_to_original_with_reason(self):
        self.fake.remote = "ahead"
        self.fake.failures = [("kakaobot", "잠김"), ("guard", "차단\n실패"), ("live", "형식 오류")]
        result = self.execute()
        self.assertTrue(result["rolledBack"], result)
        self.assertEqual(self.fake.local, "old")
        self.assertEqual(self.fake.restarts, 2)
        report = (Path(result["backup"]) / "설치결과.md").read_text(encoding="utf-8")
        self.assertIn("허브 진단 실패 · guard · 차단 실패 / live · 형식 오류", report)
        self.assertIn("경고 카톡봇", report)

    def test_merged_and_open(self):
        self.fake.remote = "ahead"
        self.fake.merged.add("46")
        result = self.execute()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["merged"], ["47"])
        self.assertIn("git merge-base --is-ancestor 46 ahead", self.fake.calls)
        self.assertFalse(any(c.startswith(("gh pr checks 46", "gh pr merge 46", "gh pr ready 46"))
                             or "refs/pull/46/" in c for c in self.fake.calls))

    def test_merged_only_catches_up(self):
        self.fake.remote = "46"
        result = self.execute(prs=[helper.pr_arg("46")])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["merged"], [])
        self.assertEqual(self.fake.local, "46")
        self.assertEqual(self.fake.restarts, 1)
        self.assertEqual(len(self.fake.tests), 2)

    def test_already_installed_only_confirms_merge(self):
        self.fake.local = self.fake.remote = "46"
        result = self.execute(prs=[PRS[0]])
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.fake.restarts, 0)
        self.assertFalse(self.fake.tests)
        self.assertFalse(self.backup.exists())

    def test_merged_commit_missing_from_main(self):
        self.fake.merged.add("46")
        self.fake.fail = "git merge-base --is-ancestor 46 old"
        self.assertFalse(self.execute()["ok"])
        self.assertFalse(self.fake.tests)

    def test_diverged_main_stops_before_tests(self):
        self.fake.remote = "other"
        self.fake.fail = "git merge-base --is-ancestor old other"
        self.assertFalse(self.execute()["ok"])
        self.assertFalse(self.fake.tests)
        self.assertFalse(self.backup.exists())

    def test_ahead_dry_run_read_only(self):
        self.fake.remote = "ahead"
        self.assertTrue(self.execute(False)["ok"])
        self.assertFalse(any(c.startswith(("git fetch", "git pull", "git worktree")) for c in self.fake.calls))

    def test_dry_run_confirms_merged_against_remote_tip(self):
        self.fake.remote = "new"
        self.fake.merged.add("46")
        result = self.execute(False)
        self.assertTrue(result["ok"], result)
        self.assertIn("gh api repos/{owner}/{repo}/compare/46...new --jq .status", self.fake.calls)
        self.assertIn("PR #46 이미 main 병합 확인", result["steps"])
        self.assertFalse(any(c.startswith(("git fetch", "git pull", "git worktree", "gh pr merge"))
                             for c in self.fake.calls))
        self.assertFalse(self.backup.exists())

    def test_dry_run_identical_merge(self):
        self.fake.local = self.fake.remote = "46"
        self.fake.compare = "identical"
        result = self.execute(False, [PRS[0]])
        self.assertTrue(result["ok"], result)
        self.assertIn("이미 설치된 main", result["message"])

    def test_dry_run_unconfirmed_merge_never_reports_installed(self):
        self.fake.merged.add("46")
        for status in ("behind", "diverged", "", "api-error"):
            with self.subTest(status=status):
                self.fake.compare = status
                self.fake.fail = "gh api" if status == "api-error" else None
                result = self.execute(False, [PRS[0]])
                self.assertFalse(result["ok"], result)
                self.assertIn("PR #46 main 병합 미확인", result["message"])
                self.assertNotIn("이미 설치", helper.summary(result))

    def test_self_update_check_matches_running_file(self):
        result = self.execute(False, self_update_check=True)
        self.assertTrue(result["ok"], result)
        self.assertIn("gh api repos/{owner}/{repo}/contents/scripts/install_prs.py?ref=old --jq .sha",
                      self.fake.calls)
        self.assertIn("git hash-object --path=scripts/install_prs.py " + str(Path(helper.__file__).resolve()),
                      self.fake.calls)

    def test_self_update_mismatch_stops_before_fetch_or_pr(self):
        self.fake.remote = "new"
        self.fake.helper_sha = "d" * 40
        for apply in (False, True):
            with self.subTest(apply=apply):
                result = self.execute(apply, self_update_check=True)
                self.assertFalse(result["ok"], result)
                self.assertIn("새 도우미로 다시 실행하세요", result["message"])
                self.assertFalse(any(c.startswith(("git fetch", "gh pr", "git pull", "powershell"))
                                     for c in self.fake.calls))
                self.assertFalse(self.backup.exists())

    def test_self_update_unavailable_stops(self):
        self.fake.fail = "gh api"
        result = self.execute(self_update_check=True)
        self.assertFalse(result["ok"], result)
        self.assertIn("미확인", result["message"])
        self.assertFalse(self.fake.tests)

    def test_dry_run(self):
        self.assertTrue(self.execute(False)["ok"])
        self.assertFalse(self.backup.exists())
        for cmd in self.fake.calls:
            self.assertTrue(cmd.startswith(("git branch", "git status", "git rev-parse", "git ls-remote",
                                            "gh auth status", "gh pr view", "gh pr checks")), cmd)

    @patch("scripts.atlas_map.rebuild", side_effect=RuntimeError("failure"))
    def test_map_error_after_restart_does_not_roll_back(self, rebuild):
        result = self.execute()
        rebuild.assert_called_once_with(self.root)
        self.assertTrue(result["ok"])
        self.assertFalse(result["rolledBack"])
        self.assertEqual(self.fake.restarts, 1)
        self.assertIn("코드 지도 갱신 실패", helper.summary(result))

    def test_sha(self):
        self.fake.bad_sha = True
        self.assertFalse(self.execute()["ok"])
        self.assertFalse(any("worktree" in c for c in self.fake.calls))

    def test_failed_checks(self):
        self.fake.bucket = "fail"
        self.assertFalse(self.execute()["ok"])
        self.assertFalse(any("worktree" in c for c in self.fake.calls))

    def test_failed_tests_clean_up(self):
        self.fake.outputs = [PASS, "early\n" + "line\n" * 201 + "token=private-value\n" + FAIL,
                             "다시 실패\n" + FAIL]
        result = self.execute()
        self.assertFalse(result["ok"])
        self.assertEqual(result["failedTests"], NAMES)
        self.assertEqual(len(self.fake.tests), 3)
        self.assertEqual(self.fake.tests[-1], ("cp949", *NAMES))
        path = Path(result["testLog"])
        self.assertEqual(path.parent, self.root / "data/install-logs")
        log = path.read_text(encoding="utf-8")
        self.assertIn("다시 실패", log)
        self.assertIn("ERROR: test_b", log)
        self.assertNotIn("early", log)
        self.assertNotIn("private-value", log)
        self.assertTrue(self.fake.calls[-1].startswith("git worktree remove"))
        self.assertEqual(self.fake.remote, "old")

    def test_flaky_retry(self):
        self.fake.outputs = [FAIL, PASS, PASS]
        result = self.execute()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.fake.tests, [("utf-8", "discover", "-s", "tests"),
                                           ("utf-8", *NAMES), ("cp949", "discover", "-s", "tests")])
        self.assertIn("흔들린 시험 2개 (" + ", ".join(NAMES) + ")", result["warnings"][0])
        self.assertTrue(Path(result["testLog"]).is_file())

    def test_partial_failure_list_stops(self):
        self.fake.outputs = [FAIL.replace("test_b (test_two.D)", "setUpModule (test_two)")]
        self.assertFalse(self.execute()["ok"])
        self.assertEqual(len(self.fake.tests), 1)

    def test_skipped_retry_stops(self):
        self.fake.outputs = [FAIL, PASS.replace("OK", "OK (skipped=1)")]
        self.assertFalse(self.execute()["ok"])
        self.assertEqual(len(self.fake.tests), 2)

    def test_retry_all_even_when_json_truncated(self):
        names = [f"test_m.C.test_{i}" for i in range(21)]
        headers = "".join(f"FAIL: test_{i} (test_m.C)\n" for i in range(21))
        self.fake.outputs = [headers + "Ran 21 tests in 1.0s\nFAILED (failures=21)",
                             "Ran 21 tests in 0.2s\nOK"]
        result = self.execute()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["failedTests"], names[:20])
        self.assertEqual(self.fake.tests[1], ("utf-8", *names))

    def test_stack_conflict(self):
        self.fake.fail = "git merge --no-edit --no-gpg-sign " + PRS[1][1]
        result = self.execute()
        self.assertFalse(result["ok"])
        self.assertIn("PR #47", result["message"])
        self.assertFalse(self.fake.tests)
        self.assertEqual(self.fake.remote, "old")
        self.assertTrue(self.fake.calls[-1].startswith("git worktree remove"))

    def test_stack(self):
        result = self.execute()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.fake.tests, [(enc, "discover", "-s", "tests") for enc in ("utf-8", "cp949")])
        merges = [i for i, c in enumerate(self.fake.calls) if c.startswith("git merge ")]
        self.assertEqual(len(merges), 2)
        self.assertLess(merges[-1], self.fake.calls.index(sys.executable + " -m unittest discover -s tests"))
        for enc in ("utf-8", "cp949"):
            self.assertIn(f"{enc} 전체 시험 2개 · 0.012초 · 통과", result["steps"])
        self.assertNotIn("testLog", result)
        self.assertEqual([c for c in self.fake.calls if c.startswith(("gh pr edit", "gh pr ready", "gh pr merge"))],
                         ["gh pr ready 46", "gh pr merge 46 --merge --match-head-commit " + "a" * 40,
                          "gh pr edit 47 --base main", "gh pr ready 47",
                          "gh pr merge 47 --merge --match-head-commit " + "b" * 40])

    def test_retry_imports_discovered_module(self):
        tests = self.root / "tests"
        tests.mkdir()
        (tests / "test_sample.py").write_text(
            "import unittest\nclass Sample(unittest.TestCase):\n"
            "    def test_one(self): self.fail('기록')\n"
            "    def test_other(self): pass\n", encoding="utf-8")
        proc = helper.run(sys.executable, "-m", "unittest", "test_sample.Sample.test_one",
                          cwd=self.root, encoding="cp949")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("기록", proc.stderr)
        self.assertEqual(helper.failed_tests(proc.stderr), (["test_sample.Sample.test_one"], True))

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
