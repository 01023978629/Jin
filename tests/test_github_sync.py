"""GitHub PR·CI 감시 테스트 — ``gh`` 를 가짜로 세우고 알림·중복·자동 검토를 확인."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, github_sync, pipeline  # noqa: E402

PRS = [
    {
        "number": 12, "title": "대시보드 정리", "url": "https://github.com/o/r/pull/12",
        "isDraft": False, "reviewDecision": "", "updatedAt": "2026-12-10T10:00:00Z",
        "headRefName": "feature/dash",
    },
    {
        "number": 13, "title": "초안 PR", "url": "https://github.com/o/r/pull/13",
        "isDraft": True, "reviewDecision": "", "updatedAt": "2026-12-10T11:00:00Z",
        "headRefName": "wip",
    },
]
RUNS = [
    {
        "databaseId": 9001, "workflowName": "tests", "status": "completed",
        "conclusion": "failure", "headBranch": "main", "createdAt": "2026-12-10T09:00:00Z",
        "url": "https://github.com/o/r/actions/runs/9001", "displayTitle": "tests",
    },
    {
        "databaseId": 9002, "workflowName": "tests", "status": "completed",
        "conclusion": "success", "headBranch": "main", "createdAt": "2026-12-10T08:00:00Z",
        "url": "https://github.com/o/r/actions/runs/9002", "displayTitle": "tests",
    },
]


class FakeGh:
    def __init__(self, prs=None, runs=None, pr_error=None, run_error=None):
        self.prs = PRS if prs is None else prs
        self.runs = RUNS if runs is None else runs
        self.pr_error = pr_error
        self.run_error = run_error
        self.calls = []

    def __call__(self, args, timeout=60):
        argv = [str(part) for part in args]
        self.calls.append(argv)
        if argv[0] == "pr":
            if self.pr_error:
                return github_sync.GhResult(1, "", self.pr_error)
            return github_sync.GhResult(0, json.dumps(self.prs), "")
        if argv[0] == "run":
            if self.run_error:
                return github_sync.GhResult(1, "", self.run_error)
            return github_sync.GhResult(0, json.dumps(self.runs), "")
        return github_sync.GhResult(1, "", "unknown command")


def config(**overrides):
    base = {
        "repos": ["owner/repo"], "limit": 10, "auto_review": False,
        "review_pipeline": "code-review-and-fix.json", "usage_pct_cap": 70,
        "source": "test", "warnings": [],
    }
    base.update(overrides)
    return base


class GithubSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-gh-")
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "loop_runs.db"
        self.conn = db.connect(self.db_path)
        self.addCleanup(self.conn.close)

    def alerts(self):
        return db.list_alerts(self.conn, limit=50, status=None)

    def test_records_pr_and_failed_run_alerts(self):
        gh = FakeGh()
        summary = github_sync.check(self.conn, config(), gh=gh, db_path=self.db_path)
        self.assertTrue(summary["ok"])
        self.assertEqual(len(summary["prs"]), 2)
        self.assertEqual(len(summary["failed_runs"]), 1)
        self.assertEqual(summary["created"], 3)
        self.assertEqual(summary["skipped"], 0)
        titles = [alert["title"] for alert in self.alerts()]
        self.assertTrue(any("PR #12" in title for title in titles))
        self.assertTrue(any("PR #13 초안" in title for title in titles))
        self.assertTrue(any("CI 실패" in title for title in titles))
        self.assertEqual(len(gh.calls), 2)
        self.assertEqual(db.get_run(self.conn, summary["run_id"])["kind"], "check")

    def test_duplicate_open_alerts_are_skipped(self):
        github_sync.check(self.conn, config(), gh=FakeGh(), db_path=self.db_path)
        again = github_sync.check(self.conn, config(), gh=FakeGh(), db_path=self.db_path)
        self.assertEqual(again["created"], 0)
        self.assertEqual(again["skipped"], 3)
        self.assertEqual(len(self.alerts()), 3)

    def test_acked_alert_can_be_raised_again(self):
        first = github_sync.check(self.conn, config(), gh=FakeGh(), db_path=self.db_path)
        for alert in self.alerts():
            db.ack_alert(self.conn, alert["id"])
        again = github_sync.check(self.conn, config(), gh=FakeGh(), db_path=self.db_path)
        self.assertEqual(again["created"], first["created"])

    def test_gh_failure_is_reported(self):
        summary = github_sync.check(
            self.conn, config(), gh=FakeGh(pr_error="HTTP 403: rate limit"),
            db_path=self.db_path,
        )
        self.assertFalse(summary["ok"])
        self.assertTrue(summary["errors"])
        self.assertEqual(summary["errors"][0]["where"], "pr")
        self.assertEqual(db.get_run(self.conn, summary["run_id"])["status"], "failed")

    def test_no_repos_is_noop(self):
        summary = github_sync.check(self.conn, config(repos=[]), gh=FakeGh(), db_path=self.db_path)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["checked"], 0)
        self.assertIn("repos.json", summary["note"])
        self.assertEqual(self.alerts(), [])

    def test_auto_review_skipped_over_usage_cap(self):
        summary = github_sync.check(
            self.conn, config(auto_review=True), gh=FakeGh(), db_path=self.db_path,
            usage_pct=85.0,
        )
        self.assertFalse(summary["review"]["started"])
        self.assertIn("상한", summary["review"]["reason"])
        self.assertTrue(any(alert["kind"] == "quota" for alert in self.alerts()))

    def test_auto_review_spawns_within_cap(self):
        spawned = []

        def spawner(name, db_path):
            spawned.append((name, str(db_path)))
            return 5150

        summary = github_sync.check(
            self.conn, config(auto_review=True), gh=FakeGh(), db_path=self.db_path,
            usage_pct=12.0, spawner=spawner,
        )
        self.assertTrue(summary["review"]["started"])
        self.assertEqual(spawned, [("code-review-and-fix.json", str(self.db_path))])
        self.assertEqual(summary["review"]["pid"], 5150)

    def test_auto_review_not_started_without_findings(self):
        summary = github_sync.check(
            self.conn, config(auto_review=True), gh=FakeGh(prs=[], runs=[]),
            db_path=self.db_path, usage_pct=1.0,
        )
        self.assertFalse(summary["review"]["started"])

    def test_watch_step_writes_report(self):
        workdir = Path(self.tmp.name) / "work"
        workdir.mkdir()
        cfg = workdir / "repos.json"
        cfg.write_text(json.dumps({"repos": []}), encoding="utf-8")
        result = github_sync.watch_step(
            {"config": str(cfg), "out": "data/github_report.json"},
            {"workdir": str(workdir), "db_path": str(self.db_path)},
        )
        self.assertTrue(result["ok"])
        report = json.loads((workdir / "data" / "github_report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertEqual(report["issues"], [])

    def test_watch_step_width_on_errors(self):
        workdir = Path(self.tmp.name) / "work2"
        workdir.mkdir()
        cfg = workdir / "repos.json"
        cfg.write_text(json.dumps({"repos": ["owner/repo"]}), encoding="utf-8")
        original = github_sync.run_gh
        github_sync.run_gh = FakeGh(pr_error="boom")  # check() 기본 인자는 그대로라 직접 넘깁니다
        try:
            conn = db.connect(self.db_path)
            try:
                summary = github_sync.check(conn, config(), gh=FakeGh(pr_error="boom"), db_path=self.db_path)
            finally:
                conn.close()
        finally:
            github_sync.run_gh = original
        self.assertFalse(summary["ok"])


class GithubConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-ghcfg-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, payload):
        path = self.root / "repos.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def test_invalid_repo_names_are_warned(self):
        cfg, warnings = github_sync.load_config(
            self.write({"repos": ["owner/repo", "not a repo", "", "owner/repo"]}), self.root
        )
        self.assertEqual(cfg["repos"], ["owner/repo"])
        self.assertTrue(any("형식이 아닙니다" in item for item in warnings))

    def test_non_object_config_is_rejected(self):
        path = self.root / "bad.json"
        path.write_text("[]", encoding="utf-8")
        with self.assertRaises(ValueError):
            github_sync.load_config(path, self.root)

    def test_defaults_are_public_safe(self):
        cfg, _ = github_sync.load_config(None, self.root)
        self.assertEqual(cfg["repos"], [])
        self.assertFalse(cfg["auto_review"])

    def test_public_config_lists_only_public_repos(self):
        cfg, warnings = github_sync.load_config(None, ROOT)
        self.assertEqual(warnings, [])
        self.assertTrue(cfg["repos"])
        for repo in cfg["repos"]:
            self.assertRegex(repo, r"^[^/]+/[^/]+$")


class GithubPipelineTests(unittest.TestCase):
    def test_pipeline_template_is_valid(self):
        definition = pipeline.load_pipeline(ROOT / "pipelines" / "github-pr-watch.json")
        self.assertEqual(definition.name, "github-pr-watch")
        self.assertEqual(definition.max_usage_pct, 70)
        ids = [step.id for step in definition.steps]
        self.assertEqual(ids, ["check", "report", "gate"])
        self.assertTrue(definition.steps[0].allow_failure)


if __name__ == "__main__":
    unittest.main()
