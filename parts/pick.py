"""기록을 보고 일에 맞는 성능을 고릅니다. 기록이 모자라면 고르지 않고 지금 설정을 그대로 씁니다."""

LEVELS = ("quick", "normal", "careful", "best")
ENOUGH, GOOD = 10, 0.8


def pick(rows: list[dict], risky=False, returned=0) -> tuple[str, str]:
    """rows = 같은 종류의 일 [{"level", "first_look": {"count", "of"}}], returned = 돌아온 횟수."""
    floor = LEVELS.index("careful") if risky else 0  # 돈, 계약, 고객 글은 가볍게 하지 않음
    level, why = "", "기록이 모자라 지금 설정대로"
    for name in LEVELS[floor:]:
        seen = [r["first_look"] for r in rows if r["level"] == name]
        count, of = sum(s["count"] for s in seen), sum(s["of"] for s in seen)
        if of >= ENOUGH and count / of >= GOOD:
            level, why = name, f"{of}건 중 {count}건이 한 번에 통과"
            break
    if not level and risky:
        level, why = "careful", "돈이나 고객이 걸린 일이라 꼼꼼히"
    if returned:
        start = LEVELS.index(level) if level else 1
        level, why = LEVELS[min(start + returned, 3)], f"{returned}번 돌아와서 한 단계 올림"
    return level, why
