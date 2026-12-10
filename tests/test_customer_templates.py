"""고객 안내문 — 종류별 문구·가드·승인 큐 후보 (자동 발송 없음)."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import approval_queue, customer_templates as ct, db  # noqa: E402


class TemplateTests(unittest.TestCase):
    def test_all_kinds_render(self):
        values = {
            "site": "예시현장A", "date": "2026-12-20", "time": "09:00",
            "work": "욕실 방수", "amount": 350000, "account": "○○은행 000-000",
        }
        for item in ct.kinds():
            with self.subTest(kind=item["kind"]):
                result = ct.render(item["kind"], values)
                self.assertTrue(result["ok"])
                self.assertTrue(result["title"])
                self.assertGreater(len(result["body"]), 30)
                self.assertFalse(result["auto_send"])

    def test_missing_required_is_not_safe(self):
        result = ct.render("booking_confirmed", {"site": "예시현장A"})
        self.assertIn("date", result["missing"])
        self.assertIn("time", result["missing"])
        self.assertFalse(result["safe"])

    def test_amount_formatting(self):
        result = ct.render("payment_request", {"site": "예시현장A", "amount": "1,250,000원"})
        self.assertIn("1,250,000원", result["body"])

    def test_warranty_text_from_config(self):
        text = ct.warranty_text({"trades": ["방수", "배관"]}, ROOT)
        self.assertIn("방수 24개월", text)
        self.assertIn("배관 12개월", text)

    def test_phone_blocks_but_allow_contact_downgrades(self):
        values = {"site": "예시현장A", "date": "2026-12-20", "time": "09:00",
                  "account": "연락 " + "010-" + "1234-5678"}
        blocked = ct.render("payment_request", values)
        self.assertFalse(blocked["safe"])
        self.assertTrue(any(issue["severity"] == "block" for issue in blocked["issues"]))
        allowed = ct.render("payment_request", values, allow_contact=True)
        self.assertTrue(allowed["safe"])
        self.assertTrue(any(issue["code"] == "phone" for issue in allowed["issues"]))

    def test_unknown_kind_rejected(self):
        with self.assertRaises(ct.TemplateError):
            ct.render("없는안내문", {})

    def test_no_personal_data_in_default_body(self):
        for item in ct.kinds():
            result = ct.render(item["kind"], {"site": "예시현장A", "date": "2026-12-20", "time": "09:00"})
            self.assertNotIn("010-", result["body"])
            self.assertNotIn("@", result["body"])

    def test_to_approval_is_not_send(self):
        with tempfile.TemporaryDirectory() as folder:
            conn = db.connect(Path(folder) / "loop_runs.db")
            try:
                rendered = ct.render(
                    "after_work", {"site": "예시현장A", "work": "욕실 방수", "trades": ["방수"]}
                )
                item = ct.to_approval(conn, rendered, channel="kakao", site="예시현장A")
                self.assertEqual(item["kind"], "other")
                self.assertEqual(item["status"], "pending")
                self.assertFalse(item["payload"]["auto_send"])
                again = ct.to_approval(conn, rendered, channel="kakao", site="예시현장A")
                self.assertFalse(again["created"])
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
