#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin 아침·저녁 자동 브리핑(scripts/daily_briefing.py) 검사 — 계획 3차.

1) 설정 기본값은 켜짐 · 카톡 보냄 · 시각은 5단계 시간표(2단계 아침 점검 · 4단계 저녁 검수·승인)를 따릅니다.
   값이 틀리면 BriefingError 로 돌려줍니다.
2) ① 열린 PR · 검사 통과/실패/대기 · 오늘 머지 ② 답 · 승인 대기 · 멈춘 작업방 ③ 감시 스냅샷을
   방 제목 · 동·호수 · 전화번호 · 경로 없이 저장소 · 번호 · 건수로만 모읍니다.
3) 같은 날짜의 같은 슬롯은 하루 한 번만 카톡으로 갑니다(서버를 다시 켜도 다시 보내지 않습니다).
   하루가 지나면 그날 가장 최근 슬롯 하나만 보냅니다.
4) 화면 [지금 브리핑 만들기] 는 미리보기만, [카톡으로 받기] 는 그 슬롯을 오늘 보낸 것으로 남깁니다.
5) 카톡봇 폴더가 없으면 pending 으로 두고 조용히 넘어갑니다(브리핑 자체는 만듭니다).
6) 서버: /api/health 의 briefing · GET/POST /api/briefing(만들기 · 보내기 · 설정 · 꺼짐) · 설정 파일 정적 차단.
7) 화면: 일별 루프 탭의 브리핑 카드가 상태에 맞게 그려집니다(node) — 휴대폰 보기(보기 전용)에서는
   최근 브리핑 · 오늘 발송 상태만 읽고 만들기 · 보내기 · 켜기 버튼은 그리지 않습니다.
8) 피클 드라이브(rooms_drive)가 켜져 있고 대기 · 오류가 있으면 건수 한 줄을 더합니다(경로는 빼고).
9) PR 자료의 기준 시각을 밝히고(`GitHub 자료 12/16 09:00 기준`), 없거나 12시간보다 오래되면 '자료가 오래됨' 을 붙입니다.
10) 2 · 4단계를 시간표에서 끄면 그 브리핑도 자동 발송에서 뻐집니다.
11) 카톡봇이 꺼져 있어 실제로 가지 않은 브리핑은 '보냄'이 아니라 queued 로 남깁니다.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import daily_briefing as db     # noqa: E402
import rooms                   # noqa: E402
import test_api                # noqa: E402
import server                  # noqa: E402

KST = timezone(timedelta(hours=9))
NODE = shutil.which("node")
APP = (ROOT / "app.js").read_text(encoding="utf-8")
SCHEDULE = {"morning": "06:17", "evening": "18:00"}


def at(day=18, hour=6, minute=30, month=12):
    return datetime(2026, month, day, hour, minute, tzinfo=KST)


def live_doc(open_prs=None, merged=None):
    """LIVE 상태 흉내 — PR 결과물만 있으면 됩니다."""
    outs = []
    for pr in (open_prs or []):
        outs.append(pr)
    for pr in (merged or []):
        outs.append(pr)
    return {"outputs": outs}


def pr_out(repo="Jin", n=34, checks=None, draft=False, status="working", at_text="12/17 22:10",
           merged_sub=""):
    return {"type": "pr", "repo": repo, "prNumber": str(n), "status": status, "at": at_text,
            "draft": draft, "sub": merged_sub or ("%s #%s · 검토 대기" % (repo, n)),
            "pr": {"checks": checks or []}}


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jin-briefing-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.data = self.tmp / "data"
        self.data.mkdir()
        self.kakao = self.tmp / "mm-kakaobot"
        (self.kakao / "data" / "requests").mkdir(parents=True)
        self.now = at()
        self.live = live_doc([pr_out()])
        self.store = rooms.RoomStore(self.data)
        patcher = mock.patch("kakaobot_status.summarize", return_value={"found": False})
        self.bot_summary = patcher.start()
        self.addCleanup(patcher.stop)
        self.bot("off")            # 실제 PC 의 카톡봇 상태에 기대지 않게 기본은 '꺼짐'

    def bot(self, state="on"):
        """카톡봇 상태를 정해 둡니다 — 'on' 이면 보냄, 'off' 면 queued 로 남아야 합니다."""
        patcher = mock.patch.object(db.kakaobot_notify, "bot_state", lambda *a, **k: state)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, schedule=SCHEDULE, now=None):
        """시각을 고정한 Briefing — 지금 만든 자료를 그대로 봅니다."""
        fixed = (now or self.now).timestamp()
        return db.Briefing(self.data, live=lambda: self.live, rooms=self.store, notify_dirs=[self.kakao],
                           clock=lambda: fixed, schedule=(lambda: schedule) if schedule else None)

    def notices(self):
        return sorted((self.kakao / "data" / "requests").glob("pickle1-notice-*.json"))

    def notice_texts(self):
        out = []
        for path in self.notices():
            out.append(json.loads(path.read_text(encoding="utf-8"))["args"]["text"])
        return out


class BeforeSyncTest(Base):
    def setUp(self):
        super().setUp()
        self.live["live"] = {"generatedAt": (self.now - timedelta(days=1)).isoformat()}
        self.br = self.make(schedule={"morning": "06:17", "evening": "21:00"})
        self.br.sync = server.briefing_sync
        self.logs = []
        self.br.log_fn = self.logs.append

    def check_once(self, reason):
        with mock.patch.object(db.kakaobot_notify, "send_notice",
                               wraps=db.kakaobot_notify.send_notice) as send:
            self.assertTrue(self.br.tick()["queued"])
            self.assertEqual(self.br.tick()["slot"], "")
            send.assert_called_once()
        self.assertEqual(len(self.notices()), 1)
        self.assertEqual(len(self.logs), 1)
        self.assertTrue(self.logs[0].startswith("브리핑 전 동기화 "))
        result = self.make().status()["lastSyncBefore"]
        self.assertEqual(result["reason"], reason)
        self.assertEqual(result["ok"], not reason)
        self.assertEqual(result["at"], self.now.isoformat())
        self.assertGreaterEqual(result["elapsedMs"], 0)
        if reason:
            self.assertIn("자료가 오래됨", self.notice_texts()[0])
        else:
            self.assertNotIn("자료가 오래됨", self.notice_texts()[0])

    def test_refresh_before_sending(self):
        def refresh(quick, deadline):
            self.live = live_doc([pr_out(n=99)])
            self.live["generatedAt"] = self.now.isoformat()
            return {"ok": True}

        with mock.patch.object(server, "do_sync", side_effect=refresh) as sync:
            self.check_once("")
            sync.assert_called_once_with(quick=False, deadline=mock.ANY)
        self.assertIn("Jin #99", self.notice_texts()[0])

    def test_collection_failure_keeps_old_pr_and_warning(self):
        with mock.patch.object(server, "add_log"), mock.patch.object(server, "sources_summary"), \
                mock.patch.object(server, "live_meta"), \
                mock.patch.object(server, "run_cmd", return_value=(False, "", "error", 1)) as run:
            self.check_once("collection_failed")
            run.assert_called_once()
            self.assertEqual(Path(run.call_args.args[0][1]).name, "collect_live_sources.py")
            self.assertGreater(run.call_args.kwargs["timeout"], 0)
            # 같은 시각에도 (now + 120) - now는 반올림으로 120을 조금 넘을 수 있다.
            self.assertLessEqual(run.call_args.kwargs["timeout"], 120 + 1e-6)
        self.assertIn("Jin #34", self.notice_texts()[0])

    def test_collection_timeout_uses_remaining_time_and_cap(self):
        with mock.patch.object(server, "add_log"), mock.patch.object(server, "sources_summary"), \
                mock.patch.object(server, "live_meta"), mock.patch.object(server.time, "monotonic", return_value=50), \
                mock.patch.object(server, "run_cmd", return_value=(False, "", "error", 1)) as run:
            for deadline, expected in [(65, 15), (450, 300), (49, 0), (None, 300)]:
                with self.subTest(deadline=deadline):
                    server.do_sync(deadline=deadline)
                    self.assertEqual(run.call_args.kwargs["timeout"], expected)

    def test_threshold_and_missing_timestamp(self):
        self.br.sync = mock.Mock(return_value={"ok": False})
        self.live["live"]["generatedAt"] = (self.now - timedelta(minutes=60)).isoformat()
        self.br.build_now()
        self.br.sync.assert_not_called()
        self.assertEqual(self.br.status()["lastSyncBefore"]["reason"], "fresh")
        self.br.update_settings(sync_before_min=59)
        self.br.build_now()
        self.br.sync.assert_called_once_with(120)
        self.live = {}
        self.br.build_now()
        self.assertEqual(self.br.sync.call_count, 2)
        self.assertFalse(self.notices())

    def test_disabled(self):
        self.br.update_settings(sync_before=False)
        with mock.patch.object(server, "do_sync") as sync:
            self.check_once("disabled")
            sync.assert_not_called()

    def test_manual_send_during_sync_uses_key_once(self):
        def concurrent_send(timeout):
            self.br.sync = mock.Mock(return_value={"ok": False, "reason": "busy"})
            self.br.build_now("morning", send=True)
            return {"ok": False}

        self.br.sync = concurrent_send
        with mock.patch.object(db.kakaobot_notify, "send_notice",
                               wraps=db.kakaobot_notify.send_notice) as send:
            self.assertEqual(self.br.tick()["slot"], "")
            send.assert_called_once()
        self.assertEqual(len(self.notices()), 1)

    def test_slot_expires_while_waiting_for_sync(self):
        for hour in (20, 23):
            with self.subTest(hour=hour):
                self.now = at(hour=hour, minute=59).replace(second=50)
                self.br.clock = lambda: self.now.timestamp()

                def advance(timeout):
                    self.now += timedelta(seconds=30)
                    return {"ok": False}

                self.br.sync = advance
                with mock.patch.object(db.kakaobot_notify, "send_notice") as send:
                    self.assertEqual(self.br.tick()["slot"], "")
                    send.assert_not_called()
                self.assertEqual(self.now.second, 20)

    def test_failed_github_refresh_is_visible_and_retried(self):
        def fail(timeout):
            self.live["live"] = {"generatedAt": self.now.isoformat(), "github": {
                "observedAt": (self.now - timedelta(minutes=5)).isoformat(),
                "allFailed": True, "failedRepos": ["sample"]}}
            return {"ok": False, "reason": "github_failed"}

        self.br.sync = mock.Mock(side_effect=fail)
        self.check_once("github_failed")
        self.assertIn("조회 실패 sample", self.notice_texts()[0])
        self.br.build("morning")
        self.assertEqual(self.br.sync.call_count, 2)

    def test_evening_follows_schedule(self):
        self.br.sync = mock.Mock(return_value={"ok": False})
        self.assertEqual(self.br.tick(at(hour=6, minute=17))["slot"], "morning")
        self.assertEqual(self.br.tick(at(hour=20, minute=59))["slot"], "")
        self.assertEqual(self.br.tick(at(hour=21, minute=0))["slot"], "evening")
        self.assertEqual(self.br.sync.call_count, 2)
        self.assertEqual(len(self.notices()), 2)

    def test_busy(self):
        with server.SYNC_LOCK, mock.patch.object(server, "do_sync") as sync:
            self.check_once("busy")
            sync.assert_not_called()

    def test_failed(self):
        with mock.patch.object(server, "do_sync", return_value={"ok": False}) as sync:
            self.check_once("failed")
            sync.assert_called_once()

    def test_fallback_is_not_success(self):
        with mock.patch.object(server, "do_sync", return_value={
                "ok": True, "fallback": True, "reason": "sources_missing"}):
            self.check_once("sources_missing")

    def test_timeout_keeps_lock_until_worker_finishes(self):
        release = threading.Event()
        self.br.update_settings(sync_timeout_sec=1)

        def slow(**kwargs):
            release.wait(5)
            return {"ok": True}

        with mock.patch.object(server, "do_sync", side_effect=slow) as sync:
            try:
                self.check_once("timeout")
                self.assertTrue(server.SYNC_STATE["running"])
                self.assertTrue(server.pc_working())
                self.assertEqual(server.briefing_sync(1)["reason"], "busy")
                sync.assert_called_once()
            finally:
                release.set()
                self.assertTrue(server.SYNC_LOCK.acquire(timeout=2))
                server.SYNC_LOCK.release()
                self.assertFalse(server.SYNC_STATE["running"])


class SettingsTest(Base):
    def test_defaults_follow_loop_schedule(self):
        br = self.make()
        st = br.settings()
        self.assertIs(st["enabled"], True)
        self.assertIs(st["sendKakao"], True)
        times, source, off = br.times()
        self.assertEqual(times, {"morning": "06:17", "evening": "18:00"})
        self.assertEqual(source, "schedule")
        self.assertEqual(off, [])
        self.assertFalse((self.data / "briefing.json").exists())   # 바꾸기 전에는 파일을 만들지 않습니다

    def test_without_schedule_uses_defaults(self):
        br = self.make(schedule=None)
        times, source, off = br.times()
        self.assertEqual(times, db.DEFAULT_TIMES)
        self.assertEqual(source, "default")
        self.assertEqual(off, [])

    def test_screen_times_override_schedule(self):
        br = self.make()
        st = br.update_settings(morning_at="08:30", evening_at="19:05")
        self.assertEqual(st["morningAt"], "08:30")
        self.assertEqual(st["eveningAt"], "19:05")
        times, source, _off = br.times()
        self.assertEqual(times, {"morning": "08:30", "evening": "19:05"})
        self.assertEqual(source, "setting")
        st = br.update_settings(morning_at="")            # 비우면 다시 시간표를 따릅니다
        self.assertEqual(st["morningAt"], "")
        self.assertEqual(br.times()[0]["morning"], "06:17")

    def test_bad_values_are_rejected(self):
        br = self.make()
        with self.assertRaises(db.BriefingError):
            br.update_settings(enabled="yes")
        with self.assertRaises(db.BriefingError):
            br.update_settings(send_kakao=1)
        with self.assertRaises(db.BriefingError):
            br.update_settings(morning_at="25:99")
        with self.assertRaises(db.BriefingError):
            br.update_settings(poll_sec=1)
        self.assertIs(br.settings()["enabled"], True)


class CollectTest(Base):
    def test_pr_stats_counts_and_repo_summary(self):
        outputs = [
            pr_out("Jin", 34, checks=[{"name": "linux", "ok": True}, {"name": "win", "ok": True}]),
            pr_out("Jin", 35, checks=[{"name": "linux", "ok": False}], draft=True),
            pr_out("manmool", 281, checks=[{"name": "linux", "ok": None}]),
            pr_out("manmool", 282, checks=[]),
            pr_out("Jin", 30, status="done", at_text="12/18 09:10", merged_sub="Jin #30 · 머지됨"),
            pr_out("Jin", 29, status="done", at_text="12/16 10:00", merged_sub="Jin #29 · 머지됨"),
            {"type": "note", "title": "PR 아님"},
        ]
        prs = db.pr_stats(outputs, self.now)
        self.assertEqual(prs["open"], 4)
        self.assertEqual(prs["draft"], 1)
        self.assertEqual(prs["pass"], 1)
        self.assertEqual(prs["fail"], 1)
        self.assertEqual(prs["pending"], 1)
        self.assertEqual(prs["pendingChecks"], 1)
        self.assertEqual(prs["mergedToday"], 1)                 # 어제(16일) 머지는 오늘로 세지 않습니다
        repos = dict(prs["repos"])
        self.assertEqual(repos["Jin"], {"open": 2, "pass": 1, "fail": 1, "pending": 0})
        self.assertEqual(repos["manmool"], {"open": 2, "pass": 0, "fail": 0, "pending": 1})
        self.assertIn("Jin #34", prs["items"])
        self.assertIn("Jin #35 초안", prs["items"])

    def test_room_stats_counts_waiting_review_and_stale(self):
        old = (self.now - timedelta(hours=3)).isoformat(timespec="seconds")
        items = [
            {"id": "r1", "status": "running", "step": 1, "stepStatus": "waiting", "lastAt": old},
            {"id": "r2", "status": "running", "step": 2, "stepStatus": "review", "lastAt": old},
            {"id": "r3", "status": "done", "step": 3, "stepStatus": "done", "lastAt": old},
            {"id": "r4", "status": "stopped", "step": 1, "stepStatus": "waiting", "lastAt": old},
        ]
        out = db.room_stats(items, self.now.timestamp(), 30)
        self.assertEqual(out["waiting"], 1)
        self.assertEqual(out["review"], 1)
        self.assertEqual(out["stale"], 1)                      # 오래된 답 대기만 멈춘 방입니다
        self.assertIn("승인 대기 1곳 · 멈춘 방 1곳", db.room_line(out))

    def test_overdue_reviews_are_not_stalled_in_either_briefing_line(self):
        old = (self.now - timedelta(hours=26)).isoformat(timespec="seconds")
        items = [{"id": rid, "status": "running", "stepStatus": "review", "lastAt": old}
                 for rid in ("r1", "r2")]
        now = self.now.timestamp()
        stats = db.room_stats(items, now)
        self.assertEqual((stats["review"], stats["stale"]), (2, 0))
        self.assertEqual(db.room_line(stats), "답 대기 0곳 · 승인 대기 2곳")
        issues = db.watchdog.stale_rooms(items, now, 1800)
        snapshot = db.wd_snapshot({"enabled": True, **db.watchdog.issue_summary(issues)})
        self.assertEqual((snapshot["roomCount"], snapshot["reviewCount"], snapshot["stalledRoomCount"]),
                         (2, 2, 0))
        self.assertEqual(db.wd_line(snapshot), "자동 감시 2건 — 승인 대기 2곳")

    def test_real_rooms_store_is_counted(self):
        room = self.store.create_room("수정타운 15동 604호 배수관", "010-2397-8629 로 연락",
                                      [{"name": "검토", "agent": "pickle1"}])
        br = self.make()
        prs, rooms_doc, wd = br.collect(self.now)
        self.assertEqual(rooms_doc["waiting"], 1)
        self.assertIsNone(wd)                                  # 감시 객체가 없으면 None
        self.assertIn(self.store.watch_rooms()[0]["id"], [room["id"]])


class TextTest(Base):
    def test_morning_text_has_numbers_not_titles(self):
        room = self.store.create_room("수정타운 15동 604호 배수관", "010-2397-8629 로 연락",
                                      [{"name": "검토", "agent": "pickle1"}])
        self.live = live_doc([pr_out("Jin", 34, checks=[{"name": "linux", "ok": True}])])
        br = self.make()
        doc = br.build("morning", self.now)
        text = doc["text"]
        self.assertTrue(text.startswith("Jin 아침 브리핑 · 12/18(금) 06:17"))
        self.assertIn("열린 PR 1건", text)
        self.assertIn("Jin #34", text)
        self.assertIn("답 대기 1곳", text)
        for secret in ("수정타운", "604", "010-2397-8629", "2397", "배수관"):
            self.assertNotIn(secret, text)
        self.assertNotIn("C:\\", text)
        # 방 id 는 상태 파일에도, 글에도 제목 대신 들어가지 않습니다(건수만 셉니다).
        self.assertNotIn(room["title"], text)

    def test_evening_text_shows_today_merge(self):
        self.live = live_doc([pr_out("Jin", 34)], merged=[pr_out("Jin", 30, status="done",
                                                                 at_text="12/18 09:10",
                                                                 merged_sub="Jin #30 · 머지됨")])
        br = self.make()
        text = br.build("evening", self.now).get("text")
        doc = br.build("evening", at(hour=18, minute=30))
        self.assertIn("오늘 머지 1건", doc["text"])
        self.assertIn("저녁 브리핑", doc["text"])
        self.assertLessEqual(len(doc["text"]), 600)
        self.assertIsInstance(text, str)

    def test_hanging_lines_are_masked(self):
        self.assertEqual(db.clean_line("C:\\Users\\jin\\data\\rooms.json 열림"), "(경로 가림) 열림")
        self.assertEqual(db.clean_line("010-2397-8629 로 연락"), "(번호 가림) 로 연락")
        self.assertEqual(db.clean_line("101동 1001호 공사"), "(동·호수 가림) (동·호수 가림) 공사")
        self.assertEqual(db.clean_line("https://github.com/x/y 확인"), "(주소 가림) 확인")


class LiveRefTest(Base):
    """PR 자료의 기준 시각 — 옛 동기화를 오늘 것처럼 읽지 않게."""

    def live_with(self, generated_at=None, label=None):
        doc = live_doc([pr_out("Jin", 34)])
        if generated_at is not None:
            doc["generatedAt"] = generated_at
        if label is not None:
            doc["generatedLabel"] = label
        self.live = doc
        return self.make()

    def test_recent_data_shows_the_time(self):
        br = self.live_with("2026-12-18T06:00:00+09:00", "12/18 06:00")
        doc = br.build("morning", self.now)
        self.assertIn("GitHub 자료 12/18 06:00 기준", doc["text"])
        self.assertNotIn("자료가 오래됨", doc["text"])
        self.assertIs(doc["liveRef"]["stale"], False)

    def test_old_data_is_marked(self):
        br = self.live_with("2026-12-16T09:00:00+09:00", "12/16 09:00")
        doc = br.build("morning", self.now)
        self.assertIn("GitHub 자료 12/16 09:00 기준 — 자료가 오래됨", doc["text"])
        self.assertIs(doc["liveRef"]["stale"], True)
        self.assertEqual(doc["liveRef"]["label"], "12/16 09:00")

    def test_reference_line_sits_right_under_the_head(self):
        br = self.live_with("2026-12-18T06:00:00+09:00", "12/18 06:00")
        lines = br.build("morning", self.now)["lines"]
        self.assertEqual(lines[0], "GitHub 자료 12/18 06:00 기준")
        self.assertIn("열린 PR 1건", lines[1])

    def test_label_without_time_is_still_marked_old(self):
        br = self.live_with(None, "12/16 09:00")
        self.assertIn("GitHub 자료 12/16 09:00 기준 — 자료가 오래됨", br.build("morning", self.now)["text"])

    def test_real_live_state_shape_is_read(self):
        """build_live_state.py 가 만든 파일은 기준 시각이 `live` 안에 있습니다."""
        self.live = {"outputs": [pr_out("Jin", 34)],
                     "live": {"generatedAt": "2026-12-16T09:00:00+09:00",
                              "generatedLabel": "12/16 09:00"}}
        doc = self.make().build("morning", self.now)
        self.assertIn("GitHub 자료 12/16 09:00 기준 — 자료가 오래됨", doc["text"])

    def test_missing_live_says_no_data(self):
        self.live = {}
        doc = self.make().build("morning", self.now)
        self.assertIn("GitHub 자료 없음", doc["text"])
        self.assertNotIn("열린 PR 없음", doc["text"])        # 없는 자료를 'PR 없음' 으로 읽히지 않게


class StepSwitchTest(Base):
    """2 · 4단계를 시간표에서 끄면 그 브리핑도 자동으로 꺼집니다."""

    def test_off_slot_is_skipped(self):
        br = self.make(schedule={"morning": "06:17", "evening": "18:00", "off": ["morning"]})
        self.assertEqual(br.due_slot(at(hour=6, minute=30)), "")
        self.assertEqual(br.due_slot(at(hour=15, minute=0)), "")
        self.assertEqual(br.due_slot(at(hour=18, minute=5)), "evening")
        self.assertEqual(br.tick(at(hour=6, minute=30))["slot"], "")
        st = br.status(at(hour=6, minute=30))
        self.assertEqual(st["off"], ["morning"])
        self.assertIs(st["stepOff"]["morning"], True)
        self.assertIs(st["stepOff"]["evening"], False)
        self.assertIn("단계 꺼짐", br.detail_text(at(hour=6, minute=30)))

    def test_both_off_sends_nothing(self):
        br = self.make(schedule={"morning": "06:17", "evening": "18:00",
                                 "off": ["morning", "evening"]})
        res = br.tick(at(hour=19, minute=0))
        self.assertEqual(res["slot"], "")
        self.assertEqual(self.notices(), [])

    def test_on_map_also_works(self):
        br = self.make(schedule={"morning": "06:17", "evening": "18:00",
                                 "on": {"morning": False, "evening": True}})
        self.assertEqual(br.due_slot(at(hour=6, minute=30)), "")
        self.assertEqual(br.due_slot(at(hour=18, minute=5)), "evening")

    def test_manual_preview_still_works_for_off_slot(self):
        br = self.make(schedule={"morning": "06:17", "evening": "18:00", "off": ["morning"]})
        doc = br.build_now("morning")
        self.assertIs(doc["stepOff"], True)
        self.assertIn("아침 브리핑", doc["title"])
        self.assertEqual(self.notices(), [])


class FakeDrive:
    """rooms_drive.PickleDrive 흉내 — 폴더 경로를 넣어 두어도 브리핑 글에 새면 안 됩니다."""

    def __init__(self, enabled=True, ready=True, waiting=0, folder_error="", last_error="",
                 folder="G:\\내 드라이브\\Jin_피클"):
        self.enabled = enabled
        self.ready = ready
        self.waiting = waiting
        self.folder_error = folder_error
        self.last_error = last_error
        self.folder = folder
        self.asked = []

    def status(self, show_folder=True):
        self.asked.append(show_folder)
        doc = {"enabled": self.enabled, "ready": self.ready, "pollSec": 30,
               "folderError": "" if self.ready else self.folder_error,
               "lastError": self.last_error, "lastAt": "2026-12-18T06:10:00+09:00"}
        if show_folder:
            doc["folder"] = self.folder
        return doc

    def waiting_count(self):
        return self.waiting


class DriveLineTest(Base):
    """피클 드라이브 — 켜져 있고 대기 · 오류가 있을 때만 건수 한 줄(경로 · 제목 없음)."""

    def build(self, drive):
        br = db.Briefing(self.data, live=lambda: self.live, rooms=self.store, drive=drive,
                         notify_dirs=[self.kakao], clock=lambda: self.now.timestamp(),
                         schedule=lambda: SCHEDULE)
        return br.build("morning", self.now)

    def test_waiting_requests_are_counted_in_one_line(self):
        fake = FakeDrive(waiting=2)
        doc = self.build(fake)
        self.assertIn("피클 드라이브 — 요청 2건 대기", doc["text"])
        self.assertEqual(doc["counts"]["drive"]["waiting"], 2)
        self.assertIs(doc["counts"]["drive"]["enabled"], True)
        self.assertEqual(fake.asked, [False])                  # 폴더 경로는 받지 않습니다
        for secret in ("G:\\", "Jin_피클", "내 드라이브"):
            self.assertNotIn(secret, doc["text"])

    def test_connection_problem_is_one_line_without_path(self):
        doc = self.build(FakeDrive(ready=False, folder_error="G:\\내 드라이브\\Jin_피클 폴더를 찾지 못했습니다"))
        self.assertIn("피클 드라이브 — 연결 확인 필요", doc["text"])
        self.assertNotIn("G:\\", doc["text"])
        self.assertNotIn("Jin_피클", doc["text"])

    def test_last_error_also_shows_the_line(self):
        doc = self.build(FakeDrive(last_error="드라이브 폴더를 쓰지 못했습니다 (Permission denied)"))
        self.assertIn("피클 드라이브 — 연결 확인 필요", doc["text"])

    def test_off_or_no_drive_is_left_out(self):
        doc = self.build(FakeDrive(enabled=False, waiting=3))
        self.assertNotIn("피클 드라이브", doc["text"])
        self.assertIs(doc["counts"]["drive"]["enabled"], False)
        doc = self.build(None)
        self.assertNotIn("피클 드라이브", doc["text"])
        self.assertIsNone(doc["counts"]["drive"])

    def test_on_with_nothing_waiting_is_left_out(self):
        doc = self.build(FakeDrive())
        self.assertNotIn("피클 드라이브", doc["text"])
        self.assertEqual(doc["counts"]["drive"], {"enabled": True, "ready": True, "error": "", "waiting": 0})

    def test_drive_line_sits_after_rooms_and_before_watchdog(self):
        self.live = live_doc([pr_out()])
        self.store.create_room("수정타운 15동 604호 배수관", "010-2397-8629 로 연락",
                               [{"name": "검토", "agent": "pickle1"}])
        doc = self.build(FakeDrive(waiting=1))
        lines = doc["text"].split("\n")
        self.assertLess(next(i for i, x in enumerate(lines) if "답 대기" in x),
                        next(i for i, x in enumerate(lines) if "피클 드라이브" in x))
        self.assertLess(next(i for i, x in enumerate(lines) if "피클 드라이브" in x),
                        next(i for i, x in enumerate(lines) if "자동 감시" in x))

    def test_real_drive_counts_pickle1_waiting_only(self):
        import rooms_drive
        self.store.create_room("수정타운 15동 604호 배수관", "010-2397-8629 로 연락",
                               [{"name": "검토", "agent": "pickle1"}])
        self.store.create_room("다른 방", "요청", [{"name": "검토", "agent": "claude"}])
        drive = rooms_drive.PickleDrive(self.data, self.store)
        self.assertEqual(drive.waiting_count(), 1)            # 피클1 몫만 셉니다
        self.assertFalse((self.data / "pickle-drive.json").exists())   # 세기만 하고 설정을 만들지 않습니다
        self.assertFalse((self.data / "요청").exists())


class SlotTest(Base):
    def test_due_slot_follows_loop_times(self):
        br = self.make()
        self.assertEqual(br.due_slot(at(hour=5, minute=0)), "")
        self.assertEqual(br.due_slot(at(hour=6, minute=17)), "morning")
        self.assertEqual(br.due_slot(at(hour=12, minute=0)), "morning")
        self.assertEqual(br.due_slot(at(hour=18, minute=0)), "evening")
        self.assertEqual(br.due_slot(at(hour=23, minute=59)), "evening")

    def test_screen_times_move_the_slot(self):
        br = self.make()
        br.update_settings(morning_at="08:30", evening_at="19:00")
        self.assertEqual(br.due_slot(at(hour=7, minute=0)), "")
        self.assertEqual(br.due_slot(at(hour=8, minute=31)), "morning")
        self.assertEqual(br.due_slot(at(hour=18, minute=30)), "morning")
        self.assertEqual(br.due_slot(at(hour=19, minute=1)), "evening")

    def test_off_sends_nothing(self):
        br = self.make()
        br.update_settings(enabled=False)
        self.assertEqual(br.due_slot(at(hour=20)), "")
        res = br.tick(at(hour=20))
        self.assertEqual(res["skipped"], "off")
        self.assertEqual(self.notices(), [])


class SendTest(Base):
    def test_live_block_and_recovery_with_watchdog_disabled(self):
        br = self.make()
        br.wd = mock.Mock()
        br.wd.status.return_value = {"enabled": False, "count": 0, "kakaoBlocked": False}
        self.bot_summary.return_value = {"fresh": True, "running": True, "kakaoBlocked": True}
        with mock.patch.object(db.kakaobot_notify, "send_notice") as notify:
            self.assertTrue(br.tick(at(hour=6, minute=30))["pending"])
            notify.assert_not_called()
        br.wd.status.return_value = {"enabled": False, "count": 1, "kakaoBlocked": True}
        self.bot_summary.return_value["kakaoBlocked"] = False
        self.assertTrue(br.tick(at(hour=6, minute=32))["queued"])
        self.assertEqual(len(self.notices()), 1)

    def test_disabled_watchdog_block_when_live_status_unavailable(self):
        br = self.make()
        br.wd = mock.Mock()
        br.wd.status.return_value = {"enabled": False, "count": 1, "kakaoBlocked": True}
        self.assertTrue(br.tick(at(hour=6, minute=30))["pending"])
        self.assertEqual(self.notices(), [])

    def test_blocked_keeps_preview_without_notify(self):
        br = self.make()
        br.wd = mock.Mock()
        br.wd.status.return_value = {"enabled": True, "count": 1, "kakaoBlocked": True,
                                     "summary": "카톡봇이 240분째 방을 못 읽어요(원인: 카톡 숨김·잠김)"}
        with mock.patch.object(db.kakaobot_notify, "send_notice") as notify:
            out = br.tick(at(hour=6, minute=30))
            notify.assert_not_called()
        self.assertTrue(out["pending"])
        self.assertIn("카톡 숨김·잠김", br.build("morning")["text"])
        br.wd.status.return_value = {"enabled": True, "count": 0}
        self.assertTrue(br.tick(at(hour=6, minute=32))["queued"])


    def test_one_notice_per_slot_per_day(self):
        self.bot("on")
        br = self.make()
        first = br.tick(at(hour=6, minute=30))
        self.assertEqual(first["slot"], "morning")
        self.assertTrue(first["sent"])
        self.assertFalse(first["queued"])
        self.assertEqual(len(self.notices()), 1)
        text = self.notice_texts()[0]
        self.assertIn("아침 브리핑", text)
        self.assertIn("Jin #34", text)
        again = br.tick(at(hour=9, minute=0))
        self.assertEqual(again["slot"], "")
        self.assertEqual(len(self.notices()), 1)
        evening = br.tick(at(hour=18, minute=5))
        self.assertEqual(evening["slot"], "evening")
        self.assertEqual(len(self.notices()), 2)

    def test_slot_requests_expire_at_next_enabled_slot_or_midnight(self):
        br = self.make()
        br.send("morning", at(hour=6, minute=30))
        br.send("evening", at(hour=18, minute=5))
        body = {doc["id"].split(":")[-1]: doc for doc in
                (json.loads(path.read_text(encoding="utf-8")) for path in self.notices())}
        self.assertEqual(body["morning"]["until"], "2026-12-18T18:00:00+09:00")
        self.assertEqual(body["evening"]["until"], "2026-12-19T00:00:00+09:00")

    def test_stale_result_expires_briefing_without_promoting_or_repeating(self):
        self.bot("off")
        br = self.make()
        br.send("morning", at(hour=6, minute=30))
        request = self.notices()[0]
        done = request.parent / "done"
        done.mkdir()
        request.replace(done / request.name)
        request.with_suffix(".result.json").write_text('{"ok": false, "skipped": "stale"}', encoding="utf-8")
        self.bot("on")
        self.assertEqual(br.promote_queued(at(hour=18, minute=1)), 0)
        entry = br.sent_today(at(hour=18, minute=1))["morning"]
        self.assertEqual(entry["delivery"], "expired")
        self.assertFalse(entry["pending"])
        self.assertFalse(entry["queuedAt"])
        self.assertFalse(entry["sentAt"])
        self.assertFalse(br.state().get("lastSentAt"))
        self.assertEqual(br.due_slot(at(hour=18, minute=1)), "evening")

    def test_stale_result_before_until_can_retry_the_same_slot(self):
        self.bot("off")
        br = self.make()
        br.send("morning", at(hour=6, minute=30))
        request = self.notices()[0]
        request.unlink()
        request.with_suffix(".result.json").write_text('{"ok": false, "skipped": "stale"}', encoding="utf-8")
        self.bot("on")
        self.assertEqual(br.promote_queued(at(hour=6, minute=31)), 0)
        self.assertTrue(br.sent_today(at(hour=6, minute=31))["morning"]["pending"])
        retry = br.tick(at(hour=6, minute=32))
        self.assertTrue(retry["sent"])
        self.assertEqual(retry["slot"], "morning")
        self.assertEqual(br.sent_today(at(hour=6, minute=32))["morning"]["until"], "2026-12-18T18:00:00+09:00")

    def test_restart_does_not_send_again(self):
        self.bot("on")
        self.make().tick(at(hour=6, minute=30))
        self.assertEqual(len(self.notices()), 1)
        restarted = self.make()                          # 서버를 다시 켠 것과 같습니다(같은 data 폴더)
        res = restarted.tick(at(hour=7, minute=0))
        self.assertEqual(res["slot"], "")
        self.assertEqual(len(self.notices()), 1)
        state = json.loads((self.data / "briefing-state.json").read_text(encoding="utf-8"))
        self.assertIn("2026-12-18", state["sent"])
        self.assertTrue(state["sent"]["2026-12-18"]["morning"]["sentAt"])

    def test_bot_off_records_queued_not_sent(self):
        """카톡봇이 꺼져 있으면 요청만 넣고 '보냄' 으로 적지 않습니다."""
        self.bot("off")
        br = self.make()
        res = br.tick(at(hour=6, minute=30))
        self.assertEqual(res["slot"], "morning")
        self.assertFalse(res["sent"])
        self.assertTrue(res["queued"])
        self.assertEqual(len(self.notices()), 1)          # 요청 파일은 들어갔습니다
        state = json.loads((self.data / "briefing-state.json").read_text(encoding="utf-8"))
        entry = state["sent"]["2026-12-18"]["morning"]
        self.assertEqual(entry["sentAt"], "")
        self.assertTrue(entry["queuedAt"])
        self.assertEqual(entry["delivery"], "queued")
        self.assertEqual(state.get("lastSentAt", ""), "")
        st = br.status(at(hour=6, minute=40))
        self.assertEqual(st["sentToday"]["morning"], "")
        self.assertTrue(st["queuedToday"]["morning"])
        self.assertIn("카톡봇 꺼짐", br.detail_text(at(hour=6, minute=40)))
        self.assertEqual(br.tick(at(hour=9, minute=0))["slot"], "")   # 한 번만
        self.assertEqual(len(self.notices()), 1)

    def test_missed_day_sends_only_the_latest_slot(self):
        br = self.make()
        res = br.tick(at(hour=21, minute=0))             # 하루 종일 PC 가 꺼져 있었다면
        self.assertEqual(res["slot"], "evening")         # 아침 · 저녁을 두 장 보내지 않습니다
        self.assertEqual(len(self.notices()), 1)

    def test_missing_kakao_folder_stays_pending_then_retries(self):
        br = db.Briefing(self.data, live=lambda: self.live, rooms=self.store,
                         notify_dirs=[self.tmp / "없음"], clock=lambda: self.now.timestamp(),
                         schedule=lambda: SCHEDULE)
        res = br.tick(at(hour=6, minute=30))
        self.assertTrue(res["pending"])
        self.assertFalse(res["sent"])
        self.assertEqual(self.notices(), [])
        entry = br.sent_today(at(hour=6, minute=30))["morning"]
        self.assertIs(entry["pending"], True)
        self.assertEqual(br.due_slot(self.now.replace(second=30)), "")   # 30초 뒤에는 아직
        retry = br.due_slot(self.now.replace(minute=31, second=1))       # 60초가 지나야 다시
        self.assertEqual(retry, "morning")

    def test_kakao_off_keeps_preview_only(self):
        br = self.make()
        br.update_settings(send_kakao=False)
        res = br.tick(at(hour=6, minute=30))
        self.assertEqual(res["skipped"], "kakao_off")
        self.assertEqual(self.notices(), [])
        latest = br.status(at(hour=6, minute=40))["latest"]["morning"]
        self.assertIn("아침 브리핑", latest["text"])
        self.assertEqual(br.tick(at(hour=7, minute=0))["slot"], "")   # 같은 슬롯을 다시 만들지 않습니다


class ManualTest(Base):
    def test_build_only_does_not_send(self):
        br = self.make()
        doc = br.build_now("auto")
        self.assertEqual(doc["slot"], "morning")
        self.assertIn("아침 브리핑", doc["title"])
        self.assertEqual(self.notices(), [])
        self.assertIsNotNone(br.status()["latest"]["morning"])

    def test_send_now_marks_the_slot_and_blocks_the_scheduled_one(self):
        self.bot("on")
        br = self.make()
        doc = br.build_now("evening", send=True)
        self.assertTrue(doc["send"]["ok"])
        self.assertTrue(doc["send"]["sentAt"])
        self.assertEqual(doc["send"]["delivery"], "sent")
        self.assertEqual(len(self.notices()), 1)
        res = br.tick(at(hour=18, minute=5))
        self.assertEqual(res["slot"], "")
        self.assertEqual(len(self.notices()), 1)

    def test_bad_slot_is_rejected(self):
        br = self.make()
        with self.assertRaises(db.BriefingError):
            br.build_now("noon")

    def test_auto_slot_treats_evening_at_midnight_as_evening(self):
        """eveningAt="00:00"(0분)을 `or 0` 으로 뭉개지 않고 저녁 슬롯으로 판별합니다."""
        br = self.make()
        br.update_settings(evening_at="00:00")
        self.assertEqual(br.times()[0]["evening"], "00:00")
        self.assertEqual(br.due_slot(at(hour=0, minute=1)), "evening")
        doc = br.build_now("auto", now=at(hour=6, minute=30))
        self.assertEqual(doc["slot"], "evening")
        self.assertIn("저녁 브리핑", doc["title"])

    def test_queued_briefing_is_promoted_when_bot_processes_the_request(self):
        """카톡봇이 꺼져 queued 로 남은 브리핑 — 봇이 켜져 요청 파일을 처리하면 보냄으로 바뀝니다."""
        self.bot("off")
        br = self.make()
        res = br.tick(at(hour=6, minute=30))
        self.assertTrue(res["queued"])
        files = self.notices()
        self.assertEqual(len(files), 1)
        # 봇이 켜졌어도 요청 파일이 요청 폴더에 남아 있으면 queued 그대로입니다
        self.bot("on")
        br.tick(at(hour=6, minute=31))
        st = br.status(at(hour=6, minute=31))
        self.assertEqual(st["sentToday"]["morning"], "")
        self.assertTrue(st["queuedToday"]["morning"])
        # 봇이 요청을 처리해 파일이 요청 폴더에서 사라지면(미처리 파일 없음) 보냄으로 승격합니다
        done = self.kakao / "data" / "requests" / "done"
        done.mkdir(exist_ok=True)
        files[0].replace(done / (files[0].name + ".inflight"))
        br.tick(at(hour=6, minute=35))
        st = br.status(at(hour=6, minute=35))
        self.assertTrue(st["sentToday"]["morning"])
        self.assertEqual(st["queuedToday"]["morning"], "")
        state = json.loads((self.data / "briefing-state.json").read_text(encoding="utf-8"))
        entry = state["sent"]["2026-12-18"]["morning"]
        self.assertTrue(entry["sentAt"])
        self.assertEqual(entry["delivery"], "sent")
        self.assertTrue(state["lastSentAt"])
        self.assertIn("아침 06:17 보냄", br.detail_text(at(hour=6, minute=40)))
        # 같은 슬롯을 다시 보내거나 새 요청을 넣지 않습니다
        self.assertEqual(br.tick(at(hour=9, minute=0))["slot"], "")
        self.assertEqual(self.notices(), [])


class ServerApiTest(unittest.TestCase):
    """/api/health · /api/briefing — 저장소 사본의 server.py 를 --no-worker 로 띄워 확인합니다."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = test_api.make_copy(Path(cls._tmp.name))
        # 임시 서버에서 실제 GitHub 수집을 막고 사본의 LIVE로 브리핑합니다.
        (cls.base / "scripts" / "collect_live_sources.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
        (cls.base / "data" / "briefing.json").write_text('{"note": "FAKE-BRIEFING"}', encoding="utf-8")
        (cls.base / "data" / "briefing-state.json").write_text('{"note": "FAKE-BRIEFING-STATE"}',
                                                               encoding="utf-8")
        cls.srv = test_api.ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls._tmp.cleanup()

    def test_health_has_briefing_block(self):
        status, doc = self.srv.json("/api/health")
        self.assertEqual(status, 200)
        self.assertIn("briefing", doc)
        self.assertIs(doc["briefing"]["enabled"], True)
        self.assertIs(doc["briefing"]["sendKakao"], True)
        self.assertEqual(doc["briefing"]["times"]["morning"], "06:17")
        self.assertEqual(doc["briefing"]["times"]["evening"], "18:00")

    def test_get_status(self):
        status, doc = self.srv.json("/api/briefing")
        self.assertEqual(status, 200)
        b = doc["briefing"]
        self.assertIn("summary", b)
        self.assertIn("latest", b)
        self.assertIn("sentToday", b)

    def test_build_preview_then_status_shows_it(self):
        status, doc = self.srv.json("/api/briefing", "POST", {"build": True, "slot": "morning"})
        self.assertEqual(status, 200)
        built = doc["built"]
        self.assertIn("아침 브리핑", built["text"])
        self.assertIn("Jin #3", built["text"])                 # 커밋된 LIVE 의 열린 PR
        self.assertNotIn("send", built)                        # 미리보기는 카톡을 보내지 않습니다
        self.assertIn("morning", doc["briefing"]["latest"])
        self.assertIn("elapsedMs", doc["briefing"]["lastSyncBefore"])

    def test_sync_settings(self):
        path = "/api/briefing"
        values = {"syncBefore": False, "syncBeforeMin": 45, "syncTimeoutSec": 15}
        defaults = {"syncBefore": True, "syncBeforeMin": 60, "syncTimeoutSec": 120}
        self.addCleanup(self.srv.json, path, "POST", defaults)
        for expected, args in [(defaults, ()), (values, ("POST", values)), (values, ())]:
            status, doc = self.srv.json(path, *args)
            self.assertEqual(status, 200)
            self.assertEqual({k: doc["briefing"][k] for k in expected}, expected)
        for bad in ({"syncBefore": 1}, {"syncBeforeMin": 0}, {"syncTimeoutSec": -1}):
            self.assertEqual(self.srv.json(path, "POST", bad)[0], 400)

    def test_build_and_send_without_kakao_folder(self):
        status, doc = self.srv.json("/api/briefing", "POST",
                                    {"build": True, "slot": "evening", "send": True})
        self.assertEqual(status, 200)
        send = doc["built"]["send"]
        self.assertFalse(send["ok"])                           # 이 사본에는 카톡봇 폴더가 없습니다
        self.assertTrue(send["pending"] or send["why"])

    def test_save_settings_and_reject_bad_values(self):
        status, doc = self.srv.json("/api/briefing", "POST", {"morningAt": "08:30", "sendKakao": False})
        self.assertEqual(status, 200)
        self.assertEqual(doc["briefing"]["times"]["morning"], "08:30")
        self.assertIs(doc["briefing"]["sendKakao"], False)
        status, doc = self.srv.json("/api/briefing", "POST", {"morningAt": "25:99"})
        self.assertEqual(status, 400)
        self.assertEqual(doc["error"], "bad_morningAt")
        self.assertEqual(doc["briefing"]["times"]["morning"], "08:30")   # 틀린 값은 저장하지 않습니다
        status, doc = self.srv.json("/api/briefing", "POST", {"morningAt": ""})
        self.assertEqual(status, 200)
        self.assertEqual(doc["briefing"]["times"]["morning"], "06:17")   # 다시 시간표를 따릅니다

    def test_settings_files_are_not_served(self):
        status, _ = self.srv.get("/data/briefing.json")
        self.assertEqual(status, 404)
        status, _ = self.srv.get("/data/briefing-state.json")
        self.assertEqual(status, 404)


def js_function(name):
    """app.js 의 `function name(...) { … }` 하나를 그대로 떼어 냅니다 (중괄호 짝으로 끝을 찾음)."""
    m = re.search(r"(?m)^  function %s\(" % re.escape(name), APP)
    if not m:
        raise AssertionError("app.js 에 함수가 없습니다: %s" % name)
    start = m.start()
    i = APP.index("{", m.end() - 1)
    depth = 0
    while i < len(APP):
        if APP[i] == "{":
            depth += 1
        elif APP[i] == "}":
            depth -= 1
            if depth == 0:
                return APP[start:i + 1]
        i += 1
    raise AssertionError("함수가 닫히지 않았습니다: %s" % name)


class LoopCardWiringTest(unittest.TestCase):
    """일별 루프 탭이 브리핑 카드를 그리고, 버튼이 실제 함수에 이어지는지 (문자열 확인)."""

    def test_card_is_rendered_on_today(self):
        self.assertIn("(isToday ? briefingCard() : '')", APP)

    def test_buttons_call_handlers(self):
        for act, fn in (("briefing-toggle", "bkBriefingToggle"),
                        ("briefing-make", "bkBriefingMake"),
                        ("briefing-send", "bkBriefingSend")):
            self.assertIn("data-act=\"%s\"" % act, APP)
            self.assertIn("case '%s': %s(); break;" % (act, fn), APP)

    def test_status_is_refreshed(self):
        self.assertIn("bkLoadBriefing()", APP)


@unittest.skipUnless(NODE, "node 가 없어 화면 함수를 실행하지 않습니다")
class UiTest(unittest.TestCase):
    """브리핑 카드 — 상태에 맞는 HTML 이 나오는지 (브라우저 없이 node 로 함수만)."""

    def render(self, health, state="server", view_only=False):
        lines = [
            "var BK = { state: %s, briefingBusy: false, health: %s };"
            % (json.dumps(state), json.dumps(health, ensure_ascii=False)),
            "function viewOnly() { return %s; }" % ("true" if view_only else "false"),
            "function el() { return null; }",
            "function esc(v) { return String(v == null ? '' : v).replace(/&/g, '&amp;')"
            ".replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\\\"/g, '&quot;'); }",
            "function icon() { return ''; }",
            js_function("briefingState"),
            js_function("briefingSlotWord"),
            js_function("briefingStatusText"),
            js_function("briefingBlock"),
            js_function("briefingCard"),
            "process.stdout.write(JSON.stringify({ html: briefingCard(),"
            " text: briefingStatusText(BK.health.briefing), none: briefingStatusText(null) }));",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.js"
            path.write_text("\n".join(lines), encoding="utf-8")
            done = subprocess.run([NODE, str(path)], capture_output=True, timeout=60)
        if done.returncode != 0:
            raise AssertionError(done.stderr.decode("utf-8", "replace"))
        return json.loads(done.stdout.decode("utf-8"))

    def test_card_with_latest_text(self):
        out = self.render({"briefing": {
            "enabled": True, "sendKakao": True, "times": {"morning": "06:17", "evening": "18:00"},
            "sentToday": {"morning": "2026-12-18T06:20:00+09:00", "evening": ""},
            "latest": {"morning": {"text": "Jin 아침 브리핑 · 12/18(금) 06:17\n열린 PR 1건 · 검사 통과 1\n· Jin #3"},
                       "evening": None}}})
        html = out["html"]
        self.assertIn('id="briefing-card"', html)
        self.assertIn('data-act="briefing-sync-toggle"', html)
        self.assertIn('60분보다 오래되면', html)
        self.assertIn('aria-checked="true"', html)
        self.assertIn("Jin #3", html)
        self.assertIn("오늘 카톡 보냄 06:20", html)
        self.assertIn("아직 만든 브리핑이 없습니다", html)      # 저녁은 아직
        self.assertIn('data-act="briefing-make"', html)
        self.assertIn("아침 06:17 보냄 · 저녁 18:00 대기", out["text"])

    def test_queued_and_step_off_are_labelled(self):
        out = self.render({"briefing": {
            "enabled": True, "sendKakao": True, "times": {"morning": "06:17", "evening": "18:00"},
            "sentToday": {}, "queuedToday": {"morning": "2026-12-18T06:20:00+09:00"},
            "stepOff": {"morning": False, "evening": True},
            "latest": {"morning": None, "evening": None}}})
        html = out["html"]
        self.assertIn("카톡봇 꺼짐 — 켜지면 감", html)       # 카톡봇이 꺼져 있어 아직 안 간 브리핑
        self.assertIn("단계 꺼짐 — 자동 발송 안 함", html)     # 시간표에서 4단계를 끈 경우
        self.assertIn('class="bf-tag queued"', html)
        self.assertIn('class="bf-tag off"', html)
        self.assertIn("아침 06:17 카톡봇 꺼짐", out["text"])
        self.assertIn("저녁 18:00 단계 꺼짐", out["text"])

    def test_phone_view_shows_queued_and_step_off_tags(self):
        """휴대폰 보기(보기 전용)에서도 왜 아직 안 갔는지(카톡봇 꺼짐 · 단계 꺼짐) 태그가 보입니다."""
        out = self.render({"briefing": {
            "enabled": True, "sendKakao": True, "times": {"morning": "06:17", "evening": "18:00"},
            "sentToday": {}, "queuedToday": {"morning": "2026-12-18T06:20:00+09:00"},
            "stepOff": {"morning": False, "evening": True},
            "latest": {"morning": None, "evening": None}}}, view_only=True)
        html = out["html"]
        self.assertIn("카톡봇 꺼짐 — 켜지면 감", html)
        self.assertIn("단계 꺼짐 — 자동 발송 안 함", html)
        self.assertIn('class="bf-tag queued"', html)
        self.assertIn('class="bf-tag off"', html)
        self.assertIn("아침 06:17 카톡봇 꺼짐", out["text"])
        self.assertIn("저녁 18:00 단계 꺼짐", out["text"])
        self.assertNotIn("<button", html)                # 휴대폰 보기에는 바꾸는 버튼이 없습니다

    def test_off_and_static_cards(self):
        out = self.render({"briefing": {"enabled": False, "sendKakao": True, "times": {},
                                        "sentToday": {}, "latest": {}}})
        self.assertIn('aria-checked="false"', out["html"])
        self.assertEqual(out["text"], "꺼짐")
        out = self.render({"briefing": None}, state="static")
        self.assertIn("server.py 를 켜면", out["html"])
        self.assertEqual(out["none"], "서버를 켜면 쓸 수 있어요")

    def test_preview_only_disables_kakao_button(self):
        out = self.render({"briefing": {"enabled": True, "sendKakao": False,
                                        "times": {"morning": "06:17", "evening": "18:00"},
                                        "sentToday": {}, "latest": {}}})
        self.assertIn("카톡은 미리보기만", out["text"])
        self.assertRegex(out["html"], r'data-act="briefing-send" disabled')

    def test_phone_view_reads_the_briefing_without_buttons(self):
        """휴대폰 보기에서는 최근 브리핑 · 오늘 발송 상태만 보이고, 바꾸는 버튼은 없습니다."""
        out = self.render({"briefing": {
            "enabled": True, "sendKakao": True, "times": {"morning": "06:17", "evening": "18:00"},
            "sentToday": {"morning": "2026-12-18T06:20:00+09:00", "evening": ""},
            "latest": {"morning": {"text": "Jin 아침 브리핑 · 12/18(금) 06:17\n열린 PR 1건 · 검사 통과 1\n\n· Jin #3"},
                       "evening": None}}}, view_only=True)
        html = out["html"]
        self.assertIn('id="briefing-card"', html)
        self.assertIn("Jin #3", html)                       # 최근 아침 브리핑은 읽을 수 있습니다
        self.assertIn("오늘 카톡 보냄 06:20", html)             # 오늘 발송 상태도 보입니다
        self.assertIn("아직 만든 브리핑이 없습니다.", html)
        self.assertNotIn("아래 [지금 브리핑 만들기]", html)
        for act in ("briefing-make", "briefing-send", "briefing-toggle"):
            self.assertNotIn('data-act="%s"' % act, html)
        self.assertNotIn("aria-checked", html)                # 켜고 끄는 스위치도 없습니다
        self.assertNotIn("<button", html)
        self.assertIn("보기만", html)

    def test_phone_view_card_survives_a_missing_briefing_block(self):
        out = self.render({"briefing": None}, view_only=True)
        self.assertIn('id="briefing-card"', out["html"])
        self.assertNotIn('data-act="briefing-make"', out["html"])


if __name__ == "__main__":
    unittest.main()
