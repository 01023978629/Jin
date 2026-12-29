"""현장웹 자료(_현장.json)에서 공사마다 문의부터 수금까지 한 줄을 만듭니다. 읽기만 합니다.

공정이 됐는지는 현장웹의 hjPhaseProgress 와 같은 규칙으로 봅니다. 견적이 여러 장이라 전체 금액을
하나로 말할 수 없으면 셈하지 않고 모른다고 합니다.
"""
import math
import re
from collections import defaultdict
from datetime import timedelta

from chain import chain

GOING = re.compile(r"시작|진행|진행중|\d{1,2}%")
PLAN_TAIL = re.compile(r"\s*\(\d+일차 시작\)\s*$")
NOT_WORK = re.compile(r"^💰|AS 방문|상담|실측")
SHOW = 8
QUIET_DAYS = 60  # 이만큼 소식이 없는 상담은 줄로 보이지 않고 수만 셉니다


def text(value) -> str:
    return str(value or "").strip()


def won(value) -> int:
    """현장웹의 num() 처럼 '1,200,000원' 도 읽습니다."""
    try:
        return int(math.floor(float(re.sub(r"[^\d.-]", "", str(value or 0)) or 0) + .5))
    except (ValueError, OverflowError):
        return 0


def quote_total(quote) -> int:
    stmt = quote.get("stmt")
    if isinstance(stmt, dict) and won(stmt.get("total")) > 0:
        return won(stmt["total"])
    items = [i for i in quote.get("items") or [] if isinstance(i, dict)]
    try:
        supply = sum(float(i.get("qty") or 0) * float(i.get("price") or 0) for i in items)
    except (TypeError, ValueError):
        return 0
    return won(won(supply) * (1.1 if quote.get("vatIncluded") else 1))


def finished(row) -> bool:
    report = row.get("report") if isinstance(row.get("report"), dict) else {}
    progress = text(report.get("progress"))
    return progress == "완료" or bool(text(report.get("done")) and not GOING.fullmatch(progress))


def phases(site, plans, shots):
    """(끝난 공정 수, 전체 공정 수). 날짜가 지났다고 끝난 것으로 치지 않습니다."""
    titles = [(PLAN_TAIL.sub("", text(row.get("title"))), row) for row in plans if row.get("date")]
    names = [text(p if isinstance(p, str) else p.get("title") or p.get("name"))
             for p in site.get("phases") or [] if isinstance(p, (str, dict))]
    if not any(names):
        names = [title for title, _ in titles if not NOT_WORK.search(title)]
    names = [name for name in dict.fromkeys(names) if name]
    ended = {name for title, row in titles if finished(row)
             for name in names if title == name or title.startswith(name + " ")}
    last = max((i for i, name in enumerate(names) if name in shots), default=-1)
    ended |= {name for name in names[:max(last, 0)] if name in shots}
    return len(ended), len(names)


def one_site(site, quotes, files, plans, calls):
    stage = site.get("stage") if type(site.get("stage")) is int else 0
    over = stage >= 3 or bool(site.get("doneAt"))
    done, of = phases(site, plans, {text(f.get("phase")) for f in files if f.get("kind") == "photo"})
    papers = [(bool(q.get("stmt")), quote_total(q)) for q in quotes if not q.get("exSum")]
    for f in files:
        est = f.get("est") if isinstance(f.get("est"), dict) else {}
        if f.get("kind") == "estimate" and not f.get("exSum") and not est.get("purchase"):
            papers.append((False, won(est.get("amount"))))
    bills = [amount for is_stmt, amount in papers if is_stmt]
    estimates = [amount for is_stmt, amount in papers if not is_stmt]
    # 내역서끼리는 서로 다른 일이라 더하고, 견적은 사본일 수 있어 한 장일 때만 믿습니다
    total = sum(bills) if bills and not estimates and all(bills) else 0
    if not bills and len(estimates) == 1:
        total = estimates[0]
    got = won(site.get("received"))
    steps = {"문의": (1, 1), "수금": (got, total or None)}
    # 작은 일은 내역서 한 장으로 청구합니다. 둘 다 없을 때만 청구할 서류가 비었다고 봅니다
    steps["견적"] = (1, 1) if estimates else (0, 1) if not bills and not over and not got else False
    steps["내역서"] = (1, 1) if bills else (0, 1) if not estimates and (over or got or done) else False
    if over:
        steps["공정"] = (of or 1, of or 1)
    elif stage == 2 or done:
        steps["공정"] = (done, of) if of else (1, None)
    else:
        steps["공정"] = (0, of or 1)
    steps["AS"] = (sum(c.get("status") != "open" for c in calls), len(calls)) if calls else False
    line = chain(steps)
    gap = ""
    if steps["내역서"] == (0, 1) and got:
        gap = "돈은 받았는데 내역서가 없어요"
    elif steps["내역서"] == (0, 1) and over:
        gap = "공사는 끝났는데 내역서가 없어요"
    elif calls and any(c.get("status") == "open" for c in calls):
        gap = "고쳐 드릴 곳이 남아 있어요"
    elif line["missing"]:
        gap = f"빠진 곳: {', '.join(line['missing'])}"
    return line, gap, got, total


def site_lines(doc, today, local):
    """대표 PC 에서만 현장 이름과 금액을 싣고, 밖에서는 수만 셉니다."""
    groups = {}
    for key in ("quotes", "files", "schedule", "asLog"):
        groups[key] = defaultdict(list)
        for row in doc.get(key) or []:
            if isinstance(row, dict):
                groups[key][text(row.get("project"))].append(row)
    sites, quiet, unsure = [], 0, 0
    old = (today - timedelta(days=QUIET_DAYS)).isoformat()
    projects = doc.get("projects") if isinstance(doc.get("projects"), list) else []
    for site in projects:
        if not isinstance(site, dict):
            continue
        name = text(site.get("name"))
        if not name or site.get("archived"):
            continue
        quotes, files, plans, calls = (groups[key][name] for key in ("quotes", "files", "schedule", "asLog"))
        line, gap, got, total = one_site(site, quotes, files, plans, calls)
        left = [s for s in line["steps"] if not s["whole"]]
        if not left:
            continue
        days = [text(row.get("date"))[:10] for row in plans + calls + quotes]
        days += [text(f.get("when"))[:10] for f in files] + [text(site.get(k))[:10] for k in ("inquiryAt", "doneAt")]
        last = max((d for d in days if re.fullmatch(r"\d{4}-\d\d-\d\d", d) and d <= today.isoformat()), default="")
        begun = [s["step"] for s in line["steps"] if s["begun"]]
        if not gap and [s["step"] for s in left] == ["수금"] and not total and "공정" in begun:
            unsure += 1  # 끝난 공사인데 받을 돈이 얼마인지 자료로는 모름
        elif not gap and "공정" not in begun and last < old:
            quiet += 1
        else:
            sites.append(dict(name=name, line=line["line"].split(" · 빠진 곳")[0], gap=gap, last=last, got=got, total=total or None,
                              steps=[{"name": s["step"], "done": s["done"], "of": s["of"]} for s in line["steps"]]))
    sites.sort(key=lambda s: s["last"], reverse=True)
    sites.sort(key=lambda s: not s["gap"])
    counts = dict(open=len(sites), gaps=sum(bool(s["gap"]) for s in sites), quiet=quiet, unsure=unsure)
    return dict(counts, items=sites[:SHOW]) if local else counts
