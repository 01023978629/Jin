"""서버와 스크립트가 같은 프로세스에서 공유하는 예외 기록."""

import re
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


SWALLOWED_LOCK = threading.Lock()
SWALLOWED_ERRORS = deque(maxlen=100)
# 절대 경로가 오류 글에 섞여 나가지 않도록 가립니다 (드라이브 문자 · UNC · /Users · /home 등)
_ERR_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/][^\s]*|(?:\\\\|//)[^\s]*|/(?:Users|home|tmp|var|private|root)/[^\s]*)")


def record_swallowed_error(where, exc):
    """조용히 삼켜진 예외를 최근 100건까지 메모리에 남깁니다 (절대 경로 마스킹)."""
    msg = " ".join(str(exc or "").split())
    msg = _ERR_PATH_RE.sub("(경로 가림)", msg)[:120]
    entry = {
        "at": now_iso(),
        "ts": time.time(),
        "where": str(where or "unknown")[:40],
        "type": type(exc).__name__ if isinstance(exc, BaseException) else "Error",
        "message": msg,
    }
    with SWALLOWED_LOCK:
        SWALLOWED_ERRORS.append(entry)


def swallowed_errors_summary(now_ts=None, recent_limit=5, include_recent=True):
    """최근 24시간(86400초) 이내 삼켜진 예외 건수 · 요약. 휴대폰 보기에는 recent 를 빼고 줍니다."""
    cutoff = (now_ts if now_ts is not None else time.time()) - 86400
    with SWALLOWED_LOCK:
        items = [e for e in SWALLOWED_ERRORS if e.get("ts", 0) >= cutoff]
    out = {"last24h": len(items)}
    if not items:
        out["summary"] = "최근 24시간 삼켜진 예외 없음"
        if include_recent:
            out["recent"] = []
        return out
    by_where = {}
    for e in items:
        by_where[e["where"]] = by_where.get(e["where"], 0) + 1
    top = " · ".join("%s %d" % (k, v) for k, v in sorted(by_where.items(), key=lambda x: -x[1])[:3])
    out["summary"] = "최근 24시간 예외 %d건 (%s)" % (len(items), top)
    if include_recent:
        limit = max(0, int(recent_limit))
        picked = items[-limit:] if limit else []
        out["recent"] = [{k: e[k] for k in ("at", "where", "type", "message")}
                         for e in reversed(picked)]
    return out
