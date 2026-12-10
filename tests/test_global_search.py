"""통합 검색 — DB 표 + data/*.json, escape, 종류 필터."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import approval_queue, db, global_search, publish_queue, work_queue  # noqa: E402


def write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="woocheol-search-")
        cls.base = Path(cls.tmp.name)
        cls.conn = db.connect(cls.base / "loop_runs.db")
        db.upsert_site(cls.conn, site_key="예시현장A", name="예시현장A", address="대전 예시로 1")
        db.upsert_site(cls.conn, site_key="예시현장B", name="예시현장B", address="대전 다른로 2")
        db.upsert_case(cls.conn, case_key="case-a", title="예시현장A 욕실 방수", site_key="예시현장A",
                       work_type="방수", work_date="2026-11-20")
        db.upsert_one_cycle_site(
            cls.conn, site_key="예시현장A", name="예시현장A", aliases=["○○아파트"],
            work_date="2026-11-20", partner="누수나라", open_stages=["5_수금"], blocked=[],
            stages={"5_수금": {"closed": False}},
        )
        work_queue.add(cls.conn, kind="case_draft", title="예시현장A 사례 초안", subject="wq-a")
        approval_queue.request(cls.conn, kind="publish", title="예시현장A 게시 승인", subject="ap-a")
        publish_queue.enqueue(cls.conn, channel="danggeun", title="예시현장A 방수 글",
                              body="욕실 방수 사례", case_key="예시현장A")
        db.add_alert(cls.conn, kind="info", title="예시현장A 확인", message="보증 임박")
        write(cls.base / "data" / "reconcile.json",
              {"rows": [{"site": "예시현장A", "partner": "누수나라", "billed": 500000, "paid": 200000,
                          "receivable": 300000, "status": "partial", "risk": "attention"}]})
        write(cls.base / "data" / "warranty.json",
              {"sites": [{"name": "예시현장A", "trades": ["방수", "배관"], "warranty_end": "2027-11-20",
                          "overall_status": "active", "nearest_days_left": 300, "work_date": "2026-11-20"}]})
        write(cls.base / "data" / "alerts.json",
              {"items": [{"key": "warranty:abc", "kind": "warranty", "title": "보증 D-30 — 예시현장A",
                          "message": "배관 보증", "status": "open", "severity": "warning"}]})

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.tmp.cleanup()

    def test_finds_across_all_types(self):
        result = global_search.search(self.conn, "예시현장A", root=self.base)
        types = {group["type"] for group in result["groups"]}
        for expected in ("site", "case", "cycle", "task", "approval", "publish", "alert", "reconcile", "warranty"):
            with self.subTest(type=expected):
                self.assertIn(expected, types)
        self.assertGreaterEqual(result["total"], 8)

    def test_alias_search(self):
        result = global_search.search(self.conn, "○○아파트", root=self.base)
        self.assertIn("cycle", {group["type"] for group in result["groups"]})

    def test_type_filter(self):
        result = global_search.search(self.conn, "예시현장A", root=self.base, types=["site", "warranty"])
        self.assertEqual({group["type"] for group in result["groups"]}, {"site", "warranty"})

    def test_short_query_and_empty(self):
        empty = global_search.search(self.conn, "")
        self.assertEqual(empty["total"], 0)
        self.assertIn("note", empty)
        short = global_search.search(self.conn, "예")
        self.assertFalse(short["ok"])
        self.assertIn("error", short)

    def test_wildcards_are_escaped(self):
        result = global_search.search(self.conn, "%", root=self.base)
        self.assertEqual(result["total"], 0)
        underscore = global_search.search(self.conn, "__", root=self.base)
        self.assertEqual(underscore["total"], 0)

    def test_limit(self):
        result = global_search.search(self.conn, "예시현장", root=self.base, limit=1)
        for group in result["groups"]:
            self.assertLessEqual(group["count"], 1)

    def test_no_conn_still_searches_files(self):
        result = global_search.search(None, "예시현장A", root=self.base)
        types = {group["type"] for group in result["groups"]}
        self.assertIn("reconcile", types)
        self.assertIn("warranty", types)


if __name__ == "__main__":
    unittest.main()
