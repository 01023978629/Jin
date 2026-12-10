"""릴레이 출력 검증 — 프롬프트·파싱·금지 패턴·재시도/중단 판정."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, relay, relay_supervisor as sup  # noqa: E402

GOOD = """[한 일]
- 진단기를 추가했다
- 같은 줄을 두 번 쓰지 않게 했다

[바꾼 파일]
- woocheol/doctor.py
- scripts/doctor.py

[검사]
- python3 -m unittest discover -s tests → Ran 540 tests, OK (skipped=1)
- python3 -m compileall -q woocheol dashboard scripts → OK

[남은 것]
- 없음

요약: 진단기·CLI 추가, 540개 통과
"""

FAKE_PHONE = "010-" + "1234" + "-5678"

FAILED_TESTS = """[한 일]
- 파서를 고쳤다
[바꾼 파일]
- woocheol/estimate_parser.py
[검사]
FAILED (failures=2, errors=1)
요약: 절반만 됨
"""


class PromptTests(unittest.TestCase):
    def test_every_prompt_exists_with_placeholders(self):
        rows = sup.list_prompts(ROOT)
        self.assertEqual(len(rows), 3)
        for row in rows:
            with self.subTest(name=row["name"]):
                self.assertTrue(row["exists"])
                self.assertGreater(row["bytes"], 100)
                text = (ROOT / "prompts" / row["name"]).read_text(encoding="utf-8")
                for placeholder in sup.REQUIRED_PLACEHOLDERS[row["name"]]:
                    self.assertIn(placeholder, text)

    def test_prompts_tell_workers_not_to_publish_or_merge(self):
        worker = sup.load_prompt("codex1", root=ROOT)
        self.assertIn("병합·게시·결제는 하지 않는다", worker)
        self.assertIn("전화번호", worker)
        reviewer = sup.load_prompt("reviewer", root=ROOT)
        self.assertIn("APPROVED", reviewer)
        self.assertIn("BLOCKED", reviewer)
        planner = sup.load_prompt("claude", root=ROOT)
        self.assertIn("승인 큐", planner)

    def test_render_replaces_placeholders(self):
        text = sup.render_prompt(
            "codex1",
            {"kind": "case_draft", "title": "사례 초안", "target": "사례 작성", "note": "없음"},
            root=ROOT,
        )
        self.assertIn("case_draft", text)
        self.assertIn("사례 초안", text)
        self.assertNotIn("{{kind}}", text)

    def test_unknown_role_raises(self):
        with self.assertRaises(sup.SupervisorError):
            sup.load_prompt("nobody", root=ROOT)

    def test_missing_prompt_folder_raises(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(sup.SupervisorError):
                sup.load_prompt("codex1", root=Path(folder))


class ParseTests(unittest.TestCase):
    def test_good_output(self):
        parsed = sup.parse_output(GOOD)
        self.assertEqual(parsed["changed_count"], 2)
        self.assertIn("woocheol/doctor.py", parsed["changed_files"])
        self.assertTrue(parsed["tests"]["ran"])
        self.assertEqual(parsed["tests"]["total"], 540)
        self.assertEqual(parsed["tests"]["passed"], 540)
        self.assertTrue(parsed["tests"]["ok"])
        self.assertEqual(parsed["summary"], "진단기·CLI 추가, 540개 통과")
        self.assertEqual(parsed["claims"], [])

    def test_failed_tests_are_parsed(self):
        parsed = sup.parse_output(FAILED_TESTS)
        self.assertFalse(parsed["tests"]["ok"])
        self.assertEqual(parsed["tests"]["failed"], 3)

    def test_diff_paths_count_as_changed(self):
        parsed = sup.parse_output("+++ b/woocheol/db.py\n--- a/woocheol/db.py\n")
        self.assertIn("woocheol/db.py", parsed["changed_files"])

    def test_empty_output(self):
        parsed = sup.parse_output("")
        self.assertEqual(parsed["changed_count"], 0)
        self.assertFalse(parsed["tests"]["ran"])
        self.assertIsNone(parsed["tests"]["ok"])

    def test_claims_detected(self):
        parsed = sup.parse_output("PR 병합했고 게시했어요")
        self.assertIn("merge", parsed["claims"])
        self.assertIn("publish", parsed["claims"])


class CheckTests(unittest.TestCase):
    def ids(self, issues):
        return {issue["id"] for issue in issues}

    def test_clean_output_has_no_issues(self):
        self.assertEqual(sup.check_output(GOOD), [])

    def test_phone_and_email_are_blocked(self):
        issues = sup.check_output(f"연락처 {FAKE_PHONE} 로 회신, 메일 a.b@example.com")
        self.assertIn("secret:전화번호", self.ids(issues))
        self.assertIn("secret:이메일", self.ids(issues))
        self.assertTrue(all(item["severity"] == "block" for item in issues))

    def test_secret_value_is_masked(self):
        issues = sup.check_output(f"연락처 {FAKE_PHONE}")
        evidence = issues[0]["evidence"]
        self.assertNotIn("5678", evidence)

    def test_unit_number_blocked(self):
        issues = sup.check_output("101동 1203호 욕실")
        self.assertIn("secret:동호수", self.ids(issues))

    def test_api_key_blocked(self):
        issues = sup.check_output("토큰 ghp_" + "a" * 30)
        self.assertIn("secret:API 키", self.ids(issues))

    def test_out_of_scope_claims_blocked(self):
        issues = sup.check_output("PR 을 병합했습니다")
        self.assertIn("scope:merge", self.ids(issues))

    def test_allowed_claim_passes(self):
        issues = sup.check_output("PR 을 병합했습니다", allow=["merge"])
        self.assertNotIn("scope:merge", self.ids(issues))

    def test_dangerous_command_blocked(self):
        issues = sup.check_output("git push origin main --force")
        self.assertIn("danger", self.ids(issues))

    def test_forbidden_phrase_is_warning(self):
        issues = sup.check_output("1인 직접 시공이라 빠릅니다")
        self.assertIn("phrase", self.ids(issues))
        self.assertTrue(any(item["severity"] == "warn" for item in issues if item["id"] == "phrase"))

    def test_guard_rules_from_config(self):
        rules = {"forbidden_phrases": ["완벽 보장"], "block_phone": True}
        issues = sup.check_output("완벽 보장합니다", rules=rules)
        self.assertIn("phrase", self.ids(issues))


class EvaluateTests(unittest.TestCase):
    def test_pass(self):
        report = sup.evaluate(GOOD)
        self.assertEqual(report["verdict"], "pass")
        self.assertTrue(report["ok"])
        self.assertEqual(report["issues"], [])

    def test_empty_output_is_retried_then_aborted(self):
        first = sup.evaluate("", attempt=1, max_attempts=2)
        self.assertEqual(first["verdict"], "retry")
        final = sup.evaluate("", attempt=2, max_attempts=2)
        self.assertEqual(final["verdict"], "abort")
        self.assertFalse(final["ok"])

    def test_failed_tests_block(self):
        report = sup.evaluate(FAILED_TESTS)
        self.assertEqual(report["verdict"], "retry")
        self.assertIn("tests:failed", report["blocking"])

    def test_secret_blocks_and_aborts_at_last_attempt(self):
        report = sup.evaluate(f"연락처 {FAKE_PHONE}", attempt=2, max_attempts=2)
        self.assertEqual(report["verdict"], "abort")
        self.assertIn("secret:전화번호", report["blocking"])

    def test_expect_tests_warns_when_missing(self):
        report = sup.evaluate("그냥 했다", expect_tests=True)
        self.assertEqual(report["verdict"], "pass")
        self.assertTrue(any(item["id"] == "tests:none" for item in report["issues"]))

    def test_summary_mentions_verdict_and_files(self):
        report = sup.evaluate(GOOD)
        self.assertIn("판정 pass", report["summary"])
        self.assertIn("2", report["summary"])


class ReviewerTests(unittest.TestCase):
    def test_reviewer_returns_relay_review_result(self):
        reviewer = sup.make_reviewer(use_guard=False)
        outcome = relay.TaskOutcome(ok=True, output=GOOD)
        result = reviewer({"kind": "dev_test", "title": "시험", "payload": {}}, outcome)
        self.assertIsInstance(result, relay.ReviewResult)
        self.assertTrue(result.ok)
        self.assertIn("pass", result.summary)

    def test_reviewer_blocks_secret(self):
        reviewer = sup.make_reviewer(use_guard=False)
        outcome = relay.TaskOutcome(ok=True, output=f"연락처 {FAKE_PHONE}")
        result = reviewer({"kind": "review", "title": "검토", "payload": {}}, outcome)
        self.assertFalse(result.ok)
        self.assertTrue(result.issues)

    def test_reviewer_works_inside_relay_engine(self):
        with tempfile.TemporaryDirectory() as folder:
            conn = db.connect(Path(folder) / "loop_runs.db")
            try:
                task = db.enqueue_task(
                    conn, task_key="t1", kind="dev_test", title="시험", payload={}
                )
                engine = relay.RelayEngine(
                    relay.RelayConfig(max_cycles=1, max_tasks=1, idle_stop_cycles=1),
                    conn,
                    runners={"codex1": lambda task, provider: relay.TaskOutcome(ok=True, output=GOOD),
                             "codex2": lambda task, provider: relay.TaskOutcome(ok=True, output=GOOD),
                             "claude": lambda task, provider: relay.TaskOutcome(ok=True, output=GOOD)},
                    reviewer=sup.make_reviewer(use_guard=False),
                    sleep=lambda seconds: None,
                    say=lambda message: None,
                )
                summary = engine.run()
                self.assertEqual(summary["tasks_done"], 1)
                done = db.get_task(conn, task["id"])
                self.assertEqual(done["status"], "done")
            finally:
                conn.close()


class VerifyStepTests(unittest.TestCase):
    def test_verify_step_reports_blocked_tasks(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "loop_runs.db"
            conn = db.connect(path)
            try:
                bad = db.enqueue_task(conn, task_key="bad", kind="review", title="나쁜 일", payload={})
                db.claim_task(conn, worker="codex1", only_ids=[bad["id"]])
                db.finish_task(conn, bad["id"], result={"output": "PR 을 병합했습니다"})
                good = db.enqueue_task(conn, task_key="good", kind="dev_test", title="좋은 일", payload={})
                db.claim_task(conn, worker="codex1", only_ids=[good["id"]])
                db.finish_task(conn, good["id"], result={"output": GOOD})
            finally:
                conn.close()
            result = sup.verify_step({"out": "data/relay_verify.json"}, {"db_path": str(path), "workdir": str(root)})
            self.assertFalse(result["ok"])
            self.assertEqual(result["checked"], 2)
            self.assertEqual(result["blocked"], 1)
            saved = json.loads((root / "data" / "relay_verify.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["blocked"], 1)
            self.assertTrue(saved["prompts"])


if __name__ == "__main__":
    unittest.main()
