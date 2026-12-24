"""Jin-only, prepaid request guard. Amounts in integer microdollars."""
import json
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

BASE = Path(os.getenv("LOCALAPPDATA", Path.home())) / "Jin" / "usage"
MODEL = "claude-sonnet-4-6"
# 1M input tokens, no cache writes, at most 8192 output tokens.
HOLD = 3_000_000 + 8192 * 15
CAP = 100_000_000


def units(x):
    v = Decimal(str(x)) * 1_000_000
    if not 0 <= v <= CAP:
        raise ValueError("invalid amount")
    return int(v.to_integral_value(rounding=ROUND_CEILING))


def connect():
    db = sqlite3.connect(BASE / "meter.sqlite", timeout=5)
    db.execute("CREATE TABLE IF NOT EXISTS calls(id INTEGER PRIMARY KEY, stamp REAL, amount INTEGER, pending INTEGER)")
    return db


def state(db):
    grant = json.loads((BASE / "grant.json").read_text("utf-8"))
    start, end = [datetime.fromisoformat(grant[k]).timestamp() for k in ("checked", "expires")]
    credit, balance = units(grant["credit"]), units(grant["balance"])
    if not 0 <= balance <= credit or not 0 < end-start <= 32*86400:
        raise ValueError("invalid grant")
    used, pending = db.execute("SELECT coalesce(sum(amount),0),coalesce(sum(pending),0) FROM calls WHERE stamp>=? AND stamp<?", (start,end)).fetchone()
    missing = 0
    legacy = BASE / "cost.jsonl"
    if legacy.exists():
        for line in legacy.read_text("ascii").splitlines():
            stamp, cost = json.loads(line)
            if start <= stamp < end:
                if cost is None:
                    missing += 1
                else:
                    used += units(cost)
    now = time.time()
    reason = ("지급 기간 종료 · 새 크레딧 확인 필요" if not start <= now < end-180
              else "이전 사용액 확인 필요" if missing
              else "남은 예산 부족 · 요청당 최대 $3.13 확보 필요" if used + HOLD > balance else "")
    return dict(credit=credit/1e6, balance=balance/1e6, checked=grant["checked"], expires=grant["expires"],
                used=used/1e6, missing=missing, expired=now >= end, pending=pending, blocked=reason)


def summary():
    try:
        with closing(connect()) as db:
            return state(db)
    except Exception:
        return None


def reserve():
    with closing(connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        check = state(db)
        if check["blocked"]:
            raise PermissionError(check["blocked"])
        ident = db.execute("INSERT INTO calls(stamp,amount,pending) VALUES(?,?,1)", (time.time(), HOLD)).lastrowid
        db.commit()
        return ident


def settle(ident, usage):
    i, o = usage["input_tokens"], usage["output_tokens"]
    if not all(type(x) is int and x >= 0 for x in (i,o)):
        raise ValueError("bad token count")
    if usage.get("cache_creation_input_tokens") or usage.get("cache_read_input_tokens"):
        raise ValueError("unexpected caching")
    cost = i*3 + o*15
    if cost > HOLD:
        raise ValueError("unexpected price")
    with closing(connect()) as db:
        db.execute("UPDATE calls SET amount=?,pending=0 WHERE id=? AND pending=1", (cost,ident))
        db.commit()

