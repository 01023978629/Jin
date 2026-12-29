"""공사 한 건을 한 줄로 잇고, 덜 된 것은 덜 됐다고 말합니다. 자료를 바꾸지 않고 읽기만 합니다."""

STEPS = ("문의", "견적", "공정", "내역서", "수금", "AS")


def said(done, of, unit="가지") -> str:
    """'다섯 가지 중 세 가지만 됨'. 모르면 모른다고 합니다."""
    if isinstance(done, bool) or isinstance(of, bool):
        return "모름"
    if (isinstance(done, (int, float)) and done < 0) or (isinstance(of, (int, float)) and of < 0):
        return "모름"
    if done is None or not of:
        return "하는 중" if done else "모름"
    if done >= of:
        return "모두 됨"
    return f"{of:,}{unit} 중 {done:,}{unit}만 됨" if done else "아직"


def chain(site: dict) -> dict:
    """site = {"문의": (1, 1), "공정": (3, 5), "수금": (2_000_000, 5_000_000), ...}

    자료에 없는 단계는 모른다고 하고, False 로 주면 이 공사에 필요 없는 단계라 뺍니다.
    뒤 단계가 시작됐는데 앞이 '아직'이면 빠진 곳으로 봅니다. 모르는 것은 빠졌다고 하지 않습니다.
    """
    steps = []
    for name in STEPS:
        if site.get(name) is False:
            continue
        done, of = site.get(name, (None, None))
        words = said(done, of, "원" if name == "수금" else "가지")
        steps.append(
            {"step": name, "words": words, "begun": bool(done), "whole": words == "모두 됨",
             "done": done, "of": of}
        )
    begun = [i for i, one in enumerate(steps) if one["begun"]]
    last = begun[-1] if begun else -1
    missing = [one["step"] for one in steps[: max(last, 0)] if one["words"] == "아직"]
    now = next((one for one in steps if one["step"] != "AS" and not one["whole"]), None)
    line = f"지금 {now['step']}: {now['words']}" if now else "수금까지 모두 됨"  # AS 는 생길 때만
    if missing:
        line += f" · 빠진 곳: {', '.join(missing)}"
    return {"steps": steps, "missing": missing, "line": line}
