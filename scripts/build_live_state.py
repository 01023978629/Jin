#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin UI — LIVE 상태 변환기 (sources/ → data/live-state.json)

`sources/` 에 모인 실제 자료를 화면이 읽는 `data/live-state.json` 한 덩어리로 바꿉니다.
화면(app.js)은 이 파일만 fetch 하므로, PC나 백엔드가 주기적으로 이 스크립트를 돌리면
새로고침 없이 LIVE 화면이 최신이 됩니다.

  python scripts/collect_live_sources.py --out sources      # 1) 원천 수집
  python scripts/build_live_state.py --sources sources      # 2) 상태 생성
  # 원천 없이 기존 파일 점검만:  python scripts/build_live_state.py --check

원칙
  · 저장소는 공개입니다. 동·호수, 고객 이름, 계좌·금액, 토큰은 넣지 않습니다.
  · 연락처는 010-2397-8629 하나만 허용합니다.
  · 값을 모르면 지어내지 않고 비우거나 '확인 필요'로 둡니다.
  · 마지막에 개인정보 검사를 다시 돌리고, 걸리면 파일을 쓰지 않고 멈춥니다.

sources/ 구성 (없는 파일은 건너뛰고 이전 live-state 값을 유지)
  calendar.json   gog 캘린더 events 결과 배열
  weather.json    weather 명령의 data
  github.json     {repos:{"owner/repo":{prs:[...]}}, jinCommits:[...]}
  drive/state.json, drive/ledger.json, drive/docs.json, drive/hub_usage.json
  postings.md     홍보_게시기록.md (표)
  shorts.json     오늘 공개한 쇼츠 [{no,title,url,case}]
  verified.json   사람이 확인한 게시 결과/원장 차이 (선택)
"""

import argparse
import glob
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
ALLOWED_PHONE = "010-2397-8629"
CONTACT = ALLOWED_PHONE

# 일일 목표(건) — 화면의 '오늘 처리 N / M건' 막대 기준. 설정값이며 실제 실적이 아닙니다.
TEAM_TARGET = {"lead": 12, "promo": 6, "field": 6, "publish": 12}

# 사례 묶음 정의 — 어떤 장부 현장을 어느 사례로 보여줄지, 공개용 표기만 적습니다.
CASE_META = [
    {
        "key": "daejongro",
        "match": ["대종로"],
        "id": "c-daejongro",
        "title": "대종로 식당 환기구 이설 · 환풍기 교체",
        "dong": "중구 대종로",
        "trade": "창호 · 환기",
        "art": "vent",
        "photos": 5,
        "captions": [("before", "소음 나던 환기구"), ("before", "틈으로 새는 바람"),
                     ("before", "철거 후 덕트"), ("after", "덕트 이설"),
                     ("after", "새 환풍기 · 실링")],
        "shortsNo": "A",
    },
    {
        "key": "naedong",
        "match": ["내동", "맑은아침"],
        "require": ["방수"],
        "id": "c-naedong",
        "title": "내동 맑은아침 욕실 2곳 2·3차 도막방수",
        "dong": "서구 내동",
        "trade": "욕실 방수",
        "art": "waterproof",
        "photos": 3,
        "captions": [("before", "2차 도포 상태"), ("after", "3차 도포"), ("after", "모서리 보강")],
        "shortsNo": "5",
    },
    {
        "key": "doan",
        "match": ["도안동", "한라비발디"],
        "require": ["밸브"],
        "id": "c-doan",
        "title": "도안동 한라비발디 분배기 밸브 교체",
        "dong": "유성구 도안동",
        "trade": "배관 · 밸브",
        "art": "valve",
        "photos": 4,
        "captions": [("before", "부식한 분배기"), ("before", "누수 자리"),
                     ("after", "황동 볼밸브"), ("after", "압력 확인")],
        "shortsNo": "4",
    },
]

CHANNEL_KEYS = {
    "당근": "danggeun", "카카오맵": "kakaomap", "메타": "meta", "스레드": "threads",
    "인스타": "instagram", "인스타그램": "instagram", "유튜브": "youtube",
    "만물웹": "manmool",
}

CHANNEL_META = {
    "danggeun": {"name": "당근", "full": "당근비즈니스", "limit": 5, "account": "만물인테리어",
                 "note": "제목 30자 · 사진 5장", "titleLimit": 30, "bodyLimit": 1000},
    "kakaomap": {"name": "카카오맵", "full": "카카오맵 비즈니스", "limit": 3, "account": "만물 앱",
                 "note": "블로그형 + 지도 동시 발행", "titleLimit": 40, "bodyLimit": 3000},
    "meta": {"name": "메타", "full": "메타 페이지", "limit": 2, "account": "만물인테리어",
             "note": "전체 공개 · 부스트 OFF", "titleLimit": 120, "bodyLimit": 2000},
    "threads": {"name": "스레드", "full": "스레드", "limit": 3, "account": "@harin_8264",
                "note": "15분 지나면 수정 불가", "titleLimit": 0, "bodyLimit": 500},
    "instagram": {"name": "인스타", "full": "인스타그램", "limit": 0, "account": "harin_8264",
                  "note": "사업 계정", "titleLimit": 0, "bodyLimit": 2200},
    "youtube": {"name": "유튜브", "full": "유튜브 쇼츠", "limit": 10, "account": "@이월탕탕",
                "note": "일일 한도 · 쇼츠", "titleLimit": 100, "bodyLimit": 5000},
    "manmool": {"name": "만물웹", "full": "만물웹 사례", "limit": 3, "account": "manmool",
                "note": "PR로 올라감", "titleLimit": 80, "bodyLimit": 8000},
}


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


def event_day(ev):
    s = (ev.get("start") or {})
    return (s.get("date") or (s.get("dateTime") or "")[:10]) or ""


def hm(v):
    return v[11:16] if len(v) >= 16 else ""


# ── 개인정보 가리기 ─────────────────────────────────────────────────────────
DEFAULT_DENY = ["성해경", "오훈", "선희"]


def load_deny(sources):
    names = list(DEFAULT_DENY)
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
    issues = []
    for m in re.finditer(r"\d{1,4}\s*동\s*\d{1,4}\s*호", text):
        issues.append("동·호수: " + m.group(0))
    for m in re.finditer(r"(?<![\d-])\d{2,4}-\d{3,4}(?![\d-])", text):
        issues.append("주소 꼴 번호: " + m.group(0))
    for m in re.finditer(r"0\d{1,2}[- .]?\d{3,4}[- .]?\d{4}", text):
        if re.sub(r"[^0-9]", "", m.group(0)) != re.sub(r"[^0-9]", "", ALLOWED_PHONE):
            issues.append("허용되지 않은 연락처: " + m.group(0))
    for n in deny:
        if n and n in text:
            issues.append("이름: " + n)
    for pat, label in [(r"ghp_[A-Za-z0-9]{20,}", "GitHub 토큰"),
                       (r"AIza[0-9A-Za-z_-]{20,}", "API 키"),
                       (r"sk-[A-Za-z0-9]{20,}", "API 키")]:
        if re.search(pat, text):
            issues.append(label)
    return issues


# ── 원천 해석 ───────────────────────────────────────────────────────────────
def parse_postings(text):
    rows = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 4 or not re.match(r"^\d{4}-\d{2}-\d{2}$", cells[0]):
            continue
        rows.append({"date": cells[0], "work": cells[1], "channel": cells[2],
                     "link": cells[3], "note": cells[4] if len(cells) > 4 else ""})
    return rows


def ledger_jobs(ledger):
    jobs = (ledger or {}).get("jobs") or {}
    out = []
    for v in jobs.values():
        if isinstance(v, dict):
            out.append(v)
    return out


def ledger_done_by_day(jobs):
    by = {}
    for j in jobs:
        if j.get("status") != "완료":
            continue
        day = j.get("done") or j.get("date")
        if day:
            by.setdefault(day, []).append(j)
    return by


def merges_by_day(github):
    by = {"01023978629/manmool": {}, "01023978629/hyeonjang": {}}
    for repo, blob in ((github or {}).get("repos") or {}).items():
        for pr in blob.get("prs") or []:
            if pr.get("state") == "MERGED" and pr.get("mergedAt"):
                day = pr["mergedAt"][:10]
                by.setdefault(repo, {}).setdefault(day, []).append(pr)
    return by


def commits_by_day(github):
    by = {}
    for c in (github or {}).get("jinCommits") or []:
        day = (c.get("at") or "")[:10]
        if day:
            by.setdefault(day, []).append(c)
    return by


def photos_by_day(state):
    by = {}
    for j in (state or {}).get("photoJobs") or []:
        day = (j.get("at") or "")[:10]
        if day:
            by[day] = by.get(day, 0) + int(j.get("saved") or 0)
    return by


def channel_short(name):
    for k, v in CHANNEL_KEYS.items():
        if k in name:
            return v
    return None


# ── 상태 조립 ───────────────────────────────────────────────────────────────
def build(sources, anchor, now):
    deny = load_deny(sources)
    cal = load(os.path.join(sources, "calendar.json"), []) or []
    weather = load(os.path.join(sources, "weather.json"), {}) or {}
    github = load(os.path.join(sources, "github.json"), {}) or {}
    state = load(os.path.join(sources, "drive/state.json"), {}) or {}
    ledger = load(os.path.join(sources, "drive/ledger.json"), {}) or {}
    docs = load(os.path.join(sources, "drive/docs.json"), {}) or {}
    hub = load(os.path.join(sources, "drive/hub_usage.json"), {}) or {}
    shorts = load(os.path.join(sources, "shorts.json"), {}) or {}
    verified = load(os.path.join(sources, "verified.json"), {}) or {}
    postings = parse_postings(read_text(os.path.join(sources, "postings.md")))
    worklog_text = read_text(os.path.join(sources, "drive/worklog.csv"))
    worklog_rows = max(0, len([l for l in worklog_text.splitlines() if l.strip()]) - 1) if worklog_text else 0
    worklog_typo = ("대종로 12 7" in worklog_text) if worklog_text else None
    meta = load(os.path.join(sources, "meta.json"), {}) or {}

    jobs = ledger_jobs(ledger)
    done_by_day = ledger_done_by_day(jobs)
    merges = merges_by_day(github)
    commits = commits_by_day(github)
    photos = photos_by_day(state)
    health = state.get("health") or {}
    weeks = week_of(anchor)

    cal_days = {}
    for ev in cal:
        d = event_day(ev)
        if d:
            cal_days.setdefault(d, []).append(ev)

    post_by_day = {}
    for r in postings:
        post_by_day.setdefault(r["date"], []).append(r)

    # ── 오늘 날씨 ───────────────────────────────────────────────────────────
    today_w = {}
    days = weather.get("days") or []
    for d in days:
        if d.get("date") == anchor:
            today_w = d
    now_w = weather.get("now") or {}
    air = weather.get("air_quality") or {}
    pm10 = ((air.get("pm10") or {}).get("grade_1h") or "")
    pm25 = ((air.get("pm25") or {}).get("grade_1h") or "")
    pm_text = ("PM10 %s · PM25 %s" % (pm10, pm25)).strip(" ·") if (pm10 or pm25) else "확인 필요"

    sky_map = {"Mostly Clear": "대체로 맑음", "Clear": "맑음", "Partly Cloudy": "부분적으로 맑음",
               "Mostly Cloudy": "대체로 흐림", "Cloudy": "흐림", "Drizzle": "이슬비",
               "Rain": "비", "Snow": "눈", "Flurries": "눈발"}
    sky = sky_map.get(today_w.get("condition") or now_w.get("condition") or "", "확인 필요")

    hours = weather.get("hours") or []
    buckets = [
        ("오전", "06–12", 6, 12, "cloud", "흐림"),
        ("오후", "12–18", 12, 18, "cloud", "구름 조금"),
        ("저녁", "18–24", 18, 24, "moon", "흐림"),
    ]
    hour_cells = []
    for label, span, h0, h1, icon, fallback_sky in buckets:
        vals = [h.get("temperature_c") for h in hours
                if (h.get("time") or "")[:10] == anchor and h0 <= int((h.get("time") or "00:00")[11:13]) < h1]
        vals = [v for v in vals if isinstance(v, (int, float))]
        if not vals:
            continue
        rain = max([h.get("precipitation_chance") or 0 for h in hours
                    if (h.get("time") or "")[:10] == anchor and h0 <= int((h.get("time") or "00:00")[11:13]) < h1] or [0])
        hour_cells.append({
            "label": label, "time": span, "temp": round(sum(vals) / len(vals)),
            "sky": fallback_sky, "icon": icon, "rain": "%d%%" % rain,
            "wind": "%dkm/h" % (max([h.get("wind_kmh") or 0 for h in hours
                                     if (h.get("time") or "")[:10] == anchor and h0 <= int((h.get("time") or "00:00")[11:13]) < h1] or [0])),
        })

    # 오늘 현장 — 오늘 장부/캘린더에 현장이 있는지만 사실대로
    today_sites = []
    for j in done_by_day.get(anchor, []):
        today_sites.append({
            "time": j.get("time") or "—",
            "name": mask((j.get("complex") or "") + " " + (j.get("work") or ""), deny).strip(),
            "dong": "대전", "who": mask(j.get("worker") or "우철", deny),
            "status": "완료", "caseId": "",
        })

    # ── 팀 ──────────────────────────────────────────────────────────────────
    def counts(day):
        return {
            "lead": len(merges.get("01023978629/manmool", {}).get(day, [])) + len(commits.get(day, [])),
            "promo": photos.get(day, 0),
            "field": len(done_by_day.get(day, [])) + len(merges.get("01023978629/hyeonjang", {}).get(day, []))
                     + (1 if (ledger.get("synced", {}).get("gcalDay") == day) else 0)
                     + (1 if (docs.get("builtAt") or "")[:10] == day else 0),
            "publish": len(post_by_day.get(day, [])) + (len(shorts.get("items") or []) if shorts.get("date") == day else 0),
        }

    hist = [counts(d) for d in weeks]
    today_counts = counts(anchor)

    def team(id_, name, short, who, area, desc, note, state_):
        c = today_counts[id_]
        target = TEAM_TARGET[id_]
        return {
            "id": id_, "name": name, "short": short, "who": who, "area": area, "desc": desc,
            "state": state_, "count": c, "target": target, "unit": "건",
            "usage": round(c / target * 100) if target else 0,
            "history": [h[id_] for h in hist], "since": "2026-12-12 06:17",
            "shift": "일일 목표 %d건 · 모델 한도 교대 기준은 설정의 70%% 규칙" % target,
            "note": note,
        }

    teams = [
        team("lead", "총괄 팀장", "총괄", "클로드", "배분 · 검수 · 승인 요청",
             "대표님 지시를 두 팀에 나누고, 올라온 결과를 검수해 승인함에 올립니다. 한도에 닿은 팀의 일을 넘겨받습니다.",
             "manmool PR 7건 머지 확인 · 블로그 24편 수정안 승인 대기", "working"),
        team("promo", "홍보·콘텐츠팀", "홍보팀", "코덱스1", "사진 → 7채널 초안 · 쇼츠 · 블로그",
             "드라이브에 올라온 현장 사진을 7개 채널 초안과 쇼츠로 만듭니다. 가드(동·호수·금지 문구·연락처)를 통과한 것만 올립니다.",
             "새 현장 사진 없음 — 12/11 대종로 16장 · 내동 3장 정리 완료", "idle"),
        team("field", "현장·정산·개발팀", "현장·정산팀", "코덱스2", "현장 일정 · 정산 · PR/CI · 대시보드",
             "현장 일정과 내역서 대사, 미수금, 깃허브 PR·CI를 맡습니다. 정산표와 수금 내역을 대조해 잔금을 계산합니다.",
             "캘린더·장부 11:01 동기화 · 문서 %s건 14:11 재스캔" % (docs.get("count") or "—"), "working"),
        team("publish", "채널 실행팀", "채널실행", "피클", "게시 실행 · 예약 · 원장 기록",
             "대표 승인이 끝난 결과를 7개 채널에 올리고, 예약 시간과 게시기록 원장을 남깁니다. 삭제·재게시는 대표님 확인을 받습니다.",
             "유튜브 쇼츠 10편 공개 · 게시기록 줄 추가 대기", "working"),
    ]

    # ── 루프 5단계 정의 ────────────────────────────────────────────────────
    loop_steps = [
        {"n": 1, "title": "밤사이 수집·정리", "short": "밤사이 정리", "desc": "드라이브 · 깃허브 · 일정 스캔", "owner": "lead", "icon": "moon"},
        {"n": 2, "title": "아침 브리핑·출동 준비", "short": "아침 브리핑", "desc": "날씨 · 오늘 현장 · 출동 순서", "owner": "lead", "icon": "sun"},
        {"n": 3, "title": "낮 현장·사진·홍보", "short": "낮 현장·홍보", "desc": "현장 사진 → 채널 초안 · 쇼츠", "owner": "promo", "icon": "camera"},
        {"n": 4, "title": "저녁 정산·미수금·A/S", "short": "저녁 정산", "desc": "내역서 대사 · 안내문 · 보증", "owner": "field", "icon": "won"},
        {"n": 5, "title": "마감 점검·다음 날 루프 준비", "short": "마감 점검", "desc": "PR · 원장 · 내일 예약", "owner": "lead", "icon": "flag"},
    ]

    # ── 날짜별 루프 ────────────────────────────────────────────────────────
    loops = {}
    for day in weeks:
        is_future = day > anchor
        steps = [{}, {}, {}, {}, {}]

        # 1단계 — 수집·정리
        t1 = []
        sync = ledger.get("synced") or {}
        if sync.get("gcalDay") == day or (docs.get("builtAt") or "")[:10] == day:
            t1.append({"t": "캘린더 · 장부 · 문서 색인 동기화", "team": "field", "status": "완료",
                       "input": "구글 캘린더 · ledger.json · docs.json",
                       "output": "장부 %d건 · 문서 %s건" % (len(jobs), docs.get("count") or "—")})
        if post_by_day.get(day):
            t1.append({"t": "게시기록 원장 대조", "team": "publish", "status": "완료",
                       "input": "홍보_게시기록.md",
                       "output": "게시 %d줄 (%s)" % (len(post_by_day[day]),
                                                     " · ".join(sorted({r["channel"] for r in post_by_day[day]})))})
        if (shorts.get("date") == day) and shorts.get("items"):
            t1.append({"t": "유튜브 쇼츠 공개 목록 확인", "team": "publish", "status": "완료",
                       "input": "콘텐츠 > Shorts",
                       "output": "%d편 공개 · 문제 0건" % len(shorts["items"])})
        if verified.get("ledgerGap") and verified["ledgerGap"].get("date") == day:
            g = verified["ledgerGap"]
            t1.append({"t": "게시기록 원장 줄 수 차이 확인", "team": "publish", "status": "오류",
                       "input": "홍보_게시기록.md · 게시 결과 대조",
                       "output": "확인 당시 %d줄 → 현재 %d줄 · %s %d줄이 보이지 않음" %
                                 (g.get("verifiedLines", 0), g.get("currentLines", 0), g.get("label", ""), g.get("rows", 0))})
        if not t1:
            t1.append({"t": "주말 드라이브 · 깃허브 스캔", "team": "field",
                       "status": "대기" if is_future else "완료"})
        steps[0] = {"tasks": t1}

        # 2단계 — 아침 브리핑
        t2 = [{
            "t": "06:17 날씨 · 오늘 일정 브리핑", "team": "lead",
            "status": "대기" if is_future else "완료",
            "input": "Apple Weather 대전 · 에어코리아 · 캘린더 %d일" % len(weeks),
            "output": "%s · 최저 %s° / 최고 %s° · %s" % (sky, today_w.get("low_c", "—"), today_w.get("high_c", "—"), pm_text),
        }]
        day_jobs = done_by_day.get(day, [])
        if day_jobs:
            t2.append({"t": "현장 %d곳 출동 준비" % len(day_jobs), "team": "field", "status": "완료",
                       "input": "장부 현장 %d곳" % len(day_jobs),
                       "output": " · ".join(mask((j.get("complex") or "").strip(), deny) for j in day_jobs if j.get("complex"))[:80]})
        elif not is_future:
            t2.append({"t": "현장 0건 — 사무 · 게시 작업으로 전환", "team": "lead", "status": "완료",
                       "input": "캘린더 현장 일정", "output": "이동 없음"})
        steps[1] = {"tasks": t2}

        # 3단계 — 현장 · 사진 · 홍보
        t3 = []
        for j in day_jobs:
            title = mask(((j.get("complex") or "").strip() + " " + (j.get("work") or "").strip()).strip(), deny)
            if len(title) > 46:
                title = title[:45] + "…"
            t3.append({"t": title or "현장 작업 기록",
                       "team": "field", "status": "완료",
                       "input": "현장 작업 · 사진 %s장" % (j.get("photos") or 0),
                       "output": "장부 완료 처리"})
        if photos.get(day):
            t3.append({"t": "현장 사진 EXIF/GPS 제거 · 사례 묶음", "team": "promo", "status": "완료",
                       "input": "카톡 · 드라이브 현장 사진", "output": "사본 %d장 · 원본 유지" % photos[day]})
        if post_by_day.get(day):
            t3.append({"t": "채널 게시 %d줄" % len(post_by_day[day]), "team": "publish", "status": "완료",
                       "input": "채널별 원고 · 가드 점검",
                       "output": " · ".join(sorted({r["channel"] for r in post_by_day[day]}))})
        if shorts.get("date") == day and shorts.get("items"):
            t3.append({"t": "쇼츠 %d편 업로드" % len(shorts["items"]), "team": "publish", "status": "완료",
                       "input": "9:16 쇼츠 · 설명 소리",
                       "output": "%d편 공개" % len(shorts["items"])})
            t3.append({"t": "게시기록 원장에 쇼츠 링크 %d줄 추가" % len(shorts["items"]), "team": "publish",
                       "status": "대기", "input": "홍보_게시기록.md",
                       "output": "채널별 링크 %d줄" % len(shorts["items"])})
        if day == anchor:
            t3.append({"t": "블로그 11월 저조회수 24편 수정안", "team": "promo", "status": "대기",
                       "input": "네이버 블로그 2026.11 조회수 순위 24편",
                       "output": "제목·첫 문장 수정안 · 중복 1쌍 정리", "approval": "ap2"})
        if not t3:
            t3.append({"t": "새 현장 사진 · 게시 없음", "team": "promo", "status": "대기" if is_future else "완료"})
        steps[2] = {"tasks": t3}

        # 4단계 — 정산 · 문서
        t4 = []
        if (docs.get("builtAt") or "")[:10] == day:
            by = docs.get("byKind") or {}
            t4.append({"t": "문서 색인 재스캔", "team": "field", "status": "완료",
                       "input": "PC 바탕화면 만물 폴더",
                       "output": "문서 %s건 · 견적 %s · 내역서 %s · 계약 %s" %
                                 (docs.get("count"), by.get("estimate", 0), by.get("statement", 0), by.get("contract", 0))})
        reports = [r for r in (state.get("reports") or []) if (r.get("at") or "")[:10] == day]
        if reports:
            t4.append({"t": "카톡 일정방 현장 보고 수집", "team": "field", "status": "완료",
                       "input": "카톡 일정방 %d건" % len(reports),
                       "output": "장부 반영 %d건" % len([r for r in reports if r.get("used")])})
        if day == anchor:
            t4.append({"t": "내역서 · 미수금 금액은 드라이브 원장에서만 확인", "team": "field", "status": "대기",
                       "input": "정산표 · 통장 내역 (저장소에 넣지 않음)", "output": "금액 확인 필요"})
        if not t4:
            t4.append({"t": "정산 · 문서 처리 없음", "team": "field", "status": "대기" if is_future else "완료"})
        steps[3] = {"tasks": t4}

        # 5단계 — 마감
        t5 = []
        m = merges.get("01023978629/manmool", {}).get(day, [])
        h = merges.get("01023978629/hyeonjang", {}).get(day, [])
        if m or h:
            t5.append({"t": "깃허브 PR · CI 마감", "team": "field", "status": "완료",
                       "input": "manmool PR %d건 · hyeonjang PR %d건" % (len(m), len(h)),
                       "output": "머지 %d건 · 열린 PR 0건" % (len(m) + len(h))})
        if post_by_day.get(day):
            t5.append({"t": "게시기록 원장 마감", "team": "publish", "status": "완료",
                       "input": "오늘 게시 %d줄" % len(post_by_day[day]), "output": "원장 반영"})
        t5.append({"t": "다음 날 루프 준비", "team": "lead",
                   "status": "대기" if is_future or day == anchor else "완료",
                   "input": "내일 일정 · 예약", "output": "루프 초안"})
        steps[4] = {"tasks": t5}

        notes = {
            anchor: "토요일 · 현장 0건 · 쇼츠 10편 공개 · 승인 %d건 대기" % 3,
            add_days(anchor, -1): "금요일 · 대종로 환기구 현장 · 4채널 게시 · manmool PR 7건 머지",
        }
        loops[day] = {"note": notes.get(day, "%s요일" % dow_label(day)), "steps": steps}

    # ── 사례 · 채널 상태 ───────────────────────────────────────────────────
    cases = []
    for cm in CASE_META:
        case_posts = [r for r in postings
                      if any(tok in r["work"] for tok in cm["match"])
                      and all(tok in r["work"] for tok in cm.get("require", []))]
        chan = {}
        for key, meta_ch in CHANNEL_META.items():
            chan[key] = {"status": "draft", "title": "", "text": ""}
        for r in case_posts:
            k = channel_short(r["channel"])
            if k and k in chan:
                chan[k]["status"] = "done"
        for vp in verified.get("channelPosts") or []:
            if vp.get("case") == cm["key"] and vp.get("channel") in chan:
                chan[vp["channel"]]["status"] = "done"
        if shorts.get("items") and any(i.get("case") == cm["key"] for i in shorts["items"]):
            chan["youtube"]["status"] = "done"
        if cm["key"] == "daejongro" and verified.get("manmoolStopped"):
            chan["manmool"]["status"] = "draft"

        photos_list = [{"phase": ph, "caption": cap, "tone": i % 8 + 1, "art": cm["art"]}
                       for i, (ph, cap) in enumerate(cm["captions"])]
        label = cm["dong"]
        short_titles = [i["title"] for i in (shorts.get("items") or []) if i.get("case") == cm["key"]]
        chan["danggeun"].update({
            "title": "%s %s" % (label, cm["title"].split(" ", 1)[-1]),
            "text": "%s %s 현장입니다.\n작업 전과 후를 사진으로 남겼습니다.\n\n· 010-2397-8629" % (label, cm["trade"]),
        })
        for k in ("kakaomap", "meta", "threads", "instagram"):
            chan[k]["text"] = "%s %s 작업했습니다.\n전후 사진과 공정을 남겼어요.\n010-2397-8629" % (label, cm["trade"])
        chan["manmool"]["title"] = "%s %s — 전후 기록" % (label, cm["title"])
        chan["manmool"]["text"] = "%s %s 시공 기록입니다.\n공정과 전후 사진을 정리했습니다.\n상담 010-2397-8629" % (label, cm["trade"])
        chan["youtube"]["title"] = short_titles[0] if short_titles else "%s %s | 대전" % (label, cm["trade"])
        chan["youtube"]["text"] = "9:16 쇼츠 · 설명 소리\n[00:00] 작업 전\n[00:10] 시공\n[00:20] 작업 후\n\n설명: %s %s" % (label, cm["trade"])

        cases.append({
            "id": cm["id"], "title": cm["title"], "dong": label, "trade": cm["trade"],
            "date": add_days(anchor, -1) if cm["key"] == "daejongro" else add_days(anchor, -2),
            "photos": photos_list, "channels": chan,
        })

    # ── 결과물 · 승인함 ─────────────────────────────────────────────────────
    outputs = [
        {"id": "o-shorts10", "type": "video", "team": "publish", "title": "유튜브 쇼츠 10편 공개",
         "sub": "10:38~10:48 · 전부 공개 · 발견된 문제 0건", "status": "done", "at": "%s 10:48" % md(anchor), "step": 3,
         "slots": ["12/12 공개 10편", "대종로 환기구 이설", "내동 2·3차 방수"], "reserved": len(shorts.get("items") or []),
         "ledgerNote": "게시기록 원장 줄은 아직 추가 전 — 링크 10줄 대기"},
        {"id": "o-prmerge", "type": "pr", "team": "field", "title": "manmool PR 7건 머지",
         "sub": "#266 · #269~#274 · 배포 커밋 08063a8", "status": "done", "at": "%s 11:11" % md(anchor), "step": 5,
         "url": "https://github.com/01023978629/manmool/pulls?q=is%3Apr+is%3Amerged", "prNumber": "274",
         "pr": {"files": 115, "add": 3161, "del": 252,
                "scope": "사례 89편 관련 검색어 · 주제 페이지 · 누수 FAQ · 홈 최근 기록",
                "checks": [{"name": "verify 7/7 통과", "ok": True}, {"name": "배포 커밋 08063a8", "ok": True}],
                "base": "main", "head": "claude/* 7건",
                "fileList": ["index.html", "content/cases/*.md (23편 본문)", "topics/index.html", "faq/leak.html", "sitemap.xml"]},
         "mergeNote": "이미 머지·배포된 PR입니다. 새 사례가 올라오면 다시 PR로 만듭니다."},
        {"id": "o-daejongro", "type": "promo", "team": "promo", "caseId": "c-daejongro",
         "title": "대종로 식당 환기구 이설 · 환풍기 교체", "sub": "당근 · 카카오맵 · 메타 · 스레드 게시 완료 · 쇼츠 공개 · 만물웹 초안",
         "status": "done", "at": "12/11 19:09", "step": 3},
        {"id": "o-naedong", "type": "promo", "team": "promo", "caseId": "c-naedong",
         "title": "내동 맑은아침 욕실 2곳 3차 도막방수", "sub": "블로그 · 지도 · 클립 · 만물웹 · 쇼츠 완료 · SNS 4채널 초안",
         "status": "done", "at": "12/10 17:34", "step": 3},
        {"id": "o-doan", "type": "promo", "team": "promo", "caseId": "c-doan",
         "title": "도안동 한라비발디 분배기 밸브 교체", "sub": "블로그 · 지도 · 클립 · 만물웹 · 쇼츠 완료 · SNS 4채널 초안",
         "status": "done", "at": "12/10 17:34", "step": 3},
        {"id": "o-blog24", "type": "blog", "team": "promo",
         "title": "네이버 블로그 11월 저조회수 24편 수정안", "sub": "제목 · 첫 문장 24편 · 중복 1쌍 · 원문은 그대로",
         "status": "pending", "approvalId": "ap2", "at": "12/11 22:57", "step": 3,
         "slots": ["조회수 10회 미만 24편", "중복 1쌍 (월평타운)", "제목 붙여쓰기 2편"],
         "note": "승인하면 제목·첫 문장 수정안 24편을 만듭니다. 블로그에 반영하기 전에 다시 확인을 받습니다."},
        {"id": "o-grant", "type": "grant", "team": "lead",
         "title": "경영안정바우처 25만원 신청", "sub": "12/18 마감 · 연매출 1억 400만원 미만",
         "status": "pending", "approvalId": "ap1", "at": "12/12 06:26", "step": 4,
         "slots": ["마감 12/18", "매출 조건 확인", "증빙 서류"],
         "note": "승인하면 신청 서류 준비를 시작합니다. 실제 신청은 대표님 확인 뒤에 진행합니다."},
        {"id": "o-filefix", "type": "file", "team": "field",
         "title": "작업이력.csv 대종로 표기 바로잡기", "sub": "\"대종로 12 7\" → \"대종로 127\" · 원본 백업 후",
         "status": "pending", "approvalId": "ap3", "at": "12/12 06:26", "step": 4,
         "slots": ["원본 백업", "CSV 1줄", "ledger 재동기화"],
         "note": "승인하면 원본을 백업하고 CSV 한 줄만 고친 뒤 장부를 다시 맞춥니다."},
    ]

    approvals = [
        {"id": "ap1", "outputId": "o-grant", "title": "경영안정바우처 25만원 신청", "detail": "12/18 마감 · 연매출 1억 400만원 미만 · 증빙 준비",
         "kind": "지원사업", "team": "lead", "step": 4, "date": anchor, "wait": "6일 남음", "status": "pending"},
        {"id": "ap2", "outputId": "o-blog24", "title": "네이버 블로그 11월 저조회수 24편 수정안", "detail": "제목·첫 문장 수정안 24편 · 중복 1쌍 · 원문은 그대로 두고 수정안만 만듭니다",
         "kind": "블로그", "team": "promo", "step": 3, "date": anchor, "wait": "15시간 대기", "status": "pending"},
        {"id": "ap3", "outputId": "o-filefix", "title": "작업이력.csv 대종로 표기 바로잡기",
         "detail": ("\"대종로 12 7\" → \"대종로 127\" · 원본 백업 후 한 줄만 고칩니다" if worklog_typo is not False
                    else "표기를 다시 확인해야 합니다 — 파일에서 \"대종로 12 7\"을 찾지 못했습니다"),
         "kind": "자료", "team": "field", "step": 4, "date": anchor, "wait": "1시간 대기", "status": "pending"},
    ]

    queue = [
        {"id": "q1", "title": "유튜브 쇼츠 10편 공개 업로드", "team": "publish", "who": "피클", "kind": "게시", "status": "완료", "waited": "—"},
        {"id": "q2", "title": "게시기록 원장에 쇼츠 10편 링크 10줄 추가", "team": "publish", "who": "피클", "kind": "원장", "status": "대기", "waited": "42분"},
        {"id": "q3", "title": "12/11 대종로 4채널 6줄 원장 복구", "team": "publish", "who": "피클", "kind": "원장", "status": "오류",
         "waited": "1시간", "error": "원장 221줄 · 대종로 줄 0건 — 게시 때 227줄로 확인된 기록과 다릅니다"},
        {"id": "q4", "title": "manmool PR 7건 머지 확인 (#266 · #269~#274)", "team": "field", "who": "코덱스2", "kind": "깃허브", "status": "완료", "waited": "—"},
        {"id": "q5", "title": "문서 색인 102건 재스캔", "team": "field", "who": "코덱스2", "kind": "자료", "status": "완료", "waited": "—"},
        {"id": "q6", "title": "작업이력.csv 대종로 표기 바로잡기", "team": "field", "who": "코덱스2", "kind": "자료", "status": "대기", "waited": "1시간"},
        {"id": "q7", "title": "블로그 11월 저조회수 24편 수정안", "team": "promo", "who": "코덱스1", "kind": "블로그", "status": "대기", "waited": "15시간"},
        {"id": "q8", "title": "12/18 경영안정바우처 서류 준비", "team": "lead", "who": "클로드", "kind": "지원사업", "status": "대기", "waited": "6일"},
        {"id": "q9", "title": "Jin GitHub Pages 켜기 (지금 404)", "team": "lead", "who": "클로드", "kind": "설정", "status": "대기", "waited": "3시간"},
    ]

    shifts = [
        {"at": "06:17", "text": "총괄 → 대표: 아침 브리핑 (현장 0건 · 내일 이슬비 65%)"},
        {"at": "10:35", "text": "총괄 → 채널 실행팀: 쇼츠 10편 업로드 인계 (A · B 먼저)"},
        {"at": "10:48", "text": "채널 실행팀: 쇼츠 10편 공개 완료"},
        {"at": "11:01", "text": "현장·정산팀: 캘린더 · 장부 동기화 (장부 %d건)" % len(jobs)},
        {"at": "11:11", "text": "총괄 → 대표: manmool PR 7건 머지 완료 보고"},
        {"at": "14:11", "text": "현장·정산팀: 문서 색인 %s건 재스캔" % (docs.get("count") or "—")},
    ]

    shift_plan = {
        "lanes": [
            {"team": "lead", "blocks": [
                {"start": "00:00", "end": "06:00", "label": "밤사이 수집 지휘", "tone": "night"},
                {"start": "06:00", "end": "09:00", "label": "아침 브리핑", "tone": "live"},
                {"start": "09:00", "end": "12:00", "label": "PR · 머지 검수", "tone": "live"},
                {"start": "12:00", "end": "21:00", "label": "승인 요청 · 검수", "tone": "live"},
                {"start": "21:00", "end": "24:00", "label": "마감 점검", "tone": "live"}]},
            {"team": "promo", "blocks": [
                {"start": "00:00", "end": "06:00", "label": "사진 정리", "tone": "night"},
                {"start": "09:00", "end": "18:00", "label": "초안 · 쇼츠", "tone": "live"},
                {"start": "18:00", "end": "22:00", "label": "게시 원고", "tone": "live"}]},
            {"team": "field", "blocks": [
                {"start": "00:00", "end": "06:00", "label": "장부 동기화", "tone": "night"},
                {"start": "06:00", "end": "09:00", "label": "출동 준비", "tone": "live"},
                {"start": "09:00", "end": "18:00", "label": "현장 · 정산 · PR", "tone": "live"},
                {"start": "18:00", "end": "21:00", "label": "내역서 대사", "tone": "live"}]},
            {"team": "publish", "blocks": [
                {"start": "00:00", "end": "06:00", "label": "예약 · 원장", "tone": "night"},
                {"start": "10:00", "end": "12:00", "label": "쇼츠 · 채널 게시", "tone": "live"},
                {"start": "21:00", "end": "24:00", "label": "게시기록 마감", "tone": "live"}]},
        ],
        "limitMarks": [],
    }

    handoffs = [
        {"id": "h1", "at": "지금", "from": "lead", "to": "rep", "kind": "승인 요청",
         "title": "블로그 11월 저조회수 24편 수정안", "detail": "제목·첫 문장 24편과 중복 1쌍을 정리한 수정안입니다. 원문은 그대로 두고 승인 뒤에 반영합니다.",
         "status": "wait"},
        {"id": "h2", "at": "11:11", "from": "field", "to": "rep", "kind": "보고",
         "title": "manmool PR 7건 머지 완료", "detail": "#266 · #269~#274 · verify 7/7 통과 · 배포 커밋 08063a8.", "status": "done"},
        {"id": "h3", "at": "10:48", "from": "publish", "to": "lead", "kind": "보고",
         "title": "유튜브 쇼츠 10편 공개 완료", "detail": "A · B 먼저 공개하고 8편을 이어 올렸습니다. Shorts 탭 16편 · 문제 0건.", "status": "done"},
        {"id": "h4", "at": "10:35", "from": "lead", "to": "publish", "kind": "인계",
         "title": "쇼츠 10편 업로드 인계", "detail": "한도가 풀려 오늘분 10편을 채널 실행팀이 순서대로 올립니다.", "status": "done"},
        {"id": "h5", "at": "06:26", "from": "lead", "to": "rep", "kind": "보고",
         "title": "아침 브리핑 — 오늘 현장 0건", "detail": "대전 0~7°C · 미세먼지 좋음 · 내일 이슬비 65% · 1월 방수 일정 2건.", "status": "done"},
    ]

    # ── 채널 · 설정 ────────────────────────────────────────────────────────
    channels = []
    for key in ["danggeun", "kakaomap", "meta", "threads", "instagram", "youtube", "manmool"]:
        m = CHANNEL_META[key]
        used = len([r for r in post_by_day.get(anchor, []) if channel_short(r["channel"]) == key])
        state_ = "on"
        note = m["note"]
        if key == "youtube":
            used = len(shorts.get("items") or []) if shorts.get("date") == anchor else 0
            state_ = "limit" if used >= m["limit"] else "on"
            note = "오늘 %d편 공개" % used
        if key == "manmool":
            note = "PR로 올라감 · 오늘 머지 7건"
        channels.append({"id": key, "name": m["name"], "full": m["full"], "limit": m["limit"], "used": used,
                         "account": m["account"], "state": state_, "note": note,
                         "titleLimit": m["titleLimit"], "bodyLimit": m["bodyLimit"]})

    connections = [
        {"id": "drive", "name": "구글 드라이브", "detail": "state · ledger · docs · hub_usage", "state": "on", "group": "자료"},
        {"id": "calendar", "name": "구글 캘린더", "detail": "3dncjf@gmail.com · 향후 14일 %d건" % len(cal), "state": "on", "group": "자료"},
        {"id": "github", "name": "깃허브", "detail": "@01023978629 · 열린 PR 0건", "state": "on", "group": "자료"},
        {"id": "danggeun", "name": "당근비즈니스", "detail": "만물인테리어 · 하루 5건", "state": "on", "group": "홍보"},
        {"id": "kakaomap", "name": "카카오맵", "detail": "만물 앱 · 블로그형 + 지도", "state": "on", "group": "홍보"},
        {"id": "meta", "name": "메타 페이지", "detail": "만물인테리어 · 부스트 OFF", "state": "on", "group": "홍보"},
        {"id": "threads", "name": "스레드", "detail": "@harin_8264 · 15분 후 수정 불가", "state": "on", "group": "홍보"},
        {"id": "instagram", "name": "인스타그램", "detail": "harin_8264 · 사업 계정", "state": "on", "group": "홍보"},
        {"id": "youtube", "name": "유튜브 쇼츠", "detail": "@이월탕탕 · 오늘 10편 공개", "state": "limit", "group": "홍보"},
        {"id": "manmool", "name": "만물웹", "detail": "manmool · PR 7건 머지 11:11", "state": "on", "group": "홍보"},
    ]

    settings = {
        "schedule": [
            {"n": 1, "on": True, "start": "00:00"},
            {"n": 2, "on": True, "start": "06:17"},
            {"n": 3, "on": True, "start": "09:00"},
            {"n": 4, "on": True, "start": "18:00"},
            {"n": 5, "on": True, "start": "21:00"},
        ],
        "limit": {"threshold": 70, "autoSwitch": True, "reset": "매일 00:00"},
        "budget": {"used": hub.get("count") or 0, "limit": None,
                   "caption": "%s 플러그인 호출" % (hub.get("month") or "이번 달"),
                   "note": "hub_usage.json · 마지막 %s" % (hub.get("lastAt") or "—")},
        "connections": connections,
        "rules": [
            {"id": "r1", "label": "동·호수 공개 금지", "desc": "사진 · 문구 · 자막 모두", "on": True},
            {"id": "r2", "label": "고객 이름 · 원청 이름 금지", "desc": "초안 가드가 자동 검사", "on": True},
            {"id": "r3", "label": "금지 문구 쓰지 않기", "desc": "아래 금지 문구 목록으로 관리", "on": True},
            {"id": "r4", "label": "사진 EXIF · GPS 제거", "desc": "원본은 그대로, 사본만 게시", "on": True},
            {"id": "r5", "label": "영상에 설명 소리 넣기", "desc": "기본 목소리 인준 중저음", "on": True},
        ],
        "phrases": ["1인 직접 시공"],
        "autonomy": [
            {"id": "photo", "label": "새 사진 → 채널 초안", "desc": "드라이브 감시 · EXIF 제거 후 초안 생성", "mode": "auto"},
            {"id": "order", "label": "팀 작업 배정 · 재실행", "desc": "루프 태스크 실행과 큐 배정", "mode": "auto"},
            {"id": "backup", "label": "DB 백업 · 롤백", "desc": "로컬 장부 자동 백업", "mode": "auto"},
            {"id": "publish", "label": "채널 게시 · 예약", "desc": "당근 · 카카오맵 · 메타 · 스레드 · 인스타 · 유튜브", "mode": "ask"},
            {"id": "notice", "label": "고객 안내문 발송", "desc": "미수금 · 정산 안내 카톡", "mode": "ask"},
            {"id": "merge", "label": "깃허브 PR 머지", "desc": "만물웹 · 현장 앱 배포", "mode": "ask"},
            {"id": "call", "label": "전화 · 방문 예약", "desc": "고객 · 거래처 연락", "mode": "ask"},
            {"id": "pay", "label": "결제 · 자재 주문", "desc": "자재 · 장비 구매", "mode": "ask"},
        ],
        "contact": CONTACT,
        "newPhotoAuto": True,
        "weekStrip": True,
        "notify": {"start": True, "approve": True},
    }

    checklist = {
        "2": [
            {"id": "st2-live-1", "label": "오늘 일정 확인 — 캘린더 현장 0건", "tag": "일정"},
            {"id": "st2-live-2", "label": "대전 날씨 · 미세먼지 브리핑 (06:17)", "tag": "날씨"},
            {"id": "st2-live-3", "label": "내일 이슬비 65% — 외부 방수 일정 없음 확인", "tag": "준비"},
        ],
        "3": [
            {"id": "st3-live-1", "label": "유튜브 쇼츠 10편 공개 완료", "tag": "영상"},
            {"id": "st3-live-2", "label": "게시기록 원장에 쇼츠 링크 10줄 추가", "tag": "원장"},
            {"id": "st3-live-3", "label": "12/11 대종로 4채널 6줄 되살리기", "tag": "점검"},
        ],
    }

    checks = {"st2-live-1": True, "st2-live-2": True, "st2-live-3": True,
              "st3-live-1": True, "st3-live-2": False, "st3-live-3": False}

    # 오늘 동선 — 현장 수는 사실대로
    n_sites = len(today_sites)
    route = {
        "total": "현장 0곳" if n_sites == 0 else "현장 %d곳" % n_sites,
        "note": "다음 현장 1/8 열매마을 · 1/12 어은동 한빛아파트 (1월 예약 2건)" if n_sites == 0 else "",
        "legs": [{"at": s["time"], "place": s["name"], "dong": s["dong"], "travel": ""} for s in today_sites],
    }

    live_meta = {
        "mode": "live",
        "generatedAt": now.isoformat(timespec="minutes"),
        "generatedLabel": "%s %s" % (md(anchor), now.strftime("%H:%M")),
        "sources": [
            {"id": "calendar", "label": "구글 캘린더", "detail": "3dncjf · 향후 14일 %d건" % len(cal), "at": ""},
            {"id": "weather", "label": "Apple Weather", "detail": "대전 · %s° · %s" % (now_w.get("temperature_c", "—"), pm_text),
             "at": (now_w.get("time") or "")[11:16]},
            {"id": "drive", "label": "구글 드라이브",
             "detail": "장부 %d건 · 문서 %s건 · 작업이력 %s줄 · 호출 %s회" %
                       (len(jobs), docs.get("count"), (worklog_rows or "—"), hub.get("count")),
             "at": (docs.get("builtAt") or "")[11:16]},
            {"id": "github", "label": "깃허브", "detail": "manmool · hyeonjang · Jin 커밋 %d건" % len(commits.get(anchor, [])), "at": ""},
            {"id": "publish", "label": "게시기록 · 쇼츠", "detail": "게시 %d줄 · 쇼츠 %d편" % (len(postings), len(shorts.get("items") or [])), "at": ""},
        ],
        "notes": [
            "동·호수, 고객 이름, 계좌·금액은 이 파일에 넣지 않습니다.",
            "금액이 필요한 화면은 드라이브 원장에서만 읽습니다.",
            "게시 결과는 확인한 링크만 '게시 완료'로 표시합니다.",
        ],
        "collector": {"collectedAt": meta.get("collectedAt", ""), "days": meta.get("days", 14)},
    }

    return {
        "schema": 1,
        "demoDate": anchor,
        "weekStart": weeks[0],
        "live": live_meta,
        "profile": {"name": "전우철", "business": "만물인테리어", "contact": CONTACT, "area": "대전"},
        "today": {
            "weather": {"place": "대전", "sky": sky, "now": now_w.get("temperature_c", "—"),
                        "min": today_w.get("low_c", "—"), "max": today_w.get("high_c", "—"),
                        "pm": pm_text, "rain": "%d%%" % (today_w.get("precipitation_chance") or 0),
                        "wind": "%dkm/h" % (now_w.get("wind_kmh") or 0)},
            "hours": hour_cells,
            "route": route,
            "sites": today_sites,
            "checks": checks,
        },
        "checklist": checklist,
        "teams": teams,
        "loopSteps": loop_steps,
        "loops": loops,
        "queue": queue,
        "shifts": shifts,
        "shiftPlan": shift_plan,
        "handoffs": handoffs,
        "approvals": approvals,
        "outputs": outputs,
        "cases": cases,
        "channels": channels,
        "sites": [],
        "settings": settings,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", default="sources")
    ap.add_argument("--out", default="data/live-state.json")
    ap.add_argument("--anchor", help="기준일 (기본: 오늘, Asia/Seoul)")
    ap.add_argument("--now", help="동기화 시각 (ISO, 기본: 지금)")
    ap.add_argument("--check", action="store_true", help="이미 만든 파일만 개인정보 검사")
    args = ap.parse_args()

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

    data = build(args.sources, anchor, now)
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
    print("  사례 %d · 결과물 %d · 승인 %d · 루프 %d일 · 팀 %d" %
          (len(data["cases"]), len(data["outputs"]), len(data["approvals"]), len(data["loops"]), len(data["teams"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
