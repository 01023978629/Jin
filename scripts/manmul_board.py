"""만물 현황판. 로컬 원본은 읽기만 하고 허용한 집계 값만 반환한다."""
import json
import os
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median

import follow_up
import kakaobot_status
import manmul_paths
import site_line

KST = timezone(timedelta(hours=9))
CHANNELS = ("만물웹", "블로그", "네이버지도", "네이버클립", "당근", "메타", "카카오맵", "스레드")
GUIDE = {
    "카톡 숨김·잠김": "PC 카카오톡을 열고 잠금을 해제한 뒤 대화 목록이 보이는지 확인하세요.",
    "카톡 꺼짐": "PC 카카오톡을 실행하고 로그인 상태를 확인하세요.",
    "검색에 다른 방": "같은 이름의 대화방을 확인하세요. 대상 확인 전에는 발송을 보류하세요.",
    "복사 실패": "복사 작업과 충돌하는 앱을 닫고 카카오톡 창을 다시 열어 주세요.",
    "방 이름": "카톡봇 등록 이름과 실제 대화방 이름을 대조하세요.",
}


def bot_health(s):
    guide = GUIDE.get(s.get("reason"), "카카오톡 창과 봇 실행 상태를 확인하세요.")
    if not s["found"]:
        guide = "카톡봇 설치 위치와 JIN_KAKAOBOT_DIR 설정을 확인하세요."
    elif s["state"] == "off":
        guide = "PC에서 카톡봇 실행 상태를 확인하고 상태 파일이 갱신되는지 확인하세요."
    elif s["paused"]:
        guide = "일시 정지 중입니다. 정지 사유와 해제 예정 시각을 확인하세요."
    elif s["state"] == "on" and not s["roomsErr"] and not s["heldNotices"]:
        guide = ""
    elif s["heldNotices"] and not s["roomsErr"]:
        guide = "발송이 보류됐습니다. 카카오톡 연결과 기존 발송 기록을 먼저 확인하세요."
    return dict(label=s["label"], errors=s["roomsErr"], total=s["rooms"], held=s["heldNotices"],
                reason=s["reason"] if s["reason"] in GUIDE else "", guide=guide)


def rows(doc, key):
    values = doc[key]
    if not isinstance(values, list) or not all(isinstance(v, dict) for v in values):
        raise ValueError(key)
    return values


def day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def field(doc, today):
    jobs = doc["jobs"]
    if not isinstance(jobs, dict):
        raise ValueError("jobs")
    counts = Counter()
    for job in rows({"jobs": list(jobs.values())}, "jobs"):
        when = day(job.get("date"))
        status = job.get("status")
        if status == "취소" or not when:
            continue
        if when == today:
            counts["today"] += 1
            counts["done"] += int(status == "완료")
        if today - timedelta(days=6) <= when <= today and status == "완료":
            counts["week"] += 1
            counts["photos"] += int(bool(job.get("photos")))
    return {key: counts[key] for key in ("today", "done", "week", "photos")}


def projects(doc, today):
    appointments = rows(doc, "schedule")
    dates = Counter(day(a.get("date")) for a in appointments)
    leads = set()
    available = False
    for i, p in enumerate(rows(doc, "projects")):
        available |= "inquiryAt" in p or "sourceReceiptNo" in p
        receipt = str(p.get("sourceReceiptNo") or "").strip()
        when = day(p.get("inquiryAt"))
        match = re.fullmatch(r"LD-(\d{4})(\d{2})(\d{2})-\d+", receipt)
        if not when and match:
            when = day("-".join(match.groups()))
        if when and today.replace(day=1) <= when <= today:
            leads.add(receipt or i)
    return dict(schedule=[dates[today + timedelta(days=i)] for i in range(7)],
                leads=len(leads) if available else None)


def contracts(doc, today, local):
    result = dict(proposed=0, confirmed=0, unknown=0, outstanding=0, overdue=0)
    amount = 0
    for c in rows(doc, "contracts"):
        status = c.get("status")
        if status not in ("confirmed", "proposed") or c.get("ours") is False:
            continue
        result[status] += 1
        if status != "confirmed":
            continue
        total, paid = c.get("amount"), c.get("paid")
        if not all(type(v) is int and v >= 0 for v in (total, paid)):
            result["unknown"] += 1
        elif total > paid:
            result["outstanding"] += 1
            amount += total - paid
            due = day(c.get("balanceDue"))
            result["overdue"] += int(bool(due and due < today))
    if local:
        result["balance"] = amount
    return result


def work_type(title):
    # 허용된 공정 이름만 보여 주고 원문은 보관하지 않는다.
    terms = ("욕실", "주방", "리모델링", "인테리어", "누수", "배관", "방수", "미장",
             "우수관", "실리콘", "도배", "타일", "난방", "보일러", "배수", "도장")
    return " · ".join([term for term in terms if term in title][:2]) or "기타"


def manuscripts(folder, today):
    # 등록 기준은 폴더 앞의 현장 날짜. 원고 파일의 내용은 열지 않는다.
    counts = dict(folders=0, drafts=0, blog=0, noText=0)
    for case in folder.iterdir():
        stamp = day(case.name)
        if not stamp or not today - timedelta(days=29) <= stamp <= today:
            continue
        if case.is_symlink() or not case.is_dir():
            continue
        files = [p.name for p in case.glob("*.md") if p.is_file()]
        counts["folders"] += 1
        counts["drafts"] += int(any(n.startswith("코덱스초안_") for n in files))
        counts["blog"] += int(any(n.startswith("홍보_") and "_네이버블로그_" in n for n in files))
        counts["noText"] += int(not files)
    return counts


def publicity(text, today, local):
    # 행 번호는 원장 대조용. 고객·현장 이름과 URL은 응답에 싣지 않는다.
    groups = {}
    totals = Counter()
    headers = False
    for number, line in enumerate(text.splitlines(), 1):
        cells = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(cells) != 5:
            continue
        stamp, title, channel, link, note = cells
        if cells[:3] == ["날짜", "현장·공정", "채널"]:
            headers = True
            continue
        when = day(stamp)
        if not title or not when or not today - timedelta(days=29) <= when <= today or channel not in CHANNELS:
            continue
        item = groups.setdefault(title, dict(line=number, kind=work_type(title), date=when.isoformat(),
                                             links=set(), channels=set()))
        if when.isoformat() >= item["date"]:
            item["date"] = when.isoformat()
            item["line"] = number
        item["channels"].add(channel)
        if re.search(r"https?://[^\s)]+", link) and not re.search("예약|실패|삭제|보류|미게시", note):
            item["links"].add(channel)
    if not headers:
        raise ValueError("journal")
    details = []
    for item in sorted(groups.values(), key=lambda g: g["date"], reverse=True):
        totals.update(item["links"])
        record = dict(number=len(details) + 1, kind=item["kind"], date=item["date"], linked=sorted(item["links"]),
                      check=sorted(item["channels"] - item["links"]))
        if local:
            record["line"] = item["line"]
        details.append(record)
    return dict(count=len(details), items=details, channels={ch: totals[ch] for ch in CHANNELS})


def performance(doc, names):
    stats = defaultdict(Counter)
    times = defaultdict(list)
    for room in rows(doc, "rooms"):
        for step in rows(room, "steps"):
            agent = step.get("agent")
            if agent not in names:
                continue
            stat = stats[agent]
            stat["total"] += 1
            if step.get("status") != "done":
                if room.get("status") == "running":
                    stat["open"] += 1
                continue
            stat["done"] += 1
            try:
                duration = (datetime.fromisoformat(step["doneAt"]) -
                            datetime.fromisoformat(step["startedAt"])).total_seconds()
                if duration >= 0:
                    times[agent].append(duration)
            except (ValueError, TypeError, KeyError):
                pass
    return [dict(name=names[a], done=s["done"], open=s["open"], total=s["total"],
                 minutes=round(median(times[a]) / 60, 1) if times[a] else None)
            for a, s in sorted(stats.items())]


def snapshot(data, names, local=False, *, now=None, bot=None, journal=None, health=None):
    now = now or datetime.now(KST)
    today = now.date()
    root = bot if bot is not None else kakaobot_status.find_bot_dir()
    base = root / "data" if root else None
    folder = manmul_paths.folder(data, root)
    journal = journal or Path(os.environ.get("JIN_PROMO_JOURNAL") or
                              folder / "사례 작성" / "홍보_게시기록.md")
    result = dict(ok=True, local=local, at=now.isoformat(timespec="seconds"), sources={})
    try:
        result["bot"] = bot_health(health if health is not None else kakaobot_status.summarize())
    except (OSError, ValueError, TypeError, KeyError):
        result["bot"] = None

    def add(key, path, extract, raw=False):
        try:
            if path is None:
                raise FileNotFoundError
            stat = path.stat()
            if stat.st_size > 32 * 1024 * 1024:
                raise ValueError("size")
            text = path.read_text(encoding="utf-8-sig")
            doc = text if raw else json.loads(text)
            values = extract(doc)
            updated = datetime.fromtimestamp(stat.st_mtime, KST)
            if isinstance(doc, dict):
                stamp = doc.get("savedAt") or doc.get("builtAt") or doc.get("updatedAt")
                if isinstance(stamp, str) and day(stamp):
                    updated = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                    updated = updated.astimezone(KST) if updated.tzinfo else updated.replace(tzinfo=KST)
            result["sources"][key] = dict(value=values, at=updated.isoformat(timespec="minutes"),
                                          stale=now - updated > timedelta(hours=48))
        except FileNotFoundError:
            result["sources"][key] = dict(error="자료 없음")
        except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
            result["sources"][key] = dict(error="자료 확인 필요")

    cfg_file = os.environ.get("JIN_COMPANY_CONFIG") if bot is None else None
    if cfg_file:
        cfg = manmul_paths.read_settings(Path(cfg_file))
        # Only read historical records. Keep the bot's message and approval queues separate.
        histories = {}
        def previous(name):
            for old in (Path(cfg["previous"]), Path(cfg_file).parent / "manmul"):
                try:
                    record = json.loads((old / name).read_text("utf-8-sig"))
                    if isinstance(record,dict):
                        histories[name] = old / name
                        return record
                except (ValueError,OSError):
                    continue
            return {}
        def ledger(d):
            history = previous("ledger.json").get("jobs", {})
            return field(dict(jobs={**history, **d["jobs"]}),today)
        def agreements(d):
            return contracts(d if d.get("contracts") else previous("contracts.json") or d,today,local)
        add("field",base / "ledger.json" if base else None,ledger)
        add("contracts",base / "contracts.json" if base else None,agreements)
        if "contracts.json" in histories:
            add("contracts",histories["contracts.json"],lambda d: contracts(d,today,local))
        if "ledger.json" in histories:
            stamp = datetime.fromtimestamp(histories["ledger.json"].stat().st_mtime,KST)
            if stamp.isoformat(timespec="minutes") > result["sources"]["field"].get("at",""):
                result["sources"]["field"].update(at=stamp.isoformat(timespec="minutes"),stale=now-stamp>timedelta(hours=48))
        best = None
        for source, file in (("회사 폴더",folder / "_현장.json"),("Google Drive",Path(cfg["drive"]))):
            add("projects",file,lambda d: dict(projects(d,today),total=len(rows(d,"projects")),origin=source,
                                              sites=site_line.site_lines(d,today,local),
                           care=follow_up.follow_ups(d,today,local)))
            item = result["sources"]["projects"]
            if item.get("value",{}).get("total") and (not best or item["at"] >= best["at"]):
                best = item
        if best:
            result["sources"]["projects"] = best
    else:
        add("field", base and base / "ledger.json", lambda d: field(d, today))
        export = os.environ.get("JIN_FIELD_SNAPSHOT") if bot is None else None
        add("projects", Path(export) if export else base and base / "app_sites.json",
            lambda d: dict(projects(d,today),sites=site_line.site_lines(d,today,local),
                           care=follow_up.follow_ups(d,today,local)))
        add("contracts", base and base / "contracts.json", lambda d: contracts(d,today,local))
    add("quotes", base and base / "docs.json",
        lambda d: sum(row.get("kind") == "estimate" for row in rows(d, "docs")))
    add("promo", journal, lambda text: publicity(text, today, local), True)
    if "value" in result["sources"]["promo"]:
        try:
            result["manuscripts"] = manuscripts(journal.parent, today)
        except OSError:
            result["manuscripts"] = None
    add("agents", data / "rooms.json", lambda d: performance(d, names))
    return result
