#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin — 카톡봇에 알림 한 장 맡기기(카톡 '나와의 채팅' → 피클1 작업방).

카톡 나와의 채팅에서 만든 작업방(`origin` = '카톡 나와의 채팅')에 **피클1 의 답이 등록되면**,
카톡봇의 요청 폴더(`문서\\mm-kakaobot\\data\\requests`)에 notify 요청 파일을 하나 씁니다.
켜져 있는 카톡봇이 몇 초 안에 읽어 나와의 채팅에 한 줄로 남깁니다(요청 꼴은 카톡봇 README '요청 파일' 절).

- 한 답에 한 번만 알립니다 — 보낸 기록을 `data/rooms-kakao-notify.json` 에 남겨 Jin 을 다시 켜도 또 보내지 않습니다.
- 카톡봇 폴더가 없거나 쓰지 못하면 로그 한 줄만 남기고 넘어갑니다(작업방 흐름은 그대로).
- 표준 라이브러리만 씁니다. 밖으로 나가는 통신은 없습니다(같은 PC 의 폴더에 파일만 씁니다).

폴더 찾는 순서는 `scripts/kakaobot_status.py` 와 같습니다.
  1. 환경변수 JIN_KAKAOBOT_DIR
  2. <홈>/Documents/mm-kakaobot
  3. <홈>/OneDrive/Documents/mm-kakaobot · <홈>/OneDrive/문서/mm-kakaobot
"""

import copy
import hashlib
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
ORIGIN = "카톡 나와의 채팅"      # 카톡봇 '피클 <할 일>' 이 만든 작업방 표시
AGENT = "pickle1"
PREVIEW = 300                    # 알림에 싣는 답 앞부분(자)
NAME_HEAD = "pickle1"            # 요청 파일 이름 머리 — 카톡봇이 읽는 *.json
NOTICE_HEAD = "pickle1-notice"   # 자동 감시 알림 파일 이름 머리 (같은 요청 폴더 · 같은 notify 꼴)
NOTICE_MAX = 600                 # 감시 알림 한 장에 싣는 글자 수
KEEP_KEYS = 500                  # 보낸 기록은 이만큼만 남깁니다
LOCK_STALE = 60                  # 이만큼 지난 .tmp 는 앞선 쓰기가 죽은 것으로 보고 지웁니다(초)
DIR_ENV = "JIN_KAKAOBOT_DIR"
APP_DIR = "mm-kakaobot"
BASE_NAME_RE = re.compile(r"[^0-9A-Za-z_-]")

# ── 하루 장부 · 한도 (r14) ──
# 보내기 한곳(Notifier)에서 날짜 · 출처 · 열쇠 · 보냄/보류를 남깁니다. 14일치만 보관하고,
# 하루 한도(dailyMax, 기본 8)를 넘으면 브리핑을 뺀 알림(watchdog · install · room)은 보내지 않고 '보류'로 남깁니다.
# 브리핑 2건은 한도와 상관없이 보냅니다(한도 모수에서도 빠집니다).
LEDGER_NAME = "kakao-notice-ledger.local.json"   # Git 제외 · HTTP 정적 서빙 404
LEDGER_SCHEMA = "jin-kakao-notice-ledger/1"
KEEP_DAYS = 14                   # 오늘까지 14일치만 남깁니다
DAILY_MAX_DEFAULT = 8            # 설정 화면에서 바꿉니다
DAILY_MAX_MIN, DAILY_MAX_MAX = 1, 30
KINDS = ("watchdog", "briefing", "install", "room")
KIND_BRIEFING = "briefing"        # 한도와 상관없이 보냄
KIND_PREFIX = ("watchdog", "briefing", "install")
LEDGER_LOCK_NAME = "kakao-notice-ledger.local.lock"   # 같은 장부를 여러 프로세스가 고칠 때 잠그는 파일 (Git 제외 · 정적 차단)
LOCK_WAIT_SEC = 3.0              # 다른 프로세스가 장부를 쓰는 동안 기다리는 시간(초)
LOCK_RETRY_SEC = 0.05
_LEDGER_LOCK = threading.RLock()

try:
    from keeper import file_lock as _file_lock          # 같은 PC 의 다른 프로세스(감시 · 설치 CLI)와 장부 한 벌을 잠급니다
except Exception:                                     # noqa: BLE001 — 잠금 모듈이 없어도 한 프로세스 안에서는 돕니다
    _file_lock = None


def ledger_path(data_dir):
    return Path(data_dir) / LEDGER_NAME


def _ledger_empty():
    return {"schema": LEDGER_SCHEMA, "dailyMax": DAILY_MAX_DEFAULT, "days": {}}


def _day_of(now=None):
    ts = time.time() if now is None else float(now)
    return datetime.fromtimestamp(ts, KST).date().isoformat()


def _stamp_of(now):
    return datetime.fromtimestamp(float(now), KST).isoformat(timespec="seconds")


def _valid_daily_max(value):
    return type(value) is int and DAILY_MAX_MIN <= value <= DAILY_MAX_MAX


@contextmanager
def ledger_lock(data_dir):
    """장부 한 벌을 읽고 고치고 쓰는 동안 잠급니다 — 같은 프로세스의 스레드와 다른 프로세스(감시 · 설치 CLI)를 함께 막습니다.

    잠금을 얻지 못하면 False 를 돌려줍니다(호출자가 write 실패로 처리)."""
    with _LEDGER_LOCK:
        if _file_lock is None:
            yield True
            return
        data = Path(data_dir)
        try:
            data.mkdir(parents=True, exist_ok=True)
        except OSError:
            yield False
            return
        deadline = time.monotonic() + LOCK_WAIT_SEC
        while True:
            with _file_lock(data / LEDGER_LOCK_NAME) as acquired:
                if acquired:
                    yield True
                    return
            if time.monotonic() >= deadline:
                yield False
                return
            time.sleep(LOCK_RETRY_SEC)


def _clean_ledger(doc):
    """읽은 장부에서 쓸 수 있는 값만 꺼냅니다 — 깨진 줄은 조용히 버립니다."""
    out = _ledger_empty()
    if not isinstance(doc, dict):
        return out
    if _valid_daily_max(doc.get("dailyMax")):
        out["dailyMax"] = doc["dailyMax"]
    days = doc.get("days")
    if isinstance(days, dict):
        for day, rows in days.items():
            if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                continue
            if not isinstance(rows, list):
                continue
            clean = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                kind = row.get("kind")
                status = row.get("status")
                if kind not in KINDS or status not in ("sent", "held"):
                    continue
                at = str(row.get("at") or "")
                key = str(row.get("key") or "")[:120]
                try:                                  # UTF-8 로 다시 쓸 수 없는 글자(단독 서로게이트)는 버립니다
                    at.encode("utf-8")
                    key.encode("utf-8")
                except UnicodeEncodeError:
                    continue
                clean.append({"at": at, "kind": kind, "key": key, "status": status})
            out["days"][day] = clean
    return out


def load_ledger(data_dir):
    """장부를 읽습니다 — 없거나 깨져 있으면 빈 장부(기본 한도)로 시작합니다.
    권한 · 디스크 오류처럼 읽지 못한 진짜 오류는 OSError 로 올려 보내 한도가 사라진 채 보내지 않게 합니다."""
    try:
        with open(ledger_path(data_dir), encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return _ledger_empty()
    except (ValueError, RecursionError):
        return _ledger_empty()
    return _clean_ledger(doc)


def _prune_days(days, today):
    """오늘을 포함해 14일치만 남깁니다."""
    try:
        t = datetime.strptime(today, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return days
    oldest = (t - timedelta(days=KEEP_DAYS - 1)).isoformat()
    return {d: rows for d, rows in days.items() if oldest <= d <= today}


def _save_ledger(data_dir, doc):
    data = Path(data_dir)
    data.mkdir(parents=True, exist_ok=True)
    path = ledger_path(data)
    tmp = path.with_name("." + path.name + ".tmp")     # 숨김 이름 — 서버 정적 서빙이 그대로 404 로 막습니다
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def _today_rows(doc, day):
    days = doc.get("days")
    if not isinstance(days, dict):
        days = doc["days"] = {}
    rows = days.get(day)
    if not isinstance(rows, list):
        rows = days[day] = []
    return rows


def _count_rows(rows):
    """(한도에 세는 보낸 수, 출처별 보낸 수, 보류 수) — 브리핑은 한도 모수에서 뺍니다."""
    by_kind, held = {}, 0
    for row in rows:
        if row.get("status") == "held":
            held += 1
        else:
            kind = row.get("kind")
            by_kind[kind] = by_kind.get(kind, 0) + 1
    today = sum(n for k, n in by_kind.items() if k != KIND_BRIEFING)
    return today, by_kind, held


def _upsert_row(rows, kind, key, status, stamp):
    """같은 열쇠는 한 줄만 — 보류를 보냄으로 올리고, 이미 보낸 열쇠는 보류로 내리지 않습니다."""
    same = next((row for row in rows if row.get("key") == key), None)
    if same is not None:
        if status == "sent":
            same.update(status="sent", kind=kind, at=stamp)
        elif same.get("status") == "held":
            same["at"] = stamp
        return
    rows.append({"at": stamp, "kind": kind, "key": key, "status": status})


def summary(data_dir, day=None, now=None):
    """오늘 카톡 알림 요약 — {'today', 'byKind', 'held', 'dailyMax'}.

    today   한도에 세는 오늘 보낸 알림 수 (브리핑 제외: watchdog · install · room)
    byKind  오늘 보낸 알림 출처별 수 (브리핑 포함)
    held    오늘 보내지 않고 보류로 남긴 수
    dailyMax 하루 한도 (기본 8)
    """
    day = day or _day_of(now)
    try:
        with _LEDGER_LOCK:
            doc = load_ledger(data_dir)
    except OSError:                                  # 읽지 못해도 화면 · 진단이 멈추지 않게 빈 장부로 셉니다
        doc = _ledger_empty()
    rows = doc["days"].get(day) if isinstance(doc["days"].get(day), list) else []
    today, by_kind, held = _count_rows(rows)
    return {"today": today, "byKind": by_kind, "held": held, "dailyMax": doc["dailyMax"]}


def set_daily_max(data_dir, value, now=None):
    """하루 한도를 저장합니다 — 1~30 정수만. 틀리면 ValueError."""
    if type(value) is bool or not isinstance(value, int):
        raise ValueError("하루 한도는 정수로 보내 주세요")
    if not DAILY_MAX_MIN <= value <= DAILY_MAX_MAX:
        raise ValueError("하루 한도는 %d~%d 사이여야 합니다" % (DAILY_MAX_MIN, DAILY_MAX_MAX))
    day = _day_of(now)
    with ledger_lock(data_dir) as locked:
        if not locked:
            raise OSError("카톡 알림 장부 잠금을 얻지 못했습니다")
        doc = load_ledger(data_dir)
        doc["dailyMax"] = value
        doc["days"] = _prune_days(doc["days"], day)
        _save_ledger(data_dir, doc)
    return summary(data_dir, day=day)


def notice_kind(key, kind=None):
    """출처 이름 — 준 값, 없으면 열쇠 접두사(watchdog: · briefing: · install:)로 가립니다."""
    if kind in KINDS:
        return kind
    prefix = str(key or "").split(":", 1)[0]
    if prefix in KIND_PREFIX:
        return prefix
    return "watchdog"


def candidate_dirs():
    """카톡봇 폴더 후보(앞의 것부터)."""
    env = os.environ.get(DIR_ENV, "").strip()
    out = []
    if env:
        out.append(Path(env))
    home = Path.home()
    out += [home / "Documents" / APP_DIR,
            home / "OneDrive" / "Documents" / APP_DIR,
            home / "OneDrive" / "문서" / APP_DIR]
    return out


def requests_dir(dirs=None):
    """카톡봇 요청 폴더(data/requests) — 없으면 None."""
    seen = set()
    for base in dirs if dirs is not None else candidate_dirs():
        p = Path(base) / "data" / "requests"
        key = str(p)
        if key in seen:
            continue
        seen.add(key)
        try:
            if p.is_dir():
                return p
        except OSError:
            continue
    return None


def preview_of(text):
    """답 앞 300자(줄바꿈은 빈칸으로) — (앞부분, 잘렸는가)."""
    flat = " ".join(str(text or "").split())
    return flat[:PREVIEW], len(flat) > PREVIEW


def notify_text(room, answer):
    """카톡에 남길 글 — '피클1 답 · rN <제목> / <답 앞 300자>… / 전체는 Jin 작업방에서'."""
    head = "피클1 답 · %s %s" % (room.get("id", ""), str(room.get("title") or "").strip())
    body, cut = preview_of(answer.get("text") if isinstance(answer, dict) else answer)
    return "%s\n%s%s\n전체는 Jin 작업방에서" % (head.strip(), body, "…" if cut else "")


def answer_key(room, answer):
    """한 답을 알아보는 열쇠 — 방 · 단계 · 답 내용."""
    text = str((answer or {}).get("text") or "")
    step = (answer or {}).get("step")
    raw = "%s-%s-%s" % (room.get("id", ""), step, text)
    return "%s-%s-%s" % (room.get("id", ""), step, hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12])


def _stamp():
    return datetime.now(KST).strftime("%Y%m%d-%H%M%S")


class Notifier:
    """카톡봇 요청 폴더에 notify 한 장을 씁니다. 시험에서는 dirs · now 를 바꿔 씁니다."""

    def __init__(self, data_dir, dirs=None, log=None, now=time.time):
        self.data = Path(data_dir)
        self.dirs = dirs                  # None 이면 candidate_dirs()
        self.log_fn = log
        self.now = now
        self.sent_file = self.data / "rooms-kakao-notify.json"

    # ── 보낸 기록 ──
    def _sent(self):
        try:
            with open(self.sent_file, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            return {}
        return doc if isinstance(doc, dict) else {}

    def _remember(self, key, path, until=None):
        doc = self._sent()
        doc[key] = {"at": datetime.now(KST).isoformat(timespec="seconds"), "file": Path(path).name}
        if until:
            doc[key]["until"] = until
        if len(doc) > KEEP_KEYS:
            for old in list(doc)[: len(doc) - KEEP_KEYS]:
                doc.pop(old, None)
        self.data.mkdir(parents=True, exist_ok=True)
        tmp = self.sent_file.with_name(self.sent_file.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, self.sent_file)

    def _log(self, message):
        fn = self.log_fn
        if not callable(fn):
            return
        try:
            fn(message)
        except Exception:  # noqa: BLE001 — 로그를 못 써도 알림 시도는 계속
            pass

    # ── 한 곳에서 보내기 (한도 확인 → 요청 파일 → 장부 → 보낸 기록) ──
    def _deliver(self, kind, key, folder, make_name, make_body, until=None):
        """장부 잠금 안에서 한도 확인 · 요청 파일 작성 · 장부 저장 · 요청 파일 공개를 한 번에 합니다.

        한도에 걸리면 요청 파일을 만들지 않고 '보류'로 남깁니다(같은 열쇠가 이미 오늘 보냄/보류면 새로 적지 않음).
        한도 판정과 기록을 같은 잠금 · 같은 시각으로 묶어 동시에 들어온 두 알림이 둘 다 나가지 않게 합니다."""
        with ledger_lock(self.data) as locked:
            if not locked:
                self._log("카톡 알림 장부 잠금을 얻지 못해 알림을 넣지 못했어요")
                return {"ok": False, "why": "write"}
            now = float(self.now())
            previous = self._previous_result(key, folder)
            if previous is not None:
                return previous
            day = _day_of(now)
            stamp = _stamp_of(now)
            try:
                doc = load_ledger(self.data)
            except OSError as e:
                self._log("카톡 알림 장부를 읽지 못해 알림을 넣지 못했어요 (%s)" % type(e).__name__)
                return {"ok": False, "why": "write"}
            doc["days"] = _prune_days(doc["days"], day)
            rows = _today_rows(doc, day)
            today, _by_kind, _held = _count_rows(rows)
            if kind != KIND_BRIEFING and today >= doc["dailyMax"]:
                if any(row.get("key") == key for row in rows):
                    return {"ok": False, "why": "daily_limit", "skipped": "daily_limit"}
                _upsert_row(rows, kind, key, "held", stamp)
                try:
                    _save_ledger(self.data, doc)
                except (OSError, ValueError) as e:
                    self._log("카톡 알림 장부를 남기지 못했어요 (%s)" % type(e).__name__)
                    return {"ok": False, "why": "write"}
                self._log("카톡 알림 하루 한도(%d건)를 넘어 보류로 남겼어요" % doc["dailyMax"])
                return {"ok": False, "why": "daily_limit", "held": True}
            name = make_name(folder)
            path = folder / name
            body = make_body()
            if until:
                body["until"] = until
            tmp = folder / (name + ".tmp")
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(body, f, ensure_ascii=False)
                    f.write("\n")
            except (OSError, ValueError) as e:
                _unlink_quiet(tmp)
                self._log("카톡봇 요청 폴더에 쓰지 못해 알림을 넣지 못했어요 (%s)" % type(e).__name__)
                return {"ok": False, "why": "write"}
            updated = copy.deepcopy(doc)
            _upsert_row(_today_rows(updated, day), kind, key, "sent", stamp)
            try:
                _save_ledger(self.data, updated)          # 장부 저장이 안 되면 요청 파일은 공개하지 않습니다
            except (OSError, ValueError) as e:
                _unlink_quiet(tmp)
                self._log("카톡 알림 장부를 남기지 못해 알림을 넣지 못했어요 (%s)" % type(e).__name__)
                return {"ok": False, "why": "write"}
            try:
                os.replace(tmp, path)
            except OSError as e:
                try:
                    _save_ledger(self.data, doc)          # 요청 파일 공개 실패 — 장부를 되돌립니다
                except (OSError, ValueError):
                    pass
                _unlink_quiet(tmp)
                self._log("카톡봇 요청 폴더에 쓰지 못해 알림을 넣지 못했어요 (%s)" % type(e).__name__)
                return {"ok": False, "why": "write"}
            try:
                self._remember(key, path, until=until)
            except OSError as e:      # 파일은 썼는데 기록을 못 남김 — 다음에 또 쓸 수 있어 한 줄 남긴다
                self._log("카톡 알림 보낸 기록을 남기지 못했어요 (%s)" % type(e).__name__)
            return {"ok": True, "file": str(path)}

    def _previous_result(self, key, folder):
        sent = self._sent()
        if key not in sent:
            return None
        previous = sent[key]
        result = notice_result(folder, previous.get("file")) if isinstance(previous, dict) else None
        if result and result.get("skipped") == "stale":
            return {"ok": False, "skipped": "stale", "until": previous.get("until")}
        return {"ok": True, "skipped": "seen"}

    # ── 보내기 ──
    def send(self, room, answer, until=None):
        """알림 한 장을 씁니다 — {'ok': True, 'file': …} · 건너뜀 {'ok': True, 'skipped': 'seen'} ·
        못 보냄 {'ok': False, 'why': 'no_dir' | 'write'} · 하루 한도 보류 {'ok': False, 'why': 'daily_limit', 'held': True}.
        오류를 밖으로 던지지 않습니다. 작업방 답 알림은 rooms.py 를 고치지 않고 여기서 'room' 출처로 남깁니다."""
        if not isinstance(room, dict) or not isinstance(answer, dict):
            return {"ok": False, "why": "bad"}
        if room.get("origin") != ORIGIN or answer.get("agent") != AGENT:
            return {"ok": False, "why": "not_kakao"}
        key = answer_key(room, answer)
        folder = requests_dir(self.dirs)
        if folder is None:
            self._log("카톡봇 요청 폴더를 찾지 못해 피클1 답 알림을 보내지 못했어요 (%s)" % room.get("id", ""))
            return {"ok": False, "why": "no_dir"}
        return self._deliver("room", key, folder,
                             lambda f: self._file_name(f, room, answer),
                             lambda: {"cmd": "notify", "args": {"text": notify_text(room, answer)}, "id": key},
                             until=until)

    # ── 감시 알림(자동 감시 — 멈춘 작업방 · 연결 오류) ──
    def send_notice(self, text, key, until=None, kind=None):
        """알림 한 장을 씁니다 — 같은 key 는 한 번만(보낸 기록에 남김).

        돌려주는 값은 send() 와 같습니다: {'ok': True, 'file': …} · 건너뜀 {'ok': True, 'skipped': 'seen'} ·
        못 보냄 {'ok': False, 'why': 'empty' | 'no_dir' | 'write'} · 하루 한도 보류.
        출처(kind)를 주지 않으면 열쇠 접두사(watchdog: · briefing: · install:)로 가립니다."""
        body_text = str(text or "").strip()
        if not body_text:
            return {"ok": False, "why": "empty"}
        key = str(key or "notice")[:120]
        kind = notice_kind(key, kind)
        folder = requests_dir(self.dirs)
        if folder is None:
            self._log("카톡봇 요청 폴더를 찾지 못해 알림을 넣지 못했어요")
            return {"ok": False, "why": "no_dir"}
        return self._deliver(kind, key, folder,
                             lambda f: self._notice_name(f, key),
                             lambda: {"cmd": "notify", "args": {"text": body_text[:NOTICE_MAX]}, "id": key},
                             until=until)

    def _notice_name(self, folder, key):
        """`pickle1-notice-<열쇠>-<시각>.json` — 같은 초에 겹치면 뒤에 번호."""
        # 파일 이름은 앞 세 마디만 — 'watchdog:room:r1:<언제>-<차례>' → 'watchdog-room-r1'
        slug = BASE_NAME_RE.sub("", "-".join(str(key).split(":")[:3]))[:32] or "notice"
        base = "%s-%s-%s" % (NOTICE_HEAD, slug, _stamp())
        return self._available_name(folder, base)

    def _file_name(self, folder, room, answer):
        """`pickle1-<방>-<단계>-<시각>.json` — 같은 초에 겹치면 뒤에 번호."""
        room_id = BASE_NAME_RE.sub("", str(room.get("id") or "r"))[:16] or "r"
        step = str(answer.get("step") or 1)
        base = "%s-%s-%s-%s" % (NAME_HEAD, room_id, step, _stamp())
        return self._available_name(folder, base)

    def _available_name(self, folder, base):
        name = base + ".json"
        n = 2
        while any((folder / candidate).exists() for candidate in _request_names(name) + _result_names(name)):
            name = "%s-%d.json" % (base, n)
            n += 1
        self._sweep(folder)
        return name

    @staticmethod
    def _sweep(folder):
        """앞선 쓰기가 죽어 남은 .tmp 만 치웁니다(카톡봇은 .tmp 를 읽지 않음)."""
        cutoff = time.time() - LOCK_STALE
        try:
            for p in folder.glob(NAME_HEAD + "-*.json.tmp"):
                try:
                    if p.stat().st_mtime < cutoff:
                        p.unlink()
                except OSError:
                    continue
        except OSError:
            pass


def notice_file(data_dir, key):
    """보낸 기록(rooms-kakao-notify.json)에 남은 열쇠의 요청 파일 이름 — 모르면 ''."""
    try:
        with open(Path(data_dir) / "rooms-kakao-notify.json", encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return ""
    rec = doc.get(str(key)) if isinstance(doc, dict) else None
    if not isinstance(rec, dict):
        return ""
    name = str(rec.get("file") or "")
    return name if name.endswith(".json") else ""


def _unlink_quiet(path):
    """임시 요청 파일을 조용히 지웁니다 — 남아 있어도 카톡봇은 .tmp 를 읽지 않습니다."""
    try:
        Path(path).unlink()
    except OSError:
        pass


def _request_names(name):
    return name, name + ".inflight", Path(name).stem + ".inflight"


def _result_names(name):
    return Path(name).stem + ".result.json", name + ".result.json"


def notice_result(folder, name):
    """카톡봇이 요청 폴더에 남긴 결과를 읽습니다."""
    if folder is None or not isinstance(name, str) or not name or Path(name).name != name:
        return None
    base = Path(folder)
    for result_name in _result_names(name):
        try:
            doc = json.loads((base / result_name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict):
            return doc
    return None


def notice_pending(folder, name=""):
    """요청 폴더에 아직 처리되지 않은 알림 파일이 남아 있는지.

    이름을 알면 그 파일 하나만 봅니다(카톡봇은 하고 나서 요청 파일을 done 폴더로 옮깁니다).
    이름을 모르면 알림 요청 파일(pickle1-notice-*.json · .result.json 은 뺌)이 하나라도 남았으면 True.
    폴더를 확인하지 못하면 True — 확인하지 못했을 때는 아직 안 갔다고 봅니다."""
    if folder is None:
        return True
    try:
        base = Path(folder)
        if name:
            return any((base / candidate).exists() for candidate in _request_names(name))
        for p in base.glob(NOTICE_HEAD + "-*.json"):
            if not p.name.endswith(".result.json"):
                return True
        return False
    except OSError:
        return True


def send(data_dir, room, answer, dirs=None, log=None, until=None):
    """한 번 쓰기 — rooms.py 가 부르는 짧은 길."""
    return Notifier(data_dir, dirs=dirs, log=log).send(room, answer, until=until)


def bot_state(summary=None):
    """카톡봇이 지금 요청을 읽어 보낼 수 있는지 — 'on' · 'off' · 'unknown'.

    요청 파일만 넣어 두고 아직 카톡으로 가지 않은 알림을 '보냄'으로 적지 않으려고 씁니다.
    summary 를 주면 그것(scripts/kakaobot_status.py 의 요약)을 쓰고, 없거나 못 읽으면 'unknown' 입니다
    — 확실하지 않을 때는 보냈다고 적지 않는 쪽이 안전합니다.
    """
    doc = summary
    if doc is None:
        try:
            import kakaobot_status            # 같은 폴더 모듈(스크립트로 돌 때만)
            doc = kakaobot_status.summarize()
        except Exception:                     # noqa: BLE001 — 상태를 몰라도 알림은 그대로 넣습니다
            return "unknown"
    if not isinstance(doc, dict) or doc.get("found") is not True:
        return "off"
    if doc.get("paused"):
        return "off"                         # pause.json 으로 멈춘 봇은 읽지 않습니다
    state = doc.get("state")
    if state == "on":
        return "on"
    if state in ("off", "missing"):
        return "off"
    return "unknown"


def send_notice(data_dir, text, key, dirs=None, log=None, until=None, kind=None):
    """한 번 쓰기 — 자동 감시 · 브리핑 · 설치 후보가 부르는 짧은 길. 같은 key 는 한 번만.

    kind 를 주지 않으면 열쇠 접두사(watchdog: · briefing: · install:)로 출처를 가립니다."""
    return Notifier(data_dir, dirs=dirs, log=log).send_notice(text, key, until=until, kind=kind)
