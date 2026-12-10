"""사례 초안 생성 · 개인정보/금지 문구 가드 테스트 (당근 30자 포함)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import case_generator, db  # noqa: E402

PHONE = "010" + "-" + "1234" + "-" + "5678"
UNIT = "101" + "동 " + "1203" + "호"
LONG_NAME_PART = "홍길동"
FORBIDDEN = "1인 직접 시공"
SAFE_RULES = {
    "block_phone": True,
    "block_unit_number": True,
    "warn_honorific": True,
    "warn_long_number": True,
    "forbidden_phrases": [FORBIDDEN],
    "allowed_phrases": [],
    "person_names": [],
}


class CaseGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-case-")
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "loop_runs.db"
        self.conn = db.connect(self.db_path)
        self.addCleanup(self.conn.close)
        db.upsert_site(
            self.conn, site_key="s1", name="둔산동 현장", address="대전 서구 둔산동 1234"
        )
        db.upsert_case(
            self.conn, case_key="c1", title="욕실 방수", site_key="s1",
            work_type="방수", work_date="2026-12-01", photo_count=6,
        )

    def set_notes(self, notes):
        db.upsert_case(
            self.conn, case_key="c1", title="욕실 방수", site_key="s1",
            work_type="방수", work_date="2026-12-01", photo_count=6, notes=notes,
        )

    def generate(self, **kwargs):
        kwargs.setdefault("rules", SAFE_RULES)
        return case_generator.generate(self.conn, "c1", **kwargs)

    # ------------------------------------------------------------ 형식

    def test_all_channels_respect_limits(self):
        result = self.generate()
        self.assertTrue(result["safe"])
        by_channel = {draft["channel"]: draft for draft in result["drafts"]}
        self.assertEqual(
            set(by_channel), {"danggeun", "threads", "kakaomap", "naver_blog"}
        )
        for draft in result["drafts"]:
            self.assertLessEqual(draft["lengths"]["body"], draft["body_limit"])
            if draft["title_limit"] is not None:
                self.assertLessEqual(draft["lengths"]["title"], draft["title_limit"])
        self.assertEqual(by_channel["danggeun"]["title_limit"], 30)
        self.assertIn("욕실 방수", by_channel["danggeun"]["title"])
        self.assertIsNone(by_channel["threads"]["title"])
        self.assertIn("#방수", by_channel["naver_blog"]["body"])

    def test_danggeun_title_is_trimmed_at_30(self):
        long_title = "대전 둔산동 아파트 욕실 방수와 배관 교체 그리고 줄눈 마감까지 한 번에"
        self.assertGreater(len(long_title), 30)
        db.upsert_case(
            self.conn, case_key="c2", title=long_title, site_key="s1", work_type="방수"
        )
        result = case_generator.generate(
            self.conn, "c2", channels=["danggeun"], rules=SAFE_RULES
        )
        draft = result["drafts"][0]
        self.assertLessEqual(len(draft["title"]), 30)
        self.assertTrue(draft["trimmed"])

    def test_unknown_channel_is_rejected(self):
        with self.assertRaises(ValueError):
            self.generate(channels=["instagram"])

    def test_missing_case_raises_keyerror(self):
        with self.assertRaises(KeyError):
            case_generator.generate(self.conn, "nope", rules=SAFE_RULES)

    # ------------------------------------------------------------ 가드

    def test_phone_number_blocks_and_masks(self):
        self.set_notes(f"현장 담당 연락처 {PHONE} 로 문의 주세요")
        result = self.generate(channels=["naver_blog"])
        draft = result["drafts"][0]
        self.assertFalse(result["safe"])
        self.assertEqual(draft["status"], "blocked")
        self.assertTrue(any(issue["code"] == "phone" for issue in draft["issues"]))
        self.assertNotIn(PHONE, draft["body"])
        self.assertIn(case_generator.MASK, draft["body"])

    def test_unit_number_blocks(self):
        self.set_notes(f"{UNIT} 세대 작업이었습니다")
        result = self.generate(channels=["naver_blog"])
        draft = result["drafts"][0]
        self.assertEqual(draft["status"], "blocked")
        self.assertTrue(any(issue["code"] == "unit_number" for issue in draft["issues"]))
        self.assertNotIn(UNIT, draft["body"])

    def test_forbidden_phrase_blocks_by_default(self):
        self.set_notes(f"{FORBIDDEN} 전문 업체입니다")
        result = self.generate(channels=["naver_blog"])
        self.assertEqual(result["drafts"][0]["status"], "blocked")
        self.assertIn(case_generator.MASK, result["drafts"][0]["body"])

    def test_allowed_phrase_override_unblocks(self):
        self.set_notes(f"{FORBIDDEN} 전문 업체입니다")
        rules = dict(SAFE_RULES, allowed_phrases=[FORBIDDEN])
        result = self.generate(channels=["naver_blog"], rules=rules)
        self.assertEqual(result["drafts"][0]["status"], "ok")
        self.assertIn(FORBIDDEN, result["drafts"][0]["body"])

    def test_person_names_from_rules_block(self):
        self.set_notes(f"{LONG_NAME_PART} 고객님 댁 작업")
        rules = dict(SAFE_RULES, person_names=[LONG_NAME_PART])
        result = self.generate(channels=["naver_blog"], rules=rules)
        draft = result["drafts"][0]
        self.assertEqual(draft["status"], "blocked")
        self.assertTrue(any(issue["code"] == "person_name" for issue in draft["issues"]))
        self.assertNotIn(LONG_NAME_PART, draft["body"])

    def test_honorific_pattern_warns(self):
        self.set_notes("김철수 고객님 요청으로 진행했습니다")
        result = self.generate(channels=["naver_blog"])
        draft = result["drafts"][0]
        self.assertEqual(draft["status"], "warn")
        self.assertTrue(any(issue["code"] == "honorific_name" for issue in draft["issues"]))

    def test_mask_helper(self):
        text = f"{PHONE} / {UNIT}"
        masked = case_generator.mask(text, SAFE_RULES)
        self.assertNotIn(PHONE, masked)
        self.assertNotIn(UNIT, masked)

    def test_rules_loaded_from_config_folder(self):
        config = Path(self.tmp.name) / "config"
        config.mkdir()
        (config / "guard_rules.json").write_text(
            json.dumps({"forbidden_phrases": ["최저가 보장"]}, ensure_ascii=False),
            encoding="utf-8",
        )
        rules, warnings = case_generator.load_rules(self.tmp.name)
        self.assertEqual(warnings, [])
        self.assertIn("최저가 보장", rules["forbidden_phrases"])
        self.assertTrue(rules["block_phone"])

    # ------------------------------------------------------------ 저장·CLI

    def test_save_drafts_writes_json(self):
        result = self.generate(channels=["danggeun"])
        path = case_generator.save_drafts(result, Path(self.tmp.name) / "drafts")
        self.assertTrue(path.is_file())
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["case_key"], "c1")

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "generate_case_draft.py"), *args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def test_cli_json_output(self):
        proc = self.run_cli("--case", "c1", "--db", str(self.db_path), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["results"][0]["case_key"], "c1")
        self.assertEqual(len(payload["results"][0]["drafts"]), 4)

    def test_cli_require_safe_exits_1_when_blocked(self):
        self.set_notes(f"연락처 {PHONE}")
        proc = self.run_cli(
            "--case", "c1", "--db", str(self.db_path), "--json", "--require-safe"
        )
        self.assertEqual(proc.returncode, 1)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["results"][0]["safe"])

    def test_cli_list_channels(self):
        proc = self.run_cli("--list-channels")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("danggeun", proc.stdout)
        self.assertIn("30", proc.stdout)


if __name__ == "__main__":
    unittest.main()
