#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""카톡 알림 하루 장부와 하루 한도(r14 PR 2) 검사.

1) 보내기 한곳(kakaobot_notify.Notifier)에서 날짜 · 출처(watchdog · briefing · install · room) · 열쇠 ·
   보냄/보류를 `data/kakao-notice-ledger.local.json` 에 남기고 14일치만 보관합니다.
2) 하루 한도 dailyMax(기본 8)의 모수는 **브리핑을 뺀 알림**(watchdog · install · room)입니다.
   한도에 닿으면 그 알림은 보내지 않고 '보류'로 남기며(요청 파일 없음), 브리핑 2건은 한도와 상관없이 보냅니다.
3) 한도에 걸린 같은 열쇠를 60초 뒤 다시 불러도 보류를 중복 적재하지 않고 skipped: "daily_limit" 을 돌려줍니다.
   감시(watchdog)는 그때 차례를 되돌려 같은 열쇠로 다시 봅니다.
4) 보내지 못한 경우(no_dir · write · seen · stale)는 장부에 적지 않습니다.
5) 장부 파일이 깨져 있어도 빈 장부(기본 한도)로 시작해 서버가 멈추지 않습니다.
6) 브리핑 글에는 보류가 있을 때만 `오늘 보류한 알림 N건 — Jin 화면에서` 한 줄이 맨 앞에 붙고 TEXT_MAX(600)로 잘리지 않습니다.
7) /api/health 의 kakaoNotice, /api/kakao-notice GET/POST(dailyMax 저장, this_pc 403 local_only),
   장부 파일 정적 404, doctor '카톡 알림' 항목 warn.
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import daily_briefing as db        # noqa: E402
import doctor                       # noqa: E402
import install_candidates           # noqa: E402
import kakaobot_notify as kn        # noqa: E402
import rooms                        # noqa: E402
import server                       # noqa: E402
import test_api                     # noqa: E402
import watchdog                     # noqa: E402

KST = timezone(timedelta(hours=9))
ROOM = {"id": "r7", "title": "카톡 · 시험", "origin": kn.ORIGIN}
ANSWER = {"agent": "pickle1", "step": 1, "text": "답입니다"}


def ts(day=19, hour=12, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=KST).timestamp()


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jin-kakao-budget-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.bot = self.base / "mm-kakaobot"
        (self.bot / "data" / "requests").mkdir(parents=True)
        self.data = self.base / "jin-data"
        self.data.mkdir()
        self.logs = []
        self.now = ts()
        self.n = self.notifier()

    def notifier(self, now=None, dirs=None):
        return kn.Notifier(self.data, dirs=[self.bot] if dirs is None else dirs,
                           log=self.logs.append, now=now or (lambda: self.now))

    def requests(self):
        return sorted((self.bot / "data" / "requests").glob("*.json"))

    def ledger(self):
        return kn.load_ledger(self.data)

    def day_rows(self, day="2026-12-19"):
        return self.ledger()["days"].get(day) or []


class LedgerTest(Base):
    def test_by_kind_and_today_counts(self):
        self.assertTrue(self.n.send_notice("감시 1", "watchdog:a:1", kind="watchdog")["ok"])
        self.assertTrue(self.n.send_notice("감시 2", "watchdog:a:2")["ok"])        # 접두사로 watchdog
        self.assertTrue(self.n.send_notice("설치", "install:2026-12-19:abc", kind="install")["ok"])
        self.assertTrue(self.n.send_notice("브리핑", "briefing:2026-12-19:morning", kind="briefing")["ok"])
        self.assertTrue(self.n.send(ROOM, ANSWER)["ok"])
        info = kn.summary(self.data, day="2026-12-19")
        self.assertEqual(info["byKind"], {"watchdog": 2, "install": 1, "briefing": 1, "room": 1})
        self.assertEqual(info["today"], 4)             # 브리핑은 한도 모수에서 빠집니다
        self.assertEqual(info["held"], 0)
        self.assertEqual(info["dailyMax"], kn.DAILY_MAX_DEFAULT)

    def test_kind_from_key_prefix_without_argument(self):
        self.n.send_notice("설치", "install:2026-12-19:x")
        self.n.send_notice("브리핑", "briefing:2026-12-19:evening")
        kinds = sorted(r["kind"] for r in self.day_rows())
        self.assertEqual(kinds, ["briefing", "install"])

    def test_date_rollover(self):
        self.n.send_notice("첫날 1", "watchdog:d1:1")
        self.n.send_notice("첫날 2", "watchdog:d1:2")
        self.assertEqual(kn.summary(self.data, day="2026-12-19")["today"], 2)
        self.now = ts(20, 9)
        info = kn.summary(self.data, now=self.now)
        self.assertEqual((info["today"], info["byKind"], info["held"]), (0, {}, 0))
        self.n.send_notice("둘째 날", "watchdog:d2:1")
        self.assertEqual(kn.summary(self.data, day="2026-12-20")["today"], 1)
        self.assertEqual(kn.summary(self.data, day="2026-12-19")["today"], 2)   # 지난 날 기록은 그대로

    def test_failed_sends_are_not_recorded(self):
        # 카톡봇 폴더 없음
        missing = kn.Notifier(self.data, dirs=[self.base / "없음"], log=self.logs.append,
                              now=lambda: self.now)
        self.assertEqual(missing.send_notice("글", "watchdog:no:1"), {"ok": False, "why": "no_dir"})
        self.assertEqual(missing.send(ROOM, ANSWER), {"ok": False, "why": "no_dir"})
        self.assertEqual(kn.load_ledger(self.data)["days"], {})
        # 쓰기 실패
        broken = self.base / "없는폴더" / "data" / "requests"
        with mock.patch.object(kn, "requests_dir", lambda dirs=None: broken):
            self.assertEqual(self.n.send_notice("글", "watchdog:w:1"), {"ok": False, "why": "write"})
        self.assertEqual(kn.load_ledger(self.data)["days"], {})
        # 같은 열쇠 다시(seen) — 한 줄만
        self.assertTrue(self.n.send_notice("한 번", "watchdog:s:1")["ok"])
        self.assertEqual(self.n.send_notice("한 번", "watchdog:s:1"), {"ok": True, "skipped": "seen"})
        self.assertTrue(self.n.send(ROOM, ANSWER)["ok"])
        self.assertEqual(self.n.send(ROOM, ANSWER).get("skipped"), "seen")
        rows = self.day_rows()
        self.assertEqual(sorted((r["kind"], r["key"], r["status"]) for r in rows),
                         [("room", kn.answer_key(ROOM, ANSWER), "sent"),
                          ("watchdog", "watchdog:s:1", "sent")])
        # 만료(stale) 결과 — 장부는 그대로(보낸 한 줄)
        room2 = dict(ROOM, id="r8")
        until = (datetime.fromtimestamp(self.now, KST) + timedelta(minutes=60)).isoformat(timespec="seconds")
        first = self.n.send(room2, ANSWER, until=until)
        path = Path(first["file"])
        path.unlink()
        path.with_suffix(".result.json").write_text('{"ok": false, "skipped": "stale"}', encoding="utf-8")
        before = [r for r in self.day_rows() if r["key"] == kn.answer_key(room2, ANSWER)]
        self.assertEqual(len(before), 1)
        again = self.n.send(room2, ANSWER)
        self.assertEqual(again["skipped"], "stale")
        after = [r for r in self.day_rows() if r["key"] == kn.answer_key(room2, ANSWER)]
        self.assertEqual(len(after), 1)
        self.assertEqual(after[0]["status"], "sent")

    def test_broken_ledger_starts_empty_and_recovers(self):
        path = kn.ledger_path(self.data)
        path.write_text("{깨진 장부", encoding="utf-8")
        self.assertEqual(kn.summary(self.data, day="2026-12-19"),
                         {"today": 0, "byKind": {}, "held": 0, "dailyMax": kn.DAILY_MAX_DEFAULT})
        self.assertTrue(self.n.send_notice("글", "watchdog:b:1")["ok"])
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["schema"], kn.LEDGER_SCHEMA)
        self.assertEqual(len(saved["days"]["2026-12-19"]), 1)
        path.write_text("[]", encoding="utf-8")
        self.assertEqual(kn.set_daily_max(self.data, 5, now=self.now)["dailyMax"], 5)

    def test_keeps_only_14_days(self):
        days = {}
        for n in range(1, 20):                     # 12월 1일 ~ 19일 (19일치)
            day = "2026-12-%02d" % n
            days[day] = [{"at": day + "T09:00:00+09:00", "kind": "watchdog",
                          "key": "watchdog:old:%d" % n, "status": "sent"}]
        kn._save_ledger(self.data, {"schema": kn.LEDGER_SCHEMA, "dailyMax": 8, "days": days})
        kn.set_daily_max(self.data, 9, now=ts(19, 12))
        kept = sorted(kn.load_ledger(self.data)["days"])
        self.assertEqual(len(kept), 14)
        self.assertEqual(kept[0], "2026-12-06")
        self.assertEqual(kept[-1], "2026-12-19")

    def test_daily_max_validation(self):
        for bad in ("8", 0, 31, True, None, 8.0):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    kn.set_daily_max(self.data, bad, now=self.now)
        self.assertEqual(kn.set_daily_max(self.data, 1, now=self.now)["dailyMax"], 1)
        self.assertEqual(kn.set_daily_max(self.data, 30, now=self.now)["dailyMax"], 30)

    def test_surrogate_rows_are_dropped_without_crash(self):
        doc = {"schema": kn.LEDGER_SCHEMA, "dailyMax": 8, "days": {"2026-12-19": [
            {"at": "2026-12-19T09:00:00+09:00", "kind": "watchdog", "key": "bad\ud800", "status": "held"},
            {"at": "2026-12-19T09:00:00+09:00", "kind": "watchdog", "key": "watchdog:ok:1", "status": "sent"},
        ]}}
        kn.ledger_path(self.data).write_text(json.dumps(doc, ensure_ascii=True), encoding="utf-8")
        info = kn.summary(self.data, day="2026-12-19")
        self.assertEqual((info["today"], info["held"]), (1, 0))
        self.assertTrue(self.n.send_notice("다음", "watchdog:ok:2")["ok"])
        saved = json.loads(kn.ledger_path(self.data).read_text(encoding="utf-8"))
        self.assertEqual(len(saved["days"]["2026-12-19"]), 2)


class DailyLimitTest(Base):
    def full(self, max_n=2):
        kn.set_daily_max(self.data, max_n, now=self.now)
        for i in range(max_n):
            self.assertTrue(self.n.send_notice("감시 %d" % i, "watchdog:seed:%d" % i, kind="watchdog")["ok"])
        self.assertEqual(len(self.requests()), max_n)

    def test_non_briefing_held_at_limit_briefing_still_sent(self):
        self.full(2)
        held = self.n.send_notice("설치", "install:2026-12-19:x", kind="install")
        self.assertEqual(held, {"ok": False, "why": "daily_limit", "held": True})
        self.assertEqual(len(self.requests()), 2)                 # 요청 파일이 생기지 않습니다
        room_held = self.n.send(ROOM, ANSWER)
        self.assertEqual(room_held, {"ok": False, "why": "daily_limit", "held": True})
        self.assertEqual(len(self.requests()), 2)
        brief = self.n.send_notice("브리핑", "briefing:2026-12-19:morning", kind="briefing")
        self.assertTrue(brief["ok"], brief)                       # 브리핑은 한도와 상관없이 나갑니다
        self.assertEqual(len(self.requests()), 3)
        info = kn.summary(self.data, day="2026-12-19")
        self.assertEqual(info["today"], 2)
        self.assertEqual(info["byKind"], {"watchdog": 2, "briefing": 1})
        self.assertEqual(info["held"], 2)
        held_kinds = sorted(r["kind"] for r in self.day_rows() if r["status"] == "held")
        self.assertEqual(held_kinds, ["install", "room"])

    def test_same_key_held_twice_is_not_recorded_twice(self):
        self.full(1)
        first = self.n.send_notice("감시 새 문제", "watchdog:x:1")
        self.assertEqual(first, {"ok": False, "why": "daily_limit", "held": True})
        second = self.n.send_notice("감시 새 문제", "watchdog:x:1")
        self.assertEqual(second, {"ok": False, "why": "daily_limit", "skipped": "daily_limit"})
        self.assertEqual(kn.summary(self.data, day="2026-12-19")["held"], 1)
        # 이미 오늘 보낸 열쇠는 보류로 다시 적지 않습니다(발송 기록이 지워진 뒤에도)
        (self.data / "rooms-kakao-notify.json").write_text("{}", encoding="utf-8")
        again = self.n.send_notice("감시 0", "watchdog:seed:0")
        self.assertEqual(again, {"ok": False, "why": "daily_limit", "skipped": "daily_limit"})
        self.assertEqual(kn.summary(self.data, day="2026-12-19")["held"], 1)
        self.assertEqual(len(self.requests()), 1)

    def test_next_day_resets_limit(self):
        self.full(1)
        self.assertEqual(self.n.send_notice("오늘은 보류", "watchdog:x:1")["held"], True)
        self.now = ts(20, 9)
        done = self.n.send_notice("내일은 감", "watchdog:x:1")
        self.assertTrue(done["ok"], done)
        info_today = kn.summary(self.data, now=self.now)
        self.assertEqual((info_today["today"], info_today["held"]), (1, 0))
        info_yday = kn.summary(self.data, day="2026-12-19")
        self.assertEqual((info_yday["today"], info_yday["held"]), (1, 1))

    def test_raising_limit_later_sends_held_key_and_upgrades_row(self):
        self.full(1)
        self.assertEqual(self.n.send_notice("기다리던 감시", "watchdog:x:1")["held"], True)
        kn.set_daily_max(self.data, 5, now=self.now)
        done = self.n.send_notice("기다리던 감시", "watchdog:x:1")
        self.assertTrue(done["ok"], done)
        info = kn.summary(self.data, day="2026-12-19")
        self.assertEqual((info["today"], info["held"]), (2, 0))
        self.assertEqual(info["byKind"], {"watchdog": 2})

    def test_two_concurrent_notices_do_not_both_pass(self):
        kn.set_daily_max(self.data, 1, now=time.time())
        results = []
        barrier = threading.Barrier(2)

        def fire(key):
            notifier = kn.Notifier(self.data, dirs=[self.bot], log=self.logs.append, now=time.time)
            barrier.wait()
            results.append(notifier.send_notice("동시 알림", key, kind="watchdog"))

        threads = [threading.Thread(target=fire, args=("watchdog:c:1",)),
                   threading.Thread(target=fire, args=("watchdog:c:2",))]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        sent = [r for r in results if r.get("ok")]
        held = [r for r in results if r.get("held")]
        self.assertEqual((len(sent), len(held)), (1, 1), results)
        self.assertEqual(len(self.requests()), 1)
        info = kn.summary(self.data, now=time.time())
        self.assertEqual((info["today"], info["held"]), (1, 1))

    def test_many_held_rows_do_not_evict_sent_rows(self):
        self.full(1)
        for i in range(520):
            res = self.n.send_notice("보류", "watchdog:h:%d" % i)
            self.assertTrue(res.get("held"), res)
        info = kn.summary(self.data, day="2026-12-19")
        self.assertEqual((info["today"], info["held"]), (1, 520))
        again = self.n.send_notice("보류", "watchdog:h:0")
        self.assertEqual(again.get("skipped"), "daily_limit")     # 밀려나지 않아 같은 열쇠로 다시 안 적습니다
        self.assertEqual(len(self.requests()), 1)
        self.assertEqual(len(self.day_rows()), 521)

    def test_install_notify_reports_held(self):
        self.now = time.time()
        self.n = self.notifier()
        kn.set_daily_max(self.data, 1, now=self.now)
        self.assertTrue(self.n.send_notice("씨앗", "watchdog:seed:1")["ok"])
        doc = {"summary": "Jin 아침 설치 후보 0건 · 제외 0건"}
        before = len(self.requests())
        self.assertEqual(install_candidates.notify(doc, self.data, dirs=[self.bot]), "보류")
        self.assertEqual(len(self.requests()), before)
        held = [r for r in kn.load_ledger(self.data)["days"][datetime.now(KST).date().isoformat()]
                if r["status"] == "held"]
        self.assertEqual([(r["kind"], r["key"].split(":")[0]) for r in held], [("install", "install")])
        kn.set_daily_max(self.data, 5, now=self.now)
        self.assertEqual(install_candidates.notify(doc, self.data, dirs=[self.bot]), "큐 등록")
        self.assertEqual(len(self.requests()), before + 1)


class WatchdogBudgetTest(unittest.TestCase):
    def test_held_alert_retries_keep_one_ledger_row_and_no_request_file(self):
        tmp = tempfile.TemporaryDirectory(prefix="jin-kakao-wd-")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        data = base / "data"
        data.mkdir()
        kakao = base / "mm-kakaobot"
        (kakao / "data" / "requests").mkdir(parents=True)
        # 오늘(실제 시각) 한도를 1건으로 정하고 씨앗 한 건을 보내 한도를 채웁니다.
        kn.set_daily_max(data, 1, now=time.time())
        seed = kn.send_notice(data, "먼저 보낸 알림", "watchdog:seed:1", dirs=[kakao], kind="watchdog")
        self.assertTrue(seed["ok"], seed)
        store = rooms.RoomStore(data)
        room = store.create_room("시험 작업", "요청 글", [{"name": "검토", "agent": "claude"}], approval="each")
        now = ts(18, 12)
        # 방을 45분 전으로 옮겨 '멈춘 작업방'으로 만듭니다.
        path = data / "rooms.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        stamp = datetime.fromtimestamp(now - 45 * 60, KST).isoformat(timespec="seconds")
        for r in doc["rooms"]:
            if r.get("id") == room["id"]:
                r["createdAt"] = stamp
                r["messages"] = [{"at": stamp, "from": "관리자", "to": "claude", "text": "요청 글", "kind": "request"}]
                r["activity"] = [{"at": stamp, "text": "작업방을 만들었어요"}]
                for out in r.get("outputs") or []:
                    out["at"] = stamp
                for step in r.get("steps") or []:
                    step["startedAt"] = stamp
                    step["feedback"] = []
                    step.pop("doneAt", None)
                    step.pop("auto", None)
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        wd = watchdog.Watchdog(data, store, notify_dirs=[kakao], kakaobot=lambda: {"found": False})
        wd.update_settings(alert_streak=1, cooldown_min=180)

        def files():
            return sorted(p.name for p in (kakao / "data" / "requests").glob("*.json"))

        res = wd.tick(now)
        self.assertEqual(len(res["issues"]), 1)
        self.assertEqual(res["notified"], 0)
        self.assertGreaterEqual(res["pending"], 1)
        issue_key = res["issues"][0]["key"]
        self.assertTrue(wd.state()["alerts"][issue_key]["pending"])
        self.assertEqual(len(files()), 1)                       # 씨앗 파일 하나뿐 — 보류는 파일이 없습니다
        day = datetime.now(KST).date().isoformat()
        info = kn.summary(data, day=day)
        self.assertEqual((info["today"], info["held"]), (1, 1))
        self.assertEqual([r["kind"] for r in kn.load_ledger(data)["days"][day] if r["status"] == "held"],
                         ["watchdog"])
        # 60초 뒤 다시 점검해도 같은 열쇠 하나로만 남습니다(차례 되돌림 + 장부 중복 방지).
        res2 = wd.tick(now + 60)
        self.assertEqual(res2["notified"], 0)
        self.assertEqual(wd.state()["alerts"][issue_key]["count"], 0)
        info = kn.summary(data, day=day)
        self.assertEqual((info["today"], info["held"]), (1, 1))
        self.assertEqual(len(files()), 1)


class BriefingHeldLineTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jin-kakao-brief-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.data = self.base / "data"
        self.data.mkdir()
        self.kakao = self.base / "mm-kakaobot"
        (self.kakao / "data" / "requests").mkdir(parents=True)
        self.now = datetime(2026, 12, 19, 6, 30, tzinfo=KST)
        self.live = {"outputs": []}

    def write_held(self, count, day="2026-12-19"):
        rows = [{"at": day + "T05:00:00+09:00", "kind": "watchdog",
                 "key": "watchdog:held:%d" % i, "status": "held"} for i in range(count)]
        kn._save_ledger(self.data, {"schema": kn.LEDGER_SCHEMA, "dailyMax": 8, "days": {day: rows}})

    def make(self, now=None):
        fixed = (now or self.now).timestamp()
        return db.Briefing(self.data, live=lambda: self.live, notify_dirs=[self.kakao],
                           clock=lambda: fixed, schedule=lambda: {"morning": "06:17", "evening": "18:00"})

    def test_held_line_added_only_when_held(self):
        doc = self.make().build("morning", self.now)
        self.assertNotIn("오늘 보류한 알림", doc["text"])
        self.write_held(2)
        doc = self.make().build("morning", self.now)          # 독립 실행 — 장부 파일을 직접 읽습니다
        lines = doc["text"].split("\n")
        self.assertIn("오늘 보류한 알림 2건 — Jin 화면에서", lines)
        self.assertEqual(lines[1], "오늘 보류한 알림 2건 — Jin 화면에서")
        self.assertNotIn("```", doc["text"])

    def test_held_line_is_for_that_day_only(self):
        self.write_held(3, day="2026-12-18")
        doc = self.make().build("morning", self.now)
        self.assertNotIn("오늘 보류한 알림", doc["text"])

    def test_held_line_survives_text_max_truncation(self):
        repos = [("repo%02d" % i, {"open": 1, "pass": 0, "fail": 1, "pending": 0}) for i in range(40)]
        prs = {"noData": False, "open": 40, "draft": 0, "pass": 0, "fail": 40, "pending": 0,
               "mergedToday": 0, "repos": repos, "items": ["Jin #%d" % i for i in range(60)]}
        rooms = {"waiting": 0, "review": 0, "stale": 0, "total": 0}
        wd = {"enabled": True, "count": 0, "summary": ""}
        long_text = db.briefing_text("morning", self.now, prs, rooms, wd, "06:17", held=0)
        self.assertEqual(len(long_text), db.TEXT_MAX)          # 원래는 600자에서 잘립니다
        text = db.briefing_text("morning", self.now, prs, rooms, wd, "06:17", held=3)
        self.assertLessEqual(len(text), db.TEXT_MAX)
        self.assertIn("오늘 보류한 알림 3건 — Jin 화면에서", text.split("\n"))

    def test_briefing_send_does_not_add_extra_kakao_notice(self):
        patcher = mock.patch.object(db.kakaobot_notify, "bot_state", lambda *a, **k: "off")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.write_held(1)
        br = self.make()
        res = br.send("morning", self.now)
        self.assertTrue(res["ok"], res)
        texts = [json.loads(p.read_text(encoding="utf-8"))["args"]["text"]
                 for p in (self.kakao / "data" / "requests").glob("pickle1-notice-*.json")]
        self.assertEqual(len(texts), 1)                        # 브리핑 한 장만 — 보류 알림을 따로 보내지 않습니다
        self.assertIn("오늘 보류한 알림 1건 — Jin 화면에서", texts[0])
        kinds = [r["kind"] for r in kn.load_ledger(self.data)["days"]["2026-12-19"] if r["status"] == "sent"]
        self.assertEqual(kinds, ["briefing"])


class QuietDigestBudgetTest(unittest.TestCase):
    class Fake:
        def __init__(self, status):
            self.st = status

        def status(self):
            return self.st

    def test_quiet_digest_keeps_one_key_across_hours_while_held(self):
        tmp = tempfile.TemporaryDirectory(prefix="jin-kakao-quiet-")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        data = base / "data"
        data.mkdir()
        kakao = base / "mm-kakaobot"
        (kakao / "data" / "requests").mkdir(parents=True)
        store = rooms.RoomStore(data)

        def at(day, hour, minute=0):
            return datetime(2026, 12, day, hour, minute, tzinfo=KST).timestamp()

        kn.set_daily_max(data, 1, now=time.time())
        seed = kn.send_notice(data, "씨앗", "watchdog:seed:1", dirs=[kakao], kind="watchdog")
        self.assertTrue(seed["ok"], seed)
        wd = watchdog.Watchdog(data, store, notify_dirs=[kakao], kakaobot=lambda: {"found": False})
        wd.drive = self.Fake({"enabled": True, "ready": False, "folderError": "폴더 없음"})
        wd.telegram = self.Fake({"configured": True, "lastError": "중계 오류"})
        wd.update_settings(alert_streak=1, cooldown_min=180)
        res = wd.tick(at(18, 23, 30))
        self.assertEqual(res["held"], 2)
        # 아침 — 하루 한도가 이미 찼으니 요약이 보류로 남고, 열쇠를 기억합니다
        res = wd.tick(at(19, 7, 1))
        self.assertFalse(res["digest"])
        key = wd.state().get("quietDigestKey")
        self.assertTrue(key)
        day = datetime.now(KST).date().isoformat()
        self.assertEqual(kn.summary(data, day=day)["held"], 1)
        # 다음 시간에 다시 점검해도 같은 열쇠 — 보류 줄이 늘지 않습니다
        res = wd.tick(at(19, 8, 5))
        self.assertEqual(wd.state().get("quietDigestKey"), key)
        self.assertEqual(kn.summary(data, day=day)["held"], 1)
        files_before = sorted((kakao / "data" / "requests").glob("*.json"))
        # 한도를 올리자 같은 열쇠로 요약이 나가고 보류가 보냄으로 바뀝니다
        kn.set_daily_max(data, 5, now=time.time())
        res = wd.tick(at(19, 8, 10))
        self.assertTrue(res["digest"])
        self.assertEqual(res["notified"], 1)
        self.assertIsNone(wd.state().get("quietDigestKey"))
        info = kn.summary(data, day=day)
        self.assertEqual(info["held"], 0)
        self.assertEqual(info["byKind"].get("watchdog"), 2)     # 씨앗 + 밤사이 요약
        self.assertEqual(len(sorted((kakao / "data" / "requests").glob("*.json"))), len(files_before) + 1)


class DoctorKakaoNoticeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jin-kakao-doc-")
        self.addCleanup(self._tmp.cleanup)
        self.data = Path(self._tmp.name) / "data"
        self.data.mkdir()
        patcher = mock.patch.object(doctor, "DATA", self.data)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_ok_warn_and_hint(self):
        ok = doctor.check_kakao_notice({"kakaoNotice": {
            "today": 3, "byKind": {"watchdog": 2, "briefing": 1}, "held": 0, "dailyMax": 8}})
        self.assertEqual((ok["id"], ok["label"], ok["status"]), ("kakaoNotice", "카톡 알림", "ok"))
        self.assertIn("한도 3 / 8건", ok["detail"])
        self.assertIn("브리핑 1", ok["detail"])
        reached = doctor.check_kakao_notice({"kakaoNotice": {
            "today": 8, "byKind": {"watchdog": 8}, "held": 0, "dailyMax": 8}})
        self.assertEqual(reached["status"], "warn")
        self.assertTrue(reached["hint"])
        held = doctor.check_kakao_notice({"kakaoNotice": {
            "today": 8, "byKind": {"watchdog": 8, "install": 0}, "held": 2, "dailyMax": 8}})
        self.assertEqual(held["status"], "warn")
        self.assertIn("보류 2건", held["detail"])
        self.assertIn("한도", held["hint"])

    def test_reads_ledger_file_when_server_is_off(self):
        day = datetime.now(KST).date().isoformat()
        kn._save_ledger(self.data, {"schema": kn.LEDGER_SCHEMA, "dailyMax": 2, "days": {day: [
            {"at": day + "T09:00:00+09:00", "kind": "watchdog", "key": "watchdog:a:1", "status": "sent"},
            {"at": day + "T09:01:00+09:00", "kind": "watchdog", "key": "watchdog:a:2", "status": "sent"},
            {"at": day + "T09:02:00+09:00", "kind": "room", "key": "r7-1-abc", "status": "held"},
        ]}})
        row = doctor.check_kakao_notice(None)
        self.assertEqual(row["status"], "warn")
        self.assertIn("한도 2 / 2건", row["detail"])
        self.assertIn("보류 1건", row["detail"])
        self.assertNotIn(str(self.data), row["detail"])         # 경로는 싣지 않습니다

    def test_broken_ledger_file_does_not_break_doctor(self):
        (self.data / kn.LEDGER_NAME).write_text("{broken", encoding="utf-8")
        row = doctor.check_kakao_notice(None)
        self.assertEqual(row["status"], "ok")
        self.assertIn("한도 0 / 8건", row["detail"])


class LocalOnlyGuardTest(unittest.TestCase):
    def test_post_from_phone_is_refused_local_only(self):
        h = mock.Mock()
        h._this_pc = False
        h._err = mock.Mock(return_value=("err", 403, "local_only"))
        h._json = mock.Mock()
        out = server.Handler._api_kakao_notice(h, "POST")
        self.assertEqual(out, ("err", 403, "local_only"))
        h._err.assert_called_once()
        self.assertEqual(h._err.call_args.args[:2], (403, "local_only"))
        h._body.assert_not_called()
        h._json.assert_not_called()

    def test_get_is_read_only(self):
        h = mock.Mock()
        h._this_pc = False
        h._json = lambda doc: ("json", doc)
        out = server.Handler._api_kakao_notice(h, "GET")
        self.assertEqual(out[0], "json")
        self.assertIn("kakaoNotice", out[1])
        self.assertEqual(set(out[1]["kakaoNotice"]), {"today", "byKind", "held", "dailyMax"})


class ServerKakaoNoticeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="jin-kakao-srv-")
        cls.base = test_api.make_copy(Path(cls._tmp.name))
        cls.ledger = cls.base / "data" / kn.LEDGER_NAME
        cls.ledger.write_text('{"dailyMax": 8, "days": {}, "note": "FAKE-SECRET-LEDGER"}', encoding="utf-8")
        for extra in (kn.LEDGER_NAME + ".tmp", kn.LEDGER_LOCK_NAME, "." + kn.LEDGER_NAME + ".tmp"):
            (cls.base / "data" / extra).write_text("FAKE-SECRET-LEDGER", encoding="utf-8")
        cls.bot = cls.base / "_bot"
        (cls.bot / "data" / "requests").mkdir(parents=True)
        cls.srv = test_api.ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls._tmp.cleanup()

    def test_ledger_file_is_404_over_http(self):
        for path in ("/data/" + kn.LEDGER_NAME, "/DATA/" + kn.LEDGER_NAME.upper(),
                     "/data/" + kn.LEDGER_NAME + ".",
                     "/data/" + kn.LEDGER_NAME + ".tmp",
                     "/data/" + kn.LEDGER_LOCK_NAME,
                     "/data/." + kn.LEDGER_NAME + ".tmp"):
            status, raw = self.srv.get(path)
            body = raw.decode("utf-8", "replace")
            self.assertEqual(status, 404, "%s → %s" % (path, status))
            self.assertNotIn("FAKE-SECRET-LEDGER", body, path)

    def test_health_has_kakao_notice_block(self):
        status, doc = self.srv.json("/api/health")
        self.assertEqual(status, 200, doc)
        block = doc.get("kakaoNotice")
        self.assertIsInstance(block, dict)
        self.assertEqual(set(block), {"today", "byKind", "held", "dailyMax"})
        self.assertIsInstance(block["byKind"], dict)

    def test_settings_get_post_and_health_reflects(self):
        status, doc = self.srv.json("/api/kakao-notice")
        self.assertEqual(status, 200, doc)
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["kakaoNotice"]["dailyMax"], 8)
        status, doc = self.srv.json("/api/kakao-notice", "POST", {"dailyMax": 5})
        self.assertEqual(status, 200, doc)
        self.assertEqual(doc["kakaoNotice"]["dailyMax"], 5)
        status, health = self.srv.json("/api/health")
        self.assertEqual(health["kakaoNotice"]["dailyMax"], 5)
        for bad in (0, 31, "5", True, None, 5.5):
            with self.subTest(bad=bad):
                status, doc = self.srv.json("/api/kakao-notice", "POST", {"dailyMax": bad})
                self.assertEqual(status, 400, doc)
                self.assertEqual(doc.get("error"), "bad_daily_max")
        self.srv.json("/api/kakao-notice", "POST", {"dailyMax": 8})

    def test_health_counts_sent_and_held(self):
        if self.ledger.exists():
            self.ledger.unlink()
        status, doc = self.srv.json("/api/kakao-notice", "POST", {"dailyMax": 1})
        self.assertEqual(status, 200, doc)
        n = kn.Notifier(self.base / "data", dirs=[self.bot], now=time.time)
        self.assertTrue(n.send_notice("감시 1", "watchdog:h:1", kind="watchdog")["ok"])
        held = n.send_notice("방 답", "watchdog:h:2", kind="watchdog")
        self.assertTrue(held.get("held"), held)
        self.assertTrue(n.send_notice("브리핑", "briefing:%s:morning" % datetime.now(KST).date().isoformat(),
                                      kind="briefing")["ok"])
        status, health = self.srv.json("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["kakaoNotice"],
                         {"today": 1, "byKind": {"watchdog": 1, "briefing": 1}, "held": 1, "dailyMax": 1})
        # 장부가 깨져도 서버는 그대로 응답합니다
        self.ledger.write_text("{broken", encoding="utf-8")
        status, health = self.srv.json("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["kakaoNotice"]["dailyMax"], kn.DAILY_MAX_DEFAULT)
        self.srv.json("/api/kakao-notice", "POST", {"dailyMax": 8})


if __name__ == "__main__":
    unittest.main()
