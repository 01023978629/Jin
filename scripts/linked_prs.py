"""Compare full GitHub snapshots, independently of dashboard display limits."""
import re
from datetime import datetime, timezone

from build_live_state import checks_of

_REPO_RE = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")
_VALID_STATES = ("pass", "fail", "pending", "merged")
_STATE_RANK = {"pass": 1, "pending": 2, "fail": 3, "merged": 4}
_CHECK_KEYS = ("name", "context", "conclusion", "state", "status")


def _clean_text(value):
    if not isinstance(value, str):
        return None
    text = value.replace("\x00", "").strip()
    if not text:
        return None
    text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text or None


def _clean_repo(value):
    text = _clean_text(value)
    if not text or not _REPO_RE.fullmatch(text):
        return None
    if text.split("/", 1)[1] in (".", ".."):
        return None
    return text


def _safe_url(value):
    text = _clean_text(value)
    if not text:
        return ""
    return text if text.lower().startswith(("https://", "http://")) else ""


def _merge_row(old_row, new_row):
    if old_row is None:
        return new_row
    old_state, old_merged, old_obs = old_row
    new_state, new_merged, new_obs = new_row
    if _STATE_RANK[new_state] > _STATE_RANK[old_state]:
        return new_state, new_merged or old_merged, new_obs or old_obs
    return old_state, old_merged or new_merged, old_obs or new_obs


def observations(github):
    index = {}
    repos = github.get("repos") if isinstance(github, dict) else None
    if not isinstance(repos, dict):
        return index
    for raw_repo, blob in repos.items():
        repo = _clean_repo(raw_repo)
        if repo is None or not isinstance(blob, dict) or not isinstance(blob.get("prs"), list):
            continue
        observed = _clean_text(blob.get("observedAt"))
        for pr in blob["prs"]:
            if not isinstance(pr, dict) or type(pr.get("number")) is not int or pr["number"] < 1:
                continue
            merged_at = _clean_text(pr.get("mergedAt"))
            raw_state = _clean_text(pr.get("state"))
            pr_state = raw_state.upper() if raw_state else ""
            if merged_at or pr_state == "MERGED":
                state = "merged"
            elif pr_state == "OPEN" and isinstance(pr.get("statusCheckRollup"), list):
                raw_checks = pr["statusCheckRollup"]
                safe_checks = [
                    {k: (v if isinstance(v, str) else "") for k, v in c.items() if k in _CHECK_KEYS}
                    for c in raw_checks
                    if isinstance(c, dict)
                ]
                results = [c["ok"] for c in checks_of({"statusCheckRollup": safe_checks}, limit=None)]
                if False in results:
                    state = "fail"
                elif results and all(results) and len(results) == len(raw_checks):
                    state = "pass"
                else:
                    state = "pending"
            else:
                continue
            key = (repo.lower(), pr["number"])
            index[key] = _merge_row(index.get(key), (state, merged_at, observed))
    return index


def _utc(value):
    text = _clean_text(value)
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(text)
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError):
        return None


def advance(link, state, merged_at, observed):
    if not isinstance(link, dict) or state not in _VALID_STATES:
        return None
    merged_at = _clean_text(merged_at)
    observed = _clean_text(observed)
    old = link.get("ciState")
    if old == "merged":
        if merged_at and not _clean_text(link.get("mergedAt")):
            link["mergedAt"] = merged_at
        return
    # Collector emits UTC ISO times per repository, including on partial refresh.
    previous, current = _utc(link.get("observedAt")), _utc(observed)
    if previous and (not current or current <= previous):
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
    repo = _clean_text(link.get("repo")) or ""
    number = link.get("number")
    url = _safe_url(link.get("url"))
    return {"kind": kind, "repo": repo, "number": number,
            "url": url, "from": old, "to": state, "previousResult": stable,
            "mergedAt": merged_at, "observedAt": observed,
            "text": f"{repo}#{number} · {label}"}
