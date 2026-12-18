#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PR · CI 추적 강화 검사 (Jin 계획 1차)

- 수집기: mm-kakaobot 저장소를 PR · 검사 상태와 함께 모으고, 한 저장소가 막혀도 나머지는 계속 모읍니다.
- 상태 생성: mm-kakaobot PR 이 결과물 · 개발·점검팀 루프 줄에 들어가고, 기본값(공개본)에서는 제목을 가립니다.
  이 PC 화면용(`build(public=False)` · `--local`)일 때만 제목을 그대로 씁니다.
- 작업방: 답 · 요청 글의 PR 주소 · owner/repo#번호 · PR #번호를 linkedPrs 로 남깁니다.
- 서버: /api/rooms 가 LIVE 상태와 맞춰 검사 배지(통과 · 실패 · 도는 중)를 붙입니다.

AI CLI · 네트워크는 쓰지 않습니다 (수집은 run() 을 가짜로 바꿔 확인).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import build_live_state  # noqa: E402
import collect_live_sources  # noqa: E402
import rooms  # noqa: E402
from rooms import RoomStore  # noqa: E402

KAKAO = "01023978629/mm-kakaobot"
JIN = "01023978629/Jin"


def check(name, conclusion):
    return {"__typename": "CheckRun", "name": name, "status": "COMPLETED",
            "conclusion": conclusion, "workflowName": "tests"}


class CollectorTest(unittest.TestCase):
    """수집기가 요청한 저장소를 모두 돌고, 하나가 실패해도 멈추지 않습니다."""

    def test_kakaobot_repo_is_in_the_list(self):
        self.assertIn(KAKAO, collect_live_sources.REPOS)
        self.assertEqual(collect_live_sources.REPOS[0], JIN)
        self.assertIn("statusCheckRollup", collect_live_sources.PR_FIELDS)

    def test_every_repo_is_collected_with_check_status(self):
        with tempfile.TemporaryDirectory() as out:
            def fake_run(cmd, timeout=120):
                if cmd[:3] == ["gh", "pr", "list"]:
                    return True, json.dumps([{"number": 4, "title": "카톡봇 PR", "state": "OPEN",
                                              "statusCheckRollup": [check("verify", "FAILURE")]}])
                return True, "[]"

            with patch.object(collect_live_sources, "run", side_effect=fake_run):
                collect_live_sources.collect_github(out)
            doc = json.loads((Path(out) / "github.json").read_text(encoding="utf-8"))
            for repo in collect_live_sources.REPOS:
                self.assertIn(repo, doc["repos"])
            pr = doc["repos"][KAKAO]["prs"][0]
            self.assertEqual(pr["statusCheckRollup"][0]["conclusion"], "FAILURE")

    def test_one_repo_failing_hard_keeps_others_and_previous(self):
        """권한 · 네트워크로 저장소 하나가 터져도(예외) 나머지는 새 값을, 그 저장소는 지난 값을 둡니다."""
        with tempfile.TemporaryDirectory() as out:
            path = Path(out) / "github.json"
            previous = {"repos": {repo: {"prs": [{"number": 1, "title": "지난 값"}]}
                                  for repo in collect_live_sources.REPOS}}
            path.write_text(json.dumps(previous, ensure_ascii=False), encoding="utf-8")

            def fake_run(cmd, timeout=120):
                if cmd[:3] == ["gh", "pr", "list"]:
                    if KAKAO in cmd:
                        raise RuntimeError("저장소 권한 없음")
                    return True, json.dumps([{"number": 2, "title": "새 값"}])
                return True, "[]"

            with patch.object(collect_live_sources, "run", side_effect=fake_run):
                collect_live_sources.collect_github(out)       # 예외가 올라오면 실패
            doc = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(doc["repos"][KAKAO]["prs"][0]["title"], "지난 값")
            self.assertEqual(doc["repos"][JIN]["prs"][0]["title"], "새 값")
            self.assertEqual(doc["repos"]["01023978629/hyeonjang"]["prs"][0]["title"], "새 값")


class LiveStateTest(unittest.TestCase):
    """mm-kakaobot PR 이 화면 상태(결과물 · 루프 · 팀)로 이어지고, 공개용에서는 제목을 가립니다."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.src = Path(self._tmp.name)
        self.now = datetime.fromisoformat("2026-12-18T09:00:00+09:00")

    def tearDown(self):
        self._tmp.cleanup()

    def write_sources(self, kakaobot_title="카톡봇 검사 고치기"):
        github = {
            "collectedAt": "2026-12-18T09:00+09:00",
            "repos": {
                JIN: {"prs": []},
                KAKAO: {"prs": [
                    {"number": 4, "title": kakaobot_title, "state": "OPEN", "isDraft": True,
                     "createdAt": "2026-12-18T00:10:00Z", "url": "https://github.com/%s/pull/4" % KAKAO,
                     "changedFiles": 3, "additions": 40, "deletions": 5,
                     "headRefName": "pickle/kakao-pr", "baseRefName": "main",
                     "statusCheckRollup": [check("ubuntu-latest · py3.12", "FAILURE")]},
                    {"number": 3, "title": "사진 저장 고치기", "state": "MERGED",
                     "mergedAt": "2026-12-18T01:30:00Z", "createdAt": "2026-12-17T01:00:00Z",
                     "url": "https://github.com/%s/pull/3" % KAKAO, "statusCheckRollup": []},
                ]},
            },
            "jinCommits": [],
        }
        (self.src / "github.json").write_text(json.dumps(github, ensure_ascii=False), encoding="utf-8")
        return github

    def build(self, **kw):
        doc = build_live_state.build(str(self.src), "2026-12-18", self.now, **kw)
        self.assertEqual(build_live_state.privacy_issues(json.dumps(doc, ensure_ascii=False), []), [])
        return doc

    def test_kakaobot_prs_reach_outputs_and_field_loop(self):
        self.write_sources()
        self.assertEqual(build_live_state.REPO_SHORT[KAKAO], "mm-kakaobot")
        self.assertEqual(build_live_state.REPO_TEAM["mm-kakaobot"], "field")
        doc = self.build()

        out = [o for o in doc["outputs"] if o["repo"] == "mm-kakaobot"]
        self.assertEqual(len(out), 2)
        opened = [o for o in out if o["prNumber"] == "4"][0]
        self.assertEqual(opened["team"], "field")
        self.assertTrue(opened["draft"])
        self.assertEqual(opened["pr"]["checks"][0]["ok"], False)        # 검사 실패가 화면 값으로
        self.assertIn("mm-kakaobot #4", opened["sub"])

        merged = [o for o in out if o["prNumber"] == "3"][0]
        self.assertEqual(merged["status"], "done")

        # 마감 점검(5단계)에 카톡봇 머지가 남습니다
        steps = doc["loops"]["2026-12-18"]["steps"][4]["tasks"]
        kakao = [t for t in steps if t["t"].startswith("mm-kakaobot PR")]
        self.assertEqual(len(kakao), 1)
        self.assertEqual(kakao[0]["team"], "field")
        self.assertIn("#3", kakao[0]["output"])

        field = [t for t in doc["teams"] if t["id"] == "field"][0]
        self.assertEqual(field["count"], 1)                             # 오늘 카톡봇 머지 1건
        self.assertIn("카톡봇", field["note"])

    def test_public_build_hides_private_repo_titles(self):
        self.write_sources(kakaobot_title="고객 글에서 읽은 내용 정리")
        # 기본값이 안전한 쪽 — 그냥 만들면 공개본이라 제목을 가립니다
        default = [o for o in self.build()["outputs"] if o["repo"] == "mm-kakaobot"]
        self.assertEqual({o["title"] for o in default}, {"비공개 저장소 PR"})
        public = [o for o in self.build(public=True)["outputs"] if o["repo"] == "mm-kakaobot"]
        self.assertEqual({o["title"] for o in public}, {"비공개 저장소 PR"})
        # 이 PC 화면용(live-state.local.json)만 제목 그대로
        local = [o for o in self.build(public=False)["outputs"] if o["repo"] == "mm-kakaobot"]
        self.assertIn("고객 글에서 읽은 내용 정리", [o["title"] for o in local])

    def test_public_build_hides_private_repo_branch_names(self):
        """공개본에서는 비공개 저장소 PR 의 작업 브랜치 이름(headRefName)도 가립니다."""
        self.write_sources()
        default = [o for o in self.build()["outputs"] if o["repo"] == "mm-kakaobot"]
        opened = [o for o in default if o["prNumber"] == "4"][0]
        self.assertEqual(opened["pr"]["head"], "private-branch")
        self.assertNotIn("pickle/kakao-pr", json.dumps(self.build(), ensure_ascii=False))
        public = [o for o in self.build(public=True)["outputs"] if o["repo"] == "mm-kakaobot"]
        self.assertEqual([o["pr"]["head"] for o in public if o["prNumber"] == "4"], ["private-branch"])
        self.assertNotIn("pickle/kakao-pr", json.dumps(self.build(public=True), ensure_ascii=False))
        # 이 PC 화면용(live-state.local.json)만 브랜치 이름 그대로
        local = [o for o in self.build(public=False)["outputs"] if o["repo"] == "mm-kakaobot"]
        self.assertIn("pickle/kakao-pr", [o["pr"]["head"] for o in local])


class BuildCliDefaultTest(unittest.TestCase):
    """명령줄 기본값 — 그냥 돌리면 공개본(비공개 저장소 PR 제목 가림), `--local` 이면 PC 화면용."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.src = self.tmp / "sources"
        self.src.mkdir()
        github = {"collectedAt": "2026-12-18T09:00+09:00",
                  "repos": {KAKAO: {"prs": [{"number": 4, "title": "고객 글에서 읽은 내용 정리",
                                              "state": "OPEN", "createdAt": "2026-12-18T00:10:00Z",
                                              "headRefName": "pickle/kakao-pr",
                                              "url": "https://github.com/%s/pull/4" % KAKAO}]}},
                  "jinCommits": []}
        (self.src / "github.json").write_text(json.dumps(github, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args):
        out = self.tmp / "live-state.json"
        # 글자판(cp949 콘솔)에서도 멈추지 않게 바이트로 받아 파일로만 확인합니다
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_live_state.py"),
                               "--sources", str(self.src), "--out", str(out)] + list(args),
                              capture_output=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        return json.loads(out.read_text(encoding="utf-8"))

    def titles(self, doc):
        return [o["title"] for o in doc["outputs"] if o["repo"] == "mm-kakaobot"]

    def test_default_is_public(self):
        self.assertEqual(self.titles(self.run_cli()), ["비공개 저장소 PR"])
        self.assertEqual(self.titles(self.run_cli("--public")), ["비공개 저장소 PR"])

    def test_local_keeps_titles(self):
        self.assertEqual(self.titles(self.run_cli("--local")), ["고객 글에서 읽은 내용 정리"])

    def test_public_cli_masks_private_branch_names(self):
        for args in ((), ("--public",)):
            doc = self.run_cli(*args)
            heads = [o["pr"]["head"] for o in doc["outputs"] if o["repo"] == "mm-kakaobot"]
            self.assertEqual(heads, ["private-branch"])
            self.assertNotIn("pickle/kakao-pr", json.dumps(doc, ensure_ascii=False))
        local = [o["pr"]["head"] for o in self.run_cli("--local")["outputs"] if o["repo"] == "mm-kakaobot"]
        self.assertEqual(local, ["pickle/kakao-pr"])


class RoomsPrLinkTest(unittest.TestCase):
    """작업방 답 · 요청 · 수정 요청 글에서 PR 참조를 찾아 방에 남깁니다."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jin-rooms-pr-"))
        self.store = RoomStore(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_refs_in_one_text(self):
        refs = rooms.pr_refs("주소 https://github.com/01023978629/Jin/pull/33 와 PR #12, "
                             "그리고 01023978629/mm-kakaobot#4 초안")
        self.assertEqual([(r["repo"], r["number"]) for r in refs],
                         [("01023978629/Jin", "33"), ("", "12"), ("01023978629/mm-kakaobot", "4")])
        self.assertEqual(refs[0]["url"], "https://github.com/01023978629/Jin/pull/33")
        self.assertEqual(refs[1]["url"], "")                            # 저장소가 둘이라 PR #12 에는 붙이지 않음

    def test_bare_ref_uses_repo_named_in_the_same_text(self):
        refs = rooms.pr_refs("https://github.com/01023978629/Jin/pull/3 확인하고 PR #4 도 봐요")
        self.assertEqual((refs[1]["repo"], refs[1]["url"]),
                         ("01023978629/Jin", "https://github.com/01023978629/Jin/pull/4"))

    def test_bare_ref_stays_unknown_when_text_names_two_repos(self):
        refs = rooms.pr_refs("https://github.com/a/b/pull/1 과 https://github.com/c/d/pull/2, PR #9")
        self.assertEqual((refs[2]["repo"], refs[2]["url"]), ("", ""))   # 어느 저장소인지 모르면 붙이지 않음

    def test_plain_text_has_no_refs(self):
        self.assertEqual(rooms.pr_refs("PR 없이 끝난 작업 보고입니다"), [])
        self.assertEqual(rooms.pr_refs(""), [])

    def test_room_keeps_refs_from_request_answer_and_revise(self):
        room = self.store.create_room("PR 확인", "https://github.com/01023978629/Jin/pull/33 부터 봐요")
        self.assertEqual(room["linkedPrs"], [{"repo": "01023978629/Jin", "number": "33",
                                              "url": "https://github.com/01023978629/Jin/pull/33"}])
        room = self.store.submit_answer("r1", "PR #33 은 통과, PR #99 는 대기", 1)
        got = [(p["repo"], p["number"]) for p in room["linkedPrs"]]
        self.assertEqual(got, [("01023978629/Jin", "33"), ("", "99")])
        room = self.store.revise("r1", "01023978629/manmool#290 도 같이 봐 주세요")
        self.assertEqual([p["number"] for p in room["linkedPrs"]], ["33", "99", "290"])
        # 파일에도 남고, 목록(요약) · 상세 둘 다에 실립니다
        saved = json.loads((self.tmp / "rooms.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["rooms"][0]["linkedPrs"]), 3)
        self.assertEqual(len(self.store.overview()["rooms"][0]["linkedPrs"]), 3)
        self.assertEqual(len(self.store.detail("r1")["linkedPrs"]), 3)

    def test_repo_known_later_fills_the_same_number(self):
        self.store.create_room("나중에 주소", "PR #7 봐 주세요")
        room = self.store.submit_answer("r1", "https://github.com/01023978629/hyeonjang/pull/7 열었어요", 1)
        self.assertEqual(len(room["linkedPrs"]), 1)
        self.assertEqual(room["linkedPrs"][0]["repo"], "01023978629/hyeonjang")
        self.assertEqual(room["linkedPrs"][0]["url"], "https://github.com/01023978629/hyeonjang/pull/7")

    def test_same_ref_twice_is_one_and_list_is_capped(self):
        self.store.create_room("중복", "PR #5 PR #5 https://github.com/a/b/pull/5")
        room = self.store.detail("r1")
        self.assertEqual(len(room["linkedPrs"]), 1)
        many = " ".join("https://github.com/a/b/pull/%d" % n for n in range(1, 21))
        room = self.store.submit_answer("r1", many, 1)
        self.assertEqual(len(room["linkedPrs"]), rooms.MAX_LINKED_PRS)
        # 20개가 한 글에 있으면 오래된 1~8 이 아니라 최신 9~20 이 남습니다
        self.assertEqual([p["number"] for p in room["linkedPrs"]],
                         [str(n) for n in range(9, 21)])

    def test_cap_keeps_the_latest_refs_when_the_room_grows(self):
        """방이 길어져 12개를 넘으면 오래된 참조가 빠지고 최신 참조가 남습니다."""
        room = {"linkedPrs": []}
        for n in range(1, 16):
            rooms.note_pr_refs(room, "https://github.com/a/b/pull/%d" % n)
        nums = [p["number"] for p in room["linkedPrs"]]
        self.assertEqual(len(nums), rooms.MAX_LINKED_PRS)
        self.assertEqual(nums, [str(n) for n in range(4, 16)])
        self.assertEqual(nums[-1], "15")
        for old in ("1", "2", "3"):
            self.assertNotIn(old, nums)
        # 긴 글 하나에서도 최신 것부터 남습니다
        refs = rooms.pr_refs(" ".join("https://github.com/a/b/pull/%d" % n for n in range(1, 21)))
        self.assertEqual([r["number"] for r in refs], [str(n) for n in range(9, 21)])

    def test_rooms_without_pr_links_have_empty_list(self):
        self.store.create_room("PR 없음", "그냥 정리해 주세요")
        self.assertEqual(self.store.detail("r1")["linkedPrs"], [])


class RoomsPrCiApiTest(unittest.TestCase):
    """실제 서버로 — 작업방에 붙은 PR 번호에 LIVE 검사 상태가 배지로 붙는지 확인합니다."""

    @classmethod
    def setUpClass(cls):
        import test_api
        cls.tmp = Path(tempfile.mkdtemp(prefix="jin-rooms-prci-"))
        cls.base = test_api.make_copy(cls.tmp)
        live = json.loads((cls.base / "data" / "live-state.json").read_text(encoding="utf-8"))
        live["outputs"] = [o for o in live.get("outputs") or []] + [{
            "id": "pr-mm-kakaobot-4", "type": "pr", "team": "field",
            "title": "카톡봇 검사 고치기", "sub": "mm-kakaobot #4 · 초안 PR · 깃허브에서 검토",
            "status": "working", "at": "", "step": 4, "draft": True,
            "url": "https://github.com/%s/pull/4" % KAKAO, "prNumber": "4", "repo": "mm-kakaobot",
            "pr": {"files": 3, "add": 40, "del": 5, "base": "main", "head": "", "fileList": [],
                   "checks": [{"name": "ubuntu-latest · py3.12", "ok": False}]},
        }]
        (cls.base / "data" / "live-state.json").write_text(json.dumps(live, ensure_ascii=False), encoding="utf-8")
        cls.srv = test_api.ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_room_detail_and_list_carry_ci_badges(self):
        s, doc = self.srv.json("/api/rooms", "POST", {"title": "PR 확인", "request": "둘 다 봐 주세요"})
        self.assertEqual(s, 200, doc)
        rid = doc["room"]["id"]
        self.assertEqual(doc["room"]["linkedPrs"], [])
        text = ("https://github.com/01023978629/Jin/pull/3 는 통과, "
                "https://github.com/%s/pull/4 는 검사 실패, PR #999 는 모르는 번호" % KAKAO)
        s, doc = self.srv.json("/api/rooms/%s/answer" % rid, "POST", {"text": text, "step": 1})
        self.assertEqual(s, 200, doc)
        s, doc = self.srv.json("/api/rooms/" + rid)
        self.assertEqual(s, 200)
        prs = {p["number"]: p for p in doc["room"]["linkedPrs"]}
        self.assertEqual(set(prs), {"3", "4", "999"})
        self.assertEqual(prs["4"]["ci"], "fail")                        # kakaobot 저장소 · 검사 실패
        self.assertEqual(prs["4"]["ciLabel"], "검사 실패 1건")
        self.assertTrue(prs["4"]["draft"])
        self.assertEqual(prs["3"]["ci"], "pass")                        # 저장소 이름이 달라도 짧은 이름으로 맞춤
        self.assertEqual(prs["3"]["state"], "open")
        self.assertNotIn("ci", prs["999"])                              # LIVE 에 없으면 번호만
        self.assertEqual(prs["999"]["url"], "")

        s, doc = self.srv.json("/api/rooms")
        listed = [r for r in doc["rooms"] if r["id"] == rid][0]
        self.assertEqual(len(listed["linkedPrs"]), 3)
        self.assertEqual(listed["linkedPrs"][1]["ci"], "fail")


if __name__ == "__main__":
    unittest.main()
