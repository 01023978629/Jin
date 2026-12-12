#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin v5.6 — T3 라운드 루프 엔진 단위 테스트 (표준 라이브러리만).

이 파일은 data/ai-runs 에 기록을 남기지 않습니다 — 엔진 함수를 직접 부릅니다.
임시 폴더에 작은 저장소를 만들어 py_compile · unittest · JS 구조 검사를 실제로 돌립니다.
"""

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))

import ai_runner  # noqa: E402

RULES_STRICT = {
    "require_tests_pass": True,
    "require_zero_issues": True,
    "stop_on_no_progress": True,
    "ask_before_commit_pr": True,
}
RULES_LOOSE = dict(RULES_STRICT, ask_before_commit_pr=False)


def make_repo(base: Path, broken: bool = False):
    (base / "app").mkdir(parents=True, exist_ok=True)
    (base / "app" / "main.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
    if broken:
        (base / "app" / "broken.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
    tests = base / "tests"
    tests.mkdir(exist_ok=True)
    (tests / "test_ok.py").write_text(
        "import unittest\n\n"
        "class OkTest(unittest.TestCase):\n"
        "    def test_one(self):\n"
        "        self.assertTrue(True)\n"
        "    def test_two(self):\n"
        "        self.assertEqual(1, 1)\n",
        encoding="utf-8")
    return base


class LoopRulesTest(unittest.TestCase):
    def test_defaults(self):
        rules = ai_runner.normalize_loop_rules(None)
        self.assertTrue(rules["require_tests_pass"])
        self.assertTrue(rules["require_zero_issues"])
        self.assertTrue(rules["stop_on_no_progress"])
        self.assertTrue(rules["ask_before_commit_pr"])
        self.assertEqual(rules["maxRounds"], 3)

    def test_clamp_and_cast(self):
        self.assertEqual(ai_runner.normalize_loop_rules({"maxRounds": 99})["maxRounds"], 5)
        self.assertEqual(ai_runner.normalize_loop_rules({"maxRounds": 0})["maxRounds"], 1)
        self.assertEqual(ai_runner.normalize_loop_rules({"maxRounds": "4"})["maxRounds"], 4)
        self.assertEqual(ai_runner.normalize_loop_rules({"maxRounds": "abc"})["maxRounds"], 3)
        rules = ai_runner.normalize_loop_rules({"require_zero_issues": 0, "unknown": True})
        self.assertFalse(rules["require_zero_issues"])
        self.assertNotIn("unknown", rules)

    def test_normalize_loop_request(self):
        cfg = ai_runner.normalize_loop({"enabled": False, "maxRounds": 2}, rules=RULES_LOOSE)
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["maxRounds"], 2)
        self.assertFalse(cfg["rules"]["ask_before_commit_pr"])
        # 규칙을 실행별로 넘기면 그 값을 우선합니다
        cfg2 = ai_runner.normalize_loop({"enabled": True, "rules": {"require_zero_issues": False}},
                                        rules=RULES_STRICT)
        self.assertFalse(cfg2["rules"]["require_zero_issues"])


class VerdictTest(unittest.TestCase):
    def _review(self, issues=0, tests_ok=True, total=2, passed=2):
        return {"issues_found": issues, "tests_ok": tests_ok, "tests_total": total,
                "tests_passed": passed, "issues": []}

    def test_clean_is_pass(self):
        v, reason, problems = ai_runner._verdict_of(self._review(), RULES_STRICT, None, 1, 3)
        self.assertEqual((v, reason, problems), ("passed", "", []))

    def test_failing_tests_blocks(self):
        v, _r, problems = ai_runner._verdict_of(
            self._review(tests_ok=False, passed=1), RULES_STRICT, None, 1, 3)
        self.assertEqual(v, "retry")
        self.assertTrue(any("테스트" in p for p in problems))

    def test_zero_issue_rule_off(self):
        rules = dict(RULES_STRICT, require_zero_issues=False)
        v, _r, _p = ai_runner._verdict_of(self._review(issues=3), rules, None, 1, 3)
        self.assertEqual(v, "passed")

    def test_no_progress_stops(self):
        v, reason, _p = ai_runner._verdict_of(self._review(issues=2), RULES_STRICT, 2, 2, 3)
        self.assertEqual((v, reason), ("stopped", "no_progress"))

    def test_progress_retries(self):
        v, _r, _p = ai_runner._verdict_of(self._review(issues=1), RULES_STRICT, 3, 2, 3)
        self.assertEqual(v, "retry")

    def test_max_rounds_stops(self):
        rules = dict(RULES_STRICT, stop_on_no_progress=False)
        v, reason, _p = ai_runner._verdict_of(self._review(issues=1), rules, 3, 3, 3)
        self.assertEqual((v, reason), ("stopped", "max_rounds"))

    def test_no_progress_rule_off_keeps_going(self):
        rules = dict(RULES_STRICT, stop_on_no_progress=False)
        v, _r, _p = ai_runner._verdict_of(self._review(issues=2), rules, 2, 1, 3)
        self.assertEqual(v, "retry")


class ReviewPassTest(unittest.TestCase):
    def test_clean_repo_has_no_issue_and_counts_tests(self):
        with tempfile.TemporaryDirectory() as d:
            path = make_repo(Path(d))
            review = ai_runner._review_pass(path, "Jin")
            self.assertEqual(review["issues_found"], 0, review["issues"])
            self.assertGreaterEqual(review["tests_total"], 2)
            self.assertEqual(review["tests_passed"], review["tests_total"])
            self.assertTrue(review["tests_ok"])
            names = [c["name"] for c in review["checks"]]
            self.assertIn("Python 문법(py_compile)", names)
            self.assertIn("unittest", names)

    def test_python_syntax_error_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            path = make_repo(Path(d), broken=True)
            review = ai_runner._review_pass(path, "Jin")
            self.assertGreaterEqual(review["issues_found"], 1)
            self.assertTrue(any(i["kind"] == "문법" for i in review["issues"]))
            self.assertFalse(review["tests_ok"] and review["issues_found"] == 0)

    def test_broken_json_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            path = make_repo(Path(d))
            (path / "data").mkdir()
            (path / "data" / "bad.json").write_text("{ nope", encoding="utf-8")
            review = ai_runner._review_pass(path, "Jin")
            self.assertTrue(any(i["kind"] == "JSON" for i in review["issues"]))

    def test_js_structure_check(self):
        self.assertEqual(ai_runner._js_structure_problems("var a = 1; function f(){ return [1,2]; }"), [])
        self.assertTrue(ai_runner._js_structure_problems("function f() { return 1;"))
        self.assertTrue(ai_runner._js_structure_problems("var a = (1 + 2] ;"))
        # 문자열·주석·정규식 안의 괄호는 세지 않습니다
        self.assertEqual(ai_runner._js_structure_problems("var r = /[&<>\"']/g; var s = '}('; // }}}"), [])


class LoopRunTest(unittest.TestCase):
    def _cfg(self, max_rounds=3, rules=None):
        return ai_runner.normalize_loop({"enabled": True, "maxRounds": max_rounds},
                                        rules=rules or RULES_STRICT)

    def test_fail_once_then_pass(self):
        """1라운드 고칠 점 1건 → 2라운드 수정 · 통과 (훅으로 실제 판정 경로를 검증)."""
        seen = []

        def hook(review, n):
            seen.append(n)
            if n == 1:
                review = dict(review)
                review["issues"] = [{"kind": "테스트", "title": "1라운드 고칠 점", "detail": "검증용 훅"}]
                review["issues_found"] = 1
                review["tests_ok"] = False
                review["tests_passed"] = 0
            return review

        with tempfile.TemporaryDirectory() as d:
            path = make_repo(Path(d))
            res = ai_runner._coding_loop(path, "Jin", "1라운드 실패 → 2라운드 통과", self._cfg(), hooks=hook)
        loop = res["loop"]
        self.assertEqual(seen, [1, 2])
        self.assertEqual(loop["roundsRun"], 2)
        self.assertEqual([r["verdict"] for r in loop["rounds"]], ["retry", "passed"])
        self.assertEqual(loop["status"], "pending_approval")
        self.assertTrue(loop["approval"]["required"])
        self.assertTrue(res["ok"])

    def test_ask_rule_off_passes_without_approval(self):
        with tempfile.TemporaryDirectory() as d:
            path = make_repo(Path(d))
            res = ai_runner._coding_loop(path, "Jin", "승인 규칙 끔", self._cfg(rules=RULES_LOOSE))
        self.assertEqual(res["loop"]["status"], "passed")
        self.assertFalse(res["loop"]["approval"]["required"])

    def test_no_progress_stops_at_second_round(self):
        def hook(review, _n):
            review = dict(review)
            review["issues"] = [{"kind": "테스트", "title": "계속 같은 고칠 점", "detail": "검증용"}]
            review["issues_found"] = 1
            review["tests_ok"] = False
            return review

        with tempfile.TemporaryDirectory() as d:
            path = make_repo(Path(d))
            res = ai_runner._coding_loop(path, "Jin", "진전 없음", self._cfg(max_rounds=4), hooks=hook)
        loop = res["loop"]
        self.assertEqual(loop["roundsRun"], 2)
        self.assertEqual(loop["status"], "stopped_no_progress")
        self.assertEqual(loop["stoppedReason"], "no_progress")
        self.assertFalse(res["ok"])

    def test_max_rounds_stops(self):
        def hook(review, n):
            review = dict(review)
            review["issues"] = [{"kind": "테스트", "title": "줄어드는 고칠 점 %d" % n, "detail": "검증용"}]
            review["issues_found"] = 4 - n
            review["tests_ok"] = False
            return review

        with tempfile.TemporaryDirectory() as d:
            path = make_repo(Path(d))
            res = ai_runner._coding_loop(path, "Jin", "최대 라운드", self._cfg(max_rounds=3), hooks=hook)
        loop = res["loop"]
        self.assertEqual(loop["roundsRun"], 3)
        self.assertEqual(loop["status"], "stopped_max_rounds")
        self.assertEqual([r["verdict"] for r in loop["rounds"]], ["retry", "retry", "stopped"])

    def test_low_issue_count_progress_then_pass(self):
        def hook(review, n):
            review = dict(review)
            if n == 1:
                review["issues_found"] = 2
                review["tests_ok"] = False
            elif n == 2:
                review["issues_found"] = 1
                review["tests_ok"] = False
            return review

        with tempfile.TemporaryDirectory() as d:
            path = make_repo(Path(d))
            res = ai_runner._coding_loop(path, "Jin", "줄어들다 통과", self._cfg(max_rounds=4), hooks=hook)
        loop = res["loop"]
        self.assertEqual(loop["roundsRun"], 3)
        self.assertEqual([r["verdict"] for r in loop["rounds"]], ["retry", "retry", "passed"])

    def test_pause_gate_is_called(self):
        calls = []

        def pause(where):
            calls.append(where)
            return False

        with tempfile.TemporaryDirectory() as d:
            path = make_repo(Path(d))
            res = ai_runner._coding_loop(path, "Jin", "일시정지 게이트", self._cfg(max_rounds=1),
                                         pause_check=pause)
        self.assertTrue(res["ok"])
        self.assertIn("만들기", calls)
        self.assertIn("검토하기", calls)

    def test_cancel_stops_loop(self):
        state = {"n": 0}

        def should_stop():
            state["n"] += 1
            return state["n"] > 1        # 첫 라운드 뒤에 취소 요청

        with tempfile.TemporaryDirectory() as d:
            path = make_repo(Path(d))
            res = ai_runner._coding_loop(path, "Jin", "취소", self._cfg(max_rounds=3), should_stop=should_stop)
        self.assertEqual(res["loop"]["status"], "stopped_canceled")
        self.assertEqual(res["loop"]["roundsRun"], 1)

    def test_loop_disabled_is_single_pass(self):
        with tempfile.TemporaryDirectory() as d:
            path = make_repo(Path(d))
            imported = ai_runner.repo_path
            ai_runner.repo_path = lambda name: path
            try:
                res = ai_runner._coding("Jin", "한 번만", {"enabled": False, "maxRounds": 3},
                                        None, None, None)
            finally:
                ai_runner.repo_path = imported
        self.assertFalse(res["loop"]["enabled"])
        self.assertEqual(res["loop"]["roundsRun"], 1)
        self.assertTrue(res["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
