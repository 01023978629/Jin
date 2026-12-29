"""현장웹 자료에서 오늘 챙길 일을 고릅니다. 읽기만 하고, 고객에게는 아무것도 보내지 않습니다.

현장웹에서 수주나 종결로 바꾸거나 입금을 적으면 다음에 읽을 때 저절로 빠집니다.
"""
from collections import Counter, defaultdict
from datetime import date

from care import due
from site_line import SHOW, one_site, quote_total, text

GIVE_UP = 30  # 견적은 현장웹의 팔로업처럼 서른 날까지만 챙깁니다
AS_WINDOW = 7  # 고친 뒤 이레와 서른 날이 되면 한 주 동안 보입니다
DO = {
    ("답 없는 견적", "첫"): "안부를 여쭤 보세요",
    ("답 없는 견적", "마지막"): "더 챙길지 접을지 정해 주세요",
    ("안 들어온 돈", "첫"): "입금을 확인해 보세요",
    ("안 들어온 돈", "마지막"): "다시 말씀드릴 때예요",
    ("고친 AS", "첫"): "고친 곳이 괜찮은지 여쭤 보세요",
    ("고친 AS", "마지막"): "한 달이 됐어요. 한 번 더 여쭤 보세요",
}


def on(value) -> date | None:
    try:
        return date.fromisoformat(text(value)[:10])
    except ValueError:
        return None


def waiting_quote(quote, stages) -> bool:
    """현장웹의 quoteStatus 처럼, 수주했거나 접은 견적은 뺍니다. 현장이 시공까지 갔으면 수주로 봅니다."""
    if quote.get("result") or quote.get("lost") or quote.get("tierLost") or quote.get("stmt"):
        return False
    project = text(quote.get("project"))
    return quote_total(quote) > 0 and (not project or stages.get(project, 9) <= 1)


def follow_ups(doc, today, local):
    """대표 PC 에서만 이름과 금액을 싣고, 밖에서는 종류마다 수만 셉니다."""
    groups = {}
    for key in ("quotes", "files", "schedule", "asLog"):
        groups[key] = defaultdict(list)
        for row in doc.get(key) or []:
            if isinstance(row, dict):
                groups[key][text(row.get("project"))].append(row)
    projects = doc.get("projects") if isinstance(doc.get("projects"), list) else []
    live = {text(s.get("name")): s for s in projects if isinstance(s, dict) and text(s.get("name")) and not s.get("archived")}
    stages = {name: s.get("stage") if type(s.get("stage")) is int else 0 for name, s in live.items()}
    out = []

    def add(kind, name, since, won=0):
        when = due(kind, since, today)
        if when:
            out.append(dict(kind=kind, name=name, days=(today - since).days, act=DO[kind, when],
                            last=when == "마지막", won=won or None))

    newest = {}  # 같은 현장에 견적을 여러 번 냈으면 마지막 것만 챙깁니다
    for quote in (q for rows in groups["quotes"].values() for q in rows):
        since = on(quote.get("sentAt")) or on(quote.get("date"))
        if since and waiting_quote(quote, stages):
            name = text(quote.get("project")) or text(quote.get("title")) or "이름 없는 견적"
            if name not in newest or since > newest[name][0]:
                newest[name] = since, quote_total(quote)
    for name, (since, won) in newest.items():
        if (today - since).days <= GIVE_UP:
            add("답 없는 견적", name, since, won)

    for name, site in live.items():
        quotes = groups["quotes"][name]
        if stages[name] < 3 and not site.get("doneAt"):
            continue
        _, _, got, total = one_site(site, quotes, groups["files"][name], groups["schedule"][name], [])
        bills = [on(q["stmt"].get("date")) or on(q.get("date")) for q in quotes if isinstance(q.get("stmt"), dict)]
        since = max((d for d in [on(site.get("doneAt")), *bills] if d), default=None)
        if since and total > got:
            add("안 들어온 돈", name, since, total - got)

    for name in live:
        for call in groups["asLog"][name]:
            since = on(call.get("doneAt"))
            days = (today - since).days if since and call.get("status") == "done" else -1
            if 7 <= days < 7 + AS_WINDOW or 30 <= days < 30 + AS_WINDOW:
                add("고친 AS", name, since)

    out.sort(key=lambda one: (not one["last"], -one["days"]))
    counts = dict(count=len(out), kinds=dict(Counter(one["kind"] for one in out)))
    return dict(counts, items=out[:SHOW]) if local else counts
