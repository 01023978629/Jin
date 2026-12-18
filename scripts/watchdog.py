#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin — 멈춘 작업방 · 연결 오류를 스스로 살펴 카톡으로 한 번씩 알립니다 (계획 2차).

24시 엔진은 지시를 돌리고 작업방은 답을 기다리지만, **사람이 답을 안 보거나 연결이 끊긴 채로
조용히 멈춰 있는 일**은 아무도 알려 주지 않았습니다. 이 모듈이 그 두 가지만 지켜봅니다.

감시하는 것
  · **멈춘 작업방** — 일시 정지(paused)가 아닌 진행 중(running) 방이 답 · 승인을 기다리는 단계에서
    기준 시간(기본 30분) 넘게 아무 움직임이 없을 때. 마지막 움직임은 활동 · 메시지 · 답 · 단계 시작/완료
    기록 중 가장 늦은 것입니다.
  · **연결 오류** — 켜 둔 연결만 봅니다. 꺼 둔 기능은 오류가 아닙니다(오탐 방지).
    - 피클 드라이브(rooms_drive): 켜져 있는데 폴더를 못 찾거나 쓸 수 없거나 마지막 확인이 실패
    - 휴대폰 공기계(droidpod_link): 켜져 있는데 연결이 끊겼거나 마지막 확인이 실패
    - 텔레그램 중계(rooms_telegram): 토큰이 있는데 중계 오류 · 보내지 못한 휴대폰이 있을 때
    - 카톡봇(kakaobot_status): 멈춤(pause.json)이 아닌데 방 읽기 오류 · 사진 작업 실패가 있을 때.
      '꺼져 있음' 은 기본으로 알리지 않습니다(PC 를 끄면 봇도 꺼지는 것이 정상) — 설정에서 켜면 알립니다.

알림 · 기록
  · 같은 방 · 같은 연결로 매 점검마다 울리지 않게 쿨다운(기본 60분)을 두고, 문제가 풀리면 그 기록을 지웁니다.
  · 카톡은 기존 요청 큐(`scripts/kakaobot_notify.py`)로 '나와의 채팅'에 한 줄 남깁니다(폴더가 없으면 조용히 넘어감).
  · 상태는 `data/watchdog-state.json`, 설정은 `data/watchdog.json` 에 둡니다(둘 다 Git 제외 · 정적 서빙 차단).
  · 알림 · 상태 · 로그에 **고객 이름 · 동·호수 · 전화번호를 넣지 않습니다.** 방은 id 와 단계 이름으로만 부릅니다
    (방 제목에 현장 주소가 들어갈 수 있어 제목은 알림에 싣지 않습니다). 연결 오류 글은 경로 · 주소를 가립니다.

표준 라이브러리만 씁니다. 밖으로 나가는 통신은 없습니다(같은 PC 의 폴더에 파일만 씁니다).

    python scripts/watchdog.py            # 한 번 살펴보고 사람이 읽는 줄글
    python scripts/watchdog.py --json     # 수집기 · 진단이 읽는 JSON
    python scripts/watchdog.py --tick     # 한 번 살펴 알림까지(서버가 도는 것과 같은 일)
"""

import argparse
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:              # 같은 폴더 모듈(kakaobot_notify · kakaobot_status)
    sys.path.insert(0, str(SCRIPTS))

try:
    import kakaobot_notify                    # 카톡봇 요청 폴더에 notify 한 장
except Exception:                             # noqa: BLE001 — 알림 모듈이 없어도 감시는 돕니다
    kakaobot_notify = None

KST = timezone(timedelta(hours=9))

SETTINGS_NAME = "watchdog.json"
STATE_NAME = "watchdog-state.json"
SCHEMA_SETTINGS = "jin-watchdog/1"
SCHEMA_STATE = "jin-watchdog-state/1"

DEFAULT_STALE_MIN = 30                        # 이만큼 움직임이 없으면 '멈춤'
STALE_MIN_MIN, STALE_MIN_MAX = 5, 720
DEFAULT_COOLDOWN_MIN = 60                     # 같은 문제를 다시 알리기까지
COOLDOWN_MIN_MIN, COOLDOWN_MIN_MAX = 5, 1440
DEFAULT_POLL_SEC = 60                         # 점검 주기(초)
POLL_MIN, POLL_MAX = 30, 3600
RETRY_SEC = 60                                # 카톡을 못 넣었을 때 다시 시도하는 간격(초)
ALERT_MAX = 300                               # 카톡 한 줄 길이
DETAIL_MAX = 160
KEEP_ALERTS = 200

ROOM_ACTIVE = ("waiting", "review")           # 답을 기다리거나 승인을 기다리는 단계
STEP_WORD = {"waiting": "답 대기", "review": "승인 대기"}

# 연결 이름 — 화면 · 알림에 그대로 쓰는 짧은 이름
CONN_LABEL = {"pickle-drive": "피클 드라이브", "droidpod": "휴대폰 공기계",
              "telegram": "텔레그램 중계", "kakaobot": "카톡봇"}

_PATH_RE = re.compile(r"(?:[A-Za-z]:\\[^\s]*|/(?:Users|home|tmp|var|private|root)/[^\s]*)")
_URL_RE = re.compile(r"https?://\S+")
_DIGITS_RE = re.compile(r"\d{4,}")


class WatchdogError(ValueError):
    """화면 · API 로 그대로 돌려줄 오류 (설정 값이 틀렸을 때)."""

    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def now_iso(now=None):
    dt = datetime.fromtimestamp(float(now), KST) if now is not None else datetime.now(KST)
    return dt.isoformat(timespec="seconds")


def parse_iso(value):
    """ISO 글자 → 초(에폭). 못 읽으면 None. 시간대가 없으면 한국 시간으로 봅니다."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.timestamp()


def clean_detail(text, limit=DETAIL_MAX):
    """알림 · 상태에 싣는 한 줄 — 줄바꿈을 합치고, 경로 · 주소는 가립니다(이 PC 사정을 밖으로 내보내지 않게)."""
    t = " ".join(str(text or "").split())
    t = _URL_RE.sub("(주소 가림)", t)
    t = _PATH_RE.sub("(경로 가림)", t)
    return t[:limit]


def _josa(word, with_final, without_final):
    """받침에 맞는 조사 — "작업방 r1" → "작업방 r1이", "검토" → "검토가" (rooms.py 의 josa 와 같은 규칙)."""
    word = str(word or "")
    last = word.strip()[-1:]
    if "가" <= last <= "힣":
        final = (ord(last) - 0xAC00) % 28 != 0
    elif last.isdigit():
        final = last in "013678"
    else:
        return "%s(%s)" % (with_final, without_final)
    return with_final if final else without_final


def span_text(minutes):
    """'47분' · '2시간 5분' — 멈춰 있는 시간을 사람이 읽는 꼴로."""
    minutes = max(0, int(minutes))
    if minutes < 60:
        return "%d분" % minutes
    hours, rest = divmod(minutes, 60)
    return "%d시간 %d분" % (hours, rest) if rest else "%d시간" % hours


def _int(value, default, low, high, name):
    if value is None:
        return default
    if type(value) is bool:
        raise WatchdogError("bad_" + name, "%s 값이 올바르지 않습니다" % name)
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise WatchdogError("bad_" + name, "%s 은(는) 숫자로 보내 주세요" % name)
    if not low <= n <= high:
        raise WatchdogError("bad_" + name, "%s 은(는) %d~%d 사이여야 합니다" % (name, low, high))
    return n


# ── 감지 — 방 ────────────────────────────────────────────────────────────────
def room_issue(item, now, stale_sec):
    """방 하나가 기준 시간 넘게 멈춰 있으면 알림 한 건, 아니면 None.

    item 은 `rooms.RoomStore.watch_rooms()` 가 주는 요약(id · status · step · stepName · stepStatus · lastAt)."""
    if not isinstance(item, dict) or item.get("status") != "running":
        return None                            # 일시 정지 · 중단 · 완료는 멈춘 것이 아닙니다
    if item.get("stepStatus") not in ROOM_ACTIVE:
        return None
    last = parse_iso(item.get("lastAt"))
    if last is None:
        return None
    idle = float(now) - last
    if idle < stale_sec:
        return None
    minutes = int(idle // 60)
    step_no = item.get("step")
    step_name = str(item.get("stepName") or "").strip()
    label = "작업방 %s" % item.get("id", "")
    if step_no:
        label += " · %d단계%s" % (step_no, (" " + step_name) if step_name else "")
    return {"key": "room:%s" % item.get("id", ""), "kind": "room", "label": label,
            "detail": "%s째 %s" % (span_text(minutes), STEP_WORD.get(item.get("stepStatus"), "그대로")),
            "idleMin": minutes, "step": step_no, "stepName": step_name,
            "stepStatus": item.get("stepStatus"), "since": item.get("lastAt") or ""}


def stale_rooms(items, now, stale_sec):
    """멈춘 작업방 목록 — 오래 멈춘 것부터."""
    out = [x for x in (room_issue(i, now, stale_sec) for i in (items or [])) if x]
    out.sort(key=lambda x: x.get("idleMin") or 0, reverse=True)
    return out


# ── 감지 — 연결 ──────────────────────────────────────────────────────────────
def _conn(name, detail):
    return {"key": "conn:%s" % name, "kind": "connection", "label": CONN_LABEL.get(name, name),
            "detail": clean_detail(detail) or "확인이 필요합니다", "since": ""}


def drive_issue(status):
    """피클 드라이브 — 켜 둔 경우에만 봅니다. 꺼 두었거나 모듈이 없으면 None."""
    if not isinstance(status, dict) or status.get("enabled") is not True:
        return None
    if status.get("ready") is not True:
        return _conn("pickle-drive", status.get("folderError") or "드라이브 폴더를 쓸 수 없습니다")
    err = status.get("lastError")
    if err:
        return _conn("pickle-drive", err)
    return None


def droidpod_issue(status):
    """휴대폰 공기계 — 켜 둔 경우에만. 연결이 끊겼거나 마지막 확인이 실패하면 알립니다."""
    if not isinstance(status, dict) or status.get("enabled") is not True:
        return None
    if status.get("paired") is not True:
        return _conn("droidpod", "휴대폰과 연결이 끊겼습니다 — 휴대폰 DroidPod 앱에서 다시 연결해 주세요")
    err = status.get("lastError")
    if err:
        return _conn("droidpod", err)
    return None


def telegram_issue(status):
    """텔레그램 중계 — 봇 토큰이 있을 때만. 중계 오류 · 보내지 못한 휴대폰을 봅니다(이름은 싣지 않음)."""
    if not isinstance(status, dict) or not status.get("configured"):
        return None
    err = status.get("lastError")
    if err:
        return _conn("telegram", err)
    chats = [c for c in (status.get("chats") or []) if isinstance(c, dict) and c.get("sendError")]
    if chats:
        return _conn("telegram", "휴대폰 %d곳에 보내지 못했습니다 — %s" % (len(chats), chats[0].get("sendError")))
    return None


def kakaobot_issue(status, watch_off=False):
    """카톡봇 — 찾았고 멈춤 중이 아닐 때만 봅니다.

    '꺼져 있음' 은 PC 를 끄면 함께 꺼지는 것이 정상이라 기본으로는 알리지 않고,
    설정(watchKakaobotOff)을 켠 경우에만 알립니다."""
    if not isinstance(status, dict) or not status.get("found"):
        return None
    if status.get("paused"):
        return None                            # pause.json 으로 일부러 멈춘 것
    state = status.get("state")
    jobs = status.get("photoJobs") or {}
    if state == "off":
        if watch_off:
            return _conn("kakaobot", "꺼져 있습니다 — 켜야 사진 저장 · 알림이 돕니다")
        return None
    if status.get("roomsErr"):
        return _conn("kakaobot", "방 %d곳을 읽지 못했습니다" % int(status.get("roomsErr") or 0))
    if jobs.get("failed"):
        return _conn("kakaobot", "사진 작업 실패 %d건" % int(jobs.get("failed") or 0))
    if state == "check":
        return _conn("kakaobot", status.get("label") or "상태를 읽지 못했습니다")
    return None


def connection_issues(drive=None, droidpod=None, telegram=None, kakaobot=None, watch_kakaobot_off=False):
    """켜 둔 연결의 문제만 모읍니다 — 꺼 둔 기능은 오류로 세지 않습니다(오탐 방지)."""
    out = []
    for issue in (drive_issue(drive), droidpod_issue(droidpod), telegram_issue(telegram),
                  kakaobot_issue(kakaobot, watch_kakaobot_off)):
        if issue:
            out.append(issue)
    return out


# ── 알림 글 ─────────────────────────────────────────────────────────────────
def alert_text(issue):
    """카톡 '나와의 채팅' 에 남길 한 줄 — 방 제목 · 고객 정보 없이 id · 단계 · 연결 이름만."""
    if issue.get("kind") == "room":
        label = issue.get("label") or "작업방"
        head = "Jin 자동 감시 — %s%s %s 그대로예요 (%s)." % (
            label, _josa(label, "이", "가"), span_text(issue.get("idleMin") or 0),
            STEP_WORD.get(issue.get("stepStatus"), "대기"))
        tail = "Jin 화면 → 작업방에서 확인해 주세요."
    else:
        head = "Jin 자동 감시 — %s 연결에 문제가 있어요." % issue.get("label", "연결")
        tail = issue.get("detail", "")
    return ("%s\n%s" % (head, tail))[:ALERT_MAX]


def summary_text(rooms=0, connections=0):
    bits = []
    if rooms:
        bits.append("멈춘 작업방 %d곳" % rooms)
    if connections:
        bits.append("연결 오류 %d곳" % connections)
    return " · ".join(bits) if bits else "이상 없음"


# ── 감시 본체 ───────────────────────────────────────────────────────────────
class Watchdog:
    """설정 · 상태 · 한 번 점검(tick) · 백그라운드 스레드(run_forever).

    rooms · drive · droidpod · telegram 은 각 모듈의 객체이고, 시험에서는 None 이거나 가짜를 넣습니다.
    kakaobot 은 카톡봇 상태 요약을 돌려주는 함수(기본: scripts/kakaobot_status.py 의 summarize)."""

    def __init__(self, data_dir, rooms=None, drive=None, droidpod=None, telegram=None,
                 kakaobot=None, notify_dirs=None, log=None, errlog=None, clock=time.time):
        self.data = Path(data_dir)
        self.rooms = rooms
        self.drive = drive
        self.droidpod = droidpod
        self.telegram = telegram
        self.kakaobot = kakaobot
        self.notify_dirs = notify_dirs         # None 이면 kakaobot_notify 가 폴더를 찾습니다(시험용)
        self.log_fn = log                 # 실행 로그 한 줄 (문제가 풀렸다 · 알림을 넣었다)
        self.errlog = errlog              # 오류 한 줄 (없으면 log_fn 으로)
        self.clock = clock
        self.lock = threading.RLock()
        self._said = set()                # 같은 오류를 매 점검마다 남기지 않게
        self.settings_file = self.data / SETTINGS_NAME
        self.state_file = self.data / STATE_NAME

    # ── 설정 ──
    @staticmethod
    def _defaults():
        return {"schema": SCHEMA_SETTINGS, "enabled": True, "staleMin": DEFAULT_STALE_MIN,
                "cooldownMin": DEFAULT_COOLDOWN_MIN, "pollSec": DEFAULT_POLL_SEC,
                "watchKakaobotOff": False, "savedAt": ""}

    def settings(self):
        with self.lock:
            out = self._defaults()
            try:
                with open(self.settings_file, encoding="utf-8") as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                return out                     # 없는 · 깨진 설정은 기본값 (서버는 그대로 돕니다)
            if not isinstance(doc, dict):
                return out
            if doc.get("enabled") is False:
                out["enabled"] = False         # 기본이 켜짐이라, 꺼짐은 적혀 있을 때만
            if doc.get("watchKakaobotOff") is True:
                out["watchKakaobotOff"] = True
            for key, default, low, high in (("staleMin", DEFAULT_STALE_MIN, STALE_MIN_MIN, STALE_MIN_MAX),
                                            ("cooldownMin", DEFAULT_COOLDOWN_MIN, COOLDOWN_MIN_MIN, COOLDOWN_MIN_MAX),
                                            ("pollSec", DEFAULT_POLL_SEC, POLL_MIN, POLL_MAX)):
                try:
                    out[key] = max(low, min(high, int(doc.get(key, default))))
                except (TypeError, ValueError):
                    out[key] = default
            if isinstance(doc.get("savedAt"), str):
                out["savedAt"] = doc["savedAt"]
            return out

    def _save_settings(self, doc):
        doc = dict(doc)
        doc["schema"] = SCHEMA_SETTINGS
        doc["savedAt"] = now_iso(self.clock())
        self.data.mkdir(parents=True, exist_ok=True)
        tmp = self.settings_file.with_name(self.settings_file.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, self.settings_file)

    def update_settings(self, enabled=None, stale_min=None, cooldown_min=None, poll_sec=None,
                        watch_kakaobot_off=None):
        """감시 설정을 바꿉니다 — 값이 틀리면 WatchdogError. 바뀐 설정을 돌려줍니다."""
        with self.lock:
            doc = dict(self.settings())
            if enabled is not None:
                if type(enabled) is not bool:
                    raise WatchdogError("bad_enabled", "켜기 값은 true 또는 false 여야 합니다")
                doc["enabled"] = enabled
            if watch_kakaobot_off is not None:
                if type(watch_kakaobot_off) is not bool:
                    raise WatchdogError("bad_off_alert", "카톡봇 꺼짐 알림 값은 true 또는 false 여야 합니다")
                doc["watchKakaobotOff"] = watch_kakaobot_off
            doc["staleMin"] = _int(stale_min, doc["staleMin"], STALE_MIN_MIN, STALE_MIN_MAX, "staleMin")
            doc["cooldownMin"] = _int(cooldown_min, doc["cooldownMin"], COOLDOWN_MIN_MIN, COOLDOWN_MIN_MAX,
                                      "cooldownMin")
            doc["pollSec"] = _int(poll_sec, doc["pollSec"], POLL_MIN, POLL_MAX, "pollSec")
            self._save_settings(doc)
            return self.settings()

    # ── 상태 파일 ──
    def state(self):
        with self.lock:
            try:
                with open(self.state_file, encoding="utf-8") as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                doc = {}
            if not isinstance(doc, dict):
                doc = {}
            if not isinstance(doc.get("alerts"), dict):
                doc["alerts"] = {}
            if not isinstance(doc.get("issues"), list):
                doc["issues"] = []
            return doc

    def _save_state(self, doc):
        with self.lock:
            doc = dict(doc)
            doc["schema"] = SCHEMA_STATE
            alerts = doc.get("alerts") if isinstance(doc.get("alerts"), dict) else {}
            if len(alerts) > KEEP_ALERTS:      # 오래된 것부터 — 알림 키는 문제마다 하나라 이만큼 쌓이지 않습니다
                for old in list(alerts)[: len(alerts) - KEEP_ALERTS]:
                    alerts.pop(old, None)
            doc["alerts"] = alerts
            doc["updatedAt"] = now_iso(self.clock())
            self.data.mkdir(parents=True, exist_ok=True)
            tmp = self.state_file.with_name(self.state_file.name + ".tmp")
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(doc, f, ensure_ascii=False, indent=1)
                f.write("\n")
            os.replace(tmp, self.state_file)

    # ── 살펴보기 ──
    def _kakaobot_summary(self):
        if self.kakaobot is not None:
            return self.kakaobot() if callable(self.kakaobot) else self.kakaobot
        try:
            import kakaobot_status
            return kakaobot_status.summarize()
        except Exception as e:                 # noqa: BLE001 — 봇 상태를 못 읽어도 감시는 계속
            self._log_once("카톡봇 상태를 읽지 못했어요 (%s)" % type(e).__name__)
            return None

    def _safe_status(self, obj, name):
        if obj is None:
            return None
        try:
            return obj.status()
        except Exception as e:                 # noqa: BLE001 — 한 연결이 터져도 나머지를 봅니다
            self._log_once("%s 상태를 읽지 못했어요 (%s)" % (name, type(e).__name__))
            return None

    def scan(self, now=None):
        """지금의 문제 목록 (기록 · 알림은 하지 않습니다)."""
        now = float(self.clock() if now is None else now)
        st = self.settings()
        issues = []
        items = None
        if self.rooms is not None:
            try:
                items = self.rooms.watch_rooms()
            except Exception as e:             # noqa: BLE001 — rooms.json 이 깨져도 서버는 그대로
                self._log_once("작업방 상태를 읽지 못해 멈춘 방을 보지 못했어요 (%s)" % type(e).__name__)
        if items is not None:
            issues += stale_rooms(items, now, st["staleMin"] * 60)
        issues += connection_issues(
            drive=self._safe_status(self.drive, "피클 드라이브"),
            droidpod=self._safe_status(self.droidpod, "휴대폰 공기계"),
            telegram=self._safe_status(self.telegram, "텔레그램"),
            kakaobot=self._kakaobot_summary(),
            watch_kakaobot_off=st["watchKakaobotOff"],
        )
        return issues

    def tick(self, now=None):
        """한 번 점검 — 문제를 기록하고, 새 문제나 쿨다운이 지난 문제를 카톡으로 알립니다.

        돌려주는 값: {'at','enabled','issues','notified','pending','resolved','skipped'}"""
        now = float(self.clock() if now is None else now)
        st = self.settings()
        res = {"at": now_iso(now), "enabled": st["enabled"] is True, "issues": [], "notified": 0,
               "pending": 0, "resolved": [], "skipped": ""}
        with self.lock:
            doc = self.state()
            if not res["enabled"]:
                # 꺼 두었으면 알림도 상태도 건드리지 않습니다. 화면에 보여 줄 지금 모습만 새로 담습니다.
                issues = self.scan(now)
                res["issues"] = issues
                res["skipped"] = "off"
                doc["issues"] = issues
                doc["lastTickAt"] = res["at"]
                self._save_state(doc)
                return res

            issues = self.scan(now)
            res["issues"] = issues
            alerts = doc["alerts"]
            cooldown = st["cooldownMin"] * 60
            seen = set()
            for issue in issues:
                key = issue["key"]
                seen.add(key)
                have = alerts.get(key) if isinstance(alerts.get(key), dict) else None
                is_new = have is None
                if have is None:
                    have = {"kind": issue.get("kind"), "firstAt": res["at"], "count": 0,
                            "sentAt": "", "tryAt": "", "pending": False}
                    alerts[key] = have
                have["lastAt"] = res["at"]
                have["detail"] = issue.get("detail") or ""
                sent_at = parse_iso(have.get("sentAt")) if have.get("sentAt") else None
                if have.get("pending"):
                    due = now - (parse_iso(have.get("tryAt")) or 0) >= RETRY_SEC
                else:
                    due = sent_at is None or now - sent_at >= cooldown
                if not due:
                    continue
                have["count"] = int(have.get("count") or 0) + 1
                have["tryAt"] = res["at"]
                # 알림 열쇠는 '이번에 문제가 생긴 때 + 차례' — 문제가 풀렸다 다시 생기면 새 열쇠가 됩니다.
                sent = self._notify(issue, "%s-%d" % (have.get("firstAt") or res["at"], have["count"]))
                if sent.get("ok") and not sent.get("skipped"):
                    have["sentAt"] = res["at"]
                    have["pending"] = False
                    res["notified"] += 1
                elif sent.get("skipped"):
                    have["sentAt"] = res["at"]       # 이미 넣은 알림 — 다시 넣지 않습니다
                    have["pending"] = False
                else:
                    have["pending"] = True           # 카톡봇 폴더가 없다 · 못 썼다 — RETRY_SEC 뒤 다시
                    res["pending"] += 1
                    self._log_once("카톡 알림을 넣지 못했어요 (%s: %s)" % (key, sent.get("why", "")))

            resolved = sorted(k for k in alerts if k not in seen)
            for key in resolved:
                alerts.pop(key, None)
            res["resolved"] = resolved
            doc["issues"] = issues
            doc["lastTickAt"] = res["at"]
            if not issues:
                doc["lastOkAt"] = res["at"]
            self._save_state(doc)
        if res["notified"]:
            self._log("자동 감시 — 문제 %d건 · 카톡 알림 %d건" % (len(issues), res["notified"]))
        if res["resolved"]:
            self._log("자동 감시 — 풀린 문제 %d건" % len(res["resolved"]))
        return res

    def _notify(self, issue, token):
        """카톡봇 요청 폴더에 notify 한 장 — 같은 문제 · 같은 차례는 한 번만."""
        if kakaobot_notify is None:
            return {"ok": False, "why": "no_module"}
        key = "watchdog:%s:%s" % (issue.get("key", "?"), token)
        try:
            return kakaobot_notify.send_notice(self.data, alert_text(issue), key,
                                               dirs=self.notify_dirs, log=self._log_once)
        except Exception as e:                 # noqa: BLE001 — 알림 때문에 감시가 멈추지 않게
            self._log_once("카톡 알림을 넣지 못했어요 (%s)" % type(e).__name__)
            return {"ok": False, "why": "error"}

    # ── 화면 · API ──
    def status(self):
        """화면에 보여 줄 상태 — 마지막 점검 때 본 문제 목록 · 설정 · 마지막 점검 때."""
        st = self.settings()
        doc = self.state()
        issues = [i for i in (doc.get("issues") or []) if isinstance(i, dict) and i.get("key")]
        rooms = sum(1 for i in issues if i.get("kind") == "room")
        conns = len(issues) - rooms
        return {
            "enabled": st["enabled"] is True,
            "staleMin": st["staleMin"], "staleMinMin": STALE_MIN_MIN, "staleMinMax": STALE_MIN_MAX,
            "cooldownMin": st["cooldownMin"], "cooldownMinMin": COOLDOWN_MIN_MIN, "cooldownMinMax": COOLDOWN_MIN_MAX,
            "pollSec": st["pollSec"], "pollMin": POLL_MIN, "pollMax": POLL_MAX,
            "watchKakaobotOff": st["watchKakaobotOff"] is True,
            "count": len(issues), "roomCount": rooms, "connectionCount": conns,
            "summary": summary_text(rooms, conns),
            "issues": [{"key": i.get("key"), "kind": i.get("kind"), "label": i.get("label") or "",
                        "detail": i.get("detail") or "", "idleMin": i.get("idleMin"),
                        "step": i.get("step"), "stepName": i.get("stepName") or "",
                        "stepStatus": i.get("stepStatus") or ""} for i in issues],
            "lastTickAt": doc.get("lastTickAt") or "", "lastOkAt": doc.get("lastOkAt") or "",
            "alertCount": len(doc.get("alerts") or {}), "savedAt": st.get("savedAt") or "",
        }

    def detail_text(self, st=None):
        """화면 한 줄 설명."""
        st = st or self.status()
        if not st["enabled"]:
            return "꺼짐"
        bits = [st.get("summary") or "이상 없음"]
        at = (st.get("lastTickAt") or "")[11:16]
        if at:
            bits.append("마지막 점검 " + at)
        return " · ".join(bits)

    # ── 로그 ──
    def _log(self, message, error=False):
        fn = (self.errlog if error else None) or self.log_fn
        if callable(fn):
            try:
                fn(message)
            except Exception:                  # noqa: BLE001
                pass

    def _log_once(self, message):
        """같은 오류는 한 번만 — 점검마다 실행 로그를 채우지 않게."""
        if message in self._said:
            return
        self._said.add(message)
        self._log(message, error=True)


def run_forever(wd, stop_event, log=None, info=None):
    """서버 백그라운드 스레드 — 꺼 두었으면 주기만 지키며 쉽니다(켜면 다음 점검부터 돕니다).

    log(글) 은 오류를, info(제목, 덧붙임) 는 문제가 생기고 풀릴 때 실행 로그 한 줄을 남길 때 부릅니다."""
    while not stop_event.is_set():
        try:
            res = wd.tick()
            if info:
                if res.get("notified"):
                    info("자동 감시 · 카톡 알림 %d건" % res["notified"], wd.detail_text())
                elif res.get("resolved"):
                    info("자동 감시 · 풀린 문제 %d건" % len(res["resolved"]), wd.detail_text())
        except Exception as e:                 # noqa: BLE001 — 스레드가 죽지 않게
            if log:
                log(getattr(e, "message", None) or type(e).__name__)
        try:
            wait = max(POLL_MIN * 0.5, float(wd.settings()["pollSec"]))
        except Exception:                      # noqa: BLE001
            wait = float(DEFAULT_POLL_SEC)
        stop_event.wait(wait)


def main():
    from console import safe_console          # 스크립트로 띄울 때만(같은 폴더)
    safe_console()
    ap = argparse.ArgumentParser(description="Jin 자동 감시 — 멈춘 작업방 · 연결 오류")
    ap.add_argument("--json", action="store_true", help="JSON 으로 출력")
    ap.add_argument("--tick", action="store_true", help="한 번 점검하고 카톡 알림까지 넣습니다")
    ap.add_argument("--data", help="data 폴더 (기본: 저장소의 data)")
    args = ap.parse_args()
    data = Path(args.data) if args.data else SCRIPTS.parent / "data"
    rooms = drive = droidpod = telegram = None
    try:                                   # 서버와 같은 모듈을 그대로 씁니다
        import rooms as rooms_mod
        rooms = rooms_mod.RoomStore(data)
        import rooms_drive
        drive = rooms_drive.PickleDrive(data, rooms)
        import droidpod_link
        droidpod = droidpod_link.DroidPodLink(data, rooms)
        import rooms_telegram
        telegram = rooms_telegram.TelegramRelay(rooms, data)
    except Exception as e:                 # noqa: BLE001 — 하나가 없어도 나머지를 봅니다
        print("일부 모듈을 불러오지 못했습니다: %s" % e)
    wd = Watchdog(data, rooms, drive, droidpod, telegram, log=lambda m: print("[watchdog]", m))
    if args.tick:
        res = wd.tick()
        if args.json:
            print(json.dumps(res, ensure_ascii=False))
        else:
            print("점검:", wd.detail_text(), "· 알림 %d건 · 풀림 %d건" % (res["notified"], len(res["resolved"])))
        return 0
    st = wd.status()
    if args.json:
        print(json.dumps(st, ensure_ascii=False))
    else:
        print("자동 감시:", wd.detail_text(st))
        for issue in st["issues"]:
            print(" -", issue["label"], "·", issue["detail"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
