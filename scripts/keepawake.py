"""PC 상태를 한 스레드에서 갱신합니다. Windows 절전 요청은 호출 스레드에 속합니다."""

import ctypes
import json
import os
import re
import threading
from datetime import datetime, timedelta

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 1
WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
KERNEL = ctypes.windll.kernel32 if os.name == "nt" else None


class MemoryStatus(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                ("totalPhys", ctypes.c_uint64), ("availPhys", ctypes.c_uint64),
                ("totalPageFile", ctypes.c_uint64), ("availPageFile", ctypes.c_uint64),
                ("totalVirtual", ctypes.c_uint64), ("availVirtual", ctypes.c_uint64),
                ("availExtendedVirtual", ctypes.c_uint64)]

    def percentages(self):
        return (100 * self.availPhys / self.totalPhys,
                100 * (self.totalPageFile - self.availPageFile) / self.totalPageFile)


def memory_status(kernel=KERNEL):
    """한 번 읽은 값으로 용량과 비율을 함께 계산합니다."""
    m = MemoryStatus()
    m.length = ctypes.sizeof(m)
    if kernel is None or not kernel.GlobalMemoryStatusEx(ctypes.byref(m)):
        return None
    if not m.totalPhys or not m.totalPageFile or m.availPhys > m.totalPhys or m.availPageFile > m.totalPageFile:
        return None
    return m


def memory_percent(kernel=KERNEL):
    status = memory_status(kernel)
    return status.percentages() if status is not None else (None, None)


def _minute(value):
    if isinstance(value, str) and re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", value):
        return int(value[:2]) * 60 + int(value[3:])
    return None


def schedule(path, now):
    return _schedule(path, now)[:2]


def _schedule(path, now):
    """시작 요일 기준 [시작, 종료). 어제 넘어온 구간과 다음 주 같은 요일까지 봅니다."""
    try:
        cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return False, None, None
    if not isinstance(cfg, dict) or cfg.get("enabled") is not True or not isinstance(cfg.get("windows"), list):
        return False, None, None
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    active, upcoming, boundary = False, None, None
    for row in cfg["windows"]:
        if not isinstance(row, dict):
            continue
        days = row.get("days")
        if days == "daily":
            days = WEEK
        elif isinstance(days, str):
            days = [days]
        elif not isinstance(days, list):
            continue
        start, end = _minute(row.get("start")), _minute(row.get("end"))
        if start is None or end is None or start == end:
            continue
        for offset in range(-1, 8):
            day = midnight + timedelta(days=offset)
            if WEEK[day.weekday()] not in days:
                continue
            begin = day + timedelta(minutes=start)
            finish = day + timedelta(minutes=end, days=int(end < start))
            for edge in (begin, finish):
                if now < edge and (boundary is None or edge < boundary):
                    boundary = edge
            if begin <= now < finish:
                active = True
            elif now < begin and (upcoming is None or begin < upcoming[0]):
                upcoming = begin, finish
    return active, ({"start": upcoming[0].isoformat(timespec="minutes"),
                     "end": upcoming[1].isoformat(timespec="minutes")} if upcoming else None), boundary


class Monitor:
    def __init__(self, path, working, log, kernel=KERNEL):
        self._wake = threading.Event()
        self.path = path
        self.working = working
        self.log = log
        self.kernel = kernel
        self.status = {"on": False, "reason": "꺼짐", "nextWindow": None}
        self.pc = {"freeMemoryPct": None, "commitPct": None, "keepawake": False}

    def _set(self, reason, upcoming):
        on = self.status["on"]
        requested = reason != "꺼짐" and self.kernel is not None
        changed = requested != on
        if changed:
            flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if requested else 0)
            if not self.kernel.SetThreadExecutionState(flags):
                raise OSError("SetThreadExecutionState")
        self.status = {"on": requested, "reason": reason if requested else "꺼짐",
                       "nextWindow": upcoming}
        if changed:
            self.pc = dict(self.pc, keepawake=requested)
            self.log("keepawake", "절전 방지 " + ("켜짐" if requested else "꺼짐"), reason)

    def wake(self):
        self._wake.set()

    def tick(self):
        active, upcoming, boundary = _schedule(self.path, datetime.now().astimezone())
        self._set("일 중" if self.working() else "시간대" if active else "꺼짐", upcoming)
        free, commit = memory_percent(self.kernel)
        self.pc = {"freeMemoryPct": round(free, 1) if free is not None else None,
                   "commitPct": round(commit, 1) if commit is not None else None,
                   "keepawake": self.status["on"]}

        if boundary:
            return max(0, min(60, (boundary - datetime.now().astimezone()).total_seconds()))
        return 60

    def run(self, stop, report):
        try:
            while not stop.is_set():
                self._wake.clear()
                delay = 60
                try:
                    delay = self.tick()
                except Exception as exc:
                    report("keepawake", exc)
                if not stop.is_set():
                    self._wake.wait(delay)
        finally:
            try:
                self._set("꺼짐", None)
            except Exception as exc:
                report("keepawake.release", exc)
