"""파이프라인 엔진 테스트 — 모델 호출 없이 가짜 CLI·가짜 명령만 씁니다."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, pipeline  # noqa: E402

CLI = ROOT / "scripts" / "run_pipeline.py"
FIXTURES = ROOT / "tests" / "fixtures"


class PipelineTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-pipe-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "loop_runs.db"
        self.logs = []

    def write_pipeline(self, data, name="pipeline.json"):
        path = self.root / name
        if isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def run_pipeline(self, data, *, resume=None, force=False, dry_run=False, name="pipeline.json"):
        path = self.write_pipeline(data, name=name)
        return pipeline.run_pipeline(
            path,
            db_path=self.db_path,
            workdir=self.root,
            resume=resume,
            force=force,
            dry_run=dry_run,
            log=self.logs.append,
        )

    def conn(self):
        conn = db.connect(self.db_path)
        self.addCleanup(conn.close)
        return conn

    def steps(self, run_id):
        return {row["step_id"]: row for row in db.step_rows(self.conn(), run_id)}

    def alerts(self, kind=None):
        return db.list_alerts(self.conn(), limit=50, status=None, kind=kind)


class DefinitionTests(PipelineTestCase):
    def test_json_definition_and_topo_order(self):
        path = self.write_pipeline(
            {
                "name": "demo",
                "title": "예시",
                "max_usage_pct": 70,
                "usage_budget_daily": 5,
                "steps": [
                    {"id": "b", "type": "command", "needs": ["a"], "run": [sys.executable, "-c", "print(1)"]},
                    {"id": "a", "type": "command", "run": [sys.executable, "-c", "print(0)"]},
                ],
            }
        )
        definition = pipeline.load_pipeline(path, workdir=self.root)
        self.assertEqual(definition.name, "demo")
        self.assertEqual(definition.max_usage_pct, 70)
        self.assertEqual([step.id for step in pipeline.topo_order(definition.steps)], ["a", "b"])

    def test_yaml_subset_definition(self):
        text = textwrap.dedent(
            """
            name: yaml-demo
            title: YAML 예시
            max_usage_pct: 70
            steps:
              - id: first
                name: 첫 단계
                type: command
                run: ["{python}", "-c", "print('a')"]
              - id: second
                name: 둘째
                type: command
                needs: [first]
                run:
                  - "{python}"
                  - "-c"
                  - "print('b')"
            """
        ).strip()
        path = self.write_pipeline(text, name="pipeline.yaml")
        definition = pipeline.load_pipeline(path, workdir=self.root)
        self.assertEqual(definition.name, "yaml-demo")
        self.assertEqual([step.id for step in pipeline.topo_order(definition.steps)], ["first", "second"])
        self.assertEqual(definition.steps[0].params["run"][0], "{python}")

    def test_yaml_parses_scalars_comments_and_nested_maps(self):
        value = pipeline.parse_yaml_subset(
            textwrap.dedent(
                """
                # 주석
                name: "따옴표"
                flag: true
                count: 3
                ratio: 1.5
                empty:
                needs: [a, "b"]
                defaults:
                  agents:
                    claude:
                      command: ["claude", "-p", "{prompt}"]
                """
            )
        )
        self.assertEqual(value["name"], "따옴표")
        self.assertIs(value["flag"], True)
        self.assertEqual(value["count"], 3)
        self.assertEqual(value["ratio"], 1.5)
        self.assertIsNone(value["empty"])
        self.assertEqual(value["needs"], ["a", "b"])
        self.assertEqual(value["defaults"]["agents"]["claude"]["command"][0], "claude")

    def test_duplicate_ids_rejected(self):
        path = self.write_pipeline(
            {
                "steps": [
                    {"id": "a", "type": "command", "run": ["x"]},
                    {"id": "a", "type": "command", "run": ["y"]},
                ]
            }
        )
        with self.assertRaises(pipeline.PipelineError):
            pipeline.load_pipeline(path)

    def test_unknown_need_rejected(self):
        path = self.write_pipeline(
            {"steps": [{"id": "a", "type": "command", "needs": ["nope"], "run": ["x"]}]}
        )
        with self.assertRaises(pipeline.PipelineError):
            pipeline.load_pipeline(path)

    def test_cycle_rejected(self):
        path = self.write_pipeline(
            {
                "steps": [
                    {"id": "a", "type": "command", "needs": ["b"], "run": ["x"]},
                    {"id": "b", "type": "command", "needs": ["a"], "run": ["y"]},
                ]
            }
        )
        with self.assertRaises(pipeline.PipelineError):
            pipeline.load_pipeline(path)

    def test_bad_usage_limit_rejected(self):
        path = self.write_pipeline(
            {
                "max_usage_pct": 120,
                "steps": [{"id": "a", "type": "command", "run": ["x"]}],
            }
        )
        with self.assertRaises(pipeline.PipelineError):
            pipeline.load_pipeline(path)

    def test_agent_step_requires_prompt(self):
        path = self.write_pipeline(
            {"steps": [{"id": "a", "type": "agent", "provider": "claude"}]}
        )
        with self.assertRaises(pipeline.PipelineError):
            pipeline.load_pipeline(path)

    def test_shipped_templates_load_with_70_percent_limit(self):
        items = pipeline.list_pipelines(ROOT / "pipelines")
        self.assertGreaterEqual(len(items), 3)
        names = {item["name"] for item in items}
        self.assertTrue({"code-review-and-fix", "site-qa-check", "case-publish-prep"} <= names)
        for item in items:
            with self.subTest(pipeline=item["name"]):
                self.assertNotIn("error", item)
                self.assertEqual(item["max_usage_pct"], 70)
                self.assertEqual(item["steps"][0]["id"], pipeline.topo_order(
                    pipeline.load_pipeline(ROOT / "pipelines" / item["file"]).steps
                )[0].id)


class ExecutionTests(PipelineTestCase):
    def test_command_pipeline_completes_and_alerts(self):
        summary = self.run_pipeline(
            {
                "name": "ok",
                "max_usage_pct": 70,
                "steps": [
                    {"id": "one", "name": "하나", "type": "command", "run": [sys.executable, "-c", "print('one')"]},
                    {"id": "two", "name": "둘", "type": "command", "needs": ["one"],
                     "run": [sys.executable, "-c", "print('two')"]},
                ],
            }
        )
        self.assertEqual(summary["status"], "completed")
        self.assertEqual(Path(summary["log_dir"]).name.split("-")[0], f"{summary['run_id']:04d}")
        steps = self.steps(summary["run_id"])
        self.assertEqual(steps["one"]["status"], "completed")
        self.assertEqual(steps["two"]["status"], "completed")
        self.assertIn("two", steps["two"]["output"])
        self.assertTrue(any(alert["kind"] == "completed" for alert in self.alerts()))
        self.assertEqual(summary["usage"]["calls"], 0)

    def test_failure_stops_dependents(self):
        summary = self.run_pipeline(
            {
                "name": "fail",
                "steps": [
                    {"id": "bad", "type": "command", "run": [sys.executable, "-c", "raise SystemExit(3)"]},
                    {"id": "after", "type": "command", "needs": ["bad"], "run": [sys.executable, "-c", "print(1)"]},
                ],
            }
        )
        self.assertEqual(summary["status"], "failed")
        steps = self.steps(summary["run_id"])
        self.assertEqual(steps["bad"]["status"], "failed")
        self.assertEqual(steps["after"]["status"], "skipped")
        self.assertIn("이전 단계 실패", steps["after"]["error"])
        self.assertTrue(any(alert["kind"] == "error" for alert in self.alerts()))

    def test_allow_failure_continues(self):
        summary = self.run_pipeline(
            {
                "steps": [
                    {"id": "soft", "type": "command", "allow_failure": True,
                     "run": [sys.executable, "-c", "raise SystemExit(1)"]},
                    {"id": "next", "type": "command", "run": [sys.executable, "-c", "print(2)"]},
                ]
            }
        )
        self.assertEqual(summary["status"], "completed")
        steps = self.steps(summary["run_id"])
        self.assertEqual(steps["soft"]["status"], "failed")
        self.assertEqual(steps["next"]["status"], "completed")

    def test_retries_until_success(self):
        flag = self.root / "flag.txt"
        flag.write_text("", encoding="utf-8")
        flag.unlink()
        script = (
            "import os,sys\n"
            "p=sys.argv[1]\n"
            "if os.path.exists(p):\n"
            "    print('second try'); sys.exit(0)\n"
            "open(p,'w').write('x')\n"
            "sys.exit(1)\n"
        )
        summary = self.run_pipeline(
            {
                "steps": [
                    {"id": "flaky", "type": "command", "retries": 1, "retry_delay_s": 0,
                     "run": [sys.executable, "-c", script, str(flag)]}
                ]
            }
        )
        self.assertEqual(summary["status"], "completed")
        step = self.steps(summary["run_id"])["flaky"]
        self.assertEqual(step["attempt"], 2)
        self.assertEqual(step["status"], "completed")

    def test_timeout_marks_failed(self):
        summary = self.run_pipeline(
            {
                "steps": [
                    {"id": "slow", "type": "command", "timeout_s": 1,
                     "run": [sys.executable, "-c", "import time; time.sleep(10)"]}
                ]
            }
        )
        self.assertEqual(summary["status"], "failed")
        step = self.steps(summary["run_id"])["slow"]
        self.assertEqual(step["status"], "failed")
        self.assertIn("시간 초과", step["error"])

    def test_resume_skips_completed_steps(self):
        marker = self.root / "first.log"
        gate = self.root / "gate.txt"
        append = (
            "import sys\n"
            "with open(sys.argv[1], 'a', encoding='utf-8') as f:\n"
            "    f.write(sys.argv[2])\n"
        )
        gate_script = (
            "import os,sys\n"
            "p=sys.argv[1]\n"
            "if os.path.exists(p): sys.exit(0)\n"
            "open(p,'w').write('x')\n"
            "sys.exit(1)\n"
        )
        data = {
            "name": "resume",
            "steps": [
                {"id": "first", "type": "command", "run": [sys.executable, "-c", append, str(marker), "1"]},
                {"id": "second", "type": "command", "needs": ["first"], "retries": 0,
                 "run": [sys.executable, "-c", gate_script, str(gate)]},
                {"id": "third", "type": "command", "needs": ["second"],
                 "run": [sys.executable, "-c", append, str(marker), "3"]},
            ],
        }
        first = self.run_pipeline(data)
        self.assertEqual(first["status"], "failed")
        self.assertEqual(marker.read_text(encoding="utf-8"), "1")
        self.assertEqual(self.steps(first["run_id"])["third"]["status"], "skipped")

        resumed = pipeline.run_pipeline(
            self.root / "pipeline.json",
            db_path=self.db_path,
            workdir=self.root,
            resume=first["run_id"],
            log=self.logs.append,
        )
        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(resumed["run_id"], first["run_id"])
        self.assertEqual(marker.read_text(encoding="utf-8"), "13")
        steps = self.steps(first["run_id"])
        self.assertEqual(steps["first"]["attempt"], 1)
        self.assertEqual(steps["second"]["status"], "completed")
        self.assertEqual(steps["third"]["status"], "completed")
        self.assertTrue(any("완료된 단계" in line for line in self.logs))

    def test_resume_rejects_changed_definition(self):
        data = {"steps": [{"id": "a", "type": "command", "run": [sys.executable, "-c", "print(1)"]}]}
        first = self.run_pipeline(data)
        path = self.root / "pipeline.json"
        path.write_text(json.dumps({"steps": [{"id": "a", "type": "command", "run": ["echo", "x"]}]}), encoding="utf-8")
        with self.assertRaises(pipeline.PipelineError):
            pipeline.run_pipeline(path, db_path=self.db_path, workdir=self.root, resume=first["run_id"])
        forced = pipeline.run_pipeline(
            path, db_path=self.db_path, workdir=self.root, resume=first["run_id"], force=True,
            log=self.logs.append,
        )
        self.assertEqual(forced["status"], "completed")

    def test_python_step_and_checkpoint(self):
        fixture = FIXTURES / "pipeline_steps.py"
        summary = self.run_pipeline(
            {
                "steps": [
                    {
                        "id": "sum",
                        "type": "python",
                        "callable": f"{fixture}:summarize",
                        "params": {"a": 1, "b": 2},
                    }
                ]
            }
        )
        self.assertEqual(summary["status"], "completed")
        step = self.steps(summary["run_id"])["sum"]
        self.assertEqual(step["checkpoint"]["value"], 3)
        self.assertEqual(Path(step["checkpoint"]["workdir"]).resolve(), self.root.resolve())

    def test_python_step_failure_blocks(self):
        fixture = FIXTURES / "pipeline_steps.py"
        summary = self.run_pipeline(
            {"steps": [{"id": "bad", "type": "python", "callable": f"{fixture}:fail"}]}
        )
        self.assertEqual(summary["status"], "failed")
        self.assertIn("검사 실패", self.steps(summary["run_id"])["bad"]["error"])

    def test_dry_run_writes_nothing(self):
        summary = self.run_pipeline(
            {"steps": [{"id": "a", "type": "command", "run": [sys.executable, "-c", "print(1)"]}]},
            dry_run=True,
        )
        self.assertEqual(summary["status"], "dry-run")
        self.assertFalse(self.db_path.exists())

    def test_detect_quota(self):
        cases = [
            "Error: rate limit exceeded",
            "usage limit reached for this account",
            "429 Too Many Requests",
            "Quota exceeded",
            "사용량 한도를 초과했습니다",
            "all good",
        ]
        self.assertIsNotNone(pipeline.detect_quota(cases[0]))
        self.assertIsNotNone(pipeline.detect_quota(cases[1]))
        self.assertIsNotNone(pipeline.detect_quota(cases[2]))
        self.assertIsNotNone(pipeline.detect_quota(cases[3]))
        self.assertIsNotNone(pipeline.detect_quota(cases[4]))
        self.assertIsNone(pipeline.detect_quota(cases[5]))


class AgentFallbackTests(PipelineTestCase):
    def setUp(self):
        super().setUp()
        self.agent_log = self.root / "agents.log"
        self.agent = self.root / "fake_agent.py"
        self.agent.write_text(
            textwrap.dedent(
                """
                import pathlib, sys
                provider = sys.argv[1]
                log = pathlib.Path(sys.argv[2])
                with log.open('a', encoding='utf-8') as handle:
                    handle.write(provider + '\\n')
                if provider == 'claude':
                    print('Error: usage limit reached', file=sys.stderr)
                    raise SystemExit(1)
                print('done from ' + provider)
                """
            ),
            encoding="utf-8",
        )

    def agent_pipeline(self, *, fallback=True, budget=50, max_pct=70, steps=None):
        command = lambda name: [sys.executable, str(self.agent), name, str(self.agent_log)]
        data = {
            "name": "agents",
            "max_usage_pct": max_pct,
            "usage_budget_daily": budget,
            "defaults": {"agents": {"claude": {"command": command("claude")}, "codex": {"command": command("codex")}}},
            "steps": steps
            or [
                {
                    "id": "work",
                    "type": "agent",
                    "provider": "claude",
                    "fallback": "codex" if fallback else None,
                    "prompt": "do it",
                }
            ],
        }
        return data

    def test_quota_falls_back_to_other_model(self):
        summary = self.run_pipeline(self.agent_pipeline())
        self.assertEqual(summary["status"], "completed")
        step = self.steps(summary["run_id"])["work"]
        self.assertEqual(step["provider"], "codex")
        self.assertEqual(step["attempt"], 1)
        self.assertEqual(self.agent_log.read_text(encoding="utf-8").split(), ["claude", "codex"])
        self.assertTrue(any(alert["kind"] == "quota" for alert in self.alerts()))
        self.assertEqual(summary["usage"]["calls"], 2)

    def test_quota_without_fallback_fails(self):
        summary = self.run_pipeline(self.agent_pipeline(fallback=False))
        self.assertEqual(summary["status"], "failed")
        step = self.steps(summary["run_id"])["work"]
        self.assertEqual(step["status"], "failed")
        self.assertIn("종료 코드 1", step["error"])
        self.assertTrue(any(alert["kind"] == "quota" for alert in self.alerts()))

    def test_usage_ceiling_blocks_next_model_step(self):
        steps = [
            {"id": "one", "type": "agent", "provider": "codex", "prompt": "first"},
            {"id": "two", "type": "agent", "provider": "codex", "prompt": "second", "needs": ["one"]},
        ]
        summary = self.run_pipeline(self.agent_pipeline(budget=2, max_pct=50, steps=steps))
        self.assertEqual(summary["status"], "failed")
        self.assertIn("사용량 상한", summary["error"])
        recorded = self.steps(summary["run_id"])
        self.assertEqual(recorded["one"]["status"], "completed")
        self.assertEqual(recorded["two"]["status"], "skipped")
        self.assertIn("사용량 상한", recorded["two"]["error"])
        self.assertTrue(any(alert["kind"] == "quota" for alert in self.alerts()))


class CliTests(PipelineTestCase):
    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def test_list_and_show(self):
        done = self.cli("list")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("code-review-and-fix", done.stdout)
        self.assertIn("70%", done.stdout)

        shown = self.cli("show", str(ROOT / "pipelines" / "site-qa-check.json"))
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("화면 검사", shown.stdout)
        self.assertIn("사용량 상한", shown.stdout)

    def test_run_json_output_and_usage(self):
        path = self.write_pipeline(
            {"name": "cli", "steps": [{"id": "a", "type": "command", "run": [sys.executable, "-c", "print(1)"]}]}
        )
        done = self.cli("run", str(path), "--db", str(self.db_path), "--cwd", str(self.root), "--json")
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual(payload["status"], "completed")
        self.assertEqual(payload["steps"][0]["status"], "completed")

        usage = self.cli("usage", "--db", str(self.db_path), "--budget", "10", "--json")
        self.assertEqual(usage.returncode, 0, usage.stderr)
        self.assertEqual(json.loads(usage.stdout)["calls"], 0)

    def test_usage_check_exits_one_over_ceiling(self):
        conn = db.connect(self.db_path)
        db.record_usage(conn, provider="claude", kind="agent")
        conn.close()
        done = self.cli("usage", "--db", str(self.db_path), "--budget", "1", "--max-pct", "70", "--check")
        self.assertEqual(done.returncode, 1)
        self.assertIn("상한", done.stdout)

    def test_bad_definition_exits_two(self):
        path = self.write_pipeline({"steps": []})
        done = self.cli("run", str(path), "--db", str(self.db_path))
        self.assertEqual(done.returncode, 2)
        self.assertIn("steps", done.stderr)


if __name__ == "__main__":
    unittest.main()
