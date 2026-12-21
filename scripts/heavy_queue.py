"""허브 안의 CLI 작업들이 공유하는 FIFO. 파일 접근과 상태 알림은 잠금 밖에서 한다."""
import threading
import time
from collections import deque
from contextlib import contextmanager

import keepawake

DEFAULTS = dict(heavyMax=2, heavyMinFreePct=12, heavyMaxCommitPct=90, heavyWaitMin=30)


def valid(key, value):
    if key not in DEFAULTS or type(value) is not int:
        return False
    if key.endswith("Pct"):
        return 0 <= value <= 100
    return 1 <= value <= 1440


def normalize(settings):
    if not isinstance(settings, dict):
        return dict(DEFAULTS)
    return {k: settings[k] if valid(k, settings.get(k)) else v for k, v in DEFAULTS.items()}


class WaitExpired(Exception):
    pass


class Canceled(Exception):
    pass


class HeavyQueue:
    def __init__(self, settings, stopped=lambda: False, memory=None, poll=1.0):
        self.settings = settings
        self.stopped = stopped
        self.memory = memory
        self.poll = poll
        self.changed = threading.Condition()
        self.line = deque()
        self.running = 0

    def _cfg(self):
        raw = self.settings() if callable(self.settings) else self.settings
        if not isinstance(raw, dict):
            return dict(DEFAULTS)
        out = dict(DEFAULTS)
        for k in DEFAULTS:
            v = raw.get(k)
            if type(v) not in (int, float):
                continue
            if k == "heavyWaitMin":
                if 0 < v <= 1440:
                    out[k] = v
            elif k.endswith("Pct"):
                if 0 <= v <= 100:
                    out[k] = v
            elif 0 <= v <= 1440:
                out[k] = v
        return out

    def snapshot(self):
        limit = self._cfg()["heavyMax"]
        with self.changed:
            return dict(running=self.running, waiting=len(self.line), max=limit)

    def _reason(self, ticket, cfg):
        if not self.line or self.line[0] is not ticket:
            return "앞 작업 대기 중"
        if self.running >= cfg["heavyMax"]:
            return "동시 실행 %d개" % self.running
        free, commit = (self.memory or keepawake.memory_percent)()
        if free is not None and free < cfg["heavyMinFreePct"]:
            return "물리 여유 %.1f%%" % free
        if commit is not None and commit > cfg["heavyMaxCommitPct"]:
            return "커밋 사용 %.1f%%" % commit
        return ""

    @contextmanager
    def slot(self, canceled=lambda: False, report=None, *, wait=True):
        ticket = object()
        entered = False
        last = ""
        start = time.monotonic()
        poll = self.poll if type(self.poll) in (int, float) and self.poll > 0 else 1.0
        with self.changed:
            self.line.append(ticket)
        try:
            while True:
                cfg = self._cfg()
                if self.stopped() or (canceled and canceled()):
                    raise Canceled()
                with self.changed:
                    left = cfg["heavyWaitMin"] * 60 - (time.monotonic() - start)
                    if left <= 0:
                        raise WaitExpired()
                    reason = self._reason(ticket, cfg)
                    if not reason:
                        self.line.popleft()
                        self.running += 1
                        entered = True
                        self.changed.notify_all()
                        break
                    if not wait:
                        raise WaitExpired()
                    if not report or last == reason:
                        self.changed.wait(min(left, poll))
                        continue
                last = reason
                report("메모리 대기 · " + reason)
                with self.changed:
                    self.changed.wait(min(left, poll))
            if last:
                report("")
            yield
        finally:
            with self.changed:
                if entered:
                    self.running -= 1
                else:
                    self.line.remove(ticket)
                self.changed.notify_all()
