from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import manmul_board as board

NOW = datetime(2026, 12, 19, 10, tzinfo=board.KST)
HEADER = "| 날짜 | 현장·공정 | 채널 | 링크 | 비고 |\n"


class ManmulTests(unittest.TestCase):
    def test_balance(self):
        rows = [
            dict(status="confirmed", amount=6000, paid=2000, balanceDue="2026-12-18"),
            dict(status="confirmed", amount=8000, paid=None),
            dict(status="confirmed", amount=6000, paid=7000),
            dict(status="proposed", amount=9000, paid=0),
            dict(status="confirmed", amount=9000, paid=0, ours=False)]
        result = board.contracts({"contracts": rows}, NOW.date(), True)
        self.assertEqual(result, dict(balance=4000, proposed=1, confirmed=3, overdue=1,
                                      unknown=1, outstanding=1))
        self.assertNotIn("balance", board.contracts({"contracts": rows}, NOW.date(), False))

    def test_paid_or_unknown_old_balance_due_is_not_overdue(self):
        rows = [
            dict(status="confirmed", amount=6000, paid=6000, balanceDue="2026-12-01"),
            dict(status="confirmed", amount=6000, paid=7000, balanceDue="2026-12-01"),
            dict(status="confirmed", amount=6000, paid=None, balanceDue="2026-12-01")]
        result = board.contracts({"contracts": rows}, NOW.date(), True)
        self.assertEqual(result, dict(balance=0, proposed=0, confirmed=3, unknown=1,
                                      outstanding=0, overdue=0))

    def test_bot_health_off_guide_before_paused(self):
        s = dict(state="off", paused=True, found=True, label="꺼짐", reason="", roomsErr=0,
                 rooms=0, heldNotices=0)
        report = board.bot_health(s)
        self.assertIn("실행 상태", report["guide"])
        self.assertNotIn("일시 정지", report["guide"])

    def test_field_and_inquiries(self):
        j = dict(status="완료", date="2026-12-19", photos=1)
        d = board.field(dict(jobs={"a": j, "b": dict(j, status="취소"),
                                   "c": dict(j, date="2026-12-12")}), NOW.date())
        self.assertEqual(d, dict(week=1, photos=1, today=1, done=1))
        doc = dict(schedule=[j], projects=[dict(name="private")])
        self.assertIsNone(board.projects(doc, NOW.date())["leads"])
        doc["projects"] = [{"sourceReceiptNo": "LD-20261201-12"}] * 2
        self.assertEqual(board.projects(doc, NOW.date()), dict(leads=1, schedule=[1,0,0,0,0,0,0]))

    def test_marketing(self):
        a = "| 2026-12-19 | private | 블로그 | https://example.org/private | |\n"
        report = board.publicity(HEADER + a * 2 + a.replace("블로그", "당근").replace(" | |", " | 예약 |")
                                 + a.replace("2026-12-19", "2026-11-19").replace("private", "old"),
                                 NOW.date(), False)
        self.assertEqual(report["count"], 1)
        self.assertEqual(report["items"], [dict(number=1, kind="기타", date="2026-12-19", linked=["블로그"], check=["당근"])])
        self.assertNotIn("private", str(report))

    def test_publicity_line_follows_latest_date(self):
        old = "| 2026-12-10 | 욕실 방수 | 블로그 | https://example.org/a | |\n"
        new = "| 2026-12-18 | 욕실 방수 | 당근 | https://example.org/b | |\n"
        pad = "| 2026-12-12 | 주방 배관 | 메타 | https://example.org/c | |\n"
        text = HEADER + pad + old + new
        report = board.publicity(text, NOW.date(), True)
        item = report["items"][0]
        self.assertEqual(item["date"], "2026-12-18")
        self.assertEqual(item["line"], 4)
        self.assertEqual(item["linked"], ["당근", "블로그"])
        self.assertNotIn("line", board.publicity(text, NOW.date(), False)["items"][0])

    def test_drafts_are_not_publications(self):
        with tempfile.TemporaryDirectory() as folder:
            case = Path(folder) / "2026-12-18_private"
            case.mkdir()
            (case / "코덱스초안_20261218.md").touch()
            (case / "홍보_private_네이버블로그_20261218.md").touch()
            (Path(folder) / "2026-11-01_old").mkdir()
            counts = board.manuscripts(Path(folder), NOW.date())
            self.assertEqual(counts, dict(folders=1, drafts=1, blog=1, noText=0))
            self.assertEqual(board.work_type("private 욕실 방수"), "욕실 · 방수")

    def test_duration(self):
        s = dict(status="done", agent="a", startedAt="2026-12-18T10:00:00", doneAt="2026-12-18T10:04:00")
        doc = dict(rooms=[dict(status="running", steps=[s,dict(s,status="waiting")]),
                          dict(status="stopped", steps=[dict(s,status="waiting")])])
        self.assertEqual(board.performance(doc, {"a":"A"}), [dict(name="A", done=1, open=1, total=3, minutes=4)])

    def test_unavailable_and_stale(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            p = root / "data"
            p.mkdir()
            (p / "docs.json").write_text("{", encoding="utf-8")
            (p / "app_sites.json").write_text(json.dumps(dict(savedAt="2026-12-01", projects=[], schedule=[])),
                                              encoding="utf-8")
            (p / "contracts.json").write_text(json.dumps(dict(contracts=[
                dict(status="confirmed", amount=12345678, paid=0, site="private")])), encoding="utf-8")
            s = board.snapshot(p, {}, bot=root, journal=root / "missing", now=NOW, health=dict(
                state="check", found=True, label="check", reason="카톡 숨김·잠김",
                roomsErr=10, rooms=10, heldNotices=0, paused=False))
            self.assertTrue(s["sources"]["projects"]["stale"])
            self.assertIn("잠금", s["bot"]["guide"])
            self.assertIn("error", s["sources"]["quotes"])
            self.assertIn("error", s["sources"]["field"])
            for word in ("12345678", "private", folder):
                self.assertNotIn(word, str(s))
