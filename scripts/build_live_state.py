#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin UI — LIVE 상태 변환기 (sources/ → data/live-state.json)

`sources/` 에 모인 실제 자료를 화면이 읽는 `data/live-state.json` 한 덩어리로 바꿉니다.
화면(app.js)은 이 파일만 fetch 하므로, PC나 백엔드가 주기적으로 이 스크립트를 돌리면
새로고침 없이 LIVE 화면이 최신이 됩니다.

  python scripts/collect_live_sources.py --out sources      # 1) 원천 수집
  python scripts/build_live_state.py --sources sources      # 2) 상태 생성
  # 원천 없이 기존 파일 점검만:  python scripts/build_live_state.py --check

Jin 은 AI 팀 운영만 봅니다. 현장 · 홍보 · 정산 · 일정 · 날씨는 만물 현장 앱과 카톡봇이
맡으므로 여기서는 깃허브 PR · 커밋만 화면 상태로 바꿉니다.

원칙
  · 저장소는 공개입니다. 동·호수, 고객 이름, 계좌·금액, 토큰은 넣지 않습니다.
  · 연락처는 010-2397-8629 하나만 허용합니다.
  · 값을 모르면 지어내지 않고 비우거나 '기록 없음'으로 둡니다.
  · 마지막에 개인정보 검사를 다시 돌리고, 걸리면 파일을 쓰지 않고 멈춥니다.
  · 가릴 이름은 저장소에 적지 않고 PC 의 sources/.live-deny.txt 에 한 줄씩 둡니다.
  · **기본값이 안전한 쪽입니다** — 그냥 돌리면 공개 저장소에 올릴 파일로 보고 비공개 저장소(mm-kakaobot)
    PR 제목을 가립니다. 이 PC 화면에서만 쓰는 `data/live-state.local.json` 만 `--local` 로 제목까지 그대로 만듭니다.

sources/ 구성 (없는 파일은 건너뜁니다)
  github.json   {collectedAt, repos:{"owner/repo":{prs:[...]}}, jinCommits:[...]}
  kakaobot.json 카톡봇 켜짐/꺼짐 · 방 개수 (있을 때만, 이름 없음)
  meta.json     수집 시각 · 기간
"""

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kakaobot_status                                      # noqa: E402
import routines                                             # noqa: E402
from console import safe_console                            # noqa: E402

KST = timezone(timedelta(hours=9))
ALLOWED_PHONE = "010-2397-8629"
CONTACT = ALLOWED_PHONE

OWNER = "01023978629"
REPO_SHORT = {
    OWNER + "/Jin": "Jin",
    OWNER + "/manmool": "manmool",
    OWNER + "/hyeonjang": "hyeonjang",
    OWNER + "/mm-kakaobot": "mm-kakaobot",
}
# PR 을 어느 AI 팀 줄에 보여줄지 — Jin · 만물웹은 총괄, 현장 앱은 개발·점검팀
REPO_TEAM = {"Jin": "lead", "manmool": "lead", "hyeonjang": "field", "mm-kakaobot": "field"}
# 화면 · 루프에 보여줄 저장소 순서 (REPO_SHORT 의 짧은 이름 — 저장소를 늘리면 여기도 같이 늘어납니다)
REPO_ORDER = list(REPO_SHORT.values())
# 비공개 저장소 — 공개본(기본값)에서는 제목을 가리고, 이 PC 화면용(--local) 파일에서만 제목 그대로입니다.
PRIVATE_REPOS = {"mm-kakaobot"}

# 일일 목표(건) — 화면의 '오늘 처리 N / M건' 막대 기준. 설정값이며 실제 실적이 아닙니다.
TEAM_TARGET = {"lead": 12, "promo": 6, "field": 6, "review": 6, "meta": 0, "publish": 6}

RECENT_MERGED_DAYS = 7      # 결과물 탭에 보여줄 머지된 PR 기간
RECENT_MERGED_MAX = 8


# ── 공통 ────────────────────────────────────────────────────────────────────
def load(path, default=None):
    if not path or not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:                                  # noqa: BLE001
        print("  ! 읽기 실패", path, e)
        return default


def read_text(path):
    if not path or not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def kst(dt=None):
    return (dt or datetime.now(KST)).astimezone(KST)


def iso(d):
    return d.strftime("%Y-%m-%d")


def add_days(day, n):
    return iso(datetime.strptime(day, "%Y-%m-%d") + timedelta(days=n))


def md(day):
    d = datetime.strptime(day, "%Y-%m-%d")
    return "%d/%d" % (d.month, d.day)


DOW = ["월", "화", "수", "목", "금", "토", "일"]


def dow_label(day):
    return DOW[datetime.strptime(day, "%Y-%m-%d").weekday()]


def week_of(day):
    d = datetime.strptime(day, "%Y-%m-%d")
    start = d - timedelta(days=d.weekday())
    return [iso(start + timedelta(days=i)) for i in range(7)]


def to_kst(stamp):
    """깃허브 UTC 시각(2026-12-12T02:11:00Z) → KST datetime. 못 읽으면 None."""
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone(KST)
    except ValueError:
        return None


def kst_day(stamp):
    d = to_kst(stamp)
    return iso(d) if d else ""


def short_text(text, n):
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[:n - 1] + "…"


# ── 개인정보 가리기 ─────────────────────────────────────────────────────────
def load_deny(sources):
    """가릴 이름 목록 — 저장소에는 두지 않고 sources/.live-deny.txt 에서만 읽습니다."""
    names = []
    path = os.path.join(sources, ".live-deny.txt")
    if os.path.exists(path):
        for line in read_text(path).splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                names.append(line)
    return [n for n in names if n]


def mask(text, deny):
    """동·호수, 집주소 꼴 번호, 사람 이름을 지웁니다."""
    if text is None:
        return ""
    t = str(text)
    t = re.sub(r"\d{1,4}\s*동\s*\d{1,4}\s*호", "○○동 ○○호", t)
    t = re.sub(r"(?<![\d-])\d{2,4}-\d{3,4}(?![\d-])", "○○○-○○○○", t)
    for n in deny:
        if n:
            t = t.replace(n, "○○")
    return t


def privacy_issues(text, deny):
    """걸린 종류만 돌려줍니다. 찾은 값 자체는 로그 · 화면에 다시 적지 않습니다."""
    issues = []
    date = r"(?:\d{4}[-./]\s*)?\d{1,2}[-./월]\s*\d{1,2}(?:일)?\b"
    complex_name = r"[가-힣A-Za-z0-9][가-힣A-Za-z0-9 ·]{1,34}(?:아파트|빌라|단지|마을|타운|파크|오피스텔|주공)"
    for label, pattern in (
        ("동·호수", r"\d{1,4}\s*동\s*\d{1,4}\s*호"),
        ("주소 꼴 번호", r"(?<![\d-])\d{2,4}-\d{3,4}(?![\d-])"),
        ("도로명 주소", r"[가-힣][가-힣\d]*(?:대로|번길|로|길)\s+\d{1,5}(?:[- ]\d{1,5})?\b"),
        ("이메일", r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        ("단지명과 날짜", complex_name + r'[^"\n]{0,18}' + date + "|" + date + r'[^"\n]{0,18}' + complex_name),
    ):
        n = len(re.findall(pattern, text))
        if n:
            issues.append("%s %d곳" % (label, n))
    bad_phones = [m.group(0) for m in re.finditer(r"0\d{1,2}[- .]?\d{3,4}[- .]?\d{4}", text)
                  if re.sub(r"[^0-9]", "", m.group(0)) != re.sub(r"[^0-9]", "", ALLOWED_PHONE)]
    if bad_phones:
        issues.append("허용되지 않은 연락처 %d곳" % len(bad_phones))
    hits = sum(1 for n in deny if n and n in text)
    if hits:
        issues.append("가릴 이름 목록 일치 %d개" % hits)
    for pat, label in [(r"ghp_[A-Za-z0-9]{20,}", "GitHub 토큰"),
                       (r"github_pat_[A-Za-z0-9_]{20,}", "GitHub 토큰"),
                       (r"AIza[0-9A-Za-z_-]{20,}", "API 키"),
                       (r"sk-[A-Za-z0-9]{20,}", "API 키")]:
        if re.search(pat, text):
            issues.append(label)
    return issues


# ── 원천 해석 ───────────────────────────────────────────────────────────────
def all_prs(github):
    """[(repo_short, pr)] — 수집기가 모은 저장소의 PR 전부."""
    out = []
    for repo, blob in ((github or {}).get("repos") or {}).items():
        short = REPO_SHORT.get(repo) or repo.split("/")[-1]
        for pr in (blob or {}).get("prs") or []:
            if isinstance(pr, dict):
                out.append((short, pr))
    return out


def merges_by_day(prs):
    by = {}
    for short, pr in prs:
        if pr.get("state") == "MERGED" and pr.get("mergedAt"):
            by.setdefault(kst_day(pr["mergedAt"]), {}).setdefault(short, []).append(pr)
    return by


def commits_by_day(github):
    by = {}
    for c in (github or {}).get("jinCommits") or []:
        day = kst_day(c.get("at"))
        if day:
            by.setdefault(day, []).append(c)
    return by


def checks_of(pr, limit=8):
    """statusCheckRollup 이 있으면 화면용 검사 목록으로 바꿉니다 (없으면 빈 목록)."""
    out = []
    for c in pr.get("statusCheckRollup") or []:
        if not isinstance(c, dict):
            continue
        name = c.get("name") or c.get("context") or "검사"
        concl = (c.get("conclusion") or c.get("state") or c.get("status") or "").upper()
        if concl in ("SUCCESS", "NEUTRAL", "SKIPPED"):
            ok = True
        elif concl in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE"):
            ok = False
        else:
            ok = None                                       # 아직 도는 중
        out.append({"name": short_text(name, 40), "ok": ok})
    return out[:limit]


# ── 상태 조립 ───────────────────────────────────────────────────────────────
TEAMS = [
    ("lead", "총괄 팀장", "총괄", "클로드", "배분 · 검수 · 승인 요청",
     "대표님 지시를 팀에 나누고, 올라온 결과를 검수해 승인함에 올립니다. 한도에 닿은 팀의 일을 넘겨받습니다."),
    ("promo", "코딩 지원팀", "지원팀", "코덱스1", "코딩 보조 · 교대 대기",
     "개발·점검팀의 코딩을 나눠 받고, 한도에 닿은 팀의 일을 이어서 맡습니다."),
    ("field", "개발·점검팀", "개발팀", "코덱스2", "코딩 · PR · 검사 · PC 진단",
     "코딩 · 동기화 · PC 진단 지시를 맡고, 깃허브 PR 과 자동 검사 상태를 챙깁니다."),
    ("review", "검토·시험팀", "검토팀", "코덱스3", "교차 검토 · 사본 시험 · 설치 후보 점검",
     "작업 사본에서 변경 사항을 교차 검토하고 시험해 설치 후보를 점검합니다."),
    ("meta", "메타 AI팀", "메타팀", "뮤즈", "코딩 보조 · 교차 의견 · 글 다듬기",
     "메타의 뮤즈 코드(Muse Code)예요. Jin 이 코덱스처럼 직접 부르고, 코딩 보조와 다른 회사 AI 의 교차 의견, 홍보 글 다듬기를 맡아요. 바깥으로 게시하지는 않습니다."),
    ("publish", "기록·마감팀", "마감팀", "피클 · 레몬", "실행 기록 · 마감 점검 · 내일 예약",
     "피클이 일을 나누고 레몬 AI 도 함께 맡아요(협업). 하루 실행 기록을 모아 마감 점검을 하고 다음 날 예약을 챙깁니다. 바깥으로 게시하거나 보내는 일은 하지 않습니다."),
]

LOOP_STEPS = [
    {"n": 1, "title": "밤사이 수집", "short": "밤사이 수집", "desc": "깃허브 · PC 기록 동기화", "owner": "lead", "icon": "moon"},
    {"n": 2, "title": "아침 점검", "short": "아침 점검", "desc": "PC 진단 · 계정 사용량 · 열린 PR", "owner": "lead", "icon": "sun"},
    {"n": 3, "title": "낮 작업 실행", "short": "낮 작업", "desc": "작업 큐 · 코딩 · 테스트 실행", "owner": "field", "icon": "bolt"},
    {"n": 4, "title": "저녁 검수·승인", "short": "저녁 검수", "desc": "실행 결과 검수 · 승인함", "owner": "lead", "icon": "approve"},
    {"n": 5, "title": "마감 점검·다음 날 준비", "short": "마감 점검", "desc": "PR · 검사 · 내일 예약", "owner": "lead", "icon": "flag"},
]


def build(sources, anchor, now, public=True, data_dir=None):
    """sources/ 를 화면 상태로 바꿉니다.

    public=True(기본)면 공개 저장소에 올릴 파일이라 비공개 저장소 PR 제목을 '비공개 저장소 PR' 로 가립니다.
    이 PC 화면용 `data/live-state.local.json` 만 public=False(--local)로 제목까지 그대로 만듭니다.
    """
    deny = load_deny(sources)
    github = load(os.path.join(sources, "github.json"), {}) or {}
    meta = load(os.path.join(sources, "meta.json"), {}) or {}
    bot = load(os.path.join(sources, "kakaobot.json"), None)
    bot = bot if isinstance(bot, dict) and bot.get("found") else None

    prs = all_prs(github)
    merges = merges_by_day(prs)
    commits = commits_by_day(github)
    open_prs = [(s, p) for s, p in prs if p.get("state") == "OPEN"]
    weeks = week_of(anchor)
    repos = github.get("repos") or {}
    failed = [name.split("/")[-1] for name, row in repos.items() if row.get("ok") is False]
    all_failed = bool(failed) and not any(row.get("ok") is True for row in repos.values())
    observed = [to_kst(row.get("observedAt")) for row in repos.values()
                if all_failed or row.get("ok") is not False]
    collected = max(filter(None, observed), default=None) or to_kst(github.get("collectedAt"))
    warning = " · 조회 실패 " + ", ".join(failed) if failed else ""
    collected_day = iso(collected) if collected else ""
    collected_hm = collected.strftime("%H:%M") if collected else ""
    jin_commits = github.get("jinCommits") or []

    def merged_on(day, *repos):
        m = merges.get(day) or {}
        return sum(len(m.get(r) or []) for r in repos)

    # ── 팀 ──────────────────────────────────────────────────────────────────
    def counts(day):
        return {
            "lead": len(commits.get(day, [])) + merged_on(day, "Jin", "manmool"),
            "promo": 0,
            "field": merged_on(day, "hyeonjang", "mm-kakaobot"),
            "review": 0,
            "meta": 0,
            "publish": 0,
        }

    hist = [counts(d) for d in weeks]
    today_counts = counts(anchor)

    def team_note(id_):
        if id_ == "lead":
            return "오늘 Jin 커밋 %d건 · Jin·만물웹 머지 %d건" % (
                len(commits.get(anchor, [])), merged_on(anchor, "Jin", "manmool"))
        if id_ == "field":
            return "오늘 현장 앱·카톡봇 머지 %d건 · 열린 PR %d건" % (
                merged_on(anchor, "hyeonjang", "mm-kakaobot"),
                len([1 for s, _ in open_prs if s in ("hyeonjang", "mm-kakaobot")]))
        return "깃허브에 남은 오늘 기록 없음 · 큐 실행은 작업 큐에서 봅니다"

    teams = []
    for id_, name, short, who, area, desc in TEAMS:
        c = today_counts[id_]
        target = TEAM_TARGET[id_]
        teams.append({
            "id": id_, "name": name, "short": short, "who": who, "area": area, "desc": desc,
            "state": "working" if c else "idle", "count": c, "target": target, "unit": "건",
            "usage": round(c / target * 100) if target else 0,
            "history": [h[id_] for h in hist], "since": "",
            "shift": "작업방에서 선택할 때만 실행 · 자동 교대 제외" if id_ == "meta" else
                     "일일 목표 %d건 · 모델 한도 교대 기준은 설정의 70%% 규칙" % target,
            "note": "유료 계정 · 작업방 요청 대기" if id_ == "meta" else team_note(id_),
        })

    # ── 날짜별 루프 ────────────────────────────────────────────────────────
    by_repo_open = {}
    for s, _ in open_prs:
        by_repo_open[s] = by_repo_open.get(s, 0) + 1
    collected_repos = sorted({s for s, _ in prs} | ({"Jin"} if jin_commits else set()))

    loops = {}
    for day in weeks:
        is_future = day > anchor
        empty = "대기" if is_future else "완료"
        collected_today = (collected_day == day)
        day_commits = commits.get(day, [])

        # 1단계 — 밤사이 수집
        if collected_today:
            t1 = [{"t": "깃허브 PR · 커밋 수집", "team": "lead", "status": "완료",
                   "input": " · ".join(collected_repos) or "깃허브",
                   "output": "PR %d건 · Jin 커밋 %d건" % (len(prs), len(jin_commits))}]
        else:
            t1 = [{"t": "이날 수집 기록 없음", "team": "lead", "status": empty}]

        # 2단계 — 아침 점검 (열린 PR 은 수집한 날에만 셉니다)
        if collected_today:
            t2 = [{"t": "열린 PR %d건 확인" % len(open_prs), "team": "lead", "status": "완료",
                   "input": "깃허브 PR 목록",
                   "output": " · ".join("%s %d건" % kv for kv in sorted(by_repo_open.items())) or "열린 PR 없음"}]
        else:
            t2 = [{"t": "이날 점검 기록 없음", "team": "lead", "status": empty}]

        # 3단계 — 낮 작업 실행 (Jin 커밋)
        if day_commits:
            t3 = [{"t": "Jin 커밋 %d건" % len(day_commits), "team": "lead", "status": "완료",
                   "input": "Jin 저장소",
                   "output": short_text(mask(" · ".join(c.get("msg") or "" for c in day_commits[:3]), deny), 90)}]
        else:
            t3 = [{"t": "이날 커밋 없음", "team": "field", "status": empty}]

        # 4단계 — 저녁 검수·승인 (검토를 기다리는 PR)
        if collected_today and open_prs:
            t4 = [{"t": "PR 검토 대기 %d건" % len(open_prs), "team": "lead", "status": "대기",
                   "input": "깃허브 열린 PR", "output": "병합은 깃허브에서 대표님이 합니다"}]
        else:
            t4 = [{"t": "검토 대기 PR 없음", "team": "lead", "status": empty}]

        # 5단계 — 마감 점검 (머지된 PR)
        t5 = []
        for short in REPO_ORDER:
            day_merged = (merges.get(day) or {}).get(short) or []
            if day_merged:
                t5.append({"t": "%s PR %d건 머지" % (short, len(day_merged)), "team": REPO_TEAM.get(short, "lead"),
                           "status": "완료", "input": "깃허브 PR",
                           "output": short_text(" · ".join("#%s" % p.get("number") for p in day_merged), 60)})
        t5.append({"t": "다음 날 루프 준비", "team": "publish",
                   "status": "대기" if is_future or day == anchor else "완료",
                   "input": "내일 예약 · 큐", "output": "루프 예약"})

        bits = []
        if day_commits:
            bits.append("커밋 %d건" % len(day_commits))
        merged_total = merged_on(day, "Jin", "manmool", "hyeonjang")
        if merged_total:
            bits.append("머지 %d건" % merged_total)
        if collected_today and open_prs:
            bits.append("열린 PR %d건" % len(open_prs))
        loops[day] = {
            "note": "%s요일" % dow_label(day) + (" · " + " · ".join(bits) if bits else ""),
            "steps": [{"tasks": t} for t in (t1, t2, t3, t4, t5)],
        }

    # ── 결과물 — 깃허브 PR (열린 것 전부 + 최근 머지) ──────────────────────
    def pr_output(short, pr):
        merged = pr.get("state") == "MERGED"
        # 공개본(기본값 · --public)에서는 비공개 저장소 PR 제목을 그대로 공개 파일에 넣지 않습니다.
        # 이 PC 화면용(--local)일 때만 제목 그대로입니다.
        title = pr.get("title") or ""
        if public and short in PRIVATE_REPOS:
            title = "비공개 저장소 PR"
        # PR 제목뿐 아니라 작업 브랜치 이름(headRefName)도 비공개 저장소에서는 가립니다
        # — 브랜치 이름에 고객 이름 · 현장 주소 같은 낱말이 들어갈 수 있습니다.
        head = pr.get("headRefName") or ""
        if public and short in PRIVATE_REPOS and head:
            head = "private-branch"
        when = to_kst(pr.get("mergedAt") if merged else pr.get("createdAt"))
        n = pr.get("number")
        if merged:
            sub = "%s #%s · 머지됨" % (short, n)
        elif pr.get("isDraft"):
            sub = "%s #%s · 초안 PR · 깃허브에서 검토" % (short, n)
        else:
            sub = "%s #%s · 검토 대기 · 병합은 깃허브에서" % (short, n)
        safe_title = short_text(mask(title, deny), 80)
        if privacy_issues(safe_title, deny):
            safe_title = "%s #%s · 제목 비공개" % (short, n)
        return {
            "id": "pr-%s-%s" % (short.lower(), n),
            "type": "pr", "team": REPO_TEAM.get(short, "lead"),
            "title": safe_title, "sub": sub,
            "status": "done" if merged else "working",
            "at": ("%d/%d %s" % (when.month, when.day, when.strftime("%H:%M"))) if when else "",
            "step": 5 if merged else 4,
            "url": pr.get("url") or "", "prNumber": str(n or ""), "repo": short,
            "draft": pr.get("isDraft") is True,
            "pr": {"files": pr.get("changedFiles") or 0, "add": pr.get("additions") or 0,
                   "del": pr.get("deletions") or 0, "checks": checks_of(pr),
                   "base": pr.get("baseRefName") or "main", "head": head,
                   "fileList": []},
        }

    outputs = [pr_output(s, p) for s, p in
               sorted(open_prs, key=lambda x: str(x[1].get("createdAt") or ""), reverse=True)]
    since = add_days(anchor, -RECENT_MERGED_DAYS)
    recent = [(s, p) for s, p in prs if p.get("state") == "MERGED" and kst_day(p.get("mergedAt")) >= since]
    recent.sort(key=lambda x: str(x[1].get("mergedAt") or ""), reverse=True)
    outputs += [pr_output(s, p) for s, p in recent[:RECENT_MERGED_MAX]]

    # ── 교대 계획 · 설정 ───────────────────────────────────────────────────
    shift_plan = {
        "lanes": [
            {"team": "lead", "blocks": [
                {"start": "00:00", "end": "06:00", "label": "밤사이 수집", "tone": "night"},
                {"start": "06:00", "end": "09:00", "label": "아침 점검", "tone": "live"},
                {"start": "09:00", "end": "18:00", "label": "배분 · 검수", "tone": "live"},
                {"start": "18:00", "end": "21:00", "label": "검수 · 승인 요청", "tone": "live"},
                {"start": "21:00", "end": "24:00", "label": "마감 점검", "tone": "live"}]},
            {"team": "promo", "blocks": [
                {"start": "09:00", "end": "18:00", "label": "코딩 보조 · 교대 대기", "tone": "live"}]},
            {"team": "field", "blocks": [
                {"start": "06:00", "end": "09:00", "label": "PC 진단", "tone": "live"},
                {"start": "09:00", "end": "18:00", "label": "코딩 · 테스트", "tone": "live"},
                {"start": "18:00", "end": "21:00", "label": "PR · 검사", "tone": "live"}]},
            {"team": "review", "blocks": [
                {"start": "09:00", "end": "18:00", "label": "교차 검토 · 사본 시험", "tone": "live"}]},
            {"team": "meta", "blocks": []},
            {"team": "publish", "blocks": [
                {"start": "21:00", "end": "24:00", "label": "기록 정리 · 내일 예약", "tone": "live"}]},
        ],
        "limitMarks": [],
    }

    settings = {
        "schedule": [
            {"n": 1, "on": True, "start": "00:00"},
            {"n": 2, "on": True, "start": "06:17"},
            {"n": 3, "on": True, "start": "09:00"},
            {"n": 4, "on": True, "start": "18:00"},
            {"n": 5, "on": True, "start": "21:00"},
        ],
        "limit": {"threshold": 70, "autoSwitch": True, "reset": "매일 00:00"},
        "connections": [
            {"id": "github", "name": "깃허브", "group": "자료",
             "detail": "@%s · 열린 PR %d건" % (OWNER, len(open_prs)) + warning,
             "state": "check" if failed else "on" if prs else "off"},
        ],
        "autonomy": [
            {"id": "order", "label": "팀 작업 배정 · 재실행", "desc": "루프 태스크 실행과 큐 배정", "mode": "auto"},
            {"id": "merge", "label": "깃허브 PR 머지", "desc": "Jin · 만물웹 · 현장 앱", "mode": "ask"},
        ],
        "weekStrip": True,
        "notify": {"start": True, "approve": True},
    }
    if bot:
        # 개수 · 켜짐/꺼짐만 씁니다. 방 이름 · 오류 글은 원천에도 없고 여기서도 만들지 않습니다.
        settings["connections"].append({
            "id": "kakaobot", "name": "카톡봇", "group": "PC",
            "detail": short_text(mask(kakaobot_status.detail_text(bot), deny), 80),
            "state": {"on": "on", "check": "check"}.get(bot.get("state"), "off")})

    live_meta = {
        "mode": "live",
        "github": {"observedAt": collected.isoformat() if collected else "",
                   "failedRepos": failed, "allFailed": all_failed},
        "generatedAt": now.isoformat(timespec="minutes"),
        "generatedLabel": "%s %s" % (md(anchor), now.strftime("%H:%M")),
        "sources": [
            {"id": "github", "label": "깃허브",
             "detail": "PR %d건 · 열린 PR %d건 · Jin 커밋 %d건" % (len(prs), len(open_prs), len(jin_commits)) + warning,
             "at": collected_hm},
        ],
        "notes": [
            "Jin 은 AI 팀 운영만 봅니다. 현장 · 홍보 · 정산은 만물 현장 앱과 카톡봇에서 봅니다.",
            "동·호수, 고객 이름, 계좌·금액, 토큰은 이 파일에 넣지 않습니다.",
        ],
        "collector": {"collectedAt": meta.get("collectedAt", ""), "days": meta.get("days", 14)},
    }
    if bot:
        live_meta["sources"].append({
            "id": "kakaobot", "label": "카톡봇",
            "detail": short_text(mask(kakaobot_status.detail_text(bot), deny), 80),
            "at": (bot.get("updatedAt") or "")[11:16]})

    result = {
        "schema": 2,
        "demoDate": anchor,
        "weekStart": weeks[0],
        "live": live_meta,
        "profile": {"name": "전우철", "business": "만물인테리어", "contact": CONTACT, "area": "대전"},
        "teams": teams,
        "loopSteps": LOOP_STEPS,
        "loops": loops,
        "queue": [],
        "shifts": [],
        "shiftPlan": shift_plan,
        "handoffs": [],
        "approvals": [],
        "outputs": outputs,
        "settings": settings,
    }

    if not public:
        folder = Path(data_dir) if data_dir is not None else Path("data")
        local_now = now.astimezone(KST) if now.tzinfo is not None else now
        result["routines"] = routines.read_snapshot(folder, date.fromisoformat(anchor), local_now)
    return result


def main():
    safe_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", default="sources")
    ap.add_argument("--out", help="출력 파일 (기본: 공개/로컬에 맞는 data/live-state 파일)")
    ap.add_argument("--anchor", help="기준일 (기본: 오늘, Asia/Seoul)")
    ap.add_argument("--now", help="동기화 시각 (ISO, 기본: 지금)")
    ap.add_argument("--check", action="store_true", help="이미 만든 파일만 개인정보 검사")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--public", action="store_true",
                    help="(기본) 공개 저장소(GitHub)에 올릴 파일 — 비공개 저장소(mm-kakaobot)의 PR 제목을 가립니다")
    mode.add_argument("--local", action="store_true",
                    help="이 PC 화면용 파일(live-state.local.json) — 비공개 저장소 PR 제목까지 그대로 둡니다")
    args = ap.parse_args()
    if args.out is None:
        args.out = "data/live-state.local.json" if args.local else "data/live-state.json"

    if args.check:
        text = read_text(args.out)
        if not text:
            print("파일이 없습니다:", args.out)
            return 1
        issues = privacy_issues(text, load_deny(args.sources))
        if issues:
            print("개인정보 검사 실패:")
            for i in issues[:20]:
                print("  -", i)
            return 2
        print("개인정보 검사 통과:", args.out, len(text), "bytes")
        return 0

    now = datetime.fromisoformat(args.now).astimezone(KST) if args.now else kst()
    anchor = args.anchor or iso(now)
    print("기준일", anchor, "· 동기화", now.isoformat(timespec="minutes"))

    data = build(args.sources, anchor, now, public=not args.local, data_dir=Path(args.out).parent)
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"

    issues = privacy_issues(text, load_deny(args.sources))
    if issues:
        print("개인정보 검사에서 걸려 파일을 쓰지 않았습니다:")
        for i in issues[:30]:
            print("  -", i)
        return 2

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    print("저장:", args.out, "(", len(text), "bytes )")
    print("  결과물 %d · 승인 %d · 루프 %d일 · 팀 %d" %
          (len(data["outputs"]), len(data["approvals"]), len(data["loops"]), len(data["teams"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
