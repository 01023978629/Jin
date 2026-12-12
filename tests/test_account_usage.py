import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from scripts.account_usage import KST, account_usage, claude_usage


class AccountUsageTest(unittest.TestCase):
    def test_report_keeps_accounts_without_usage_and_expired_windows(self):
        now = datetime(2026, 12, 13, 8, 0, tzinfo=KST)
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            account = home / ".codex"
            sessions = account / "sessions" / now.strftime("%Y/%m/%d")
            sessions.mkdir(parents=True)
            entry = {"timestamp": now.isoformat(), "payload": {"rate_limits": {
                "primary": {"used_percent": 97, "window_minutes": 300,
                            "resets_at": (now - timedelta(minutes=30)).timestamp()},
                "secondary": {"used_percent": 24, "window_minutes": 10080,
                              "resets_at": (now + timedelta(days=3)).timestamp()},
            }}}
            (sessions / "rollout-test.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
            with patch.object(Path, "home", return_value=home), patch.dict("os.environ", {"T3CODE_HOME": ""}):
                result = account_usage(home / "t3.json", now)
            self.assertEqual(["codex", "codex2", "codex3", "claudeAgent"], [a["provider"] for a in result["accounts"]])
            first, second, third, claude = result["accounts"]
            self.assertEqual(24, first["usedPct"])
            self.assertEqual("2026-12-13T07:30:00+09:00", first["windows"][0]["resetsAt"])
            self.assertIsNone(claude["usedPct"])
            self.assertTrue(first["windows"][0]["expired"])
            self.assertEqual(300, first["windows"][0]["minutes"])
            self.assertIsNone(second["usedPct"])
            self.assertEqual([], third["windows"])
            self.assertNotIn(str(home), json.dumps(result))

    def test_claude_returns_real_token_counts_without_guessing_quota(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config_home = root / "separate-claude-profile"
            projects = config_home / "projects" / "test"
            projects.mkdir(parents=True)
            profile = root / "t3-profile"
            (profile / "userdata").mkdir(parents=True)
            (profile / "userdata" / "settings.json").write_text(json.dumps({"providerInstances": {
                "claudeAgent": {"config": {"homePath": str(config_home)}}}}), encoding="utf-8")
            config = root / "t3.json"
            config.write_text(json.dumps({"env": {"T3CODE_HOME": str(profile)}}), encoding="utf-8")
            sample = {"type": "assistant", "timestamp": "2026-12-12T22:15:00Z",
                      "message": {"model": "claude-test", "usage": {"input_tokens": 12,
                                    "output_tokens": 34, "cache_read_input_tokens": 56},
                                  "content": "private test line"}}
            (projects / "test.jsonl").write_text(json.dumps(sample) + "\n")
            report = claude_usage(config)
            self.assertEqual(34, report["lastUsage"]["output_tokens"])
            self.assertEqual("2026-12-13T07:15:00+09:00", report["lastUsage"]["observedAt"])
            self.assertIsNone(report["usedPct"])
            self.assertNotIn("private test line", json.dumps(report))

    def test_claude_reports_t3_limits_with_korean_reset_times(self):
        now = datetime(2026, 12, 13, 8, 0, tzinfo=KST)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            profile = root / "profile"
            userdata = profile / "userdata"
            userdata.mkdir(parents=True)
            settings = {"providerInstances": {"claudeAgent": {"driver": "claudeAgent", "enabled": True}}}
            (userdata / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
            config = root / "t3.json"
            config.write_text(json.dumps({"env": {"T3CODE_HOME": str(profile)}}), encoding="utf-8")
            cache = profile / "caches" / "claudeAgent.json"
            cache.parent.mkdir()
            record = {"instanceId": "claudeAgent", "driver": "claudeAgent", "auth": {"private": "never returned"},
                      "usageLimits": {"checkedAt": "2026-12-12T22:30:00Z", "windows": [
                          {"id": "five_hour", "kind": "session", "windowDurationMins": 300,
                           "usedPercent": 97, "resetsAt": "2026-12-12T22:45:00Z"},
                          {"id": "seven_day", "kind": "weekly", "windowDurationMins": 10080,
                           "usedPercent": 41, "resetsAt": "2026-12-15T15:00:00Z"},
                          {"id": "seven_day_fable", "kind": "weekly", "label": "Weekly · Fable",
                           "windowDurationMins": 10080, "usedPercent": 28, "resetsAt": "2026-12-15T15:00:00Z"},
                          {"id": "bad", "kind": "weekly", "windowDurationMins": 10080,
                           "usedPercent": 105, "resetsAt": "2026-12-15T15:00:00Z"},
                      ]}}
            cache.write_text(json.dumps(record), encoding="utf-8")
            with patch.object(Path, "home", return_value=root):
                report = account_usage(config, now)["accounts"][-1]
            self.assertEqual(41, report["usedPct"])
            session, weekly, fable = report["windows"]
            self.assertTrue(session["expired"])
            self.assertEqual("2026-12-13T07:45:00+09:00", session["resetsAt"])
            self.assertEqual("2026-12-13T07:30:00+09:00", weekly["observedAt"])
            self.assertEqual("2026-12-16T00:00:00+09:00", weekly["resetsAt"])
            self.assertEqual("주간 · Fable", fable["label"])
            self.assertNotIn("never returned", json.dumps(report))

            record["usageLimits"]["windows"] = [
                {"id": "five_hour", "kind": "session", "windowDurationMins": 300, "usedPercent": 0},
            ]
            cache.write_text(json.dumps(record), encoding="utf-8")
            with patch.object(Path, "home", return_value=root):
                available = claude_usage(config, now)
                expired = claude_usage(config, now + timedelta(hours=5))
            self.assertEqual(0, available["usedPct"])
            self.assertIsNone(available["windows"][0]["resetsAt"])
            self.assertIsNone(expired["usedPct"])
            self.assertTrue(expired["windows"][0]["expired"])

if __name__ == "__main__":
    unittest.main()
