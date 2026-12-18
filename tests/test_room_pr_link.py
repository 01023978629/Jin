import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import server
from linked_prs import observations
from rooms import MAX_LINKED_PRS, RoomError, RoomStore, note_pr_refs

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
        for n in range(2, MAX_LINKED_PRS + 2):
            note_pr_refs(room, f"{REPO}#{n}")
        links = room["linkedPrs"]
        self.assertTrue(links[0]["manual"])
        self.assertEqual(["1"] + list(map(str, range(3, MAX_LINKED_PRS + 2))),
                         [p["number"] for p in links])

    def test_all_manual(self):
        for n in range(1, MAX_LINKED_PRS + 1):
            self.store.link_pr(self.rid, REPO, n)
        with self.assertRaises(RoomError) as error:
            self.store.link_pr(self.rid, REPO, 99)
        self.assertEqual(409, error.exception.status)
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
