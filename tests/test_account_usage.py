import io
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.account_usage import (KST, LiveCodexUsage, LiveError, account_usage, claude_usage,
                                   limit_reset_at, live_windows, read_live_limits)


class AccountUsageTest(unittest.TestCase):
    def test_report_keeps_accounts_without_usage_and_expired_windows(self):
        now = datetime(2026, 12, 13, 8, 0, tzinfo=KST)
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            account = home / ".codex"
            fake_login(account, now - timedelta(hours=1))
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


def fake_login(home, stamp):
    home.mkdir(parents=True, exist_ok=True)
    auth = home / "auth.json"
    auth.write_text("{}", encoding="utf-8")
    os.utime(auth, (stamp.timestamp(), stamp.timestamp()))


def limit_error(stamp, message="try again at 8:53 PM."):
    return {"timestamp": stamp.astimezone(timezone.utc).isoformat(), "type": "event_msg", "payload": {
        "type": "task_complete", "error": {"message": message, "codex_error_info": "usage_limit_exceeded"}}}


class CodexLogAccuracyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.account = self.home / ".codex"
        self.hit = datetime(2026, 12, 21, 18, 24, 17, tzinfo=KST)
        self.now = self.hit + timedelta(minutes=1)
        fake_login(self.account, self.hit - timedelta(days=1))
        self.path = self.account / "sessions" / "2026/12/21" / "rollout-test.jsonl"
        self.short = {"used_percent": 77, "window_minutes": 300,
                      "resets_at": self.hit.replace(hour=20, minute=53, second=35).timestamp()}
        self.week = {"used_percent": 46, "window_minutes": 10080,
                     "resets_at": self.hit.replace(day=27, minute=44, second=4).timestamp()}
        self.before = limits_line(self.hit - timedelta(hours=1), self.short, self.week)

    def first(self, live=None):
        with patch.object(Path, "home", return_value=self.home), patch.dict(os.environ, {"T3CODE_HOME": ""}):
            return account_usage(self.home / "t3.json", self.now, live=live)["accounts"][0]

    def test_clock_only_matches_five_hour_window_and_expires_that_evening(self):
        rollout(self.path, self.before, limits_line(self.hit, None, None, "premium"), limit_error(self.hit))
        pending = Mock()
        pending.lookup.return_value = {"codex": {"busy": True}}
        first = self.first(pending)
        self.assertTrue(first["liveBusy"])
        self.assertEqual("log", first["source"])
        short, week = first["windows"]
        self.assertTrue(short["limitReached"])
        self.assertEqual([100, 46], [short["usedPct"], week["usedPct"]])
        self.assertNotIn("limitReached", week)
        self.assertEqual("2026-12-27T18:44:04+09:00", week["resetsAt"])
        self.assertEqual("2026-12-21T20:53:35+09:00", short["resetsAt"])

        self.now = self.hit.replace(hour=20, minute=53, second=34)
        self.assertTrue(self.first()["limitReached"])
        self.now += timedelta(seconds=1)
        self.assertFalse(self.first()["limitReached"])

        self.now = self.hit.replace(hour=23, minute=46)
        first = self.first()
        self.assertFalse(first["limitReached"])
        self.assertTrue(first["windows"][0]["expired"])
        self.assertEqual(46, first["usedPct"])

    def test_no_prior_windows_never_creates_weekly_100(self):
        rollout(self.path, limit_error(self.hit))
        first = self.first()
        self.assertEqual([], first["windows"])
        self.assertIsNone(first["usedPct"])
        self.assertTrue(first["limitReached"])
        self.assertTrue(first["limitWindowUnknown"])
        self.assertEqual("2026-12-21T20:53:00+09:00", first["limitResetsAt"])
        self.assertEqual(self.hit.isoformat(), first["checkedAt"])
        self.assertEqual("log", first["source"])
        self.now += timedelta(hours=6)
        self.assertEqual("none", self.first()["source"])

    def test_nearby_weekly_reset_wins_even_with_less_than_six_hours_left(self):
        weekly = dict(self.week, resets_at=self.hit.replace(hour=21, minute=1).timestamp())
        rollout(self.path, limits_line(self.hit - timedelta(hours=1), self.short, weekly),
                limit_error(self.hit, "try again at 9:01 PM."))
        short, week = self.first()["windows"]
        self.assertEqual(77, short["usedPct"])
        self.assertTrue(week["limitReached"])
        self.assertEqual(100, week["usedPct"])

    def test_missing_mismatched_and_ambiguous_resets_keep_history_only(self):
        for message, week in [("try again later", self.week), (LIMIT_MSG.replace("19th", "27th"), self.week),
                              ("try again at 8:53 PM", dict(self.week, resets_at=self.short["resets_at"]))]:
            with self.subTest(message=message):
                event = {"timestamp": self.hit.isoformat(), "payload": {
                    "codex_error_info": "usage_limit_exceeded", "message": message}}
                rollout(self.path, limits_line(self.hit - timedelta(minutes=1), self.short, week), event)
                first = self.first()
                self.assertTrue(first["limitWindowUnknown"])
                self.assertIsNone(first["usedPct"])
                self.assertEqual([77, 46], [w["usedPct"] for w in first["windows"]])
                self.assertFalse(any(w.get("limitReached") for w in first["windows"]))

    def test_login_boundary_is_per_event_even_in_a_resumed_file(self):
        fake_login(self.account, self.hit + timedelta(milliseconds=500))
        rollout(self.path, self.before, limit_error(self.hit))
        first = self.first()
        self.assertEqual("none", first["source"])
        self.assertFalse(first["limitReached"])
        self.assertEqual([], first["windows"])

        current = limits_line(self.hit + timedelta(milliseconds=500), dict(self.short, used_percent=2), None)
        rollout(self.path, self.before, limit_error(self.hit), current)
        self.assertEqual([2], [w["usedPct"] for w in self.first()["windows"]])

    def test_login_hides_previously_matching_reset_even_for_a_new_error(self):
        fake_login(self.account, self.hit - timedelta(minutes=1))
        rollout(self.path, self.before, limit_error(self.hit))
        first = self.first()
        self.assertTrue(first["limitWindowUnknown"])
        self.assertEqual([], first["windows"])

    def test_missing_login_does_not_restore_previous_numbers_or_errors(self):
        rollout(self.path, self.before, limit_error(self.hit))
        (self.account / "auth.json").unlink()
        first = self.first()
        self.assertEqual("none", first["source"])
        self.assertEqual([], first["windows"])
        self.assertFalse(first["limitReached"])

    def test_only_newer_codex_numbers_clear_the_hit_in_the_same_second(self):
        later = self.hit + timedelta(milliseconds=1)
        rollout(self.path, self.before, limit_error(self.hit), limits_line(later, self.short, self.week, "premium"))
        self.assertTrue(self.first()["limitReached"])
        rollout(self.path, self.before, limit_error(self.hit), limits_line(later, self.short, self.week))
        self.assertFalse(self.first()["limitReached"])

    def test_unknown_hit_competes_with_live_by_observation_time(self):
        rollout(self.path, self.before, limit_error(self.hit, "try again later"))
        live = Mock()
        for seconds in (-1, 1):
            got = live_windows({"rateLimits": {"secondary": {"usedPercent": 11}}},
                               self.hit + timedelta(seconds=seconds))
            live.lookup.return_value = {"codex": {"live": got}}
            first = self.first(live)
            self.assertEqual(seconds < 0, first["limitReached"])
            self.assertEqual(seconds < 0, bool(first.get("limitWindowUnknown")))
            self.assertEqual(None if seconds < 0 else 11, first["usedPct"])

    def test_live_cache_does_not_extend_a_limit_past_reset(self):
        got = live_windows({"ordinaryUsageAllowed": False, "rateLimits": {
            "primary": {"usedPercent": 100, "resetsAt": self.now.timestamp()},
            "secondary": {"usedPercent": 11, "resetsAt": self.week["resets_at"]}}}, self.hit)
        live = Mock()
        live.lookup.return_value = {"codex": {"live": got}}
        first = self.first(live)
        self.assertEqual("live", first["source"])
        self.assertFalse(first["limitReached"])
        self.assertEqual(11, first["usedPct"])
        self.assertNotIn("limitReached", first["windows"][0])
        self.assertTrue(got["windows"][0]["limitReached"])

    def test_live_error_does_not_expose_the_server_message(self):
        proc = Mock(stdin=io.BytesIO(), stdout=[b'{"id": 1, "error": {"message": "private detail"}}\n'])
        with patch("scripts.account_usage.subprocess.Popen", return_value=proc), self.assertRaises(LiveError) as raised:
            read_live_limits(self.account, self.now, exe="fake")
        self.assertNotIn("private detail", str(raised.exception))

    def test_relogin_clears_cached_live_and_immediately_retries(self):
        reader = Mock(side_effect=[{"windows": []}, LiveError("조회 실패")])
        live = LiveCodexUsage(reader=reader, clock=lambda: 1)
        homes = [("codex", self.account)]
        self.assertIsNotNone(live.lookup(homes, wait=3)["codex"]["live"])
        fake_login(self.account, self.hit)
        after = live.lookup(homes, wait=3)["codex"]
        self.assertIsNone(after["live"])
        self.assertEqual("조회 실패", after["error"])
        self.assertEqual(2, reader.call_count)

    def test_response_started_before_login_cannot_replace_newer_live(self):
        started, release = threading.Event(), threading.Event()

        def reader(home, now):
            if not started.is_set():
                started.set()
                release.wait(5)
                return {"old": True}
            return {"old": False}

        live = LiveCodexUsage(reader=reader, clock=lambda: 1)
        homes = [("codex", self.account)]
        try:
            live.lookup(homes)
            self.assertTrue(started.wait(3))
            worker = live.running["codex"]
            fake_login(self.account, self.hit)
            self.assertFalse(live.lookup(homes, wait=3)["codex"]["live"]["old"])
        finally:
            release.set()
        worker.join(3)
        self.assertFalse(live.lookup(homes)["codex"]["live"]["old"])


class CodexLimitTest(unittest.TestCase):
    """12/16 실제: 코덱스3 은 한도에 닿아 rate_limits 칸이 비어(null) 오고 오류만 남아, Jin 이 옛 38% 를 보였습니다."""

    def setUp(self):
        self.now = datetime(2026, 12, 16, 5, 20, tzinfo=KST)
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        for folder in (".codex", ".codex-2", ".codex-3"):
            fake_login(self.home / folder, self.now - timedelta(days=5))

    def report(self, live=None, refresh=False):
        with patch.object(Path, "home", return_value=self.home), patch.dict("os.environ", {"T3CODE_HOME": ""}):
            return account_usage(self.home / "t3.json", self.now, live=live, refresh=refresh)

    def test_reset_time_is_read_from_the_limit_message(self):
        self.assertEqual(datetime(2026, 12, 19, 22, 54, tzinfo=KST), limit_reset_at(LIMIT_MSG))
        self.assertEqual(datetime(2026, 1, 2, 0, 5, tzinfo=KST), limit_reset_at("try again at Jan 2, 2026 12:05 AM"))
        self.assertIsNone(limit_reset_at("try again later"))
        before_midnight = datetime(2026, 12, 31, 14, 50, tzinfo=timezone.utc)
        self.assertEqual(datetime(2027, 1, 1, 0, 5, tzinfo=KST),
                         limit_reset_at("try again at 12:05 AM", before_midnight))
        self.assertIsNone(limit_reset_at("try again at 14:80 PM", before_midnight))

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
        self.assertEqual("2026-12-19T22:54:16+09:00", weekly["resetsAt"])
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
