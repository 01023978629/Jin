import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from rooms import RoomStore, RoomError
from build_live_state import checks_of
from linked_prs import advance, observations

REPO = "01023978629/Jin"
MERGED = "2026-01-02T03:04:05Z"


class LinkedPrTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = RoomStore(tmp.name)
        self.room = self.store.create_room("CI 감시")["id"]
        self.store.link_pr(self.room, REPO, 7)
        self.start = len(self.detail()["activity"])
        self.tick = 0

    def detail(self):
        return self.store.detail(self.room)

    def poll(self, *checks, repo=REPO, number=7, stamp=None, **fields):
        self.tick += 1
        pr = {"number": number, "state": "OPEN", "statusCheckRollup":
              [{"conclusion": c} if isinstance(c, str) else c for c in checks]}
        pr.update(fields)
        blob = {"observedAt": stamp or f"2026-01-01T00:00:{self.tick:02}+00:00", "prs": [pr]}
        return self.store.watch_prs({"repos": {repo: blob}})["events"]

    def test_activity_summary_and_restart(self):
        self.assertEqual([], self.poll("SUCCESS"))
        event, = self.poll("FAILURE")
        self.assertEqual(event, dict(self.detail()["activity"][-1], roomId=self.room))
        self.assertEqual(event["text"], REPO + "#7 · CI 통과 → 실패")
        self.assertEqual(event["pr"]["kind"], "ci.regression")
        self.store = RoomStore(self.store.data)
        self.assertEqual([], self.poll("FAILURE"))
        self.assertEqual(self.start + 1, len(self.detail()["activity"]))

    def test_pending_and_recovery(self):
        self.poll("SUCCESS")
        self.assertEqual([], self.poll({"status": "IN_PROGRESS"}))
        self.assertEqual("pending", self.detail()["linkedPrs"][0]["ciState"])
        self.assertEqual(1, len(self.poll({"state": "ERROR"})))
        self.poll()
        self.assertEqual([], self.poll("ERROR"))
        self.assertEqual([], self.poll("SUCCESS"))
        self.assertEqual(1, len(self.poll("TIMED_OUT")))

    def test_merge_priority_and_terminal(self):
        self.poll("SUCCESS")
        event, = self.poll("FAILURE", state="MERGED", mergedAt=MERGED)
        self.assertEqual("pr.merged", event["pr"]["kind"])
        self.assertEqual([], self.poll(state="MERGED", mergedAt=MERGED))
        self.assertEqual([], self.poll("FAILURE"))
        link = self.detail()["linkedPrs"][0]
        self.assertEqual(("merged", MERGED), (link["ciState"], link["mergedAt"]))

    def test_first_merge_is_baseline(self):
        self.assertEqual([], self.poll(state="MERGED"))
        self.assertEqual([], self.poll(mergedAt=MERGED))
        self.assertEqual(MERGED, self.detail()["linkedPrs"][0]["mergedAt"])

    def test_missing_closed_stale_and_other_repo(self):
        self.poll("SUCCESS")
        self.assertEqual(0, self.store.watch_prs({})["count"])
        self.poll("FAILURE", repo="other/Jin")
        self.poll("FAILURE", number=8)
        self.poll("FAILURE", state="CLOSED")
        self.poll("FAILURE", stamp="2025-01-01T00:00:00+00:00")
        self.poll(statusCheckRollup=None)
        self.assertEqual("pass", self.detail()["linkedPrs"][0]["ciState"])
        self.assertEqual(self.start, len(self.detail()["activity"]))

    def test_ninth_check_and_pending(self):
        self.poll("SUCCESS", "NEUTRAL", "SKIPPED")
        checks = ["SUCCESS"] * 8 + ["FAILURE", "QUEUED"]
        self.assertEqual(8, len(checks_of({"statusCheckRollup": [{"state": c} for c in checks]})))
        self.assertEqual(1, len(self.poll(*checks)))

    def test_link_uniqueness_and_legacy_room(self):
        doc = self.store._load()
        del doc["rooms"][0]["linkedPrs"]
        self.store._save(doc)
        self.assertEqual([], self.detail()["linkedPrs"])
        self.store.link_pr(self.room, REPO, 7)
        self.store.link_pr(self.room, REPO.lower(), 7)
        self.assertEqual(1, len(self.detail()["linkedPrs"]))
        with self.assertRaises(RoomError):
            self.store.link_pr(self.room, REPO, 0)

    def test_text_linked_pr_string_number_is_watched(self):
        """글에서 찾은 PR 참조(번호가 문자열 · 저장소 미상 포함)도 같은 감시를 탑니다."""
        made = self.store.create_room("PR 글 참조", "https://github.com/01023978629/Jin/pull/9 확인")
        rid = made["id"]
        self.assertEqual([(p["number"], p["repo"]) for p in made["linkedPrs"]],
                         [("9", "01023978629/Jin")])
        bare = self.store.create_room("저장소 모름", "PR #12 도 봐 주세요")
        self.assertEqual([(p["number"], p["repo"]) for p in bare["linkedPrs"]], [("12", "")])
        self.assertEqual([], self.poll("SUCCESS", number=9))       # 최초 관측은 기준값만
        self.assertEqual("pass", self.store.detail(rid)["linkedPrs"][0]["ciState"])
        event, = self.poll("FAILURE", number=9)
        self.assertEqual("ci.regression", event["pr"]["kind"])
        self.assertEqual(REPO + "#9 · CI 통과 → 실패", event["text"])
        self.assertEqual(rid, event["roomId"])

    def test_empty_or_invalid_snapshot(self):
        for source in (None, [], {"repos": None}, {"repos": 1}, {"repos": {REPO: None}},
                       {"repos": {REPO: {"prs": None}}}):
            self.assertEqual(0, self.store.watch_prs(source)["count"])
        for number in (None, "abc", True):
            self.poll("SUCCESS", number=number)
        self.assertIsNone(self.detail()["linkedPrs"][0]["ciState"])

    def test_same_instant_and_fractional_second(self):
        self.poll("SUCCESS", stamp="2026-01-01T00:00:00+00:00")
        self.assertEqual([], self.poll("FAILURE", stamp="2026-01-01T00:00:00Z"))
        self.assertEqual(1, len(self.poll("FAILURE", stamp="2026-01-01T00:00:00.001Z")))

    def test_failure_to_merge(self):
        self.poll("FAILURE")
        event, = self.poll(state="MERGED", mergedAt=MERGED)
        self.assertEqual("fail", event["pr"]["from"])
        self.assertEqual("merged", event["pr"]["to"])

    def test_invalid_repo_and_non_positive_pr_numbers(self):
        bad_repos = {"": {"prs": [{"number": 7, "state": "OPEN", "statusCheckRollup": [{"conclusion": "SUCCESS"}]}]},
                     "bad": {"prs": [{"number": 7, "state": "OPEN", "statusCheckRollup": [{"conclusion": "SUCCESS"}]}]},
                     "owner/..": {"prs": [{"number": 7, "state": "OPEN", "statusCheckRollup": [{"conclusion": "SUCCESS"}]}]},
                     123: {"prs": [{"number": 7, "state": "OPEN", "statusCheckRollup": [{"conclusion": "SUCCESS"}]}]}}
        self.assertEqual({}, observations({"repos": bad_repos}))
        for number in (0, -1, True, "7", None):
            self.assertEqual({}, observations({"repos": {REPO: {"prs": [{"number": number, "state": "OPEN", "statusCheckRollup": []}]}}}))
        trimmed = observations({"repos": {f" {REPO} ": {"observedAt": " 2026-01-01T00:00:01z ",
                                                         "prs": [{"number": 7, "state": " open ",
                                                                  "statusCheckRollup": [{"conclusion": "SUCCESS"}]}]}}})
        self.assertEqual(("pass", None, "2026-01-01T00:00:01z"), trimmed[(REPO.lower(), 7)])

    def test_duplicate_pr_entries_keep_highest_severity(self):
        obs = observations({"repos": {REPO: {"observedAt": "2026-01-01T00:00:01Z", "prs": [
            {"number": 7, "state": "OPEN", "statusCheckRollup": [{"conclusion": "SUCCESS"}]},
            {"number": 7, "state": "OPEN", "statusCheckRollup": [{"conclusion": "FAILURE"}]},
            {"number": 8, "state": "MERGED", "mergedAt": "   "},
            {"number": 8, "state": "MERGED", "mergedAt": MERGED},
            {"number": 8, "state": "OPEN", "statusCheckRollup": [{"conclusion": "SUCCESS"}]},
        ]}}})
        self.assertEqual("fail", obs[(REPO.lower(), 7)][0])
        self.assertEqual(("merged", MERGED), obs[(REPO.lower(), 8)][:2])

    def test_malformed_status_check_rollup_does_not_crash(self):
        obs = observations({"repos": {REPO: {"observedAt": "2026-01-01T00:00:01Z", "prs": [
            {"number": 7, "state": "OPEN", "statusCheckRollup": [None, {"conclusion": 123}, {"status": []}]},
        ]}}})
        self.assertEqual("pending", obs[(REPO.lower(), 7)][0])

    def test_advance_guards_invalid_link_state_and_missing_keys(self):
        self.assertIsNone(advance(None, "fail", None, "2026-01-01T00:00:01Z"))
        self.assertIsNone(advance({}, "unknown", None, "2026-01-01T00:00:01Z"))
        link = {"ciState": "pass", "observedAt": "2026-01-01T00:00:00z", "url": "javascript:alert(1)"}
        event = advance(link, "fail", None, "2026-01-01T00:00:01z")
        self.assertEqual("ci.regression", event["kind"])
        self.assertEqual("", event["url"])
        self.assertEqual("", event["repo"])

    def test_advance_backfills_blank_merged_at(self):
        link = {"repo": REPO, "number": "7", "url": f"https://github.com/{REPO}/pull/7",
                "ciState": "merged", "mergedAt": "   "}
        self.assertIsNone(advance(link, "merged", MERGED, "2026-01-02T03:04:06Z"))
        self.assertEqual(MERGED, link["mergedAt"])

    def test_cp949_and_lone_surrogate_safety(self):
        link = {"repo": f"{REPO}\ud800", "number": "7",
                "url": f"https://github.com/{REPO}/pull/7\x00",
                "ciState": "pass", "observedAt": "2026-01-01T00:00:00Z"}
        event = advance(link, "fail", None, "2026-01-01T00:00:01Z")
        self.assertNotIn("\x00", event["url"])
        self.assertNotIn("\ud800", event["repo"])
        event["text"].encode("utf-8")
        f"{REPO}#7 · CI 통과 → 실패".encode("cp949")
