"""5차 산출물 — 파이프라인 단계·프롬프트·문서·대시보드 문법/참조·프라이버시."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, pipeline  # noqa: E402

PIPELINES = ROOT / "pipelines"
PROMPTS = ROOT / "prompts"
SCRIPTS = ROOT / "scripts"
DASHBOARD = ROOT / "dashboard"


def scan_js(js: str) -> str:
    """JS 문자열·주석·정규식을 건너뛰고 괄호 짝을 확인합니다."""
    stack: list[tuple[str, int]] = []
    pairs = {")": "(", "]": "[", "}": "{"}
    prev = ""
    index = 0
    line = 1
    length = len(js)
    regex_starters = {
        "", "(", ",", "=", ":", "[", "!", "&", "|", "?", "{", "}", ";", "+", "-", "*", "%",
        "~", "^", "<", ">", "return", "typeof", "case", "in", "of", "new", "delete", "void",
    }
    while index < length:
        char = js[index]
        if char == "\n":
            line += 1
            index += 1
            continue
        if char in " \t\r":
            index += 1
            continue
        if char in "'\"`":
            quote = char
            index += 1
            while index < length:
                if js[index] == "\\":
                    index += 2
                    continue
                if js[index] == quote:
                    break
                if js[index] == "\n":
                    line += 1
                index += 1
            index += 1
            prev = "str"
            continue
        if char == "/" and index + 1 < length and js[index + 1] == "/":
            while index < length and js[index] != "\n":
                index += 1
            continue
        if char == "/" and index + 1 < length and js[index + 1] == "*":
            index += 2
            while index + 1 < length and not (js[index] == "*" and js[index + 1] == "/"):
                if js[index] == "\n":
                    line += 1
                index += 1
            index += 2
            continue
        if char == "/" and prev in regex_starters:
            index += 1
            in_class = False
            while index < length:
                current = js[index]
                if current == "\\":
                    index += 2
                    continue
                if current == "[":
                    in_class = True
                elif current == "]":
                    in_class = False
                elif current == "/" and not in_class:
                    break
                elif current == "\n":
                    line += 1
                index += 1
            index += 1
            while index < length and js[index].isalpha():
                index += 1
            prev = "regex"
            continue
        if char in "([{":
            stack.append((char, line))
            prev = char
            index += 1
            continue
        if char in ")]}":
            if not stack or stack[-1][0] != pairs[char]:
                return f"{char!r} 짝이 맞지 않습니다 (스크립트 {line}번째 줄, 열린 것 {stack[-3:]})"
            stack.pop()
            prev = char
            index += 1
            continue
        if char.isalnum() or char in "_$":
            start = index
            while index < length and (js[index].isalnum() or js[index] in "_$"):
                index += 1
            prev = js[start:index]
            continue
        prev = char
        index += 1
    if stack:
        return f"닫히지 않은 괄호 {stack[-5:]}"
    return ""


class PipelineTests(unittest.TestCase):
    def test_24h_pipeline_order_and_callables(self):
        definition = pipeline.load_pipeline(PIPELINES / "24h-autonomous-cycle.json")
        ids = [step.id for step in pipeline.topo_order(definition.steps)]
        self.assertEqual(
            ids,
            ["recover", "kakaobot_sync", "one_cycle", "invoice_reconcile", "billing", "warranty_scan",
             "seed", "relay", "verify", "approvals", "alerts_collect", "daily_digest", "summary"],
        )
        for step in definition.steps:
            with self.subTest(step=step.id):
                function = pipeline._resolve_callable(step.params["callable"], ROOT)
                self.assertTrue(callable(function))

    def test_pipeline_templates_stay_public(self):
        for path in sorted(PIPELINES.glob("*.json")):
            with self.subTest(path=path.name):
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(data.get("max_usage_pct"), 70)
                self.assertTrue(data.get("steps"))

    def test_24h_pipeline_runs_on_temp_db(self):
        """실제로 한 번 돌려 본다 — 릴레이 CLI 는 파이썬 한 줄로 바꿔 끼웁니다."""
        with tempfile.TemporaryDirectory(prefix="woocheol-cycle-") as folder:
            base = Path(folder)
            (base / "config").mkdir()
            codex = [sys.executable, "-c", "print('Ran 3 tests in 0.1s'); print('OK')"]
            (base / "config" / "relay.json").write_text(
                json.dumps(
                    {
                        "workers": ["codex1", "codex2"],
                        "max_tasks_per_cycle": 3,
                        "cooldown_s": 1,
                        "max_cooldown_s": 5,
                        "retry_backoff_s": 1,
                        "poll_s": 1,
                        "task_timeout_s": 60,
                        "commands": {"claude": codex, "codex1": codex, "codex2": codex},
                    }
                ),
                encoding="utf-8",
            )
            result = pipeline.run_pipeline(
                PIPELINES / "24h-autonomous-cycle.json",
                db_path=base / "loop_runs.db",
                workdir=base,
                log=lambda message: None,
            )
            self.assertEqual(result["status"], "completed", result)
            for name in ("one_cycle.json", "reconcile.json", "billing.json", "warranty.json",
                         "approvals.json", "alerts.json", "relay_verify.json", "relay_status.json"):
                with self.subTest(name=name):
                    self.assertTrue((base / "data" / name).is_file(), name)
            digests = list((base / "data").glob("daily_digest_*.md"))
            self.assertTrue(digests)
            self.assertIn("# 일일 리포트", digests[0].read_text(encoding="utf-8"))

            conn = db.connect(base / "loop_runs.db")
            try:
                steps = db.step_rows(conn, result["run_id"])
                self.assertEqual({step["status"] for step in steps}, {"completed"})
                self.assertEqual(len(steps), 13)
            finally:
                conn.close()


class PromptTests(unittest.TestCase):
    def test_prompt_files_exist(self):
        for name in ("claude_planner.md", "codex_worker.md", "codex_reviewer.md"):
            with self.subTest(name=name):
                path = PROMPTS / name
                self.assertTrue(path.is_file())
                text = path.read_text(encoding="utf-8")
                self.assertIn("{{", text)
                self.assertGreater(len(text), 200)

    def test_prompts_have_no_personal_data(self):
        patterns = [
            re.compile(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"),
            re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        ]
        for path in PROMPTS.glob("*.md"):
            text = path.read_text(encoding="utf-8")
            for pattern in patterns:
                self.assertIsNone(pattern.search(text), path.name)

    def test_prompts_referenced_from_docs(self):
        text = (ROOT / "docs" / "클로드_코덱스_작업명령.md").read_text(encoding="utf-8")
        for name in ("claude_planner.md", "codex_worker.md", "codex_reviewer.md"):
            self.assertIn(name, text)


class DocTests(unittest.TestCase):
    def test_work_order_doc_has_phase5_chapter(self):
        text = (ROOT / "docs" / "클로드_코덱스_작업명령.md").read_text(encoding="utf-8").replace("\\", "/")
        self.assertIn("## 11.", text)
        for needle in ("scripts/doctor.py", "invoice_reconciler", "kakaobot_bridge",
                       "daily_digest", "relay_supervisor", "data/reconcile.json",
                       "prompts/", "--fix-hints"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_readme_lists_phase5_commands_and_modules(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        for needle in ("scripts/doctor.py", "woocheol/doctor.py", "woocheol/invoice_reconciler.py",
                       "woocheol/kakaobot_bridge.py", "woocheol/daily_digest.py",
                       "woocheol/relay_supervisor.py", "prompts/", "정산서", "일일 리포트"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_architecture_doc_covers_phase5(self):
        text = (ROOT / "docs" / "아키텍처.md").read_text(encoding="utf-8")
        for needle in ("doctor", "invoice_reconciler", "kakaobot_bridge", "daily_digest",
                       "relay_supervisor", "5차"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_dashboard_doc_lists_new_endpoints(self):
        text = (ROOT / "docs" / "대시보드.md").read_text(encoding="utf-8")
        for needle in ("/api/doctor", "/api/reconcile", "/api/digest", "/api/kakaobot/sync",
                       "/api/approvals/batch", "정산·리포트"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)


class DashboardHtmlTests(unittest.TestCase):
    def setUp(self):
        self.text = (DASHBOARD / "index.html").read_text(encoding="utf-8")
        match = re.search(r"<script>(.*?)</script>", self.text, re.S)
        self.assertIsNotNone(match)
        self.js = match.group(1)

    def test_script_brackets_balance(self):
        self.assertEqual(scan_js(self.js), "")

    def test_every_referenced_id_exists(self):
        ids = re.findall(r'id="([^"]+)"', self.text)
        refs = set(re.findall(r'\$\("#([A-Za-z0-9_-]+)', self.js))
        missing = sorted(ref for ref in refs if ref not in set(ids))
        self.assertEqual(missing, [])

    def test_no_duplicate_ids(self):
        ids = re.findall(r'id="([^"]+)"', self.text)
        duplicates = sorted({value for value in ids if ids.count(value) > 1})
        self.assertEqual(duplicates, [])

    def test_phase5_ui_present(self):
        for label in ("health-items", "tab-report", "reconcile-rows", "digest-body",
                      "kakaobot-run", "approval-selected", "정산·리포트", "일일 리포트"):
            with self.subTest(label=label):
                self.assertIn(label, self.text)

    def test_phase5_endpoints_used(self):
        for endpoint in ("/api/doctor", "/api/reconcile", "/api/reconcile/scan",
                         "/api/digest", "/api/digest/generate", "/api/kakaobot/sync",
                         "/api/approvals/batch"):
            with self.subTest(endpoint=endpoint):
                self.assertIn(endpoint, self.js)

    def test_responsive_rules_present(self):
        self.assertIn("@media (max-width: 720px)", self.text)
        self.assertIn("overflow-x: auto", self.text)
        self.assertIn('name="viewport"', self.text)

    def test_js_parses_when_a_parser_is_available(self):
        try:
            import esprima  # type: ignore
        except Exception:  # pragma: no cover - 선택 도구
            self.skipTest("esprima 없음 (선택 도구)")
        patched = self.js.replace("?.", ".").replace("??", "||")
        esprima.parseScript(patched)


class PrivacyTests(unittest.TestCase):
    def test_new_modules_have_no_personal_data_literals(self):
        patterns = [
            re.compile(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"),
            re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        ]
        targets = [
            "woocheol/doctor.py",
            "woocheol/invoice_reconciler.py",
            "woocheol/kakaobot_bridge.py",
            "woocheol/daily_digest.py",
            "woocheol/relay_supervisor.py",
            "scripts/doctor.py",
        ]
        for name in targets:
            text = (ROOT / name).read_text(encoding="utf-8")
            for pattern in patterns:
                with self.subTest(name=name):
                    self.assertIsNone(pattern.search(text), name)

    def test_secret_tests_stay_clean_in_new_documents(self):
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "tests.test_repo.RepositoryTests.test_no_secrets_in_public_files"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
