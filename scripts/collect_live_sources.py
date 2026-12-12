#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin LIVE 데이터 — 원천 수집기

`data/live-state.json` 을 만들기 전에, 실제 연결에서 원천 자료를 긁어
`sources/` 폴더에 그대로 저장합니다. (sources/ 는 .gitignore 대상)

  python scripts/collect_live_sources.py                  # 기본 sources/
  python scripts/collect_live_sources.py --out sources --days 14

수집하는 것
  calendar.json        구글 캘린더(3dncjf@gmail.com) 향후 N일 일정
  weather.json         대전 현재·시간별·일별 예보 (Apple Weather)
  github.json          manmool / hyeonjang PR · Jin 커밋
  drive/state.json     카톡봇·허브 상태 (health, photoJobs, lastBrief ...)
  drive/ledger.json    작업 장부(현장·공정·완료일)
  drive/docs.json      견적·내역서·계약 문서 색인
  drive/hub_usage.json 이번 달 플러그인 호출 수
  postings.md          홍보_게시기록.md 원문
  drive/worklog.csv    작업이력.csv 원문
  shorts.json          오늘 공개한 쇼츠 목록(있으면). 없으면 이전 것을 그대로 둡니다.

원칙
  · 읽기만 합니다(gog --readonly, gh pr list/view, weather).
  · 원천에는 동·호수·고객 이름이 들어 있을 수 있으므로 sources/ 는 절대 커밋하지 않습니다.
    커밋되는 data/live-state.json 은 build_live_state.py 가 가린 뒤에만 만듭니다.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

# 이름으로 찾을 드라이브 파일 (허브 폴더)
DRIVE_FILES = [
    ("state.json", "drive/state.json"),
    ("ledger.json", "drive/ledger.json"),
    ("docs.json", "drive/docs.json"),
    ("hub_usage.json", "drive/hub_usage.json"),
    ("홍보_게시기록.md", "postings.md"),
    ("작업이력.csv", "drive/worklog.csv"),
]

REPOS = ["01023978629/manmool", "01023978629/hyeonjang"]
JIN_REPO = "01023978629/Jin"


def run(cmd, timeout=120):
    """명령 실행 → (ok, stdout). 실패해도 예외를 올리지 않고 기록만 합니다."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as e:                                  # noqa: BLE001
        return False, str(e)
    out = (p.stdout or "").strip()
    if p.returncode not in (0, 3):                          # 3 = empty_results
        return False, (p.stderr or out or ("exit %d" % p.returncode)).strip()[:400]
    return True, out


def unwrap_gog(raw):
    """gog JSON 봉투에서 data.result 또는 data 를 꺼냅니다."""
    doc = json.loads(raw)
    data = doc.get("data") or {}
    return data.get("result", data)


def save(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(obj, str):
            f.write(obj)
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1)
    print("  saved", path)


def collect_calendar(out, days):
    ok, raw = run(["gog", "--readonly", "calendar", "events", "primary",
                   "--days", str(days), "--all-pages", "--results-only"])
    if not ok:
        print("  ! calendar:", raw)
        return
    try:
        save(os.path.join(out, "calendar.json"), unwrap_gog(raw))
    except Exception as e:                                  # noqa: BLE001
        print("  ! calendar parse:", e)


def collect_weather(out):
    ok, raw = run(["weather", "대전, South Korea"])
    if not ok:
        print("  ! weather:", raw)
        return
    try:
        live = unwrap_gog(raw)
    except Exception as e:                                  # noqa: BLE001
        print("  ! weather parse:", e)
        return
    # 오늘 하루 24시간 예보(지난 시간 포함)를 따로 받아 morning 칸까지 채웁니다.
    today = datetime.now(KST).strftime("%Y-%m-%d")
    ok2, raw2 = run(["weather", "대전, South Korea", "--date", today])
    hours = live.get("hours") or []
    if ok2:
        try:
            dated = unwrap_gog(raw2)
            hours = dated.get("hours") or hours
        except Exception:                                   # noqa: BLE001
            pass
    doc = {
        "collectedAt": datetime.now(KST).isoformat(timespec="minutes"),
        "now": live.get("now") or {},
        "hours": hours,
        "days": live.get("days") or [],
        "air_quality": live.get("air_quality") or {},
        "attribution": live.get("attribution", ""),
    }
    save(os.path.join(out, "weather.json"), doc)


def collect_github(out):
    doc = {"collectedAt": datetime.now(KST).isoformat(timespec="minutes"), "repos": {}}
    for repo in REPOS:
        ok, raw = run(["gh", "pr", "list", "-R", repo, "--state", "all", "--limit", "40",
                       "--json", "number,title,state,isDraft,mergedAt,createdAt,url,"
                                 "additions,deletions,changedFiles,headRefName"])
        if not ok:
            print("  ! pr", repo, raw)
            continue
        try:
            doc["repos"][repo] = {"prs": json.loads(raw)}
        except Exception as e:                              # noqa: BLE001
            print("  ! pr parse", repo, e)
    ok, raw = run(["gh", "api", "repos/%s/commits?per_page=30" % JIN_REPO,
                   "--jq", '[.[] | {sha: .sha, at: .commit.committer.date, msg: (.commit.message | split("\\n")[0])}]'])
    if ok:
        try:
            doc["jinCommits"] = json.loads(raw)
        except Exception as e:                              # noqa: BLE001
            print("  ! jin commits parse", e)
    save(os.path.join(out, "github.json"), doc)


def drive_id(name):
    ok, raw = run(["gog", "--readonly", "drive", "search",
                   "name contains '%s' and trashed = false" % name, "--raw-query",
                   "--max", "5", "--select", "id,name,modifiedTime", "--results-only"])
    if not ok:
        return None, raw
    try:
        rows = unwrap_gog(raw)
    except Exception as e:                                  # noqa: BLE001
        return None, str(e)
    if not rows:
        return None, "not found"
    # 가장 최근 수정본
    rows = sorted(rows, key=lambda r: r.get("modifiedTime") or "", reverse=True)
    return rows[0]["id"], rows[0].get("modifiedTime")


def collect_drive(out):
    for name, rel in DRIVE_FILES:
        fid, when = drive_id(name)
        if not fid:
            print("  ! drive", name, when)
            continue
        target = os.path.join(out, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.exists(target):
            os.remove(target)                      # gog 는 같은 경로에 덮어쓰지 않습니다
        # gog 파일 경로는 워크스페이스 루트 기준입니다.
        gog_out = os.path.abspath(target)
        if not gog_out.startswith("/workspace/"):
            gog_out = target
        ok, raw = run(["gog", "--readonly", "drive", "download", fid, "--out", gog_out], timeout=180)
        if not ok:
            print("  ! drive download", name, raw)
            continue
        print("  saved", target, "(", when, ")")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="sources")
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--shorts", help="오늘 공개한 쇼츠 목록 JSON (있으면 복사)")
    ap.add_argument("--skip", action="append", default=[], help="건너뛸 수집기: calendar weather github drive")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()

    if "calendar" not in args.skip:
        print("· 구글 캘린더")
        collect_calendar(args.out, args.days)
    if "weather" not in args.skip:
        print("· 대전 날씨")
        collect_weather(args.out)
    if "github" not in args.skip:
        print("· 깃허브")
        collect_github(args.out)
    if "drive" not in args.skip:
        print("· 구글 드라이브")
        collect_drive(args.out)

    if args.shorts:
        os.makedirs(args.out, exist_ok=True)
        shutil.copyfile(args.shorts, os.path.join(args.out, "shorts.json"))
        print("  saved", os.path.join(args.out, "shorts.json"))

    meta = {
        "collectedAt": datetime.now(KST).isoformat(timespec="seconds"),
        "elapsedSec": round(time.time() - t0, 1),
        "days": args.days,
        "host": os.uname().nodename if hasattr(os, "uname") else "windows",
    }
    save(os.path.join(args.out, "meta.json"), meta)
    print("완료:", args.out)


if __name__ == "__main__":
    sys.exit(main())
