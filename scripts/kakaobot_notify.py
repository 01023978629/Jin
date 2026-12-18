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

import hashlib
import json
import os
import re
import time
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
        못 보냄 {'ok': False, 'why': 'no_dir' | 'write'}. 오류를 밖으로 던지지 않습니다."""
        if not isinstance(room, dict) or not isinstance(answer, dict):
            return {"ok": False, "why": "bad"}
        if room.get("origin") != ORIGIN or answer.get("agent") != AGENT:
            return {"ok": False, "why": "not_kakao"}
        key = answer_key(room, answer)
        folder = requests_dir(self.dirs)
        previous = self._previous_result(key, folder)
        if previous is not None:
            return previous
        if folder is None:
            self._log("카톡봇 요청 폴더를 찾지 못해 피클1 답 알림을 보내지 못했어요 (%s)" % room.get("id", ""))
            return {"ok": False, "why": "no_dir"}
        name = self._file_name(folder, room, answer)
        path = folder / name
        body = {"cmd": "notify", "args": {"text": notify_text(room, answer)}, "id": key}
        if until:
            body["until"] = until
        try:
            tmp = folder / (name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(body, f, ensure_ascii=False)
                f.write("\n")
            os.replace(tmp, path)
        except OSError as e:
            self._log("카톡봇 요청 폴더에 쓰지 못해 피클1 답 알림을 보내지 못했어요 (%s: %s)" % (room.get("id", ""), e))
            return {"ok": False, "why": "write"}
        try:
            self._remember(key, path, until=until)
        except OSError as e:      # 파일은 썼는데 기록을 못 남김 — 다음에 또 쓸 수 있어 한 줄 남긴다
            self._log("카톡 알림 보낸 기록을 남기지 못했어요 (%s)" % e)
        return {"ok": True, "file": str(path)}

    # ── 감시 알림(자동 감시 — 멈춘 작업방 · 연결 오류) ──
    def send_notice(self, text, key, until=None):
        """알림 한 장을 씁니다 — 같은 key 는 한 번만(보낸 기록에 남김).

        돌려주는 값은 send() 와 같습니다: {'ok': True, 'file': …} · 건너뜀 {'ok': True, 'skipped': 'seen'} ·
        못 보냄 {'ok': False, 'why': 'empty' | 'no_dir' | 'write'}. 오류를 밖으로 던지지 않습니다.
        감시는 문제마다 key 를 새로 만들어(차례 번호를 붙여) 쿨다운이 지나면 다시 알릴 수 있습니다."""
        body_text = str(text or "").strip()
        if not body_text:
            return {"ok": False, "why": "empty"}
        key = str(key or "notice")[:120]
        folder = requests_dir(self.dirs)
        previous = self._previous_result(key, folder)
        if previous is not None:
            return previous
        if folder is None:
            self._log("카톡봇 요청 폴더를 찾지 못해 알림을 넣지 못했어요")
            return {"ok": False, "why": "no_dir"}
        name = self._notice_name(folder, key)
        path = folder / name
        body = {"cmd": "notify", "args": {"text": body_text[:NOTICE_MAX]}, "id": key}
        if until:
            body["until"] = until
        try:
            tmp = folder / (name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(body, f, ensure_ascii=False)
                f.write("\n")
            os.replace(tmp, path)
        except OSError as e:
            self._log("카톡봇 요청 폴더에 쓰지 못해 알림을 넣지 못했어요 (%s)" % e)
            return {"ok": False, "why": "write"}
        try:
            self._remember(key, path, until=until)
        except OSError as e:
            self._log("카톡 알림 보낸 기록을 남기지 못했어요 (%s)" % e)
        return {"ok": True, "file": str(path)}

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


def send_notice(data_dir, text, key, dirs=None, log=None, until=None):
    """한 번 쓰기 — 자동 감시(scripts/watchdog.py)가 부르는 짧은 길. 같은 key 는 한 번만."""
    return Notifier(data_dir, dirs=dirs, log=log).send_notice(text, key, until=until)
