"""Compare full GitHub snapshots, independently of dashboard display limits."""
from build_live_state import checks_of


def observations(github):
    index = {}
    for repo, blob in github.get("repos", {}).items():
        for pr in blob.get("prs", []):
            if not isinstance(pr, dict) or type(pr.get("number")) is not int:
                continue
            if pr.get("mergedAt") or pr.get("state") == "MERGED":
                state = "merged"
            elif pr.get("state") == "OPEN" and isinstance(pr.get("statusCheckRollup"), list):
                results = [c["ok"] for c in checks_of(pr, limit=None)]
                if False in results:
                    state = "fail"
                elif results and all(results) and len(results) == len(pr["statusCheckRollup"]):
                    state = "pass"
                else:
                    state = "pending"
            else:
                continue
            index[repo.lower(), pr["number"]] = state, pr.get("mergedAt"), blob.get("observedAt")
    return index


def advance(link, state, merged_at, observed):
    old = link.get("ciState")
    if old == "merged":
        if merged_at and not link.get("mergedAt"):
            link["mergedAt"] = merged_at
        return
    # Collector emits UTC ISO times per repository, including on partial refresh.
    if link.get("observedAt") and (not observed or observed <= link["observedAt"]):
        return
    stable = old if old in ("pass", "fail") else link.get("lastResult")
    link.update(ciState=state, mergedAt=merged_at, observedAt=observed,
                lastResult=state if state in ("pass", "fail") else stable)
    if old is None:
        return
    if state == "merged":
        kind, label = "pr.merged", "병합 완료"
    elif state == "fail" and stable == "pass":
        kind, label = "ci.regression", "CI 통과 → 실패"
    else:
        return
    return {"kind": kind, "repo": link["repo"], "number": link["number"],
            "url": link["url"], "from": old, "to": state, "previousResult": stable,
            "mergedAt": merged_at, "observedAt": observed,
            "text": f'{link["repo"]}#{link["number"]} · {label}'}
