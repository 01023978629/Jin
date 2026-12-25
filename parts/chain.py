"""공사 한 건을 한 줄로 잇고, 덜 된 것은 덜 됐다고 말합니다. 자료를 바꾸지 않고 읽기만 합니다."""

STEPS = ("문의", "견적", "공정", "내역서", "수금", "AS")


def said(done, of, unit="가지") -> str:
    """'다섯 가지 중 세 가지만 됨'. 모르면 모른다고 합니다."""
    if done is None or not of:
        return "모름"
    if done >= of:
        return "모두 됨"
    return f"{of:,}{unit} 중 {done:,}{unit}만 됨" if done else "아직"


def chain(site: dict) -> dict:
    """site = {"문의": (1, 1), "공정": (3, 5), "수금": (2_000_000, 5_000_000), ...}

    자료에 없는 단계는 적지 않습니다. 뒤 단계가 시작됐는데 앞이 비면 빠진 곳으로 봅니다.
    """
    steps = []
    for name in STEPS:
        done, of = site.get(name, (None, None))
        words = said(done, of, "원" if name == "수금" else "가지")
        steps.append(
            {"step": name, "words": words, "begun": bool(done), "whole": words == "모두 됨"}
        )
    begun = [i for i, one in enumerate(steps) if one["begun"]]
    last = begun[-1] if begun else -1
    missing = [one["step"] for one in steps[: max(last, 0)] if not one["begun"]]
    now = next((one for one in steps[:5] if not one["whole"]), None)  # AS 는 생길 때만
    line = f"지금 {now['step']}: {now['words']}" if now else "수금까지 모두 됨"
    if missing:
        line += f" · 빠진 곳: {', '.join(missing)}"
    return {"steps": steps, "missing": missing, "line": line}
