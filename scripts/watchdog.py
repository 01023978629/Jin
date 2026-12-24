#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin — 작업방의 답 · 승인 대기와 연결 오류를 살펴 카톡으로 한 번씩 알립니다 (계획 2차).

24시 엔진은 지시를 돌리고 작업방은 답을 기다리지만, **사람이 답을 안 보거나 연결이 끊긴 채로
조용히 멈춰 있는 일**은 아무도 알려 주지 않았습니다. 이 모듈이 그 두 가지만 지켜봅니다.

감시하는 것
  · **작업방** — 진행 중(running)인 방이 기준 시간(기본 30분, 피클 답 대기는 180분) 넘게
    그대로라면 답 대기는 '멈춘 작업방', 대표 승인 대기는 '승인 대기'로 표시합니다. 마지막 움직임은
    활동 · 메시지 · 답 · 단계 시작/완료 기록 중 가장 늦은 것입니다.
  · **연결 오류** — 켜 둔 연결만 봅니다. 꺼 둔 기능은 오류가 아닙니다(오탐 방지).
    - 피클 드라이브(rooms_drive): 켜져 있는데 폴더를 못 찾거나 쓸 수 없거나 마지막 확인이 실패
    - 휴대폰 공기계(droidpod_link): 켜져 있는데 연결이 끊겼거나 마지막 확인이 실패
    - 텔레그램 중계(rooms_telegram): 토큰이 있는데 중계 오류 · 보내지 못한 휴대폰이 있을 때
    - 카톡봇(kakaobot_status): 멈춤(pause.json)이 아닌데 방 읽기 오류 · 사진 작업 실패가 있을 때.
      '꺼져 있음' 은 기본으로 알리지 않습니다(PC 를 끄면 봇도 꺼지는 것이 정상) — 설정에서 켜면 알립니다.

알림 · 기록
  · 같은 문제가 연속 점검(기본 3회)에서 보이면 처음 알립니다.
  · 같은 방 · 같은 연결로 매 점검마다 울리지 않게 쿨다운(기본 60분)을 두고, **문제가 풀려도 그 기록을 쿨다운 동안
    남겨 둡니다** — 잠깐 풀렸다 다시 생기는 문제(flapping)로 같은 알림이 되풀이되지 않게 하려는 것입니다.
  · **한 시간에 알리는 양**(기본 3건, 0이면 제한 없음)과 **밤 쉬는 시간**(기본 23:00~07:00 KST)을 둡니다.
    밤 동안 생긴 알림은 보내지 않고 모아 두었다가, 쉬는 시간이 끝나면 **한 장으로 요약해** 한 번만 보냅니다.
    한 시간 상한을 넘은 알림은 버리지 않고 다음 시간으로 미룹니다.
  · 카톡은 기존 요청 큐(`scripts/kakaobot_notify.py`)로 '나와의 채팅'에 한 줄 남깁니다(폴더가 없으면 조용히 넘어감).
  · 카톡봇이 꺼져 있어 요청만 넣고 아직 가지 않은 알림은 `queued` 로 구분하고 `sent`(보냄)로 적지 않습니다.
  · 상태는 `data/watchdog-state.json`, 설정은 `data/watchdog.json` 에 둡니다(둘 다 Git 제외 · 정적 서빙 차단).
  · 알림 · 상태 · 로그에 **고객 이름 · 동·호수 · 전화번호를 넣지 않습니다.** 방은 id 와 단계 이름으로만 부르고
    (방 제목에 현장 주소가 들어갈 수 있어 제목은 알림에 싣지 않습니다), 단계 이름 · 연결 오류 글에 섞여 들어온
    전화번호 · 동·호수도 가립니다. 연결 오류 글은 경로 · 주소도 가립니다.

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
    from error_log import record_swallowed_error
except Exception:                             # noqa: BLE001 — 기록 모듈 없이도 동작
    def record_swallowed_error(where, exc):
        pass


try:
    import kakaobot_notify                    # 카톡봇 요청 폴더에 notify 한 장
except Exception as e:                             # noqa: BLE001 — 알림 모듈이 없어도 감시는 돕니다
    record_swallowed_error("watchdog.import_notify", e)
    kakaobot_notify = None

KST = timezone(timedelta(hours=9))

SETTINGS_NAME = "watchdog.json"
STATE_NAME = "watchdog-state.json"
SCHEMA_SETTINGS = "jin-watchdog/1"
SCHEMA_STATE = "jin-watchdog-state/1"

DEFAULT_STALE_MIN = 30                        # 이만큼 움직임이 없으면 '멈춤'
STALE_MIN_MIN, STALE_MIN_MAX = 5, 720
DEFAULT_PICKLE_STALE_MIN = 180
PICKLE_STALE_MIN_MIN, PICKLE_STALE_MIN_MAX = 30, 1440
DEFAULT_ALERT_STREAK = 3
ALERT_STREAK_MIN, ALERT_STREAK_MAX = 1, 10
DEFAULT_COOLDOWN_MIN = 60                     # 같은 문제를 다시 알리기까지
COOLDOWN_MIN_MIN, COOLDOWN_MIN_MAX = 5, 1440
DEFAULT_POLL_SEC = 60                         # 점검 주기(초)
POLL_MIN, POLL_MAX = 30, 3600
DEFAULT_MAX_PER_HOUR = 3                      # 한 시간에 알리는 양 (0 이면 제한 없음)
MAX_PER_HOUR_MIN, MAX_PER_HOUR_MAX = 0, 30
DEFAULT_QUIET_START, DEFAULT_QUIET_END = "23:00", "07:00"   # 밤 쉬는 시간 (KST) — 빈 값이면 쓰지 않음
RETRY_SEC = 60                                # 카톡을 못 넣었을 때 다시 시도하는 간격(초)
ALERT_MAX = 300                               # 카톡 한 줄 길이
DIGEST_MAX = 8                                # 밤사이 보류 알림을 요약할 때 이름을 적는 문제 수
DETAIL_MAX = 160
KEEP_ALERTS = 200

ROOM_ACTIVE = ("waiting", "review")           # 답을 기다리거나 승인을 기다리는 단계
STEP_WORD = {"waiting": "답 대기", "review": "승인 대기"}

# 연결 이름 — 화면 · 알림에 그대로 쓰는 짧은 이름
CONN_LABEL = {"pickle-drive": "피클 드라이브", "droidpod": "휴대폰 공기계",
              "telegram": "텔레그램 중계", "kakaobot": "카톡봇"}

_PATH_RE = re.compile(r"(?:[A-Za-z]:\\[^\s]*|/(?:Users|home|tmp|var|private|root)/[^\s]*)")
_URL_RE = re.compile(r"https?://\S+")
_PHONE_RE = re.compile(r"(?<![\d-])0\d{1,2}[- .]?\d{3,4}[- .]?\d{4}(?![\d-])")
_DONGHO_RE = re.compile(r"\d{1,4}\s*동\s*\d{1,4}\s*호")
_DONGHO_ONE_RE = re.compile(r"\d{1,4}\s*(?:동|호)\b")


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


def mask_private(text):
    """전화번호 · 동·호수를 가립니다 — 단계 이름 · 연결 오류 글에 섞여 들어와도 카톡으로 나가지 않게.

    동·호수가 붙어 있으면("15동 604호") 한 번에, 따로 있으면 낱개로 가립니다. 조사 · 숫자만 있는 글은 건드리지 않습니다.
    """
    t = str(text or "")
    t = _PHONE_RE.sub("(번호 가림)", t)
    t = _DONGHO_RE.sub("(동·호수 가림)", t)
    t = _DONGHO_ONE_RE.sub("(동·호수 가림)", t)
    return t


def clean_detail(text, limit=DETAIL_MAX):
    """알림 · 상태에 싣는 한 줄 — 줄바꿈을 합치고, 경로 · 주소 · 전화번호 · 동·호수는 가립니다."""
    t = " ".join(str(text or "").split())
    t = _URL_RE.sub("(주소 가림)", t)
    t = _PATH_RE.sub("(경로 가림)", t)
    t = mask_private(t)
    return t[:limit]


def _hhmm(value):
    """'23:00' → 1380분. 못 읽으면 None (빈 값 · '24:00' 은 쓰지 않습니다)."""
    if not isinstance(value, str):
        return None
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", value)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None
    return h * 60 + mi


def _hhmm_text(minutes):
    return "%02d:%02d" % ((int(minutes) % 1440) // 60, int(minutes) % 60)


def in_quiet(now, start, end):
    """이 시각이 밤 쉬는 시간 안인지 — 23:00~07:00 처럼 자정을 넘어도 됩니다. 비었거나 같으면 쉬지 않습니다."""
    a, b = _hhmm(start), _hhmm(end)
    if a is None or b is None or a == b:
        return False
    cur = datetime.fromtimestamp(float(now), KST)
    t = cur.hour * 60 + cur.minute
    return (t >= a or t < b) if a > b else (a <= t < b)


def hour_key(now):
    """한 시간 상한을 세는 칸 — '2026-12-18T09' (KST)."""
    return datetime.fromtimestamp(float(now), KST).strftime("%Y-%m-%dT%H")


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
    except (TypeError, ValueError, OverflowError):
        raise WatchdogError("bad_" + name, "%s 은(는) 숫자로 보내 주세요" % name)
    if not low <= n <= high:
        raise WatchdogError("bad_" + name, "%s 은(는) %d~%d 사이여야 합니다" % (name, low, high))
    return n


# ── 감지 — 방 ────────────────────────────────────────────────────────────────
def room_issue(item, now, stale_sec, pickle_stale_sec=DEFAULT_PICKLE_STALE_MIN * 60):
    """방 하나가 기준 시간 넘게 멈춰 있으면 알림 한 건, 아니면 None.

    item 은 `rooms.RoomStore.watch_rooms()` 가 주는 요약(id · status · step · stepName · stepStatus · agent · lastAt)."""
    if not isinstance(item, dict) or item.get("status") != "running":
        return None                            # 일시 정지 · 중단 · 완료는 멈춘 것이 아닙니다
    if item.get("stepStatus") not in ROOM_ACTIVE:
        return None
    last = parse_iso(item.get("lastAt"))
    if last is None:
        return None
    idle = float(now) - last
    if item.get("stepStatus") == "waiting" and str(item.get("agent")).startswith("pickle"):
        stale_sec = pickle_stale_sec
    if idle < stale_sec:
        return None
    minutes = int(idle // 60)
    step_no = item.get("step")
    step_name = str(item.get("stepName") or "").strip()
    label = "작업방 %s" % item.get("id", "")
    if step_no:
        label += " · %d단계%s" % (step_no, (" " + step_name) if step_name else "")
    return {"key": "room:%s" % item.get("id", ""), "kind": "room", "label": mask_private(label),
            "detail": "%s째 %s" % (span_text(minutes), STEP_WORD.get(item.get("stepStatus"), "그대로")),
            "idleMin": minutes, "step": step_no, "stepName": mask_private(step_name),
            "stepStatus": item.get("stepStatus"), "since": item.get("lastAt") or ""}


def stale_rooms(items, now, stale_sec, pickle_stale_sec=DEFAULT_PICKLE_STALE_MIN * 60):
    """감시 기준을 넘긴 작업방 목록 — 답 · 승인 대기를 모두 포함해 오래된 것부터."""
    out = [x for x in (room_issue(i, now, stale_sec, pickle_stale_sec) for i in (items or [])) if x]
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
    if status.get("heldNotices") and (status.get("paused") or status.get("state") == "off"
                                     or not (status.get("roomsErr") or status.get("reason"))):
        issue = _conn("kakaobot", "카톡봇 발송 보류 · 알림 %d건" % status["heldNotices"])
        issue["kakaoBlocked"] = True
        return issue
    if status.get("paused"):
        return None                            # pause.json 으로 일부러 멈춘 것
    state = status.get("state")
    jobs = status.get("photoJobs") or {}
    if state == "off":
        if watch_off:
            return _conn("kakaobot", "꺼져 있습니다 — 켜야 사진 저장 · 알림이 돕니다")
        return None
    if status.get("roomsErr") or status.get("kakaoBlocked"):
        minutes = status.get("unreadMin")
        elapsed = "%d분째 " % minutes if minutes is not None else ""
        failed = status.get("roomsErr") or 0
        reason = status.get("reason") or "그 밖"
        detail = "카톡봇이 %s방을 못 읽어요(원인: %s)" % (elapsed, reason)
        if failed:
            detail += " · %d곳" % failed
        if status.get("heldNotices"):
            detail += " · 알림 %d건 보류" % status["heldNotices"]
        issue = _conn("kakaobot", detail)
        issue["kakaoBlocked"] = bool(status.get("kakaoBlocked"))
        return issue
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
        label = mask_private(issue.get("label") or "작업방")
        head = "Jin 자동 감시 — %s%s %s 그대로예요 (%s)." % (
            label, _josa(label, "이", "가"), span_text(issue.get("idleMin") or 0),
            STEP_WORD.get(issue.get("stepStatus"), "대기"))
        tail = "Jin 화면 → 작업방에서 확인해 주세요."
    else:
        head = "Jin 자동 감시 — %s 연결에 문제가 있어요." % mask_private(issue.get("label", "연결"))
        tail = issue.get("detail", "")
    return mask_private("%s\n%s" % (head, tail))[:ALERT_MAX]


def quiet_digest_text(held, issues_by_key=None):
    """밤 쉬는 시간 동안 모아 둔 알림을 한 장으로 줄입니다 — 문제마다 따로 깨우지 않게.

    held 는 state 의 quietHeld({열쇠: {label · detail · at}}), issues_by_key 는 지금도 남아 있는 문제입니다.
    """
    issues_by_key = issues_by_key or {}
    rows = []
    for key, rec in (held or {}).items():
        if not isinstance(rec, dict):
            continue
        now_issue = issues_by_key.get(key) or {}
        label = mask_private(now_issue.get("label") or rec.get("label") or "문제")
        detail = clean_detail(now_issue.get("detail") or rec.get("detail") or "")
        rows.append("· %s — %s" % (label, detail) if detail else "· %s" % label)
    if not rows:
        return ""
    head = "Jin 자동 감시 — 밤사이 보류한 알림 %d건" % len(rows)
    body = rows[:DIGEST_MAX]
    if len(rows) > DIGEST_MAX:
        body.append("… 외 %d건" % (len(rows) - DIGEST_MAX))
    body.append("Jin 화면 → 작업방에서 확인해 주세요.")
    return mask_private("\n".join([head] + body))[:ALERT_MAX]


def summary_text(rooms=0, connections=0, reviews=0, bot_detail=""):
    bits = []
    if bot_detail:
        bits.append(str(bot_detail))
        connections -= 1  # 카톡봇은 상세 이유로 표시했으므로 연결 오류에 다시 세지 않습니다.
    if rooms:
        bits.append("멈춘 작업방 %d곳" % rooms)
    if reviews:
        bits.append("승인 대기 %d곳" % reviews)
    if connections > 0:
        bits.append("연결 오류 %d곳" % connections)
    return " · ".join(bits) if bits else "이상 없음"


def issue_summary(issues):
    """마지막 점검 결과를 표시용으로만 나눕니다. roomCount는 승인 대기를 포함한 전체입니다."""
    rooms = [i for i in issues if i.get("kind") == "room"]
    reviews = sum(i.get("stepStatus") == "review" for i in rooms)
    stalled = len(rooms) - reviews
    conns = len(issues) - len(rooms)
    bot = next((i for i in issues if i.get("key") == "conn:kakaobot" and "kakaoBlocked" in i), None)
    summary = summary_text(stalled, conns, reviews, (bot or {}).get("detail"))
    return {"count": len(issues), "roomCount": len(rooms), "stalledRoomCount": stalled,
            "reviewCount": reviews, "connectionCount": conns, "summary": summary,
            "kakaoBlocked": bool(bot and bot["kakaoBlocked"])}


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
                "pickleStaleMin": DEFAULT_PICKLE_STALE_MIN, "alertStreak": DEFAULT_ALERT_STREAK,
                "cooldownMin": DEFAULT_COOLDOWN_MIN, "pollSec": DEFAULT_POLL_SEC,
                "maxPerHour": DEFAULT_MAX_PER_HOUR,
                "quietStart": DEFAULT_QUIET_START, "quietEnd": DEFAULT_QUIET_END,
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
                                            ("pickleStaleMin", DEFAULT_PICKLE_STALE_MIN,
                                             PICKLE_STALE_MIN_MIN, PICKLE_STALE_MIN_MAX),
                                            ("alertStreak", DEFAULT_ALERT_STREAK,
                                             ALERT_STREAK_MIN, ALERT_STREAK_MAX),
                                            ("cooldownMin", DEFAULT_COOLDOWN_MIN, COOLDOWN_MIN_MIN, COOLDOWN_MIN_MAX),
                                            ("pollSec", DEFAULT_POLL_SEC, POLL_MIN, POLL_MAX),
                                            ("maxPerHour", DEFAULT_MAX_PER_HOUR, MAX_PER_HOUR_MIN,
                                             MAX_PER_HOUR_MAX)):
                try:
                    value = doc.get(key, default)
                    if key in ("pickleStaleMin", "alertStreak") and type(value) not in (int, str):
                        continue
                    out[key] = max(low, min(high, int(value)))
                except (TypeError, ValueError, OverflowError):
                    out[key] = default
            for key, default in (("quietStart", DEFAULT_QUIET_START), ("quietEnd", DEFAULT_QUIET_END)):
                value = doc.get(key, default)
                if value is None:
                    out[key] = default
                elif isinstance(value, str) and not value.strip():
                    out[key] = ""             # 빈 값 = 밤 쉬는 시간 없음
                elif _hhmm(value) is not None:
                    out[key] = _hhmm_text(_hhmm(value))
                # 틀린 꼴은 기본값 — 감시가 선 채로 도는 것이 우선입니다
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
                        watch_kakaobot_off=None, max_per_hour=None, quiet_start=None, quiet_end=None,
                        pickle_stale_min=None, alert_streak=None):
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
            doc["pickleStaleMin"] = _int(pickle_stale_min, doc["pickleStaleMin"],
                                        PICKLE_STALE_MIN_MIN, PICKLE_STALE_MIN_MAX, "pickleStaleMin")
            doc["alertStreak"] = _int(alert_streak, doc["alertStreak"],
                                      ALERT_STREAK_MIN, ALERT_STREAK_MAX, "alertStreak")
            doc["cooldownMin"] = _int(cooldown_min, doc["cooldownMin"], COOLDOWN_MIN_MIN, COOLDOWN_MIN_MAX,
                                      "cooldownMin")
            doc["pollSec"] = _int(poll_sec, doc["pollSec"], POLL_MIN, POLL_MAX, "pollSec")
            doc["maxPerHour"] = _int(max_per_hour, doc["maxPerHour"], MAX_PER_HOUR_MIN, MAX_PER_HOUR_MAX,
                                     "maxPerHour")
            if quiet_start is not None:
                doc["quietStart"] = self._quiet_time(quiet_start, "quietStart")
            if quiet_end is not None:
                doc["quietEnd"] = self._quiet_time(quiet_end, "quietEnd")
            self._save_settings(doc)
            return self.settings()

    @staticmethod
    def _quiet_time(value, name):
        """'' 이면 '밤 쉬는 시간 없음', 아니면 'HH:MM' 만 받습니다."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return ""
        minutes = _hhmm(value)
        if minutes is None:
            raise WatchdogError("bad_" + name, "시각은 HH:MM 꼴로 보내 주세요")
        return _hhmm_text(minutes)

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
            if not isinstance(doc.get("hourly"), dict):
                doc["hourly"] = {}
            if not isinstance(doc.get("quietHeld"), dict):
                doc["quietHeld"] = {}
            return doc

    def _save_state(self, doc):
        with self.lock:
            doc = dict(doc)
            doc["schema"] = SCHEMA_STATE
            alerts = doc.get("alerts") if isinstance(doc.get("alerts"), dict) else {}
            if len(alerts) > KEEP_ALERTS:      # 오래된 것 · 이미 풀린 것부터
                def _old(k):
                    rec = alerts.get(k) if isinstance(alerts.get(k), dict) else {}
                    return (0 if rec.get("resolvedAt") else 1, str(rec.get("firstAt") or ""))
                for old in sorted(alerts, key=_old)[: len(alerts) - KEEP_ALERTS]:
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
            record_swallowed_error("watchdog.kakaobot_status", e)
            self._log_once("카톡봇 상태를 읽지 못했어요 (%s)" % type(e).__name__)
            return None

    def _safe_status(self, obj, name):
        if obj is None:
            return None
        try:
            return obj.status()
        except Exception as e:                 # noqa: BLE001 — 한 연결이 터져도 나머지를 봅니다
            record_swallowed_error("watchdog.safe_status." + name, e)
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
                record_swallowed_error("watchdog.scan_rooms", e)
                self._log_once("작업방 상태를 읽지 못해 멈춘 방을 보지 못했어요 (%s)" % type(e).__name__)
        if items is not None:
            issues += stale_rooms(items, now, st["staleMin"] * 60, st["pickleStaleMin"] * 60)
        bot = self._kakaobot_summary()
        self._bot_summary = bot
        issues += connection_issues(
            drive=self._safe_status(self.drive, "피클 드라이브"),
            droidpod=self._safe_status(self.droidpod, "휴대폰 공기계"),
            telegram=self._safe_status(self.telegram, "텔레그램"),
            kakaobot=bot,
            watch_kakaobot_off=st["watchKakaobotOff"],
        )
        return issues

    def _bot_ready(self):
        """카톡봇이 지금 요청을 읽어 보낼 수 있는지 — 아니면 보냄으로 적지 않고 queued 로 남깁니다."""
        summary = getattr(self, "_bot_summary", None)
        if not isinstance(summary, dict) or kakaobot_notify is None:
            return False
        if not hasattr(kakaobot_notify, "bot_state"):
            return False
        return kakaobot_notify.bot_state(summary) == "on"

    def tick(self, now=None):
        """한 번 점검 — 문제를 기록하고, 새 문제나 쿨다운이 지난 문제를 카톡으로 알립니다.

        돌려주는 값: {'at','enabled','issues','notified','delivered','queued','pending','held','capped',
                     'digest','resolved','skipped'}
        · notified 는 카톡 요청을 넣은 건수, delivered 는 카톡봇이 켜져 있어 바로 갈 수 있었던 건수,
          queued 는 카톡봇이 꺼져 있어 요청만 넣어 둔 건수입니다(보냄으로 적지 않음).
        · held 는 밤 쉬는 시간이라 모아 둔 건수, capped 는 한 시간 상한을 넘어 다음 시간으로 미룬 건수입니다.
        """
        now = float(self.clock() if now is None else now)
        st = self.settings()
        res = {"at": now_iso(now), "enabled": st["enabled"] is True, "issues": [], "notified": 0,
               "delivered": 0, "queued": 0, "pending": 0, "held": 0, "capped": 0,
               "digest": False, "resolved": [], "skipped": ""}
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
            quiet = in_quiet(now, st["quietStart"], st["quietEnd"])
            by_key = dict((i["key"], i) for i in issues if i.get("key"))

            # 카톡봇이 꺼져 요청만 넣어 둔 알림 중, 봇이 켜져 요청 파일을 처리한 것을 보냄으로 승격합니다.
            promoted = self._promote_queued(doc, now)
            if promoted:
                self._log("자동 감시 — 카톡봇이 처리한 대기 알림 %d건을 보냄으로 바꿨어요" % promoted)

            # 밤 쉬는 시간이 끝나면, 그동안 모아 둔 알림을 한 장으로 요약해 한 번만 보냅니다.
            blocked = any(i.get("kakaoBlocked") for i in issues)
            if blocked:
                doc["quietHeld"].pop("conn:kakaobot", None)
            if not quiet and not blocked:
                self._flush_quiet(doc, st, by_key, now, res)

            for issue in issues:
                key = issue["key"]
                have = alerts.get(key) if isinstance(alerts.get(key), dict) else None
                if have is None:
                    have = {"kind": issue.get("kind"), "firstAt": res["at"], "count": 0,
                            "sentAt": "", "tryAt": "", "pending": False}
                    alerts[key] = have
                have.pop("resolvedAt", None)
                have["lastAt"] = res["at"]
                have["kind"] = issue.get("kind") or have.get("kind")
                have["label"] = issue.get("label") or ""
                have["detail"] = issue.get("detail") or ""
                have["streak"] = int(have.get("streak") or 0) + 1
                if blocked:
                    if key == "conn:kakaobot":
                        have["pending"] = False
                    continue
                if not have.get("count") and not have.get("pending") and have["streak"] < st["alertStreak"]:
                    continue
                if not quiet and key in doc["quietHeld"]:
                    continue                   # 요약을 다시 넣을 때까지 한 장으로 유지합니다
                last = parse_iso(have.get("sentAt")) or parse_iso(have.get("queuedAt"))
                if have.get("delivery") == "expired":
                    last = parse_iso(have.get("tryAt"))
                if have.get("pending"):
                    due = now - (parse_iso(have.get("tryAt")) or 0) >= RETRY_SEC
                else:
                    due = last is None or now - last >= cooldown
                if not due:
                    continue
                until = have.get("until") if have.get("delivery") == "retry_stale" else None
                expires = parse_iso(until)
                if expires is not None and now >= expires:
                    self._record_stale(have, now, until)
                    continue
                have["tryAt"] = res["at"]
                if quiet:
                    # 밤에는 보내지 않고 모아 둡니다 — 아침에 한 장으로 요약합니다.
                    self._hold_quiet(doc, key, issue, res["at"])
                    have["pending"] = True
                    res["held"] += 1
                    continue
                if not self._cap_left(doc, st, now):
                    # 한 시간 상한을 넘었으면 버리지 않고 다음 시간으로 미룹니다.
                    have["pending"] = True
                    res["capped"] += 1
                    continue
                have["count"] = int(have.get("count") or 0) + 1
                # 알림 열쇠는 '이번에 문제가 생긴 때 + 차례' — 문제가 풀렸다 다시 생기면 새 열쇠가 됩니다.
                token = "%s-%d" % (have.get("firstAt") or res["at"], have["count"])
                until = until or now_iso(now + cooldown)
                sent = self._notify(issue, token, until=until)
                self._record_send(doc, have, sent, res, now, "watchdog:%s:%s" % (key, token), until=until)

            resolved = []
            for key in list(alerts):
                if key in by_key:
                    continue
                rec = alerts[key]
                if not isinstance(rec, dict):
                    alerts.pop(key, None)
                    continue
                doc["quietHeld"].pop(key, None)
                if not rec.get("resolvedAt"):
                    rec["resolvedAt"] = res["at"]       # 기록은 쿨다운 동안 남깁니다(flapping 방지)
                    rec["streak"] = 0
                    rec["pending"] = False
                    resolved.append(key)
                    continue
                last = parse_iso(rec.get("sentAt") or "") or parse_iso(rec.get("queuedAt") or "") \
                    or parse_iso(rec.get("firstAt") or "")
                if last is None or now - last >= cooldown:
                    alerts.pop(key, None)                # 쿨다운이 지난 풀린 기록은 치웁니다
            res["resolved"] = sorted(resolved)
            doc["issues"] = issues
            doc["lastTickAt"] = res["at"]
            if not issues:
                doc["lastOkAt"] = res["at"]
            self._save_state(doc)
        if res["notified"]:
            self._log("자동 감시 — 문제 %d건 · 카톡 알림 %d건%s" % (
                len(issues), res["notified"],
                " (카톡봇 꺼져 %d건은 대기)" % res["queued"] if res["queued"] else ""))
        if res["held"]:
            self._log("자동 감시 — 밤 쉬는 시간이라 알림 %d건을 모아 둡니다" % res["held"])
        if res["capped"]:
            self._log("자동 감시 — 한 시간 상한을 넘은 알림 %d건을 다음 시간으로 미룹니다" % res["capped"])
        if res["resolved"]:
            self._log("자동 감시 — 풀린 문제 %d건" % len(res["resolved"]))
        return res

    # ── 알림 넣기 ──
    def _notice_file(self, key):
        """보낸 기록(rooms-kakao-notify.json)에 남은 이 열쇠의 요청 파일 이름 — 모르면 ''."""
        if kakaobot_notify is None or not hasattr(kakaobot_notify, "notice_file"):
            return ""
        try:
            return kakaobot_notify.notice_file(self.data, key) or ""
        except Exception as e:                      # noqa: BLE001
            record_swallowed_error("watchdog.notice_file", e)
            return ""

    def _promote_queued(self, doc, now):
        """카톡봇이 꺼져 요청만 넣어 둔 알림(queued) 중, 봇이 켜져 요청 파일을 처리한 것을 보냄으로 승격합니다.

        카톡봇은 알림을 하고 나면 요청 파일을 requests\\done 으로 옮깁니다 — 봇이 켜져 있고 그 파일이
        요청 폴더에 없으면 결과를 확인하고, 만료 결과가 없을 때 sentAt 을 채웁니다.
        폴더를 확인하지 못하면 보냈다고 적지 않습니다. 돌려주는 값: 승격한 건수.
        """
        if not self._bot_ready():
            return 0
        alerts = doc.get("alerts") if isinstance(doc.get("alerts"), dict) else {}
        waiting = [a for a in alerts.values() if isinstance(a, dict) and a.get("queuedAt")]
        if not waiting:
            return 0
        folder = kakaobot_notify.requests_dir(self.notify_dirs)
        stamp = now_iso(now)
        done = 0
        for rec in waiting:
            name = rec.get("queuedFile") or ""
            if kakaobot_notify.notice_pending(folder, name):
                continue                       # 아직 처리 안 된 요청 파일이 남아 있습니다
            result = kakaobot_notify.notice_result(folder, name)
            if result and result.get("skipped") == "stale":
                self._record_stale(rec, now, rec.get("until"))
                continue
            if rec.get("sentAt"):
                continue
            rec["sentAt"] = stamp
            rec["delivery"] = "sent"
            done += 1
        return done

    @staticmethod
    def _record_stale(rec, now, until):
        expires = parse_iso(until)
        expired = expires is not None and now >= expires
        rec.pop("queuedAt", None)
        rec.pop("queuedFile", None)
        rec["sentAt"] = ""
        rec["tryAt"] = now_iso(now)
        rec["until"] = until
        rec["pending"] = not expired and not rec.get("resolvedAt")
        rec["delivery"] = "expired" if expired else "retry_stale"

    def _record_send(self, doc, have, sent, res, now, key="", until=None):
        """알림 한 장의 결과를 기록 — 실제로 못 간 알림은 sentAt(보냄)으로 적지 않습니다."""
        if sent.get("ok") and not sent.get("skipped"):
            have["until"] = until
            have["queuedAt"] = res["at"]
            have["queuedFile"] = (Path(sent["file"]).name if sent.get("file")
                                   else (have.get("queuedFile") or ""))
            have["pending"] = False
            if self._bot_ready():
                have["sentAt"] = res["at"]
                have["delivery"] = "sent"
                res["delivered"] += 1
            else:
                have["sentAt"] = ""
                have["delivery"] = "queued"
                res["queued"] += 1
            res["notified"] += 1
            self._bump_hour(doc, now)
        elif sent.get("skipped") == "stale":
            self._record_stale(have, now, sent.get("until") or until or have.get("until"))
            res["pending"] += int(have["pending"])
        elif sent.get("skipped"):
            # 이미 넣은 알림 — 다시 넣지 않습니다(보냄 기록은 그대로 둡니다).
            have["queuedAt"] = have.get("queuedAt") or res["at"]
            if not have.get("queuedFile"):
                have["queuedFile"] = self._notice_file(key)
            have["pending"] = False
            if not have.get("sentAt") and self._bot_ready():
                have["sentAt"] = res["at"]
                have["delivery"] = "sent"
        else:
            have["pending"] = True                   # 카톡봇 폴더가 없다 · 못 썼다 — RETRY_SEC 뒤 다시
            if have.get("delivery") != "retry_stale":
                have["delivery"] = "pending"
            res["pending"] += 1
            self._log_once("카톡 알림을 넣지 못했어요 (%s: %s)" % (have.get("label") or "?", sent.get("why", "")))

    def _bump_hour(self, doc, now):
        """한 시간에 알린 건수를 셉니다 — 시간이 바뀌면 새 칸으로."""
        bucket = hour_key(now)
        hourly = doc.get("hourly") if isinstance(doc.get("hourly"), dict) else {}
        if hourly.get("bucket") != bucket:
            hourly["count"] = 0
        hourly["bucket"] = bucket
        hourly["count"] = int(hourly.get("count") or 0) + 1
        doc["hourly"] = hourly

    def _cap_left(self, doc, st, now):
        """이번 시간에 아직 알릴 수 있는지 — 상한이 0이면 제한 없음."""
        cap = int(st.get("maxPerHour") or 0)
        if cap <= 0:
            return True
        hourly = doc.get("hourly") if isinstance(doc.get("hourly"), dict) else {}
        if hourly.get("bucket") != hour_key(now):
            return True                              # 시간이 바뀌었으면 칸이 비었습니다
        return int(hourly.get("count") or 0) < cap

    def _hold_quiet(self, doc, key, issue, stamp):
        """밤 동안 보류한 알림을 적어 둡니다 — 아침에 한 장으로 요약하려고."""
        held = doc.get("quietHeld") if isinstance(doc.get("quietHeld"), dict) else {}
        rec = held.get(key) if isinstance(held.get(key), dict) else {}
        rec["label"] = issue.get("label") or rec.get("label") or ""
        rec["detail"] = issue.get("detail") or rec.get("detail") or ""
        rec["firstAt"] = rec.get("firstAt") or stamp
        rec["lastAt"] = stamp
        rec["kind"] = issue.get("kind") or rec.get("kind") or ""
        held[key] = rec
        doc["quietHeld"] = held

    def _flush_quiet(self, doc, st, by_key, now, res):
        """밤 쉬는 시간이 끝나면 보류한 알림을 한 장으로 모아 보냅니다."""
        held = doc.get("quietHeld") if isinstance(doc.get("quietHeld"), dict) else {}
        if not held:
            return
        keep = dict((k, v) for k, v in held.items() if k in by_key)
        doc["quietHeld"] = {}
        if not keep:
            self._log("자동 감시 — 밤사이 보류한 알림은 모두 풀렸어요")
            return
        if not self._cap_left(doc, st, now):
            doc["quietHeld"] = keep                  # 이번 시간은 찼습니다 — 다음 시간에 한 장으로
            res["capped"] += len(keep)
            return
        text = quiet_digest_text(keep, by_key)
        if not text:
            return
        stamp = now_iso(now)
        digest_key = "watchdog:quiet:%s-%s" % (hour_key(now), len(keep))
        until = now_iso(now + st["cooldownMin"] * 60)
        sent = self._send_text(text, digest_key, until=until)
        if sent.get("skipped") == "stale":
            for key in keep:
                rec = doc["alerts"].get(key)
                if isinstance(rec, dict):
                    self._record_stale(rec, now, sent.get("until") or until)
                    res["pending"] += int(rec["pending"])
            return
        if not sent.get("ok"):
            doc["quietHeld"] = keep                  # 못 넣었으면 다음 점검에 다시
            self._log_once("밤사이 알림을 넣지 못했어요 (%s)" % sent.get("why", ""))
            return
        delivered = self._bot_ready()
        digest_file = (Path(sent["file"]).name if sent.get("file")
                       else self._notice_file(digest_key))
        if not sent.get("skipped"):
            self._bump_hour(doc, now)
            res["notified"] += 1
            res["delivered" if delivered else "queued"] += 1
        res["digest"] = True
        alerts = doc["alerts"]
        for key in keep:
            rec = alerts.get(key) if isinstance(alerts.get(key), dict) else None
            if rec is None:
                continue
            rec["until"] = until
            rec["count"] = int(rec.get("count") or 0) + int(not sent.get("skipped"))
            rec["queuedAt"] = stamp
            rec["queuedFile"] = digest_file or rec.get("queuedFile") or ""
            rec["sentAt"] = stamp if delivered else ""
            rec["delivery"] = "sent" if delivered else "queued"
            rec["pending"] = False
            rec["tryAt"] = stamp
            rec.pop("resolvedAt", None)
        self._log("자동 감시 — 밤사이 보류한 알림 %d건을 한 장으로 보냈어요" % len(keep))

    def _send_text(self, text, key, until=None):
        """카톡봇 요청 폴더에 notify 한 장 — 같은 열쇠는 한 번만."""
        if kakaobot_notify is None:
            return {"ok": False, "why": "no_module"}
        try:
            self._bot_summary = self._kakaobot_summary()
            if (self._bot_summary or {}).get("kakaoBlocked"):
                return {"ok": False, "why": "kakao_blocked"}
            return kakaobot_notify.send_notice(self.data, text, key,
                                               dirs=self.notify_dirs, log=self._log_once, until=until)
        except Exception as e:                 # noqa: BLE001 — 알림 때문에 감시가 멈추지 않게
            record_swallowed_error("watchdog.notify", e)
            self._log_once("카톡 알림을 넣지 못했어요 (%s)" % type(e).__name__)
            return {"ok": False, "why": "error"}

    def _notify(self, issue, token, until=None):
        """문제 하나를 카톡 한 장으로 — 같은 문제 · 같은 차례는 한 번만."""
        return self._send_text(alert_text(issue), "watchdog:%s:%s" % (issue.get("key", "?"), token),
                               until=until)

    # ── 화면 · API ──
    def status(self, now=None):
        """화면에 보여 줄 상태 — 마지막 점검 때 본 문제 목록 · 설정 · 마지막 점검 때."""
        st = self.settings()
        doc = self.state()
        now = float(self.clock() if now is None else now)
        issues = [i for i in (doc.get("issues") or []) if isinstance(i, dict) and i.get("key")]
        alerts = doc.get("alerts") if isinstance(doc.get("alerts"), dict) else {}
        queued = sum(1 for a in alerts.values() if isinstance(a, dict) and a.get("queuedAt")
                     and not a.get("sentAt"))
        pending = sum(1 for a in alerts.values() if isinstance(a, dict) and a.get("pending"))
        quiet_on = bool(st["quietStart"] and st["quietEnd"] and st["quietStart"] != st["quietEnd"])
        return {
            "enabled": st["enabled"] is True,
            "staleMin": st["staleMin"], "staleMinMin": STALE_MIN_MIN, "staleMinMax": STALE_MIN_MAX,
            "pickleStaleMin": st["pickleStaleMin"], "pickleStaleMinMin": PICKLE_STALE_MIN_MIN,
            "pickleStaleMinMax": PICKLE_STALE_MIN_MAX,
            "alertStreak": st["alertStreak"], "alertStreakMin": ALERT_STREAK_MIN, "alertStreakMax": ALERT_STREAK_MAX,
            "cooldownMin": st["cooldownMin"], "cooldownMinMin": COOLDOWN_MIN_MIN, "cooldownMinMax": COOLDOWN_MIN_MAX,
            "pollSec": st["pollSec"], "pollMin": POLL_MIN, "pollMax": POLL_MAX,
            "maxPerHour": st["maxPerHour"], "maxPerHourMin": MAX_PER_HOUR_MIN, "maxPerHourMax": MAX_PER_HOUR_MAX,
            "quietOn": quiet_on, "quietStart": st["quietStart"], "quietEnd": st["quietEnd"],
            "quietDefault": {"start": DEFAULT_QUIET_START, "end": DEFAULT_QUIET_END},
            "quietNow": in_quiet(now, st["quietStart"], st["quietEnd"]),
            "quietHeld": len(doc.get("quietHeld") or {}),
            "watchKakaobotOff": st["watchKakaobotOff"] is True,
            **issue_summary(issues),
            "queuedCount": queued, "pendingCount": pending,
            "issues": [{"key": i.get("key"), "kind": i.get("kind"), "label": i.get("label") or "",
                        "detail": i.get("detail") or "", "idleMin": i.get("idleMin"),
                        "step": i.get("step"), "stepName": i.get("stepName") or "",
                        "stepStatus": i.get("stepStatus") or ""} for i in issues],
            "lastTickAt": doc.get("lastTickAt") or "", "lastOkAt": doc.get("lastOkAt") or "",
            "alertCount": len(alerts), "savedAt": st.get("savedAt") or "",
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
        if st.get("quietNow"):
            bits.append("밤 쉬는 시간 — 모아 두었다가 아침에 한 장")
        return " · ".join(bits)

    # ── 로그 ──
    def _log(self, message, error=False):
        fn = (self.errlog if error else None) or self.log_fn
        if callable(fn):
            try:
                fn(message)
            except Exception as e:                  # noqa: BLE001
                record_swallowed_error("watchdog.log", e)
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
                    title = "자동 감시 · 카톡 알림 %d건" % res["notified"]
                    if res.get("queued"):
                        title += " (카톡봇 꺼짐 %d건 대기)" % res["queued"]
                    info(title, wd.detail_text())
                elif res.get("resolved"):
                    info("자동 감시 · 풀린 문제 %d건" % len(res["resolved"]), wd.detail_text())
        except Exception as e:                 # noqa: BLE001 — 스레드가 죽지 않게
            record_swallowed_error("watchdog.loop", e)
            if log:
                log(getattr(e, "message", None) or type(e).__name__)
        try:
            wait = max(POLL_MIN * 0.5, float(wd.settings()["pollSec"]))
        except Exception as e:                      # noqa: BLE001
            record_swallowed_error("watchdog.loop_settings", e)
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
        record_swallowed_error("watchdog.import", e)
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
