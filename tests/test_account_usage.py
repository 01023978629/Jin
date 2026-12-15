import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from scripts.account_usage import (KST, LiveCodexUsage, LiveError, account_usage, claude_usage,
                                   limit_reset_at, live_windows)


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


LIMIT_MSG = ("You\u2019ve hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), visit "
             "https://chatgpt.com/settings/usage to purchase more credits or try again at Dec 19th, 2026 10:54 PM.")


def rollout(path, *events):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


def limits_line(stamp, primary, secondary, limit_id="codex"):
    return {"timestamp": stamp.isoformat(), "type": "event_msg", "payload": {"type": "token_count", "rate_limits": {
        "limit_id": limit_id, "primary": primary, "secondary": secondary}}}


class CodexLimitTest(unittest.TestCase):
    """12/16 실제: 코덱스3 은 한도에 닿아 rate_limits 칸이 비어(null) 오고 오류만 남아, Jin 이 옛 38% 를 보였습니다."""

    def setUp(self):
        self.now = datetime(2026, 12, 16, 5, 20, tzinfo=KST)
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def report(self, live=None, refresh=False):
        with patch.object(Path, "home", return_value=self.home), patch.dict("os.environ", {"T3CODE_HOME": ""}):
            return account_usage(self.home / "t3.json", self.now, live=live, refresh=refresh)

    def test_reset_time_is_read_from_the_limit_message(self):
        self.assertEqual(datetime(2026, 12, 19, 22, 54, tzinfo=KST), limit_reset_at(LIMIT_MSG))
        self.assertEqual(datetime(2026, 1, 2, 0, 5, tzinfo=KST), limit_reset_at("try again at Jan 2, 2026 12:05 AM"))
        self.assertIsNone(limit_reset_at("try again later"))

    def test_limit_error_after_old_percent_shows_full_weekly_limit(self):
        day13 = datetime(2026, 12, 13, 23, 14, tzinfo=KST)
        day15 = datetime(2026, 12, 15, 16, 24, tzinfo=KST)
        old = limits_line(day13, {"used_percent": 26, "window_minutes": 300, "resets_at": (day13 + timedelta(hours=5)).timestamp()},
                          {"used_percent": 38, "window_minutes": 10080, "resets_at": datetime(2026, 12, 19, 22, 54, 16, tzinfo=KST).timestamp()})
        rollout(self.home / ".codex-3" / "sessions" / "2026/12/13" / "rollout-a.jsonl", old)
        empty = limits_line(day15, None, None, limit_id="premium")
        hit = {"timestamp": day15.isoformat(), "type": "event_msg", "payload": {
            "type": "task_complete", "error": {"message": LIMIT_MSG, "codex_error_info": "usage_limit_exceeded"}}}
        rollout(self.home / ".codex-3" / "sessions" / "2026/12/15" / "rollout-b.jsonl", empty, hit)

        third = self.report()["accounts"][2]
        self.assertEqual("codex3", third["provider"])
        self.assertTrue(third["limitReached"])
        self.assertEqual(100, third["usedPct"])
        weekly = [w for w in third["windows"] if w["kind"] == "secondary"][0]
        self.assertEqual("2026-12-19T22:54:00+09:00", weekly["resetsAt"])
        self.assertEqual(day15.isoformat(), weekly["observedAt"])
        self.assertEqual("log", third["source"])
        self.assertTrue(third["stale"])                       # 13시간 전 기록

    def test_limit_error_is_ignored_once_newer_numbers_or_reset_pass(self):
        day15 = datetime(2026, 12, 15, 16, 24, tzinfo=KST)
        hit = {"timestamp": day15.isoformat(), "payload": {"type": "task_complete", "error": {
            "message": LIMIT_MSG, "codex_error_info": "usage_limit_exceeded"}}}
        later = limits_line(day15 + timedelta(hours=1), {"used_percent": 3, "window_minutes": 300,
                                                         "resets_at": (day15 + timedelta(hours=6)).timestamp()},
                            {"used_percent": 4, "window_minutes": 10080,
                             "resets_at": (day15 + timedelta(days=7)).timestamp()})
        rollout(self.home / ".codex" / "sessions" / "2026/12/15" / "rollout-a.jsonl", hit, later)
        first = self.report()["accounts"][0]
        self.assertFalse(first["limitReached"])
        self.assertEqual(4, first["usedPct"])

        rollout(self.home / ".codex" / "sessions" / "2026/12/15" / "rollout-a.jsonl", hit)
        self.now = datetime(2026, 12, 20, 9, 0, tzinfo=KST)         # 초기화가 지났습니다
        self.assertFalse(self.report()["accounts"][0]["limitReached"])

    def test_live_numbers_win_over_older_log_and_hide_account_id(self):
        old = limits_line(self.now - timedelta(hours=10), {"used_percent": 0, "window_minutes": 300, "resets_at": 1},
                          {"used_percent": 38, "window_minutes": 10080,
                           "resets_at": (self.now + timedelta(days=3)).timestamp()})
        rollout(self.home / ".codex-3" / "sessions" / self.now.strftime("%Y/%m/%d") / "rollout-a.jsonl", old)
        answer = {"ordinaryUsageAllowed": False, "accountId": "acct-SECRET", "rateLimits": {"limitId": "codex"},
                  "rateLimitsByLimitId": {"codex": {
                      "limitId": "codex", "planType": "plus", "rateLimitReachedType": "rate_limit_reached",
                      "primary": {"usedPercent": 0, "windowDurationMins": 300,
                                  "resetsAt": int((self.now + timedelta(hours=5)).timestamp())},
                      "secondary": {"usedPercent": 100, "windowDurationMins": 10080,
                                    "resetsAt": int(datetime(2026, 12, 19, 22, 54, 16, tzinfo=KST).timestamp())}}}}
        calls = []

        def reader(home, now):
            calls.append(home.name)
            if home.name == ".codex-2":
                raise LiveError("이 계정은 로그인돼 있지 않습니다")
            return live_windows(answer, self.now)

        live = LiveCodexUsage(reader=reader)
        report = self.report(live=live, refresh=True)
        self.assertEqual(sorted([".codex", ".codex-2", ".codex-3"]), sorted(calls))
        first, second, third, claude = report["accounts"]
        self.assertEqual("live", third["source"])
        self.assertTrue(third["limitReached"])
        self.assertEqual(100, third["usedPct"])
        self.assertEqual(self.now.isoformat(), third["checkedAt"])
        self.assertFalse(third["stale"])
        self.assertEqual("", third["liveError"])
        self.assertEqual("none", second["source"])
        self.assertIn("로그인", second["liveError"])
        self.assertEqual("none", claude["source"])
        self.assertNotIn("acct-SECRET", json.dumps(report))
        self.assertNotIn(str(self.home), json.dumps(report))

        # 5분 안에는 다시 묻지 않고, [새로 확인]은 바로 묻습니다.
        calls.clear()
        self.report(live=live)
        self.assertEqual([], calls)
        self.report(live=live, refresh=True)
        self.assertEqual(3, len(calls))

    def test_live_reader_failure_keeps_log_numbers(self):
        day = self.now - timedelta(minutes=30)
        rollout(self.home / ".codex-2" / "sessions" / day.strftime("%Y/%m/%d") / "rollout-a.jsonl",
                limits_line(day, {"used_percent": 60, "window_minutes": 300,
                                  "resets_at": (self.now + timedelta(hours=3)).timestamp()},
                            {"used_percent": 98, "window_minutes": 10080,
                             "resets_at": (self.now + timedelta(days=3)).timestamp()}))

        def reader(home, now):
            raise LiveError("40초 안에 답이 없었습니다")

        second = self.report(live=LiveCodexUsage(reader=reader), refresh=True)["accounts"][1]
        self.assertEqual("log", second["source"])
        self.assertEqual(98, second["usedPct"])
        self.assertFalse(second["stale"])
        self.assertIn("40초", second["liveError"])

    def test_live_answer_shape_errors(self):
        with self.assertRaises(LiveError):
            live_windows(None, self.now)
        with self.assertRaises(LiveError):
            live_windows({"rateLimits": None}, self.now)
        got = live_windows({"rateLimits": {"primary": {"usedPercent": 140}, "secondary": None}}, self.now)
        self.assertEqual([], got["windows"])
        self.assertFalse(got["limitReached"])

if __name__ == "__main__":
    unittest.main()
