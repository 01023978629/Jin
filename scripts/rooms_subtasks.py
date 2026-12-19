#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""작업방 하위 작업 — 피클1 답의 `jin-subtasks` 블록을 담당별 작업방으로 나눕니다.

- 상위 방에 `subtasks: true` 가 있을 때만 읽습니다(반복 예약의 `"subtasks": true` 항목이 만든 방).
- 피클1 단계가 **승인 완료**(또는 자동 진행 완료)될 때 답 글 끝의

      ```jin-subtasks
      [{"agent": "codex2", "title": "…", "text": "…"}, …]
      ```

  블록을 읽어 담당별 하위 작업방을 하나씩 만듭니다. 블록이 없으면 지금과 똑같이 동작합니다.
- 담당은 `codex` · `codex2` · `codex3` · `lemon` 만. 모르는 담당 · 빈 글 · 8,000자 넘는 글은
  건너뛰고 상위 방 활동 기록에 `건너뜀: <이유>` 한 줄을 남깁니다. 한 답에서 최대 4개.
- 같은 상위 방 · 같은 단계 · 같은 답(`rev`)은 한 번만 만듭니다. 만든 기록은 `rooms.json`
  안의 상위 방 `subtaskRuns` 에 남겨 Jin 을 다시 켜도 두 번 만들지 않습니다.
- 하위 방은 단계 1개(담당 = 지정 AI) · `origin` = '피클 하위 작업' · `parent` = 상위 방 id ·
  제목 앞 `[하위 rN]` · `autoRun` 꺼짐 · `subtasks` 없음(연쇄 생성 방지). 상위 방이 `pcOnly` 면
  하위 방도 `pcOnly` 를 이어받습니다. 카톡 알림은 만들지 않습니다.
- 만드는 일은 호출자(RoomStore._complete_step)가 쥔 `store.lock` 안 · 같은 `doc` 안에서 합니다.
  저장은 호출자 몫이며, 하위 방과 멱등 기록이 한 번의 `_save(doc)` 로 함께 남습니다.

표준 라이브러리만 씁니다.
"""

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

try:
    from error_log import record_swallowed_error
except Exception:                             # noqa: BLE001 — 기록 모듈 없이도 동작
    def record_swallowed_error(where, exc):
        pass

KST = timezone(timedelta(hours=9))

ALLOWED_AGENTS = ("codex", "codex2", "codex3", "lemon")
MAX_ITEMS = 4                 # 한 답에서 만들 수 있는 하위 작업방 수
MAX_ITEM_TEXT = 8000          # 하위 작업 글 하나의 최대 글자 수
MAX_TITLE = 120               # 작업방 제목 상한 (rooms.MAX_TITLE 과 같은 값)
ORIGIN = "피클 하위 작업"
NOTE_PREFIX = "건너뜀: "

# ```jin-subtasks ... ``` 블록 — 닫는 펜스까지를 본문으로 잡습니다.
BLOCK_RE = re.compile(r"```jin-subtasks[ \t]*\r?\n(?P<body>.*?)\r?\n?[ \t]*```", re.S)
OPEN_RE = re.compile(r"```jin-subtasks[ \t]*(?:\r?\n|$)")

# 하위 작업을 켠 방의 드라이브 요청 글 끝에 붙이는 짧은 안내.
# 발신 원문을 가린(mask_copy) 뒤에 붙이므로 예시의 기호 · 숫자는 가려지지 않습니다.
# 20KB 답 파일 상한에서도 닫는 펜스까지 넉넉히 들어가도록 짧게 둡니다.
GUIDE = (
    "\n## 하위 작업 (해당할 때만)\n"
    "답 끝에 아래 꼴의 블록을 넣으면 Jin 이 담당별 하위 작업방으로 나눠 만듭니다.\n"
    "- 담당: codex · codex2 · codex3 · lemon / 한 답에 4개까지 · 글 하나 8000자까지\n"
    "- 잘못된 담당 · 빈 글 · 너무 긴 글은 건너뛰고 이 방에 '건너뜀' 메모만 남깁니다.\n"
    "- 하위 방은 자동 실행 꺼짐으로 만들어집니다. (예시는 꼴 안내용 — 실제로 할 일이 있을 때만)\n"
    "\n"
    "```jin-subtasks\n"
    '[{"agent":"codex2","title":"짧은 제목","text":"할 일"}]\n'
    "```\n"
)


def now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


def find_block(text):
    """답 글에서 jin-subtasks 블록을 찾습니다 — (found, body, error)."""
    s = str(text or "")
    m = BLOCK_RE.search(s)
    if m:
        return True, m.group("body"), ""
    if OPEN_RE.search(s):
        return True, "", "jin-subtasks 블록이 닫히지 않았어요"
    return False, "", ""


def parse(text):
    """답 글에서 하위 작업 항목을 읽습니다 — {"found", "items", "error"}.

    items 는 JSON 배열을 읽은 값 그대로(검사 전)입니다. 블록이 없으면 found=False."""
    found, body, error = find_block(text)
    if not found:
        return {"found": False, "items": [], "error": ""}
    if error:
        return {"found": True, "items": [], "error": error}
    try:
        doc = json.loads(body)
    except (ValueError, RecursionError):
        return {"found": True, "items": [], "error": "jin-subtasks JSON 을 읽지 못했어요"}
    if not isinstance(doc, list):
        return {"found": True, "items": [], "error": "jin-subtasks 는 JSON 배열이어야 해요"}
    return {"found": True, "items": doc, "error": ""}


def _clean_title(value):
    return " ".join(str(value or "").split())


def _fallback_title(text):
    line = next((ln.strip() for ln in str(text).splitlines() if ln.strip()), "")
    return " ".join(line.split())[:60]


def select(raw_items):
    """항목을 검사해 (만들 것 목록, 건너뜀 메모 목록) 을 돌려줍니다."""
    picked, notes = [], []
    for i, raw in enumerate(raw_items or [], 1):
        if not isinstance(raw, dict):
            notes.append(NOTE_PREFIX + "%d번째 항목이 {agent, title, text} 꼴이 아니에요" % i)
            continue
        agent = raw.get("agent")
        agent = agent.strip() if isinstance(agent, str) else ""
        if agent not in ALLOWED_AGENTS:
            notes.append(NOTE_PREFIX + "모르는 담당 (%s)" % (agent or "없음"))
            continue
        text = raw.get("text")
        if isinstance(text, str):
            text = text.replace("\r\n", "\n").replace("\x00", "").strip()
        else:
            text = ""
        if not text:
            notes.append(NOTE_PREFIX + "빈 글 (%s)" % agent)
            continue
        if len(text) > MAX_ITEM_TEXT:
            notes.append(NOTE_PREFIX + "글이 %d자 — %d자까지 (%s)" % (len(text), MAX_ITEM_TEXT, agent))
            continue
        if len(picked) >= MAX_ITEMS:
            notes.append(NOTE_PREFIX + "한 답에 %d개까지 — 넘은 항목 (%s)" % (MAX_ITEMS, agent))
            continue
        title = _clean_title(raw.get("title")) or _fallback_title(text) or "하위 작업"
        picked.append({"agent": agent, "title": title, "text": text})
    return picked, notes


def child_title(parent_id, title):
    """하위 방 제목 — 앞에 `[하위 rN]` 을 붙이고 상한(120자)에 맞춥니다."""
    prefix = ("[하위 %s] " % parent_id)[:MAX_TITLE]
    return (prefix + _clean_title(title))[:MAX_TITLE].strip()


def _has_run(room, step_no, rev):
    for run in room.get("subtaskRuns") or []:
        if (isinstance(run, dict) and run.get("step") == step_no
                and int(run.get("rev") or 0) == int(rev or 0)):
            return list(run.get("children") or [])
    return None


def complete(store, doc, room, step):
    """단계가 끝났을 때 피클1 답의 jin-subtasks 를 읽어 하위 방을 만듭니다.

    호출자는 store.lock 안에서 doc 을 들고 있어야 하고, 돌아간 뒤 store._save(doc) 로 저장합니다.
    만든 하위 방 id 목록(이미 만든 답이면 그 id 목록)을 돌려줍니다."""
    if not isinstance(room, dict) or not isinstance(step, dict):
        return []
    if room.get("subtasks") is not True:
        return []                          # 이 기능을 켠 방에서만 읽습니다
    if step.get("agent") != "pickle1":
        return []                          # 피클1 답에서만 읽습니다
    step_no = int(step.get("no") or 0)
    rev = int(step.get("rev") or 0)
    runs = room.get("subtaskRuns")
    if isinstance(runs, list):
        already = _has_run(room, step_no, rev)
        if already is not None:
            return already                 # 같은 상위 방 · 같은 답(rev)으로는 한 번만

    outs = [o for o in (room.get("outputs") or []) if isinstance(o, dict) and o.get("step") == step_no]
    text = str(outs[-1].get("text") or "") if outs else ""
    parsed = parse(text)
    if not parsed["found"]:
        return []                          # 블록이 없으면 지금과 똑같이 동작합니다
    if not isinstance(runs, list):
        runs = room["subtaskRuns"] = []

    from rooms import RoomError            # 같은 폴더 모듈 — 부를 때 불러 순환을 피합니다

    if parsed["error"]:
        picked, notes = [], [NOTE_PREFIX + parsed["error"]]
    else:
        picked, notes = select(parsed["items"])

    children = []
    for item in picked:
        try:
            title = child_title(room["id"], item["title"])
            t, r, step_list = store.check_room(title, item["text"],
                                               [{"name": "작업", "agent": item["agent"]}], "each")
            child = store._add_room(doc, t, r, step_list, "each", origin=ORIGIN, auto_run=False,
                                    pc_only=room.get("pcOnly") is True, subtasks=False, parent=room["id"])
            children.append(child["id"])
        except RoomError as e:
            notes.append(NOTE_PREFIX + (e.message or e.code or "하위 작업방을 만들지 못했어요"))
            if e.code == "too_many":
                break                      # 방 상한 — 남은 항목도 같은 이유라 한 줄만 남깁니다
        except Exception as e:             # noqa: BLE001 — 하위 작업 때문에 승인이 멈추지 않게
            record_swallowed_error("rooms_subtasks.create", e)
            notes.append(NOTE_PREFIX + "하위 작업방을 만들지 못했어요 (%s)" % type(e).__name__)

    runs.append({"step": step_no, "rev": rev, "at": now_iso(),
                 "children": list(children), "skipped": list(notes)})
    for note in notes:
        store._activity(room, note)
    if children:
        store._activity(room, "하위 작업방 %d개를 만들었어요 — %s" % (len(children), " · ".join(children)))
    return children


def guide_text():
    """드라이브 요청 글 끝에 붙일 안내 글 (없으면 빈 글)."""
    return GUIDE
