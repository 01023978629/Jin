#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""이 PC 에서 돌 때 지켜야 할 것들 — 로컬 화면만 받기 · 실제 AI 실행 스위치 · 동기화 보호.

HTTP 검사는 test_api 처럼 저장소 사본에서 server.py 를 띄워 확인하고,
나머지는 진짜 data/ · sources/ 를 건드리지 않도록 임시 폴더로 바꿔 놓고 함수를 직접 부릅니다.
"""

import json
import os
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ai_runner                                    # noqa: E402
import build_live_state                             # noqa: E402
import collect_live_sources                         # noqa: E402
import server                                       # noqa: E402
from test_api import ServerProcess, make_copy       # noqa: E402


class LocalGuardApiTest(unittest.TestCase):
    """127.0.0.1 서버는 이 PC 의 Jin 화면에서 온 요청만 받습니다."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = make_copy(Path(cls._tmp.name))
        cls.srv = ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls._tmp.cleanup()

    def raw_post(self, path, data, ctype):
        req = urllib.request.Request(self.srv.url(path), data=data, method="POST",
                                     headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=15) as res:
                return res.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_same_origin_requests_pass(self):
        host = "127.0.0.1:%d" % self.srv.port
        status, doc = self.srv.json("/api/health", headers={"Sec-Fetch-Site": "same-origin",
                                                            "Origin": "http://" + host})
        self.assertEqual(status, 200, doc)

    def test_cross_site_api_is_blocked(self):
        status, doc = self.srv.json("/api/health", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 403)
        self.assertEqual(doc.get("error"), "local_origin_required")
        status, _ = self.srv.json("/api/actions/command", "POST", {"text": "남의 사이트 지시"},
                                  headers={"Origin": "http://evil.example"})
        self.assertEqual(status, 403)

    def test_foreign_host_is_blocked(self):
        # DNS 리바인딩 — 남의 도메인 이름으로 들어온 요청은 화면 파일도 주지 않습니다
        status, _ = self.srv.get("/data/live-state.json", headers={"Host": "evil.example:%d" % self.srv.port})
        self.assertEqual(status, 403)

    def test_simple_form_post_is_rejected(self):
        self.assertEqual(self.raw_post("/api/actions/command", b'{"text":"x"}', "text/plain"), 415)
        self.assertEqual(self.raw_post("/api/live-agents", b"allowLiveCli=true",
                                       "application/x-www-form-urlencoded"), 415)

    def test_repo_paths_file_not_served(self):
        (self.base / "data" / "repo-paths.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.srv.get("/data/repo-paths.json")[0], 404)

    def test_live_ai_switch(self):
        status, doc = self.srv.json("/api/health")
        self.assertFalse(doc["ai"]["allowLiveCli"], "기본은 꺼짐이어야 합니다")
        status, doc = self.srv.json("/api/live-agents", "POST", {"allowLiveCli": "yes"})
        self.assertEqual(status, 400)
        try:
            status, doc = self.srv.json("/api/live-agents", "POST", {"allowLiveCli": True})
            self.assertEqual(status, 200, doc)
            self.assertTrue(self.srv.json("/api/health")[1]["ai"]["allowLiveCli"])
            # 일반 설정 저장으로는 바꿀 수 없습니다
            self.srv.json("/api/runtime", "POST", {"settings": {"allowLiveCli": False}})
            self.assertTrue(self.srv.json("/api/health")[1]["ai"]["allowLiveCli"])
        finally:
            self.srv.json("/api/live-agents", "POST", {"allowLiveCli": False})
        self.assertFalse(self.srv.json("/api/health")[1]["ai"]["allowLiveCli"])


class LiveAiGateTest(unittest.TestCase):
    """실제 AI 실행이 꺼져 있으면 CLI 를 찾지도 부르지도 않습니다."""

    def test_make_pass_skips_cli_when_off(self):
        def git_only(args, cwd, timeout=30, env=None, input_text=None):
            self.assertEqual(args[0], "git")
            return 0, "", "", 1

        with tempfile.TemporaryDirectory() as d, \
                patch.dict(os.environ, {"JIN_AGENT_HOME_ROOT": d}), \
                patch.object(ai_runner.shutil, "which") as which, \
                patch.object(ai_runner, "resolve_agent") as resolve, \
                patch.object(ai_runner, "run_cmd", side_effect=git_only):
            make = ai_runner._make_pass(Path(d), "Jin", "점검", allow_live=False, account="codex2")
        resolve.assert_not_called()
        which.assert_not_called()
        self.assertEqual(make["mode"], "local-check")
        self.assertEqual(make["cli"], "")
        self.assertIn("실제 AI 실행이 꺼져 있어 CLI 를 부르지 않았습니다", make["stdout"])

    def test_make_pass_uses_cli_only_when_allowed(self):
        with tempfile.TemporaryDirectory() as d, \
                patch.dict(os.environ, {"JIN_AGENT_HOME_ROOT": d}), \
                patch.object(ai_runner.shutil, "which", return_value="claude-test.exe") as which, \
                patch.object(ai_runner, "run_cmd", return_value=(0, "", "", 1)) as run_cmd:
            make = ai_runner._make_pass(Path(d), "Jin", "점검", allow_live=True, account="claude")
        which.assert_called_once_with("claude")
        self.assertEqual(make["mode"], "live-cli")
        self.assertEqual(make["cli"], "claude")
        cli_calls = [call for call in run_cmd.call_args_list if call.args[0][0] != "git"]
        self.assertEqual(len(cli_calls), 1)
        self.assertEqual(cli_calls[0].args[0], ["claude-test.exe", "-p"])
        self.assertIn("점검", cli_calls[0].kwargs["input_text"])


class SyncProtectionTest(unittest.TestCase):
    """동기화가 흔들려도 대표님이 보던 화면 파일은 그대로 둡니다."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "data").mkdir()
        (root / "sources").mkdir()
        self.repo_file = root / "data" / "live-state.json"
        self.local_file = root / "data" / "live-state.local.json"
        self.repo_file.write_bytes(b'{"repo":"original"}')
        self.local_file.write_bytes(b'{"local":"original"}')
        self.runtime = root / "data" / "runtime-state.json"
        self.addCleanup(patch.stopall)
        patch.multiple(server, ROOT=root, SOURCES=root / "sources", LIVE_REPO=self.repo_file,
                       LIVE_LOCAL=self.local_file, LIVE_FILE=self.local_file,
                       LIVE_NEXT=root / "data" / ".live-state.next.json",
                       LOGS_FILE=root / "data" / "server-logs.json", RUNTIME_FILE=self.runtime).start()

    def test_pr_failure_preserves_observation_even_if_commits_succeed(self):
        import daily_briefing
        now = server.datetime.fromisoformat("2026-12-18T09:00:00+09:00")
        stamp = "2026-12-17T06:17:00+09:00"
        path = server.SOURCES / "github.json"
        server.write_json(path, {"repos": {"demo/project": {"observedAt": stamp, "prs": []}}})

        def command(args, timeout):
            if "collect" in str(args[1]):
                collect_live_sources.collect_github(server.SOURCES)
            else:
                doc = build_live_state.build(server.SOURCES, "2026-12-18", now)
                server.write_json(server.LIVE_NEXT, doc)
            return True, "", "", 1

        with patch.object(server, "run_cmd", side_effect=command), \
             patch.object(collect_live_sources, "REPOS", ["demo/project"]), \
             patch.object(collect_live_sources, "fetch_repo_prs", return_value=(False, "offline")), \
             patch.object(collect_live_sources, "run", return_value=(True, "[]")):
            result = server.briefing_sync(10)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "github_failed")
        row = server.read_json(path, {})["repos"]["demo/project"]
        self.assertFalse(row["ok"])
        self.assertEqual(row["observedAt"], stamp)
        ref = daily_briefing.live_reference(server.read_json(self.local_file, {}), now)
        self.assertEqual(ref["at"], stamp)
        self.assertIn("자료가 오래됨", ref["line"])
        self.assertIn("조회 실패 project", ref["line"])

    def test_all_failed_keeps_newer_live_prs_and_briefing_time(self):
        import daily_briefing

        def snapshot(hour, count, failed):
            return {
                "loops": [], "teams": [], "settings": {},
                "outputs": [{"type": "pr", "number": n} for n in range(1, count + 1)],
                "live": {"github": {
                    "observedAt": f"2026-12-18T{hour:02d}:00:00+09:00",
                    "allFailed": failed, "failedRepos": ["project"] if failed else [],
                }},
            }

        previous = snapshot(10, 3, False)
        server.write_json(self.local_file, previous)
        server.write_json(server.SOURCES / "github.json", {"repos": {}})

        def command(args, timeout):
            if "build_live_state.py" in str(args[1]):
                server.write_json(server.LIVE_NEXT, snapshot(9, 2, True))
            return True, "", "", 1

        with patch.object(server, "run_cmd", side_effect=command):
            result = server.do_sync()
        self.assertEqual(result["reason"], "github_failed")
        saved = server.read_json(self.local_file, {})
        self.assertEqual(saved["outputs"], previous["outputs"])
        self.assertTrue(saved["live"]["github"]["allFailed"])
        line = daily_briefing.live_reference(saved)["line"]
        self.assertIn("GitHub 자료 12/18 10:00 기준", line)
        self.assertIn("조회 실패 project", line)

    def test_collection_failure_keeps_both_files(self):
        def command(args, timeout=240):
            if "collect" in str(args[1]):
                return False, "", "boom", 1
            raise AssertionError("수집이 실패하면 화면을 다시 만들면 안 됩니다")

        with patch.object(server, "run_cmd", side_effect=command):
            result = server.do_sync()
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "collection_failed")
        self.assertEqual(self.repo_file.read_bytes(), b'{"repo":"original"}')
        self.assertEqual(self.local_file.read_bytes(), b'{"local":"original"}')

    def test_scheduler_disable_during_sync_is_kept(self):
        state = server.runtime_default()
        state["scheduler"]["enabled"] = True
        server.write_json(self.runtime, state)

        def disable_while_syncing(days, quick):
            later = server.load_runtime()
            later["scheduler"]["enabled"] = False
            server.write_json(self.runtime, later)
            return {"ok": False, "message": "source failed"}

        with patch.object(server, "do_sync", side_effect=disable_while_syncing):
            result = server.run_cycle("auto")
        self.assertFalse(result["ok"])
        scheduler = server.load_runtime()["scheduler"]
        self.assertFalse(scheduler["enabled"])
        self.assertEqual(scheduler["nextAt"], "")
        self.assertEqual(scheduler["cycles"], 1)

    def test_cycle_also_backs_up_state(self):
        state = server.runtime_default()
        state["scheduler"]["enabled"] = True
        server.write_json(self.runtime, state)

        with patch.object(server, "do_sync", return_value={"ok": True, "message": "ok"}):
            result = server.run_cycle("auto")
        self.assertTrue(result["ok"])
        backup = result.get("backup") or {}
        self.assertTrue(backup.get("ok"), backup)
        self.assertIn("runtime-state.json", backup.get("files") or [])
        bdir = self.runtime.parent / "backups" / backup["name"]
        self.assertTrue((bdir / "runtime-state.json").is_file())
        self.assertTrue((bdir / "manifest.json").is_file())


class CollectorTest(unittest.TestCase):
    def test_github_keeps_previous_repo_when_one_fails(self):
        with tempfile.TemporaryDirectory() as out:
            path = os.path.join(out, "github.json")
            previous = {"repos": {repo: {"prs": [{"number": 1, "title": "지난 값"}]}
                                  for repo in collect_live_sources.REPOS}}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(previous, f, ensure_ascii=False)
            failing = collect_live_sources.REPOS[1]

            def fake_run(cmd, timeout=120):
                if cmd[:3] == ["gh", "pr", "list"]:
                    if failing in cmd:
                        return False, "network"
                    return True, json.dumps([{"number": 2, "title": "새 값"}])
                return True, "[]"

            with patch.object(collect_live_sources, "run", side_effect=fake_run):
                collect_live_sources.collect_github(out)
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            self.assertEqual(doc["repos"][failing]["prs"][0]["title"], "지난 값")
            self.assertEqual(doc["repos"][collect_live_sources.REPOS[0]]["prs"][0]["title"], "새 값")
            self.assertFalse(os.path.exists(path + ".tmp"))
            now = server.datetime.now(server.KST)
            live = build_live_state.build(out, now.date().isoformat(), now)["live"]
            github = live["github"]
            self.assertEqual(github["failedRepos"], [failing.split("/")[-1]])
            self.assertFalse(github["allFailed"])
            self.assertEqual(github["observedAt"], max(
                build_live_state.to_kst(row["observedAt"]) for row in doc["repos"].values()
                if row["ok"]).isoformat())

    def test_github_all_failed_keeps_previous_fields(self):
        with tempfile.TemporaryDirectory() as out:
            path = os.path.join(out, "github.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"repos": {}, "keep": true}')
            with patch.object(collect_live_sources, "run", return_value=(False, "offline")):
                collect_live_sources.collect_github(out)
            with open(path, encoding="utf-8") as f:
                self.assertTrue(json.load(f)["keep"])


class PythonwLoggingTest(unittest.TestCase):
    """시작 프로그램처럼 pythonw 로 켜면 sys.stderr 가 None 입니다 — 요청 로그가 응답을 막으면 안 됩니다."""

    def test_log_message_without_stderr(self):
        handler = server.Handler.__new__(server.Handler)
        handler.client_address = ("127.0.0.1", 1)
        with patch.object(sys, "stderr", None):
            handler.log_message('"%s" %s', "GET /api/health HTTP/1.1", "200")


class PrivacyReportTest(unittest.TestCase):
    def test_issues_do_not_repeat_found_values(self):
        text = "연락 010-1234-5678 · 메일 someone@example.com · 123동 456호 · 가나다로 89 · 홍길동"
        issues = build_live_state.privacy_issues(text, ["홍길동"])
        joined = " ".join(issues)
        for secret in ("1234-5678", "someone@", "456호", "가나다로", "홍길동"):
            self.assertNotIn(secret, joined)
        for label in ("허용되지 않은 연락처", "이메일", "동·호수", "도로명 주소", "가릴 이름"):
            self.assertIn(label, joined)

    def test_public_number_and_plain_titles_pass(self):
        self.assertEqual(build_live_state.privacy_issues("문의 010-2397-8629 · PR 7건 병합", []), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
