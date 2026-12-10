"""AS·보증 추적기 — 공정별 보증기간·D-30/D-7·무상점검·후기 후보."""

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, warranty_tracker as wt  # noqa: E402


def write(path: Path, payload) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


class BasicTests(unittest.TestCase):
    def test_trade_months_defaults(self):
        self.assertEqual(wt.trade_months("욕실 방수", wt.DEFAULT_CONFIG), 24)
        self.assertEqual(wt.trade_months("배관 교체", wt.DEFAULT_CONFIG), 12)
        self.assertEqual(wt.trade_months("미장", wt.DEFAULT_CONFIG), 12)
        self.assertEqual(wt.trade_months("모르는 공정", wt.DEFAULT_CONFIG), 12)

    def test_trade_months_config_override(self):
        config = {**wt.DEFAULT_CONFIG, "trade_months": {"방수": 36}, "default_months": 6}
        self.assertEqual(wt.trade_months("방수", config), 36)
        self.assertEqual(wt.trade_months("기타", config), 6)

    def test_add_months_handles_month_end(self):
        self.assertEqual(wt.add_months(date(2025, 1, 31), 1), date(2025, 2, 28))
        self.assertEqual(wt.add_months(date(2024, 2, 29), 12), date(2025, 2, 28))
        self.assertEqual(wt.add_months(date(2025, 12, 1), 1), date(2026, 1, 1))

    def test_normalize_trade(self):
        self.assertEqual(wt.normalize_trade("욕실 방수"), "방수")
        self.assertEqual(wt.normalize_trade("급수 배관"), "배관")
        self.assertEqual(wt.normalize_trade(""), "")

    def test_load_config_merges_local(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "config").mkdir()
            write(base / "config" / "warranty.local.json", {"trade_months": {"방수": 36}})
            config, warnings = wt.load_config(base)
            self.assertEqual(config["trade_months"]["방수"], 36)
            self.assertEqual(config["trade_months"]["배관"], 12)
            self.assertEqual(warnings, [])

    def test_load_config_rejects_broken_notice_days(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "config").mkdir()
            write(base / "config" / "warranty.json", {"notice_days": "곧", "default_months": 0})
            config, _ = wt.load_config(base)
            self.assertEqual(config["notice_days"], [30, 7])
            self.assertEqual(config["default_months"], 12)


class ComputeTests(unittest.TestCase):
    def job(self, **overrides):
        base = {
            "site_key": "예시현장A",
            "name": "예시현장A",
            "work_date": "2025-12-20",
            "partner": None,
            "trades": ["방수"],
            "as_dates": [],
        }
        base.update(overrides)
        return base

    def test_active_and_due_windows(self):
        active = wt.compute_job(self.job(), today=date(2026, 1, 1))
        self.assertEqual(active["overall_status"], "active")
        self.assertEqual(active["warranty"][0]["ends"], "2027-12-20")

        due30 = wt.compute_job(self.job(), today=date(2027, 11, 25))
        self.assertEqual(due30["overall_status"], "due_d30")
        self.assertEqual(due30["warranty"][0]["notice"], "D-30")

        due7 = wt.compute_job(self.job(), today=date(2027, 12, 15))
        self.assertEqual(due7["overall_status"], "due_d7")
        self.assertEqual(due7["warranty"][0]["notice"], "D-7")

        expired = wt.compute_job(self.job(), today=date(2028, 1, 1))
        self.assertEqual(expired["overall_status"], "expired")
        self.assertEqual(expired["warranty"][0]["notice"], "만료")

    def test_multiple_trades_use_nearest_status(self):
        job = self.job(trades=["방수", "배관"], work_date="2025-12-20")
        result = wt.compute_job(job, today=date(2026, 12, 15))
        statuses = {entry["trade"]: entry["status"] for entry in result["warranty"]}
        self.assertEqual(statuses["방수"], "active")
        self.assertEqual(statuses["배관"], "due_d7")
        self.assertEqual(result["overall_status"], "due_d7")
        self.assertEqual(result["nearest_days_left"], 5)

    def test_free_check_window(self):
        due = wt.compute_job(self.job(), today=date(2026, 6, 10))
        self.assertEqual(due["free_check"]["status"], "due")
        self.assertEqual(due["free_check"]["due"], "2026-06-20")
        later = wt.compute_job(self.job(), today=date(2026, 9, 1))
        self.assertEqual(later["free_check"]["status"], "passed")

    def test_free_check_done_by_as_record(self):
        job = self.job(as_dates=["2026-06-25"])
        result = wt.compute_job(job, today=date(2026, 6, 10))
        self.assertEqual(result["free_check"]["status"], "done")

    def test_review_candidate_for_direct_customer(self):
        job = self.job(work_date="2026-10-01")
        due = wt.compute_job(job, today=date(2026, 10, 20))
        self.assertTrue(due["review"]["candidate"])
        self.assertEqual(due["review"]["status"], "due")
        waiting = wt.compute_job(job, today=date(2026, 10, 3))
        self.assertFalse(waiting["review"]["candidate"])
        self.assertEqual(waiting["review"]["status"], "waiting")
        late = wt.compute_job(job, today=date(2026, 12, 10))
        self.assertTrue(late["review"]["candidate"])
        self.assertEqual(late["review"]["status"], "late")

    def test_review_not_for_partner_or_collected(self):
        partner = wt.compute_job(self.job(partner="누수나라"), today=date(2026, 10, 20))
        self.assertFalse(partner["review"]["candidate"])
        self.assertEqual(partner["review"]["status"], "partner")
        collected = wt.compute_job(self.job(as_dates=["2026-10-10"]), today=date(2026, 10, 20))
        self.assertEqual(collected["review"]["status"], "collected")

    def test_unknown_work_date(self):
        result = wt.compute_job(self.job(work_date=None), today=date(2026, 1, 1))
        self.assertEqual(result["overall_status"], "unknown")
        self.assertEqual(result["warranty"], [])


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-warranty-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_collect_from_field_app_and_as(self):
        write(
            self.base / "현장데이터.json",
            {
                "projects": [
                    {"name": "예시현장A", "doneAt": "2025-12-20", "phases": ["욕실 방수", "배관 교체"]},
                    {"name": "예시현장B", "doneAt": "2025-06-01", "phases": ["미장"]},
                ],
                "asLog": [{"project": "예시현장A", "date": "2026-05-01", "memo": "점검"}],
            },
        )
        report = wt.build(
            sources={"field_app": str(self.base / "현장데이터.json")},
            root=self.base,
            today="2026-06-10",
        )
        names = {site["name"] for site in report["sites"]}
        self.assertEqual(names, {"예시현장A", "예시현장B"})
        a = next(site for site in report["sites"] if site["name"] == "예시현장A")
        self.assertEqual(a["as"]["count"], 1)
        self.assertIn("방수", a["trades"])
        self.assertEqual(report["counts"]["free_check"], 1)  # B 의 6개월 무상점검

    def test_build_finds_due_site_and_review_candidate(self):
        write(
            self.base / "현장데이터.json",
            {
                "projects": [
                    {"name": "예시현장A", "doneAt": "2025-12-20", "phases": ["배관"]},
                    {"name": "예시현장B", "doneAt": "2026-10-01", "phases": ["방수"]},
                ]
            },
        )
        report = wt.build(
            sources={"field_app": str(self.base / "현장데이터.json")},
            root=self.base,
            today="2026-12-15",
        )
        self.assertGreaterEqual(report["counts"]["due_d7"], 1)
        self.assertGreaterEqual(report["counts"]["review_candidates"], 1)
        self.assertTrue(report["expiring"])
        self.assertTrue(report["review_candidates"])

    def test_save_and_load_roundtrip(self):
        report = {"ok": True, "counts": {"sites": 1}}
        path = self.base / "data" / "warranty.json"
        wt.save(report, path)
        self.assertEqual(wt.load_report(path)["counts"]["sites"], 1)
        self.assertIsNone(wt.load_report(self.base / "data" / "none.json"))

    def test_db_fallback_without_sources(self):
        conn = db.connect(self.base / "loop_runs.db")
        try:
            db.upsert_one_cycle_site(
                conn,
                site_key="예시현장A",
                name="예시현장A",
                work_date="2025-12-20",
                partner=None,
                stages={"7_후기AS": {"closed": False, "reason": "확인 전", "evidence": []},
                        "3_작업보고": {"closed": True, "evidence": [{"detail": "욕실 방수"}]}},
                open_stages=["7_후기AS"],
                blocked=[],
            )
            report = wt.build(conn=conn, root=self.base, today="2026-12-15", sources={})
        finally:
            conn.close()
        self.assertEqual(report["counts"]["sites"], 1)
        site = report["sites"][0]
        self.assertEqual(site["trades"], ["방수"])
        self.assertTrue(site["review"]["candidate"])

    def test_scan_step_writes_report(self):
        write(self.base / "현장데이터.json", {"projects": [{"name": "예시현장A", "doneAt": "2025-12-20", "phases": ["방수"]}]})
        result = wt.scan_step(
            {"sources": {"field_app": str(self.base / "현장데이터.json")}, "today": "2026-12-15"},
            {"workdir": str(self.base), "db_path": str(self.base / "loop_runs.db")},
        )
        self.assertTrue(result["ok"])
        self.assertTrue((self.base / "data" / "warranty.json").is_file())
        saved = wt.load_report(self.base / "data" / "warranty.json")
        self.assertEqual(saved["counts"]["sites"], 1)

    def test_summary_provisional_then_stored(self):
        conn = db.connect(self.base / "loop_runs.db")
        try:
            summary = wt.summary(conn, root=self.base)
            self.assertTrue(summary["provisional"])
            wt.save({"ok": True, "counts": {"sites": 5}, "sites": [], "at": "2026-12-11"}, self.base / "data" / "warranty.json")
            stored = wt.summary(conn, root=self.base)
            self.assertFalse(stored["provisional"])
            self.assertEqual(stored["counts"]["sites"], 5)
        finally:
            conn.close()


class PrivacyTests(unittest.TestCase):
    def test_module_has_no_personal_literals(self):
        import re

        text = (ROOT / "woocheol" / "warranty_tracker.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)", text))
        self.assertIsNone(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text))
        self.assertNotIn("010-○○○○-○○○○", text)


if __name__ == "__main__":
    unittest.main()
