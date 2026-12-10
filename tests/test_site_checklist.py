"""현장 체크리스트 — 공정별 필수 작업·사진 컷·누락 경고."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import site_checklist as sc  # noqa: E402


class DefinitionTests(unittest.TestCase):
    def test_known_trades(self):
        for trade in ("방수", "배관", "미장", "도배", "장판", "타일", "단열", "수전"):
            with self.subTest(trade=trade):
                definition = sc.definitions(trade)
                self.assertTrue(definition["known"])
                self.assertTrue(definition["tasks"])
                self.assertTrue(definition["shots"])
                self.assertEqual({shot["stage"] for shot in definition["shots"]}, {"before", "during", "after"})

    def test_alias_and_unknown(self):
        self.assertEqual(sc.definitions("욕실 방수")["trade"], "방수")
        unknown = sc.definitions("지붕 청소")
        self.assertFalse(unknown["known"])
        self.assertTrue(unknown["tasks"])  # 공통 항목


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-check-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_board_has_photo_warnings(self):
        board = sc.get("예시현장A", "방수", root=self.base)
        self.assertEqual(board["site"], "예시현장A")
        self.assertEqual(board["progress"]["tasks_done"], 0)
        self.assertTrue(any(issue["code"] == "photo_missing" for issue in board["warnings"]))
        self.assertEqual(board["photos"], {"before": 0, "during": 0, "after": 0})

    def test_update_task_and_photos(self):
        board = sc.update("예시현장A", "방수", kind="task", item_id="dry", done=True, root=self.base)
        self.assertEqual(board["tasks"][0]["done"], True)
        self.assertEqual(board["progress"]["tasks_done"], 1)
        board = sc.update(
            "예시현장A", "방수", kind="shot", item_id="before_all", done=True,
            photos={"before": 2, "during": 3, "after": 2}, root=self.base,
        )
        self.assertEqual(board["photos"]["during"], 3)
        self.assertFalse(any(issue["code"] == "photo_missing" for issue in board["warnings"]))
        self.assertTrue(any(issue["code"] == "task_missing" for issue in board["warnings"]))

    def test_set_photos_only(self):
        board = sc.set_photos("예시현장A", "배관", {"before": 1}, root=self.base)
        self.assertEqual(board["photos"], {"before": 1, "during": 0, "after": 0})
        self.assertTrue(any(issue["code"] == "photo_missing" for issue in board["warnings"]))

    def test_persistence_across_calls(self):
        sc.update("예시현장A", "도배", kind="task", item_id="strip", done=True, root=self.base)
        board = sc.get("예시현장A", "도배", root=self.base)
        self.assertTrue(next(item for item in board["tasks"] if item["id"] == "strip")["done"])
        self.assertTrue((self.base / "data" / "checklists.json").is_file())

    def test_bad_input(self):
        with self.assertRaises(sc.ChecklistError):
            sc.update("예시현장A", "방수", kind="done", item_id="dry", root=self.base)
        with self.assertRaises(sc.ChecklistError):
            sc.update("예시현장A", "방수", kind="task", item_id="없는항목", root=self.base)

    def test_summary_lists_states(self):
        sc.update("예시현장A", "방수", kind="task", item_id="dry", done=True, root=self.base)
        sc.update("예시현장B", "배관", kind="task", item_id="material", done=True, root=self.base)
        summary = sc.summary(self.base)
        self.assertEqual(summary["count"], 2)
        self.assertEqual({item["site"] for item in summary["items"]}, {"예시현장A", "예시현장B"})
        self.assertIn("방수", summary["definitions"])

    def test_no_personal_data(self):
        import re

        text = (ROOT / "woocheol" / "site_checklist.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)", text))


if __name__ == "__main__":
    unittest.main()
