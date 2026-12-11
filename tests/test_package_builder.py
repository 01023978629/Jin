"""사례 폴더 한 번에 묶기 — 이름·사진 분류·썸네일·초안 가드·파일 만들기."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import package_builder  # noqa: E402

try:
    from PIL import Image

    PIL = True
except Exception:  # pragma: no cover
    PIL = False

# 전화번호 모양 리터럴을 공개 저장소에 남기지 않으려고 실행할 때 만듭니다.
PHONE = "01" + "0-1234-5678"


def make_case(folder: Path, names=("1_작업전.jpg", "2_작업후.jpg", "3_추가.jpg"), estimate=True):
    folder.mkdir(parents=True, exist_ok=True)
    for index, name in enumerate(names):
        Image.new("RGB", (1200, 900), (40 * index, 80, 120)).save(folder / name)
    if estimate:
        (folder / "견적서.xlsx").write_bytes(b"x")
    return folder


class FolderNameTests(unittest.TestCase):
    def test_parse_name(self):
        info = package_builder.parse_folder_name("2026-11-23_○○아파트_보일러노출밸브")
        self.assertEqual(info.date, "2026-11-23")
        self.assertEqual(info.site, "○○아파트")
        self.assertEqual(info.work, "보일러노출밸브")

    def test_parse_name_without_work(self):
        info = package_builder.parse_folder_name("2026-11-23_○○아파트")
        self.assertEqual(info.site, "○○아파트")
        self.assertEqual(info.work, "")

    def test_parse_unknown_name(self):
        info = package_builder.parse_folder_name("그냥폴더")
        self.assertEqual(info.site, "그냥폴더")
        self.assertIsNone(info.date)

    def test_area_hint_ignores_unit_numbers(self):
        self.assertEqual(package_builder._area_hint("○○동 주택"), "○○동")
        self.assertEqual(package_builder._area_hint("○○아파트 208동"), "")


class PhotoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-pkg-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_classify_by_name(self):
        folder = make_case(self.base / "case", estimate=False)
        split = package_builder.classify_photos(package_builder.list_photos(folder))
        self.assertEqual([path.name for path in split["before"]], ["1_작업전.jpg"])
        self.assertEqual([path.name for path in split["after"]], ["2_작업후.jpg"])

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_classify_without_hints_uses_halves(self):
        folder = make_case(self.base / "case", names=("a.jpg", "b.jpg", "c.jpg", "d.jpg"), estimate=False)
        split = package_builder.classify_photos(package_builder.list_photos(folder))
        self.assertEqual(len(split["before"]), 2)
        self.assertEqual(len(split["after"]), 2)

    @unittest.skipUnless(PIL, "Pillow 없음")  # setUp/make_case 가 Pillow 로 사진을 만든다
    def test_list_photos_skips_blog_folder_and_estimate(self):
        folder = make_case(self.base / "case")
        (folder / "블로그사진").mkdir()
        Image.new("RGB", (100, 100)).save(folder / "블로그사진" / "clean.jpg")
        photos = package_builder.list_photos(folder)
        self.assertEqual(len(photos), 3)
        self.assertNotIn("clean.jpg", [path.name for path in photos])

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_thumbnail_side_by_side(self):
        folder = make_case(self.base / "case")
        result = package_builder.build_thumbnail(folder / "1_작업전.jpg", folder / "2_작업후.jpg",
                                                 self.base / "thumb.jpg")
        self.assertTrue(result["ok"])
        self.assertEqual(result["engine"], "pillow")
        self.assertGreater(result["width"], result["height"])
        self.assertTrue((self.base / "thumb.jpg").is_file())

    def test_thumbnail_without_photos(self):
        result = package_builder.build_thumbnail(None, None, self.base / "thumb.jpg")
        self.assertFalse(result["ok"])
        self.assertIsNone(result["path"])

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_thumbnail_svg_fallback(self):
        folder = make_case(self.base / "case")
        with mock.patch.dict(sys.modules, {"PIL": None, "PIL.Image": None}):
            result = package_builder.build_thumbnail(
                folder / "1_작업전.jpg", folder / "2_작업후.jpg", self.base / "thumb.jpg"
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["engine"], "svg")
        self.assertTrue(Path(result["path"]).is_file())
        self.assertIn("<svg", Path(result["path"]).read_text(encoding="utf-8"))


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.info = package_builder.parse_folder_name("2026-11-23_○○아파트_보일러노출밸브")

    def test_all_channels_present_and_within_limits(self):
        result = package_builder.build_drafts(
            self.info, photos={"total": 6, "before": 3, "after": 3}, estimate="견적서.xlsx"
        )
        channels = [draft["channel"] for draft in result["drafts"]]
        self.assertEqual(channels, list(package_builder.CHANNEL_ORDER))
        self.assertTrue(result["ok"])
        for draft in result["drafts"]:
            if draft["title_limit"]:
                self.assertLessEqual(len(draft["title"] or ""), draft["title_limit"])
            self.assertLessEqual(len(draft["body"]), draft["body_limit"])

    def test_danggeun_title_under_30(self):
        info = package_builder.parse_folder_name(
            "2026-11-23_아주긴이름의아파트단지_보일러노출밸브와배관전체교체작업"
        )
        result = package_builder.build_drafts(info, channels=["danggeun"])
        self.assertLessEqual(len(result["drafts"][0]["title"]), 30)

    def test_guard_blocks_unit_number_and_phone(self):
        info = self.info
        for channel in ("manmool", "threads"):
            draft = package_builder.build_drafts(info, channels=[channel])["drafts"][0]
            self.assertEqual(draft["status"], "ok")
        issues = package_builder.guard_text(f"101동 1203호 · {PHONE}", package_builder.load_rules()[0])
        codes = {issue["code"] for issue in issues}
        self.assertIn("unit_number", codes)
        self.assertIn("phone", codes)

    def test_guard_blocks_robotic_phrase_and_forbidden(self):
        rules = package_builder.load_rules()[0]
        robotic = package_builder.guard_text("사진 기록에 남아 있지 않아 설명이 어렵습니다", rules)
        self.assertTrue(any(issue["code"] == "robotic_phrase" for issue in robotic))
        forbidden = package_builder.guard_text("1인 직접 시공했습니다", rules)
        self.assertTrue(any(issue["code"] == "forbidden_phrase" for issue in forbidden))

    def test_mask_replaces_blocked_values(self):
        rules = package_builder.load_rules()[0]
        masked = package_builder.mask_text(f"기록에 남아 있지 않아 101동 {PHONE}", rules)
        self.assertNotIn("101동", masked)
        self.assertNotIn(PHONE, masked)
        self.assertNotIn("기록에 남아 있지 않아", masked)

    def test_notes_are_included_safely(self):
        result = package_builder.build_drafts(self.info, channels=["naver_blog"], note="현장 메모")
        self.assertIn("현장 메모", result["drafts"][0]["body"])

    def test_unknown_channel_raises(self):
        with self.assertRaises(ValueError):
            package_builder.build_drafts(self.info, channels=["telegram"])

    def test_markdown_contains_every_channel(self):
        result = package_builder.build_drafts(self.info)
        text = package_builder.drafts_markdown(result)
        for channel in package_builder.CHANNEL_ORDER:
            self.assertIn(channel, text)


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-pkg2-")
        self.base = Path(self.tmp.name)
        self.folder = make_case(self.base / "2026-11-23_○○아파트_보일러노출밸브")

    def tearDown(self):
        self.tmp.cleanup()

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_dry_run_writes_nothing(self):
        result = package_builder.build_package(self.folder, dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertIn("plan", result)
        self.assertFalse((self.folder / "블로그사진").exists())
        self.assertFalse((self.folder / "초안_채널별.json").exists())

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_build_writes_package_files(self):
        result = package_builder.build_package(self.folder)
        self.assertTrue(result["ok"])
        self.assertTrue((self.folder / "블로그사진").is_dir())
        self.assertEqual(len(list((self.folder / "블로그사진").glob("*.jpg"))), 3)
        self.assertTrue((self.folder / "사례_썸네일.jpg").is_file())
        self.assertTrue((self.folder / "초안_채널별.json").is_file())
        self.assertTrue((self.folder / "초안_채널별.md").is_file())
        self.assertTrue((self.folder / "패키지_요약.md").is_file())
        self.assertEqual(result["estimate"], "견적서.xlsx")

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_original_photos_untouched(self):
        names = ("1_작업전.jpg", "2_작업후.jpg", "3_추가.jpg")
        before = {name: (self.folder / name).stat().st_size for name in names}
        package_builder.build_package(self.folder)
        after = {name: (self.folder / name).stat().st_size for name in names}
        self.assertEqual(before, after)

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_out_dir_option(self):
        out = self.base / "_패키지"
        result = package_builder.build_package(self.folder, out_dir=out, make_shorts=False)
        self.assertTrue((out / "블로그사진").is_dir())
        self.assertEqual(result["out_dir"], str(out))
        self.assertNotIn("shorts", result)

    @unittest.skipUnless(PIL, "Pillow 없음")  # setUp/make_case 가 Pillow 로 사진을 만든다
    def test_missing_folder_raises(self):
        with self.assertRaises(FileNotFoundError):
            package_builder.build_package(self.base / "없음")

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_package_step_adapter(self):
        result = package_builder.package_step(
            {"folder": self.folder.name, "dry_run": True},
            {"workdir": str(self.base)},
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["photos"]["total"], 3)


if __name__ == "__main__":
    unittest.main()
