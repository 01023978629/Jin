#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin — 아침·저녁 자동 브리핑 (계획 3차).

일별 5단계 루프의 **아침 점검**(2단계)과 **저녁 검수·승인**(4단계) 시각에 맞춰, 대표님이 아침에 한 번 ·
저녁에 한 번 눈으로 확인하면 되는 것만 짧게 모아 카톡 '나와의 채팅' 에 남깁니다.

브리핑에 담는 것 (제목 · 동·호수 · 전화번호 · 경로는 넣지 않습니다)
  ① 열린 PR 목록(저장소 · 번호 · 초안 표시)과 검사 통과 / 실패 / 대기 건수 — 저장소별 요약
  ② 답 · 승인을 기다리는 작업방 수와 멈춘 작업방 수 (방은 id · 단계로만 셉니다)
  ②-1 피클 드라이브(scripts/rooms_drive.py) — 켜져 있고 대기 · 오류가 있을 때만 건수 한 줄
  ③ 자동 감시(scripts/watchdog.py) 스냅샷 — 감시 중인 문제 · 연결 오류 요약
  ④ 오늘 머지 · 완료 건수 (있을 때만)

한 번만 보내기
  · 같은 날짜의 같은 슬롯(morning / evening)은 하루 한 번만 보냅니다. `data/briefing-state.json` 에
    보낸 기록을 남기고, 카톡 요청 큐(scripts/kakaobot_notify.py) 쪽에서도 같은 열쇠를 다시 쓰지 않습니다.
  · 하루가 지나면 그날 가장 최근 슬롯 하나만 보냅니다(PC 가 하루 종일 꺼져 있었어도 아침 · 저녁을
    한꺼번에 두 장 보내지 않게). 카톡봇 폴더가 없으면 pending 으로 두고 60초 뒤 다시 시도합니다.
  · 화면에서 [지금 브리핑 만들기] 는 **미리보기만** 만들고 카톡은 보내지 않습니다.
    [카톡으로 받기] 를 누르면 그 슬롯을 오늘 보낸 것으로 기록해, 시각이 되어도 또 보내지 않습니다.

설정 · 상태 파일
  · 설정 `data/briefing.json` — 켜기/끄기 · 카톡 보내기 · 슬롯 시각 직접 지정(비우면 루프 시간표를 따름)
  · 상태 `data/briefing-state.json` — 보낸 기록 · 최근 미리보기 (둘 다 Git 제외 · 정적 서빙 차단)

표준 라이브러리만 씁니다. 밖으로 나가는 통신은 없습니다(같은 PC 의 폴더에 파일만 씁니다).

    python scripts/daily_briefing.py                  # 지금 설정 · 최근 브리핑을 사람이 읽는 줄글
    python scripts/daily_briefing.py --json           # 화면 · API 가 읽는 JSON
    python scripts/daily_briefing.py --slot morning   # 지금 아침 브리핑을 만들어 보기(카톡 안 보냄)
    python scripts/daily_briefing.py --slot evening --send   # 만들어서 카톡으로 한 번 보내기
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
if str(SCRIPTS) not in sys.path:              # 같은 폴더 모듈(kakaobot_notify · watchdog)
    sys.path.insert(0, str(SCRIPTS))

try:
    import kakaobot_notify                    # 카톡봇 요청 폴더에 notify 한 장
except Exception:                             # noqa: BLE001 — 알림 모듈이 없어도 브리핑 조립은 돕니다
    kakaobot_notify = None

try:
    import watchdog                           # 멈춘 작업방을 세는 규칙을 그대로 씁니다
except Exception:                             # noqa: BLE001
    watchdog = None

KST = timezone(timedelta(hours=9))

SETTINGS_NAME = "briefing.json"
STATE_NAME = "briefing-state.json"
SCHEMA_SETTINGS = "jin-briefing/1"
SCHEMA_STATE = "jin-briefing-state/1"

SLOTS = ("morning", "evening")
SLOT_LABEL = {"morning": "아침 브리핑", "evening": "저녁 브리핑"}
SLOT_STEP = {"morning": 2, "evening": 4}      # 루프 2단계 아침 점검 · 4단계 저녁 검수·승인
DEFAULT_TIMES = {"morning": "06:17", "evening": "18:00"}   # 루프 시간표를 못 읽을 때의 기본값
DOW = "월화수목금토일"

DEFAULT_POLL_SEC = 60                         # 시각이 되었는지 보는 주기(초)
POLL_MIN, POLL_MAX = 30, 3600
RETRY_SEC = 60                                # 카톡을 못 넣었을 때 다시 시도하는 간격(초)
TEXT_MAX = 600                                # 카톡 한 장에 담는 글자 수 (kakaobot_notify.NOTICE_MAX)
PR_LIST_MAX = 5                               # 브리핑에 이름을 적는 PR 수 (나머지는 건수로만)
KEEP_DAYS = 14                                # 보낸 기록은 이만큼만 남깁니다
STALE_MIN_DEFAULT = 30                        # 감시 설정을 못 읽을 때 '멈춤' 기준
ROOM_WAITING = ("waiting", "review")          # 답 · 승인을 기다리는 단계
ROOM_ALIVE = ("running", "paused")            # 끝나지 않은 방 (일시 정지도 사람을 기다립니다)

_PATH_RE = re.compile(r"(?:[A-Za-z]:\\[^\s]*|/(?:Users|home|tmp|var|private|root)/[^\s]*)")
_URL_RE = re.compile(r"https?://\S+")
_PHONE_RE = re.compile(r"\b0\d{1,2}-?\d{3,4}-?\d{4}\b")
_DONGHO_RE = re.compile(r"\d{1,4}\s*(?:동|호)\b")
_AT_RE = re.compile(r"^\s*(\d{1,2})/(\d{1,2})\b")


class BriefingError(ValueError):
    """화면 · API 로 그대로 돌려줄 오류 (설정 값이 틀렸을 때)."""

    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# ── 작은 도우미 ──────────────────────────────────────────────────────────────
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


def _hhmm(value):
    """'06:17' → 377분. 못 읽으면 None ('24:00' 은 1440)."""
    if not isinstance(value, str):
        return None
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", value)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 24 and 0 <= mi <= 59) or (h == 24 and mi):
        return None
    return h * 60 + mi


def _mmss(minutes):
    return "%02d:%02d" % ((int(minutes) % 1440) // 60, int(minutes) % 60)


def day_key(dt):
    return dt.strftime("%Y-%m-%d")


def clean_line(text, limit=TEXT_MAX):
    """브리핑 한 줄 — 줄바꿈을 합치고 경로 · 주소 · 전화번호 · 동·호수를 가립니다(밖으로 내보내지 않게)."""
    t = " ".join(str(text or "").split())
    t = _URL_RE.sub("(주소 가림)", t)
    t = _PATH_RE.sub("(경로 가림)", t)
    t = _PHONE_RE.sub("(번호 가림)", t)
    t = _DONGHO_RE.sub("(동·호수 가림)", t)
    return t[:limit]


def _at_is_today(value, when):
    """결과물의 '12/18 09:00' 같은 때가 오늘인지 (해는 화면 표기와 같이 뺍니다)."""
    m = _AT_RE.match(str(value or ""))
    return bool(m) and int(m.group(1)) == when.month and int(m.group(2)) == when.day


def check_state(checks):
    """PR 검사 한 묶음 → 'fail' · 'pending' · 'pass' · '' (검사가 없을 때)."""
    oks = [c.get("ok") for c in (checks or []) if isinstance(c, dict)]
    if not oks:
        return ""
    if any(v is False for v in oks):
        return "fail"
    if any(v is None for v in oks):
        return "pending"
    return "pass"


def pr_stats(outputs, when):
    """LIVE 결과물 → 열린 PR · 검사 · 오늘 머지 요약 (제목 대신 저장소 · 번호만).

    돌려주는 값: {'open','draft','pass','fail','pending','pendingChecks','mergedToday',
                 'repos':[(저장소, {open,pass,fail,pending})], 'items':['Jin #34', …]}
    'pending' 은 검사가 아직 도는 PR, 'pendingChecks' 는 검사 항목 수 기준입니다."""
    by_repo = {}
    items = []
    merged_today = 0
    total = {"open": 0, "draft": 0, "pass": 0, "fail": 0, "pending": 0, "pendingChecks": 0}
    for out in (outputs or []):
        if not isinstance(out, dict) or out.get("type") != "pr":
            continue
        sub = str(out.get("sub") or "")
        if out.get("status") == "done":
            if "머지됨" in sub and _at_is_today(out.get("at"), when):
                merged_today += 1
            continue
        repo = str(out.get("repo") or "").strip() or "PR"
        number = str(out.get("prNumber") or "").strip()
        state = check_state((out.get("pr") or {}).get("checks"))
        row = by_repo.setdefault(repo, {"open": 0, "pass": 0, "fail": 0, "pending": 0})
        row["open"] += 1
        total["open"] += 1
        if out.get("draft") is True:
            total["draft"] += 1
        if state == "fail":
            row["fail"] += 1
            total["fail"] += 1
        elif state == "pending":
            row["pending"] += 1
            total["pending"] += 1
            total["pendingChecks"] += sum(1 for c in ((out.get("pr") or {}).get("checks") or [])
                                          if isinstance(c, dict) and c.get("ok") is None)
        elif state == "pass":
            row["pass"] += 1
            total["pass"] += 1
        if number:
            label = "%s #%s" % (repo, number)
            if out.get("draft") is True:
                label += " 초안"
            items.append(label)
    total["mergedToday"] = merged_today
    total["repos"] = [(repo, by_repo[repo]) for repo in sorted(by_repo)]
    total["items"] = items
    return total


def room_stats(items, when, stale_min=STALE_MIN_DEFAULT):
    """작업방 요약 → 답 대기 · 승인 대기 · 멈춘 방 수 (방 제목은 보지 않습니다)."""
    waiting = review = 0
    for item in (items or []):
        if not isinstance(item, dict):
            continue
        if item.get("status") not in ROOM_ALIVE:
            continue
        step_status = item.get("stepStatus")
        if step_status == "waiting":
            waiting += 1
        elif step_status == "review":
            review += 1
    stale = 0
    if watchdog is not None and hasattr(watchdog, "stale_rooms"):
        try:
            stale = len(watchdog.stale_rooms(items, float(when), int(stale_min) * 60))
        except Exception:                      # noqa: BLE001 — 세지 못해도 나머지 줄은 만듭니다
            stale = 0
    return {"waiting": waiting, "review": review, "stale": stale,
            "total": waiting + review}


def wd_snapshot(status):
    """자동 감시 스냅샷 — 화면 · 알림에 쓰는 값 중 건수와 요약만."""
    if not isinstance(status, dict):
        return None
    return {"enabled": status.get("enabled") is True,
            "count": int(status.get("count") or 0),
            "roomCount": int(status.get("roomCount") or 0),
            "connectionCount": int(status.get("connectionCount") or 0),
            "summary": clean_line(status.get("summary") or "", 80)}


def drive_snapshot(status, waiting=0):
    """피클 드라이브 스냅샷 — 켜짐 · 연결 · 피클1 몫으로 기다리는 요청 건수만.

    폴더 경로는 담지 않습니다(이 PC 의 절대 경로). 글에 쓰는 오류 문구도 경로를 가립니다."""
    if not isinstance(status, dict):
        return None
    try:
        count = max(0, int(waiting or 0))
    except (TypeError, ValueError):
        count = 0
    return {"enabled": status.get("enabled") is True,
            "ready": status.get("ready") is True,
            "error": clean_line(status.get("folderError") or status.get("lastError") or "", 80),
            "waiting": count}


# ── 브리핑 글 ────────────────────────────────────────────────────────────────
def pr_lines(prs):
    """① 열린 PR · 검사 — 저장소별로 한 줄, 이름은 앞 몇 건만."""
    if not prs.get("open"):
        return ["열린 PR 없음"]
    out = []
    line = "열린 PR %d건 · 검사 통과 %d" % (prs["open"], prs["pass"])
    if prs.get("fail"):
        line += " · 실패 %d" % prs["fail"]
    if prs.get("pending"):
        line += " · 대기 %d" % prs["pending"]
    if prs.get("draft"):
        line += " (초안 %d)" % prs["draft"]
    out.append(line)
    if len(prs.get("repos") or []) > 1:        # 저장소가 여럿일 때만 저장소별로 한 줄씩
        for repo, row in prs.get("repos") or []:
            bits = []
            if row["fail"]:
                bits.append("실패 %d" % row["fail"])
            if row["pending"]:
                bits.append("대기 %d" % row["pending"])
            if row["pass"]:
                bits.append("통과 %d" % row["pass"])
            out.append("· %s PR %d건 — %s" % (repo, row["open"], " · ".join(bits) if bits else "검사 없음"))
    items = prs.get("items") or []
    if items:
        head = ", ".join(items[:PR_LIST_MAX])
        if len(items) > PR_LIST_MAX:
            head += " 외 %d건" % (len(items) - PR_LIST_MAX)
        out.append("· " + head)
    return out


def room_line(rooms):
    """② 작업방 — 답 · 승인 대기와 멈춘 방 수."""
    if not rooms.get("waiting") and not rooms.get("review") and not rooms.get("stale"):
        return "기다리는 작업방 없음 · 멈춘 방 없음"
    out = "답 대기 %d곳 · 승인 대기 %d곳" % (rooms.get("waiting") or 0, rooms.get("review") or 0)
    if rooms.get("stale"):
        out += " · 멈춘 방 %d곳" % rooms["stale"]
    return out


def wd_line(wd):
    """③ 자동 감시 — 문제 건수와 요약(연결 이름까지만)."""
    if wd is None:
        return "자동 감시 상태를 읽지 못했습니다"
    if wd.get("enabled") is not True:
        return "자동 감시 꺼짐"
    if not wd.get("count"):
        return "연결 · 감시 이상 없음"
    return "감시 중 문제 %d건 — %s" % (wd["count"], wd.get("summary") or "")


def drive_line(drive):
    """②-1 피클 드라이브 — 켜져 있고 기다리는 요청이나 연결 문제가 있을 때만 건수로 한 줄."""
    if not isinstance(drive, dict) or drive.get("enabled") is not True:
        return ""
    bits = []
    if drive.get("waiting"):
        bits.append("요청 %d건 대기" % drive["waiting"])
    if drive.get("error") or drive.get("ready") is not True:
        bits.append("연결 확인 필요")
    if not bits:
        return ""
    return "피클 드라이브 — " + " · ".join(bits)


def merged_line(prs):
    """④ 오늘 머지 — 있을 때만."""
    if not prs.get("mergedToday"):
        return ""
    return "오늘 머지 %d건" % prs["mergedToday"]


def briefing_lines(slot, prs, rooms, wd, drive=None):
    """브리핑 본문 줄 — 슬롯마다 순서만 조금 다릅니다(저녁은 머지를 앞에)."""
    out = pr_lines(prs)
    merged = merged_line(prs)
    if merged:
        out.insert(1, merged)
    out.append(room_line(rooms))
    drive_ln = drive_line(drive)
    if drive_ln:
        out.append(drive_ln)
    out.append(wd_line(wd))
    return [clean_line(line) for line in out if line]


def briefing_text(slot, when, prs, rooms, wd, time_label="", drive=None):
    """카톡 한 장 · 화면 미리보기에 쓰는 글 (머리 + 본문 + 안내 한 줄)."""
    label = SLOT_LABEL.get(slot, "브리핑")
    stamp = "%d/%d(%s) %s" % (when.month, when.day, DOW[when.weekday()],
                              time_label or when.strftime("%H:%M"))
    head = clean_line("Jin %s · %s" % (label, stamp), 120)
    lines = briefing_lines(slot, prs, rooms, wd, drive)
    if lines:
        lines.append("자세한 건 Jin 화면에서")
    return "\n".join([head] + lines)[:TEXT_MAX]


# ── 본체 ────────────────────────────────────────────────────────────────────
class Briefing:
    """설정 · 상태 · 브리핑 만들기 · 시각이 되면 한 번 보내기.

    rooms · watchdog · drive 는 서버가 쓰는 모듈 객체이고, 시험에서는 None 이나 가짜를 넣습니다.
    live 는 LIVE 상태 dict 를 돌려주는 함수(서버: data/live-state.local.json 또는 커밋된 파일),
    schedule 은 슬롯 시각을 돌려주는 함수(서버: 5단계 시간표의 2 · 4단계 시작 시각)입니다.
    """

    def __init__(self, data_dir, live=None, rooms=None, watchdog_obj=None, drive=None,
                 notify_dirs=None, log=None, errlog=None, clock=time.time, schedule=None):
        self.data = Path(data_dir)
        self.live = live
        self.rooms = rooms
        self.wd = watchdog_obj
        self.drive = drive                         # 피클 드라이브(rooms_drive) — 읽기만 합니다
        self.notify_dirs = notify_dirs        # None 이면 kakaobot_notify 가 폴더를 찾습니다(시험용)
        self.log_fn = log                     # 실행 로그 한 줄
        self.errlog = errlog                  # 오류 한 줄 (없으면 log_fn 으로)
        self.clock = clock
        self.schedule = schedule
        self.lock = threading.RLock()
        self._said = set()
        self.settings_file = self.data / SETTINGS_NAME
        self.state_file = self.data / STATE_NAME

    # ── 설정 ──
    @staticmethod
    def _defaults():
        return {"schema": SCHEMA_SETTINGS, "enabled": True, "sendKakao": True,
                "morningAt": "", "eveningAt": "", "pollSec": DEFAULT_POLL_SEC, "savedAt": ""}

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
                out["enabled"] = False
            if doc.get("sendKakao") is False:
                out["sendKakao"] = False
            for key in ("morningAt", "eveningAt"):
                if _hhmm(doc.get(key)) is not None:
                    out[key] = _mmss(_hhmm(doc[key]))
            try:
                out["pollSec"] = max(POLL_MIN, min(POLL_MAX, int(doc.get("pollSec", DEFAULT_POLL_SEC))))
            except (TypeError, ValueError):
                out["pollSec"] = DEFAULT_POLL_SEC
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

    def update_settings(self, enabled=None, send_kakao=None, morning_at=None, evening_at=None,
                        poll_sec=None):
        """브리핑 설정을 바꿉니다 — 값이 틀리면 BriefingError. 바뀐 설정을 돌려줍니다."""
        with self.lock:
            doc = dict(self.settings())
            if enabled is not None:
                if type(enabled) is not bool:
                    raise BriefingError("bad_enabled", "켜기 값은 true 또는 false 여야 합니다")
                doc["enabled"] = enabled
            if send_kakao is not None:
                if type(send_kakao) is not bool:
                    raise BriefingError("bad_send", "카톡 보내기 값은 true 또는 false 여야 합니다")
                doc["sendKakao"] = send_kakao
            if morning_at is not None:
                doc["morningAt"] = self._pick_time(morning_at, "morningAt")
            if evening_at is not None:
                doc["eveningAt"] = self._pick_time(evening_at, "eveningAt")
            if poll_sec is not None:
                if type(poll_sec) is bool or not isinstance(poll_sec, (int, float)):
                    raise BriefingError("bad_poll", "pollSec 은(는) 숫자로 보내 주세요")
                if not POLL_MIN <= int(poll_sec) <= POLL_MAX:
                    raise BriefingError("bad_poll", "pollSec 은(는) %d~%d 사이여야 합니다"
                                        % (POLL_MIN, POLL_MAX))
                doc["pollSec"] = int(poll_sec)
            self._save_settings(doc)
            return self.settings()

    @staticmethod
    def _pick_time(value, name):
        """'' 이면 '루프 시간표를 따름', 아니면 'HH:MM' 만 받습니다."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return ""
        minutes = _hhmm(value)
        if minutes is None:
            raise BriefingError("bad_" + name, "시각은 HH:MM 꼴로 보내 주세요")
        return _mmss(minutes)

    # ── 슬롯 시각 ──
    def times(self, now=None):
        """지금 쓰는 아침 · 저녁 시각 — 설정 > 5단계 시간표 > 기본값 순서로 정합니다."""
        out = dict(DEFAULT_TIMES)
        source = "default"
        if callable(self.schedule):
            try:
                sch = self.schedule()
            except Exception:                  # noqa: BLE001 — 시간표를 못 읽어도 브리핑은 돕니다
                sch = None
            if isinstance(sch, dict):
                for slot in SLOTS:
                    minutes = _hhmm(sch.get(slot))
                    if minutes is not None:
                        out[slot] = _mmss(minutes)
                        source = "schedule"
        st = self.settings()
        for slot, key in (("morning", "morningAt"), ("evening", "eveningAt")):
            minutes = _hhmm(st.get(key))
            if minutes is not None:
                out[slot] = _mmss(minutes)
                source = "setting"
        return out, source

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
            if not isinstance(doc.get("sent"), dict):
                doc["sent"] = {}
            if not isinstance(doc.get("latest"), dict):
                doc["latest"] = {}
            return doc

    def _save_state(self, doc):
        with self.lock:
            doc = dict(doc)
            doc["schema"] = SCHEMA_STATE
            sent = doc.get("sent") if isinstance(doc.get("sent"), dict) else {}
            if len(sent) > KEEP_DAYS:          # 오래된 날부터 — 하루에 한 칸입니다
                for old in sorted(sent)[: len(sent) - KEEP_DAYS]:
                    sent.pop(old, None)
            doc["sent"] = sent
            doc["updatedAt"] = now_iso(self.clock())
            self.data.mkdir(parents=True, exist_ok=True)
            tmp = self.state_file.with_name(self.state_file.name + ".tmp")
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(doc, f, ensure_ascii=False, indent=1)
                f.write("\n")
            os.replace(tmp, self.state_file)

    def sent_today(self, now=None):
        """오늘 슬롯별 보낸 기록 — {'morning': {...}, 'evening': {...}}."""
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        return dict(self.state()["sent"].get(day_key(now)) or {})

    # ── 자료 모으기 ──
    def _live_doc(self):
        if not callable(self.live):
            return {}
        try:
            doc = self.live()
        except Exception as e:                 # noqa: BLE001 — LIVE 를 못 읽어도 나머지 줄은 만듭니다
            self._log_once("LIVE 상태를 읽지 못했어요 (%s)" % type(e).__name__)
            return {}
        return doc if isinstance(doc, dict) else {}

    def _room_items(self):
        if self.rooms is None:
            return None
        try:
            return self.rooms.watch_rooms()
        except Exception as e:                 # noqa: BLE001
            self._log_once("작업방 상태를 읽지 못해 방 수를 세지 못했어요 (%s)" % type(e).__name__)
            return None

    def _stale_min(self):
        if self.wd is not None:
            try:
                return int(self.wd.settings().get("staleMin") or STALE_MIN_DEFAULT)
            except Exception:                  # noqa: BLE001
                pass
        return STALE_MIN_DEFAULT

    def _wd_status(self):
        if self.wd is None:
            return None
        try:
            return self.wd.status()
        except Exception as e:                 # noqa: BLE001
            self._log_once("자동 감시 상태를 읽지 못했어요 (%s)" % type(e).__name__)
            return None

    def _drive_status(self):
        """피클 드라이브 상태 — 폴더 경로는 빼고 읽습니다(드라이브 폴더는 건드리지 않음)."""
        if self.drive is None:
            return None
        try:
            return self.drive.status(show_folder=False)
        except TypeError:                      # 경로를 숨기는 인자가 없는 옛 객체
            try:
                return self.drive.status()
            except Exception as e:             # noqa: BLE001
                self._log_once("피클 드라이브 상태를 읽지 못했어요 (%s)" % type(e).__name__)
                return None
        except Exception as e:                 # noqa: BLE001
            self._log_once("피클 드라이브 상태를 읽지 못했어요 (%s)" % type(e).__name__)
            return None

    def _drive_waiting(self):
        """피클1 몫으로 답을 기다리는 요청 수 — 셀 수 없으면 0."""
        if self.drive is None:
            return 0
        fn = getattr(self.drive, "waiting_count", None)
        if callable(fn):
            try:
                return max(0, int(fn()))
            except Exception:                  # noqa: BLE001 — 못 세도 나머지 줄은 만듭니다
                return 0
        return 0

    def _drive_snapshot(self):
        """브리핑에 실을 피클 드라이브 요약 — 켜짐 · 대기 건수 · 연결 문제(경로 없음)."""
        return drive_snapshot(self._drive_status(), self._drive_waiting())

    def collect(self, now):
        live = self._live_doc()
        prs = pr_stats(live.get("outputs"), now)
        rooms = room_stats(self._room_items(), now.timestamp(), self._stale_min())
        return prs, rooms, wd_snapshot(self._wd_status())

    # ── 만들기 · 보내기 ──
    def build(self, slot, now=None, save_preview=True):
        """브리핑 한 장을 만듭니다 — 카톡은 보내지 않습니다."""
        if slot not in SLOTS:
            raise BriefingError("bad_slot", "slot 은 morning 또는 evening 이어야 합니다")
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        prs, rooms, wd = self.collect(now)
        drive = self._drive_snapshot()
        times, _source = self.times(now)
        text = briefing_text(slot, now, prs, rooms, wd, times.get(slot, ""), drive)
        doc = {"slot": slot, "date": day_key(now), "at": now_iso(now.timestamp()),
               "title": SLOT_LABEL[slot], "step": SLOT_STEP[slot], "time": times.get(slot, ""),
               "text": text, "lines": text.split("\n")[1:],
               "counts": {"pr": {k: prs[k] for k in ("open", "pass", "fail", "pending", "draft",
                                                     "mergedToday")},
                          "rooms": rooms, "watchdog": wd, "drive": drive}}
        if save_preview:
            with self.lock:
                st = self.state()
                latest = st["latest"] if isinstance(st.get("latest"), dict) else {}
                latest[slot] = {"at": doc["at"], "date": doc["date"], "time": doc["time"],
                                "title": doc["title"], "text": text, "lines": doc["lines"],
                                "counts": doc["counts"]}
                st["latest"] = latest
                self._save_state(st)
        return doc

    def send(self, slot, now=None):
        """브리핑을 만들고 카톡으로 한 번 보냅니다. 같은 날 같은 슬롯은 다시 보내지 않습니다."""
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        doc = self.build(slot, now)
        key = "briefing:%s:%s" % (doc["date"], slot)
        if kakaobot_notify is None:
            res = {"ok": False, "why": "no_module"}
        else:
            try:
                res = kakaobot_notify.send_notice(self.data, doc["text"], key,
                                                  dirs=self.notify_dirs, log=self._log_once)
            except Exception as e:             # noqa: BLE001 — 알림 때문에 브리핑이 멈추지 않게
                self._log_once("브리핑 카톡을 넣지 못했어요 (%s)" % type(e).__name__)
                res = {"ok": False, "why": "error"}
        entry = {"at": now_iso(now.timestamp()), "key": key, "tryAt": now_iso(now.timestamp()),
                 "ok": bool(res.get("ok")), "why": res.get("why") or "",
                 "skipped": res.get("skipped") or "", "pending": False, "sentAt": ""}
        if res.get("ok") and not res.get("skipped"):
            entry["sentAt"] = entry["at"]
        elif res.get("skipped"):
            entry["sentAt"] = entry["at"]      # 이미 넣은 알림 — 다시 넣지 않습니다
        else:
            entry["pending"] = True            # 카톡봇 폴더가 없다 · 못 썼다 — RETRY_SEC 뒤 다시
            self._log_once("브리핑 카톡을 넣지 못했어요 (%s: %s)" % (key, res.get("why", "")))
        with self.lock:
            st = self.state()
            day = st["sent"].setdefault(doc["date"], {})
            if not isinstance(day, dict):
                day = st["sent"][doc["date"]] = {}
            day[slot] = entry
            st["lastSentAt"] = entry["at"] if entry["sentAt"] else st.get("lastSentAt", "")
            self._save_state(st)
        return {"ok": bool(res.get("ok")), "why": res.get("why") or "",
                "skipped": res.get("skipped") or "", "pending": entry["pending"],
                "sentAt": entry["sentAt"], "briefing": doc}

    def build_now(self, slot="auto", send=False, now=None):
        """화면 [지금 브리핑 만들기] · [카톡으로 받기] — auto 면 지금 슬롯을 고릅니다."""
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        if slot in (None, "", "auto"):
            times, _source = self.times(now)
            cur = now.hour * 60 + now.minute
            slot = "evening" if cur >= (_hhmm(times.get("evening")) or 0) else "morning"
        if slot not in SLOTS:
            raise BriefingError("bad_slot", "slot 은 morning · evening · auto 중 하나여야 합니다")
        if send:
            out = self.send(slot, now)
            doc = dict(out["briefing"])
            doc["send"] = {k: out[k] for k in ("ok", "why", "skipped", "pending", "sentAt")}
            return doc
        return self.build(slot, now)

    # ── 시각이 되면 한 번 ──
    def due_slot(self, now=None):
        """지금 보내야 할 슬롯 — 시각이 지난 슬롯 중 가장 최근 것 하나, 오늘 아직 안 보냈을 때만."""
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        st = self.settings()
        if st["enabled"] is not True:
            return ""
        times, _source = self.times(now)
        cur = now.hour * 60 + now.minute
        passed = [(minute, slot) for slot, minute in
                  ((s, _hhmm(times.get(s))) for s in SLOTS) if minute is not None and cur >= minute]
        if not passed:
            return ""
        passed.sort()
        slot = passed[-1][1]
        have = self.sent_today(now).get(slot)
        if not isinstance(have, dict):
            return slot
        if have.get("sentAt"):
            return ""                          # 오늘 이 슬롯은 이미 보냈습니다
        tried = parse_iso(have.get("tryAt") or "")
        if have.get("pending") and (tried is None or now.timestamp() - tried >= RETRY_SEC):
            return slot
        return ""

    def tick(self, now=None):
        """한 번 살펴보고, 시각이 된 슬롯이 있으면 만들어 카톡으로 한 번 보냅니다."""
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        st = self.settings()
        res = {"at": now_iso(now.timestamp()), "enabled": st["enabled"] is True,
               "sendKakao": st["sendKakao"] is True, "slot": "", "sent": False, "skipped": ""}
        try:
            slot = self.due_slot(now)
        except Exception as e:                 # noqa: BLE001 — 스레드가 죽지 않게
            self._log_once("브리핑 시각을 보지 못했어요 (%s)" % type(e).__name__)
            slot = ""
        with self.lock:
            doc = self.state()
            doc["lastTickAt"] = res["at"]
            if slot:
                res["slot"] = slot
                if st["sendKakao"] is True:
                    out = self.send(slot, now)
                    res["sent"] = bool(out.get("ok") and not out.get("skipped"))
                    res["pending"] = bool(out.get("pending"))
                    res["why"] = out.get("why") or ""
                    doc = self.state()         # send 가 기록한 것을 그대로 다시 읽습니다
                    doc["lastTickAt"] = res["at"]
                else:
                    self.build(slot, now)      # 카톡은 끄고 화면 미리보기만 새로
                    doc = self.state()
                    day = doc["sent"].setdefault(day_key(now), {})
                    if isinstance(day, dict):
                        day[slot] = {"at": res["at"], "key": "briefing:%s:%s" % (day_key(now), slot),
                                     "tryAt": res["at"], "ok": False, "why": "kakao_off",
                                     "skipped": "kakao_off", "pending": False, "sentAt": ""}
                    doc["lastTickAt"] = res["at"]
                    res["skipped"] = "kakao_off"
            elif st["enabled"] is not True:
                res["skipped"] = "off"
            else:
                res["skipped"] = "wait"
            self._save_state(doc)
        return res

    # ── 화면 · API ──
    def status(self, now=None):
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        st = self.settings()
        doc = self.state()
        times, source = self.times(now)
        latest = doc.get("latest") if isinstance(doc.get("latest"), dict) else {}
        sent = self.sent_today(now)
        sent_view = {}
        for slot in SLOTS:
            entry = sent.get(slot) if isinstance(sent.get(slot), dict) else None
            sent_view[slot] = (entry or {}).get("sentAt") or ""
        due = ""
        try:
            due = self.due_slot(now)
        except Exception:                      # noqa: BLE001
            due = ""
        out = {"enabled": st["enabled"] is True, "sendKakao": st["sendKakao"] is True,
               "times": times, "source": source,
               "morningAt": st.get("morningAt") or "", "eveningAt": st.get("eveningAt") or "",
               "pollSec": st.get("pollSec"), "pollMin": POLL_MIN, "pollMax": POLL_MAX,
               "latest": {slot: (latest.get(slot) if isinstance(latest.get(slot), dict) else None)
                          for slot in SLOTS},
               "sentToday": sent_view, "due": due,
               "lastTickAt": doc.get("lastTickAt") or "", "lastSentAt": doc.get("lastSentAt") or "",
               "savedAt": st.get("savedAt") or "",
               "summary": "%s %s · %s %s" % (SLOT_LABEL["morning"], times["morning"],
                                             SLOT_LABEL["evening"], times["evening"])}
        return out

    def detail_text(self, now=None):
        """화면 한 줄 설명 — 시각과 오늘 보냈는지."""
        st = self.status(now)
        bits = []
        times = st["times"]
        today = st["sentToday"]
        bits.append("아침 %s %s" % (times["morning"], ("보냄" if today.get("morning") else "대기")))
        bits.append("저녁 %s %s" % (times["evening"], ("보냄" if today.get("evening") else "대기")))
        if st["enabled"] is not True:
            return "꺼짐 · " + " · ".join(bits)
        if st["sendKakao"] is not True:
            bits.append("카톡은 끄고 미리보기만")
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


def run_forever(br, stop_event, log=None, info=None):
    """서버 백그라운드 스레드 — 60초(설정)마다 시각을 보고, 때가 되면 한 장 보냅니다.

    log(글) 은 오류를, info(제목, 덧붙임) 는 브리핑을 보냈을 때 실행 로그 한 줄을 남길 때 부릅니다.
    """
    while not stop_event.is_set():
        try:
            res = br.tick()
            if info and res.get("sent"):
                info("브리핑 카톡 발송 · %s" % SLOT_LABEL.get(res.get("slot"), "브리핑"),
                     br.detail_text())
        except Exception as e:                 # noqa: BLE001 — 스레드가 죽지 않게
            if log:
                log(getattr(e, "message", None) or type(e).__name__)
        try:
            wait = max(POLL_MIN * 0.5, float(br.settings()["pollSec"]))
        except Exception:                      # noqa: BLE001
            wait = float(DEFAULT_POLL_SEC)
        stop_event.wait(wait)


def main():
    from console import safe_console          # 스크립트로 띄울 때만(같은 폴더)
    safe_console()
    ap = argparse.ArgumentParser(description="Jin 아침·저녁 자동 브리핑")
    ap.add_argument("--json", action="store_true", help="JSON 으로 출력")
    ap.add_argument("--slot", choices=("morning", "evening", "auto"), help="지금 브리핑을 만들어 봅니다")
    ap.add_argument("--send", action="store_true", help="--slot 과 함께 쓰면 카톡으로 한 번 보냅니다")
    ap.add_argument("--data", help="data 폴더 (기본: 저장소의 data)")
    args = ap.parse_args()
    data = Path(args.data) if args.data else SCRIPTS.parent / "data"
    rooms = wd = drive = None
    try:                                   # 서버와 같은 모듈을 그대로 씁니다
        import rooms as rooms_mod
        rooms = rooms_mod.RoomStore(data)
        import watchdog as wd_mod
        wd = wd_mod.Watchdog(data, rooms)
        import rooms_drive as drive_mod
        drive = drive_mod.PickleDrive(data, rooms) if rooms is not None else None
    except Exception as e:                 # noqa: BLE001 — 하나가 없어도 브리핑은 만듭니다
        print("일부 모듈을 불러오지 못했습니다: %s" % e)

    def live_doc():
        for name in ("live-state.local.json", "live-state.json"):
            path = data / name
            try:
                with open(path, encoding="utf-8") as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(doc, dict):
                return doc
        return {}

    br = Briefing(data, live=live_doc, rooms=rooms, watchdog_obj=wd, drive=drive,
                  log=lambda m: print("[briefing]", m))
    if args.slot:
        doc = br.build_now(args.slot, send=args.send)
        print(doc["text"] if args.json is False else json.dumps(doc, ensure_ascii=False))
        return 0
    st = br.status()
    if args.json:
        print(json.dumps(st, ensure_ascii=False))
    else:
        print("아침·저녁 브리핑:", br.detail_text())
        for slot in SLOTS:
            latest = st["latest"].get(slot)
            if latest and latest.get("text"):
                print()
                print(latest["text"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
