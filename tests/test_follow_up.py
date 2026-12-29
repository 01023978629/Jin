"""오늘 챙길 일: 모두 지어낸 자료입니다."""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from follow_up import follow_ups  # noqa: E402

TODAY = date(2026, 12, 25)  # 금요일
ITEM = [{"name": "타일", "qty": 1, "price": 1000}]


def look(local=True, **more):
    doc = {"projects": [], "schedule": [], "quotes": [], "files": [], "asLog": [], **more}
    return follow_ups(doc, TODAY, local)


class FollowUp(unittest.TestCase):
    def test_only_quotes_still_waiting_for_an_answer(self):
        got = look(projects=[{"name": "가온", "stage": 1}, {"name": "나래", "stage": 2}], quotes=[
            {"project": "가온", "date": "2026-12-01", "items": ITEM},
            {"project": "가온", "sentAt": "2026-12-14T03:00:00Z", "items": ITEM},
            {"project": "나래", "date": "2026-12-14", "items": ITEM},
            {"title": "다솜 주방", "date": "2026-12-22", "items": ITEM},
            {"title": "어제 낸 것", "date": "2026-12-24", "items": ITEM},
            {"title": "진 것", "date": "2026-12-14", "items": ITEM, "result": "lost"},
            {"title": "옛것", "date": "2026-10-01", "items": ITEM},
            {"title": "빈 것", "date": "2026-12-14", "items": []}])
        self.assertEqual([(i["name"], i["days"], i["last"]) for i in got["items"]],
                         [("가온", 11, True), ("다솜 주방", 3, False)])
        self.assertIn("접을지", got["items"][0]["act"])

    def test_money_is_asked_only_after_the_work_and_when_the_sum_is_known(self):
        bill = {"stmt": {"total": 500, "date": "2026-12-10"}}
        got = look(projects=[{"name": "가온", "stage": 3, "received": 200, "doneAt": "2026-12-08"},
                             {"name": "나래", "stage": 2, "received": 0},
                             {"name": "다솜", "stage": 3, "received": 500, "doneAt": "2026-12-08"},
                             {"name": "라온", "stage": 3, "doneAt": "2026-12-01"}],
                   quotes=[dict(bill, project=name) for name in ("가온", "나래", "다솜")])
        self.assertEqual([(i["name"], i["won"], i["days"], i["last"]) for i in got["items"]],
                         [("가온", 300, 15, True)])

    def test_repairs_are_checked_after_a_week_and_a_month(self):
        def days(done):
            return len(look(projects=[{"name": "가온", "stage": 3}],
                            asLog=[{"project": "가온", "status": "done", "doneAt": done}])["items"])

        self.assertEqual([days(d) for d in ("2026-12-20", "2026-12-17", "2026-12-08", "2026-11-23", "2026-11-10", "")],
                         [0, 1, 0, 1, 0, 0])

    def test_outside_the_pc_only_counts_leave(self):
        self.assertEqual(look(False, quotes=[{"title": "비밀", "date": "2026-12-14", "items": ITEM}]),
                         {"count": 1, "kinds": {"답 없는 견적": 1}})

    def test_missing_or_broken_projects_do_not_crash(self):
        self.assertEqual(look(projects=None), {"count": 0, "kinds": {}, "items": []})
        self.assertEqual(look(projects="고장"), {"count": 0, "kinds": {}, "items": []})
        self.assertEqual(look(False, projects=None), {"count": 0, "kinds": {}})
        broken = look(projects=["x", None, {"name": "가온", "stage": 3}],
                      asLog=[{"project": "가온", "status": "done", "doneAt": "2026-12-17"}])
        self.assertEqual([i["name"] for i in broken["items"]], ["가온"])


if __name__ == "__main__":
    unittest.main()
