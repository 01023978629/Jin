#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""홍보 원장(홍보_게시기록.md) 주간 요약과 미게시 누락 점검 도우미 — 읽기 전용.

`만물\\사례 작성\\홍보_게시기록.md` 의 5칸 표
    | 날짜 | 현장·공정 | 채널 | 링크 | 비고 |
를 읽어, 고른 주간(월~일)에
  · 채널별로 게시 · 예정/보류 · 확인 필요 줄이 몇 개인지 요약하고
  · 현장·공정별로 어느 채널이 게시됐고 어디가 확인 필요인지 모아 보여 주고
  · 표가 깨진 줄 · 채널 이름을 못 알아본 줄 · 링크도 근거 비고도 없는 줄 · 같은 줄 중복을 짚는다.

manmul_board.publicity(현황판)와 mm-kakaobot bloglog 가 쓰는 표 규칙을 따른다.
파일을 고치거나 밖으로 내보내지 않는다. 결과는 이 PC 터미널에만 찍는다.

    python scripts/promo_ledger.py                     # 이번 주(오늘이 든 월~일)
    python scripts/promo_ledger.py --week 2026-W52    # ISO 주
    python scripts/promo_ledger.py --from 2026-12-15 --to 2026-12-21
    python scripts/promo_ledger.py --json             # 수집기 · 예약 점검이 읽는 JSON
    python scripts/promo_ledger.py --strict           # 확인할 줄이 있으면 종료코드 1

원장 위치: --file → 환경변수 JIN_PROMO_JOURNAL → 만물 폴더(현황판과 같은 설정)/사례 작성/홍보_게시기록.md
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manmul_paths  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "data"
KST = timezone(timedelta(hours=9))

# 원장에 적히는 채널 이름(정규 이름). mm-kakaobot '올렸어'가 적는 인스타·GPT도 포함한다.
CHANNELS = ("만물웹", "블로그", "네이버클립", "네이버지도", "당근", "메타", "인스타", "GPT",
            "카카오맵", "스레드", "유튜브")
LINK_RE = re.compile(r"https?://[^\s|<>\"']+", re.I)
# 링크가 없어도 '올렸다'는 근거가 되는 비고(카톡봇이 남기는 문구).
PROOF_RE = re.compile(r"올렸어|자동\s*기록|검색으로\s*확인")
# 예약 · 실패 · 삭제처럼 아직(또는 끝내) 게시되지 않은 줄.
PENDING_RE = re.compile(r"예약|실패|삭제|보류|미게시|취소|예정")
SEPARATOR_RE = re.compile(r"^:?-{2,}:?$")
DATE_RE = re.compile(r"^(\d{4})[-./](\d{1,2})[-./](\d{1,2})$")
TITLE_KEY_RE = re.compile(r"[\s()\[\]·,._\-/~]+")


def nfc(s) -> str:
    return unicodedata.normalize("NFC", str(s or ""))


def parse_date(text) -> date | None:
    m = DATE_RE.match(nfc(text).strip())
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def canonical_channel(raw) -> str:
    """'네이버 블로그' → '블로그', '쓰레드' → '스레드', '카카오지도' → '카카오맵'. 못 알아보면 ''."""
    s = re.sub(r"\s+", "", nfc(raw)).lower()
    if not s:
        return ""
    if "클립" in s:
        return "네이버클립"
    if "블로그" in s:
        return "블로그"
    if "카카오" in s:
        return "카카오맵"
    if "당근" in s:
        return "당근"
    if "스레드" in s or "쓰레드" in s or "thread" in s:
        return "스레드"
    if "인스타" in s or "insta" in s:
        return "인스타"
    if "gpt" in s or "지피티" in s:
        return "GPT"
    if "메타" in s or "meta" in s or "페이스북" in s or "facebook" in s:
        return "메타"
    if "유튜브" in s or "youtube" in s or "쇼츠" in s:
        return "유튜브"
    if "만물" in s or "홈페이지" in s or "홈피" in s or "사이트" in s or s == "웹":
        return "만물웹"
    if "네이버" in s or "플레이스" in s or "지도" in s:
        return "네이버지도"
    return ""


def row_status(link, note) -> str:
    """posted(게시) · pending(예정/보류) · check(게시 여부 확인 필요)."""
    n = nfc(note)
    if PENDING_RE.search(n):
        return "pending"
    if LINK_RE.search(nfc(link)) or PROOF_RE.search(n):
        return "posted"
    return "check"


def title_key(title) -> str:
    return TITLE_KEY_RE.sub("", nfc(title).lower())


def parse_ledger(text):
    """표를 읽어 rows(줄별 기록) · issues(확인할 줄) · header(머리말을 봤나)를 돌려준다."""
    rows, issues, header = [], [], False
    clean = nfc(text).replace("\r\n", "\n").replace("\r", "\n")
    for number, line in enumerate(clean.split("\n"), 1):
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if cells[:3] == ["날짜", "현장·공정", "채널"]:
            header = True
            continue
        if cells and all(not c or SEPARATOR_RE.match(c.replace(" ", "")) for c in cells):
            continue
        if len(cells) != 5:
            issues.append(dict(line=number, kind="칸 수", message=f"표 칸이 {len(cells)}개(5개여야 함)"))
            continue
        stamp, title, channel_raw, link, note = cells
        when = parse_date(stamp)
        if not when:
            issues.append(dict(line=number, kind="날짜", message=f"날짜를 읽지 못함: {stamp[:20]}"))
            continue
        channel = canonical_channel(channel_raw)
        status = row_status(link, note)
        rows.append(dict(line=number, date=when, title=title, channel_raw=channel_raw, channel=channel,
                         link=link, note=note, status=status))
        if not channel:
            issues.append(dict(line=number, kind="채널", date=when,
                               message=f"채널 이름을 알아보지 못함: {channel_raw[:20]}"))
        elif status == "check":
            issues.append(dict(line=number, kind="링크", date=when,
                               message=f"링크도 근거 비고도 없어 게시 여부 확인 필요: {title[:30]} · {channel}"))
    grouped = defaultdict(list)
    for row in rows:
        if row["channel"]:
            grouped[(row["date"], title_key(row["title"]), row["channel"])].append(row["line"])
    for (when, _key, channel), lines in grouped.items():
        if len(lines) > 1:
            issues.append(dict(line=lines[1], kind="중복", date=when,
                               message=f"같은 날짜·현장·채널 줄이 {len(lines)}개(줄 {', '.join(map(str, lines))}): {channel}"))
    issues.sort(key=lambda x: x["line"])
    return dict(header=header, rows=rows, issues=issues)


def parse_iso_week(text):
    """'2026-W52' · '2026W52' → (월요일, 일요일). 틀리면 None."""
    m = re.fullmatch(r"(\d{4})-?W(\d{1,2})", nfc(text or "").strip(), re.I)
    if not m:
        return None
    try:
        start = date.fromisocalendar(int(m[1]), int(m[2]), 1)
    except ValueError:
        return None
    return start, start + timedelta(days=6)


def week_bounds(day: date):
    start = day - timedelta(days=day.weekday())
    return start, start + timedelta(days=6)


def week_label(day: date) -> str:
    iso = day.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def build_report(text, start: date, end: date, *, limit: int = 20) -> dict:
    if start > end:
        raise ValueError("시작 날짜가 끝 날짜보다 늦습니다")
    parsed = parse_ledger(text)
    if not parsed["header"]:
        raise ValueError("홍보 원장 표 머리말(날짜 | 현장·공정 | 채널 | 링크 | 비고)을 찾지 못했습니다")
    window = [r for r in parsed["rows"] if start <= r["date"] <= end]
    counts = Counter(r["status"] for r in window)
    channels = {}
    for ch in CHANNELS:
        rows = [r for r in window if r["channel"] == ch]
        if rows:
            channels[ch] = {s: sum(1 for r in rows if r["status"] == s) for s in ("posted", "pending", "check")}
    sites = {}
    for r in window:
        key = title_key(r["title"])
        item = sites.setdefault(key, dict(title=r["title"], date=r["date"], last=0, lines=[], posted=set(),
                                          pending=set(), check=set()))
        if (r["date"], r["line"]) >= (item["date"], item["last"]):
            item["title"], item["date"], item["last"] = r["title"], r["date"], r["line"]
        item["lines"].append(r["line"])
        label = r["channel"] or (nfc(r["channel_raw"]).strip() or "채널?")
        item[r["status"]].add(label)
    site_list = []
    for item in sites.values():
        site_list.append(dict(title=item["title"], date=item["date"].isoformat(), lines=sorted(item["lines"]),
                              posted=sorted(item["posted"]), pending=sorted(item["pending"]), check=sorted(item["check"])))
    site_list.sort(key=lambda s: (s["date"], s["lines"][-1]), reverse=True)
    # 줄 번호로 날짜를 알 수 있는 확인 항목은 그 주에 든 것만, 알 수 없는 항목(칸 수 등)은 늘 보여 준다.
    issues = [i for i in parsed["issues"] if i.get("date") is None or start <= i["date"] <= end]
    public_issues = [dict(line=i["line"], kind=i["kind"], message=i["message"]) for i in issues]
    aligned = start.weekday() == 0 and (end - start).days == 6
    report = dict(ok=True, start=start.isoformat(), end=end.isoformat(),
                  week=week_label(start) if aligned else None,
                  total=len(window), posted=counts["posted"], pending=counts["pending"], check=counts["check"],
                  outside=len(parsed["rows"]) - len(window), channels=channels,
                  sites=site_list, issues=public_issues, issuesTotal=len(parsed["issues"]),
                  rows=[dict(line=r["line"], date=r["date"].isoformat(), title=r["title"],
                             channel=r["channel"] or nfc(r["channel_raw"]).strip(), status=r["status"]) for r in window])
    return report


def format_text(report: dict, limit: int = 20) -> str:
    span = f"{report['start']} ~ {report['end']}" + (f" · {report['week']}" if report.get("week") else "")
    lines = [f"📣 홍보 원장 주간 점검 — {span}",
             f"· 표 줄 {report['total']}개: 게시 {report['posted']} · 예정/보류 {report['pending']} · 확인 필요 {report['check']}"
             + (f" (기간 밖 {report['outside']}줄)" if report["outside"] else "")]
    if report["channels"]:
        parts = []
        for ch, c in report["channels"].items():
            detail = [f"게시 {c['posted']}"] if c["posted"] else []
            detail += [f"예정·보류 {c['pending']}"] if c["pending"] else []
            detail += [f"확인 {c['check']}"] if c["check"] else []
            parts.append(f"{ch} " + "/".join(detail))
        lines.append("· 채널: " + " · ".join(parts))
    if not report["sites"]:
        lines.append("· 이 기간에 기록된 줄이 없습니다.")
    else:
        lines.append(f"· 현장 {len(report['sites'])}곳")
        for site in report["sites"][:limit]:
            try:
                d = date.fromisoformat(site["date"])
                stamp = f"{d.month}/{d.day}"
            except ValueError:
                stamp = site["date"]
            bits = []
            if site["posted"]:
                bits.append("게시: " + ", ".join(site["posted"]))
            if site["pending"]:
                bits.append("예정·보류: " + ", ".join(site["pending"]))
            if site["check"]:
                bits.append("확인: " + ", ".join(site["check"]))
            lines.append(f"  - {stamp} {site['title'][:50]} — " + (" · ".join(bits) or "기록만 있음"))
        if len(report["sites"]) > limit:
            lines.append(f"  … 외 {len(report['sites']) - limit}곳")
    if report["issues"]:
        lines.append(f"확인할 줄 {len(report['issues'])}개")
        for issue in report["issues"][:limit]:
            lines.append(f"  - {issue['line']}줄 [{issue['kind']}] {issue['message']}")
        if len(report["issues"]) > limit:
            lines.append(f"  … 외 {len(report['issues']) - limit}개")
    else:
        lines.append("확인할 줄 없음")
    if report["issuesTotal"] > len(report["issues"]):
        lines.append(f"(전체 원장 기준 확인할 줄 {report['issuesTotal']}개 — 기간을 넓혀 보세요)")
    lines.append("읽기만 했습니다. 원장을 고치지는 않았습니다.")
    return "\n".join(lines)


def resolve_journal(cli_value=None) -> Path:
    if cli_value:
        return Path(cli_value).expanduser()
    env = os.environ.get("JIN_PROMO_JOURNAL", "").strip()
    if env:
        return Path(env).expanduser()
    # 회사 폴더로 옮긴 PC 에서도 현황판과 같은 원장을 봅니다.
    return manmul_paths.folder(DATA) / "사례 작성" / "홍보_게시기록.md"


def window_range(args, today: date):
    if args.week:
        bounds = parse_iso_week(args.week)
        if not bounds:
            raise ValueError(f"--week 형식이 올바르지 않습니다: {args.week} (예: 2026-W52)")
        return bounds
    if args.date_from or args.date_to:
        start = parse_date(args.date_from) if args.date_from else None
        end = parse_date(args.date_to) if args.date_to else None
        if args.date_from and not start:
            raise ValueError(f"--from 날짜를 읽지 못했습니다: {args.date_from}")
        if args.date_to and not end:
            raise ValueError(f"--to 날짜를 읽지 못했습니다: {args.date_to}")
        if start is None:
            start = end - timedelta(days=6)
        if end is None:
            end = start + timedelta(days=6)
        if start > end:
            raise ValueError("--from 이 --to 보다 늦습니다")
        return start, end
    return week_bounds(today)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="홍보 원장(홍보_게시기록.md) 주간 요약 · 미게시 누락 점검 (읽기 전용)")
    parser.add_argument("--file", default=None, help="홍보_게시기록.md 경로")
    parser.add_argument("--week", default=None, help="ISO 주 (예: 2026-W52)")
    parser.add_argument("--from", dest="date_from", default=None, help="시작 날짜 YYYY-MM-DD")
    parser.add_argument("--to", dest="date_to", default=None, help="끝 날짜 YYYY-MM-DD")
    parser.add_argument("--today", default=None, help="기준 날짜 YYYY-MM-DD (기본: 오늘 KST)")
    parser.add_argument("--json", action="store_true", help="JSON 으로 출력")
    parser.add_argument("--strict", action="store_true", help="확인할 줄이 있으면 종료코드 1")
    parser.add_argument("--limit", type=int, default=20, help="줄글에 보여 줄 현장·확인 항목 수")
    args = parser.parse_args(argv)

    today = datetime.now(KST).date()
    if args.today:
        today = parse_date(args.today)
        if not today:
            print(f"--today 날짜를 읽지 못했습니다: {args.today}", file=sys.stderr)
            return 2
    try:
        start, end = window_range(args, today)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    path = resolve_journal(args.file)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        print(f"홍보 원장을 찾지 못했습니다: {path}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"홍보 원장을 읽지 못했습니다: {path} ({e})", file=sys.stderr)
        return 2
    try:
        report = build_report(text, start, end)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print(format_text(report, limit=max(1, args.limit)))
    if args.strict and report["issues"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
