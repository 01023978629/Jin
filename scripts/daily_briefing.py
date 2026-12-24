#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin — 아침·저녁 자동 브리핑 (계획 3차).

일별 5단계 루프의 **아침 점검**(2단계)과 **저녁 검수·승인**(4단계) 시각에 맞춰, 대표님이 아침에 한 번 ·
저녁에 한 번 눈으로 확인하면 되는 것만 짧게 모아 카톡 '나와의 채팅' 에 남깁니다.

브리핑에 담는 것 (제목 · 동·호수 · 전화번호 · 경로는 넣지 않습니다)
  ⓪ PR 자료의 **기준 시각** — LIVE의 GitHub PR 조회 시각을 읽어
    `GitHub 자료 12/16 09:00 기준` 처럼 밝히고, 없거나 `LIVE_STALE_HOURS`(12시간)보다 오래되면
    `— 자료가 오래됨` 을 붙입니다(옛 동기화를 오늘 것처럼 읽지 않게).
  ① 열린 PR 목록(저장소 · 번호 · 초안 표시)과 검사 통과 / 실패 / 대기 건수 — 저장소별 요약
  ② 답 · 승인을 기다리는 작업방 수와 멈춘 작업방 수 (방은 id · 단계로만 셉니다)
  ②-1 피클 드라이브(scripts/rooms_drive.py) — 켜져 있고 대기 · 오류가 있을 때만 건수 한 줄
  ③ 자동 감시(scripts/watchdog.py) 스냅샷 — 감시 중인 문제 · 연결 오류 요약
  ④ 오늘 머지 · 완료 건수 (있을 때만)

시간표 · 단계 스위치
  · 슬롯 시각은 5단계 시간표의 2단계(아침 점검) · 4단계(저녁 검수·승인) 시작 시각을 따릅니다.
  · **2 · 4단계를 시간표에서 끄면 그 브리핑도 함께 꺼집니다** — 시간표 함수가 알려 준 `off` 를 보고
    자동 발송에서 뺍니다(화면의 [지금 브리핑 만들기] 로 눈으로 보는 것은 그대로 됩니다).

한 번만 보내기
  · 같은 날짜의 같은 슬롯(morning / evening)은 하루 한 번만 보냅니다. `data/briefing-state.json` 에
    보낸 기록을 남기고, 카톡 요청 큐(scripts/kakaobot_notify.py) 쪽에서도 같은 열쇠를 다시 쓰지 않습니다.
  · 하루가 지나면 그날 가장 최근 슬롯 하나만 보냅니다(PC 가 하루 종일 꺼져 있었어도 아침 · 저녁을
    한꺼번에 두 장 보내지 않게). 카톡봇 폴더가 없으면 pending 으로 두고 60초 뒤 다시 시도합니다.
  · **카톡봇이 꺼져 있어 요청만 넣고 아직 가지 않은 브리핑은 '보냄'으로 적지 않고 `queued` 로 남깁니다**
    (화면에는 '카톡봇 꺼짐 — 켜지면 갑니다' 로 보입니다).
  · 화면에서 [지금 브리핑 만들기] 는 **미리보기만** 만들고 카톡은 보내지 않습니다.
    [카톡으로 받기] 를 누르면 그 슬롯을 오늘 보낸 것으로 기록해, 시각이 되어도 또 보내지 않습니다.

설정 · 상태 파일
  · 설정 `data/briefing.json` — 켜기/끄기 · 카톡 보내기 · 슬롯 시각 직접 지정(비우면 루프 시간표를 따름)
  · 상태 `data/briefing-state.json` — 보낸 기록 · 최근 미리보기 (둘 다 Git 제외 · 정적 서빙 차단)

서버에서는 브리핑 직전 LIVE 기준 시각이 없거나 syncBeforeMin(기본 60분)을 넘으면
GitHub 원천 수집부터 LIVE 생성까지 한 번 시도합니다. 독립 실행은 저장된 자료만 읽습니다.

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
    from error_log import record_swallowed_error
except Exception:                             # noqa: BLE001 — 기록 모듈 없이도 동작
    def record_swallowed_error(where, exc):
        pass


try:
    import kakaobot_notify                    # 카톡봇 요청 폴더에 notify 한 장
except Exception as e:                             # noqa: BLE001 — 알림 모듈이 없어도 브리핑 조립은 돕니다
    record_swallowed_error("briefing.import_notify", e)
    kakaobot_notify = None

try:
    import watchdog                           # 멈춘 작업방을 세는 규칙을 그대로 씁니다
except Exception as e:                             # noqa: BLE001
    record_swallowed_error("briefing.import_watchdog", e)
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
LIVE_STALE_HOURS = 12                         # PR 자료가 이만큼 오래되면 '자료가 오래됨'
RETRY_SEC = 60                                # 카톡을 못 넣었을 때 다시 시도하는 간격(초)
TEXT_MAX = 600                                # 카톡 한 장에 담는 글자 수 (kakaobot_notify.NOTICE_MAX)
PR_LIST_MAX = 5                               # 브리핑에 이름을 적는 PR 수 (나머지는 건수로만)
KEEP_DAYS = 14                                # 보낸 기록은 이만큼만 남깁니다
PICKLE_STALE_MIN_DEFAULT = 180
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


def live_reference(live, now=None):
    """LIVE(PR) 자료의 기준 시각 — 글에 실을 한 줄과 오래됨 여부.

    PR 조회 시각(이전 형식은 LIVE 생성 시각)을 읽고, 없거나 LIVE_STALE_HOURS 보다 오래되면 '자료가 오래됨' 을 붙입니다.
    돌려주는 값: {'label','at','stale','missing','line'} — line 이 브리핑 본문에 들어갈 한 줄입니다.
    """
    if not isinstance(live, dict) or not live:
        return {"label": "", "at": "", "stale": True, "missing": True,
                "line": "GitHub 자료 없음 — 자료가 오래됨"}
    # build_live_state.py 가 만드는 파일은 LIVE 설명을 `live` 안에 둡니다(`live.generatedAt`).
    # 시험 · 다른 모듈이 문서 맨 위에 바로 넣은 경우도 받습니다.
    meta = live.get("live") if isinstance(live.get("live"), dict) else live
    github = meta.get("github") or {}
    failed = github.get("failedRepos") or []
    warning = " · 조회 실패 " + ", ".join(failed) if failed else ""
    label = "" if github else " ".join(str(meta.get("generatedLabel") or "").split())
    at = parse_iso(github.get("observedAt") if github else meta.get("generatedAt"))
    now_ts = now.timestamp() if isinstance(now, datetime) else (parse_iso(now) if now else None)
    if at is not None:
        if not label:
            dt = datetime.fromtimestamp(at, KST)
            label = "%d/%d %s" % (dt.month, dt.day, dt.strftime("%H:%M"))
        stale = github.get("allFailed") is True or (now_ts is not None and (now_ts - at) > LIVE_STALE_HOURS * 3600)
        line = "GitHub 자료 %s 기준" % label
        if stale:
            line += " — 자료가 오래됨"
        return {"label": label, "at": now_iso(at), "stale": stale, "missing": False, "line": line + warning}
    # 기준 시각이 아예 없는 상태 파일 — 얼마나 된 자료인지 말할 수 없으니 오래된 것으로 봅니다.
    head = ("GitHub 자료 %s 기준" % label) if label else "GitHub 자료 기준 시각 모름"
    return {"label": label, "at": "", "stale": True, "missing": False, "line": head + " — 자료가 오래됨" + warning}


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


def room_stats(items, when, stale_min=STALE_MIN_DEFAULT, pickle_stale_min=PICKLE_STALE_MIN_DEFAULT):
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
            overdue = watchdog.stale_rooms(items, float(when), int(stale_min) * 60, int(pickle_stale_min) * 60)
            stale = watchdog.issue_summary(overdue)["stalledRoomCount"]
        except Exception as e:                      # noqa: BLE001 — 세지 못해도 나머지 줄은 만듭니다
            record_swallowed_error("briefing.stale_count", e)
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
            "stalledRoomCount": int(status.get("stalledRoomCount") or 0),
            "reviewCount": int(status.get("reviewCount") or 0),
            "connectionCount": int(status.get("connectionCount") or 0),
            "kakaoBlocked": status.get("kakaoBlocked") is True,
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
def pr_lines(prs, ref=None):
    """⓪ 자료 기준 시각 + ① 열린 PR · 검사 — 저장소별로 한 줄, 이름은 앞 몇 건만."""
    if prs.get("noData"):
        return ["GitHub 자료 없음 — 열린 PR을 세지 못했습니다"]
    out = []
    if isinstance(ref, dict) and ref.get("line"):
        out.append(ref["line"])
    if not prs.get("open"):
        out.append("열린 PR 없음")
        return out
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
    label = "자동 감시" if wd.get("reviewCount") else "감시 중 문제"
    return "%s %d건 — %s" % (label, wd["count"], wd.get("summary") or "")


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


def briefing_lines(slot, prs, rooms, wd, drive=None, ref=None):
    """브리핑 본문 줄 — 슬롯마다 순서만 조금 다릅니다(저녁은 머지를 앞에)."""
    out = pr_lines(prs, ref)
    merged = merged_line(prs)
    if merged:
        # 자료 기준 시각 줄이 있으면 그 뒤(첫 PR 요약 다음)에 넣습니다.
        pos = 2 if (isinstance(ref, dict) and ref.get("line") and not prs.get("noData")) else 1
        out.insert(min(pos, len(out)), merged)
    out.append(room_line(rooms))
    drive_ln = drive_line(drive)
    if drive_ln:
        out.append(drive_ln)
    out.append(wd_line(wd))
    return [clean_line(line) for line in out if line]


def briefing_text(slot, when, prs, rooms, wd, time_label="", drive=None, ref=None):
    """카톡 한 장 · 화면 미리보기에 쓰는 글 (머리 + 본문 + 안내 한 줄)."""
    label = SLOT_LABEL.get(slot, "브리핑")
    stamp = "%d/%d(%s) %s" % (when.month, when.day, DOW[when.weekday()],
                              time_label or when.strftime("%H:%M"))
    head = clean_line("Jin %s · %s" % (label, stamp), 120)
    lines = briefing_lines(slot, prs, rooms, wd, drive, ref)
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
                 notify_dirs=None, log=None, errlog=None, clock=time.time, schedule=None, sync=None):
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
        self.sync = sync
        self.lock = threading.RLock()
        self._said = set()
        self.settings_file = self.data / SETTINGS_NAME
        self.state_file = self.data / STATE_NAME

    # ── 설정 ──
    @staticmethod
    def _defaults():
        return {"schema": SCHEMA_SETTINGS, "enabled": True, "sendKakao": True,
                "syncBefore": True, "syncBeforeMin": 60, "syncTimeoutSec": 120,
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
            out["syncBefore"] = doc.get("syncBefore") is not False
            for key in ("syncBeforeMin", "syncTimeoutSec"):
                if type(doc.get(key)) is int and 0 < doc[key] <= threading.TIMEOUT_MAX:
                    out[key] = doc[key]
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
                        poll_sec=None, sync_before=None, sync_before_min=None, sync_timeout_sec=None):
        """브리핑 설정을 바꿉니다 — 값이 틀리면 BriefingError. 바뀐 설정을 돌려줍니다."""
        with self.lock:
            doc = dict(self.settings())
            if sync_before is not None:
                if type(sync_before) is not bool:
                    raise BriefingError("bad_sync_before", "syncBefore는 true 또는 false여야 합니다")
                doc["syncBefore"] = sync_before
            for key, value in (("syncBeforeMin", sync_before_min), ("syncTimeoutSec", sync_timeout_sec)):
                if value is not None:
                    if type(value) is not int or not 0 < value <= threading.TIMEOUT_MAX:
                        raise BriefingError("bad_sync_limit", "%s 값은 양의 정수여야 합니다" % key)
                    doc[key] = value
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
        """지금 쓰는 아침 · 저녁 시각과 꺼진 슬롯 — 설정 > 5단계 시간표 > 기본값 순서로 정합니다.

        돌려주는 값: ({"morning": "06:17", "evening": "18:00"}, 출처, [꺼진 슬롯]).
        시간표 함수가 `off` 로 알려 준 슬롯(2 · 4단계를 끈 경우)은 자동 발송에서 뺍니다.
        """
        out = dict(DEFAULT_TIMES)
        source = "default"
        off = []
        if callable(self.schedule):
            try:
                sch = self.schedule()
            except Exception as e:                  # noqa: BLE001 — 시간표를 못 읽어도 브리핑은 돕니다
                record_swallowed_error("briefing.schedule", e)
                sch = None
            if isinstance(sch, dict):
                for slot in SLOTS:
                    minutes = _hhmm(sch.get(slot))
                    if minutes is not None:
                        out[slot] = _mmss(minutes)
                        source = "schedule"
                raw_off = sch.get("off")
                if isinstance(raw_off, (list, tuple, set)):
                    off = [s for s in SLOTS if s in raw_off]
                elif isinstance(sch.get("on"), dict):       # 다른 꼴로 넘겨도 받습니다
                    off = [s for s in SLOTS if sch["on"].get(s) is False]
        st = self.settings()
        for slot, key in (("morning", "morningAt"), ("evening", "eveningAt")):
            minutes = _hhmm(st.get(key))
            if minutes is not None:
                out[slot] = _mmss(minutes)
                source = "setting"
        return out, source, off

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
            record_swallowed_error("briefing.live", e)
            self._log_once("LIVE 상태를 읽지 못했어요 (%s)" % type(e).__name__)
            return {}
        return doc if isinstance(doc, dict) else {}

    def _room_items(self):
        if self.rooms is None:
            return None
        try:
            return self.rooms.watch_rooms()
        except Exception as e:                 # noqa: BLE001
            record_swallowed_error("briefing.rooms", e)
            self._log_once("작업방 상태를 읽지 못해 방 수를 세지 못했어요 (%s)" % type(e).__name__)
            return None

    def _stale_minutes(self):
        if self.wd is not None:
            try:
                settings = self.wd.settings()
                return (int(settings.get("staleMin") or STALE_MIN_DEFAULT),
                        int(settings.get("pickleStaleMin") or PICKLE_STALE_MIN_DEFAULT))
            except Exception as e:                  # noqa: BLE001
                record_swallowed_error("briefing.stale_minutes", e)
                pass
        return STALE_MIN_DEFAULT, PICKLE_STALE_MIN_DEFAULT

    def _wd_status(self):
        if self.wd is None:
            return None
        try:
            return self.wd.status()
        except Exception as e:                 # noqa: BLE001
            record_swallowed_error("briefing.watchdog_status", e)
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
                record_swallowed_error("briefing.drive_status", e)
                self._log_once("피클 드라이브 상태를 읽지 못했어요 (%s)" % type(e).__name__)
                return None
        except Exception as e:                 # noqa: BLE001
            record_swallowed_error("briefing.drive_status", e)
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
            except Exception as e:                  # noqa: BLE001 — 못 세도 나머지 줄은 만듭니다
                record_swallowed_error("briefing.drive_waiting", e)
                return 0
        return 0

    def _drive_snapshot(self):
        """브리핑에 실을 피클 드라이브 요약 — 켜짐 · 대기 건수 · 연결 문제(경로 없음)."""
        return drive_snapshot(self._drive_status(), self._drive_waiting())

    def collect(self, now):
        """PR · 작업방 · 감시 요약 — 화면 · 다른 모듈이 쓰는 짧은 길(자료 기준 시각은 빼고)."""
        prs, rooms, wd, _ref, _live = self.collect_all(now)
        return prs, rooms, wd

    def collect_all(self, now, live=None):
        """collect + 자료 기준 시각 + LIVE 상태 그 자체 (build 안에서 한 번만 읽게)."""
        if live is None:
            live = self._live_doc()
        has_data = bool(isinstance(live, dict) and live)
        prs = pr_stats(live.get("outputs"), now)
        prs["noData"] = not has_data
        rooms = room_stats(self._room_items(), now.timestamp(), *self._stale_minutes())
        return prs, rooms, wd_snapshot(self._wd_status()), live_reference(live, now), has_data

    # ── 만들기 · 보내기 ──
    def _before_build(self, now):
        """동기화가 끝난 경우만 LIVE를 다시 읽고, 그 외에는 처음 읽은 자료를 씁니다."""
        live = self._live_doc()
        if self.sync is None:
            return live, None
        settings = self.settings()
        ref = live_reference(live, now)
        at = parse_iso(ref["at"])
        start = time.monotonic()
        if not settings["syncBefore"]:
            reason = "disabled"
        elif not ref["stale"] and at is not None and now.timestamp() - at <= settings["syncBeforeMin"] * 60:
            reason = "fresh"
        else:
            try:
                result = self.sync(settings["syncTimeoutSec"])
                if result.get("ok") and not result.get("fallback"):
                    updated = self._live_doc()
                    reason = "" if updated else "failed"
                    live = updated or live
                else:
                    reason = result.get("reason") or "failed"
                    if reason == "github_failed":
                        live = self._live_doc() or live
            except Exception as exc:
                record_swallowed_error("briefing.sync", exc)
                reason = "failed"
        ms = round((time.monotonic() - start) * 1000)
        labels = {"": "완료", "disabled": "건너뜀 · 설정 꺼짐", "fresh": "건너뜀 · 최신 자료",
                  "busy": "건너뜀 · 동기화 중", "timeout": "시간 초과",
                  "sources_missing": "건너뜀 · 원천 자료 없음", "source_gap": "건너뜀 · 원천 자료 부족"}
        self._log("브리핑 전 동기화 %s · %dms" % (labels.get(reason, "실패"), ms))
        return live, {"at": now_iso(now.timestamp()), "ok": not reason, "elapsedMs": ms,
                      "reason": reason}

    def build(self, slot, now=None, save_preview=True):
        """브리핑 한 장을 만듭니다 — 카톡은 보내지 않습니다."""
        if slot not in SLOTS:
            raise BriefingError("bad_slot", "slot 은 morning 또는 evening 이어야 합니다")
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        live, sync_result = self._before_build(now)
        prs, rooms, wd, ref, _has_data = self.collect_all(now, live)
        drive = self._drive_snapshot()
        times, _source, off = self.times(now)
        text = briefing_text(slot, now, prs, rooms, wd, times.get(slot, ""), drive, ref)
        doc = {"slot": slot, "date": day_key(now), "at": now_iso(now.timestamp()),
               "title": SLOT_LABEL[slot], "step": SLOT_STEP[slot], "time": times.get(slot, ""),
               "stepOff": slot in off, "text": text, "lines": text.split("\n")[1:],
               "liveRef": ref,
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
                if sync_result is not None:
                    st["lastSyncBefore"] = sync_result
                self._save_state(st)
        return doc

    def _slot_until(self, doc, now):
        """다음 활성 슬롯이나 자정까지 유효합니다. 지난 슬롯의 수동 발송은 당일 자정까지입니다."""
        times, _source, off = self.times(now)
        current = now.hour * 60 + now.minute
        slot_minute = _hhmm(doc["time"])
        start = max(current, slot_minute if slot_minute is not None else current)
        other_times = (_hhmm(times[slot]) for slot in SLOTS if slot != doc["slot"] and slot not in off)
        end = min((minute for minute in other_times if minute is not None and minute > start), default=1440)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return now_iso((midnight + timedelta(minutes=end)).timestamp())

    def send(self, slot, now=None):
        """브리핑을 만들고 카톡으로 한 번 보냅니다. 같은 날 같은 슬롯은 다시 보내지 않습니다.

        카톡봇이 꺼져 있어 요청만 넣고 아직 가지 않은 때는 `sentAt` 을 비우고 `queuedAt` · delivery='queued'
        로 남깁니다 — 보냈다고 적으면 화면이 거짓으로 '보냄' 을 보입니다.
        """
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        doc = self.build(slot, now)
        with self.lock:
            return self._send_built(doc, now)

    def _kakao_blocked(self, doc):
        """감시 설정과 무관하게 현재 상태를 우선하고, 확인할 수 없으면 마지막 판정을 씁니다."""
        try:
            import kakaobot_status
            current = kakaobot_status.summarize()
            if current.get("kakaoBlocked"):
                return True
            if current.get("fresh") and current.get("running") and not current.get("paused"):
                return False
        except Exception as e:
            record_swallowed_error("briefing.kakaobot_status", e)
        return bool((doc["counts"].get("watchdog") or {}).get("kakaoBlocked"))

    def _send_built(self, doc, now):
        slot = doc["slot"]
        key = "briefing:%s:%s" % (doc["date"], slot)
        previous = self.sent_today(now).get(slot)
        if not isinstance(previous, dict):
            previous = {}
        until = previous.get("until") or self._slot_until(doc, now)
        attempt = int(previous.get("attempt") or 0)
        if previous.get("skipped") == "stale" and previous.get("pending"):
            attempt += 1
        if attempt:
            key += ":%d" % attempt
        expires = parse_iso(until)
        if expires is not None and now.timestamp() >= expires and not (
                previous.get("sentAt") or previous.get("queuedAt")):
            res = {"ok": False, "skipped": "stale"}
        elif self._kakao_blocked(doc):
            res = {"ok": False, "why": "kakao_blocked"}
        elif kakaobot_notify is None:
            res = {"ok": False, "why": "no_module"}
        else:
            try:
                res = kakaobot_notify.send_notice(self.data, doc["text"], key,
                                                  dirs=self.notify_dirs, log=self._log_once, until=until)
            except Exception as e:             # noqa: BLE001 — 알림 때문에 브리핑이 멈추지 않게
                record_swallowed_error("briefing.notify", e)
                self._log_once("브리핑 카톡을 넣지 못했어요 (%s)" % type(e).__name__)
                res = {"ok": False, "why": "error"}
        entry = {"at": now_iso(now.timestamp()), "key": key, "tryAt": now_iso(now.timestamp()),
                 "ok": bool(res.get("ok")), "why": res.get("why") or "",
                 "skipped": res.get("skipped") or "", "pending": False, "sentAt": "",
                 "queuedAt": "", "queuedFile": "", "delivery": "pending",
                 "until": until, "attempt": attempt, "stepOff": doc.get("stepOff") is True}
        if res.get("ok") and not res.get("skipped"):
            entry["queuedAt"] = entry["at"]
            entry["queuedFile"] = Path(res.get("file") or "").name if res.get("file") else ""
            if self._bot_ready():
                entry["sentAt"] = entry["at"]            # 카톡봇이 읽어 바로 가는 상태
                entry["delivery"] = "sent"
            else:
                entry["delivery"] = "queued"             # 카톡봇이 꺼져 있음 — 보냄으로 적지 않습니다
        elif res.get("why") == "kakao_blocked":
            entry["delivery"] = "kakao_blocked"
            entry["pending"] = True
            if previous.get("sentAt") or previous.get("queuedAt"):
                entry = previous
        elif res.get("skipped") == "stale":
            entry["until"] = res.get("until") or until
            self._record_stale(entry, now)
        elif res.get("skipped"):
            entry["queuedAt"] = entry["at"]              # 이미 넣은 알림 — 다시 넣지 않습니다
            entry["queuedFile"] = self._notice_file_name(key)
            entry["delivery"] = "queued"
        else:
            entry["pending"] = True                    # 카톡봇 폴더가 없다 · 못 썼다 — RETRY_SEC 뒤 다시
            self._log_once("브리핑 카톡을 넣지 못했어요 (%s: %s)" % (key, res.get("why", "")))
        st = self.state()
        day = st["sent"].setdefault(doc["date"], {})
        if not isinstance(day, dict):
            day = st["sent"][doc["date"]] = {}
        if entry["skipped"] == "seen" and previous.get("sentAt"):
            entry = previous                    # 이미 보낸 슬롯의 기록을 보존합니다
        day[slot] = entry
        if entry["sentAt"]:
            st["lastSentAt"] = max(st.get("lastSentAt") or "", entry["sentAt"])
        elif entry["skipped"] == "stale" and previous.get("sentAt"):
            self._refresh_last_sent(st)
        self._save_state(st)
        return {"ok": bool(res.get("ok")), "why": res.get("why") or "",
                "skipped": res.get("skipped") or "", "pending": entry["pending"],
                "sentAt": entry["sentAt"], "queuedAt": entry["queuedAt"],
                "delivery": entry["delivery"], "briefing": doc}

    def _bot_ready(self):
        """카톡봇이 지금 요청을 읽어 보낼 수 있는지 — 아니면 '보냄'으로 적지 않습니다."""
        if kakaobot_notify is None or not hasattr(kakaobot_notify, "bot_state"):
            return False
        try:
            return kakaobot_notify.bot_state() == "on"
        except Exception as e:                      # noqa: BLE001 — 모르면 보내지 않은 것으로 봅니다
            record_swallowed_error("briefing.bot_state", e)
            return False

    def _notice_file_name(self, key):
        """보낸 기록(rooms-kakao-notify.json)에 남은 이 열쇠의 요청 파일 이름 — 모르면 ''."""
        if kakaobot_notify is None or not hasattr(kakaobot_notify, "notice_file"):
            return ""
        try:
            return kakaobot_notify.notice_file(self.data, key) or ""
        except Exception as e:                      # noqa: BLE001
            record_swallowed_error("briefing.notice_file", e)
            return ""

    @staticmethod
    def _record_stale(entry, now):
        expires = parse_iso(entry.get("until"))
        entry.update(ok=False, skipped="stale", queuedAt="", queuedFile="", sentAt="",
                     pending=expires is not None and now.timestamp() < expires,
                     tryAt=now_iso(now.timestamp()))
        entry["delivery"] = "pending" if entry["pending"] else "expired"

    @staticmethod
    def _refresh_last_sent(st):
        st["lastSentAt"] = max((entry["sentAt"] for day in st["sent"].values() if isinstance(day, dict)
                                for entry in day.values() if isinstance(entry, dict) and entry.get("sentAt")),
                               default="")

    def promote_queued(self, now=None):
        """카톡봇이 꺼져 요청만 넣어 둔(queued) 브리핑 중, 봇이 켜져 요청 파일을 처리한 것을 '보냄'으로 승격합니다.

        카톡봇은 알림을 하고 나면 요청 파일을 requests\\done 으로 옮깁니다 — 봇이 켜져 있고 그 파일이
        요청 폴더에 없으면 결과를 확인하고, 만료 결과가 없을 때 sentAt · lastSentAt 을 채웁니다.
        폴더를 확인하지 못하면 보냈다고 적지 않습니다. 돌려주는 값: 승격한 건수.
        """
        if not self._bot_ready():
            return 0
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        stamp = now_iso(now.timestamp())
        done = 0
        stale = False
        folder = kakaobot_notify.requests_dir(self.notify_dirs)
        with self.lock:
            st = self.state()
            days = st.get("sent") if isinstance(st.get("sent"), dict) else {}
            for day in days.values():
                if not isinstance(day, dict):
                    continue
                for slot in SLOTS:
                    entry = day.get(slot)
                    if not isinstance(entry, dict):
                        continue
                    if not entry.get("queuedAt"):
                        continue
                    name = entry.get("queuedFile") or ""
                    if kakaobot_notify.notice_pending(folder, name):
                        continue                    # 아직 요청 파일이 남아 있습니다
                    result = kakaobot_notify.notice_result(folder, name)
                    if result and result.get("skipped") == "stale":
                        self._record_stale(entry, now)
                        stale = True
                        continue
                    if entry.get("sentAt"):
                        continue
                    entry["sentAt"] = stamp
                    entry["delivery"] = "sent"
                    st["lastSentAt"] = stamp
                    done += 1
            if stale:
                self._refresh_last_sent(st)
            if done or stale:
                self._save_state(st)
        return done

    def build_now(self, slot="auto", send=False, now=None):
        """화면 [지금 브리핑 만들기] · [카톡으로 받기] — auto 면 지금 슬롯을 고릅니다."""
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        if slot in (None, "", "auto"):
            times, _source, _off = self.times(now)
            cur = now.hour * 60 + now.minute
            ev = _hhmm(times.get("evening"))
            # 00:00(0분)도 진짜 저녁 시각입니다 — `or 0` 으로 뭉개면 자정 설정이 깨집니다
            slot = "evening" if (ev is not None and cur >= ev) else "morning"
        if slot not in SLOTS:
            raise BriefingError("bad_slot", "slot 은 morning · evening · auto 중 하나여야 합니다")
        if send:
            out = self.send(slot, now)
            doc = dict(out["briefing"])
            doc["send"] = {k: out[k] for k in ("ok", "why", "skipped", "pending", "sentAt",
                                               "queuedAt", "delivery")}
            return doc
        return self.build(slot, now)

    # ── 시각이 되면 한 번 ──
    def due_slot(self, now=None):
        """지금 보내야 할 슬롯 — 시각이 지난 슬롯 중 가장 최근 것 하나, 오늘 아직 안 보냈을 때만."""
        now = now or datetime.fromtimestamp(float(self.clock()), KST)
        st = self.settings()
        if st["enabled"] is not True:
            return ""
        times, _source, off = self.times(now)
        cur = now.hour * 60 + now.minute
        passed = [(minute, slot) for slot, minute in
                  ((s, _hhmm(times.get(s))) for s in SLOTS if s not in off)
                  if minute is not None and cur >= minute]
        if not passed:
            return ""
        passed.sort()
        slot = passed[-1][1]
        have = self.sent_today(now).get(slot)
        if not isinstance(have, dict):
            return slot
        if have.get("sentAt") or have.get("queuedAt"):
            return ""                          # 오늘 이 슬롯은 이미 보냈거나 카톡봇 차례에 넣어 두었습니다
        tried = parse_iso(have.get("tryAt") or "")
        if have.get("pending") and (tried is None or now.timestamp() - tried >= RETRY_SEC):
            return slot
        return ""

    def tick(self, now=None):
        """한 번 살펴보고, 시각이 된 슬롯이 있으면 만들어 카톡으로 한 번 보냅니다."""
        started = float(self.clock())
        now = now or datetime.fromtimestamp(started, KST)
        try:
            self.promote_queued(now)           # 카톡봇이 켜져 요청을 처리한 대기 브리핑을 보냄으로
        except Exception as e:                 # noqa: BLE001 — 승격을 못 해도 브리핑은 돕니다
            record_swallowed_error("briefing.promote_queued", e)
            self._log_once("카톡봇 대기 브리핑 상태를 살피지 못했어요 (%s)" % type(e).__name__)
        st = self.settings()
        res = {"at": now_iso(now.timestamp()), "enabled": st["enabled"] is True,
               "sendKakao": st["sendKakao"] is True, "slot": "", "sent": False, "queued": False,
               "skipped": ""}
        try:
            slot = self.due_slot(now)
        except Exception as e:                 # noqa: BLE001 — 스레드가 죽지 않게
            record_swallowed_error("briefing.due_slot", e)
            self._log_once("브리핑 시각을 보지 못했어요 (%s)" % type(e).__name__)
            slot = ""
        # 동기화를 기다리는 동안 상태 조회와 설정 저장을 막지 않습니다.
        built = self.build(slot, now) if slot else None
        with self.lock:
            # 대기 중 수동 발송이나 설정 변경이 있었으면 같은 열쇠를 다시 넣지 않습니다.
            if slot:
                st = self.settings()
                res.update(enabled=st["enabled"], sendKakao=st["sendKakao"])
                now += timedelta(seconds=float(self.clock()) - started)
                res["at"] = now_iso(now.timestamp())
                if day_key(now) != built["date"] or self.due_slot(now) != slot:
                    slot = ""
            doc = self.state()
            doc["lastTickAt"] = res["at"]
            if slot:
                res["slot"] = slot
                if st["sendKakao"] is True:
                    out = self._send_built(built, now)
                    res["sent"] = bool(out.get("sentAt"))            # 카톡으로 실제 간 때만
                    res["queued"] = bool(out.get("queuedAt")) and not bool(out.get("sentAt"))
                    res["pending"] = bool(out.get("pending"))
                    res["why"] = out.get("why") or ""
                    doc = self.state()         # send 가 기록한 것을 그대로 다시 읽습니다
                    doc["lastTickAt"] = res["at"]
                else:
                    day = doc["sent"].setdefault(day_key(now), {})
                    if isinstance(day, dict):
                        day[slot] = {"at": res["at"], "key": "briefing:%s:%s" % (day_key(now), slot),
                                     "tryAt": res["at"], "ok": False, "why": "kakao_off",
                                     "skipped": "kakao_off", "pending": False, "sentAt": "",
                                     "queuedAt": "", "delivery": "kakao_off"}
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
        times, source, off = self.times(now)
        latest = doc.get("latest") if isinstance(doc.get("latest"), dict) else {}
        sent = self.sent_today(now)
        sent_view = {}
        queued_view = {}
        for slot in SLOTS:
            entry = sent.get(slot) if isinstance(sent.get(slot), dict) else None
            sent_view[slot] = (entry or {}).get("sentAt") or ""
            queued_view[slot] = "" if sent_view[slot] else ((entry or {}).get("queuedAt") or "")
        due = ""
        try:
            due = self.due_slot(now)
        except Exception as e:                      # noqa: BLE001
            record_swallowed_error("briefing.due_slot", e)
            due = ""
        out = {"enabled": st["enabled"] is True, "sendKakao": st["sendKakao"] is True,
               "syncBefore": st["syncBefore"], "syncBeforeMin": st["syncBeforeMin"],
               "syncTimeoutSec": st["syncTimeoutSec"], "lastSyncBefore": doc.get("lastSyncBefore"),
               "times": times, "source": source, "off": off,
               "morningAt": st.get("morningAt") or "", "eveningAt": st.get("eveningAt") or "",
               "pollSec": st.get("pollSec"), "pollMin": POLL_MIN, "pollMax": POLL_MAX,
               "latest": {slot: (latest.get(slot) if isinstance(latest.get(slot), dict) else None)
                          for slot in SLOTS},
               "sentToday": sent_view, "queuedToday": queued_view, "due": due,
               "lastTickAt": doc.get("lastTickAt") or "", "lastSentAt": doc.get("lastSentAt") or "",
               "savedAt": st.get("savedAt") or "",
               "stepOff": {slot: slot in off for slot in SLOTS},
               "summary": "%s %s · %s %s" % (SLOT_LABEL["morning"], times["morning"],
                                             SLOT_LABEL["evening"], times["evening"])}
        return out

    @staticmethod
    def _slot_word(today, queued, slot, off=()):
        """오늘 이 슬롯이 어떻게 되었는지 — 단계를 꺼 두었으면 그 까닭을 먼저 말합니다."""
        if slot in off:
            return "단계 꺼짐 — 보내지 않음"
        if today.get(slot):
            return "보냄"
        if queued.get(slot):
            return "카톡봇 꺼짐 — 켜지면 감"
        return "대기"

    def detail_text(self, now=None):
        """화면 한 줄 설명 — 시각과 오늘 보냈는지(카톡봇이 꺼져 대기 중인 것은 구분해서)."""
        st = self.status(now)
        bits = []
        times = st["times"]
        today = st["sentToday"]
        queued = st.get("queuedToday") or {}
        off = st.get("off") or []
        for slot in SLOTS:
            word = self._slot_word(today, queued, slot, off)
            bits.append("%s %s %s" % (SLOT_LABEL[slot].split()[0], times[slot], word))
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
            except Exception as e:                  # noqa: BLE001
                record_swallowed_error("briefing.log", e)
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
            if info:
                if res.get("sent"):
                    info("브리핑 카톡 발송 · %s" % SLOT_LABEL.get(res.get("slot"), "브리핑"),
                         br.detail_text())
                elif res.get("queued"):
                    info("브리핑 카톡 대기 · 카톡봇이 켜지면 감", br.detail_text())
        except Exception as e:                 # noqa: BLE001 — 스레드가 죽지 않게
            record_swallowed_error("briefing.loop", e)
            if log:
                log(getattr(e, "message", None) or type(e).__name__)
        try:
            wait = max(POLL_MIN * 0.5, float(br.settings()["pollSec"]))
        except Exception as e:                      # noqa: BLE001
            record_swallowed_error("briefing.loop_settings", e)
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
        record_swallowed_error("briefing.import", e)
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
