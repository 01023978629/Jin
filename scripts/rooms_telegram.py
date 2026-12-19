#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""작업방 ↔ 텔레그램 중계 — 여러 휴대폰에서 작업방 요청을 받고, 답 · 승인 · 수정 요청을 보냅니다.

- PC 의 Jin 서버가 텔레그램 Bot API 에 '묻기만' 합니다(getUpdates long polling). Jin 을 인터넷에 열지 않습니다.
- 봇 토큰은 대표님이 Jin PC 화면에만 넣고 data/telegram.json 에 둡니다(.gitignore · 정적 서빙 막음 · API 로 돌려주지 않음).
- 휴대폰 연결은 PC 화면에 뜬 6자리 코드를 그 휴대폰 텔레그램에서 봇에게 `/start 코드` 로 보내야만 됩니다(10분).
  연결된 대화방이 아닌 곳에서 온 메시지 · 버튼은 무시합니다.
- 휴대폰마다 받을 에이전트(예: 피클2)와 승인 알림을 고릅니다.
  요청은 담당 에이전트를 고른 휴대폰으로, 승인 대기는 승인 알림을 켠 휴대폰으로 갑니다.
- 휴대폰에서: 요청 메시지에 '답장'으로 답을 보내고 [등록] → 작업방 답. 승인 메시지의 [승인] → 다음 단계.
  승인 메시지에 '답장'으로 글을 보내면 수정 요청. 명령 /목록 /요청 r1 /승인 r1 /수정 r1 내용 /도움.
- 새 작업방도 휴대폰에서 만듭니다 — `/새방 제목`(둘째 줄부터 요청 글) → 미리보기의 [만들기].
  PC 화면에서 그 휴대폰의 '새 작업방 만들기'를 켜 둔 때만 되고(기본 꺼짐), 자동 실행으로 만들기는 따로 켭니다.
- 작업방이 모든 단계를 마치면 '완료 알림 · 결과 받기'를 켠 휴대폰으로 알림과 마지막 답 앞부분이 갑니다.
  답 전체는 휴대폰에서 달라고 할 때만 보냅니다 — `/결과 r1`(단계는 `/결과 r1 2`) · [답 전체 받기] 버튼.
  긴 답은 메시지 몇 개씩 나눠 보내고 [이어서 받기]로 잇습니다. 휴대폰마다 PC 화면에서 끌 수 있습니다.
- 글은 텔레그램 서버를 거칩니다 — 요청에 고객 이름 · 동호수 · 전화번호를 넣지 않습니다.
  이 PC 에서만 다루는 작업방(pcOnly · 휴대폰 공기계 답장 초안처럼 손님 글이 든 방)은 어느 길로도 보내지 않습니다(PhoneSafeRooms).

표준 라이브러리만 씁니다. 네트워크는 api.telegram.org 한 곳뿐입니다.
"""

import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from rooms import AGENT_IDS, AGENT_NAME, CLI_AGENTS, DEFAULT_STEPS, KST, MAX_SHORT, RoomError, josa, now_iso

API_BASE = "https://api.telegram.org"
TOKEN_RE = re.compile(r"^\d{5,12}:[A-Za-z0-9_-]{30,50}$")
CHUNK = 3800                  # 텔레그램 메시지 한 개 4096자 — 머리글 자리를 남깁니다
MAX_CHATS = 8
MAP_KEEP = 600
DRAFT_MAX = 200_000
TG_MAX = 4096                 # 텔레그램 메시지 한 개의 최대 글자 수(UTF-16 단위)
APP_SPLIT_MIN = 3000          # 이보다 긴 조각은 텔레그램 앱이 긴 글 하나를 나눈 것으로 봅니다 (joiner)
PAIR_MINUTES = 10
DEFAULT_AGENTS = ["pickle2", "pickle3", "pickle4"]
# 한 휴대폰에만 해당하는 보내기 오류 — 400(대화방 없음) · 403(봇 차단 · 계정 없어짐) · 429(잠시 막힘).
# 이런 오류는 그 휴대폰만 쉬게 하고, 다른 휴대폰으로 보내기와 받기는 계속합니다.
CHAT_ERROR_CODES = (400, 403, 429)
HOLD_FIRST = 30               # 처음 쉬는 초 — 실패할 때마다 두 배
HOLD_MAX = 900
HOLD_RETRY_MAX = 3600         # 텔레그램이 기다리라고 한 시간은 이만큼까지 따릅니다
CMD_RE = re.compile(r"^/(\S+)(?:@\S+)?\s*(.*)$", re.S)

# ── 휴대폰에서 새 작업방 만들기 ──
NEW_CMDS = ("새방", "새작업방", "new", "newroom")
NEW_KEEP_MIN = 30             # 미리보기가 살아 있는 분 — 지나면 [만들기]가 듣지 않습니다
NEW_PER_HOUR = 12             # 한 휴대폰에서 한 시간에 만들 수 있는 작업방 수
NEW_PREVIEW = 300             # 미리보기에 보여 주는 요청 글 길이
NEW_BODY_MAX = 20_000         # 휴대폰에서 보내는 요청 글 상한(답장으로 이어 붙인 것까지)
NEW_RE = re.compile(r"^new:([0-9a-f]{8}):(go|auto|no)$")
OPT_RE = re.compile(r"^(단계|승인)\s*[:：]\s*(.*)$")
STEP_SPLIT_RE = re.compile(r"\s*(?:->|→|>|,)\s*")
APPROVAL_WORDS = {"단계마다": "each", "단계마다승인": "each", "매번": "each", "each": "each",
                  "자동": "auto", "자동진행": "auto", "auto": "auto"}
CREATE_OFF = ("이 휴대폰은 새 작업방 만들기가 꺼져 있어요. "
              "Jin PC 화면 [텔레그램]에서 이 휴대폰의 '새 작업방 만들기'를 켜 주세요.")
NEW_GONE = "지난 미리보기예요. /새방 제목 으로 다시 보내 주세요."

# ── 휴대폰에서 결과 받기 ──
RESULT_CMDS = ("결과", "result", "res")
RESULT_PARTS = 8              # 한 번에 보내는 메시지 수 — 더 긴 답은 [이어서 받기]를 눌러 이어 받습니다
RESULT_LIST = 10              # /결과 목록에 보여 주는 작업방 수
DONE_PREVIEW = 300            # 완료 알림에 싣는 마지막 답 앞부분 길이
DONE_KEEP_HOURS = 24          # 이보다 오래전에 끝난 작업방은 뒤늦게 알리지 않습니다
ONE_MESSAGE = 4000            # 머리글과 답을 한 메시지에 같이 실을 수 있는 길이(텔레그램 4096자)
RES_RE = re.compile(r"^res:([a-z][a-z0-9]{0,15}):([1-9]):([1-9]\d{0,3}):([0-9a-f]{6})$")
RESULTS_OFF = ("이 휴대폰은 결과 받기가 꺼져 있어요. "
               "Jin PC 화면 [텔레그램]에서 이 휴대폰의 '완료 알림 · 결과 받기'를 켜 주세요.")
RESULT_USAGE = "/결과 r1 또는 /결과 r1 2 (단계 번호) 꼴로 보내 주세요"


def _key(text):
    return re.sub(r"\s+", "", str(text or "")).lower()


AGENT_ALIAS = {}
for _a in AGENT_IDS:
    AGENT_ALIAS[_key(_a)] = _a
    AGENT_ALIAS[_key(AGENT_NAME[_a])] = _a
AGENT_ALIAS.setdefault("코덱스", "codex")          # 숫자 없이 쓰면 코덱스1
AGENT_ALIAS.setdefault("codex1", "codex")


def parse_steps(text):
    """'클로드 > 코덱스1' · '기획 클로드, 검토 코덱스2' → [{name, agent}]. 모르는 담당이면 RoomError."""
    items = [x for x in STEP_SPLIT_RE.split((text or "").strip()) if x]
    if not items:
        raise RoomError("bad_steps", "'단계:' 뒤에 담당을 적어 주세요 (예: 단계: 클로드 > 코덱스1)")
    out = []
    for item in items:
        words = item.replace("=", " ").split()
        agent, name = None, ""
        for n in (2, 1):                              # '코덱스 1' 처럼 띄어 쓴 이름도 받습니다
            if len(words) >= n:
                agent = AGENT_ALIAS.get(_key("".join(words[-n:])))
                if agent:
                    name = " ".join(words[:-n])
                    break
        if agent is None:
            raise RoomError("bad_agent", "모르는 담당이에요: %s\n쓸 수 있는 담당: %s"
                            % (item[:30], " · ".join(AGENT_NAME[a] for a in AGENT_IDS)))
        out.append({"name": name, "agent": agent})
    return out


def parse_new_room(arg):
    """`/새방` 뒤의 글을 나눕니다 — 첫 줄 제목, 바로 아랫줄들의 '단계:' · '승인:', 나머지는 요청 글."""
    lines = (arg or "").replace("\r\n", "\n").split("\n")
    title = " ".join(lines[0].split())
    steps, approval = None, "each"
    i = 1
    while i < len(lines):
        line = lines[i].strip()
        m = OPT_RE.match(line)
        if line and not m:
            break
        if m and m.group(1) == "단계":
            steps = parse_steps(m.group(2))
        elif m:
            approval = APPROVAL_WORDS.get(_key(m.group(2)))
            if approval is None:
                raise RoomError("bad_approval", "'승인:' 뒤에는 '단계마다' 나 '자동' 을 적어 주세요")
        i += 1
    return {"title": title, "request": "\n".join(lines[i:]).strip(), "steps": steps, "approval": approval}


def new_room_help():
    return ("새 작업방 만드는 법\n/새방 제목\n요청 글 (둘째 줄부터, 여러 줄도 돼요)\n\n"
            "제목 바로 아랫줄에 적으면 바꿀 수 있어요.\n"
            "단계: 클로드 > 코덱스1  (안 적으면 %s)\n"
            "승인: 자동  (안 적으면 단계마다 승인)\n\n"
            "미리보기가 오면 [만들기]를 눌러야 만들어져요.\n"
            "글은 텔레그램 서버를 거쳐요 — 고객 이름 · 동호수 · 전화번호는 넣지 마세요."
            % " → ".join("%s %s" % (s["name"], AGENT_NAME[s["agent"]]) for s in DEFAULT_STEPS))


class TelegramError(Exception):
    """code 는 텔레그램이 돌려준 오류 번호(400 · 403 · 429 …)입니다. 닿지 못했으면 None.
    retry_after 는 429 일 때 텔레그램이 기다리라고 한 초입니다."""

    def __init__(self, message="", code=None, retry_after=None):
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def http_transport(token):
    """실제 Bot API 호출기. 오류 글에 토큰이 섞이지 않게 합니다."""

    def call(method, params, timeout=30):
        url = "%s/bot%s/%s" % (API_BASE, token, method)
        data = json.dumps(params or {}).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as res:
                doc = json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                doc = json.loads(e.read().decode("utf-8"))
            except Exception:                         # noqa: BLE001
                raise TelegramError("텔레그램 HTTP %d" % e.code, e.code) from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise TelegramError("텔레그램에 닿지 못했습니다 (%s)" % type(e).__name__) from None
        if not isinstance(doc, dict):
            raise TelegramError("텔레그램 답을 읽지 못했습니다")
        if not doc.get("ok"):
            params = doc.get("parameters") if isinstance(doc.get("parameters"), dict) else {}
            raise TelegramError("텔레그램: %s" % str(doc.get("description") or "오류")[:120].replace(token, "***"),
                                _int(doc.get("error_code")), _int(params.get("retry_after")))
        return doc.get("result")

    return call


def _u16(text):
    """텔레그램이 세는 글자 수(UTF-16 단위) — 이모지처럼 기본 평면 밖의 글자는 둘로 셉니다."""
    return len(text) + sum(1 for ch in text if ch > "\uffff")


def _cut(line, size):
    """line 의 앞에서부터 텔레그램 길이 size 를 넘지 않는 만큼."""
    n = 0
    for i, ch in enumerate(line):
        n += 2 if ch > "\uffff" else 1
        if n > size:
            return line[:i] or line[:1]
    return line


def joiner(prev_len):
    """휴대폰에서 나눠 온 글 조각 사이에 넣을 것. prev_len 은 앞 조각의 길이(_u16)입니다.

    텔레그램 앱은 4096자가 넘는 글을 보낼 때 스스로 여러 메시지로 나눕니다. 그 조각 사이에 빈 줄을 넣으면
    문장 한가운데가 벌어지므로 —
      · 앞 조각이 딱 4096자: 글자 수로 끊은 것 → 아무것도 넣지 않고 그대로 붙입니다.
      · 앞 조각이 APP_SPLIT_MIN 자 이상: 앱이 줄 · 띄어쓰기 자리에서 나눈 것 → 줄바꿈 하나만 넣습니다.
      · 그보다 짧으면: 사람이 따로 보낸 답장 → 전처럼 빈 줄로 나눕니다."""
    if prev_len >= TG_MAX:
        return ""
    return "\n" if prev_len >= APP_SPLIT_MIN else "\n\n"


def join_parts(parts):
    """휴대폰이 답장으로 나눠 보낸 답 조각을 하나로 잇습니다 (joiner 규칙)."""
    out = ""
    for i, part in enumerate(parts):
        out += (joiner(_u16(parts[i - 1])) if i else "") + part
    return out


def chunks(text, size=CHUNK):
    """텔레그램 메시지 한 개에 들어가게 줄 단위로 나눕니다. 길이는 텔레그램처럼 UTF-16 단위로 셉니다."""
    text = text or ""
    out, cur, cur_n = [], "", 0
    for line in text.split("\n"):
        n = _u16(line)
        while n > size:
            if cur:
                out.append(cur)
                cur, cur_n = "", 0
            head = _cut(line, size)
            out.append(head)
            line = line[len(head):]
            n = _u16(line)
        if not cur:
            cur, cur_n = line, n
        elif cur_n + n + 1 > size:
            out.append(cur)
            cur, cur_n = line, n
        else:
            cur, cur_n = cur + "\n" + line, cur_n + n + 1
    if cur or not out:
        out.append(cur)
    return out


def _mask(chat_id):
    """화면에 보여 주는 이름표 — 대화방 id 끝 세 자리만."""
    s = str(chat_id)
    return "…" + s[-3:]


def _chat_key(chat_id):
    """화면이 돌려보내는 열쇠 — 끝 세 자리가 같은 휴대폰이 둘 있어도 서로 다른 값입니다."""
    return hashlib.sha1(("jin-chat-%s" % chat_id).encode("utf-8")).hexdigest()[:10]


def _results_on(chat):
    """완료 알림 · 결과 받기를 켠 휴대폰인지 — 이 기능 전에 연결한 휴대폰은 승인 알림 설정을 따릅니다."""
    val = chat.get("results")
    return val if type(val) is bool else bool(chat.get("approvals", True))


def _answer_tag(at):
    """버튼이 가리키는 답이 그 답 그대로인지 가리는 표 — 답이 온 때로 만듭니다(수정 요청 뒤 새 답이면 달라짐)."""
    return hashlib.sha1(("jin-answer-%s" % at).encode("utf-8")).hexdigest()[:6]


def _when(iso):
    """'2026-12-15T10:20:30+09:00' → '12-15 10:20'."""
    return str(iso or "")[5:16].replace("T", " ")


class PhoneSafeRooms:
    """텔레그램 쪽에서 보는 작업방 — 이 PC 에서만 다루는 방(pcOnly)은 없는 것처럼 둡니다.

    휴대폰 공기계(DroidPod) 답장 초안 방은 요청 글에 손님이 보낸 알림 글(이름 · 전화번호가 있을 수 있음)이 들어 있어서,
    요청 · 승인 대기 · 완료 알림 · /목록 · /결과 · 버튼 어느 길로도 텔레그램 서버를 거치게 하지 않습니다."""

    def __init__(self, store):
        self._store = store

    def __getattr__(self, name):
        return getattr(self._store, name)

    def _check(self, room_id):
        if self._store.pc_only(room_id):
            raise RoomError("not_found", "없는 작업방입니다: %s" % room_id, 404)

    def open_requests(self, agent=None):
        return [r for r in self._store.open_requests(agent) if not r.get("pcOnly")]

    def pending_reviews(self):
        return [r for r in self._store.pending_reviews() if not r.get("pcOnly")]

    def finished_rooms(self, since=""):
        return [r for r in self._store.finished_rooms(since) if not r.get("pcOnly")]

    def answered_rooms(self, limit=10):
        rooms = [r for r in self._store.answered_rooms(10_000) if not r.get("pcOnly")]
        return rooms[:max(1, int(limit))]

    def request_text(self, room_id, step_no):
        self._check(room_id)
        return self._store.request_text(room_id, step_no)

    def answer(self, room_id, step_no=None):
        self._check(room_id)
        return self._store.answer(room_id, step_no)

    def approve(self, room_id):
        self._check(room_id)
        return self._store.approve(room_id)

    def revise(self, room_id, text):
        self._check(room_id)
        return self._store.revise(room_id, text)

    def submit_answer(self, room_id, text, step_no=None, via="manual"):
        self._check(room_id)
        return self._store.submit_answer(room_id, text, step_no, via)


class TelegramRelay:
    def __init__(self, store, data_dir, transport_factory=None):
        self.store = PhoneSafeRooms(store)
        self.file = Path(data_dir) / "telegram.json"
        self.lock = threading.RLock()
        self.transport_factory = transport_factory or http_transport
        self._call = None
        self._token_seen = None
        self.last_error = ""
        self.last_ok = ""
        self.clock = time.monotonic
        self._hold = {}          # 보내기가 막힌 휴대폰 — {대화방 id: {until, fails, code}} (메모리에만 둡니다)
        self._notices = []       # 서버 로그에 한 번씩 남길 글
        self._events = []        # 서버 로그에 남길 일 — (제목, 덧붙임). 휴대폰에서 작업방을 만들었을 때
        self.auto_state = None   # 서버가 넣어 주는 함수 — {available, allowed} (자동 실행을 지금 쓸 수 있는지)

    # ── 설정 파일 ──
    def _load(self):
        try:
            with open(self.file, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            doc = {}
        if not isinstance(doc, dict):
            doc = {}
        for key, val in (("token", ""), ("bot", {}), ("chats", []), ("offset", 0), ("sent", {}),
                         ("msgmap", {}), ("drafts", {}), ("pair", {}), ("newrooms", {}), ("doneFrom", "")):
            doc.setdefault(key, val)
        return doc

    def _save(self, doc):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_name(self.file.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.file)

    def configured(self):
        return bool(self._load().get("token"))

    def _api(self, doc):
        token = doc.get("token") or ""
        if not token:
            raise TelegramError("봇 토큰이 없습니다")
        if self._call is None or self._token_seen != token:
            self._call = self.transport_factory(token)
            self._token_seen = token
        return self._call

    # ── 화면에서 부르는 것 ──
    def status(self):
        with self.lock:
            doc = self._load()
            pair = doc.get("pair") or {}
            pairing = None
            if pair.get("code") and pair.get("until", "") > now_iso():
                pairing = {"code": pair["code"], "until": pair["until"]}
            return {
                "configured": bool(doc.get("token")),
                "bot": (doc.get("bot") or {}).get("username", ""),
                "chats": [{"key": _chat_key(c["id"]), "mask": _mask(c["id"]),
                           "name": c.get("name", ""), "agents": c.get("agents", []),
                           "approvals": bool(c.get("approvals", True)), "pairedAt": c.get("pairedAt", ""),
                           "create": c.get("create") is True,
                           "createAuto": c.get("create") is True and c.get("createAuto") is True,
                           "results": _results_on(c),
                           "sendError": self._send_error(c["id"])}
                          for c in doc.get("chats", [])],
                "pairing": pairing,
                "lastError": self.last_error,
                "lastOkAt": self.last_ok,
                "agents": [{"id": a, "name": AGENT_NAME[a]} for a in AGENT_IDS],
            }

    def set_token(self, token):
        token = (token or "").strip()
        if not TOKEN_RE.match(token):
            raise RoomError("bad_token", "봇 토큰 꼴이 아닙니다 (BotFather 가 준 '숫자:글자' 전체)")
        call = self.transport_factory(token)
        try:
            me = call("getMe", {}, 15)
        except TelegramError as e:
            raise RoomError("telegram_failed", "토큰을 확인하지 못했습니다 — %s" % e, 502)
        with self.lock:
            doc = self._load()
            if doc.get("token") != token:
                # 봇이 바뀌면 보낸 기록을 비우므로, 그 전에 끝난 작업방을 다시 알리지 않게 기준 때도 새로 잡습니다.
                doc.update({"offset": 0, "sent": {}, "msgmap": {}, "drafts": {}, "newrooms": {}, "doneFrom": now_iso()})
                self._hold.clear()
            doc["token"] = token
            doc["bot"] = {"username": (me or {}).get("username", ""), "id": (me or {}).get("id")}
            self._save(doc)
            self._call, self._token_seen = call, token
        self.last_error = ""
        return self.status()

    def clear_token(self):
        with self.lock:
            doc = self._load()
            doc.update({"token": "", "bot": {}, "offset": 0, "sent": {}, "msgmap": {}, "drafts": {}, "pair": {},
                        "newrooms": {}, "doneFrom": ""})
            self._save(doc)
            self._call = self._token_seen = None
            self._hold.clear()
        return self.status()

    def start_pairing(self):
        with self.lock:
            doc = self._load()
            if not doc.get("token"):
                raise RoomError("no_token", "먼저 봇 토큰을 넣어 주세요", 409)
            if len(doc.get("chats", [])) >= MAX_CHATS:
                raise RoomError("too_many", "휴대폰은 %d대까지 연결합니다" % MAX_CHATS, 409)
            code = "%06d" % secrets.randbelow(1_000_000)
            until = (datetime.now(KST) + timedelta(minutes=PAIR_MINUTES)).isoformat(timespec="seconds")
            doc["pair"] = {"code": code, "until": until}
            self._save(doc)
        return self.status()

    def _chat_by_key(self, doc, key):
        for c in doc.get("chats", []):
            if _chat_key(c["id"]) == key:
                return c
        raise RoomError("not_found", "연결된 휴대폰이 아닙니다", 404)

    def update_chat(self, key, agents=None, approvals=None, name=None, create=None, create_auto=None, results=None):
        """create 는 이 휴대폰에서 새 작업방 만들기, create_auto 는 자동 실행으로 만들기까지 허용 — 둘 다 기본 꺼짐.
        results 는 작업방 완료 알림과 답 전체 받기(/결과)입니다."""
        for flag in (create, create_auto):
            if flag is not None and type(flag) is not bool:
                raise RoomError("bad_create", "새 작업방 만들기 값은 true 또는 false 여야 합니다")
        if results is not None and type(results) is not bool:
            raise RoomError("bad_results", "완료 알림 · 결과 받기 값은 true 또는 false 여야 합니다")
        with self.lock:
            doc = self._load()
            chat = self._chat_by_key(doc, key)
            if type(chat.get("results")) is not bool:
                chat["results"] = _results_on(chat)   # 승인 알림을 바꿔도 결과 받기가 따라 바뀌지 않게 적어 둡니다
            if results is not None:
                if results and chat["results"] is not True:
                    chat["resultsFrom"] = now_iso()   # 켜기 전에 끝난 작업방을 뒤늦게 몰아 보내지 않습니다
                chat["results"] = results
            if create is not None:
                chat["create"] = create
                if not create:                        # 끄면 자동 실행 허용과 보던 미리보기도 같이 지웁니다
                    chat["createAuto"] = False
                    doc["newrooms"].pop(str(chat["id"]), None)
            if create_auto is not None:
                if create_auto and chat.get("create") is not True:
                    raise RoomError("create_off", "먼저 이 휴대폰의 새 작업방 만들기를 켜 주세요", 409)
                chat["createAuto"] = create_auto
            if agents is not None:
                if not isinstance(agents, list) or any(a not in AGENT_IDS for a in agents):
                    raise RoomError("bad_agent", "에이전트 id 를 확인해 주세요")
                chat["agents"] = [a for a in AGENT_IDS if a in agents]
            if approvals is not None:
                chat["approvals"] = bool(approvals)
            if name is not None:
                chat["name"] = " ".join(str(name).split())[:30]
            self._save(doc)
        return self.status()

    def remove_chat(self, key):
        with self.lock:
            doc = self._load()
            chat = self._chat_by_key(doc, key)
            doc["chats"] = [c for c in doc["chats"] if c is not chat]
            doc["newrooms"].pop(str(chat["id"]), None)
            self._save(doc)
            self._hold.pop(str(chat["id"]), None)
        return self.status()

    # ── 보내기 ──
    def _send(self, doc, chat_id, text, buttons=None, reply_to=None):
        params = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
        if buttons:
            # (글, 값) 목록이면 한 줄, 그런 목록의 목록이면 여러 줄입니다.
            rows = buttons if isinstance(buttons[0], list) else [buttons]
            params["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row]
                                                          for row in rows]}
        if reply_to:
            params["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        res = self._api(doc)("sendMessage", params, 20)
        self._hold.pop(str(chat_id), None)           # 보내졌으면 그 휴대폰은 다시 정상입니다
        return (res or {}).get("message_id")

    # ── 한 휴대폰만 막혔을 때 ──
    def _held(self, chat_id):
        hold = self._hold.get(str(chat_id))
        return bool(hold) and self.clock() < hold["until"]

    def _send_failed(self, chat_id, error, prior=None):
        """한 휴대폰으로 보내기가 실패했을 때 부릅니다.

        그 휴대폰에만 해당하는 오류면 그 휴대폰을 잠시 쉬게 하고 True 를 돌려줍니다(다른 휴대폰 · 받기는 계속).
        토큰 · 네트워크처럼 모두에게 해당하는 오류면 False — 부른 쪽이 그대로 올려 보냅니다.
        prior 는 보내기 전의 쉬는 기록입니다 — 머리글만 가고 본문이 막히는 일이 되풀이돼도 쉬는 시간이 늘게 합니다."""
        if error.code not in CHAT_ERROR_CODES:
            return False
        key = str(chat_id)
        hold = dict(prior or self._hold.get(key) or {"fails": 0})
        hold["fails"] += 1
        if error.retry_after and error.retry_after > 0:
            wait = min(error.retry_after + 1, HOLD_RETRY_MAX)
        else:
            wait = min(HOLD_FIRST * 2 ** min(hold["fails"] - 1, 10), HOLD_MAX)
        hold.update({"until": self.clock() + wait, "code": error.code})
        self._hold[key] = hold
        if hold["fails"] == 1:
            self._notices.append("휴대폰 %s 로 보내지 못했습니다(텔레그램 %d) — 다른 휴대폰으로 보내기와 받기는 계속합니다"
                                 % (_mask(chat_id), error.code))
        return True

    def _send_error(self, chat_id):
        """화면에 보여 줄 한 줄 — 그 휴대폰으로 보내기가 막혀 있을 때만."""
        hold = self._hold.get(str(chat_id))
        if not hold:
            return ""
        if hold["code"] == 429:
            return "텔레그램이 보내기를 잠시 막았어요. 조금 뒤 다시 보냅니다." if self.clock() < hold["until"] else ""
        if hold["code"] == 403:
            return "이 휴대폰에서 봇이 차단됐거나 대화가 지워졌어요. 그 휴대폰 텔레그램에서 봇에게 /start 를 보내 주세요."
        return "이 휴대폰으로 보내지 못했어요. 계속되면 연결을 지우고 다시 연결해 주세요."

    def take_notices(self):
        with self.lock:
            notes, self._notices = self._notices, []
        return notes

    def take_events(self):
        with self.lock:
            events, self._events = self._events, []
        return events

    def _remember(self, doc, chat_id, msg_id, key):
        if msg_id is None:
            return
        doc["msgmap"]["%s:%s" % (chat_id, msg_id)] = key
        if len(doc["msgmap"]) > MAP_KEEP:
            for k in list(doc["msgmap"])[: len(doc["msgmap"]) - MAP_KEEP]:
                doc["msgmap"].pop(k, None)

    def _send_request(self, doc, chat, req):
        body = self.store.request_text(req["room"], req["step"])
        parts = chunks(body)
        head = ("📮 작업방 요청 %s · %d단계 %s · 담당 %s\n「%s」\n아래 글을 %s 에 붙여 넣고, 받은 답을 이 메시지에 '답장'으로 보내 주세요.%s"
                % (req["room"], req["step"], req["stepName"], req["agentName"], req["title"], req["agentName"],
                   " (%d개로 나눠 보냄)" % len(parts) if len(parts) > 1 else ""))
        key = "w:%s:%d" % (req["room"], req["step"])
        self._remember(doc, chat["id"], self._send(doc, chat["id"], head), key)
        for i, part in enumerate(parts, 1):
            text = ("(%d/%d)\n" % (i, len(parts)) if len(parts) > 1 else "") + part
            self._remember(doc, chat["id"], self._send(doc, chat["id"], text), key)

    def _send_review(self, doc, chat, rv):
        key = "r:%s:%d" % (rv["room"], rv["step"])
        cut = rv["length"] > len(rv["preview"])
        text = ("✅ 승인 대기 %s · %d단계 %s (%s)\n「%s」\n\n%s%s\n\n[승인]을 누르면 %s. 고칠 점은 이 메시지에 '답장'으로 보내면 수정 요청이 돼요."
                % (rv["room"], rv["step"], rv["stepName"], rv["agentName"], rv["title"], rv["preview"],
                   "… (모두 %s자)" % format(rv["length"], ",") if cut else "",
                   "작업을 마쳐요" if rv["last"] else "다음 단계로 넘어가요"))
        rows = [[("승인 · 다음 단계" if not rv["last"] else "승인 · 마치기", "apv:%s:%d" % (rv["room"], rv["step"]))]]
        if cut and _results_on(chat):                 # 잘린 답은 휴대폰에서 달라고 할 때 전체를 보냅니다
            rows.append([("답 전체 보기", "res:%s:%d:1:%s" % (rv["room"], rv["step"], _answer_tag(rv["answerAt"])))])
        msg = self._send(doc, chat["id"], text, rows)
        self._remember(doc, chat["id"], msg, key)

    def _done_since(self, doc):
        """완료 알림을 보낼 가장 이른 때 — 이 기능을 처음 쓴 때(그 전에 끝난 작업방은 알리지 않음)와
        DONE_KEEP_HOURS 시간 전 가운데 늦은 쪽."""
        if not doc.get("doneFrom"):
            doc["doneFrom"] = now_iso()
        oldest = (datetime.now(KST) - timedelta(hours=DONE_KEEP_HOURS)).isoformat(timespec="seconds")
        return max(doc["doneFrom"], oldest)

    def _send_done(self, doc, chat, fin):
        """작업방이 모든 단계를 마쳤다는 알림 — 마지막 답 앞부분만 싣고, 전체는 달라고 할 때 보냅니다."""
        lines = ["🏁 %s 「%s」 작업을 마쳤어요 (%d단계)." % (fin["room"], fin["title"], fin["steps"])]
        buttons = None
        if fin["length"]:
            cut = fin["length"] > DONE_PREVIEW
            lines += ["", "마지막 답 — %d단계 %s (%s) · %s자" % (fin["step"], fin["stepName"], fin["agentName"],
                                                          format(fin["length"], ",")),
                      fin["preview"][:DONE_PREVIEW] + ("…" if cut else "")]
            if cut:
                buttons = [("답 전체 받기", "res:%s:%d:1:%s" % (fin["room"], fin["step"], _answer_tag(fin["answerAt"])))]
            if cut or fin["steps"] > 1:
                lines += ["", "/결과 %s 로 답 전체를, /결과 %s 1 처럼 단계 번호를 붙이면 그 단계 답을 받아요."
                          % (fin["room"], fin["room"])]
        self._send(doc, chat["id"], "\n".join(lines), buttons)

    def sync_outbox(self):
        """새로 답을 기다리는 요청 · 새 승인 대기 · 새로 마친 작업방을 연결된 휴대폰에 보냅니다. 보낸 개수를 돌려줍니다."""
        n = 0
        with self.lock:
            doc = self._load()
            if not doc.get("token") or not doc.get("chats"):
                return 0
            for req in self.store.open_requests():
                if req.get("paused"):
                    continue
                for chat in doc["chats"]:
                    if req["agent"] not in chat.get("agents", []) or self._held(chat["id"]):
                        continue
                    mark = "w|%s|%s|%s|%s" % (chat["id"], req["room"], req["step"], req.get("startedAt", ""))
                    if mark in doc["sent"]:
                        continue
                    doc["sent"][mark] = now_iso()
                    self._save(doc)                  # 보내다 죽어도 두 번 보내지 않게 먼저 적습니다
                    prior = self._hold.get(str(chat["id"]))
                    try:
                        self._send_request(doc, chat, req)
                    except TelegramError as e:
                        doc["sent"].pop(mark, None)   # 못 보냈으면 다음에 다시
                        self._save(doc)
                        if not self._send_failed(chat["id"], e, prior):
                            raise
                        continue                      # 이 휴대폰만 쉬고 다른 휴대폰으로는 계속 보냅니다
                    except RoomError:
                        # 그사이 단계가 닫혔습니다(답 · 승인 · 중단) — 표시를 지우고 다음 요청으로 넘어갑니다.
                        doc["sent"].pop(mark, None)
                        self._save(doc)
                        continue
                    n += 1
            for rv in self.store.pending_reviews():
                for chat in doc["chats"]:
                    if not chat.get("approvals", True) or self._held(chat["id"]):
                        continue
                    mark = "r|%s|%s|%s|%s" % (chat["id"], rv["room"], rv["step"], rv.get("answerAt", ""))
                    if mark in doc["sent"]:
                        continue
                    doc["sent"][mark] = now_iso()
                    self._save(doc)
                    prior = self._hold.get(str(chat["id"]))
                    try:
                        self._send_review(doc, chat, rv)
                    except TelegramError as e:
                        doc["sent"].pop(mark, None)   # 못 보냈으면 다음에 다시
                        self._save(doc)
                        if not self._send_failed(chat["id"], e, prior):
                            raise
                        continue
                    n += 1
            for fin in self.store.finished_rooms(self._done_since(doc)):
                for chat in doc["chats"]:
                    # 그 휴대폰을 연결하기 전 · 결과 받기를 켜기 전에 끝난 방은 알리지 않습니다.
                    if (not _results_on(chat) or self._held(chat["id"])
                            or fin["doneAt"] < max(chat.get("pairedAt") or "", chat.get("resultsFrom") or "")):
                        continue
                    mark = "d|%s|%s|%s" % (chat["id"], fin["room"], fin["doneAt"])
                    if mark in doc["sent"]:
                        continue
                    doc["sent"][mark] = now_iso()
                    self._save(doc)
                    prior = self._hold.get(str(chat["id"]))
                    try:
                        self._send_done(doc, chat, fin)
                    except TelegramError as e:
                        doc["sent"].pop(mark, None)   # 못 보냈으면 다음에 다시
                        self._save(doc)
                        if not self._send_failed(chat["id"], e, prior):
                            raise
                        continue
                    n += 1
            if len(doc["sent"]) > MAP_KEEP:
                for k in sorted(doc["sent"], key=lambda k: doc["sent"][k])[: len(doc["sent"]) - MAP_KEEP]:
                    doc["sent"].pop(k, None)
            self._save(doc)
        return n

    # ── 받기 ──
    def poll(self, timeout=10):
        with self.lock:
            doc = self._load()
            offset = int(doc.get("offset") or 0)
            call = self._api(doc)
        updates = call("getUpdates", {"offset": offset, "timeout": timeout,
                                      "allowed_updates": ["message", "callback_query"]}, timeout + 15) or []
        handled = 0
        first_error = None
        for upd in updates:
            with self.lock:
                doc = self._load()
                doc["offset"] = max(int(doc.get("offset") or 0), int(upd.get("update_id", 0)) + 1)
                try:
                    if "callback_query" in upd:
                        self._on_callback(doc, upd["callback_query"])
                    elif "message" in upd:
                        self._on_message(doc, upd["message"])
                    handled += 1
                except TelegramError as e:
                    # 답장 보내기가 실패해도 이 메시지는 처리한 것으로 남깁니다.
                    # (남기지 않으면 텔레그램이 같은 메시지를 다시 보내 같은 답이 두 번 들어갑니다)
                    first_error = first_error or e
                except RoomError as e:
                    note = "⚠️ " + e.message
                    chat_id = ((upd.get("message") or {}).get("chat") or {}).get("id") or \
                        (((upd.get("callback_query") or {}).get("message") or {}).get("chat") or {}).get("id")
                    try:
                        if chat_id and self._paired(doc, chat_id):
                            self._send(doc, chat_id, note)
                    except TelegramError as send_error:
                        first_error = first_error or send_error
                self._save(doc)             # 처리 결과와 offset 을 같이 남깁니다
        if first_error is not None:
            raise first_error               # 쉬는 시간은 부르는 쪽(run_forever)이 정합니다
        self.last_ok = now_iso()
        self.last_error = ""
        return handled

    def step(self, timeout=10):
        self.sync_outbox()
        n = self.poll(timeout)
        if n:
            self.sync_outbox()
        return n

    @staticmethod
    def _paired(doc, chat_id):
        return next((c for c in doc.get("chats", []) if c["id"] == chat_id), None)

    def _on_message(self, doc, msg):
        chat_id = (msg.get("chat") or {}).get("id")
        text = (msg.get("text") or "").strip()
        if chat_id is None or not text:
            return
        chat = self._paired(doc, chat_id)
        m = CMD_RE.match(text)
        cmd, arg = (m.group(1).lower(), m.group(2).strip()) if m else ("", "")
        if chat is None:
            pair = doc.get("pair") or {}
            if (cmd == "start" and pair.get("code") and arg == pair["code"] and pair.get("until", "") > now_iso()
                    and (msg.get("chat") or {}).get("type") == "private"):
                who = msg.get("chat") or {}
                name = " ".join(x for x in (who.get("first_name"), who.get("last_name")) if x) or who.get("username") or "휴대폰"
                doc["chats"].append({"id": chat_id, "name": name[:30], "agents": list(DEFAULT_AGENTS),
                                     "approvals": True, "create": False, "createAuto": False, "results": True,
                                     "pairedAt": now_iso()})
                doc["pair"] = {}
                self._send(doc, chat_id, "연결됐어요. 이 휴대폰으로 %s 요청과 승인 알림, 작업방 완료 알림이 와요. 받을 에이전트와 알림은 Jin PC 화면에서 바꿀 수 있어요.\n/도움 으로 쓰는 법을 볼 수 있어요."
                           % "·".join(AGENT_NAME[a] for a in DEFAULT_AGENTS))
            return                                   # 연결 안 된 대화방은 무시
        reply = msg.get("reply_to_message") or {}
        if reply and not text.startswith("/"):
            key = doc["msgmap"].get("%s:%s" % (chat_id, reply.get("message_id")))
            if not key:
                self._send(doc, chat_id, "어느 요청에 대한 답인지 모르겠어요. 작업방 요청이나 승인 메시지에 '답장'으로 보내 주세요.")
                return
            kind, room, step = key.split(":")
            step = int(step)
            if kind == "n":                          # 새 작업방 미리보기에 답장 — 요청 글을 이어 붙입니다
                return self._append_new(doc, chat, room, text, msg.get("message_id"))
            if kind == "w":
                return self._add_draft(doc, chat_id, room, step, text, msg.get("message_id"))
            if kind == "r":
                self.store.revise(room, text)
                self._send(doc, chat_id, "✏️ %s %d단계에 수정 요청을 넣었어요. 같은 담당에게 다시 요청이 가요." % (room, step))
                return
        if cmd in ("help", "도움", "start"):
            self._send(doc, chat_id, "쓰는 법\n· 요청 메시지에 '답장'으로 답 보내기 → [등록]\n· 승인 메시지 [승인] 또는 '답장'으로 수정 요청\n"
                                     "· /목록 — 답 기다리는 요청 · 승인 대기\n· /요청 r1 — 그 방 요청 다시 받기\n"
                                     "· /승인 r1 · /수정 r1 고칠 점\n"
                                     "· /결과 — 답을 받은 작업방 · /결과 r1 — 그 방의 답 전체 (단계는 /결과 r1 2)\n"
                                     "· /새방 제목 — 새 작업방 만들기 (PC 화면에서 이 휴대폰에 켜 둔 때만)")
            return
        if cmd in NEW_CMDS:
            return self._new_room(doc, chat, arg, msg.get("message_id"), _u16(text))
        if cmd in RESULT_CMDS:
            return self._result_cmd(doc, chat, arg)
        if cmd in ("목록", "list"):
            reqs = self.store.open_requests()
            revs = self.store.pending_reviews()
            lines = ["📋 답 기다리는 요청 %d · 승인 대기 %d" % (len(reqs), len(revs))]
            lines += ["· %s %d단계 %s — %s「%s」%s" % (r["room"], r["step"], r["stepName"], r["agentName"], r["title"],
                                                   " (일시 정지)" if r.get("paused") else "") for r in reqs]
            lines += ["· ✅ %s %d단계 %s — %s「%s」" % (r["room"], r["step"], r["stepName"], r["agentName"], r["title"]) for r in revs]
            self._send(doc, chat_id, "\n".join(lines))
            return
        if cmd in ("요청", "req"):
            req = next((r for r in self.store.open_requests() if r["room"] == arg.split(" ")[0]), None)
            if req is None:
                raise RoomError("not_waiting", "그 작업방은 지금 답을 기다리지 않아요")
            self._send_request(doc, chat, req)
            return
        if cmd in ("승인", "approve"):
            room = self.store.approve(arg.split(" ")[0])
            self._send(doc, chat_id, "✅ 승인했어요 — %s" % (room["statusLabel"]))
            return
        if cmd in ("수정", "revise"):
            parts = arg.split(None, 1)
            if len(parts) < 2:
                raise RoomError("bad_command", "/수정 r1 고칠 점 꼴로 보내 주세요")
            self.store.revise(parts[0], parts[1])
            self._send(doc, chat_id, "✏️ 수정 요청을 넣었어요.")
            return
        if text.startswith("/"):
            self._send(doc, chat_id, "모르는 명령이에요. /도움")
            return
        self._send(doc, chat_id, "어느 요청에 대한 답인지 모르겠어요. 작업방 요청 메시지에 '답장'으로 보내 주세요."
                   + (" 새 작업방은 /새방 제목 으로 만들어요." if chat.get("create") is True else ""))

    # ── 새 작업방 만들기 ──
    def _auto_ready(self):
        """자동 실행을 지금 쓸 수 있는지 — (쓸 수 있음, 못 쓰는 까닭). 서버가 알려 주지 않으면 못 씁니다."""
        try:
            st = self.auto_state() if self.auto_state else None
        except Exception:                             # noqa: BLE001
            st = None
        if not isinstance(st, dict) or st.get("available") is not True:
            return False, "이 PC 의 Jin 에서 자동 실행이 돌고 있지 않아요"
        if st.get("allowed") is not True:
            return False, "PC 설정의 '실제 AI 실행 허용'이 꺼져 있어요"
        return True, ""

    def _new_draft(self, doc, chat_id, nonce):
        """그 휴대폰의 살아 있는 미리보기 — 번호가 다르거나 시간이 지났으면 None."""
        draft = doc["newrooms"].get(str(chat_id))
        if not isinstance(draft, dict) or draft.get("nonce") != nonce:
            return None
        oldest = (datetime.now(KST) - timedelta(minutes=NEW_KEEP_MIN)).isoformat(timespec="seconds")
        if draft.get("at", "") < oldest:
            doc["newrooms"].pop(str(chat_id), None)
            return None
        return draft

    def _new_room(self, doc, chat, arg, msg_id, whole_len=0):
        chat_id = chat["id"]
        if chat.get("create") is not True:
            self._send(doc, chat_id, CREATE_OFF)
            return
        if not arg.strip():
            self._send(doc, chat_id, new_room_help())
            return
        spec = parse_new_room(arg)
        title, request, steps = self.store.check_room(spec["title"], spec["request"], spec["steps"], spec["approval"])
        if len(request) > NEW_BODY_MAX:
            raise RoomError("too_long", "요청 글이 너무 길어요 (%d자까지)" % NEW_BODY_MAX)
        doc["newrooms"][str(chat_id)] = {
            "nonce": secrets.token_hex(4), "title": title, "request": request,
            "steps": [{"name": s["name"], "agent": s["agent"]} for s in steps],
            "approval": spec["approval"], "at": now_iso(), "lastLen": whole_len}
        self._send_new_preview(doc, chat, msg_id)

    def _append_new(self, doc, chat, nonce, text, msg_id):
        chat_id = chat["id"]
        if chat.get("create") is not True:
            self._send(doc, chat_id, CREATE_OFF)
            return
        draft = self._new_draft(doc, chat_id, nonce)
        if draft is None:
            self._send(doc, chat_id, NEW_GONE)
            return
        request = (draft["request"] + joiner(draft.get("lastLen", 0)) + text) if draft["request"] else text
        if len(request) > NEW_BODY_MAX:
            raise RoomError("too_long", "요청 글이 너무 길어요 (%d자까지)" % NEW_BODY_MAX)
        draft["request"] = request
        draft["lastLen"] = _u16(text)
        draft["at"] = now_iso()
        self._send_new_preview(doc, chat, msg_id)

    def _send_new_preview(self, doc, chat, reply_to=None):
        chat_id = chat["id"]
        draft = doc["newrooms"][str(chat_id)]
        nonce, req = draft["nonce"], draft["request"]
        lines = ["🆕 새 작업방을 만들까요?", "「%s」" % draft["title"]]
        if req:
            lines.append("요청: %s%s" % (req[:NEW_PREVIEW], "… (모두 %d자)" % len(req) if len(req) > NEW_PREVIEW else ""))
        else:
            lines.append("요청: (제목과 같아요)")
        lines.append("단계: " + " → ".join("%s(%s)" % (s["name"], AGENT_NAME[s["agent"]]) for s in draft["steps"]))
        lines.append("승인: " + ("단계마다 승인" if draft["approval"] == "each" else "자동 진행"))
        rows = [[("만들기", "new:%s:go" % nonce)]]
        if chat.get("createAuto") is True and any(s["agent"] in CLI_AGENTS for s in draft["steps"]):
            ready, why = self._auto_ready()
            if ready:
                rows.append([("자동 실행으로 만들기", "new:%s:auto" % nonce)])
                if any(s["agent"] == "muse" for s in draft["steps"]):
                    lines.append("자동 실행: Jin 이 뮤즈를 직접 실행하면 요금이 발생할 수 있어요. 클로드 · 코덱스는 구독 사용량을 써요.")
                else:
                    lines.append("자동 실행: [자동 실행으로 만들기]를 누르면 클로드 · 코덱스 단계를 Jin 이 직접 실행해요(구독 사용량을 써요).")
            else:
                lines.append("자동 실행: 지금은 쓸 수 없어요 — %s." % why)
        rows.append([("취소", "new:%s:no" % nonce)])
        lines.append("")
        lines.append("요청 글을 더 붙이려면 이 메시지에 '답장'으로 보내요. %d분 안에 [만들기]를 눌러야 만들어져요." % NEW_KEEP_MIN)
        msg = self._send(doc, chat_id, "\n".join(lines), rows, reply_to=reply_to)
        self._remember(doc, chat_id, msg, "n:%s:0" % nonce)

    def _on_new_button(self, doc, chat, nonce, act):
        """새 작업방 미리보기의 버튼 — 버튼 위에 잠깐 뜨는 글을 돌려줍니다."""
        chat_id = chat["id"]
        draft = self._new_draft(doc, chat_id, nonce)
        if draft is None:
            return NEW_GONE
        if act == "no":
            doc["newrooms"].pop(str(chat_id), None)
            self._send(doc, chat_id, "🗑 새 작업방 「%s」 만들기를 그만뒀어요." % draft["title"])
            return "그만뒀어요"
        if chat.get("create") is not True:
            return CREATE_OFF
        auto = act == "auto"
        if auto:
            if chat.get("createAuto") is not True:
                return "이 휴대폰은 자동 실행으로 만들기가 꺼져 있어요. [만들기]로는 만들 수 있어요."
            ready, why = self._auto_ready()
            if not ready:
                return "지금은 자동 실행을 쓸 수 없어요 — %s. [만들기]로는 만들 수 있어요." % why
        hour_ago = (datetime.now(KST) - timedelta(hours=1)).isoformat(timespec="seconds")
        made = [t for t in chat.get("made", []) if isinstance(t, str) and t > hour_ago]
        if len(made) >= NEW_PER_HOUR:
            return "한 휴대폰에서 한 시간에 %d개까지 만들 수 있어요. 조금 뒤에 다시 눌러 주세요." % NEW_PER_HOUR
        name = chat.get("name") or ""
        # 이름을 따로 짓지 않은 휴대폰(이름이 '휴대폰')은 끝 세 자리로 적습니다 — '휴대폰 휴대폰'이 되지 않게.
        origin = ("텔레그램 휴대폰 %s" % (_mask(chat_id) if name in ("", "휴대폰") else name))[:MAX_SHORT]
        view = self.store.create_room(draft["title"], draft["request"], draft["steps"], draft["approval"],
                                      new_card=True, auto_run=auto, origin=origin)
        doc["newrooms"].pop(str(chat_id), None)
        chat["made"] = made + [now_iso()]
        self._events.append(("작업방 만들기 · " + view["title"], "텔레그램 휴대폰 %s%s" % (
            _mask(chat_id), " · 자동 실행" if auto else "")))
        first = view["steps"][0]
        if auto and first["agent"] in CLI_AGENTS:
            then = "Jin 이 %s 직접 불러요." % josa(first["agentName"], "을", "를")
        elif first["agent"] in chat.get("agents", []):
            then = "곧 이 휴대폰으로 요청 글이 와요."
        else:
            then = "%s 의 답을 기다려요. /목록 으로 볼 수 있어요." % first["agentName"]
        self._send(doc, chat_id, "🆕 %s 「%s」 작업방을 만들었어요 (%s%s).\n1단계 %s — 담당 %s\n%s" % (
            view["id"], view["title"], "단계마다 승인" if view["approval"] == "each" else "자동 진행",
            " · 자동 실행" if view["autoRun"] else "", first["name"], first["agentName"], then))
        return "만들었어요"

    # ── 결과 받기 ──
    def _result_cmd(self, doc, chat, arg):
        """`/결과` — 답을 받은 작업방 목록. `/결과 r1` — 그 방에 가장 늦게 온 답 전체. `/결과 r1 2` — 2단계 답."""
        chat_id = chat["id"]
        if not _results_on(chat):
            self._send(doc, chat_id, RESULTS_OFF)
            return
        words = arg.split()
        if not words:
            rooms = self.store.answered_rooms(RESULT_LIST)
            if not rooms:
                self._send(doc, chat_id, "📄 아직 답을 받은 작업방이 없어요.")
                return
            lines = ["📄 답을 받은 작업방 (늦게 온 순서로 %d개)" % len(rooms)]
            lines += ["· %s 「%s」 — %s" % (r["room"], r["title"], r["statusLabel"]) for r in rooms]
            lines += ["", "/결과 %s — 그 방에 가장 늦게 온 답 전체\n/결과 %s 2 — 그 방의 2단계 답"
                      % (rooms[0]["room"], rooms[0]["room"])]
            self._send(doc, chat_id, "\n".join(lines))
            return
        room = words[0].lower()
        if room.isascii() and room.isdigit():         # '/결과 3' 처럼 번호만 적어도 받습니다
            room = "r" + room
        step = None
        if len(words) > 1:
            if len(words) > 2 or not re.match(r"^[1-9]$", words[1]):
                raise RoomError("bad_command", RESULT_USAGE)
            step = int(words[1])
        self._send_answer(doc, chat, self.store.answer(room, step))

    def _send_answer(self, doc, chat, ans, start=1):
        """받은 답 하나를 통째로 보냅니다 — 한 번에 RESULT_PARTS 개까지, 남으면 [이어서 받기]. 보낸 조각 수를 돌려줍니다."""
        chat_id = chat["id"]
        parts = chunks(ans["text"])
        total = len(parts)
        if start > total:
            return 0
        if start == 1:
            head = "📄 %s 「%s」 · %d단계 %s (%s) · %s\n%s 받음 · %s자" % (
                ans["room"], ans["title"], ans["step"], ans["stepName"], ans["agentName"], ans["statusLabel"],
                _when(ans["answerAt"]), format(len(ans["text"]), ","))
            if ans.get("others"):
                head += "\n다른 단계 답: " + " · ".join("/결과 %s %d" % (ans["room"], n) for n in ans["others"])
            one = total == 1 and _u16(head) + _u16(parts[0]) + 2 <= ONE_MESSAGE
            self._send(doc, chat_id, head + "\n\n" + parts[0] if one
                       else head + ("\n%d개로 나눠 보내요." % total if total > 1 else ""))
            # 어느 휴대폰이 답 전체를 받아 갔는지 서버 로그에 남깁니다.
            self._events.append(("답 전체 보내기 · " + ans["title"], "텔레그램 휴대폰 %s · %s %d단계" % (
                _mask(chat_id), ans["room"], ans["step"])))
            if one:
                return 1
        end = min(total, start - 1 + RESULT_PARTS)
        for i in range(start, end + 1):
            buttons = None
            if i == end and end < total:
                buttons = [("이어서 받기 (%d~%d/%d)" % (end + 1, min(total, end + RESULT_PARTS), total),
                            "res:%s:%d:%d:%s" % (ans["room"], ans["step"], end + 1, _answer_tag(ans["answerAt"])))]
            self._send(doc, chat_id, ("(%d/%d)\n" % (i, total) if total > 1 else "") + parts[i - 1], buttons)
        return end - start + 1

    def _on_result_button(self, doc, chat, room, step, start, tag):
        """[답 전체 받기] · [답 전체 보기] · [이어서 받기] — 버튼 위에 잠깐 뜨는 글을 돌려줍니다."""
        if not _results_on(chat):
            return RESULTS_OFF
        ans = self.store.answer(room, step)
        if _answer_tag(ans["answerAt"]) != tag:
            return "그사이 답이 바뀌었어요. /결과 %s %d 로 다시 받아 주세요." % (room, step)
        if not self._send_answer(doc, chat, ans, start):
            return "더 보낼 글이 없어요"
        return "보냈어요"

    def _add_draft(self, doc, chat_id, room, step, text, msg_id):
        open_now = [r for r in self.store.open_requests() if r["room"] == room and r["step"] == step]
        if not open_now:
            self._send(doc, chat_id, "그 요청은 이미 답을 받았거나 닫혔어요. /목록 으로 지금 요청을 볼 수 있어요.")
            return
        dkey = "%s:%s:%d" % (chat_id, room, step)
        draft = doc["drafts"].setdefault(dkey, {"parts": [], "at": now_iso()})
        if sum(len(p) for p in draft["parts"]) + len(text) > DRAFT_MAX:
            raise RoomError("too_long", "답이 너무 길어요")
        draft["parts"].append(text)
        total = sum(len(p) for p in draft["parts"])
        self._send(doc, chat_id, "받았어요 — %s %d단계 답 %d개 · %d자. 더 있으면 같은 요청에 이어서 답장하고, 다 보냈으면 [등록]."
                   % (room, step, len(draft["parts"]), total),
                   [("등록", "reg:%s:%d" % (room, step)), ("지우기", "clr:%s:%d" % (room, step))], reply_to=msg_id)

    def _on_callback(self, doc, cq):
        msg = cq.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        cid = cq.get("id")
        if chat_id is None or not self._paired(doc, chat_id):
            if cid:
                self._api(doc)("answerCallbackQuery", {"callback_query_id": cid}, 10)
            return
        data = cq.get("data") or ""
        note = ""
        try:
            new = NEW_RE.match(data)
            if new:
                note = self._on_new_button(doc, self._paired(doc, chat_id), new.group(1), new.group(2))
                return
            res = RES_RE.match(data)
            if res:
                note = self._on_result_button(doc, self._paired(doc, chat_id), res.group(1), int(res.group(2)),
                                              int(res.group(3)), res.group(4))
                return
            m = re.match(r"^(reg|clr|apv):([a-z][a-z0-9]{0,15}):([1-9])$", data)
            if not m:
                note = "모르는 버튼이에요"
                return
            act, room, step = m.group(1), m.group(2), int(m.group(3))
            dkey = "%s:%s:%d" % (chat_id, room, step)
            if act == "clr":
                doc["drafts"].pop(dkey, None)
                note = "지웠어요"
                self._send(doc, chat_id, "🗑 %s %d단계 답을 지웠어요. 요청 메시지에 다시 답장해 주세요." % (room, step))
            elif act == "reg":
                draft = doc["drafts"].get(dkey)
                if not draft or not draft.get("parts"):
                    note = "등록할 답이 없어요"
                    return
                view = self.store.submit_answer(room, join_parts(draft["parts"]), step, via="telegram")
                doc["drafts"].pop(dkey, None)
                note = "등록했어요"
                self._send(doc, chat_id, "📥 %s %d단계 답을 등록했어요 — %s" % (room, step, view["statusLabel"]))
            else:
                view = self.store.approve(room) if self._is_review(room, step) else None
                if view is None:
                    note = "이미 처리된 승인이에요"
                    return
                note = "승인했어요"
                self._send(doc, chat_id, "✅ %s %d단계 승인 — %s" % (room, step, view["statusLabel"]))
        except RoomError as e:
            note = e.message[:180]
        finally:
            if cid:
                self._api(doc)("answerCallbackQuery", {"callback_query_id": cid, "text": note[:180]}, 10)

    def _is_review(self, room, step):
        return any(r["room"] == room and r["step"] == step for r in self.store.pending_reviews())


def run_forever(relay, stop_event, log=None, info=None):
    """서버 백그라운드 스레드 — 토큰이 없으면 쉬고, 오류가 나면 점점 길게 기다립니다.

    info(제목, 덧붙임) 는 오류가 아닌 일(휴대폰에서 작업방을 만듦)을 서버 로그에 남길 때 부릅니다."""
    backoff = 2
    while not stop_event.is_set():
        if not relay.configured():
            stop_event.wait(5)
            continue
        try:
            relay.step(10)
            backoff = 2
        except Exception as e:                       # noqa: BLE001
            relay.last_error = str(e)[:200] if isinstance(e, (TelegramError, RoomError)) else type(e).__name__
            if log:
                log(relay.last_error)
            stop_event.wait(backoff)
            backoff = min(backoff * 2, 120)
        else:
            time.sleep(0.2)
        for note in relay.take_notices():            # 한 휴대폰만 막혔다는 글은 한 번씩만 남깁니다
            if log:
                log(note)
        for title, detail in relay.take_events():
            if info:
                info(title, detail)
