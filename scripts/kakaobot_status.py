#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin — 카톡봇이 켜져 있는지 요약합니다 (이 PC 에서만).

카톡봇은 PC 의 `문서\\mm-kakaobot` 폴더에서 돌고, 켜져 있는 동안 5초마다
`status.json`(running · paused · 방마다 okAt/err · photoJobs)을 씁니다.
v1.9.15 부터 이 파일은 구글 드라이브 동기화 밖인 `%LOCALAPPDATA%\\mm-kakaobot\\run\\status.json` 에 있고,
예전 판 · 시험 사본은 `data\\status.json` 에 씁니다. 둘 다 있으면 최근에 쓰인 쪽을 읽습니다.
멈춤 중이면 `data\\pause.json`({"until": 시각}) 이 있고, 그 시각이 지나면 멈춤이 아닙니다.

이 스크립트는 그 파일을 **읽기만** 하고, 개수와 상태 · 원인 분류만 돌려줍니다.
방 이름 · 보낸 사람 · 오류 글은 밖으로 내보내지 않습니다.

    python scripts/kakaobot_status.py            # 사람이 읽는 줄글
    python scripts/kakaobot_status.py --json     # 수집기 · 진단이 읽는 JSON

폴더 찾는 순서
  1. 환경변수 JIN_KAKAOBOT_DIR
  2. <홈>/Documents/mm-kakaobot
  3. <홈>/OneDrive/Documents/mm-kakaobot · <홈>/OneDrive/문서/mm-kakaobot
실행 폴더(status.json)
  환경변수 JIN_KAKAOBOT_RUN_DIR, 그다음 %LOCALAPPDATA%/mm-kakaobot/run
"""

import argparse
import json
import os
import re
from collections import Counter
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))

# status.json 은 5초마다 새로 쓰입니다. 이보다 오래 멈춰 있으면 봇이 꺼진 것으로 봅니다.
FRESH_SEC = 120

OK_JOB = ("done", "ok", "success", "finished", "complete", "completed")
BAD_JOB = ("failed", "fail", "error", "err")


def candidate_dirs():
    env = os.environ.get("JIN_KAKAOBOT_DIR", "").strip()
    out = []
    if env:
        out.append(Path(env))
    home = Path.home()
    out += [home / "Documents" / "mm-kakaobot",
            home / "OneDrive" / "Documents" / "mm-kakaobot",
            home / "OneDrive" / "문서" / "mm-kakaobot"]
    return out


def run_dirs():
    """v1.9.15 이후 카톡봇이 status.json 을 쓰는 실행 폴더 후보."""
    out = []
    env = os.environ.get("JIN_KAKAOBOT_RUN_DIR", "").strip()
    if env:
        out.append(Path(env))
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        out.append(Path(local) / "mm-kakaobot" / "run")
    return out


def status_file(bot_dir, extra_dirs=()):
    """가장 최근에 쓰인 status.json — 실행 폴더와 data 폴더를 함께 봅니다."""
    paths = [Path(d) / "status.json" for d in extra_dirs] + [Path(bot_dir) / "data" / "status.json"]
    found = []
    for p in paths:
        try:
            found.append((p.stat().st_mtime, p))
        except OSError:
            continue
    return max(found)[1] if found else paths[-1]


def _parse_iso(text):
    """ISO 시각 문자열 — 끝의 Z/z 는 +00:00 로 보고 해석합니다 (3.10·3.12 공통)."""
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def _pause_active(path, now):
    """pause.json 이 있고 until 이 아직 안 지났으면 멈춤 (pause.json 확인이나 until 해석을 못 하면 멈춤으로 봅니다)."""
    try:
        exists = path.exists()
    except OSError:
        return True
    if not exists:
        return False
    doc = _read_json(path)
    until = doc.get("until") if isinstance(doc, dict) else None
    if not isinstance(until, str) or not until:
        return True
    try:
        t = _parse_iso(until)
        if t.tzinfo is None:
            t = t.replace(tzinfo=KST)
        return t.timestamp() > now
    except (ValueError, OverflowError, OSError):
        return True


def find_bot_dir():
    for d in candidate_dirs():
        if (d / "data").is_dir():
            return d
    return None


def _read_json(path):
    """JSON 파일 하나를 읽습니다. 없거나 · 폴더거나 · 빈 파일이거나 · 깨진 JSON 이면 None.

    UTF-8(BOM 포함)로 먼저 읽고, 윈도우에서 cp949 로 쓰인 파일은 cp949 로 읽습니다.
    둘 다 못 읽으면 None — 예외는 밖으로 내보내지 않습니다.
    """
    try:
        data = Path(path).read_bytes()
    except (OSError, TypeError, ValueError):
        return None
    for encoding in ("utf-8-sig", "cp949"):
        try:
            text = data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
        try:
            return json.loads(text)
        except (ValueError, RecursionError):
            return None
    return None


def _rooms(doc):
    """rooms 가 목록이든 {이름: {...}} 이든 방마다 dict 하나씩 돌려줍니다 (이름은 버림)."""
    raw = doc.get("rooms") if isinstance(doc, dict) else None
    if isinstance(raw, dict):
        return [v for v in raw.values() if isinstance(v, dict)]
    if isinstance(raw, list):
        return [v for v in raw if isinstance(v, dict)]
    return []


def _room_ok_at(room):
    if not isinstance(room, dict):
        return ""
    for k in ("okAt", "lastOk", "lastRead", "readAt"):
        v = room.get(k)
        if isinstance(v, str) and v:
            return v
    return ""


def _reason(error):
    text = str(error)
    if re.search(r"트레이에\s*숨어(?!\s*있(?:지\s*(?:않|못|아니)|는\s*(?:게|것이?)\s*아니))", text):
        return "카톡 숨김·잠김"
    if "꺼져 있거나 로그인 전" in text:
        return "카톡 꺼짐"
    if "먼저 열려요" in text:
        return "검색에 다른 방"
    if "복사" in text or "클립보드" in text:
        return "복사 실패"
    if "방 이름" in text or "방이름" in text:
        return "방 이름"
    return "그 밖"


def _held_notices(path):
    """로그 전체를 읽지 않고 마지막 60줄에서 가장 최근 수만 봅니다."""
    try:
        with path.open("rb") as f:
            f.seek(max(0, f.seek(0, os.SEEK_END) - 65536))
            lines = f.read(65536).splitlines()
    except OSError:
        return 0
    for raw in reversed(lines[-60:]):
        try:
            line = raw.decode("utf-8")
        except UnicodeDecodeError:
            line = raw.decode("cp949", errors="replace")
        match = re.search(r"알림\s*([0-9]{1,9})건\s*보류", line)
        if match:
            return int(match[1])
    return 0


def _iso_kst(value):
    if not isinstance(value, str) or ("T" not in value and " " not in value):
        return None
    try:
        at = _parse_iso(value)
        return at.astimezone(KST) if at.tzinfo else at.replace(tzinfo=KST)
    except (ValueError, OverflowError, OSError):
        return None


def _fresh_down(path, status_at):
    marker = _read_json(path)
    seen = _iso_kst(marker.get("seen")) if isinstance(marker, dict) else None
    if not seen or not status_at:
        return False
    try:
        return abs((status_at - seen).total_seconds()) <= FRESH_SEC
    except (OverflowError, TypeError):
        return False


def _read_errors(rooms, down, now):
    counts = Counter()
    times = []
    error_times = []
    for room in rooms:
        if not isinstance(room, dict):
            continue
        error = room.get("err") or room.get("error") or room.get("lastError")
        if not error and not down:
            continue
        reason = _reason(error)
        counts["카톡 꺼짐" if down and reason != "카톡 숨김·잠김" else reason] += 1
        error_at = _iso_kst(room.get("errAt")) if error else None
        if error_at:
            error_times.append(error_at)
        value = _room_ok_at(room)
        try:
            if re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", value):
                today = datetime.fromtimestamp(now, KST)
                clock = value.split(":")
                at = today.replace(hour=int(clock[0]), minute=int(clock[1]),
                                   second=int(clock[2]) if len(clock) == 3 else 0, microsecond=0)
                if at > today:
                    at -= timedelta(days=1)
            else:
                at = _iso_kst(value)
            if at:
                times.append(at)
        except (ValueError, OverflowError, OSError):
            continue
    first = min(times, default=None)
    unread_min = None
    if first:
        try:
            unread_min = max(0, int((now - first.timestamp()) // 60))
        except (ValueError, OverflowError, OSError):
            unread_min = None
    reason, count = counts.most_common(1)[0] if counts else ("카톡 꺼짐" if down else "", 0)
    if counts["카톡 숨김·잠김"]:
        reason, count = "카톡 숨김·잠김", counts["카톡 숨김·잠김"]
    return {"roomsErr": sum(counts.values()), "errorCounts": dict(counts),
            "reason": reason, "reasonCount": count,
            "unreadSince": first.isoformat() if first else "",
            "lastErrorAt": max(error_times).isoformat() if error_times else "",
            "unreadMin": unread_min}


def _jobs(doc):
    empty = {"total": 0, "done": 0, "failed": 0, "waiting": 0}
    if not isinstance(doc, dict):
        return empty
    raw = doc.get("photoJobs")
    if isinstance(raw, dict) and raw and all(type(v) is int for v in raw.values()):
        # v1.9.x 는 개수만 씁니다: {"pending": N, "failed": N}
        done, failed = max(0, raw.get("done", 0)), max(0, raw.get("failed", 0))
        waiting = max(0, raw.get("pending", 0)) + max(0, raw.get("waiting", 0))
        return {"total": done + failed + waiting, "done": done, "failed": failed, "waiting": waiting}
    if isinstance(raw, dict):
        items = raw.get("items") if isinstance(raw.get("items"), list) else list(raw.values())
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
    total = done = failed = 0
    for j in items:
        if not isinstance(j, dict):
            continue
        total += 1
        st = str(j.get("status") or j.get("state") or "").lower()
        if st in OK_JOB or j.get("done") is True:
            done += 1
        elif st in BAD_JOB or j.get("error") or j.get("err"):
            failed += 1
    return {"total": total, "done": done, "failed": failed, "waiting": max(0, total - done - failed)}


def summarize(bot_dir=None, now=None, run_dir=None):
    """카톡봇 상태 요약 — 이름 없이 개수와 상태 · 원인 분류만.

    bot_dir 를 주지 않으면 이 PC 의 카톡봇 폴더와 실행 폴더(run_dirs)를 찾아 읽습니다.
    bot_dir 를 주면 그 폴더(와 run_dir 를 함께 주면 그 실행 폴더)만 봅니다 — 시험용."""
    now = now if now is not None else time.time()
    base = {"found": False, "state": "missing", "label": "카톡봇 폴더를 찾지 못함",
            "running": None, "paused": False, "fresh": False, "ageSec": None, "updatedAt": "",
            "rooms": 0, "roomsOk": 0, "roomsErr": 0, "lastOkAt": "",
            "reason": "", "reasonCount": 0, "errorCounts": {}, "unreadSince": "",
            "unreadMin": None, "lastErrorAt": "", "heldNotices": 0, "kakaoBlocked": False,
            "photoJobs": {"total": 0, "done": 0, "failed": 0, "waiting": 0}}
    extra = run_dirs() if not bot_dir else ([run_dir] if run_dir else [])
    d = Path(bot_dir) if bot_dir else find_bot_dir()
    if not d or not (d / "data").is_dir():
        return base
    base["found"] = True
    base["heldNotices"] = _held_notices(d / "logs" / "bot.log")
    base["kakaoBlocked"] = base["heldNotices"] > 0
    status_path = status_file(d, extra)
    paused = _pause_active(d / "data" / "pause.json", now)
    base["paused"] = paused
    try:
        has_status = status_path.is_file()
    except OSError:
        has_status = False
    if not has_status:
        base.update(state="off", label="상태 파일 없음 · 꺼져 있거나 아직 한 번도 켜지지 않음")
        return base

    try:
        mtime = status_path.stat().st_mtime
    except OSError:
        mtime = 0
    age = max(0, int(now - mtime)) if mtime else None
    fresh = age is not None and age <= FRESH_SEC
    base["ageSec"] = age
    base["fresh"] = fresh
    try:
        base["updatedAt"] = datetime.fromtimestamp(mtime, KST).isoformat(timespec="minutes") if mtime else ""
    except (ValueError, OverflowError, OSError):
        base["updatedAt"] = ""

    doc = _read_json(status_path)
    if not isinstance(doc, dict):
        base.update(state="check", label="상태 파일을 읽지 못함")
        return base

    running = doc.get("running")
    running = bool(running) if running is not None else fresh
    paused = paused or bool(doc.get("paused"))
    left = doc.get("outbox")
    if base["heldNotices"] and fresh and running and type(left) is int and left >= 0:
        # 로그의 '보류' 줄은 알림이 나간 뒤에도 남습니다. 봇이 몇 초마다 적는 지금 남은 수가 맞습니다.
        base["heldNotices"] = left
        base["kakaoBlocked"] = left > 0
    rooms = _rooms(doc)
    status_at = _iso_kst(doc.get("at"))
    down = any(_fresh_down(folder / "kakao_down.json", status_at)
               for folder in {status_path.parent, d / "data"})
    base.update(_read_errors(rooms, down, now))
    errs = base["roomsErr"]
    oks = [_room_ok_at(r) for r in rooms]
    base.update({
        "running": running and fresh,
        "paused": paused,
        "rooms": len(rooms),
        "roomsOk": len(rooms) - errs,
        "lastOkAt": max([o for o in oks if o] or [""]),
        "photoJobs": _jobs(doc),
    })

    if not fresh or not running:
        base.update(state="off", label="꺼짐")
    elif paused:
        base.update(state="check", label="멈춤 중")
    elif errs or down:
        base["kakaoBlocked"] = bool(down or base["heldNotices"]
                                    or "카톡 숨김·잠김" in base["errorCounts"]
                                    or "카톡 꺼짐" in base["errorCounts"])
        base.update(state="check", label="켜짐 · 읽기 오류 %d곳" % errs if errs else "카톡 꺼짐")
    elif base["heldNotices"]:
        base.update(state="check", label="켜짐 · 발송 보류")
    else:
        base.update(state="on", label="켜짐")
    return base


def _hhmm(value):
    """ISO 시각 문자열에서 HH:MM 만 꺼냅니다. 문자열이 아니거나 짧으면 빈 문자열."""
    return value[11:16] if isinstance(value, str) and len(value) >= 16 else ""


def _count(value):
    """개수로 쓰는 값 — int 가 아니면 0."""
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def detail_text(s):
    """화면 한 줄 설명 (이름 없이). 요약이 덜 찬 dict 를 주어도 KeyError 를 내지 않습니다."""
    if not isinstance(s, dict):
        return ""
    if not s.get("found"):
        return "이 PC 에서 카톡봇 폴더를 찾지 못했습니다"
    label = s.get("label")
    bits = [label if isinstance(label, str) else ""]
    rooms, rooms_err = _count(s.get("rooms")), _count(s.get("roomsErr"))
    reading_error = rooms_err and s.get("state") == "check" and not s.get("paused")
    if reading_error:
        total, failed = rooms, rooms_err
        bits = ["방 %d곳 모두 못 읽음" % total if total == failed else
                "방 %d곳 중 %d곳 못 읽음" % (total, failed)]
        since, last = _hhmm(s.get("unreadSince")), _hhmm(s.get("lastErrorAt"))
        if since:
            bits.append(since + "부터")
        elif last:
            # errAt 은 재시도마다 바뀌므로 읽기 중단 시각으로 쓰지 않습니다.
            bits.append("최근 오류 " + last)
    elif rooms:
        bits.append("방 %d곳 중 정상 %d곳" % (rooms, _count(s.get("roomsOk"))))
    held = _count(s.get("heldNotices"))
    if held:
        bits.append("알림 %d건 보류" % held)
    jobs = s.get("photoJobs")
    if isinstance(jobs, dict):
        failed, waiting = _count(jobs.get("failed")), _count(jobs.get("waiting"))
        if failed:
            bits.append("사진 작업 실패 %d건" % failed)
        elif waiting:
            bits.append("사진 작업 대기 %d건" % waiting)
    at = _hhmm(s.get("updatedAt"))
    if at and not reading_error:
        bits.append("마지막 기록 %s" % at)
    return " · ".join(b for b in bits if b)


def main():
    from console import safe_console       # 스크립트로 띄울 때만 씁니다(같은 폴더)
    safe_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--dir", help="카톡봇 폴더 (기본: 자동으로 찾음)")
    args = ap.parse_args()
    s = summarize(args.dir)
    if args.json:
        print(json.dumps(s, ensure_ascii=False))
    else:
        print("카톡봇:", detail_text(s))
    return 0


if __name__ == "__main__":
    sys.exit(main())
