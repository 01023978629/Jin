"""사례 게시 준비 검사 테스트 — 개인정보 값은 붙여서 만들어 리터럴을 남기지 않습니다."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import checks  # noqa: E402

PHONE = "010" + "-" + "1234" + "-" + "5678"
EMAIL = "seller" + "@" + "example.com"
UNIT = "101" + "동 " + "1203" + "호"
RESIDENT = "900101" + "-" + "1234567"


def valid_case(**overrides):
    case = {
        "case_key": "c1",
        "title": "욕실 방수 시공",
        "work_type": "방수",
        "status": "draft",
        "notes": "현장 설명만 적었습니다.",
        "photos": [
            {"file": "before-1.jpg", "phase": "before"},
            {"file": "after-1.jpg", "phase": "after"},
        ],
    }
    case.update(overrides)
    return case


class ScanTests(unittest.TestCase):
    def test_finds_and_masks_personal_data(self):
        found = checks.scan_personal_data(f"연락 {PHONE} 메일 {EMAIL} 주소 {UNIT} 주민 {RESIDENT}")
        kinds = {item["kind"] for item in found}
        self.assertEqual(kinds, {"phone", "email", "unit", "resident_id"})
        text = json.dumps(found, ensure_ascii=False)
        self.assertNotIn("1234", text)
        self.assertNotIn("1234567", text)
        self.assertIn("***", text)

    def test_clean_text_returns_empty(self):
        self.assertEqual(checks.scan_personal_data("욕실 타일 교체, 3일 소요"), [])

    def test_mask_short_value(self):
        self.assertEqual(checks.mask("12"), "**")
        self.assertEqual(checks.mask("0101234"), "010****")


class PhotoTests(unittest.TestCase):
    def test_valid_order(self):
        self.assertEqual(checks.photo_issues(valid_case()["photos"]), [])

    def test_after_before_order_is_noted(self):
        issues = checks.photo_issues(
            [
                {"file": "after.jpg", "phase": "after"},
                {"file": "before.jpg", "phase": "before"},
            ]
        )
        self.assertIn("photo_order", {issue["code"] for issue in issues})

    def test_missing_phase_and_empty(self):
        codes = {issue["code"] for issue in checks.photo_issues([])}
        self.assertIn("photo_missing", codes)
        codes = {
            issue["code"]
            for issue in checks.photo_issues([{"file": "only.jpg", "phase": "before"}])
        }
        self.assertIn("photo_missing_after", codes)

    def test_duplicate_and_invalid(self):
        issues = checks.photo_issues(
            [
                {"file": "same.jpg", "phase": "before"},
                {"file": "same.jpg", "phase": "after"},
                {"phase": "after"},
            ]
        )
        codes = {issue["code"] for issue in issues}
        self.assertIn("photo_duplicate", codes)
        self.assertIn("photo_invalid", codes)

    def test_order_field_controls_position(self):
        issues = checks.photo_issues(
            [
                {"file": "b.jpg", "phase": "before", "order": 2},
                {"file": "a.jpg", "phase": "after", "order": 1},
            ]
        )
        self.assertIn("photo_order", {issue["code"] for issue in issues})


class DraftTests(unittest.TestCase):
    def test_valid_draft(self):
        result = checks.validate_case_draft(valid_case())
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["case_key"], "c1")

    def test_missing_title_and_work_type(self):
        result = checks.validate_case_draft(valid_case(title="", work_type=""))
        codes = {issue["code"] for issue in result["issues"]}
        self.assertFalse(result["ok"])
        self.assertIn("title", codes)
        self.assertIn("work_type", codes)

    def test_personal_data_blocks_publish(self):
        result = checks.validate_case_draft(valid_case(notes=f"문의 {PHONE}"))
        self.assertFalse(result["ok"])
        issue = [item for item in result["issues"] if item["code"] == "personal_data"][0]
        self.assertIn("phone", issue["message"])
        self.assertNotIn("1234", issue["message"])

    def test_invalid_case_value(self):
        self.assertFalse(checks.validate_case_draft("nope")["ok"])


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-checks-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_prepare_writes_masked_report(self):
        payload = {
            "cases": [
                valid_case(),
                valid_case(
                    case_key="c2",
                    title="",
                    notes=f"연락처 {PHONE}",
                ),
            ]
        }
        (self.root / "현장데이터.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        result = checks.prepare_case_publish(
            {"file": "현장데이터.json", "out": "data/report.json"},
            {"workdir": str(self.root)},
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["cases"], 2)
        self.assertEqual(result["blocked"], 1)
        report = Path(result["report"])
        self.assertTrue(report.is_file())
        text = report.read_text(encoding="utf-8")
        self.assertNotIn("1234", text)
        self.assertIn("personal_data", text)

    def test_missing_file_is_reported(self):
        result = checks.prepare_case_publish({}, {"workdir": str(self.root)})
        self.assertFalse(result["ok"])
        self.assertEqual(result["issues"][0]["code"], "file_missing")
        # 실패해도 판정 단계가 읽을 보고서는 남깁니다.
        report = json.loads(Path(result["report"]).read_text(encoding="utf-8"))
        self.assertFalse(report["ok"])
        self.assertEqual(report["issues"][0]["code"], "file_missing")

    def test_gate_reads_report(self):
        path = self.root / "qa.json"
        path.write_text(json.dumps({"ok": True, "issues": []}), encoding="utf-8")
        self.assertTrue(checks.gate_report({"file": "qa.json"}, {"workdir": str(self.root)})["ok"])
        path.write_text(
            json.dumps({"ok": False, "issues": [{"code": "overflow", "message": "넘침"}]}),
            encoding="utf-8",
        )
        result = checks.gate_report({"file": "qa.json"}, {"workdir": str(self.root)})
        self.assertFalse(result["ok"])
        self.assertEqual(result["issues"][0]["code"], "overflow")

    def test_gate_missing_report_fails(self):
        result = checks.gate_report({"file": "nope.json"}, {"workdir": str(self.root)})
        self.assertFalse(result["ok"])
        self.assertEqual(result["issues"][0]["code"], "report_missing")


if __name__ == "__main__":
    unittest.main()
