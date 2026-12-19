import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
APP = (ROOT / "app.js").read_text(encoding="utf-8")
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import server
from linked_prs import observations
from rooms import RoomError, RoomStore, note_pr_refs

EXPECTED_LINKED_PRS = 12
REPO = "01023978629/Jin"
STAMP = "2026-01-01T00:00:00Z"


def snapshot(state="OPEN", stamp=STAMP, checks=()):
    pr = {"number": 42, "state": state, "statusCheckRollup": [{"conclusion": c} for c in checks]}
    if state == "MERGED":
        pr["mergedAt"] = stamp
    return {"repos": {REPO: {"observedAt": stamp, "prs": [pr]}}}


class RoomPrLinkTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = RoomStore(self.root)
        self.rid = self.store.create_room("PR 연결")["id"]

    def links(self):
        return self.store.detail(self.rid)["linkedPrs"]

    def post(self, body, action="link_pr", local=True):
        handler = Mock(_this_pc=local)
        handler._body.return_value = body
        handler._json.side_effect = lambda doc: (200, doc)
        handler._err.side_effect = lambda status, code, message: (status, code)
        with patch.multiple(server, ROOMS=self.store, SOURCES=self.root, live_pr_ci=lambda: {}):
            return server.Handler._api_rooms(handler, "POST", f"/api/rooms/{self.rid}/{action}")

    def test_formats_duplicate_snapshot_and_unlink(self):
        source = snapshot(checks=["SUCCESS"])
        (self.root / "github.json").write_text(json.dumps(source), encoding="utf-8")
        for ref in ("42", "#42", REPO + "#42", REPO.lower() + " 42",
                    f"https://github.com/{REPO}/pull/42"):
            status, doc = self.post({"pr": ref})
            self.assertEqual(200, status)
            self.assertTrue(doc["ok"])
            link, = doc["room"]["linkedPrs"]
            self.assertTrue(link["manual"])
            self.assertEqual(("pass", STAMP), (link["ciState"], link["observedAt"]))
        self.assertEqual(200, self.post({"repo": REPO.lower(), "number": 42}, "unlink_pr")[0])
        self.assertEqual([], self.links())
        self.assertEqual((404, "not_linked"), self.post({"pr": "#42"}, "unlink_pr"))

    def test_bad_input_and_local_only(self):
        for action in ("link_pr", "unlink_pr"):
            self.assertEqual((403, "local_only"), self.post({"pr": "42"}, action, False))
            for body in ({}, {"pr": 42}, {"pr": "#0"}, {"pr": "text #42"},
                         {"pr": "https://example.org/a/b/pull/42"},
                         {"repo": REPO, "number": True}, {"repo": "bad", "number": 42}):
                self.assertEqual((400, "bad_pr"), self.post(body, action))
        self.assertEqual([], self.links())

    def test_promote_and_evict_oldest_automatic(self):
        rid = self.store.create_room("자동", REPO + "#1")["id"]
        self.store.link_pr(rid, REPO.lower(), 1)
        room = self.store.detail(rid)
        for n in range(2, EXPECTED_LINKED_PRS + 2):
            note_pr_refs(room, f"{REPO}#{n}")
        links = room["linkedPrs"]
        self.assertTrue(links[0]["manual"])
        self.assertEqual(["1"] + list(map(str, range(3, EXPECTED_LINKED_PRS + 2))),
                         [p["number"] for p in links])

    def test_all_manual(self):
        for n in range(1, EXPECTED_LINKED_PRS + 1):
            self.store.link_pr(self.rid, REPO, n)
        with self.assertRaises(RoomError) as error:
            self.store.link_pr(self.rid, REPO, 99)
        self.assertEqual(409, error.exception.status)
        self.assertEqual("pr_limit", error.exception.code)
        self.assertIn("직접 연결한 PR을 먼저 해제", error.exception.message)
        room = self.store.detail(self.rid)
        self.assertEqual(self.links(), note_pr_refs(room, REPO + "#99"))

    def test_stopped(self):
        self.store.link_pr(self.rid, REPO, 42)
        self.store.watch_prs(snapshot())
        self.store.set_state(self.rid, "stop")
        before = self.store.detail(self.rid)
        result = self.store.watch_prs(snapshot("MERGED", "2026-01-02T00:00:00Z"))
        self.assertEqual(0, result["count"])
        self.assertEqual(before["activity"], self.store.detail(self.rid)["activity"])
        self.assertEqual("pending", self.links()[0]["ciState"])

    def test_direct_merge_and_utc(self):
        for checks, previous in (([], "pending"), (["FAILURE"], "fail")):
            self.store.link_pr(self.rid, REPO, 42, github=snapshot(checks=checks))
            self.store.watch_prs(snapshot("MERGED", "2026-01-01T00:00:00+00:00"))
            self.assertEqual(previous, self.links()[0]["ciState"])
            result = self.store.watch_prs(snapshot("MERGED", "2026-01-01T00:00:00.100+00:00"))
            event, = result["events"]
            self.assertEqual(previous, event["pr"]["from"])
            self.assertEqual("merged", self.links()[0]["ciState"])
            self.store.unlink_pr(self.rid, REPO, 42)

    def test_bad_numbers_and_none(self):
        self.assertEqual({}, observations(None))
        doc = self.store._load()
        doc["rooms"][0]["linkedPrs"] = [{"repo": REPO, "number": n} for n in ("abc", None)]
        self.store._save(doc)
        self.assertEqual(0, self.store.watch_prs(snapshot())["count"])
        self.assertFalse(any("ciState" in p for p in self.links()))

    def test_url_with_tail_is_parsed(self):
        for tail in ("", "/", "/files", "?w=1", "#issuecomment-123", "/files?w=1#diff"):
            self.assertEqual((REPO, 42), server.parse_room_pr({"pr": f"https://github.com/{REPO}/pull/42{tail}"}))
        for bad in ("https://github.com/01023978629/Jin/pull/42abc",
                    "https://github.com/01023978629/Jin/issues/42",
                    "https://github.com/01023978629/Jin/pull/0"):
            with self.assertRaises(RoomError) as error:
                server.parse_room_pr({"pr": bad})
            self.assertEqual("bad_pr", error.exception.code)

    def test_relink_and_promote_preserve_ci_state(self):
        self.store.link_pr(self.rid, REPO, 42, github=snapshot(checks=["SUCCESS"]))
        self.store.watch_prs(snapshot("MERGED", "2026-01-02T00:00:00Z"))
        before = dict(self.links()[0])
        self.assertEqual(("merged", "2026-01-02T00:00:00Z", "pass"),
                         (before["ciState"], before["mergedAt"], before["lastResult"]))
        again = self.store.link_pr(self.rid, REPO.lower(), 42, github=snapshot())
        self.assertEqual(("merged", before["mergedAt"], before["lastResult"], before["observedAt"]),
                         (again["ciState"], again["mergedAt"], again["lastResult"], again["observedAt"]))
        # 글에서 찾은 저장소 미상 참조를 직접 연결로 승격해도 기존 상태를 덮어쓰지 않습니다
        rid = self.store.create_room("자동 승격", "PR #42")["id"]
        self.assertEqual("", self.store.detail(rid)["linkedPrs"][0]["repo"])
        promoted = self.store.link_pr(rid, REPO, 42, github=snapshot(checks=["SUCCESS"]))
        self.assertEqual((REPO, "42", True, "pass"),
                         (promoted["repo"], promoted["number"], promoted["manual"], promoted["ciState"]))
        self.assertEqual("pass", self.store.link_pr(rid, REPO, 42)["ciState"])

    def test_watch_summary_and_sync_last(self):
        watch = {"count": 2, "events": [{"roomId": "r1", "text": "a"}, {"roomId": "r2"},
                                        {"roomId": "r1"}, {"text": "no room"}]}
        self.assertEqual({"count": 2, "roomId": "r1", "roomIds": ["r1", "r2"]}, server.watch_summary(watch))
        self.assertEqual({"count": 0, "roomId": "", "roomIds": []}, server.watch_summary(None))
        handler = Mock()
        handler._json.side_effect = lambda doc, status=200: (status, doc)
        lock = Mock()
        lock.acquire.return_value = True
        state = {"last": None, "running": False, "startedAt": ""}

        def fake_sync(**kw):
            return {"ok": True, "message": "ok", "live": {"generatedLabel": "LIVE"}, "elapsedMs": 1,
                    "watchSummary": {"count": 1, "events": [{"roomId": "r9", "text": "x"}]}}

        with patch.multiple(server, SYNC_LOCK=lock, SYNC_STATE=state, do_sync=fake_sync,
                            read_json=lambda *a, **k: {"logs": []},
                            now_iso=lambda: "2026-12-18T20:00:00+09:00"):
            status, doc = server.Handler._api_sync(handler, {})
        self.assertEqual(200, status)
        self.assertEqual({"count": 1, "roomId": "r9", "roomIds": ["r9"]}, doc["lastSync"]["watchSummary"])
        self.assertEqual("2026-12-18T20:00:00+09:00", doc["lastSync"]["at"])


def js_function(name):
    """app.js 의 `function name(...) { … }` 하나를 그대로 떼어 냅니다."""
    m = re.search(r"(?m)^  function %s\(" % re.escape(name), APP)
    if not m:
        raise AssertionError("app.js 에 함수가 없습니다: %s" % name)
    start = m.start()
    i = APP.index("{", m.end() - 1)
    depth = 0
    while i < len(APP):
        if APP[i] == "{":
            depth += 1
        elif APP[i] == "}":
            depth -= 1
            if depth == 0:
                return APP[start:i + 1]
        i += 1
    raise AssertionError("함수가 닫히지 않았습니다: %s" % name)


@unittest.skipUnless(NODE, "node 가 없어 화면 함수를 실행하지 않습니다")
class RoomPrUiTest(unittest.TestCase):
    def run_js(self, lines):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.js"
            path.write_text("\n".join(lines), encoding="utf-8")
            done = subprocess.run([NODE, str(path)], capture_output=True, timeout=60)
        if done.returncode != 0:
            raise AssertionError(done.stderr.decode("utf-8", "replace"))
        return json.loads(done.stdout.decode("utf-8"))

    def test_rm_typing_only_holds_focused_pr_input(self):
        out = self.run_js([
            "var active = null;",
            "var pr = { id: 'rm-pr-input', value: '' };",
            "var composer = { value: '' };",
            "var document = { get activeElement() { return active; } };",
            "function el(id) { return id === 'rm-pr-input' ? pr : id === 'rm-composer' ? composer : null; }",
            js_function("rmTyping"),
            "var out = {};",
            "pr.value = '42'; active = { tagName: 'BODY' }; out.leftoverUnfocused = rmTyping();",
            "active = pr; out.focused = rmTyping();",
            "active = { tagName: 'BODY' }; pr.value = ''; composer.value = 'draft'; out.composerDraft = rmTyping();",
            "composer.value = ''; active = { tagName: 'INPUT', closest: function () { return {}; } }; out.otherInput = rmTyping();",
            "process.stdout.write(JSON.stringify(out));",
        ])
        self.assertEqual({"leftoverUnfocused": False, "focused": True,
                          "composerDraft": True, "otherInput": True}, out)

    def test_pr_links_and_capacity(self):
        out = self.run_js([
            "var RM_CI_TONE = {}; function icon(){return '';} function esc(v){return String(v);}",
            js_function("rmPrUrl"), js_function("rmPrTag"), js_function("rmPrTags"),
            js_function("rmPrEditor"),
            """
            const url = 'https://github.com/org/repo/pull/42';
            const p = {repo:'org/repo', number:'42', url, manual:true};
            const bad = [
              {url:'javascript:alert(1)'}, {url:url.replace('github.com','github.com.example')},
              {url:url.replace('https:', 'http:')}, {url:url+'?x'}, {url:url+'#x'},
              {url:undefined}, {repo:''}, {repo:'other/repo'}, {repo:'org/other'}, {number:43},
              {repo:'org/..', url:url.replace('repo','..')},
              {number:'0', url:url.replace('42','0')}, {number:[42]}
            ].map(change => ({...p, ...change}));
            function render(item) { return rmPrEditor([item]) + rmPrTags([item]); }
            const rows = Array.from({length:12}, (_,i) => ({number:i+1, manual:true}));
            const hints = [9,10,11,12].map(n => rmPrEditor(rows.slice(0,n)));
            rows[0].manual = false;
            process.stdout.write(JSON.stringify({valid:render(p), invalid:bad.map(render),
              numeric:rmPrUrl({...p,number:42}), hints, mixed:rmPrEditor(rows)}));
            """
        ])
        self.assertEqual("https://github.com/org/repo/pull/42", out["numeric"])
        self.assertEqual(2, out["valid"].count('href="' + out["numeric"] + '" target="_blank" rel="noopener noreferrer"'))
        for html in out["invalid"]:
            self.assertNotIn("<a ", html)
            self.assertEqual(2, html.count("<b>#"))
        nine, ten, eleven, full = out["hints"]
        self.assertNotIn('role="status"', nine)
        self.assertIn(f"PR 10/{EXPECTED_LINKED_PRS}개 연결됨 · 2자리 남음", ten)
        self.assertIn("1자리 남음", eleven)
        self.assertIn("12/12개 가득 참", full)
        self.assertIn("직접 연결한 PR을 먼저 해제", full)
        self.assertIn("자동 연결이 교체", out["mixed"])

    def test_pr_editor_badges_and_enter_key(self):
        out = self.run_js([
            "var RM_CI_TONE = { pending: 'rm-live', merged: 'rm-done', pass: 'rm-done', fail: 'rm-off', run: 'rm-live', none: 'rm-none' };",
            "function icon() { return ''; }",
            "function esc(v) { return String(v == null ? '' : v); }",
            "var RM = { detail: { id: 'r1' } };",
            "var posted = [];",
            "function rmVal(id) { return id === 'rm-pr-input' ? ' 42 ' : ''; }",
            "function rmPost(path, body, okMsg) { posted.push([path, body, okMsg]); }",
            "function toast() {}",
            js_function("rmPrUrl"),
            js_function("rmPrTag"),
            js_function("rmPrEditor"),
            js_function("rmLinkPr"),
            js_function("rmPrKey"),
            "var html = rmPrEditor([{repo: '01023978629/Jin', number: '42', manual: true, ciState: 'pass'},"
            " {repo: '', number: '7', manual: false}]);",
            "var ev = { key: 'Enter', target: { id: 'rm-pr-input' }, prevented: false,"
            " preventDefault: function () { this.prevented = true; } };",
            "rmPrKey(ev);",
            "rmPrKey({ key: 'a', target: { id: 'rm-pr-input' }, preventDefault: function () {} });",
            "process.stdout.write(JSON.stringify({ html: html, posted: posted, prevented: ev.prevented }));",
        ])
        self.assertIn('rm-pr-src is-manual\">직접 연결<', out["html"])
        self.assertIn('rm-pr-src\">자동<', out["html"])
        self.assertIn("#42", out["html"])
        self.assertEqual([["/api/rooms/r1/link_pr", {"pr": "42"}, "PR을 연결했어요"]], out["posted"])
        self.assertTrue(out["prevented"])

    def test_watch_toast_dedupe_and_room_hint(self):
        out = self.run_js([
            js_function("watchToastFor"),
            "var out = {};",
            "out.first = watchToastFor({ watchSummary: { count: 2, roomId: 'r1' }, lastSync: { at: 'T1' } }, '');",
            "out.same = watchToastFor({ watchSummary: { count: 2, roomId: 'r1' }, lastSync: { at: 'T1' } }, 'T1');",
            "out.health = watchToastFor({ watchSummary: { count: 1, roomId: 'r9' }, at: 'T2' }, 'T1');",
            "out.zero = watchToastFor({ watchSummary: { count: 0 }, at: 'T3' }, 'T3');",
            "out.none = watchToastFor(null, '');",
            "process.stdout.write(JSON.stringify(out));",
        ])
        self.assertEqual({"changes": 2, "fresh": True, "roomId": "r1", "syncAt": "T1"}, out["first"])
        self.assertFalse(out["same"]["fresh"])
        self.assertEqual((True, "r9"), (out["health"]["fresh"], out["health"]["roomId"]))
        self.assertFalse(out["zero"]["fresh"])
        self.assertEqual((0, False, ""), (out["none"]["changes"], out["none"]["fresh"], out["none"]["roomId"]))
        self.assertIn("rmOpenRoom(roomId)", APP)
