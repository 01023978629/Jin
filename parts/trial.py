"""날수가 아니라 '서른 건'으로 봅니다. 이미 있는 기록(core/record.py)의 수를 말로 바꿉니다."""

ENOUGH = 5  # 이보다 적으면 말하지 않습니다


def percent(share: dict) -> int | None:
    return round(100 * share["count"] / share["of"]) if share.get("of") else None


def facts(finished: dict, corrected: dict, rows_ran: int) -> dict:
    """stages.where 에 넣을 2단계의 수. corrected 는 끝난 뒤 대표님이 고치신 일입니다."""
    fixed = percent(corrected)
    return {
        "jobs_done": finished["count"],
        "used_as_is": None if fixed is None else 100 - fixed,
        "rows_ran": rows_ran,
    }


def advice(agents: list[dict]) -> list[str]:
    """직원마다 대표님께 드릴 한 줄. 바꾸는 일은 대표님이 누르신 뒤에만 합니다."""
    lines = []
    for one in agents:
        name, first, fixed = one["name"], one["first_look"], one["corrected"]
        passed, touched = percent(first), percent(fixed)
        if not first["of"]:
            lines.append(f"{name}: 맡긴 일이 없어요. 쓰실 일이 없으면 쉬게 할 수 있어요")
        elif first["of"] < ENOUGH:
            lines.append(f"{name}: 아직 {first['of']}건이라 더 맡겨 봐야 알아요")
        elif passed < 50:
            lines.append(f"{name}: 첫 검토 통과 {passed}%예요. AI나 성능을 바꿔 보길 권해요")
        elif passed < 80 or (touched or 0) > 20:
            lines.append(f"{name}: 자주 고친 까닭을 지침에 한 줄 넣길 권해요")
        else:
            lines.append(f"{name}: 첫 검토 통과 {passed}%라 그대로 두면 돼요")
    return lines
