"""다시 볼 날을 셈해 두고, 그날 상태를 새로 읽은 뒤에만 알립니다. 고객에게는 보내지 않습니다."""

from datetime import date, timedelta

# 며칠 뒤에 다시 볼지. 마지막 날에는 접을지 여쭙고, 그 뒤로는 알리지 않습니다.
AFTER = {"답 없는 견적": (2, 5, 10), "안 들어온 돈": (3, 7, 14), "고친 AS": (7, 30)}


def workday(day: date, off=()) -> date:
    while day.weekday() > 4 or day in off:
        day += timedelta(1)
    return day


def next_look(kind: str, since: date, told: int, off=()) -> date | None:
    """told = 지금까지 알린 횟수. 더 볼 날이 없거나 모르는 종류·잘못된 횟수면 None."""
    days = AFTER.get(kind)
    if not days or isinstance(told, bool) or not isinstance(told, int) or not 0 <= told < len(days):
        return None
    return workday(since + timedelta(days[told]), off)


def due(kind: str, since: date, day: date, off=()) -> str:
    """알린 횟수를 적어 두지 않는 화면용. 볼 때가 안 됐으면 '', 됐으면 '첫' 이나 '마지막'."""
    first = next_look(kind, since, 0, off)
    if first is None or day < first:
        return ""
    return "마지막" if day >= next_look(kind, since, len(AFTER[kind]) - 1, off) else "첫"


def today(items, day: date, fresh, off=()) -> list[dict]:
    """fresh(item): 원래 자료를 지금 다시 읽어, 아직 그대로면 True. 읽지 못하면 None.

    알린 뒤에는 부르는 쪽이 그 일의 told 를 하나 올립니다.
    """
    out = []
    for item in items:
        look = next_look(item["kind"], item["since"], item["told"], off)
        if look is None or look > day:
            continue
        still = fresh(item)
        if still is False:
            continue  # 이미 답이 왔거나 돈이 들어옴
        final = item["told"] == len(AFTER[item["kind"]]) - 1
        ask = "더 챙길까요, 접을까요?" if final else "답장 초안을 볼까요?"
        if still is None:
            ask = "자료를 읽지 못했어요. 직접 확인해 주세요"
        out.append(
            {"id": item["id"], "line": f"{item['kind']} · {(day - item['since']).days}일째 · {ask}"}
        )
    return out
