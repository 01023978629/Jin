"""9:16 쇼츠 — 계획·명령줄·dry-run·실제 ffmpeg(있으면)."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import shorts_maker  # noqa: E402

try:
    from PIL import Image

    PIL = True
except Exception:  # pragma: no cover
    PIL = False

HAS_FFMPEG = shorts_maker.ffmpeg_available()


def photos(folder: Path, count: int = 3):
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        Image.new("RGB", (1200, 900), (30 * index, 90, 120)).save(folder / f"{index}.jpg")
    return folder


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-shorts-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_plan_basics(self):
        folder = photos(self.base / "2026-11-23_현장_배관", 3)
        plan = shorts_maker.build_plan(folder, per_image_s=2.0)
        self.assertEqual(len(plan.images), 3)
        self.assertEqual(plan.total_s, 6.0)
        self.assertEqual(plan.width, 1080)
        self.assertEqual(plan.height, 1920)
        self.assertIn("1080", shorts_maker.VIDEO_FILTER)
        payload = plan.as_dict()
        self.assertEqual(payload["aspect"], "9:16")
        self.assertIn("libx264", payload["argv"])
        self.assertIn("ffconcat version 1.0", payload["concat"])

    def test_empty_folder_warns(self):
        empty = self.base / "빈폴더"
        empty.mkdir()
        plan = shorts_maker.build_plan(empty)
        self.assertEqual(plan.images, [])
        self.assertTrue(any("사진이 없습니다" in warning for warning in plan.warnings))

    def test_invalid_options(self):
        with self.assertRaises(ValueError):
            shorts_maker.build_plan(self.base, per_image_s=0)
        with self.assertRaises(ValueError):
            shorts_maker.build_plan(self.base, fps=0)

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_image_limit_and_warnings(self):
        folder = photos(self.base / "많은사진", 15)
        plan = shorts_maker.build_plan(folder)
        self.assertEqual(len(plan.images), shorts_maker.MAX_IMAGES)
        self.assertTrue(any("앞 12장" in warning for warning in plan.warnings))

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_blog_photos_preferred(self):
        folder = photos(self.base / "사례", 2)
        blog = folder / "블로그사진"
        blog.mkdir()
        Image.new("RGB", (900, 1600), (10, 20, 30)).save(blog / "clean1.jpg")
        plan = shorts_maker.build_plan(folder)
        self.assertTrue(all("블로그사진" in path for path in plan.images))

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_write_plan_file(self):
        folder = photos(self.base / "사례", 2)
        plan = shorts_maker.build_plan(folder)
        target = shorts_maker.write_plan(plan, self.base / "plan.json")
        text = target.read_text(encoding="utf-8")
        self.assertIn("total_s", text)
        self.assertIn("plan_at", text)

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_dry_run_never_runs_ffmpeg(self):
        folder = photos(self.base / "사례", 2)
        result = shorts_maker.build_shorts(folder, dry_run=True)
        self.assertFalse(result["ok"])
        self.assertTrue(result["dry_run"])
        self.assertFalse(Path(result["plan"]["out"]).exists())

    def test_missing_folder_gives_plan(self):
        result = shorts_maker.build_shorts(self.base / "없음")
        self.assertTrue(result["dry_run"])


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-shorts2-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_ffmpeg_missing_returns_plan(self):
        from unittest import mock

        folder = photos(self.base / "사례", 2)
        with mock.patch.object(shorts_maker, "ffmpeg_binary", return_value=None):
            result = shorts_maker.build_shorts(folder)
        self.assertFalse(result["ok"])
        self.assertTrue(result["dry_run"])
        self.assertIn("plan", result)
        self.assertIn("ffmpeg", result["reason"])

    @unittest.skipUnless(PIL and HAS_FFMPEG, "Pillow·ffmpeg 필요")
    def test_builds_vertical_mp4(self):
        folder = photos(self.base / "사례", 3)
        out = self.base / "out.mp4"
        result = shorts_maker.build_shorts(folder, out, per_image_s=0.6)
        self.assertTrue(result["ok"], result.get("reason"))
        self.assertTrue(out.is_file())
        self.assertGreater(result["bytes"], 0)
        probe = subprocess.run(
            [shutil.which("ffprobe"), "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "csv=p=0", str(out)],
            capture_output=True, text=True,
        ).stdout.strip()
        self.assertEqual(probe, "1080,1920")

    @unittest.skipUnless(PIL and HAS_FFMPEG, "Pillow·ffmpeg 필요")
    def test_duration_of(self):
        folder = photos(self.base / "사례", 2)
        out = self.base / "out.mp4"
        shorts_maker.build_shorts(folder, out, per_image_s=0.5)
        duration = shorts_maker.duration_of(out)
        self.assertIsNotNone(duration)
        self.assertGreater(duration, 0)

    def test_duration_of_missing_file(self):
        self.assertIsNone(shorts_maker.duration_of(self.base / "없음.mp4"))

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_shorts_step_adapter(self):
        folder = photos(self.base / "2026-11-23_현장_공정", 2)
        result = shorts_maker.shorts_step(
            {"folder": folder.name, "dry_run": True, "plan_out": "plan.json"},
            {"workdir": str(self.base)},
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["images"], 2)
        self.assertTrue(Path(result["plan"]).is_file())


if __name__ == "__main__":
    unittest.main()
