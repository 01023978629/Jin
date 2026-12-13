#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin LIVE 데이터 — 원천 수집기

`data/live-state.json` 을 만들기 전에, 실제 연결에서 원천 자료를 긁어
`sources/` 폴더에 그대로 저장합니다. (sources/ 는 .gitignore 대상)

  python scripts/collect_live_sources.py                  # 기본 sources/
  python scripts/collect_live_sources.py --out sources --days 14

수집하는 것
  github.json          Jin / manmool / hyeonjang PR · Jin 커밋
  meta.json            수집 시각 · 기간

Jin 은 AI 팀 운영만 봅니다. 일정 · 날씨 · 장부 · 게시기록은 만물 현장 앱과 카톡봇이
맡으므로 여기서 모으지 않습니다.

원칙
  · 읽기만 합니다(gh pr list, gh api).
  · 원천에는 사람 이름이 들어 있을 수 있으므로 sources/ 는 절대 커밋하지 않습니다.
    커밋되는 data/live-state.json 은 build_live_state.py 가 가린 뒤에만 만듭니다.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

JIN_REPO = "01023978629/Jin"
REPOS = [JIN_REPO, "01023978629/manmool", "01023978629/hyeonjang"]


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


def save(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(obj, str):
            f.write(obj)
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1)
    print("  saved", path)


def collect_github(out):
    doc = {"collectedAt": datetime.now(KST).isoformat(timespec="minutes"), "repos": {}}
    for repo in REPOS:
        ok, raw = run(["gh", "pr", "list", "-R", repo, "--state", "all", "--limit", "40",
                       "--json", "number,title,state,isDraft,mergedAt,createdAt,url,"
                                 "additions,deletions,changedFiles,headRefName,baseRefName"])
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="sources")
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--skip", action="append", default=[], help="건너뛸 수집기: github")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()

    if "github" not in args.skip:
        print("· 깃허브")
        collect_github(args.out)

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
