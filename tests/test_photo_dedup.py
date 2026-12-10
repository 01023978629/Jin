"""사진 중복 — 해시·지문·묶음·CSV·옮기기(지우지 않음)."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, photo_dedup  # noqa: E402

try:
    from PIL import Image, ImageDraw

    PIL = True
except Exception:  # pragma: no cover
    PIL = False


def make_photo(path: Path, size=(320, 240), color=(60, 90, 120), shape=True):
    """단색이 아닌 사진 — 지문이 서로 다르게 나오도록 도형을 그립니다."""
    image = Image.new("RGB", size, color)
    if shape:
        draw = ImageDraw.Draw(image)
        draw.rectangle([20, 20, size[0] - 40, size[1] - 40], outline=(240, 240, 240), width=6)
        draw.ellipse([60, 50, 140, 130], fill=(180, 40, 40))
    image.save(path)
    return path


class HashTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-dup-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sha256_is_stable_and_differs(self):
        first = self.base / "a.bin"
        second = self.base / "b.bin"
        first.write_bytes(b"hello")
        second.write_bytes(b"hello!")
        self.assertEqual(photo_dedup.sha256_file(first), photo_dedup.sha256_file(first))
        self.assertNotEqual(photo_dedup.sha256_file(first), photo_dedup.sha256_file(second))

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_image_size_and_dhash(self):
        path = make_photo(self.base / "a.jpg")
        self.assertEqual(photo_dedup.image_size(path), (320, 240))
        self.assertIsNotNone(photo_dedup.dhash(path))
        self.assertIsNotNone(photo_dedup.mean_brightness(path))

    def test_image_size_on_garbage(self):
        path = self.base / "x.jpg"
        path.write_bytes(b"not an image")
        self.assertIsNone(photo_dedup.image_size(path))
        self.assertIsNone(photo_dedup.dhash(path))

    def test_hamming(self):
        self.assertEqual(photo_dedup.hamming(0b1010, 0b1000), 1)
        self.assertEqual(photo_dedup.hamming(None, 1), 999)

    def test_size_close(self):
        self.assertTrue(photo_dedup._size_close(1000, 1010))
        self.assertFalse(photo_dedup._size_close(1000, 1100))
        self.assertFalse(photo_dedup._size_close(0, 10))


class FindTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-dup2-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_exact_duplicate_found(self):
        source = make_photo(self.base / "1.jpg")
        (self.base / "2.jpg").write_bytes(source.read_bytes())
        result = photo_dedup.find_duplicates(self.base)
        self.assertEqual(result["exact_groups"], 1)
        self.assertEqual(result["duplicates"], 1)
        self.assertEqual(result["groups"][0]["kind"], "exact")
        self.assertEqual(result["groups"][0]["keep"], "1.jpg")
        self.assertEqual(result["groups"][0]["dups"][0]["path"], "2.jpg")
        self.assertGreater(result["bytes_saved"], 0)

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_different_photos_not_grouped(self):
        make_photo(self.base / "a.jpg", color=(30, 30, 30), shape=False)
        make_photo(self.base / "b.jpg", color=(240, 240, 240), shape=False)
        make_photo(self.base / "c.jpg", size=(640, 480), color=(40, 40, 40))
        result = photo_dedup.find_duplicates(self.base)
        self.assertEqual(result["duplicates"], 0)

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_exact_only_skips_near(self):
        make_photo(self.base / "a.jpg", color=(60, 90, 120))
        make_photo(self.base / "b.jpg", color=(61, 91, 121))
        exact = photo_dedup.find_duplicates(self.base, exact_only=True)
        self.assertEqual(exact["near_groups"], 0)
        self.assertEqual(exact["duplicates"], 0)
        every = photo_dedup.find_duplicates(self.base)
        self.assertGreaterEqual(every["near_groups"], 1)

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_collect_skips_other_files(self):
        make_photo(self.base / "a.jpg")
        (self.base / "note.txt").write_text("x", encoding="utf-8")
        photos = photo_dedup.collect_photos(self.base)
        self.assertEqual(len(photos), 1)
        self.assertEqual(photos[0].rel, "a.jpg")

    def test_missing_folder_raises(self):
        with self.assertRaises(FileNotFoundError):
            photo_dedup.find_duplicates(self.base / "없음")

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_non_recursive(self):
        make_photo(self.base / "a.jpg")
        (self.base / "sub").mkdir()
        make_photo(self.base / "sub" / "b.jpg")
        self.assertEqual(len(photo_dedup.collect_photos(self.base, recursive=False)), 1)
        self.assertEqual(len(photo_dedup.collect_photos(self.base, recursive=True)), 2)


class CsvTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-dup3-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_rows_and_roundtrip(self):
        source = make_photo(self.base / "a.jpg")
        (self.base / "b.jpg").write_bytes(source.read_bytes())
        result = photo_dedup.find_duplicates(self.base)
        rows = photo_dedup.to_rows(result)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["action"], "keep")
        self.assertEqual(rows[1]["action"], "move")
        self.assertEqual(rows[0]["bytes"], str(source.stat().st_size))
        path = photo_dedup.write_csv(rows, self.base / "photo-dups.csv")
        loaded = photo_dedup.read_csv(path)
        self.assertEqual(len(loaded), 2)
        self.assertEqual(loaded[1]["path"], "b.jpg")
        self.assertEqual(photo_dedup.read_csv(self.base / "없음.csv"), [])

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_plan_and_dry_run_move(self):
        source = make_photo(self.base / "a.jpg")
        (self.base / "b.jpg").write_bytes(source.read_bytes())
        result = photo_dedup.find_duplicates(self.base)
        rows = photo_dedup.to_rows(result)
        plan = photo_dedup.plan_moves(rows)
        self.assertEqual(plan[0]["path"], "b.jpg")
        dry = photo_dedup.move_duplicates(self.base, rows, apply=False)
        self.assertTrue((self.base / "b.jpg").is_file())
        self.assertFalse(dry["applied"])
        self.assertIn("미리보기", dry["note"])

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_apply_moves_to_keep_folder_without_deleting(self):
        source = make_photo(self.base / "a.jpg")
        (self.base / "b.jpg").write_bytes(source.read_bytes())
        rows = photo_dedup.to_rows(photo_dedup.find_duplicates(self.base))
        keep = self.base / "보관"
        result = photo_dedup.move_duplicates(self.base, rows, apply=True, keep_folder=keep)
        self.assertTrue(result["applied"])
        self.assertFalse((self.base / "b.jpg").exists())
        self.assertTrue((keep / "b.jpg").is_file())
        self.assertTrue((self.base / "a.jpg").is_file())

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_run_records_and_writes_csv(self):
        source = make_photo(self.base / "a.jpg")
        (self.base / "b.jpg").write_bytes(source.read_bytes())
        conn = db.connect(self.base / "t.db")
        try:
            result = photo_dedup.run(conn, self.base, out_csv=self.base / "dups.csv")
            self.assertEqual(result["duplicates"], 1)
            self.assertTrue(Path(result["csv"]).is_file())
            runs = db.recent_runs(conn, kind="check")
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["mode"], "photo-dedup")
        finally:
            conn.close()

    @unittest.skipUnless(PIL, "Pillow 없음")
    def test_dedup_step(self):
        source = make_photo(self.base / "a.jpg")
        (self.base / "b.jpg").write_bytes(source.read_bytes())
        result = photo_dedup.dedup_step(
            {"folder": str(self.base), "out_csv": str(self.base / "dups.csv")},
            {"db_path": str(self.base / "t.db")},
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["duplicates"], 1)
        self.assertFalse(result["applied"])


if __name__ == "__main__":
    unittest.main()
