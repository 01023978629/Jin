#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin 자동 감시(scripts/watchdog.py) 검사 — 계획 2차.

1) 설정 기본값은 켜짐 · 30분 · 쿨다운 60분 · 60초마다, 값이 틀리면 WatchdogError.
2) 일시 정지가 아닌 작업방이 기준 시간 넘게 그대로면 잡고, 방금 움직인 방 · 일시 정지 · 중단 · 완료는 뺍니다.
3) 기준 시간을 바꾸면 그 값으로 셉니다.
4) 켜 둔 연결(피클 드라이브 · 휴대폰 공기계 · 텔레그램 · 카톡봇)의 오류만 잡고, 꺼 둔 기능은 오탐하지 않습니다.
5) 같은 문제는 쿨다운 안에서 다시 알리지 않고, 쿨다운이 지나면 한 번 더 알립니다.
6) 문제가 풀리면 기록을 지우고, 다시 생기면 바로 알립니다. 카톡봇 폴더가 없으면 pending 으로 두었다가 다시 넣습니다.
7) 알림 · 상태에 방 제목 · 전화번호 · 동·호수 · 경로가 실리지 않습니다.
8) 카톡 알림은 기존 요청 큐(kakaobot_notify)의 notify 한 장으로 들어가고, 같은 key 는 한 번만 씁니다.
9) 서버: /api/health 의 watchdog · GET/POST /api/watchdog(설정 · 지금 점검 · 꺼짐) · 설정 파일 정적 차단.
10) 화면: 설정 카드와 상단 배지가 상태에 맞게 그려집니다(node).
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import kakaobot_notify     # noqa: E402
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
        self.now = time.time()

    # ── 도우미 ──
    def room(self, agent="pickle1", title="시험 작업", approval="each"):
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
        return sorted(p.name for p in (self.kakao / "data" / "requests").glob("*.json"))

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
        self.assertIs(st["watchKakaobotOff"], False)  # 꺼진 카톡봇을 오탐하지 않게 기본 꺼짐
        status = self.wd.status()
        self.assertEqual(status["count"], 0)
        self.assertEqual(status["summary"], "이상 없음")
        self.assertEqual(status["lastTickAt"], "")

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
        self.assertEqual(self.wd.settings()["staleMin"], 30)      # 하나도 저장되지 않았습니다


class StaleRoomTest(Base):
    def test_fresh_room_is_not_reported(self):
        self.room()
        res = self.wd.tick(self.now)
        self.assertEqual(res["issues"], [])
        self.assertEqual(self.notices(), [])

    def test_old_room_waiting_is_reported_once(self):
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

    def test_threshold_follows_setting(self):
        room = self.room()
        self.age_room(room["id"], 10)
        self.assertEqual([i for i in self.wd.tick(self.now)["issues"] if i["kind"] == "room"], [])
        self.wd.update_settings(stale_min=5)
        res = self.wd.tick(self.now)
        self.assertEqual(len([i for i in res["issues"] if i["kind"] == "room"]), 1)

    def test_watch_rooms_hides_titles(self):
        room = self.room(title="둔산동 수정타운 15동 604호 배관")
        items = self.store.watch_rooms()
        self.assertEqual(len(items), 1)
        self.assertNotIn("604", json.dumps(items, ensure_ascii=False))
        self.assertEqual(items[0]["id"], room["id"])
        self.assertTrue(items[0]["lastAt"])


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
        self.wd = self.watch(drive=Fake({"enabled": True, "ready": False, "folderError": "폴더 없음"}))

    def test_same_problem_is_not_repeated_within_cooldown(self):
        self.assertEqual(self.wd.tick(self.now)["notified"], 1)
        self.assertEqual(len(self.notices()), 1)
        self.assertEqual(self.wd.tick(self.now + 5 * 60)["notified"], 0)
        self.assertEqual(self.wd.tick(self.now + 59 * 60)["notified"], 0)
        self.assertEqual(len(self.notices()), 1)
        self.assertEqual(self.wd.tick(self.now + 61 * 60)["notified"], 1)   # 쿨다운이 지나 한 번 더
        self.assertEqual(len(self.notices()), 2)

    def test_resolved_problem_clears_state_and_alerts_again(self):
        self.wd.tick(self.now)
        self.assertEqual(len(self.wd.state()["alerts"]), 1)
        self.wd.drive = Fake({"enabled": True, "ready": True, "lastError": ""})
        res = self.wd.tick(self.now + 60)
        self.assertEqual(res["resolved"], ["conn:pickle-drive"])
        self.assertEqual(res["issues"], [])
        self.assertEqual(self.wd.state()["alerts"], {})
        self.assertTrue(self.wd.state()["lastOkAt"])
        self.wd.drive = Fake({"enabled": True, "ready": False, "folderError": "폴더 없음"})
        self.assertEqual(self.wd.tick(self.now + 120)["notified"], 1)       # 다시 생기면 바로
        self.assertEqual(len(self.notices()), 2)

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


class AlertTextTest(Base):
    def test_room_alert_carries_no_personal_data(self):
        room = self.room(title="둔산동 수정타운 15동 604호 배관 010-1234-5678")
        self.age_room(room["id"], 45)
        issue = self.wd.tick(self.now)["issues"][0]
        text = watchdog.alert_text(issue)
        self.assertIn(room["id"], text)
        self.assertIn("45분", text)
        for bad in ("604", "010", "1234", "수정타운", "둔산동"):
            self.assertNotIn(bad, text)
        self.assertLessEqual(len(text), watchdog.ALERT_MAX)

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
        self.assertTrue(Path(out["file"]).name.startswith("pickle1-notice-"))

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

    def test_save_settings_and_reject_bad_values(self):
        status, doc = self.srv.json("/api/watchdog", "POST", {"staleMin": 45, "cooldownMin": 90})
        self.assertEqual(status, 200)
        self.assertEqual(doc["watchdog"]["staleMin"], 45)
        self.assertEqual(doc["watchdog"]["cooldownMin"], 90)
        status, doc = self.srv.json("/api/watchdog", "POST", {"staleMin": 2})
        self.assertEqual(status, 400)
        self.assertEqual(doc["error"], "bad_staleMin")
        self.assertEqual(doc["watchdog"]["staleMin"], 45)      # 틀린 값은 저장되지 않습니다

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

    def render(self, health, state="server"):
        lines = [
            "var BK = { state: %s, watchdogBusy: false, health: %s };"
            % (json.dumps(state), json.dumps(health, ensure_ascii=False)),
            "function viewOnly() { return false; }",
            "function el() { return null; }",
            "function esc(v) { return String(v == null ? '' : v).replace(/&/g, '&amp;')"
            ".replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\"/g, '&quot;'); }",
            "function icon() { return ''; }",
            js_function("watchdogState"),
            js_function("watchdogStatusText"),
            js_function("watchdogCard"),
            "process.stdout.write(JSON.stringify({ html: watchdogCard(),"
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

    def test_card_lists_room_and_connection_issues(self):
        out = self.render({"watchdog": {"enabled": True, "count": 2, "summary": "멈춘 작업방 1곳 · 연결 오류 1곳",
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
        self.assertIn("멈춘 작업방 1곳 · 연결 오류 1곳", out["text"])

    def test_off_and_static_cards(self):
        out = self.render({"watchdog": {"enabled": False, "count": 0, "issues": [], "staleMin": 30,
                                        "cooldownMin": 60}})
        self.assertIn('aria-checked="false"', out["html"])
        self.assertIn("감시가 꺼져 있어", out["html"])
        self.assertEqual(out["text"], "꺼짐")
        out = self.render({"watchdog": None}, state="static")
        self.assertIn("server.py 를 켜면 자동 감시", out["html"])
        self.assertEqual(out["none"], "서버를 켜면 쓸 수 있어요")


if __name__ == "__main__":
    unittest.main()
