"""4차 산출물 — 파이프라인·설정·Windows 도우미·문서가 서로 맞는지."""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import pipeline  # noqa: E402

PIPELINES = ROOT / "pipelines"
CONFIG = ROOT / "config"
SCRIPTS = ROOT / "scripts"


class PipelineAssetTests(unittest.TestCase):
    def test_24h_pipeline_loads_with_order(self):
        definition = pipeline.load_pipeline(PIPELINES / "24h-autonomous-cycle.json")
        self.assertEqual(definition.max_usage_pct, 70.0)
        ids = [step.id for step in pipeline.topo_order(definition.steps)]
        self.assertEqual(
            ids,
            [
                "recover",
                "kakaobot_sync",
                "one_cycle",
                "invoice_reconcile",
                "billing",
                "warranty_scan",
                "seed",
                "relay",
                "verify",
                "approvals",
                "alerts_collect",
                "daily_digest",
                "summary",
            ],
        )
        for step in definition.steps:
            self.assertEqual(step.type, "python")
            self.assertIn(":", step.params["callable"])

    def test_24h_pipeline_callables_resolve(self):
        definition = pipeline.load_pipeline(PIPELINES / "24h-autonomous-cycle.json")
        for step in definition.steps:
            with self.subTest(step=step.id):
                function = pipeline._resolve_callable(step.params["callable"], ROOT)
                self.assertTrue(callable(function))

    def test_case_package_pipeline_loads(self):
        definition = pipeline.load_pipeline(PIPELINES / "case-one-stop-package.json")
        ids = [step.id for step in pipeline.topo_order(definition.steps)]
        self.assertEqual(ids, ["package", "publish"])
        self.assertEqual(definition.steps[1].needs, ["package"])

    def test_all_pipelines_list_without_error(self):
        items = pipeline.list_pipelines(PIPELINES)
        names = {item["name"] for item in items}
        self.assertTrue({"24h-autonomous-cycle", "case-one-stop-package"} <= names)
        for item in items:
            self.assertNotIn("error", item, item)
            self.assertTrue(item["steps"])


class ConfigAssetTests(unittest.TestCase):
    def load(self, name):
        return json.loads((CONFIG / name).read_text(encoding="utf-8"))

    def test_relay_config(self):
        data = self.load("relay.json")
        self.assertEqual(data["workers"], ["codex1", "codex2"])
        for provider in ("claude", "codex1", "codex2"):
            self.assertIn(provider, data["commands"])
            self.assertIn("{prompt}", data["commands"][provider])
        self.assertLessEqual(data["cooldown_s"], data["max_cooldown_s"])

    def test_sources_config_is_empty_by_default(self):
        data = self.load("sources.json")
        for key in ("kakaobot", "field_app", "manmool", "case_folders"):
            self.assertEqual(data[key]["path"], "")
            self.assertFalse(data[key]["enabled"])
        self.assertTrue(data["_note"])

    def test_site_aliases_are_placeholders(self):
        data = self.load("site_aliases.json")
        self.assertTrue(data["aliases"])
        for alias, canonical in data["aliases"].items():
            self.assertTrue(alias.startswith("○○") or "○○" in alias, alias)
            self.assertTrue(canonical)

    def test_partners_config(self):
        data = self.load("partners.json")
        names = [item["name"] for item in data["partners"]]
        self.assertIn("누수나라", names)
        self.assertIn("statement_days", data)
        self.assertNotIn("phone", json.dumps(data))

    def test_publish_limits(self):
        data = self.load("publish_limits.json")
        self.assertEqual(data["limits"]["danggeun"], 5)

    def test_guard_rules_have_robotic_phrases(self):
        data = self.load("guard_rules.json")
        self.assertIn("1인 직접 시공", data["forbidden_phrases"])
        self.assertTrue(any("기록에 남아 있지 않" in phrase for phrase in data["robotic_phrases"]))


class WindowsHelperTests(unittest.TestCase):
    def text(self, name):
        return (SCRIPTS / name).read_text(encoding="utf-8-sig")

    def test_register_task_has_relay_mode(self):
        text = self.text("register_task.ps1")
        self.assertIn("[switch]$Relay", text)
        self.assertIn("[switch]$Stop", text)
        self.assertIn("run_24h.py", text)
        self.assertIn("-AtStartup", text)
        self.assertIn("-RestartCount 999", text)
        self.assertIn("[TimeSpan]::Zero", text)
        self.assertIn("relay.stop", text)
        self.assertIn("woocheol-relay-24h", text)

    def test_start_all_has_relay_start_and_register(self):
        text = self.text("start_all.ps1")
        self.assertIn("[switch]$Relay", text)
        self.assertIn("[switch]$RegisterRelay", text)
        self.assertIn("run_24h.py", text)
        self.assertIn("relay.pid", text)
        self.assertIn("--clear-stop", text)
        self.assertIn("-RestartInterval", text)

    def test_stop_all_stops_relay_softly(self):
        text = self.text("stop_all.ps1")
        self.assertIn("RelayTaskName", text)
        self.assertIn("relay.stop", text)
        self.assertIn("다음 사이클에서 끝납니다", text)


class DocTests(unittest.TestCase):
    def test_work_order_doc_has_24h_section(self):
        text = (ROOT / "docs" / "클로드_코덱스_작업명령.md").read_text(encoding="utf-8")
        self.assertIn("## 10. 24시간 3AI 릴레이", text)
        self.assertIn("mm-kakaobot", text)
        self.assertIn("My Drive", text)
        self.assertIn("leak-case-index.json", text)
        self.assertIn("run_24h.py", text)
        self.assertIn("approval_queue", text)
        self.assertIn("register_task.ps1 -Relay", text)
        self.assertIn("sources.local.json", text)

    def test_readme_lists_new_commands(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        for command in ("run_24h.py", "run_one_cycle.py", "build_case_package.py",
                        "24h-autonomous-cycle.json", "relay.py", "one_cycle.py"):
            self.assertIn(command, text)

    def test_dashboard_html_has_tabs_and_handlers(self):
        text = (ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
        for label in ("24시간 릴레이", "원싸이클", "승인 큐", "게시·개발"):
            self.assertIn(label, text)
        for endpoint in ("/api/relay", "/api/one-cycle", "/api/approvals", "/api/publish-queue",
                         "/api/work-queue", "/api/package", "/api/web-dev"):
            self.assertIn(endpoint, text)

    def test_dashboard_binds_localhost_only(self):
        text = (ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('DEFAULT_HOST = "127.0.0.1"', text)
        self.assertIn("루프백이 아닌 주소에 바인딩했습니다", text)
        self.assertNotIn('host="0.0.0.0"', text)


class PrivacyTests(unittest.TestCase):
    def test_new_modules_have_no_address_or_unit_literals(self):
        patterns = [
            re.compile(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"),
            re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        ]
        for path in list((ROOT / "woocheol").glob("*.py")) + list((ROOT / "scripts").glob("*.py")):
            text = path.read_text(encoding="utf-8")
            for pattern in patterns:
                self.assertIsNone(pattern.search(text), f"{path.name}: 개인정보 모양 문자열")

    def test_default_drafts_never_include_forbidden_phrase(self):
        from woocheol import package_builder

        info = package_builder.parse_folder_name("2026-11-23_○○아파트_보일러노출밸브")
        result = package_builder.build_drafts(info)
        for draft in result["drafts"]:
            self.assertNotIn("1인 직접 시공", draft["body"])
            self.assertNotIn("1인 직접 시공", draft["title"] or "")

    def test_relay_prompt_tells_worker_not_to_publish(self):
        from woocheol import relay

        prompt = relay.task_prompt({"kind": "naver_blog", "title": "글", "payload": {}})
        self.assertIn("병합·게시·결제는 하지 않는다", prompt)


if __name__ == "__main__":
    unittest.main()
