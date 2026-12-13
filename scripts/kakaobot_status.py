#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin — 카톡봇이 켜져 있는지 요약합니다 (이 PC 에서만).

카톡봇은 PC 의 `문서\\mm-kakaobot` 폴더에서 돌고, 켜져 있는 동안 5초마다
`data\\status.json`(running · paused · 방마다 okAt/err · photoJobs)을 씁니다.
멈춤 중이면 `data\\pause.json` 이 있습니다.

이 스크립트는 그 파일을 **읽기만** 하고, 개수와 켜짐/꺼짐만 돌려줍니다.
방 이름 · 보낸 사람 · 오류 글은 밖으로 내보내지 않습니다.

    python scripts/kakaobot_status.py            # 사람이 읽는 줄글
    python scripts/kakaobot_status.py --json     # 수집기 · 진단이 읽는 JSON

폴더 찾는 순서
  1. 환경변수 JIN_KAKAOBOT_DIR
  2. <홈>/Documents/mm-kakaobot
  3. <홈>/OneDrive/Documents/mm-kakaobot · <홈>/OneDrive/문서/mm-kakaobot
"""

import argparse
import json
import os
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


def find_bot_dir():
    for d in candidate_dirs():
        if (d / "data").is_dir():
            return d
    return None


def _read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:                                       # noqa: BLE001
        return None


def _rooms(doc):
    """rooms 가 목록이든 {이름: {...}} 이든 방마다 dict 하나씩 돌려줍니다 (이름은 버림)."""
    raw = doc.get("rooms")
    if isinstance(raw, dict):
        return [v for v in raw.values() if isinstance(v, dict)]
    if isinstance(raw, list):
        return [v for v in raw if isinstance(v, dict)]
    return []


def _room_ok_at(room):
    for k in ("okAt", "lastOk", "lastRead", "readAt"):
        v = room.get(k)
        if isinstance(v, str) and v:
            return v
    return ""


def _room_err(room):
    for k in ("err", "error", "lastError"):
        v = room.get(k)
        if v:
            return True
    return False


def _jobs(doc):
    raw = doc.get("photoJobs")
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


def summarize(bot_dir=None, now=None):
    """카톡봇 상태 요약 — 이름 없이 개수와 켜짐/꺼짐만."""
    now = now if now is not None else time.time()
    base = {"found": False, "state": "missing", "label": "카톡봇 폴더를 찾지 못함",
            "running": None, "paused": False, "fresh": False, "ageSec": None, "updatedAt": "",
            "rooms": 0, "roomsOk": 0, "roomsErr": 0, "lastOkAt": "",
            "photoJobs": {"total": 0, "done": 0, "failed": 0, "waiting": 0}}
    d = Path(bot_dir) if bot_dir else find_bot_dir()
    if not d or not (d / "data").is_dir():
        return base
    base["found"] = True
    status_path = d / "data" / "status.json"
    paused = (d / "data" / "pause.json").exists()
    base["paused"] = paused
    if not status_path.is_file():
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
    base["updatedAt"] = datetime.fromtimestamp(mtime, KST).isoformat(timespec="minutes") if mtime else ""

    doc = _read_json(status_path)
    if not isinstance(doc, dict):
        base.update(state="check", label="상태 파일을 읽지 못함")
        return base

    running = doc.get("running")
    running = bool(running) if running is not None else fresh
    paused = paused or bool(doc.get("paused"))
    rooms = _rooms(doc)
    errs = sum(1 for r in rooms if _room_err(r))
    oks = [_room_ok_at(r) for r in rooms]
    base.update({
        "running": running and fresh,
        "paused": paused,
        "rooms": len(rooms),
        "roomsErr": errs,
        "roomsOk": len(rooms) - errs,
        "lastOkAt": max([o for o in oks if o] or [""]),
        "photoJobs": _jobs(doc),
    })

    if not fresh or not running:
        base.update(state="off", label="꺼짐")
    elif paused:
        base.update(state="check", label="멈춤 중")
    elif errs:
        base.update(state="check", label="켜짐 · 읽기 오류 %d곳" % errs)
    else:
        base.update(state="on", label="켜짐")
    return base


def detail_text(s):
    """화면 한 줄 설명 (이름 없이)."""
    if not s.get("found"):
        return "이 PC 에서 카톡봇 폴더를 찾지 못했습니다"
    bits = [s.get("label") or ""]
    if s.get("rooms"):
        bits.append("방 %d곳 중 정상 %d곳" % (s["rooms"], s.get("roomsOk", 0)))
    jobs = s.get("photoJobs") or {}
    if jobs.get("failed"):
        bits.append("사진 작업 실패 %d건" % jobs["failed"])
    elif jobs.get("waiting"):
        bits.append("사진 작업 대기 %d건" % jobs["waiting"])
    at = (s.get("updatedAt") or "")[11:16]
    if at:
        bits.append("마지막 기록 %s" % at)
    return " · ".join(b for b in bits if b)


def main():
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
