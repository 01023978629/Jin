#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin LIVE 데이터 — 원천 수집기

`data/live-state.json` 을 만들기 전에, 실제 연결에서 원천 자료를 긁어
`sources/` 폴더에 그대로 저장합니다. (sources/ 는 .gitignore 대상)

  python scripts/collect_live_sources.py                  # 기본 sources/
  python scripts/collect_live_sources.py --out sources --days 14

수집하는 것
  github.json          Jin / manmool / hyeonjang / mm-kakaobot PR(검사 상태 포함) · Jin 커밋
  kakaobot.json        이 PC 의 카톡봇이 켜져 있는지 (개수만 · 방 이름 없음)
  meta.json            수집 시각 · 기간

윈도우 PC 에서 바로 돕니다. gh 출력은 UTF-8 로 읽고, 창을 띄우지 않고 실행합니다.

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
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kakaobot_status                                      # noqa: E402
from console import safe_console                            # noqa: E402

KST = timezone(timedelta(hours=9))

JIN_REPO = "01023978629/Jin"
# 수집하는 저장소 — 하나가 권한 · 네트워크로 막혀도 나머지는 그대로 모읍니다.
REPOS = [JIN_REPO, "01023978629/manmool", "01023978629/hyeonjang", "01023978629/mm-kakaobot"]

# PR 한 건에 같이 받는 값 — 검사 상태(statusCheckRollup)까지 받아 화면의 PR 카드에 씁니다.
PR_FIELDS = ("number,title,state,isDraft,mergedAt,createdAt,url,"
             "additions,deletions,changedFiles,headRefName,baseRefName,statusCheckRollup")


def run(cmd, timeout=120):
    """명령 실행 → (ok, stdout). 실패해도 예외를 올리지 않고 기록만 합니다."""
    if not shutil.which(cmd[0]):
        return False, "%s 명령이 없습니다 (설치 후 gh auth login)" % cmd[0]
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        if cmd[0] == "gh" and os.name == "nt":
            from jin_local_github import GH, available, github_env
            if available():
                kw["env"] = github_env()
                cmd = [GH, *cmd[1:]]
        # 윈도우 기본 인코딩(cp949)으로 읽으면 한글 PR 제목에서 깨지므로 UTF-8 로 읽습니다.
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace", **kw)
    except Exception as e:                                  # noqa: BLE001
        return False, str(e)
    out = (p.stdout or "").strip()
    if p.returncode not in (0, 3):                          # 3 = empty_results
        return False, (p.stderr or out or ("exit %d" % p.returncode)).strip()[:400]
    return True, out


def save(path, obj):
    """임시 파일에 다 쓴 뒤 바꿔치기 — 수집 중 꺼져도 지난 원천이 반쯤 쓴 파일로 바뀌지 않습니다."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if isinstance(obj, str):
            f.write(obj)
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    print("  saved", path)


def load_previous(path):
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def fetch_repo_prs(repo):
    """저장소 하나의 PR 목록 → (ok, rows 또는 실패 이유). 저장소 하나가 실패해도 예외를 올리지 않습니다."""
    ok, raw = run(["gh", "pr", "list", "-R", repo, "--state", "all", "--limit", "40",
                   "--json", PR_FIELDS])
    if not ok:
        return False, raw
    try:
        rows = json.loads(raw)
        if not isinstance(rows, list):
            raise ValueError("PR 목록 형식이 올바르지 않습니다")
    except Exception as e:                                  # noqa: BLE001
        return False, "PR 목록 형식 오류: %s" % e
    return True, rows


def collect_github(out):
    """PR 목록을 저장소마다 새로 읽고, 못 읽은 저장소는 지난 값을 그대로 둡니다."""
    path = os.path.join(out, "github.json")
    doc = load_previous(path)
    if not isinstance(doc.get("repos"), dict):
        doc["repos"] = {}
    updated = 0
    for repo in REPOS:
        try:
            ok, got = fetch_repo_prs(repo)
        except Exception as e:                              # noqa: BLE001 — 한 저장소가 터져도 나머지는 계속
            ok, got = False, e
        if not ok:
            print("  ! pr", repo, got)
            previous = doc["repos"].setdefault(repo, {"prs": []})
            previous["ok"] = False
            previous.setdefault("observedAt", "")
            continue
        doc["repos"][repo] = {"prs": got, "ok": True, "observedAt": datetime.now(timezone.utc).isoformat()}
        updated += 1
    ok, raw = run(["gh", "api", "repos/%s/commits?per_page=30" % JIN_REPO,
                   "--jq", '[.[] | {sha: .sha, at: .commit.committer.date, msg: (.commit.message | split("\\n")[0])}]'])
    if ok:
        try:
            rows = json.loads(raw)
            if not isinstance(rows, list):
                raise ValueError("커밋 목록 형식이 올바르지 않습니다")
            doc["jinCommits"] = rows
        except Exception as e:                              # noqa: BLE001
            print("  ! jin commits parse", e)
    else:
        print("  ! jin commits", raw)
    # 커밋 조회 성공은 PR 기준 시각을 갱신하지 않습니다.
    if updated:
        doc["collectedAt"] = datetime.now(KST).isoformat(timespec="minutes")
    else:
        print("  ! github PR 전부 실패 · 지난 PR과 기준 시각을 유지합니다")
    save(path, doc)


def collect_kakaobot(out):
    s = kakaobot_status.summarize()
    s["detail"] = kakaobot_status.detail_text(s)
    save(os.path.join(out, "kakaobot.json"), s)


def main():
    safe_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="sources")
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--skip", action="append", default=[], help="건너뛸 수집기: github · kakaobot")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()

    if "github" not in args.skip:
        print("· 깃허브")
        collect_github(args.out)
    if "kakaobot" not in args.skip:
        print("· 카톡봇")
        collect_kakaobot(args.out)

    meta = {
        "collectedAt": datetime.now(KST).isoformat(timespec="seconds"),
        "elapsedSec": round(time.time() - t0, 1),
        "days": args.days,
        "platform": "windows" if os.name == "nt" else sys.platform,
    }
    save(os.path.join(args.out, "meta.json"), meta)
    print("완료:", args.out)


if __name__ == "__main__":
    sys.exit(main())
