#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin 자동 감시(scripts/watchdog.py) 검사 — 계획 2차.

1) 설정 기본값은 켜짐 · 30분 · 쿨다운 60분 · 60초마다, 값이 틀리면 WatchdogError.
2) 일시 정지가 아닌 작업방이 기준 시간 넘게 그대로면 잡고, 방금 움직인 방 · 일시 정지 · 중단 · 완료는 뺍니다.
3) 기준 시간을 바꾸면 그 값으로 셉니다.
4) 켜 둔 연결(피클 드라이브 · 휴대폰 공기계 · 텔레그램 · 카톡봇)의 오류만 잡고, 꺼 둔 기능은 오탐하지 않습니다.
5) 같은 문제는 쿨다운 안에서 다시 알리지 않고, 쿨다운이 지나면 한 번 더 알립니다.
   문제가 풀려도 기록을 쿨다운 동안 남겨 두어 **잠깐 풀렸다 다시 생기는 문제(flapping)** 로 되풀이되지 않습니다.
6) **한 시간 알림 상한**(기본 3건)을 넘으면 버리지 않고 다음 시간으로 미루고, **밤 쉬는 시간**(기본 23:00~07:00)에는
   모아 두었다가 끝나면 한 장으로 요약해 한 번만 보냅니다.
7) 카톡봇 폴더가 없으면 pending 으로 두었다가 다시 넣고, 카톡봇이 꺼져 있어 요청만 넣은 알림은 queued 로 구분합니다.
8) 알림 · 상태에 방 제목 · 전화번호 · 동·호수 · 경로가 실리지 않습니다(단계 이름에 섞여 들어와도 가립니다).
9) 카톡 알림은 기존 요청 큐(kakaobot_notify)의 notify 한 장으로 들어가고, 같은 key 는 한 번만 씁니다.
10) 서버: /api/health 의 watchdog · GET/POST /api/watchdog(설정 · 지금 점검 · 꺼짐) · 설정 파일 정적 차단.
11) 화면: 설정 카드와 상단 배지가 상태에 맞게 그려집니다(node).
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import kakaobot_notify     # noqa: E402
import kakaobot_status     # noqa: E402
import rooms               # noqa: E402
import watchdog            # noqa: E402
import test_api            # noqa: E402

KST = timezone(timedelta(hours=9))
NODE = shutil.which("node")
APP = (ROOT / "app.js").read_text(encoding="utf-8")


def iso(minutes=0, base=None):
    """지금(또는 base)에서 minutes 분 뒤의 ISO 글 — 감시가 읽는 꼴."""
    base = time.time() if base is None else base
    return datetime.fromtimestamp(base + minutes * 60, KST).isoformat(timespec="seconds")


class Fake:
    """연결 모듈 대신 — status() 만 흉내 냅니다(실제 드라이브 · 휴대폰을 건드리지 않게)."""

    def __init__(self, status):
        self.st = status

    def status(self):
        return self.st


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jin-watchdog-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.data = self.tmp / "data"
        self.data.mkdir()
        self.kakao = self.tmp / "mm-kakaobot"
        (self.kakao / "data" / "requests").mkdir(parents=True)
        self.store = rooms.RoomStore(self.data)
        self.wd = watchdog.Watchdog(self.data, self.store, notify_dirs=[self.kakao],
                                    kakaobot=lambda: {"found": False})
        self.now = datetime(2026, 12, 18, 12, tzinfo=KST).timestamp()

    # ── 도우미 ──
    def room(self, agent="claude", title="시험 작업", approval="each"):
        return self.store.create_room(title, "요청 글", [{"name": "검토", "agent": agent}], approval=approval)

    def age_room(self, room_id, minutes):
        """방 안의 때를 전부 minutes 분 전으로 옮깁니다 — '멈춰 있는' 방을 만듭니다."""
        path = self.data / "rooms.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        stamp = iso(-minutes, self.now)
        for room in doc["rooms"]:
            if room.get("id") != room_id:
                continue
            room["createdAt"] = stamp
            room["messages"] = [{"at": stamp, "from": "관리자", "to": "agent", "text": "요청 글", "kind": "request"}]
            room["activity"] = [{"at": stamp, "text": "작업방을 만들었어요"}]
            for out in room.get("outputs") or []:
                out["at"] = stamp
            for step in room.get("steps") or []:
                step["startedAt"] = stamp
                step["feedback"] = []
                step.pop("doneAt", None)
                step.pop("auto", None)
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")

    def notices(self):
        folder = self.kakao / "data" / "requests"
        return sorted(p.name for p in folder.glob("*.json") if not p.name.endswith(".result.json"))

    def watch(self, **kwargs):
        """연결 가짜를 끼운 감시 — 방은 같은 저장소를 봅니다."""
        kwargs.setdefault("kakaobot", lambda: {"found": False})
        return watchdog.Watchdog(self.data, self.store, notify_dirs=[self.kakao], **kwargs)


class DefaultsTest(Base):
    def test_defaults(self):
        st = self.wd.settings()
        self.assertIs(st["enabled"], True)          # 24시간 운영이 목적이라 기본 켜짐
        self.assertEqual(st["staleMin"], 30)
        self.assertEqual(st["cooldownMin"], 60)
        self.assertEqual(st["pollSec"], 60)
        self.assertEqual(st["maxPerHour"], 3)             # 한 시간에 세 건까지만
        self.assertEqual((st["quietStart"], st["quietEnd"]), ("23:00", "07:00"))   # 밤에는 조용히
        self.assertIs(st["watchKakaobotOff"], False)  # 꺼진 카톡봇을 오탐하지 않게 기본 꺼짐
        status = self.wd.status()
        self.assertEqual(status["count"], 0)
        self.assertEqual(status["summary"], "이상 없음")
        self.assertEqual(status["lastTickAt"], "")

    def test_new_settings_default_and_clamp_old_files(self):
        for saved, expected in (
                ({"staleMin": 45}, (180, 3)),
                ({"pickleStaleMin": "오류", "alertStreak": True}, (180, 3)),
                ({"pickleStaleMin": True, "alertStreak": 3.5}, (180, 3)),
                ({"pickleStaleMin": 1, "alertStreak": -1}, (30, 1)),
                ({"pickleStaleMin": 9999, "alertStreak": 100}, (1440, 10))):
            with self.subTest(saved=saved):
                self.wd.settings_file.write_text(json.dumps(saved), encoding="utf-8")
                settings = self.wd.settings()
                self.assertEqual((settings["pickleStaleMin"], settings["alertStreak"]), expected)

    def test_settings_file_only_when_changed(self):
        self.assertFalse((self.data / "watchdog.json").exists())
        self.wd.update_settings(stale_min=45)
        doc = json.loads((self.data / "watchdog.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["staleMin"], 45)
        self.assertEqual(doc["enabled"], True)

    def test_bad_values_are_rejected(self):
        with self.assertRaises(watchdog.WatchdogError):
            self.wd.update_settings(stale_min=3)
        with self.assertRaises(watchdog.WatchdogError):
            self.wd.update_settings(cooldown_min=0)
        with self.assertRaises(watchdog.WatchdogError):
            self.wd.update_settings(poll_sec=5)
        with self.assertRaises(watchdog.WatchdogError):
            self.wd.update_settings(enabled="yes")
        with self.assertRaises(watchdog.WatchdogError):
            self.wd.update_settings(watch_kakaobot_off="yes")
        with self.assertRaises(watchdog.WatchdogError):
            self.wd.update_settings(max_per_hour=99)
        with self.assertRaises(watchdog.WatchdogError):
            self.wd.update_settings(quiet_start="25:00")
        self.assertEqual(self.wd.settings()["staleMin"], 30)      # 하나도 저장되지 않았습니다
        self.assertEqual(self.wd.settings()["quietStart"], "23:00")

    def test_quiet_hours_can_be_turned_off(self):
        st = self.wd.update_settings(quiet_start="", quiet_end="")
        self.assertEqual((st["quietStart"], st["quietEnd"]), ("", ""))
        self.assertIs(self.wd.status()["quietOn"], False)
        st = self.wd.update_settings(quiet_start="22:30", quiet_end="06:30")
        self.assertEqual((st["quietStart"], st["quietEnd"]), ("22:30", "06:30"))
        self.assertIs(self.wd.status()["quietOn"], True)


class StaleRoomTest(Base):
    def test_fresh_room_is_not_reported(self):
        self.room()
        res = self.wd.tick(self.now)
        self.assertEqual(res["issues"], [])
        self.assertEqual(self.notices(), [])

    def test_old_room_waiting_is_reported_once(self):
        self.wd.update_settings(alert_streak=1)
        room = self.room()
        self.age_room(room["id"], 45)
        res = self.wd.tick(self.now)
        self.assertEqual(len(res["issues"]), 1)
        issue = res["issues"][0]
        self.assertEqual(issue["kind"], "room")
        self.assertEqual(issue["key"], "room:%s" % room["id"])
        self.assertIn("답 대기", issue["detail"])
        self.assertTrue(44 <= issue["idleMin"] <= 46, issue["idleMin"])
        self.assertEqual(res["notified"], 1)
        files = self.notices()
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].startswith("pickle1-notice-"))
        body = json.loads((self.kakao / "data" / "requests" / files[0]).read_text(encoding="utf-8"))
        self.assertEqual(body["cmd"], "notify")
        self.assertEqual(body["until"], iso(60, self.now))
        self.assertIn(room["id"], body["args"]["text"])

    def test_paused_room_is_not_reported(self):
        room = self.room()
        self.store.set_state(room["id"], "pause")
        self.age_room(room["id"], 180)
        res = self.wd.tick(self.now)
        self.assertEqual([i for i in res["issues"] if i["kind"] == "room"], [])

    def test_stopped_and_done_rooms_are_not_reported(self):
        a = self.room()
        self.store.set_state(a["id"], "stop")
        self.age_room(a["id"], 240)
        b = self.room()
        self.store.submit_answer(b["id"], "답")
        self.store.approve(b["id"])                    # 모든 단계 완료
        self.age_room(b["id"], 240)
        res = self.wd.tick(self.now)
        self.assertEqual([i for i in res["issues"] if i["kind"] == "room"], [])

    def test_review_step_is_reported_as_waiting_approval(self):
        room = self.room()
        self.store.submit_answer(room["id"], "답")
        self.age_room(room["id"], 45)
        res = self.wd.tick(self.now)
        room_issues = [i for i in res["issues"] if i["kind"] == "room"]
        self.assertEqual(len(room_issues), 1)
        self.assertEqual(room_issues[0]["stepStatus"], "review")
        self.assertIn("승인 대기", room_issues[0]["detail"])
        self.assertEqual(self.wd.status()["summary"], "승인 대기 1곳")
        self.assertIn("승인 대기", watchdog.alert_text(room_issues[0]))

    def test_review_rooms_keep_alerts_and_are_counted_separately(self):
        for minutes in (1583, 1546):
            room = self.room()
            self.store.submit_answer(room["id"], "답")
            self.age_room(room["id"], minutes)
        before = self.store.watch_rooms()
        for tick in range(3):
            res = self.wd.tick(self.now + tick * 60)
            self.assertEqual(res["notified"], 2 if tick == 2 else 0)
        st = self.wd.status()
        self.assertEqual(st["summary"], "승인 대기 2곳")
        self.assertEqual((st["count"], st["roomCount"], st["stalledRoomCount"], st["reviewCount"]),
                         (2, 2, 0, 2))
        self.assertEqual(self.store.watch_rooms(), before)
        for name in self.notices():
            notice = json.loads((self.kakao / "data" / "requests" / name).read_text(encoding="utf-8"))
            self.assertIn("승인 대기", notice["args"]["text"])
            self.assertNotIn("멈춘", notice["args"]["text"])

        self.age_room(self.room()["id"], 50)
        self.wd.tick(self.now + 180)
        st = self.wd.status()
        self.assertEqual(st["summary"], "멈춘 작업방 1곳 · 승인 대기 2곳")
        self.assertEqual((st["roomCount"], st["stalledRoomCount"], st["reviewCount"]), (3, 1, 2))

    def test_threshold_follows_setting(self):
        room = self.room()
        self.age_room(room["id"], 10)
        self.assertEqual([i for i in self.wd.tick(self.now)["issues"] if i["kind"] == "room"], [])
        self.wd.update_settings(stale_min=5)
        res = self.wd.tick(self.now)
        self.assertEqual(len([i for i in res["issues"] if i["kind"] == "room"]), 1)

    def test_pickle_threshold_only_changes_waiting_steps(self):
        waiting = [self.room("pickle%d" % n) for n in range(1, 5)]
        review = self.room("pickle4")
        self.store.submit_answer(review["id"], "답")
        other = self.room("claude")
        for room in waiting + [review, other]:
            self.age_room(room["id"], 75)
        self.assertEqual({i["key"] for i in self.wd.scan(self.now)},
                         {"room:" + review["id"], "room:" + other["id"]})
        self.wd.update_settings(pickle_stale_min=60)
        self.assertEqual(len(self.wd.scan(self.now)), 6)

    def test_watch_rooms_hides_titles(self):
        room = self.room(agent="pickle4", title="둔산동 수정타운 15동 604호 배관")
        items = self.store.watch_rooms()
        self.assertEqual(len(items), 1)
        self.assertNotIn("604", json.dumps(items, ensure_ascii=False))
        self.assertEqual(items[0]["id"], room["id"])
        self.assertTrue(items[0]["lastAt"])
        self.assertEqual(items[0]["agent"], "pickle4")
        self.assertNotIn("title", items[0])
        self.assertNotIn("messages", items[0])
        self.store.submit_answer(room["id"], "답")
        self.store.approve(room["id"])
        self.assertEqual(self.store.watch_rooms()[0]["agent"], "")


class ConnectionTest(Base):
    def issues(self, **kwargs):
        kwargs.setdefault("kakaobot", {"found": False})
        return watchdog.connection_issues(**kwargs)

    def test_off_connections_are_not_errors(self):
        self.assertEqual(self.issues(drive={"enabled": False, "ready": False},
                                     droidpod={"enabled": False, "paired": False},
                                     telegram={"configured": False},
                                     kakaobot={"found": True, "state": "off"}), [])

    def test_drive_problems(self):
        bad = self.issues(drive={"enabled": True, "ready": False, "folderError": "드라이브 폴더를 찾지 못했습니다"})
        self.assertEqual(len(bad), 1)
        self.assertEqual(bad[0]["key"], "conn:pickle-drive")
        self.assertIn("찾지 못했습니다", bad[0]["detail"])
        later = self.issues(drive={"enabled": True, "ready": True, "lastError": "폴더를 쓰지 못했습니다"})
        self.assertEqual(len(later), 1)
        self.assertEqual(self.issues(drive={"enabled": True, "ready": True, "lastError": ""}), [])

    def test_droidpod_problems(self):
        self.assertEqual(len(self.issues(droidpod={"enabled": True, "paired": False})), 1)
        self.assertEqual(len(self.issues(droidpod={"enabled": True, "paired": True, "lastError": "끊김"})), 1)
        self.assertEqual(self.issues(droidpod={"enabled": True, "paired": True, "lastError": ""}), [])

    def test_telegram_problems(self):
        self.assertEqual(self.issues(telegram={"configured": True, "lastError": "중계 오류"})[0]["key"],
                         "conn:telegram")
        chats = self.issues(telegram={"configured": True, "lastError": "",
                                      "chats": [{"sendError": "차단됨"}]})
        self.assertEqual(len(chats), 1)
        self.assertIn("1곳", chats[0]["detail"])
        self.assertEqual(self.issues(telegram={"configured": True, "lastError": "",
                                               "chats": [{"sendError": ""}]}), [])

    def test_kakaobot(self):
        self.assertEqual(self.issues(kakaobot={"found": True, "state": "off"}), [])
        off = self.issues(kakaobot={"found": True, "state": "off"}, watch_kakaobot_off=True)
        self.assertEqual(off[0]["key"], "conn:kakaobot")
        self.assertEqual(self.issues(kakaobot={"found": True, "paused": True, "state": "check",
                                               "roomsErr": 3}), [])
        err = self.issues(kakaobot={"found": True, "state": "check", "roomsErr": 2})
        self.assertIn("2곳", err[0]["detail"])
        failed = self.issues(kakaobot={"found": True, "state": "on",
                                       "photoJobs": {"total": 3, "done": 2, "failed": 1, "waiting": 0}})
        self.assertIn("실패 1건", failed[0]["detail"])
        self.assertEqual(self.issues(kakaobot={"found": False, "state": "missing"}), [])

    def test_paths_are_hidden_in_details(self):
        issue = watchdog.drive_issue({"enabled": True, "ready": False,
                                      "folderError": "G:\\내 드라이브\\Jin_피클 폴더를 찾지 못했습니다"})
        self.assertNotIn("G:\\", issue["detail"])
        self.assertIn("경로 가림", issue["detail"])

    def test_tick_reports_only_enabled_connections(self):
        self.wd.update_settings(alert_streak=1)
        wd = self.watch(drive=Fake({"enabled": True, "ready": False, "folderError": "폴더 없음"}),
                        droidpod=Fake({"enabled": False, "paired": False}))
        res = wd.tick(self.now)
        self.assertEqual([i["key"] for i in res["issues"]], ["conn:pickle-drive"])
        self.assertEqual(res["notified"], 1)
        self.assertEqual(wd.status()["connectionCount"], 1)
        self.assertEqual(wd.status()["summary"], "연결 오류 1곳")


class CooldownTest(Base):
    def setUp(self):
        super().setUp()
        self.wd.update_settings(alert_streak=1)
        self.wd = self.watch(drive=Fake({"enabled": True, "ready": False, "folderError": "폴더 없음"}))

    def test_same_problem_is_not_repeated_within_cooldown(self):
        self.assertEqual(self.wd.tick(self.now)["notified"], 1)
        self.assertEqual(len(self.notices()), 1)
        self.assertEqual(self.wd.tick(self.now + 5 * 60)["notified"], 0)
        self.assertEqual(self.wd.tick(self.now + 59 * 60)["notified"], 0)
        self.assertEqual(len(self.notices()), 1)
        self.assertEqual(self.wd.tick(self.now + 61 * 60)["notified"], 1)   # 쿨다운이 지나 한 번 더
        self.assertEqual(len(self.notices()), 2)

    def test_resolved_problem_is_kept_during_cooldown(self):
        self.wd.tick(self.now)
        self.assertEqual(len(self.wd.state()["alerts"]), 1)
        self.wd.drive = Fake({"enabled": True, "ready": True, "lastError": ""})
        res = self.wd.tick(self.now + 60)
        self.assertEqual(res["resolved"], ["conn:pickle-drive"])
        self.assertEqual(res["issues"], [])
        # 풀렸어도 기록은 쿨다운 동안 남겨 둡니다 — 같은 문제가 깜빡이며 또 울리지 않게
        self.assertIn("conn:pickle-drive", self.wd.state()["alerts"])
        self.assertTrue(self.wd.state()["alerts"]["conn:pickle-drive"]["resolvedAt"])
        self.assertTrue(self.wd.state()["lastOkAt"])

    def test_flapping_does_not_alert_again_within_cooldown(self):
        self.wd.tick(self.now)                                       # 첫 알림
        self.wd.drive = Fake({"enabled": True, "ready": True, "lastError": ""})
        self.wd.tick(self.now + 60)                                  # 잠깐 풀렸고
        self.wd.drive = Fake({"enabled": True, "ready": False, "folderError": "폴더 없음"})
        res = self.wd.tick(self.now + 120)                           # 2분 만에 다시 — 쿨다운 안
        self.assertEqual(res["notified"], 0)
        self.assertEqual(len(self.notices()), 1)
        self.assertEqual(self.wd.tick(self.now + 61 * 60)["notified"], 1)   # 쿨다운이 지나면 한 번 더
        self.assertEqual(len(self.notices()), 2)

    def test_resolved_record_is_dropped_after_cooldown(self):
        self.wd.tick(self.now)
        self.wd.drive = Fake({"enabled": True, "ready": True, "lastError": ""})
        self.wd.tick(self.now + 60)
        self.wd.tick(self.now + 61 * 60)                             # 쿨다운이 지나면 풀린 기록은 치웁니다
        self.assertEqual(self.wd.state()["alerts"], {})

    def test_two_different_problems_alert_separately(self):
        self.wd.telegram = Fake({"configured": True, "lastError": "중계 오류"})
        res = self.wd.tick(self.now)
        self.assertEqual(res["notified"], 2)
        self.assertEqual(len(self.notices()), 2)

    def test_missing_kakao_folder_keeps_pending_and_retries(self):
        missing = self.tmp / "없는카톡봇"
        wd = watchdog.Watchdog(self.data, self.store, notify_dirs=[missing],
                               drive=Fake({"enabled": True, "ready": False, "folderError": "폴더 없음"}),
                               kakaobot=lambda: {"found": False})
        res = wd.tick(self.now)
        self.assertEqual(res["notified"], 0)
        self.assertEqual(res["pending"], 1)
        alert = wd.state()["alerts"]["conn:pickle-drive"]
        self.assertTrue(alert["pending"])
        self.assertEqual(alert["sentAt"], "")
        # 카톡봇 폴더가 생기면 다음 재시도(RETRY_SEC 뒤)에 들어갑니다
        (missing / "data" / "requests").mkdir(parents=True)
        res = wd.tick(self.now + watchdog.RETRY_SEC + 1)
        self.assertEqual(res["notified"], 1)
        self.assertEqual(len(list((missing / "data" / "requests").glob("*.json"))), 1)
        self.assertFalse(wd.state()["alerts"]["conn:pickle-drive"]["pending"])

    def test_disabled_watchdog_does_not_alert(self):
        self.wd.update_settings(enabled=False)
        res = self.wd.tick(self.now)
        self.assertEqual(res["skipped"], "off")
        self.assertEqual(res["notified"], 0)
        self.assertEqual(self.notices(), [])
        self.assertEqual(self.wd.state()["alerts"], {})
        self.assertEqual(len(res["issues"]), 1)     # 무엇이 문제인지는 그대로 보여 줍니다
        self.assertIs(self.wd.status()["enabled"], False)


class StreakTest(Base):
    def setUp(self):
        super().setUp()
        self.key = "conn:pickle-drive"
        self.wd.drive = Fake({"enabled": True, "ready": False})

    def test_first_alert_needs_three_consecutive_ticks_and_resets_on_recovery(self):
        self.assertEqual(self.wd.tick(self.now)["notified"], 0)
        self.assertEqual(self.wd.state()["alerts"][self.key]["streak"], 1)
        self.wd.drive.st["ready"] = True
        self.assertEqual(self.wd.tick(self.now + 60)["resolved"], [self.key])
        self.assertEqual(self.wd.state()["alerts"][self.key]["streak"], 0)
        self.wd.drive.st["ready"] = False
        self.assertEqual(self.wd.tick(self.now + 120)["notified"], 0)
        self.assertEqual(self.wd.tick(self.now + 180)["notified"], 0)
        self.assertEqual(self.wd.tick(self.now + 240)["notified"], 1)

    def test_cooldown_repeat_does_not_wait_for_a_new_streak_after_recovery(self):
        self.wd.update_settings(alert_streak=1)
        self.assertEqual(self.wd.tick(self.now)["notified"], 1)
        self.wd.drive.st["ready"] = True
        self.wd.tick(self.now + 60)
        self.wd.update_settings(alert_streak=10)
        self.wd.drive.st["ready"] = False
        self.assertEqual(self.wd.tick(self.now + 3600)["notified"], 1)
        self.assertEqual(self.wd.state()["alerts"][self.key]["streak"], 1)

    def test_pending_first_alert_bypasses_streak_if_setting_changes(self):
        self.wd.update_settings(alert_streak=1, max_per_hour=1)
        self.wd.telegram = Fake({"configured": True, "lastError": "중계 오류"})
        self.assertEqual(self.wd.tick(self.now)["capped"], 1)
        pending = self.wd.state()["alerts"]["conn:telegram"]
        self.assertTrue(pending["pending"])
        self.assertEqual(pending["count"], 0)
        self.wd.update_settings(alert_streak=10)
        self.wd.drive.st["ready"] = True
        self.assertEqual(self.wd.tick(self.now + 3600)["notified"], 1)

    def test_night_delay_only_holds_an_issue_after_the_streak(self):
        midnight = self.now + 12 * 60 * 60
        self.assertEqual(self.wd.tick(midnight)["held"], 0)
        self.assertEqual(self.wd.tick(midnight + 60)["held"], 0)
        self.assertEqual(self.wd.state()["quietHeld"], {})
        self.assertEqual(self.wd.tick(midnight + 120)["held"], 1)


class RateLimitTest(Base):
    """한 시간에 알리는 양 — 상한을 넘으면 버리지 않고 다음 시간으로 미룹니다."""

    def three_issues(self):
        self.wd.update_settings(alert_streak=1)
        room = self.room()
        self.age_room(room["id"], 45)
        self.wd.drive = Fake({"enabled": True, "ready": False, "folderError": "폴더 없음"})
        self.wd.droidpod = Fake({"enabled": True, "paired": False})
        return room

    def test_cap_holds_the_rest_then_next_hour(self):
        self.wd.update_settings(max_per_hour=2, cooldown_min=180)     # 쿨다운을 길게 — 상한만 보려고
        self.three_issues()
        res = self.wd.tick(self.now)
        self.assertEqual(len(res["issues"]), 3)
        self.assertEqual(res["notified"], 2)
        self.assertEqual(res["capped"], 1)
        self.assertEqual(len(self.notices()), 2)
        # 다음 시간이 되면 미뤄 둔 한 건이 나갑니다(버리지 않음)
        res = self.wd.tick(self.now + 61 * 60)
        self.assertEqual(res["notified"], 1)
        self.assertEqual(len(self.notices()), 3)

    def test_zero_means_no_cap(self):
        self.wd.update_settings(max_per_hour=0)
        self.three_issues()
        res = self.wd.tick(self.now)
        self.assertEqual(res["notified"], 3)
        self.assertEqual(res["capped"], 0)

    def test_cap_counts_per_hour_bucket(self):
        self.now = datetime(2026, 12, 18, 14, 30, tzinfo=KST).timestamp()
        self.wd.update_settings(max_per_hour=1, cooldown_min=180)
        self.three_issues()
        self.assertEqual(self.wd.tick(self.now)["notified"], 1)
        self.assertEqual(self.wd.tick(self.now + 60)["notified"], 0)      # 같은 시간 — 찼습니다
        self.assertEqual(self.wd.tick(self.now + 61 * 60)["notified"], 1)  # 시간이 바뀌었습니다
        self.assertEqual(self.wd.state()["hourly"]["bucket"], watchdog.hour_key(self.now + 61 * 60))


class QuietTest(Base):
    """밤 쉬는 시간 — 보내지 않고 모아 두었다가 끝나면 한 장으로 요약합니다."""

    def at(self, hour, minute=0):
        return datetime(2026, 12, 18, hour, minute, tzinfo=KST).timestamp()

    def night(self):
        self.wd.update_settings(alert_streak=1)
        wd = self.watch(drive=Fake({"enabled": True, "ready": False, "folderError": "폴더 없음"}))
        wd.telegram = Fake({"configured": True, "lastError": "중계 오류"})
        return wd

    def test_digest_rechecks_block_at_send_and_retries(self):
        wd = self.night()
        night = self.at(23, 30)
        wd.tick(night)
        morning = night + (7 * 60 + 31) * 60
        ready = {"found": True, "state": "on"}
        blocked = dict(ready, state="check", heldNotices=14, kakaoBlocked=True)
        wd.kakaobot = mock.Mock(side_effect=[ready, blocked])
        self.assertEqual(wd.tick(morning)["notified"], 0)
        self.assertEqual(self.notices(), [])
        self.assertEqual(wd.status(morning)["quietHeld"], 2)
        wd.kakaobot = ready
        self.assertTrue(wd.tick(morning + 90)["digest"])
        self.assertEqual(len(self.notices()), 1)

    def test_night_alerts_are_held_then_digested_once(self):
        wd = self.night()
        res = wd.tick(self.at(23, 30))
        self.assertEqual(res["held"], 2)
        self.assertEqual(res["notified"], 0)
        self.assertEqual(self.notices(), [])
        st = wd.status(self.at(23, 30))
        self.assertTrue(st["quietNow"])
        self.assertEqual(st["quietHeld"], 2)
        # 아침이 되면 한 장으로 모아 보냅니다
        morning = self.at(23, 30) + (7 * 60 + 31) * 60
        res = wd.tick(morning)
        self.assertTrue(res["digest"])
        self.assertEqual(res["notified"], 1)
        files = self.notices()
        self.assertEqual(len(files), 1)
        request = json.loads((self.kakao / "data" / "requests" / files[0]).read_text(encoding="utf-8"))
        self.assertEqual(request["until"], iso(60, morning))
        text = request["args"]["text"]
        self.assertIn("밤사이 보류한 알림 2건", text)
        self.assertIn("피클 드라이브", text)
        self.assertIn("텔레그램", text)
        self.assertEqual(wd.status(morning)["quietHeld"], 0)
        # 같은 문제가 계속 남아 있어도 곧바로 또 알리지 않습니다(쿨다운)
        self.assertEqual(wd.tick(morning + 29 * 60)["notified"], 0)
        self.assertEqual(len(self.notices()), 1)

    def test_daytime_alerts_are_not_held(self):
        wd = self.night()
        res = wd.tick(self.at(12, 0))
        self.assertEqual(res["held"], 0)
        self.assertEqual(res["notified"], 2)

    def test_evening_just_before_quiet_is_still_sent(self):
        wd = self.night()
        self.assertEqual(wd.tick(self.at(22, 59))["notified"], 2)

    def test_held_alerts_that_resolve_overnight_are_not_sent(self):
        wd = self.night()
        wd.tick(self.at(23, 30))
        wd.drive = Fake({"enabled": True, "ready": True, "lastError": ""})
        wd.telegram = Fake({"configured": True, "lastError": ""})
        res = wd.tick(self.at(7, 1))
        self.assertEqual(res["notified"], 0)
        self.assertEqual(res["digest"], False)
        self.assertEqual(self.notices(), [])
        self.assertEqual(wd.status(self.at(7, 1))["quietHeld"], 0)

    def test_quiet_window_can_cross_midnight(self):
        self.assertTrue(watchdog.in_quiet(self.at(23, 30), "23:00", "07:00"))
        self.assertTrue(watchdog.in_quiet(self.at(0, 30), "23:00", "07:00"))
        self.assertFalse(watchdog.in_quiet(self.at(7, 0), "23:00", "07:00"))
        self.assertFalse(watchdog.in_quiet(self.at(12, 0), "23:00", "07:00"))
        self.assertFalse(watchdog.in_quiet(self.at(12, 0), "", ""))          # 끔
        self.assertTrue(watchdog.in_quiet(self.at(12, 30), "12:00", "13:00"))  # 낮에도 정할 수 있습니다

    def test_quiet_digest_text_hides_private_details(self):
        held = {"room:r9": {"label": "작업방 r9 · 2단계 604호 배관", "detail": "3시간째 답 대기",
                            "kind": "room", "firstAt": "", "lastAt": ""}}
        text = watchdog.quiet_digest_text(held, {})
        self.assertIn("밤사이 보류한 알림 1건", text)
        self.assertIn("3시간째 답 대기", text)
        self.assertNotIn("604", text)
        self.assertLessEqual(len(text), 300)

    def test_equal_quiet_times_turn_quiet_off_and_release_held_once(self):
        """밤사이 모아 둔 알림이 있는 상태에서 시작 = 끝으로 밤 쉬는 시간을 끄면 한 장만 보냅니다."""
        wd = self.night()
        wd.tick(self.at(23, 30))
        self.assertEqual(wd.status(self.at(23, 30))["quietHeld"], 2)
        st = wd.update_settings(quiet_start="12:00", quiet_end="12:00")
        self.assertEqual((st["quietStart"], st["quietEnd"]), ("12:00", "12:00"))
        self.assertIs(wd.status(self.at(23, 40))["quietOn"], False)
        res = wd.tick(self.at(23, 40))
        self.assertTrue(res["digest"])
        self.assertEqual(res["notified"], 1)
        self.assertEqual(len(self.notices()), 1)
        self.assertEqual(wd.status(self.at(23, 40))["quietHeld"], 0)
        # 다시 점검해도 같은 요약을 또 보내지 않습니다
        again = wd.tick(self.at(23, 45))
        self.assertFalse(again["digest"])
        self.assertEqual(again["notified"], 0)
        self.assertEqual(len(self.notices()), 1)

    def test_flush_digest_capped_waits_next_hour_and_sends_only_once(self):
        """아침 첫 요약이 한 시간 상한에 걸리면 다음 시간으로 미루고, 그때 한 장만 보냅니다."""
        wd = self.watch(drive=Fake({"enabled": True, "ready": False, "folderError": "폴더 없음"}))
        wd.update_settings(max_per_hour=1, cooldown_min=180, quiet_start="12:15", quiet_end="12:45",
                           alert_streak=1)
        # 12:05 — 아직 조용한 시간 전: 드라이브 문제 하나를 알려 12시 칸을 다 씁니다
        res = wd.tick(self.at(12, 5))
        self.assertEqual(res["notified"], 1)
        self.assertEqual(len(self.notices()), 1)
        # 12:16 — 조용한 시간: 새로 생긴 텔레그램 문제를 모아 둡니다
        wd.telegram = Fake({"configured": True, "lastError": "중계 오류"})
        res = wd.tick(self.at(12, 16))
        self.assertEqual(res["held"], 1)
        self.assertEqual(wd.status(self.at(12, 16))["quietHeld"], 1)
        # 12:46 — 조용한 시간은 끝났지만 12시 상한이 이미 찼습니다: 보내지 않고 다음 시간으로
        res = wd.tick(self.at(12, 46))
        self.assertFalse(res["digest"])
        self.assertEqual(res["notified"], 0)
        self.assertGreaterEqual(res["capped"], 1)
        self.assertEqual(len(self.notices()), 1)
        self.assertEqual(wd.status(self.at(12, 46))["quietHeld"], 1)
        # 13:01 — 다음 시간이 되자 한 장으로 한 번만 나갑니다
        res = wd.tick(self.at(13, 1))
        self.assertTrue(res["digest"])
        self.assertEqual(res["notified"], 1)
        self.assertEqual(len(self.notices()), 2)
        self.assertEqual(wd.status(self.at(13, 1))["quietHeld"], 0)
        # 조금 뒤 다시 점검해도 같은 요약을 또 보내지 않습니다
        res = wd.tick(self.at(13, 5))
        self.assertFalse(res["digest"])
        self.assertEqual(res["notified"], 0)
        self.assertEqual(len(self.notices()), 2)


class DeliveryTest(Base):
    """카톡봇이 꺼져 있어 요청만 넣은 알림은 보냄(sentAt)으로 적지 않고 queued 로 남깁니다."""

    def setUp(self):
        super().setUp()
        self.wd.update_settings(alert_streak=1)

    def drive_down(self):
        return Fake({"enabled": True, "ready": False, "folderError": "폴더 없음"})

    def test_drive_rechecks_before_sending(self):
        ready = {"found": True, "state": "on"}
        blocked = dict(ready, state="check", heldNotices=14, kakaoBlocked=True)
        wd = self.watch(kakaobot=mock.Mock(side_effect=[ready, blocked]), drive=self.drive_down())
        self.assertEqual(wd.tick(self.now)["notified"], 0)
        self.assertEqual(self.notices(), [])

    def test_held_only_blocks_drive_until_zero(self):
        (self.kakao / "data/status.json").write_text('{"rooms":[{}]}', encoding="utf8")
        (self.kakao / "logs").mkdir()
        log = self.kakao / "logs/bot.log"
        log.write_text("알림 14건 보류", encoding="utf8")
        wd = self.watch(kakaobot=lambda: kakaobot_status.summarize(self.kakao), drive=self.drive_down())
        self.assertEqual(wd.tick(self.now)["notified"], 0)
        self.assertEqual(self.notices(), [])
        self.assertIn("발송 보류", wd.status()["summary"])
        self.assertNotIn("못 읽", wd.status()["summary"])
        log.write_text("알림 14건 보류\n알림 0건 보류", encoding="utf8")
        self.assertEqual(wd.tick(self.now + 90)["notified"], 1)
        self.assertFalse(wd.status()["kakaoBlocked"])

    def test_blocked_kakao_one_issue_and_no_notice(self):
        bot = {"found": True, "state": "check", "roomsErr": 10, "reason": "카톡 숨김·잠김",
               "unreadMin": 240, "heldNotices": 14, "kakaoBlocked": True}
        wd = self.watch(kakaobot=bot)
        wd.tick(self.now)
        st = wd.status()
        self.assertEqual(st["count"], 1)
        self.assertIn("240분째 방을 못 읽어요(원인: 카톡 숨김·잠김)", st["summary"])
        self.assertIn("알림 14건 보류", st["summary"])
        self.assertTrue(st["kakaoBlocked"])
        self.assertEqual(self.notices(), [])

    def test_blocked_kakao_keeps_room_breakdown_and_other_connection(self):
        room = self.room()
        self.store.submit_answer(room["id"], "답")
        self.age_room(room["id"], 90)
        self.age_room(self.room()["id"], 50)
        wd = self.watch(kakaobot={"found": True, "heldNotices": 2}, drive=self.drive_down())
        wd.tick(self.now)
        st = wd.status()
        self.assertEqual(st["summary"], "카톡봇 발송 보류 · 알림 2건 · 멈춘 작업방 1곳 · 승인 대기 1곳 · 연결 오류 1곳")
        self.assertEqual((st["count"], st["connectionCount"], st["kakaoBlocked"]), (4, 2, True))
        self.assertEqual(self.notices(), [])

    def test_blocked_other_notices_resume_after_recovery(self):
        bot = {"found": True, "state": "check", "roomsErr": 1, "kakaoBlocked": True}
        wd = self.watch(kakaobot=bot, drive=self.drive_down())
        self.assertEqual(wd.tick(self.now)["notified"], 0)
        bot.update(state="on", roomsErr=0, kakaoBlocked=False)
        self.assertEqual(wd.tick(self.now + 90)["notified"], 1)

    def test_bot_off_marks_queued(self):
        wd = self.watch(drive=self.drive_down(),
                        kakaobot=lambda: {"found": True, "state": "off", "paused": False})
        res = wd.tick(self.now)
        self.assertEqual(res["notified"], 1)
        self.assertEqual(res["queued"], 1)
        self.assertEqual(res["delivered"], 0)
        alert = wd.state()["alerts"]["conn:pickle-drive"]
        self.assertEqual(alert["sentAt"], "")
        self.assertTrue(alert["queuedAt"])
        self.assertEqual(alert["delivery"], "queued")
        self.assertEqual(wd.status()["queuedCount"], 1)

    def test_bot_on_marks_sent(self):
        wd = self.watch(drive=self.drive_down(),
                        kakaobot=lambda: {"found": True, "state": "on", "paused": False})
        res = wd.tick(self.now)
        self.assertEqual(res["delivered"], 1)
        self.assertEqual(res["queued"], 0)
        self.assertTrue(wd.state()["alerts"]["conn:pickle-drive"]["sentAt"])
        self.assertEqual(wd.status()["queuedCount"], 0)

    def test_queued_alert_is_promoted_when_bot_processes_the_request(self):
        """카톡봇이 꺼져 queued 로 남은 알림 — 봇이 켜져 요청 파일을 처리하면 보냄으로 바뀝니다."""
        bot = {"found": True, "state": "off", "paused": False}
        wd = self.watch(drive=self.drive_down(), kakaobot=lambda: bot)
        res = wd.tick(self.now)
        self.assertEqual(res["queued"], 1)
        self.assertEqual(wd.status()["queuedCount"], 1)
        files = self.notices()
        self.assertEqual(len(files), 1)
        # 봇이 켜졌어도 요청 파일이 아직 요청 폴더에 남아 있으면 queued 그대로입니다
        bot["state"] = "on"
        self.assertEqual(wd.tick(self.now + 30)["notified"], 0)
        self.assertEqual(wd.status()["queuedCount"], 1)
        self.assertEqual(wd.state()["alerts"]["conn:pickle-drive"]["sentAt"], "")
        # 봇이 요청을 처리해 파일을 done 폴더로 옮겨 가면(미처리 파일 없음) 보냄으로 승격합니다
        done = self.kakao / "data" / "requests" / "done"
        done.mkdir(exist_ok=True)
        (self.kakao / "data" / "requests" / files[0]).replace(done / (files[0] + ".inflight"))
        res = wd.tick(self.now + 60)
        self.assertEqual(res["notified"], 0)            # 같은 알림을 또 넣지 않습니다
        alert = wd.state()["alerts"]["conn:pickle-drive"]
        self.assertTrue(alert["sentAt"])
        self.assertEqual(alert["delivery"], "sent")
        self.assertEqual(wd.status()["queuedCount"], 0)
        self.assertEqual(self.notices(), [])              # 새 요청 파일도 생기지 않았습니다

    def test_direct_stale_result_retries_only_within_original_until(self):
        wd = self.watch(drive=self.drive_down(), kakaobot={"found": True, "state": "on"})
        key = "conn:pickle-drive"
        with mock.patch.object(wd, "_notify", return_value={"ok": False, "skipped": "stale"}) as notify:
            first = wd.tick(self.now)
            rec = wd.state()["alerts"][key]
            self.assertEqual(first["pending"], 1)
            self.assertFalse(rec["sentAt"])
            self.assertNotIn("queuedAt", rec)
            self.assertNotIn("queuedFile", rec)
            wd.tick(self.now + 60)
            self.assertEqual([call.kwargs["until"] for call in notify.call_args_list], [iso(60, self.now)] * 2)
            wd.tick(self.now + 3600)
            self.assertEqual(notify.call_count, 2)
            self.assertEqual(wd.state()["alerts"][key]["delivery"], "expired")
            self.assertFalse(wd.state()["alerts"][key]["pending"])

    def test_queued_stale_is_never_promoted(self):
        bot = {"found": True, "state": "off"}
        wd = self.watch(drive=self.drive_down(), kakaobot=lambda: bot)
        key = "conn:pickle-drive"
        folder = self.kakao / "data" / "requests"
        wd.tick(self.now)
        request = folder / self.notices()[0]
        done = folder / "done"
        done.mkdir()
        request.replace(done / request.name)
        request.with_suffix(".result.json").write_text('{"ok": false, "skipped": "stale"}', encoding="utf-8")
        bot["state"] = "on"
        self.assertEqual(wd.tick(self.now + 3600)["notified"], 0)
        rec = wd.state()["alerts"][key]
        self.assertEqual(rec["delivery"], "expired")
        self.assertFalse(rec["sentAt"])
        self.assertNotIn("queuedAt", rec)
        self.assertNotIn("queuedFile", rec)
        self.assertEqual(wd.status()["queuedCount"], 0)

    def test_seen_result_keeps_existing_delivery_behavior(self):
        wd = self.watch(drive=self.drive_down(), kakaobot={"found": True, "state": "on"})
        with mock.patch.object(wd, "_notify", return_value={"ok": True, "skipped": "seen"}):
            res = wd.tick(self.now)
        self.assertEqual(res["notified"], 0)
        rec = wd.state()["alerts"]["conn:pickle-drive"]
        self.assertTrue(rec["sentAt"])
        self.assertTrue(rec["queuedAt"])
        self.assertFalse(rec["pending"])

    def test_paused_bot_is_not_sent(self):
        wd = self.watch(drive=self.drive_down(),
                        kakaobot=lambda: {"found": True, "state": "on", "paused": True})
        self.assertEqual(wd.tick(self.now)["queued"], 1)
        self.assertEqual(wd.status()["queuedCount"], 1)

    def test_unknown_bot_state_is_not_claimed_sent(self):
        wd = self.watch(drive=self.drive_down(),
                        kakaobot=lambda: {"found": True, "state": "weird"})
        self.assertEqual(wd.tick(self.now)["queued"], 1)
        self.assertEqual(wd.status()["queuedCount"], 1)

    def test_bot_state_helper(self):
        self.assertEqual(kakaobot_notify.bot_state({"found": True, "state": "on"}), "on")
        self.assertEqual(kakaobot_notify.bot_state({"found": True, "state": "off"}), "off")
        self.assertEqual(kakaobot_notify.bot_state({"found": True, "state": "on", "paused": True}), "off")
        self.assertEqual(kakaobot_notify.bot_state({"found": False, "state": "missing"}), "off")
        self.assertEqual(kakaobot_notify.bot_state({"found": True, "state": "check"}), "unknown")


class AlertTextTest(Base):
    def test_step_name_with_phone_and_unit_is_masked(self):
        room = self.store.create_room("시험", "요청",
                                      [{"name": "604호 배관 확인 010-1234-5678", "agent": "pickle1"}],
                                      approval="each")
        self.age_room(room["id"], 185)
        issue = self.wd.tick(self.now)["issues"][0]
        self.assertIn("동·호수 가림", issue["label"])
        self.assertNotIn("604", issue["label"])
        self.assertNotIn("010", issue["label"])
        text = watchdog.alert_text(issue)
        self.assertNotIn("010-1234", text)
        self.assertNotIn("604", text)
        dumped = json.dumps(self.wd.status(), ensure_ascii=False) + \
            (self.data / "watchdog-state.json").read_text(encoding="utf-8")
        self.assertNotIn("010-1234-5678", dumped)
        self.assertNotIn("604", dumped)

    def test_mask_private_keeps_plain_numbers(self):
        self.assertEqual(watchdog.mask_private("47분째 답 대기"), "47분째 답 대기")
        self.assertEqual(watchdog.mask_private("010-2397-8629"), "(번호 가림)")
        self.assertEqual(watchdog.mask_private("15동 604호"), "(동·호수 가림)")
        self.assertEqual(watchdog.mask_private("101동"), "(동·호수 가림)")

    def test_room_alert_carries_no_personal_data(self):
        room = self.room(title="둔산동 수정타운 15동 604호 배관 010-1234-5678")
        self.age_room(room["id"], 45)
        issue = self.wd.tick(self.now)["issues"][0]
        text = watchdog.alert_text(issue)
        self.assertIn(room["id"], text)
        self.assertIn("45분", text)
        for bad in ("604", "010", "1234", "수정타운", "둔산동"):
            self.assertNotIn(bad, text)
        self.assertLessEqual(len(text), 300)

    def test_connection_alert_masks_url_and_path(self):
        issue = watchdog.telegram_issue({"configured": True,
                                         "lastError": "https://api.telegram.org/bot 에 못 보냄"})
        text = watchdog.alert_text(issue)
        self.assertIn("주소 가림", text)
        self.assertNotIn("api.telegram.org", text)

    def test_status_and_state_have_no_titles(self):
        room = self.room(title="둔산동 수정타운 15동 604호")
        self.age_room(room["id"], 45)
        self.wd.tick(self.now)
        dumped = json.dumps(self.wd.status(), ensure_ascii=False) + \
            (self.data / "watchdog-state.json").read_text(encoding="utf-8")
        self.assertNotIn("604", dumped)
        self.assertNotIn("수정타운", dumped)
        self.assertIn(room["id"], dumped)


class KakaoNoticeTest(Base):
    def test_send_notice_writes_a_notify_request(self):
        out = kakaobot_notify.send_notice(self.data, "Jin 자동 감시 — 시험", "watchdog:test:1",
                                          dirs=[self.kakao])
        self.assertTrue(out["ok"])
        body = json.loads(Path(out["file"]).read_text(encoding="utf-8"))
        self.assertEqual(body["cmd"], "notify")
        self.assertEqual(body["args"]["text"], "Jin 자동 감시 — 시험")
        self.assertEqual(body["id"], "watchdog:test:1")
        self.assertNotIn("until", body)
        self.assertTrue(Path(out["file"]).name.startswith("pickle1-notice-"))

    def test_answer_until_and_stale_result_for_a_reused_key(self):
        room = {"id": "r1", "origin": kakaobot_notify.ORIGIN}
        answer = {"step": 1, "agent": "pickle1", "text": "답"}
        until = iso(60, self.now)
        out = kakaobot_notify.send(self.data, room, answer, dirs=[self.kakao], until=until)
        path = Path(out["file"])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["until"], until)
        self.assertIsNone(kakaobot_notify.notice_result(path.parent, path.name))
        path.unlink()
        path.with_suffix(".result.json").write_text('{"ok": false, "skipped": "stale"}', encoding="utf-8")
        again = kakaobot_notify.send(self.data, room, answer, dirs=[self.kakao])
        self.assertEqual(again, {"ok": False, "skipped": "stale", "until": until})
        self.assertEqual(self.notices(), [])

    def test_same_key_is_not_sent_twice(self):
        first = kakaobot_notify.send_notice(self.data, "한 번", "watchdog:test:1", dirs=[self.kakao])
        second = kakaobot_notify.send_notice(self.data, "한 번", "watchdog:test:1", dirs=[self.kakao])
        self.assertTrue(first["ok"])
        self.assertEqual(second, {"ok": True, "skipped": "seen"})
        self.assertEqual(len(self.notices()), 1)
        later = kakaobot_notify.send_notice(self.data, "두 번", "watchdog:test:2", dirs=[self.kakao])
        self.assertTrue(later["ok"])                    # 다른 차례는 새로 들어갑니다
        self.assertEqual(len(self.notices()), 2)

    def test_missing_folder_and_empty_text(self):
        out = kakaobot_notify.send_notice(self.data, "글", "watchdog:test:1", dirs=[self.tmp / "없음"])
        self.assertEqual(out, {"ok": False, "why": "no_dir"})
        self.assertEqual(kakaobot_notify.send_notice(self.data, "  ", "watchdog:test:2",
                                                     dirs=[self.kakao]), {"ok": False, "why": "empty"})


class ServerApiTest(unittest.TestCase):
    """/api/health · /api/watchdog — 저장소 사본의 server.py 를 --no-worker 로 띄워 확인합니다."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = test_api.make_copy(Path(cls._tmp.name))
        (cls.base / "data" / "watchdog.json").write_text('{"note": "FAKE-WATCHDOG"}', encoding="utf-8")
        cls.srv = test_api.ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls._tmp.cleanup()

    def test_health_has_watchdog_block(self):
        status, doc = self.srv.json("/api/health")
        self.assertEqual(status, 200)
        self.assertIn("watchdog", doc)
        self.assertIs(doc["watchdog"]["enabled"], True)
        self.assertEqual(doc["watchdog"]["staleMin"], 30)
        self.assertEqual(doc["watchdog"]["count"], 0)

    def test_get_status(self):
        status, doc = self.srv.json("/api/watchdog")
        self.assertEqual(status, 200)
        w = doc["watchdog"]
        self.assertIn("summary", w)
        self.assertIn("issues", w)
        self.assertEqual(w["cooldownMin"], 60)

    def test_save_rate_and_quiet_settings(self):
        status, doc = self.srv.json("/api/watchdog", "POST",
                                    {"maxPerHour": 5, "quietStart": "22:00", "quietEnd": "06:30"})
        self.assertEqual(status, 200)
        self.assertEqual(doc["watchdog"]["maxPerHour"], 5)
        self.assertEqual(doc["watchdog"]["quietStart"], "22:00")
        self.assertEqual(doc["watchdog"]["quietEnd"], "06:30")
        self.assertIs(doc["watchdog"]["quietOn"], True)
        status, doc = self.srv.json("/api/watchdog", "POST", {"quietStart": ""})
        self.assertEqual(status, 200)
        self.assertEqual(doc["watchdog"]["quietStart"], "")     # 빈 값 = 밤 쉬는 시간 없음
        self.assertIs(doc["watchdog"]["quietOn"], False)
        status, doc = self.srv.json("/api/watchdog", "POST", {"quietStart": "25:00"})
        self.assertEqual(status, 400)
        self.assertEqual(doc["error"], "bad_quietStart")
        status, doc = self.srv.json("/api/watchdog", "POST", {"maxPerHour": 99})
        self.assertEqual(status, 400)
        self.assertEqual(doc["error"], "bad_maxPerHour")
        self.srv.json("/api/watchdog", "POST",
                      {"maxPerHour": 3, "quietStart": "23:00", "quietEnd": "07:00"})

    def test_save_settings_and_reject_bad_values(self):
        status, doc = self.srv.json("/api/watchdog", "POST", {"staleMin": 45, "cooldownMin": 90})
        self.assertEqual(status, 200)
        self.assertEqual(doc["watchdog"]["staleMin"], 45)
        self.assertEqual(doc["watchdog"]["cooldownMin"], 90)
        status, doc = self.srv.json("/api/watchdog", "POST", {"staleMin": 2})
        self.assertEqual(status, 400)
        self.assertEqual(doc["error"], "bad_staleMin")
        self.assertEqual(doc["watchdog"]["staleMin"], 45)      # 틀린 값은 저장되지 않습니다

    def test_pickle_threshold_and_streak_api(self):
        _, doc = self.srv.json("/api/watchdog")
        w = doc["watchdog"]
        self.assertEqual((w["pickleStaleMin"], w["pickleStaleMinMin"], w["pickleStaleMinMax"]), (180, 30, 1440))
        self.assertEqual((w["alertStreak"], w["alertStreakMin"], w["alertStreakMax"]), (3, 1, 10))
        status, doc = self.srv.json("/api/watchdog", "POST", {"pickleStaleMin": 215, "alertStreak": 4})
        self.assertEqual(status, 200)
        self.assertEqual((doc["watchdog"]["pickleStaleMin"], doc["watchdog"]["alertStreak"]), (215, 4))
        for key, value in (("pickleStaleMin", 1441), ("alertStreak", 0)):
            status, doc = self.srv.json("/api/watchdog", "POST", {key: value})
            self.assertEqual(status, 400)
            self.assertEqual(doc["error"], "bad_" + key)
        _, doc = self.srv.json("/api/watchdog")
        self.assertEqual((doc["watchdog"]["pickleStaleMin"], doc["watchdog"]["alertStreak"]), (215, 4))

    def test_manual_tick_then_off(self):
        status, doc = self.srv.json("/api/watchdog", "POST", {"tick": True})
        self.assertEqual(status, 200)
        self.assertTrue(doc["tick"]["at"])
        self.assertEqual(doc["watchdog"]["lastTickAt"], doc["tick"]["at"])
        status, doc = self.srv.json("/api/watchdog", "POST", {"enabled": False})
        self.assertEqual(status, 200)
        self.assertIs(doc["watchdog"]["enabled"], False)
        status, doc = self.srv.json("/api/watchdog", "POST", {"tick": True})
        self.assertEqual(doc["tick"]["skipped"], "off")
        self.srv.json("/api/watchdog", "POST", {"enabled": True})

    def test_settings_file_is_not_served(self):
        status, _ = self.srv.get("/data/watchdog.json")
        self.assertEqual(status, 404)
        status, _ = self.srv.get("/data/watchdog-state.json")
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


@unittest.skipUnless(NODE, "node 가 없어 화면 함수를 실행하지 않습니다")
class UiTest(unittest.TestCase):
    """설정 카드 · 상단 배지 — 상태에 맞는 HTML 이 나오는지 (브라우저 없이 node 로 함수만)."""

    def render(self, health, state="server", more=False):
        lines = [
            "var BK = { state: %s, watchdogBusy: false, watchdogMore: %s, health: %s };"
            % (json.dumps(state), "true" if more else "false", json.dumps(health, ensure_ascii=False)),
            "function viewOnly() { return false; }",
            "var badge = { setAttribute: function(k, v) { this[k] = v; } }, label = {};",
            "function el(id) { return { 'watchdog-badge': badge, 'watchdog-text': label }[id]; }",
            "function esc(v) { return String(v == null ? '' : v).replace(/&/g, '&amp;')"
            ".replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\"/g, '&quot;'); }",
            "function icon() { return ''; }",
            js_function("watchdogState"),
            js_function("watchdogStatusText"),
            js_function("watchdogCard"),
            js_function("bkWatchdogBadge"),
            "bkWatchdogBadge();",
            "process.stdout.write(JSON.stringify({ html: watchdogCard(), badge: badge, label: label.textContent,"
            " text: watchdogStatusText(BK.health.watchdog), none: watchdogStatusText(null) }));",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.js"
            path.write_text("\n".join(lines), encoding="utf-8")
            done = subprocess.run([NODE, str(path)], capture_output=True, timeout=60)
        if done.returncode != 0:
            raise AssertionError(done.stderr.decode("utf-8", "replace"))
        return json.loads(done.stdout.decode("utf-8"))

    def test_clear_card(self):
        out = self.render({"watchdog": {"enabled": True, "count": 0, "summary": "이상 없음",
                                        "staleMin": 30, "cooldownMin": 60,
                                        "lastTickAt": "2026-12-18T09:00:00+09:00",
                                        "lastOkAt": "2026-12-18T09:00:00+09:00", "issues": []}})
        html = out["html"]
        self.assertIn('id="watchdog-card"', html)
        self.assertIn('aria-checked="true"', html)
        self.assertIn("wd-clear", html)
        self.assertIn("09:00", html)
        self.assertEqual(out["text"], "이상 없음 · 마지막 점검 09:00")
        self.assertEqual(out["label"], "감시 정상")

    def test_badge_and_card_use_same_review_summary(self):
        reviews = [{"key": "room:r%d" % n, "kind": "room", "stepStatus": "review",
                    "detail": "25시간째 승인 대기"} for n in (1, 2)]
        waiting = {"key": "room:r3", "kind": "room", "stepStatus": "waiting", "detail": "40분째 답 대기"}
        for issues, expected in ((reviews, "승인 대기 2곳"), (reviews + [waiting], "멈춘 작업방 1곳 · 승인 대기 2곳")):
            with self.subTest(summary=expected):
                out = self.render({"watchdog": {**watchdog.issue_summary(issues), "enabled": True,
                                                "lastTickAt": "2026-12-18T03:05:00+09:00", "issues": issues}})
                self.assertEqual(out["label"], expected)
                self.assertEqual(out["badge"]["data-state"], "warn")
                self.assertEqual(out["badge"]["aria-label"], "자동 감시: %d건 — %s" % (len(issues), expected))
                self.assertEqual(out["badge"]["title"], expected + " · 마지막 점검 03:05")
                self.assertIn(expected, out["html"])

    def test_card_lists_room_and_connection_issues(self):
        out = self.render({"watchdog": {"enabled": True, "count": 2, "summary": "승인 대기 1곳 · 연결 오류 1곳",
                                        "staleMin": 45, "cooldownMin": 90, "watchKakaobotOff": True,
                                        "lastTickAt": "2026-12-18T09:10:00+09:00",
                                        "issues": [
                                            {"key": "room:r7", "kind": "room", "label": "작업방 r7 · 2단계 검토",
                                             "detail": "47분째 승인 대기", "step": 2, "stepName": "검토"},
                                            {"key": "conn:pickle-drive", "kind": "connection",
                                             "label": "피클 드라이브", "detail": "폴더 없음"}]}})
        html = out["html"]
        self.assertIn("wd-item", html)
        self.assertIn("작업방 r7", html)
        self.assertIn("47분째 승인 대기", html)
        self.assertIn("피클 드라이브", html)
        self.assertIn('<option value="45" selected>', html)
        self.assertIn('<option value="90" selected>', html)
        self.assertEqual(html.count('aria-checked="true"'), 2)   # 감시 켜짐 · 카톡봇 꺼짐 알림 켜짐
        self.assertIn("승인 대기 1곳 · 연결 오류 1곳", out["text"])

    def test_card_shows_rate_limit_and_quiet_hours(self):
        out = self.render({"watchdog": {"enabled": True, "count": 0, "summary": "이상 없음",
                                        "staleMin": 30, "cooldownMin": 60, "maxPerHour": 5,
                                        "quietOn": True, "quietStart": "22:00", "quietEnd": "06:30",
                                        "quietDefault": {"start": "23:00", "end": "07:00"},
                                        "quietNow": True, "quietHeld": 2, "queuedCount": 1,
                                        "lastTickAt": "2026-12-18T23:40:00+09:00", "issues": []}})
        html = out["html"]
        self.assertIn('data-act="watchdog-max"', html)
        self.assertIn('<option value="5" selected>', html)
        self.assertIn('data-act="watchdog-quiet"', html)
        self.assertIn('<option value="22:00" selected>', html)
        self.assertIn('<option value="06:30" selected>', html)
        self.assertIn("밤 쉬는 시간입니다", html)
        self.assertIn("모아 둔 알림 2건", html)
        self.assertIn("아직 가지 않은 알림", html)
        self.assertEqual(html.count('aria-checked="true"'), 2)   # 감시 켜짐 · 밤에는 조용히

    def test_pickle_threshold_and_streak_render_and_post(self):
        html = self.render({"watchdog": {"enabled": True, "pickleStaleMin": 215, "alertStreak": 4}},
                           more=True)["html"]
        self.assertIn('피클 답 대기 <b>215분</b>', html)
        self.assertIn('첫 알림 <b>연속 4회</b>', html)
        self.assertRegex(html, r'data-act="watchdog-pickle-stale"[^>]*>(?:<option[^>]*>[^<]*</option>)*'
                               r'<option value="215" selected>215분</option>')
        self.assertRegex(html, r'data-act="watchdog-alert-streak"[^>]*>(?:<option[^>]*>[^<]*</option>)*'
                               r'<option value="4" selected>4회</option>')
        handler = APP[APP.index("    var wdNumberFields"):APP.index("    if (act === 'watchdog-max'")]
        script = ("var posted = []; function bkWatchdogPost(body) { posted.push(body); }"
                  "function change(act, t) {" + handler + "}"
                  "change('watchdog-pickle-stale', { value: '215' });"
                  "change('watchdog-alert-streak', { value: '4' });"
                  "process.stdout.write(JSON.stringify(posted));")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "change.js"
            path.write_text(script, encoding="utf-8")
            posted = json.loads(subprocess.check_output([NODE, str(path)], timeout=60))
        self.assertEqual(posted, [{"pickleStaleMin": 215}, {"alertStreak": 4}])

    def test_off_and_static_cards(self):
        out = self.render({"watchdog": {"enabled": False, "count": 0, "issues": [], "staleMin": 30,
                                        "cooldownMin": 60}})
        self.assertIn('aria-checked="false"', out["html"])
        self.assertIn("감시가 꺼져 있어", out["html"])
        self.assertEqual(out["text"], "꺼짐")
        out = self.render({"watchdog": None}, state="static")
        self.assertIn("server.py 를 켜면 자동 감시", out["html"])
        self.assertEqual(out["none"], "서버를 켜면 쓸 수 있어요")

    def test_details_are_collapsed_by_default_and_toggle_opens_them(self):
        w = {"watchdog": {"enabled": True, "count": 0, "summary": "이상 없음",
                          "staleMin": 30, "cooldownMin": 60, "maxPerHour": 3,
                          "quietOn": True, "quietStart": "23:00", "quietEnd": "07:00",
                          "lastTickAt": "2026-12-18T09:00:00+09:00", "issues": []}}
        out = self.render(w)
        html = out["html"]
        self.assertIn('data-act="watchdog-more"', html)
        self.assertIn('aria-expanded="false"', html)
        self.assertIn('id="wd-details" class="wd-details" hidden', html)
        self.assertIn("세부 설정 펼치기", html)
        self.assertIn("현재 기준 — 답 · 승인 대기 <b>30분</b> · 피클 답 대기 <b>180분</b> · 첫 알림 <b>연속 3회</b>"
                      " · 같은 문제 다시 알림 <b>60분</b> · 한 시간 <b>3건</b> · 밤 <b>23:00~07:00 조용히</b>", html)
        # 펼치면 세부 설정이 보입니다
        opened = self.render(w, more=True)["html"]
        self.assertIn('aria-expanded="true"', opened)
        self.assertNotIn('id="wd-details" class="wd-details" hidden', opened)
        self.assertIn("세부 설정 접기", opened)
        self.assertIn('data-act="watchdog-stale"', opened)
        self.assertIn('aria-checked="true"', opened)         # 감시 · 밤에는 조용히 · 조용한 시간까지


class MoreToggleWiringTest(unittest.TestCase):
    def test_more_button_is_wired(self):
        self.assertIn('data-act="watchdog-more"', APP)
        self.assertIn("case 'watchdog-more': bkWatchdogMore(); break;", APP)
        self.assertIn("function bkWatchdogMore()", APP)
        self.assertIn("watchdogMore: false", APP)


if __name__ == "__main__":
    unittest.main()
