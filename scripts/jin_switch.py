"""Only explicit subscription exhaustion can move a job to the paid route."""
import re

SUBS = ("claude", "codex", "codex2", "codex3")


def exhausted(result):
    rc, out, err, _ = result
    if rc not in (1,2):
        return False
    # Match CLI diagnostics, never an arbitrary mention in a prompt or response.
    pattern = (r"(?i)^(?:error:\s*|api error:\s*429\s*)?(?:"
               r"you(?:'|’)ve (?:hit|reached) your (?:session |weekly |claude |pro |max )?(?:usage )?limit\b"
               r"|you have reached your (?:weekly |session )?usage limit\b"
               r"|usage_limit_reached\b|claude (?:ai )?usage limit reached\b"
               r"|(?:주간 |세션 )?사용량 한도에 도달)")
    return any(re.match(pattern,line.strip()) for line in (err.splitlines()[-2:] + out.splitlines()[:1]))


def choose(first, resolve, invoke, paid, *, first_agent=None):
    """Return (account, result, exhausted accounts, skipped account -> reason)."""
    order = [first] + [a for a in SUBS if a != first]
    hits = []
    skipped = {}
    for name in order:
        agent = first_agent if name == first and first_agent is not None else resolve(name)
        if not agent["ready"]:
            skipped[name] = agent["reason"]
            continue
        result = invoke(agent)
        if not exhausted(result):
            return name, result, hits, skipped
        hits.append(name)
    if "claude" in hits and "codex" in hits:
        return "claude-api", paid(), hits, skipped
    if first in skipped:
        return first, (126, "", skipped[first], 0), hits, skipped
    # The last account checked may have been skipped after the last CLI call.
    return hits[-1], result, hits, skipped

