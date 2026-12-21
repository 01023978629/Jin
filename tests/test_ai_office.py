#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 비서실 — scripts/ai_office.py 단위 시험 + server.py HTTP API 통합 시험.

· 단위: 기본 시드(2026-12-21) · 협업 담당자(assignee)/분담 대화(channel) · 팀 수정 ·
        할 일 추가·토글·수정·삭제 · 브리핑 수정 · 검증(ValueError/OfficeNotFound) ·
        UTF-8 한글 왕복 · tmp+replace 원자 저장 · cp949 콘솔 CLI ·
        협업 스튜디오(studio_tasks · studio_logs) · 피클 답장(pickle_replies) · 종합 진행률(가중치 · 승인 대기)
· 통합: 저장소 사본에서 server.py 를 실제로 띄워 /api/ai-office* 를 HTTP 로만 확인
· 화면 연결: 구역 서브탭 · 쪽 넘김 바 · 진행률 · 오피스 평면도 · 협업 스튜디오 · 피클 답장 배선(정적)
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(ROOT / "tests")]

import ai_office  # noqa: E402
from test_api import ServerProcess, make_copy  # noqa: E402

DAY = "2026-12-21"
SEED_TEAM_KEYS = ["lead", "A", "B", "C", "D", "E", "F"]


class AiOfficeUnitTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        self.path = self.data / "ai_office.json"

    def state(self):
        return ai_office.get_office_state(data_dir=self.data, today=DAY)

    # ── 기본 시드 ──
    def test_default_seed_created_atomically(self):
        state = self.state()
        self.assertTrue(state["ok"])
        self.assertEqual(state["teamOrder"], SEED_TEAM_KEYS)
        self.assertEqual(list(state["teams"]), SEED_TEAM_KEYS)
        self.assertEqual(state["date"], DAY)
        self.assertEqual(state["briefing"]["date"], DAY)
        self.assertTrue(state["briefing"]["title"])
        self.assertTrue(state["briefing"]["summary"])
        self.assertGreaterEqual(len(state["briefing"]["points"]), 3)
        self.assertGreaterEqual(len(state["briefing"]["todos"]), 1)

        self.assertTrue(self.path.is_file())
        self.assertEqual(list(self.data.glob("*.tmp")), [])      # 원자 저장 뒤 임시 파일이 남지 않음
        raw = self.path.read_bytes().decode("utf-8")
        self.assertIn("총괄 피클", raw)                           # UTF-8 · ensure_ascii=False
        self.assertNotIn("\\ucd1d", raw)
        saved = json.loads(raw)
        self.assertEqual(saved["teams"]["A"]["name"], "A팀 · Jin")

        # A~F 할 일은 지급된 office_board.json 의 17건이 모두 들어 있고, 모두 담당자·대화 칸을 가짐
        for key in ("A", "B", "C", "D", "E", "F"):
            self.assertEqual(len(saved["teams"][key]["todos"]), {"D": 2}.get(key, 3), key)
        for key in SEED_TEAM_KEYS:
            team = state["teams"][key]
            for field in ("name", "role", "status", "memo", "assignee", "channel", "todos"):
                self.assertIn(field, team)
            for todo in team["todos"]:
                for field in ("id", "text", "done", "assignee", "channel"):
                    self.assertIn(field, todo)
        self.assertEqual(state["stats"], {"teams": 7, "todos": 21, "done": 7, "open": 14})
        for preset in ("피클", "레몬(@pikeul251)", "아리(@sagwa16)", "피클3(@pikeul314)", "클로드", "대표님", "미지정"):
            self.assertIn(preset, state["assignees"])

    def test_seed_collaboration_assignments(self):
        state = self.state()
        a = state["teams"]["A"]
        self.assertIn("피클", ai_office.assignee_tokens(a["assignee"]))
        self.assertIn("아리(@sagwa16)", ai_office.assignee_tokens(a["assignee"]))
        self.assertIn("피클3(@pikeul314)", ai_office.assignee_tokens(a["assignee"]))
        b = state["teams"]["B"]
        self.assertIn("레몬(@pikeul251)", ai_office.assignee_tokens(b["assignee"]))
        c = state["teams"]["C"]
        self.assertIn("레몬(@pikeul251)", ai_office.assignee_tokens(c["assignee"]))
        self.assertIn("클로드", ai_office.assignee_tokens(c["assignee"]))
        self.assertEqual(state["teams"]["A"]["todos"][0]["assignee"], "아리(@sagwa16)")
        self.assertEqual(state["teams"]["A"]["todos"][1]["assignee"], "클로드")
        self.assertEqual(state["teams"]["B"]["todos"][1]["assignee"], "대표님")
        for key in ("A", "B", "C", "D", "E", "F"):
            for todo in state["teams"][key]["todos"]:
                self.assertIn(todo["assignee"], state["assignees"])
                self.assertTrue(todo["channel"], todo)

    def test_seed_uses_given_day_and_existing_file_wins(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        data = Path(other.name) / "data"
        state = ai_office.get_office_state(data_dir=data, today="2027-01-05")
        self.assertEqual(state["date"], "2027-01-05")
        self.assertEqual(state["briefing"]["date"], "2027-01-05")
        # 다시 읽을 때는 저장된 날짜를 그대로 씁니다
        again = ai_office.get_office_state(data_dir=data, today="2027-02-01")
        self.assertEqual(again["date"], "2027-01-05")

    def test_seed_masks_account_and_name(self):
        state = self.state()
        e = state["teams"]["E"]
        self.assertIn("숨고 프로필", e["memo"])                       # 실명 대신 일반 표현
        self.assertTrue(e["todos"][0]["text"].startswith("숨고 공개 프로필"))
        self.assertIn("숨고 소셜 계정", e["todos"][1]["text"])       # 계정명은 일반 표현으로 마스킹
        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn("qudejr", raw)

    def test_returned_state_does_not_share_internal_data(self):
        state = self.state()
        state["teams"]["A"]["name"] = "바깥에서 고침"
        state["teams"]["A"]["todos"].append({"id": "zz", "text": "오염", "done": False})
        state["briefing"]["points"].append("오염 항목")
        state["briefing"]["todos"].clear()
        state["assignees"].append("오염")
        again = self.state()                           # 반환값을 고쳐도 다시 읽은 상태는 원래 그대로
        self.assertEqual(again["teams"]["A"]["name"], "A팀 · Jin")
        self.assertEqual(len(again["teams"]["A"]["todos"]), 3)
        self.assertEqual(len(again["briefing"]["todos"]), 4)
        self.assertNotIn("오염 항목", again["briefing"]["points"])
        self.assertNotIn("오염", again["assignees"])
        # 기본 시드도 부를 때마다 서로 독립된 깊은 복사
        seed = ai_office.default_seed(DAY)
        seed["teams"]["B"]["todos"][0]["text"] = "오염"
        seed["briefing"]["points"].clear()
        fresh = ai_office.default_seed(DAY)
        self.assertNotEqual(fresh["teams"]["B"]["todos"][0]["text"], "오염")
        self.assertTrue(fresh["briefing"]["points"])

    def test_failed_save_cleans_tmp_and_keeps_original(self):
        ai_office.update_team("A", memo="원본 메모", data_dir=self.data)
        before = self.path.read_bytes()
        with mock.patch.object(ai_office.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                ai_office.update_team("A", memo="실패할 저장", data_dir=self.data)
        self.assertEqual(list(self.data.glob("*.tmp")), [])      # 반쯤 쓴 임시 파일이 남지 않음
        self.assertEqual(self.path.read_bytes(), before)         # 원본은 그대로
        self.assertEqual(self.state()["teams"]["A"]["memo"], "원본 메모")

    def test_corrupt_file_keeps_broken_copy_and_reseeds(self):
        self.data.mkdir(parents=True)
        self.path.write_text("{broken", encoding="utf-8")
        state = self.state()
        self.assertEqual(state["teams"]["A"]["name"], "A팀 · Jin")
        broken = self.path.with_name(self.path.name + ".broken")
        self.assertTrue(broken.is_file())
        self.assertEqual(broken.read_text(encoding="utf-8"), "{broken")

    # ── 팀 수정 ──
    def test_update_team_fields_and_assignee(self):
        state = ai_office.update_team(
            "A", name="A팀 · Jin 개발", role="Jin · 만물웹 코드", status="점검",
            memo="한글 메모 — 아리·레몬 검토 반영", assignee="피클 · 아리(@sagwa16)",
            channel="Jin 개발 협업 루프 (30분)", data_dir=self.data)
        team = state["teams"]["A"]
        self.assertEqual(team["name"], "A팀 · Jin 개발")
        self.assertEqual(team["role"], "Jin · 만물웹 코드")
        self.assertEqual(team["status"], "점검")
        self.assertEqual(team["memo"], "한글 메모 — 아리·레몬 검토 반영")
        self.assertEqual(team["assignee"], "피클 · 아리(@sagwa16)")
        self.assertEqual(team["channel"], "Jin 개발 협업 루프 (30분)")
        self.assertNotEqual(state["updatedAt"], "")
        reloaded = self.state()
        self.assertEqual(reloaded["teams"]["A"], team)
        # 다른 칸은 건드리지 않음
        self.assertEqual(reloaded["teams"]["B"]["name"], "B팀 · 홍보")
        # 빈 담당자는 '미지정' 으로, 메모는 비우기가 허용됩니다
        cleared = ai_office.update_team("D", assignee="", memo="", data_dir=self.data)
        self.assertEqual(cleared["teams"]["D"]["assignee"], "미지정")
        self.assertEqual(cleared["teams"]["D"]["memo"], "")

    def test_update_team_validation(self):
        with self.assertRaises(ai_office.OfficeNotFound):
            ai_office.update_team("Z", name="없는 팀", data_dir=self.data)
        for bad_key in (123, None, "", "   ", ["A"]):
            with self.assertRaises(ValueError):
                ai_office.update_team(bad_key, name="x", data_dir=self.data)
        for kwargs in ({"name": ""}, {"name": "   "}, {"name": 123}, {"role": ""},
                       {"status": ""},
                       {"memo": 5}, {"assignee": 5}, {"channel": []}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                ai_office.update_team("A", data_dir=self.data, **kwargs)
        with self.assertRaises(ValueError):
            ai_office.update_team("A", data_dir=self.data)       # 바꿀 칸이 없음
        # 잘못된 요청이 원본을 바꾸지 않았는지
        self.assertEqual(self.state()["teams"]["A"]["name"], "A팀 · Jin")

    # ── 할 일 ──
    def test_todo_add_toggle_update_delete(self):
        state = ai_office.add_todo("B", "  새 홍보 문구 검토  ", assignee="아리(@sagwa16)",
                                   channel="홍보 협업 루프", data_dir=self.data)
        todos = state["teams"]["B"]["todos"]
        self.assertEqual(len(todos), 4)
        added = todos[-1]
        self.assertEqual(added["id"], "b4")
        self.assertEqual(added["text"], "새 홍보 문구 검토")
        self.assertFalse(added["done"])
        self.assertEqual(added["assignee"], "아리(@sagwa16)")
        self.assertEqual(added["channel"], "홍보 협업 루프")

        # 담당자 없이 추가하면 '미지정'
        state = ai_office.add_todo("B", "담당자 없는 일", data_dir=self.data)
        self.assertEqual(state["teams"]["B"]["todos"][-1]["id"], "b5")
        self.assertEqual(state["teams"]["B"]["todos"][-1]["assignee"], "미지정")

        # 토글 (지정 없음 → 뒤집기)
        state = ai_office.toggle_todo("B", "b4", data_dir=self.data)
        self.assertTrue(self._todo(state, "B", "b4")["done"])
        state = ai_office.toggle_todo("B", "b4", done=False, data_dir=self.data)
        self.assertFalse(self._todo(state, "B", "b4")["done"])
        state = ai_office.toggle_todo("B", "b4", done=True, data_dir=self.data)
        self.assertTrue(self._todo(state, "B", "b4")["done"])

        # 수정 — 내용·담당자·분담 대화
        state = ai_office.update_todo("B", "b4", text="새 홍보 문구 확정", assignee="레몬(@pikeul251)",
                                      channel="홍보 초안 검토", data_dir=self.data)
        todo = self._todo(state, "B", "b4")
        self.assertEqual(todo, {"id": "b4", "text": "새 홍보 문구 확정", "done": True,
                                "assignee": "레몬(@pikeul251)", "channel": "홍보 초안 검토"})
        # 담당자만 바꾸기
        state = ai_office.update_todo("B", "b4", assignee="대표님", data_dir=self.data)
        self.assertEqual(self._todo(state, "B", "b4")["assignee"], "대표님")
        self.assertEqual(self._todo(state, "B", "b4")["text"], "새 홍보 문구 확정")

        # 삭제
        state = ai_office.delete_todo("B", "b4", data_dir=self.data)
        self.assertIsNone(self._todo(state, "B", "b4"))
        state = ai_office.delete_todo("B", "b5", data_dir=self.data)
        self.assertEqual(len(state["teams"]["B"]["todos"]), 3)
        self.assertEqual([t["id"] for t in state["teams"]["B"]["todos"]], ["b1", "b2", "b3"])
        # 남아 있는 번호와 겹치지 않는 다음 번호로
        state = ai_office.add_todo("B", "다음 할 일", data_dir=self.data)
        self.assertEqual(state["teams"]["B"]["todos"][-1]["id"], "b4")
        self.assertEqual(len({t["id"] for t in state["teams"]["B"]["todos"]}), 4)

    def test_todo_validation(self):
        with self.assertRaises(ai_office.OfficeNotFound):
            ai_office.add_todo("Z", "없는 팀", data_dir=self.data)
        for bad in ("", "   ", 12, None, ["x"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ai_office.add_todo("A", bad, data_dir=self.data)
        with self.assertRaises(ValueError):
            ai_office.add_todo("A", "x" * (ai_office.MAX_TEXT + 1), data_dir=self.data)
        with self.assertRaises(ValueError):
            ai_office.add_todo("A", "할 일", assignee=7, data_dir=self.data)
        with self.assertRaises(ValueError):
            ai_office.add_todo("A", "할 일", channel=7, data_dir=self.data)

        with self.assertRaises(ai_office.OfficeNotFound):
            ai_office.toggle_todo("A", "nope", data_dir=self.data)
        with self.assertRaises(ai_office.OfficeNotFound):
            ai_office.toggle_todo("Z", "a1", data_dir=self.data)
        for bad_done in ("true", 1, 0, [], {}):
            with self.subTest(bad_done=bad_done), self.assertRaises(ValueError):
                ai_office.toggle_todo("A", "a1", done=bad_done, data_dir=self.data)
        for bad_id in (None, "", "  ", 3):
            with self.subTest(bad_id=bad_id), self.assertRaises(ValueError):
                ai_office.toggle_todo("A", bad_id, data_dir=self.data)

        with self.assertRaises(ValueError):
            ai_office.update_todo("A", "a1", data_dir=self.data)           # 바꿀 칸 없음
        with self.assertRaises(ValueError):
            ai_office.update_todo("A", "a1", text="", data_dir=self.data)
        with self.assertRaises(ValueError):
            ai_office.update_todo("A", "a1", assignee=1, data_dir=self.data)
        with self.assertRaises(ai_office.OfficeNotFound):
            ai_office.update_todo("A", "nope", text="x", data_dir=self.data)
        with self.assertRaises(ai_office.OfficeNotFound):
            ai_office.delete_todo("A", "nope", data_dir=self.data)
        with self.assertRaises(ValueError):
            ai_office.delete_todo("A", "", data_dir=self.data)

    # ── 브리핑 ──
    def test_update_briefing(self):
        state = ai_office.update_briefing(
            title="12/22 화요일 브리핑", summary="레몬 GitHub 연결과 PR 병합 점검",
            points=["A팀 — Jin PR 병합 확인", "B팀 — 게시 승인 결과 반영"],
            todos=[{"text": "클로드 병합 결과 확인", "assignee": "클로드", "channel": "클로드 검토·병합"},
                   {"text": "대표님 승인 확인", "assignee": "대표님", "channel": "게시 승인"},
                   "담당자 없는 메모"],
            date="2026-12-22", data_dir=self.data)
        brief = state["briefing"]
        self.assertEqual(brief["title"], "12/22 화요일 브리핑")
        self.assertEqual(brief["summary"], "레몬 GitHub 연결과 PR 병합 점검")
        self.assertEqual(brief["points"], ["A팀 — Jin PR 병합 확인", "B팀 — 게시 승인 결과 반영"])
        self.assertEqual(brief["date"], "2026-12-22")
        self.assertEqual(state["date"], "2026-12-22")
        self.assertEqual(len(brief["todos"]), 3)
        self.assertEqual(brief["todos"][0]["assignee"], "클로드")
        self.assertEqual(brief["todos"][0]["channel"], "클로드 검토·병합")
        self.assertEqual(brief["todos"][0]["id"], "b1")
        self.assertEqual(brief["todos"][2]["assignee"], "미지정")
        self.assertEqual(brief["todos"][2]["channel"], "")
        self.assertFalse(brief["todos"][0]["done"])
        self.assertEqual(self.state()["briefing"]["title"], "12/22 화요일 브리핑")

        # 일부만 보내면 나머지는 그대로 (브리핑 할 일 체크 토글)
        todos = [dict(t) for t in brief["todos"]]
        todos[0]["done"] = True
        state = ai_office.update_briefing(todos=todos, data_dir=self.data)
        self.assertTrue(state["briefing"]["todos"][0]["done"])
        self.assertEqual(state["briefing"]["title"], "12/22 화요일 브리핑")

    def test_briefing_validation(self):
        for kwargs in ({"title": ""}, {"title": 3}, {"summary": ""}, {"summary": 3},
                       {"points": "목록 아님"}, {"points": ["ok", ""]}, {"points": ["ok", 3]},
                       {"date": "2026-13-40"}, {"date": "20261221"}, {"date": 20261221},
                       {"todos": "목록 아님"}, {"todos": [""]}, {"todos": [{"text": ""}]},
                       {"todos": [{"text": "x", "done": "yes"}]}, {"todos": [{"text": "x", "assignee": 1}]},
                       {"todos": [{"text": "x", "channel": 1}]}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                ai_office.update_briefing(data_dir=self.data, **kwargs)
        with self.assertRaises(ValueError):
            ai_office.update_briefing(data_dir=self.data)
        self.assertEqual(self.state()["briefing"]["date"], DAY)

    # ── 저장 · 도우미 ──
    def test_korean_roundtrip_utf8(self):
        memo = "한글 왕복 확인 — ✓ ㎡ · 특수문자 ‘따옴표’"
        text = "방수 공정 사진 정리 · 12월 21일"
        ai_office.update_team("C", memo=memo, data_dir=self.data)
        ai_office.add_todo("C", text, assignee="레몬(@pikeul251)", data_dir=self.data)
        raw = self.path.read_bytes()
        decoded = raw.decode("utf-8")                 # UTF-8 로 읽혀야 함
        self.assertIn(memo, decoded)
        self.assertIn(text, decoded)
        state = self.state()
        self.assertEqual(state["teams"]["C"]["memo"], memo)
        self.assertEqual(state["teams"]["C"]["todos"][-1]["text"], text)
        self.assertEqual(list(self.data.glob("*.tmp")), [])

    def test_assignee_helpers(self):
        self.assertEqual(ai_office.assignee_tokens("피클 · 아리(@sagwa16), 클로드"),
                         ["피클", "아리(@sagwa16)", "클로드"])
        self.assertTrue(ai_office.matches_assignee("피클 · 아리(@sagwa16)", "아리(@sagwa16)"))
        self.assertTrue(ai_office.matches_assignee("피클", "피클"))
        self.assertFalse(ai_office.matches_assignee("피클3(@pikeul314)", "피클"))
        self.assertTrue(ai_office.matches_assignee("아무개", ""))

    def test_cli_json_in_cp949_console(self):
        script = ROOT / "scripts" / "ai_office.py"
        env = dict(os.environ, PYTHONIOENCODING="cp949", PYTHONUTF8="0")
        result = subprocess.run([sys.executable, str(script), "--json", "--data-dir", str(self.data)],
                                capture_output=True, env=env, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("cp949", "replace")[-500:])
        doc = json.loads(result.stdout.decode("cp949"))
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["teams"]["A"]["name"], "A팀 · Jin")
        text_run = subprocess.run([sys.executable, str(script), "--data-dir", str(self.data)],
                                  capture_output=True, env=env, timeout=30)
        self.assertEqual(text_run.returncode, 0)
        self.assertIn("AI 비서실", text_run.stdout.decode("cp949"))


    # ── 협업 스튜디오 · 피클 답장 · 종합 진행률 ──
    def test_studio_seed_included(self):
        state = self.state()
        self.assertEqual(len(state["studioTasks"]), 5)
        self.assertEqual(len(state["studioLogs"]), 4)
        self.assertEqual(len(state["pickleFeedback"]), 3)
        self.assertEqual(state["pickleReplies"], [])
        self.assertEqual(state["studioStatuses"], ["todo", "doing", "review", "done"])
        self.assertEqual(state["studioPriorities"], ["high", "normal"])
        self.assertEqual([f["who"] for f in state["pickleFeedback"]], ["ari", "lemon", "pickle3"])
        for task in state["studioTasks"]:
            for field in ("id", "title", "owner", "status", "priority", "due", "note"):
                self.assertIn(field, task)
            self.assertIn(task["status"], ai_office.STUDIO_STATUSES)
            self.assertIn(task["priority"], ai_office.STUDIO_PRIORITIES)
        for log in state["studioLogs"]:
            for field in ("id", "from", "date", "text"):
                self.assertIn(field, log)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["studio_tasks"]), 5)
        self.assertEqual(len(saved["studio_logs"]), 4)
        self.assertEqual(saved["pickle_replies"], [])

    def test_studio_task_add_update_delete_and_validation(self):
        state = ai_office.add_studio_task("새 협업 작업", owner="아리(@sagwa16)", priority="high",
                                          due="2026-12-23", note="진행 메모", data_dir=self.data)
        first = state["studioTasks"][0]
        self.assertEqual(first["id"], "st6")
        self.assertEqual(first["title"], "새 협업 작업")
        self.assertEqual(first["owner"], "아리(@sagwa16)")
        self.assertEqual(first["status"], "todo")
        self.assertEqual(first["priority"], "high")
        self.assertEqual(first["due"], "2026-12-23")
        self.assertEqual(first["note"], "진행 메모")
        self.assertEqual(len(state["studioTasks"]), 6)
        self.assertEqual(list(self.data.glob("*.tmp")), [])

        state = ai_office.update_studio_task("st6", status="review", priority="normal", note="검토 중",
                                             data_dir=self.data)
        updated = state["studioTasks"][0]
        self.assertEqual(updated["status"], "review")
        self.assertEqual(updated["priority"], "normal")
        self.assertEqual(updated["note"], "검토 중")
        self.assertEqual(updated["owner"], "아리(@sagwa16)")

        # 담당자 기본값 · 빈 마감일은 허용
        state = ai_office.add_studio_task("담당 없는 작업", data_dir=self.data)
        self.assertEqual(state["studioTasks"][0]["owner"], "미지정")
        self.assertEqual(state["studioTasks"][0]["due"], "")

        state = ai_office.delete_studio_task("st6", data_dir=self.data)
        self.assertEqual([t["id"] for t in state["studioTasks"]], ["st7", "st1", "st2", "st3", "st4", "st5"])
        with self.assertRaises(ai_office.OfficeNotFound):
            ai_office.delete_studio_task("st6", data_dir=self.data)

        for kwargs in ({"title": ""}, {"title": "x" * 201}, {"title": 12},
                       {"title": "제목", "status": "blocked"}, {"title": "제목", "priority": "low"},
                       {"title": "제목", "due": "2026-02-30"}, {"title": "제목", "note": "x" * 501},
                       {"title": "제목", "owner": 5}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    ai_office.add_studio_task(data_dir=self.data, **kwargs)
        with self.assertRaises(ValueError):
            ai_office.update_studio_task("st1", data_dir=self.data)
        with self.assertRaises(ValueError):
            ai_office.update_studio_task("st1", status="nope", data_dir=self.data)
        with self.assertRaises(ai_office.OfficeNotFound):
            ai_office.update_studio_task("nope", status="done", data_dir=self.data)

    def test_studio_log_add_and_delete(self):
        state = ai_office.add_studio_log("협업 결정 내용", from_="아리(@sagwa16)", date="2026-12-22",
                                         data_dir=self.data)
        first = state["studioLogs"][0]
        self.assertEqual(first["id"], "lg5")
        self.assertEqual(first["from"], "아리(@sagwa16)")
        self.assertEqual(first["date"], "2026-12-22")
        self.assertEqual(first["text"], "협업 결정 내용")
        self.assertEqual(len(state["studioLogs"]), 5)

        state = ai_office.add_studio_log("기본값 로그", data_dir=self.data)
        self.assertEqual(state["studioLogs"][0]["from"], "피클")
        self.assertRegex(state["studioLogs"][0]["date"], r"^\d{4}-\d{2}-\d{2}$")

        state = ai_office.delete_studio_log("lg5", data_dir=self.data)
        self.assertNotIn("lg5", [l["id"] for l in state["studioLogs"]])
        with self.assertRaises(ai_office.OfficeNotFound):
            ai_office.delete_studio_log("lg5", data_dir=self.data)

        for kwargs in ({"text": ""}, {"text": "x" * 501}, {"text": "내용", "date": "2026-13-01"},
                       {"text": "내용", "from_": ""}, {"text": "내용", "from_": 3}, {"text": 7}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    ai_office.add_studio_log(data_dir=self.data, **kwargs)

    def test_pickle_reply_add_update_delete_and_validation(self):
        state = ai_office.add_pickle_reply(
            "ari", "그대로 진행해 줘",
            context={"at": "2026-12-22T03:12", "title": "아리 회신", "summary": "요약"},
            data_dir=self.data)
        first = state["pickleReplies"][0]
        self.assertEqual(first["id"], "rp1")
        self.assertEqual(first["who"], "ari")
        self.assertEqual(first["name"], "아리")
        self.assertEqual(first["handle"], "@sagwa16")
        self.assertEqual(first["message"], "그대로 진행해 줘")
        self.assertEqual(first["status"], "saved")
        self.assertIn("아리 회신", first["context"])
        self.assertIn("요약", first["context"])
        self.assertRegex(first["createdAt"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")

        state = ai_office.add_pickle_reply("lemon", "리뷰 반영 부탁해", context="레몬 회신",
                                           status="draft", data_dir=self.data)
        self.assertEqual(state["pickleReplies"][0]["id"], "rp2")
        self.assertEqual(state["pickleReplies"][0]["name"], "레몬")
        self.assertEqual(state["pickleReplies"][0]["handle"], "@pikeul251")
        self.assertEqual(state["pickleReplies"][0]["status"], "draft")
        self.assertEqual([r["id"] for r in state["pickleReplies"]], ["rp2", "rp1"])

        state = ai_office.update_pickle_reply("rp1", status="sent", data_dir=self.data)
        self.assertEqual(state["pickleReplies"][1]["status"], "sent")
        state = ai_office.update_pickle_reply("rp1", message="고친 답장", data_dir=self.data)
        self.assertEqual(state["pickleReplies"][1]["message"], "고친 답장")

        state = ai_office.delete_pickle_reply("rp1", data_dir=self.data)
        self.assertEqual([r["id"] for r in state["pickleReplies"]], ["rp2"])
        with self.assertRaises(ai_office.OfficeNotFound):
            ai_office.delete_pickle_reply("rp1", data_dir=self.data)

        for kwargs in ({"who": "nobody", "message": "안녕"},
                       {"who": "ari", "message": ""},
                       {"who": "ari", "message": "x" * 1001},
                       {"who": "ari", "message": "안녕", "status": "done"},
                       {"who": "ari", "message": "안녕", "context": 5}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    ai_office.add_pickle_reply(data_dir=self.data, **kwargs)
        with self.assertRaises(ValueError):
            ai_office.update_pickle_reply("rp2", data_dir=self.data)
        with self.assertRaises(ai_office.OfficeNotFound):
            ai_office.update_pickle_reply("nope", status="sent", data_dir=self.data)

    def test_progress_weights_and_approvals(self):
        state = self.state()
        prog = state["progress"]
        # 보드 21건 중 7건 완료 · 협업 5건: 완료 1 · 검토 2 · 진행 0 · 대기 2 → 가중 2.5
        self.assertEqual(prog["board"], {"done": 7, "total": 21, "pct": 33})
        self.assertEqual(prog["studio"]["done"], 1)
        self.assertEqual(prog["studio"]["review"], 2)
        self.assertEqual(prog["studio"]["doing"], 0)
        self.assertEqual(prog["studio"]["todo"], 2)
        self.assertEqual(prog["studio"]["total"], 5)
        self.assertEqual(prog["studio"]["weighted"], 2.5)
        self.assertEqual(prog["studio"]["pct"], 50)
        self.assertEqual(prog["total"], 26)
        self.assertEqual(prog["pct"], 37)                 # 9.5 / 26 = 36.54% → 37
        self.assertEqual(prog["done"], 8)
        self.assertEqual(prog["active"], 2)
        self.assertEqual(prog["wait"], 16)
        self.assertEqual(prog["teams"]["lead"], {"done": 7, "total": 21, "pct": 33})
        self.assertEqual(prog["teams"]["D"], {"done": 1, "total": 2, "pct": 50})
        self.assertEqual(prog["teams"]["F"], {"done": 2, "total": 3, "pct": 67})
        # 대표님 승인 대기: 브리핑 2 · B · D · E · F · 협업 st4 = 7건
        self.assertEqual(prog["approvalCount"], 7)
        self.assertEqual(len(prog["approvals"]), 7)
        tags = [a["tag"] for a in prog["approvals"]]
        self.assertEqual(tags.count("총괄 브리핑"), 2)
        self.assertIn("협업 스튜디오", tags)
        for item in prog["approvals"]:
            self.assertIn(item["field"], ("dev", "ops", "collab"))
            self.assertTrue(item["text"])

    def test_progress_recalculates_as_work_changes(self):
        # 협업 작업을 완료로 더하면 가중 완료 +1, 전체 +1 → 10.5 / 27 = 38.89% → 39
        state = ai_office.add_studio_task("완료된 협업 작업", status="done", data_dir=self.data)
        self.assertEqual(state["progress"]["pct"], 39)
        self.assertEqual(state["progress"]["done"], 9)
        self.assertEqual(state["progress"]["studio"]["done"], 2)
        self.assertEqual(state["progress"]["wait"], 16)
        # 보드 할 일 하나를 완료로 → 11.5 / 27 = 42.59% → 43
        state = ai_office.toggle_todo("A", "a2", done=True, data_dir=self.data)
        self.assertEqual(state["progress"]["pct"], 43)
        self.assertEqual(state["progress"]["done"], 10)
        self.assertEqual(state["progress"]["wait"], 15)
        self.assertEqual(state["progress"]["teams"]["A"]["done"], 2)
        # 하고 있음(0.5)으로 되돌리면 8 + 1 + 2*0.75 + 0.5 + 1 = 11 / 27 = 40.74% → 41
        task_id = state["studioTasks"][0]["id"]
        state = ai_office.update_studio_task(task_id, status="doing", data_dir=self.data)
        self.assertEqual(state["progress"]["pct"], 41)
        self.assertEqual(state["progress"]["active"], 3)

    def test_old_file_migrates_and_empty_lists_stay_empty(self):
        # PR #89 형식(새 칸이 없는 파일)을 읽으면 협업 스튜디오 · 피드백은 시드로, 답장은 빈 목록으로 채웁니다
        old = ai_office.default_seed("2026-12-21")
        for key in ("studio_tasks", "studio_logs", "pickle_feedback", "pickle_replies"):
            old.pop(key)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        state = ai_office.get_office_state(data_dir=self.data)
        self.assertEqual(len(state["studioTasks"]), 5)
        self.assertEqual(len(state["studioLogs"]), 4)
        self.assertEqual(len(state["pickleFeedback"]), 3)
        self.assertEqual(state["pickleReplies"], [])

        # 사용자가 전부 지운 빈 목록은 시드로 되돌리지 않습니다 · 잘못된 값은 안전한 값으로
        doc = json.loads(self.path.read_text(encoding="utf-8"))
        doc["studio_tasks"] = []
        doc["studio_logs"] = []
        doc["pickle_replies"] = [{"id": "rp9", "who": "ari", "message": "남긴 답장", "status": "bogus"}]
        doc["pickle_feedback"] = [{"who": "ari", "name": "아리", "title": "최신"}]
        self.path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        state = ai_office.get_office_state(data_dir=self.data)
        self.assertEqual(state["studioTasks"], [])
        self.assertEqual(state["studioLogs"], [])
        self.assertEqual(len(state["pickleReplies"]), 1)
        self.assertEqual(state["pickleReplies"][0]["status"], "saved")
        self.assertEqual(len(state["pickleFeedback"]), 1)

        # 잘못된 항목은 걸러내고 상태 · 마감일은 안전한 값으로 맞춥니다
        doc["studio_tasks"] = [
            {"id": "x1", "title": "  제목  ", "status": "weird", "priority": "urgent", "due": "2026-02-30"},
            {"id": "x2", "title": ""},
            "문자열",
        ]
        doc["studio_logs"] = [{"id": "l1", "text": ""}, {"id": "l2", "text": "남는 로그", "from": 5, "date": "nope"}]
        self.path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        state = ai_office.get_office_state(data_dir=self.data)
        self.assertEqual(len(state["studioTasks"]), 1)
        task = state["studioTasks"][0]
        self.assertEqual((task["title"], task["status"], task["priority"], task["due"]), ("제목", "todo", "normal", ""))
        self.assertEqual(len(state["studioLogs"]), 1)
        self.assertEqual(state["studioLogs"][0]["from"], "피클")

    def test_studio_and_reply_state_are_deep_copied(self):
        ai_office.add_pickle_reply("pickle3", "확인 부탁해", data_dir=self.data)
        state = self.state()
        state["studioTasks"][0]["title"] = "바깥에서 고침"
        state["studioLogs"][0]["text"] = "오염"
        state["pickleFeedback"][0]["summary"] = "오염"
        state["pickleReplies"][0]["message"] = "오염"
        state["progress"]["approvals"].clear()
        again = self.state()
        self.assertNotEqual(again["studioTasks"][0]["title"], "바깥에서 고침")
        self.assertNotEqual(again["studioLogs"][0]["text"], "오염")
        self.assertNotEqual(again["pickleFeedback"][0]["summary"], "오염")
        self.assertNotEqual(again["pickleReplies"][0]["message"], "오염")
        self.assertTrue(again["progress"]["approvals"])

    def _todo(self, state, team, todo_id):
        for todo in state["teams"][team]["todos"]:
            if todo["id"] == todo_id:
                return todo
        return None


class AiOfficeApiTest(unittest.TestCase):
    """실제 server.py 사본을 띄워 HTTP 로만 확인합니다."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = make_copy(Path(cls._tmp.name))
        cls.srv = ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls._tmp.cleanup()

    def test_01_get_state_and_static_block(self):
        status, doc = self.srv.json("/api/ai-office")
        self.assertEqual(status, 200, doc)
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["teamOrder"], SEED_TEAM_KEYS)
        self.assertEqual(doc["teams"]["A"]["name"], "A팀 · Jin")
        self.assertEqual(doc["briefing"]["date"], doc["date"])
        self.assertIn("아리(@sagwa16)", doc["assignees"])
        self.assertEqual(doc["stats"]["teams"], 7)
        saved = self.base / "data" / "ai_office.json"
        self.assertTrue(saved.is_file())
        self.assertIn("총괄 피클", saved.read_text(encoding="utf-8"))
        # 깨진 사본(.broken)도 정적 서빙으로 내보내지 않습니다
        broken = self.base / "data" / "ai_office.json.broken"
        broken.write_text("총괄 피클 유출 표지 {broken", encoding="utf-8")
        for path in ("/data/ai_office.json", "/data/ai_office.json.tmp", "/data/ai_office.json.broken",
                     "/data/AI_OFFICE.JSON.BROKEN", "/data/ai_office.json.broken.", "/data/AI_OFFICE.json"):
            sub, raw = self.srv.get(path)
            self.assertIn(sub, (403, 404), path)
            self.assertNotIn("총괄 피클", raw.decode("utf-8", "replace"))
        # 잘못된 요청 방식
        status, doc = self.srv.json("/api/ai-office/team")
        self.assertEqual(status, 405, doc)
        self.assertEqual(doc["error"], "method_not_allowed")

    def test_02_team_update_assignee_and_errors(self):
        before = self.srv.json("/api/ai-office")[1]["teams"]["D"]
        status, doc = self.srv.json("/api/ai-office/team", "POST", {
            "team": "D", "memo": "한글 메모 · PDF 대상 확정 대기", "assignee": "피클 · 대표님",
            "channel": "정산·내역서 협업", "status": "대기"})
        self.assertEqual(status, 200, doc)
        team = doc["teams"]["D"]
        self.assertEqual(team["memo"], "한글 메모 · PDF 대상 확정 대기")
        self.assertEqual(team["assignee"], "피클 · 대표님")
        self.assertEqual(team["channel"], "정산·내역서 협업")
        self.assertEqual(team["status"], "대기")
        # 다시 읽어도 저장됨
        status, again = self.srv.json("/api/ai-office")
        self.assertEqual(again["teams"]["D"]["assignee"], "피클 · 대표님")

        # 담당자만 바꾸기 (다른 칸 유지)
        status, doc = self.srv.json("/api/ai-office/team", "POST", {"team": "D", "assignee": "피클"})
        self.assertEqual(status, 200, doc)
        self.assertEqual(doc["teams"]["D"]["assignee"], "피클")
        self.assertEqual(doc["teams"]["D"]["memo"], "한글 메모 · PDF 대상 확정 대기")

        # 없음 → 404 · 잘못된 입력 → 400
        status, doc = self.srv.json("/api/ai-office/team", "POST", {"team": "Z", "name": "없음"})
        self.assertEqual((status, doc["error"]), (404, "not_found"), doc)
        status, doc = self.srv.json("/api/ai-office/team", "POST", {"team": "D", "name": "  "})
        self.assertEqual((status, doc["error"]), (400, "invalid_body"), doc)
        status, doc = self.srv.json("/api/ai-office/team", "POST", {"team": "D", "assignee": 3})
        self.assertEqual((status, doc["error"]), (400, "invalid_body"), doc)
        status, doc = self.srv.json("/api/ai-office/team", "POST", {})
        self.assertEqual(status, 400, doc)
        status, doc = self.srv.json("/api/ai-office/team", "POST", {"team": "D"},
                                    headers={"Origin": "http://evil.example"})
        self.assertEqual((status, doc["error"]), (403, "local_origin_required"), doc)

        # 처음 값으로 되돌리기
        status, doc = self.srv.json("/api/ai-office/team", "POST", {
            "team": "D", "memo": before["memo"], "assignee": before["assignee"],
            "channel": before["channel"], "status": before["status"]})
        self.assertEqual(status, 200, doc)

    def test_03_todo_actions(self):
        status, doc = self.srv.json("/api/ai-office/todo", "POST", {
            "team": "F", "action": "add", "text": "비서실 HTTP 시험 할 일",
            "assignee": "아리(@sagwa16)", "channel": "자동화·루틴 점검"})
        self.assertEqual(status, 200, doc)
        added = doc["teams"]["F"]["todos"][-1]
        self.assertEqual(added["text"], "비서실 HTTP 시험 할 일")
        self.assertEqual(added["assignee"], "아리(@sagwa16)")
        self.assertEqual(added["channel"], "자동화·루틴 점검")
        self.assertFalse(added["done"])
        tid = added["id"]

        status, doc = self.srv.json("/api/ai-office/todo", "POST",
                                    {"team": "F", "action": "toggle", "id": tid})
        self.assertEqual(status, 200, doc)
        self.assertTrue(self._todo(doc, "F", tid)["done"])
        status, doc = self.srv.json("/api/ai-office/todo", "POST",
                                    {"team": "F", "action": "toggle", "id": tid, "done": False})
        self.assertFalse(self._todo(doc, "F", tid)["done"])

        status, doc = self.srv.json("/api/ai-office/todo", "POST", {
            "team": "F", "action": "update", "id": tid, "text": "할 일 내용 고침",
            "assignee": "레몬(@pikeul251)", "channel": "레몬·아리 개발 협업 루프"})
        self.assertEqual(status, 200, doc)
        todo = self._todo(doc, "F", tid)
        self.assertEqual(todo["text"], "할 일 내용 고침")
        self.assertEqual(todo["assignee"], "레몬(@pikeul251)")
        self.assertEqual(todo["channel"], "레몬·아리 개발 협업 루프")

        status, doc = self.srv.json("/api/ai-office/todo", "POST",
                                    {"team": "F", "action": "delete", "id": tid})
        self.assertEqual(status, 200, doc)
        self.assertIsNone(self._todo(doc, "F", tid))

        # 오류 — 없는 팀/할 일 404, 잘못된 action·빈 문자열·잘못된 done 400
        status, doc = self.srv.json("/api/ai-office/todo", "POST",
                                    {"team": "F", "action": "delete", "id": tid})
        self.assertEqual((status, doc["error"]), (404, "not_found"), doc)
        status, doc = self.srv.json("/api/ai-office/todo", "POST",
                                    {"team": "Z", "action": "add", "text": "x"})
        self.assertEqual((status, doc["error"]), (404, "not_found"), doc)
        status, doc = self.srv.json("/api/ai-office/todo", "POST",
                                    {"team": "F", "action": "explode", "id": "f1"})
        self.assertEqual((status, doc["error"]), (400, "invalid_action"), doc)
        status, doc = self.srv.json("/api/ai-office/todo", "POST",
                                    {"team": "F", "action": "add", "text": "   "})
        self.assertEqual((status, doc["error"]), (400, "invalid_body"), doc)
        status, doc = self.srv.json("/api/ai-office/todo", "POST",
                                    {"team": "F", "action": "toggle", "id": "f1", "done": "yes"})
        self.assertEqual((status, doc["error"]), (400, "invalid_body"), doc)
        status, doc = self.srv.json("/api/ai-office/todo", "POST",
                                    {"team": "F", "action": "update", "id": "f1", "assignee": 9})
        self.assertEqual((status, doc["error"]), (400, "invalid_body"), doc)
        # 다른 기기(Origin)에서는 읽기 전용 — 바꾸는 요청은 403
        status, doc = self.srv.json("/api/ai-office/todo", "POST",
                                    {"team": "F", "action": "add", "text": "외부에서 시도"},
                                    headers={"Origin": "http://evil.example"})
        self.assertEqual((status, doc["error"]), (403, "local_origin_required"), doc)
        status, doc = self.srv.json("/api/ai-office", "POST", {"x": 1})
        self.assertEqual((status, doc["error"]), (405, "method_not_allowed"), doc)

    def test_04_briefing_update_and_errors(self):
        before = self.srv.json("/api/ai-office")[1]["briefing"]
        status, doc = self.srv.json("/api/ai-office/briefing", "POST", {
            "title": "총괄 브리핑 · HTTP 시험", "summary": "요약을 바꿨어요 — 한글 확인",
            "points": ["첫째 항목", "둘째 항목"],
            "todos": [{"text": "담당자 있는 할 일", "assignee": "클로드", "channel": "클로드 검토·병합"},
                      {"text": "체크한 할 일", "assignee": "피클", "done": True}],
            "date": "2026-12-21"})
        self.assertEqual(status, 200, doc)
        brief = doc["briefing"]
        self.assertEqual(brief["title"], "총괄 브리핑 · HTTP 시험")
        self.assertEqual(brief["summary"], "요약을 바꿨어요 — 한글 확인")
        self.assertEqual(brief["points"], ["첫째 항목", "둘째 항목"])
        self.assertEqual(brief["todos"][0]["assignee"], "클로드")
        self.assertTrue(brief["todos"][1]["done"])

        for payload in ({"title": ""}, {"date": "2026-02-30"}, {"points": "x"},
                        {"todos": [{"text": ""}]}):
            with self.subTest(payload=payload):
                status, doc = self.srv.json("/api/ai-office/briefing", "POST", payload)
                self.assertEqual((status, doc["error"]), (400, "invalid_body"), doc)
        status, doc = self.srv.json("/api/ai-office/briefing", "POST", {})
        self.assertEqual(status, 400, doc)

        # 원래 브리핑으로 되돌리기
        status, doc = self.srv.json("/api/ai-office/briefing", "POST", {
            "title": before["title"], "summary": before["summary"], "points": before["points"],
            "todos": before["todos"], "date": before["date"]})
        self.assertEqual(status, 200, doc)
        self.assertEqual(doc["briefing"]["title"], before["title"])


    def test_05_studio_task_and_log_actions_and_errors(self):
        status, doc = self.srv.json("/api/ai-office/studio", "POST", {
            "kind": "task", "action": "add", "title": "HTTP 협업 작업",
            "owner": "레몬(@pikeul251)", "priority": "high", "due": "2026-12-23", "note": "HTTP 메모"})
        self.assertEqual(status, 200, doc)
        task = doc["studioTasks"][0]
        self.assertEqual(task["title"], "HTTP 협업 작업")
        self.assertEqual(task["owner"], "레몬(@pikeul251)")
        self.assertEqual(task["status"], "todo")
        self.assertEqual(task["priority"], "high")
        self.assertEqual(task["due"], "2026-12-23")
        tid = task["id"]
        self.assertIn("progress", doc)
        self.assertEqual(doc["progress"]["studio"]["total"], len(doc["studioTasks"]))

        status, doc = self.srv.json("/api/ai-office/studio", "POST", {
            "kind": "task", "action": "update", "id": tid, "status": "review", "priority": "normal"})
        self.assertEqual(status, 200, doc)
        self.assertEqual(doc["studioTasks"][0]["status"], "review")
        self.assertEqual(doc["studioTasks"][0]["priority"], "normal")

        status, doc = self.srv.json("/api/ai-office/studio", "POST", {
            "kind": "log", "action": "add", "from": "아리(@sagwa16)", "text": "HTTP 협업 로그"})
        self.assertEqual(status, 200, doc)
        self.assertEqual(doc["studioLogs"][0]["text"], "HTTP 협업 로그")
        self.assertEqual(doc["studioLogs"][0]["from"], "아리(@sagwa16)")
        lid = doc["studioLogs"][0]["id"]

        status, doc = self.srv.json("/api/ai-office/studio", "POST", {"kind": "log", "action": "delete", "id": lid})
        self.assertEqual(status, 200, doc)
        self.assertNotIn(lid, [l["id"] for l in doc["studioLogs"]])

        status, doc = self.srv.json("/api/ai-office/studio", "POST", {"kind": "task", "action": "delete", "id": tid})
        self.assertEqual(status, 200, doc)
        self.assertNotIn(tid, [t["id"] for t in doc["studioTasks"]])

        bad = ()
        for payload, err in (
            ({"kind": "memo", "action": "add", "title": "x"}, "invalid_kind"),
            ({"kind": "task", "action": "toggle", "id": tid}, "invalid_action"),
            ({"kind": "task", "action": "add", "title": ""}, "invalid_body"),
            ({"kind": "task", "action": "add", "title": "제목", "status": "blocked"}, "invalid_body"),
            ({"kind": "task", "action": "add", "title": "제목", "priority": "low"}, "invalid_body"),
            ({"kind": "task", "action": "add", "title": "제목", "due": "2026-02-30"}, "invalid_body"),
            ({"kind": "task", "action": "update", "id": tid}, "invalid_body"),
            ({"kind": "log", "action": "add", "text": ""}, "invalid_body"),
            ({"kind": "log", "action": "update", "id": lid, "text": "x"}, "invalid_action"),
        ):
            with self.subTest(payload=payload):
                status, doc = self.srv.json("/api/ai-office/studio", "POST", payload)
                self.assertEqual(status, 400, doc)
                self.assertEqual(doc["error"], err)
        status, doc = self.srv.json("/api/ai-office/studio", "POST", {"kind": "task", "action": "update", "id": "nope", "status": "done"})
        self.assertEqual((status, doc["error"]), (404, "not_found"), doc)
        status, doc = self.srv.json("/api/ai-office/studio", "POST", {"kind": "log", "action": "delete", "id": "nope"})
        self.assertEqual((status, doc["error"]), (404, "not_found"), doc)
        status, doc = self.srv.json("/api/ai-office/studio")
        self.assertEqual((status, doc["error"]), (405, "method_not_allowed"), doc)
        status, doc = self.srv.json("/api/ai-office/studio", "POST", {"kind": "task", "action": "add", "title": "외부"},
                                    headers={"Origin": "http://evil.example"})
        self.assertEqual((status, doc["error"]), (403, "local_origin_required"), doc)

    def test_06_pickle_reply_actions_and_errors(self):
        status, doc = self.srv.json("/api/ai-office/reply", "POST", {
            "action": "add", "who": "lemon", "message": "리뷰 반영 부탁해", "context": "레몬 회신 요약"})
        self.assertEqual(status, 200, doc)
        reply = doc["pickleReplies"][0]
        self.assertEqual(reply["who"], "lemon")
        self.assertEqual(reply["name"], "레몬")
        self.assertEqual(reply["handle"], "@pikeul251")
        self.assertEqual(reply["message"], "리뷰 반영 부탁해")
        self.assertEqual(reply["status"], "saved")
        self.assertIn("레몬 회신 요약", reply["context"])
        rid = reply["id"]

        status, doc = self.srv.json("/api/ai-office/reply", "POST", {"action": "update", "id": rid, "status": "sent"})
        self.assertEqual(status, 200, doc)
        self.assertEqual(doc["pickleReplies"][0]["status"], "sent")

        status, doc = self.srv.json("/api/ai-office/reply", "POST", {"action": "delete", "id": rid})
        self.assertEqual(status, 200, doc)
        self.assertNotIn(rid, [r["id"] for r in doc["pickleReplies"]])

        for payload, err in (
            ({"action": "add", "who": "nobody", "message": "안녕"}, "invalid_body"),
            ({"action": "add", "who": "ari", "message": ""}, "invalid_body"),
            ({"action": "add", "who": "ari", "message": "안녕", "status": "done"}, "invalid_body"),
            ({"action": "update", "id": rid}, "invalid_body"),
            ({"action": "send", "id": rid}, "invalid_action"),
        ):
            with self.subTest(payload=payload):
                status, doc = self.srv.json("/api/ai-office/reply", "POST", payload)
                self.assertEqual(status, 400, doc)
                self.assertEqual(doc["error"], err)
        status, doc = self.srv.json("/api/ai-office/reply", "POST", {"action": "update", "id": "nope", "status": "sent"})
        self.assertEqual((status, doc["error"]), (404, "not_found"), doc)
        status, doc = self.srv.json("/api/ai-office/reply")
        self.assertEqual((status, doc["error"]), (405, "method_not_allowed"), doc)

    def test_07_progress_exposed_and_recomputed(self):
        status, before = self.srv.json("/api/ai-office")
        self.assertEqual(status, 200, before)

        def expected(doc):
            board = doc["progress"]["board"]
            st = doc["progress"]["studio"]
            done_w = board["done"] + st["done"] + st["review"] * 0.75 + st["doing"] * 0.5
            total = board["total"] + st["total"]
            return int(done_w / total * 100 + 0.5) if total else 0

        self.assertEqual(before["progress"]["pct"], expected(before))
        self.assertEqual(before["progress"]["approvalCount"], len(before["progress"]["approvals"]))
        self.assertEqual(set(before["progress"]["teams"]), set(SEED_TEAM_KEYS))
        self.assertEqual(before["progress"]["total"], before["progress"]["board"]["total"] + before["progress"]["studio"]["total"])

        status, doc = self.srv.json("/api/ai-office/studio", "POST", {
            "kind": "task", "action": "add", "title": "진행률 시험", "status": "doing"})
        self.assertEqual(status, 200, doc)
        tid = doc["studioTasks"][0]["id"]
        self.assertEqual(doc["progress"]["studio"]["doing"], before["progress"]["studio"]["doing"] + 1)
        self.assertEqual(doc["progress"]["pct"], expected(doc))

        status, doc = self.srv.json("/api/ai-office/studio", "POST", {"kind": "task", "action": "delete", "id": tid})
        self.assertEqual(status, 200, doc)
        self.assertEqual(doc["progress"]["pct"], before["progress"]["pct"])

        # 저장된 파일에도 새 칸이 UTF-8 로 남습니다
        raw = (self.base / "data" / "ai_office.json").read_text(encoding="utf-8")
        for key in ("studio_tasks", "studio_logs", "pickle_feedback", "pickle_replies"):
            self.assertIn('"%s"' % key, raw)

    def _todo(self, doc, team, todo_id):
        for todo in doc["teams"][team]["todos"]:
            if todo["id"] == todo_id:
                return todo
        return None


class AiOfficeFrontendWiringTest(unittest.TestCase):
    """브라우저 없이 화면 연결(탭 · API 경로 · 담당자 필터 · 반응형 CSS)을 확인합니다."""

    def test_frontend_wired(self):
        index = (ROOT / "index.html").read_text(encoding="utf-8")
        app = (ROOT / "app.js").read_text(encoding="utf-8")
        css = (ROOT / "styles.css").read_text(encoding="utf-8")
        server = (ROOT / "server.py").read_text(encoding="utf-8")

        self.assertEqual(index.count('data-tab="office"'), 2)       # 사이드바 + 하단 탭바
        self.assertIn('id="i-brief"', index)
        self.assertIn('id="nav-badge-office"', index)
        self.assertIn('id="tab-badge-office"', index)

        tabs_line = next(line for line in app.splitlines() if line.strip().startswith("var TABS ="))
        self.assertIn("'office'", tabs_line)
        self.assertIn("office: { title: 'AI 비서실'", app)
        self.assertIn("office: viewOffice", app)
        for needle in ("/api/ai-office", "/api/ai-office/team", "/api/ai-office/todo",
                       "/api/ai-office/briefing", "/api/ai-office/studio", "/api/ai-office/reply",
                       "/api/actions/command", "data-ofc-form", 'data-ofc="filter"',
                       "officeAssigneeSelect", "officeMatches", "officeRowsByAssignee",
                       "brief-todo", "function officeReadOnly()", "OF.saving",
                       "if (OF.saving) return Promise.resolve(null);",
                       "officeAssigneeList(OF.doc || {})", "officeAssigneeList(doc).map",
                       # 구역 서브탭 · 쪽 넘김 바 · 진행률 · 오피스 평면도 · 협업 스튜디오 · 피클 답장
                       'data-ofc="subtab"', 'data-ofc="page-prev"', 'data-ofc="page-next"',
                       'id="ofc-pager"', "ofc-pager-label", "AI 오피스", "팀별 보드 A~F",
                       "협업 스튜디오·로그·피클 답장", "대표 진행률·팀 한눈에",
                       "지금 돌아가는 일·승인 대기", "오피스 평면도·일시키기",
                       "function officeProgress(doc)", "officeProgress(doc)",
                       "function officeSetSubtab(id)", "function officeGoPage(delta)",
                       "studioTasks", "studioLogs", "pickleFeedback", "pickleReplies",
                       'data-ofc-form="studio-task"', 'data-ofc-form="studio-log"',
                       'data-ofc-form="reply"', 'data-ofc-form="order"',
                       'data-ofc="order-toggle"', 'data-ofc="reply-pick"', 'data-ofc-input="reply-msg"',
                       "officeFastMode", "officeFastChip", "officeFeedbackContext", 'id="ofc-seat-detail"'):
            self.assertIn(needle, app, needle)
        # 바꾸는 요청(officePost · 체크 변경)은 officeReadOnly() 가드 뒤에 있습니다
        post_body = app.split("function officePost(path, body, okMsg) {", 1)[1].split("\n  }", 1)[0]
        self.assertIn("if (officeReadOnly()) {", post_body)
        self.assertIn("if (OF.saving) return Promise.resolve(null);", post_body)
        change_tail = app.split("document.addEventListener('change', function (e) {", 1)[1]
        change_body = change_tail.split("var kind = t.getAttribute('data-ofc-check');", 1)[1].split("if (kind === 'todo') {", 1)[0]
        self.assertIn("if (officeReadOnly()) {", change_body)

        self.assertIn(".ofc-grid", css)
        self.assertIn(".ofc-assign-grid", css)
        self.assertIn("repeat(7,minmax(0,1fr))", css)
        self.assertIn("@media (max-width:860px)", css)
        # 320~380px 좁은 화면: 탭바 가로 스크롤 · 간격 축소
        self.assertIn("@media (max-width:380px)", css)
        narrow = css.split("@media (max-width:380px)", 1)[1]
        self.assertIn(".tabbar{display:flex", narrow)
        self.assertIn("overflow-x:auto", narrow)
        self.assertIn(".tabbar .tab-item{flex:1 0 auto;min-width:42px", narrow)
        # 비서실 확장 CSS — 하단 고정 넘김 바(44px 이상 · safe-area) · 구역 탭 · 평면도 · 스튜디오 · 답장
        for needle in (".ofc-subnav{", ".ofc-pager{position:fixed", "min-height:44px",
                       "env(safe-area-inset-bottom)", "body.office-pager-on .view",
                       "body.office-pager-on .fab", ".ofc-page{display:flex",
                       ".ofc-ovteams{display:grid", ".ofc-seat-grid{display:grid",
                       ".ofc-map{", ".ofc-pf-card{", ".ofc-rp-msg{", ".ofc-strow{"):
            self.assertIn(needle, css, needle)

        for route in ('"/api/ai-office"', '"/api/ai-office/team"',
                      '"/api/ai-office/todo"', '"/api/ai-office/briefing"',
                      '"/api/ai-office/studio"', '"/api/ai-office/reply"',
                      '"ai_office.json"', '"ai_office.json.broken"'):
            self.assertIn(route, server, route)
        self.assertIn("def _api_ai_office_studio", server)
        self.assertIn("def _api_ai_office_reply", server)


if __name__ == "__main__":
    unittest.main()
