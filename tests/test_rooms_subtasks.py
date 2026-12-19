#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피클1 답의 '하위 작업'(jin-subtasks) → 담당별 작업방 · 레몬 자리 검사.

임시 폴더에서만 돌고 실제 드라이브 · 카톡봇 · AI CLI · 네트워크는 쓰지 않습니다.

1) 꼴 읽기 — 정상 · 블록 없음 · 깨진 JSON · 모르는 담당 · 빈 글 · 8,000자 초과 · 5개 이상.
2) 승인 완료 때 한 번만 만들기 — 같은 답(rev) 두 번 · Jin 재시작 뒤에도 한 번만.
3) 하위 방 — 단계 1개 · 담당 지정 AI · origin · parent · 제목 앞 [하위 rN] · autoRun 꺼짐 · subtasks 없음.
4) subtasks 없는 방은 그냥 무시 · pcOnly 이어받기 · MAX_ROOMS 넘어도 승인은 된다.
5) 레몬 — /api/rooms 에이전트 목록에 있고 CLI 실행 대상(CLI_AGENTS)에는 없다 · AI 계정 목록에 보인다.
6) 반복 예약이 subtasks 를 넘긴다 · 예시 파일 · 드라이브 요청 안내 · 감시의 레몬 대기 기준.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import rooms  # noqa: E402
import rooms_drive  # noqa: E402
import rooms_subtasks  # noqa: E402
import routines  # noqa: E402
import watchdog  # noqa: E402
from rooms import RoomStore  # noqa: E402


def block(items, tail="\n끝."):
    return "계획을 정리했습니다.\n\n```jin-subtasks\n%s\n```%s\n" % (
        json.dumps(items, ensure_ascii=False), tail)


VALID = [
    {"agent": "codex2", "title": "작업방 흐름 확인", "text": "PR 검토를 해 주세요."},
    {"agent": "lemon", "title": "문구 검토", "text": "문구만 읽고 의견을 적어 주세요."},
]


class ParseTest(unittest.TestCase):
    def test_valid_block(self):
        got = rooms_subtasks.parse("앞 글\n" + block(VALID))
        self.assertTrue(got["found"])
        self.assertEqual(got["error"], "")
        self.assertEqual(got["items"], VALID)

    def test_no_block(self):
        got = rooms_subtasks.parse("그냥 답입니다.\n```python\n[]\n```")
        self.assertFalse(got["found"])
        self.assertEqual(got["items"], [])
        self.assertEqual(got["error"], "")

    def test_broken_json(self):
        got = rooms_subtasks.parse("```jin-subtasks\n[not json\n```")
        self.assertTrue(got["found"])
        self.assertEqual(got["items"], [])
        self.assertIn("JSON", got["error"])

    def test_unclosed_block_and_not_list(self):
        self.assertIn("닫히지", rooms_subtasks.parse("```jin-subtasks\n[]\n")["error"])
        self.assertIn("배열", rooms_subtasks.parse("```jin-subtasks\n{\"a\": 1}\n```")["error"])

    def test_select_skips_bad_items(self):
        picked, notes = rooms_subtasks.select([
            {"agent": "codex2", "title": "좋음", "text": "할 일"},
            {"agent": "gpt9", "title": "모름", "text": "할 일"},
            {"agent": "codex", "title": "빈 글", "text": "   "},
            {"agent": "codex3", "title": "너무 김", "text": "가" * 8001},
            "문자열",
            {"agent": "lemon", "text": "제목이 없어도 첫 줄로"},
        ])
        self.assertEqual([p["agent"] for p in picked], ["codex2", "lemon"])
        self.assertEqual(picked[1]["title"], "제목이 없어도 첫 줄로")
        self.assertEqual(len(notes), 4)
        for note in notes:
            self.assertTrue(note.startswith("건너뜀: "), note)
        self.assertTrue(any("모르는 담당" in n for n in notes))
        self.assertTrue(any("빈 글" in n for n in notes))
        self.assertTrue(any("8000자" in n for n in notes))

    def test_at_most_four_items(self):
        five = [{"agent": "codex", "title": "일%d" % i, "text": "할 일 %d" % i} for i in range(5)]
        picked, notes = rooms_subtasks.select(five)
        self.assertEqual(len(picked), 4)
        self.assertEqual(len(notes), 1)
        self.assertIn("4개까지", notes[0])


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-subtasks-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = self.tmp / "data"
        self.store = RoomStore(self.data)
        self.kakao = self.tmp / "kakao"
        (self.kakao / "data" / "requests").mkdir(parents=True)
        env = patch.dict(os.environ, {"JIN_KAKAOBOT_DIR": str(self.kakao)})
        env.start()
        self.addCleanup(env.stop)

    def parent(self, **kw):
        args = dict(approval="each", origin="반복 예약", subtasks=True)
        args.update(kw)
        return self.store.create_room("계획 정리", "요청 글", [{"name": "작업", "agent": "pickle1"}], **args)

    def raw_room(self, rid):
        doc = json.loads((self.data / "rooms.json").read_text(encoding="utf-8"))
        return next(r for r in doc["rooms"] if r["id"] == rid)

    def notes(self, view):
        return [a["text"] for a in view["activity"] if a["text"].startswith("건너뜀: ")]


class SubtaskFlowTest(StoreCase):
    def test_children_are_made_on_approval_only(self):
        self.parent()
        view = self.store.submit_answer("r1", block(VALID), 1)
        self.assertEqual(view["steps"][0]["status"], "review")
        self.assertEqual(view["children"], [])
        self.assertEqual(len(json.loads((self.data / "rooms.json").read_text(encoding="utf-8"))["rooms"]), 1)

        view = self.store.approve("r1")
        self.assertEqual(view["status"], "done")
        self.assertEqual(view["children"], ["r2", "r3"])
        child = self.store.detail("r2")
        self.assertEqual(child["title"], "[하위 r1] 작업방 흐름 확인")
        self.assertEqual(child["origin"], "피클 하위 작업")
        self.assertEqual(child["parent"], "r1")
        self.assertIs(child["autoRun"], False)
        self.assertIs(child["subtasks"], False)
        self.assertEqual(child["children"], [])
        self.assertEqual([(s["agent"], s["status"]) for s in child["steps"]], [("codex2", "waiting")])
        self.assertEqual((self.data / "rooms-inbox" / "r2-1.request.md").exists(), True)
        self.assertEqual(self.store.detail("r3")["steps"][0]["agent"], "lemon")

    def test_revise_then_approve_makes_children_from_the_new_answer(self):
        self.parent()
        self.store.submit_answer("r1", block(VALID), 1)
        view = self.store.revise("r1", "다시 정리해 주세요")
        self.assertEqual(view["steps"][0]["status"], "waiting")
        self.assertEqual(view["children"], [])
        self.assertEqual(len(json.loads((self.data / "rooms.json").read_text(encoding="utf-8"))["rooms"]), 1)

        new_items = [{"agent": "codex", "title": "새 답", "text": "고친 내용"}]
        self.store.submit_answer("r1", block(new_items), 1)
        view = self.store.approve("r1")
        self.assertEqual(len(view["children"]), 1)
        child = self.store.detail(view["children"][0])
        self.assertEqual(child["steps"][0]["agent"], "codex")
        self.assertEqual(child["title"], "[하위 r1] 새 답")
        runs = self.raw_room("r1")["subtaskRuns"]
        self.assertEqual([(r["step"], r["rev"]) for r in runs], [(1, 2)])

    def test_room_without_subtasks_ignores_the_block(self):
        self.store.create_room("보통 방", "요청", [{"name": "작업", "agent": "pickle1"}], approval="each")
        self.store.submit_answer("r1", block(VALID), 1)
        view = self.store.approve("r1")
        self.assertEqual(view["children"], [])
        self.assertEqual(self.notes(view), [])
        raw = self.raw_room("r1")
        self.assertNotIn("subtaskRuns", raw)
        self.assertEqual(len(json.loads((self.data / "rooms.json").read_text(encoding="utf-8"))["rooms"]), 1)

    def test_no_block_behaves_as_before(self):
        self.parent()
        self.store.submit_answer("r1", "그냥 답입니다.", 1)
        view = self.store.approve("r1")
        self.assertEqual(view["children"], [])
        self.assertEqual(self.notes(view), [])
        self.assertNotIn("subtaskRuns", self.raw_room("r1"))

    def test_broken_json_leaves_one_skip_note_and_still_completes(self):
        self.parent()
        self.store.submit_answer("r1", "```jin-subtasks\n[not json\n```", 1)
        view = self.store.approve("r1")
        self.assertEqual(view["status"], "done")
        self.assertEqual(view["children"], [])
        notes = self.notes(view)
        self.assertEqual(len(notes), 1)
        self.assertIn("JSON", notes[0])

    def test_skip_notes_one_line_per_bad_item(self):
        self.parent()
        items = [
            {"agent": "codex2", "title": "좋음", "text": "할 일"},
            {"agent": "gpt9", "title": "모름", "text": "할 일"},
            {"agent": "codex", "title": "빈 글", "text": ""},
            {"agent": "codex3", "title": "너무 김", "text": "가" * 8001},
        ]
        self.store.submit_answer("r1", block(items), 1)
        view = self.store.approve("r1")
        self.assertEqual(view["children"], ["r2"])
        notes = self.notes(view)
        self.assertEqual(len(notes), 3)
        self.assertEqual(len([n for n in notes if "모르는 담당" in n]), 1)
        self.assertEqual(len([n for n in notes if "빈 글" in n]), 1)
        self.assertEqual(len([n for n in notes if "8000자" in n]), 1)

    def test_five_items_make_four_rooms_with_one_note(self):
        self.parent()
        items = [{"agent": "codex", "title": "일%d" % i, "text": "할 일 %d" % i} for i in range(5)]
        self.store.submit_answer("r1", block(items), 1)
        view = self.store.approve("r1")
        self.assertEqual(len(view["children"]), 4)
        notes = self.notes(view)
        self.assertEqual(len(notes), 1)
        self.assertIn("4개까지", notes[0])

    def test_same_rev_twice_and_after_restart(self):
        self.parent()
        self.store.submit_answer("r1", block(VALID), 1)
        view = self.store.approve("r1")
        children = view["children"]
        self.assertEqual(children, ["r2", "r3"])

        # 같은 doc 으로 다시 불러도 하나도 더 만들지 않습니다.
        with self.store.lock:
            doc = self.store._load()
            room = next(r for r in doc["rooms"] if r["id"] == "r1")
            again = rooms_subtasks.complete(self.store, doc, room, room["steps"][0])
            self.assertEqual(again, children)
            self.assertEqual(len(doc["rooms"]), 3)
            self.store._save(doc)

        # Jin 재시작 — 새 RoomStore 가 디스크의 기록을 읽어도 두 번 만들지 않습니다.
        restarted = RoomStore(self.data)
        before = (self.data / "rooms.json").read_text(encoding="utf-8")
        with restarted.lock:
            doc = restarted._load()
            room = next(r for r in doc["rooms"] if r["id"] == "r1")
            again = rooms_subtasks.complete(restarted, doc, room, room["steps"][0])
            restarted._save(doc)
        self.assertEqual(again, children)
        after = json.loads((self.data / "rooms.json").read_text(encoding="utf-8"))
        self.assertEqual(len(after["rooms"]), 3)
        self.assertEqual(len(after["rooms"][0]["subtaskRuns"]), 1)
        self.assertNotEqual(before, "")            # 파일이 남아 있음

    def test_pc_only_is_inherited_and_child_does_not_chain(self):
        self.parent(pc_only=True)
        self.store.submit_answer("r1", block(VALID), 1)
        view = self.store.approve("r1")
        child_id = view["children"][0]
        child = self.store.detail(child_id)
        self.assertIs(child["pcOnly"], True)
        self.assertIs(child["subtasks"], False)
        # 하위 방은 subtasks 가 꺼져 있어 그 답에 블록이 있어도 손자를 만들지 않습니다.
        self.store.create_room("손자 시험", "요청", [{"name": "작업", "agent": "pickle1"}],
                               approval="each", subtasks=False, parent=child_id)
        self.store.submit_answer("r4", block(VALID), 1)
        grand = self.store.approve("r4")
        self.assertEqual(grand["children"], [])

    def test_no_kakao_request_file_is_made(self):
        self.parent()
        with patch.object(rooms.kakaobot_notify, "send", side_effect=AssertionError("카톡 알림 금지")):
            self.store.submit_answer("r1", block(VALID), 1)
            self.store.approve("r1")
        self.assertEqual(list((self.kakao / "data" / "requests").iterdir()), [])
        self.assertFalse((self.data / "rooms-kakao-notify.json").exists())

    def test_max_rooms_guard_keeps_approval_working(self):
        self.parent()
        with self.store.lock:
            doc = self.store._load()
            while len(doc["rooms"]) < rooms.MAX_ROOMS:
                doc["rooms"].append({"id": "z%d" % len(doc["rooms"]), "title": "filler", "status": "done", "steps": []})
            self.store._save(doc)
        self.store.submit_answer("r1", block(VALID), 1)
        view = self.store.approve("r1")
        self.assertEqual(view["status"], "done")
        self.assertEqual(view["children"], [])
        notes = self.notes(view)
        self.assertEqual(len(notes), 1)
        self.assertIn("작업방이 너무 많습니다", notes[0])


class LemonAgentTest(unittest.TestCase):
    def test_lemon_is_in_rooms_agents_but_not_cli_agents(self):
        lemon = next(a for a in rooms.AGENTS if a["id"] == "lemon")
        self.assertEqual((lemon["name"], lemon["short"], lemon["where"]),
                         ("레몬", "레", "확인 전 · 수신함으로 주고받기"))
        self.assertFalse(lemon.get("cli"))
        self.assertIn("lemon", rooms.AGENT_IDS)
        self.assertNotIn("lemon", rooms.CLI_AGENTS)
        self.assertEqual(rooms.CLI_AGENTS, ("claude", "codex", "codex2", "codex3"))

    def test_api_rooms_overview_has_lemon_and_lemon_room_can_be_made(self):
        tmp = Path(tempfile.mkdtemp(prefix="jin-subtasks-lemon-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        store = RoomStore(tmp / "data")
        doc = store.overview()
        self.assertIn("lemon", [a["id"] for a in doc["agents"]])
        room = store.create_room("레몬 몫", "요청 글", [{"name": "작업", "agent": "lemon"}], approval="each")
        self.assertEqual(room["steps"][0]["agent"], "lemon")
        self.assertEqual(room["steps"][0]["status"], "waiting")
        self.assertIs(room["autoRun"], False)

    def test_server_account_list_shows_lemon_but_team_usage_does_not(self):
        import server
        view = server.agent_settings_view({"cliTimeoutSec": 600, "cliStallMin": 20, "agentAccounts": {}})
        lemon = next(a for a in view["accounts"] if a["id"] == "lemon")
        self.assertEqual(lemon["label"], "레몬")
        self.assertEqual(lemon["cli"], "")
        self.assertTrue(lemon["ready"])
        self.assertEqual(lemon["reason"], "앱에서 답을 받아 옵니다 · 자동 실행 아님")
        self.assertNotIn("lemon", view["agentAccounts"])
        # 팀 사용률 · 70% 자동 교대 대상(팀 목록)에는 레몬이 없습니다.
        self.assertNotIn("lemon", [t["id"] for t in server.team_usage({"teams": {}})])
        self.assertNotIn("lemon", [t["id"] for t in server.team_roster()])

    def test_server_routine_create_room_forwards_subtasks(self):
        import server
        tmp = Path(tempfile.mkdtemp(prefix="jin-subtasks-srv-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        store = RoomStore(tmp / "data")
        with patch.object(server, "ROOMS", store):
            view = server.routine_create_room("반복 방", "요청 글", [{"name": "작업", "agent": "pickle1"}],
                                              approval="each", origin="반복 예약", subtasks=True)
            plain = server.routine_create_room("보통 방", "요청 글", [{"name": "작업", "agent": "pickle1"}],
                                               approval="each", origin="반복 예약")
        self.assertIs(view["subtasks"], True)
        self.assertIs(plain["subtasks"], False)


class RoutinesSubtasksTest(unittest.TestCase):
    def test_validate_and_display_allow_subtasks_bool_only(self):
        item = routines.validate({"id": "demo", "title": "예시", "time": "10:00", "rule": "daily",
                                  "team": "pickle1", "text": "지시", "subtasks": True})
        self.assertIs(item["subtasks"], True)
        self.assertIs(routines.validate({"id": "demo", "title": "예시", "time": "10:00", "rule": "daily",
                                         "team": "pickle1", "text": "지시"})["subtasks"], False)
        for bad in ("yes", 1, None):
            with self.assertRaises(ValueError):
                routines.validate({"id": "demo", "title": "예시", "time": "10:00", "rule": "daily",
                                   "team": "pickle1", "text": "지시", "subtasks": bad})
        shown = routines.display_items([item])[0]
        self.assertIs(shown["subtasks"], True)

    def test_example_file_has_subtasks_on_pickle_item(self):
        doc = json.loads((ROOT / "data" / "routines.example.json").read_text(encoding="utf-8"))
        for raw in doc["items"]:
            routines.validate(raw)                       # 예시 항목 모두 지금 규칙에 맞습니다
        flagged = [i for i in doc["items"] if i.get("subtasks") is True]
        self.assertEqual([i["team"] for i in flagged], ["pickle1"])

    def _dispatch_with(self, extra):
        tmp = Path(tempfile.mkdtemp(prefix="jin-subtasks-routine-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        config = tmp / "routines.local.json"
        state = tmp / "routine-state.local.json"
        now = datetime(2026, 12, 19, 10, tzinfo=routines.KST)
        calls = []

        def create(*args, **kwargs):
            calls.append(kwargs)
            return {"id": "r%d" % len(calls)}

        raw = {"id": "demo", "title": "예시", "time": "10:00", "rule": "daily", "team": "pickle1",
               "text": "예시 지시"}
        raw.update(extra)
        routines.atomic_json(config, [raw])
        scheduler = routines.Routines(
            config, state, settings=lambda: {"allowLiveCli": True}, create_room=create,
            room_status=lambda rid: "running", wake_rooms=lambda: None,
            save_run=lambda doc: None, error=lambda *e: None, log=lambda _: None, now=lambda: now,
            which=lambda _: "claude")
        scheduler.tick()
        scheduler.stop.set()
        return calls

    def test_dispatch_passes_subtasks_only_when_item_has_it(self):
        flagged = self._dispatch_with({"subtasks": True})
        self.assertEqual(flagged, [{"approval": "each", "origin": "반복 예약", "subtasks": True}])
        plain = self._dispatch_with({})
        self.assertEqual(plain, [{"approval": "each", "origin": "반복 예약"}])


class DriveGuideTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jin-subtasks-drive-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.store = RoomStore(self.tmp / "data")
        self.folder = self.tmp / "drive" / "Jin_피클"
        self.folder.mkdir(parents=True)
        self.drive = rooms_drive.PickleDrive(self.store.data, self.store)
        self.drive.update_settings(enabled=True, folder=str(self.folder))

    def req_text(self, rid):
        return (self.folder / rooms_drive.REQUEST_DIR / ("%s-1.request.md" % rid)).read_text(encoding="utf-8")

    def test_guide_is_appended_only_for_subtasks_rooms(self):
        flagged = self.store.create_room("하위 켬", "요청 본문", [{"name": "작업", "agent": "pickle1"}],
                                         approval="each", origin="반복 예약", subtasks=True)
        plain = self.store.create_room("하위 끔", "요청 본문", [{"name": "작업", "agent": "pickle1"}],
                                       approval="each", origin="반복 예약")
        self.drive.tick()
        text = self.req_text(flagged["id"])
        self.assertTrue(text.endswith(rooms_subtasks.GUIDE), text[-200:])
        self.assertIn("```jin-subtasks", text)
        self.assertNotIn("```jin-subtasks", self.req_text(plain["id"]))
        # 안내 안의 예시 블록은 가려지지 않은 그대로라 JSON 으로 읽힙니다.
        m = rooms_subtasks.BLOCK_RE.search(text)
        example = json.loads(m.group("body"))
        self.assertEqual(example[0]["agent"], "codex2")
        self.assertLess(len(rooms_subtasks.GUIDE.encode("utf-8")), rooms_drive.ANSWER_MAX_BYTES // 4)

    def test_guide_is_added_after_masking(self):
        room = self.store.create_room("민감 글", "연락처 010-0000-0000 로 주세요", [{"name": "작업", "agent": "pickle1"}],
                                      approval="each", origin="반복 예약", subtasks=True)
        self.drive.tick()
        text = self.req_text(room["id"])
        self.assertNotIn("010-0000-0000", text)
        self.assertIn(rooms_subtasks.GUIDE, text)
        self.assertIn("8000자", text)
        self.assertIn('"agent":"codex2"', text)


class WatchdogLemonTest(unittest.TestCase):
    def item(self, agent):
        now = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
        return {"id": "r9", "status": "running", "step": 1, "stepName": "작업", "stepStatus": "waiting",
                "agent": agent, "lastAt": (now - timedelta(minutes=45)).isoformat(timespec="seconds")}

    def test_lemon_waits_get_the_pickle_threshold(self):
        now = datetime(2026, 12, 19, 12, tzinfo=timezone.utc).timestamp()
        issued = watchdog.stale_rooms([self.item("lemon")], now, 30 * 60, 180 * 60)
        self.assertEqual(issued, [])
        slow = watchdog.stale_rooms([self.item("lemon")], now + 150 * 60, 30 * 60, 180 * 60)
        self.assertEqual(len(slow), 1)
        # CLI 담당은 그대로 30분 기준입니다.
        cli = watchdog.stale_rooms([self.item("codex2")], now, 30 * 60, 180 * 60)
        self.assertEqual(len(cli), 1)


APP = (ROOT / "app.js").read_text(encoding="utf-8")
NODE = shutil.which("node")


def js_function(name):
    """app.js 에서 맨 바깥 들여쓰기(2칸)의 함수 하나를 통째로 꺼냅니다."""
    m = re.search(r"\n  (function %s\(.*?\n  \})\r?\n" % re.escape(name), APP, re.S)
    if not m:
        raise AssertionError("app.js 에 함수가 없습니다: %s" % name)
    return m.group(1)


@unittest.skipUnless(NODE, "node 가 없어 화면 함수를 실행하지 않습니다")
class RoomLinksJsTest(unittest.TestCase):
    """상위 방 화면에는 '하위 작업방 rA · rB' 링크, 하위 방 화면에는 '상위 rN' 링크 (node 로 함수만)."""

    def render(self, room):
        code = """
var RM = {pane:'activity', auto:null};
function blank() { return ''; }
var rmChip=blank, rmPrEditor=blank, icon=blank, esc=String, rmAvatar=blank, rmTime=blank,
    rmClip=String, rmAgent=function(){ return {name:''}; };
""" + js_function("rmRoomLinks") + "\n" + js_function("rmRoomMain") + """
process.stdout.write(rmRoomMain(ROOM));
""".replace("ROOM", json.dumps(room, ensure_ascii=False))
        run = subprocess.run([NODE, "-"], input=code.encode("utf-8"), capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout.decode("utf-8")

    def test_parent_shows_child_room_links(self):
        html = self.render({"status": "done", "title": "계획", "statusLabel": "완료", "steps": [],
                            "parent": "", "children": ["r2", "r3"], "activity": []})
        self.assertIn("하위 작업방", html)
        self.assertIn('data-ract="room-open" data-id="r2"', html)
        self.assertIn('data-ract="room-open" data-id="r3"', html)
        self.assertIn(" · ", html)
        self.assertNotIn("상위 ", html)

    def test_child_shows_parent_link(self):
        html = self.render({"status": "running", "title": "[하위 r1] 일", "statusLabel": "진행 중", "steps": [],
                            "parent": "r1", "children": [], "activity": []})
        self.assertIn("상위", html)
        self.assertIn('data-ract="room-open" data-id="r1"', html)
        self.assertNotIn("하위 작업방", html)

    def test_plain_room_has_no_links(self):
        html = self.render({"status": "running", "title": "보통", "statusLabel": "진행 중", "steps": [],
                            "parent": "", "children": [], "activity": []})
        self.assertNotIn("rm-sub-links", html)


if __name__ == "__main__":
    unittest.main()
