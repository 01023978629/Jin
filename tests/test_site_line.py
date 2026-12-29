"""공사 한 줄: 모두 지어낸 자료입니다."""
import json
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import manmul_board as board  # noqa: E402
from site_line import SHOW, one_site, phases, quote_total, site_lines  # noqa: E402

TODAY = date(2026, 12, 25)


def made(**more):
    doc = {"projects": [], "schedule": [], "quotes": [], "files": [], "asLog": []}
    doc.update(more)
    return doc


class OneSite(unittest.TestCase):
    def line(self, site, quotes=(), files=(), plans=(), calls=()):
        return one_site(site, list(quotes), list(files), list(plans), list(calls))

    def test_money_without_a_bill_is_called_out(self):
        line, gap, got, _ = self.line({"stage": 2, "received": 2_000_000, "phases": ["철거", "타일"]})
        self.assertEqual(gap, "돈은 받았는데 내역서가 없어요")
        self.assertEqual((line["missing"], got), (["공정", "내역서"], 2_000_000))

    def test_estimate_job_needs_no_bill_and_small_job_needs_no_estimate(self):
        line, gap, _, total = self.line({"stage": 2, "received": 100}, files=[
            {"kind": "estimate", "est": {"amount": 1_100}}])
        self.assertEqual((gap, total), ("", 1_100))
        self.assertNotIn("내역서", [s["step"] for s in line["steps"]])
        line, gap, _, total = self.line({"stage": 3, "received": 300}, quotes=[
            {"stmt": {"total": 100}}, {"stmt": {"total": 200}}, {"stmt": {"total": 999}, "exSum": True}])
        self.assertEqual((gap, total, line["line"]), ("", 300, "수금까지 모두 됨"))
        self.assertNotIn("견적", [s["step"] for s in line["steps"]])

    def test_two_estimates_leave_the_total_unknown(self):
        files = [{"kind": "estimate", "est": {"amount": n}} for n in (1_000, 2_000)]
        files.append({"kind": "estimate", "est": {"amount": 500, "purchase": True}})
        line, gap, _, total = self.line({"stage": 3, "received": 1_000}, files=files)
        self.assertEqual((total, gap, line["line"]), (0, "", "지금 수금: 하는 중"))

    def test_a_passed_date_does_not_finish_the_work(self):
        plans = [{"title": "철거", "date": "2026-12-01", "report": {"progress": "완료"}},
                 {"title": "타일 (2일차 시작)", "date": "2026-12-02"},
                 {"title": "도배", "date": "2026-12-03", "report": {"done": "벽지 반", "progress": "진행"}},
                 {"title": "실측", "date": "2026-11-01"}]
        self.assertEqual(phases({}, plans, set()), (1, 3))
        self.assertEqual(phases({"phases": ["철거", {"title": "타일"}, "도배"]}, [], {"철거", "도배"}), (1, 3))

    def test_open_repair_stays_visible(self):
        _, gap, _, _ = self.line({"stage": 3, "received": 100}, quotes=[{"stmt": {"total": 100}}],
                                 calls=[{"status": "done"}, {"status": "open"}])
        self.assertEqual(gap, "고쳐 드릴 곳이 남아 있어요")

    def test_totals_read_like_the_site_app(self):
        items = [{"qty": 1.5, "price": 1001}, {"qty": "2", "price": "50"}]
        self.assertEqual(quote_total({"items": items}), 1602)
        self.assertEqual(quote_total({"items": items, "vatIncluded": True}), 1762)
        self.assertEqual(quote_total({"items": [{"qty": "가", "price": 1}]}), 0)


class AllSites(unittest.TestCase):
    def test_gaps_first_and_quiet_or_finished_ones_only_counted(self):
        doc = made(
            projects=[{"name": "가온", "stage": 2, "phases": ["타일"]},
                      {"name": "나래", "stage": 3, "doneAt": "2026-11-01"},
                      {"name": "다솜", "stage": 0, "inquiryAt": "2026-08-01"},
                      {"name": "라온", "stage": 3, "received": 5},
                      {"name": "마루", "stage": 3, "received": 5, "archived": True}],
            quotes=[{"project": "라온", "date": "2026-12-01", "stmt": {"total": 5}},
                    {"project": "가온", "date": "2026-12-20", "items": [{"qty": 1, "price": 9}]}])
        got = site_lines(doc, TODAY, True)
        self.assertEqual([s["name"] for s in got["items"]], ["나래", "가온"])
        self.assertEqual({k: got[k] for k in ("open", "gaps", "quiet", "unsure")},
                         {"open": 2, "gaps": 1, "quiet": 1, "unsure": 0})
        self.assertEqual(got["items"][1]["line"], "지금 공정: 아직")

    def test_outside_the_pc_only_counts_leave(self):
        doc = made(projects=[{"name": f"비밀{i}", "stage": 2, "received": 987654} for i in range(SHOW + 3)])
        away = site_lines(doc, TODAY, False)
        self.assertEqual(away, {"open": SHOW + 3, "gaps": SHOW + 3, "quiet": 0, "unsure": 0})
        self.assertEqual(len(site_lines(doc, TODAY, True)["items"]), SHOW)

    def test_odd_rows_do_not_break_the_overview(self):
        doc = made(projects=[{"name": "가온", "stage": "2", "received": "1,000원", "phases": None}],
                   quotes=[{"project": "가온", "items": None}, "x"], files=None, asLog=None,
                   schedule=[{"project": "가온", "date": "2026-12-20", "title": None, "report": "완료"}])
        doc["schedule"][0]["report"] = "완료"
        self.assertEqual(site_lines(doc, TODAY, True)["items"][0]["got"], 1000)

    def test_missing_or_broken_projects_do_not_crash(self):
        empty = {"open": 0, "gaps": 0, "quiet": 0, "unsure": 0, "items": []}
        self.assertEqual(site_lines(made(projects=None), TODAY, True), empty)
        self.assertEqual(site_lines(made(projects="고장"), TODAY, True), empty)
        broken = made(projects=["x", None, 3, {"name": "가온", "stage": 2}])
        self.assertEqual([s["name"] for s in site_lines(broken, TODAY, True)["items"]], ["가온"])

    def test_overview_carries_the_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "data"
            data.mkdir()
            doc = made(savedAt="2026-12-25T09:00:00+09:00", projects=[{"name": "가온", "stage": 2}])
            (data / "app_sites.json").write_text(json.dumps(doc), encoding="utf-8")
            health = dict(state="off", found=True, label="", reason="", roomsErr=0, rooms=0, heldNotices=0, paused=False)
            now = datetime(2026, 12, 25, 10, tzinfo=board.KST)
            for local in (True, False):
                got = board.snapshot(data, {}, local, bot=Path(folder), journal=data / "none", now=now, health=health)
                self.assertEqual("가온" in json.dumps(got, ensure_ascii=False), local)
                self.assertEqual(got["sources"]["projects"]["value"]["sites"]["open"], 1)


if __name__ == "__main__":
    unittest.main()
