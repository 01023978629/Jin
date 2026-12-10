"""사진 EXIF · GPS 정리 테스트 — 진짜 JPEG 바이트를 만들어 화소 보존까지 확인합니다."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
for path in (str(ROOT), str(FIXTURES)):
    if path not in sys.path:
        sys.path.insert(0, path)

from sample_files import build_exif, build_xmp, jpeg_bytes, scan_bytes  # noqa: E402
from woocheol import db, photo_sanitizer  # noqa: E402

CLI = ROOT / "scripts" / "sanitize_photos.py"


class SanitizeBytesTests(unittest.TestCase):
    def test_parses_segments_in_order(self):
        data = jpeg_bytes(build_exif(), comment=b"note")
        segments = photo_sanitizer.parse_segments(data)
        self.assertEqual(segments[0].name, "SOI")
        self.assertEqual(segments[-1].name, "EOI")
        self.assertIn("APP0", [item.name for item in segments])
        self.assertIn("APP1", [item.name for item in segments])
        self.assertIn("SCAN", [item.name for item in segments])
        self.assertEqual(sum(item.length for item in segments), len(data))

    def test_strips_exif_and_comment_but_keeps_pixels(self):
        data = jpeg_bytes(build_exif(), comment=b"private note")
        cleaned, report = photo_sanitizer.sanitize_bytes(data)
        self.assertNotIn(b"Exif", cleaned)
        self.assertNotIn(b"SampleCam", cleaned)
        self.assertNotIn(b"private note", cleaned)
        self.assertTrue(report.gps)
        self.assertEqual(scan_bytes(cleaned), scan_bytes(data))
        self.assertEqual(cleaned[:2], b"\xff\xd8")
        self.assertEqual(cleaned[-2:], b"\xff\xd9")
        self.assertLess(len(cleaned), len(data))
        kinds = {item["kind"] for item in report.stripped}
        self.assertEqual(kinds, {"exif", "comment"})
        self.assertIn("Make", report.metadata)
        self.assertIn("GPSLatitude", report.metadata)

    def test_keeps_app0_jfif_by_default(self):
        data = jpeg_bytes(build_exif())
        cleaned, _report = photo_sanitizer.sanitize_bytes(data)
        self.assertIn(b"JFIF", cleaned)
        self.assertIn("APP0", [item.name for item in photo_sanitizer.parse_segments(cleaned)])

    def test_strip_all_removes_every_app_segment(self):
        data = jpeg_bytes(build_exif())
        cleaned, report = photo_sanitizer.sanitize_bytes(data, strip="all")
        self.assertNotIn(b"JFIF", cleaned)
        self.assertNotIn(b"Exif", cleaned)
        self.assertEqual(scan_bytes(cleaned), scan_bytes(data))
        self.assertEqual({item["marker"] for item in report.stripped}, {"APP0", "APP1"})

    def test_xmp_is_detected_and_removed(self):
        data = jpeg_bytes(build_xmp(gps=True))
        cleaned, report = photo_sanitizer.sanitize_bytes(data)
        self.assertNotIn(b"xmpmeta", cleaned)
        self.assertTrue(report.gps)
        self.assertIn("XMP", report.metadata)
        self.assertEqual(report.stripped[0]["kind"], "xmp")

    def test_iptc_app13_is_removed(self):
        data = jpeg_bytes(app13=b"Photoshop 3.0\x00iptc-block")
        cleaned, report = photo_sanitizer.sanitize_bytes(data)
        self.assertNotIn(b"iptc-block", cleaned)
        self.assertEqual(report.stripped[0]["kind"], "iptc")

    def test_exif_without_gps_is_not_gps(self):
        data = jpeg_bytes(build_exif(gps=False))
        _cleaned, report = photo_sanitizer.sanitize_bytes(data)
        self.assertFalse(report.gps)
        self.assertIn("Model", report.metadata)

    def test_embedded_trailer_image_is_also_sanitized(self):
        outer = jpeg_bytes(build_exif(), comment=b"outer note") + jpeg_bytes(build_exif())
        cleaned, report = photo_sanitizer.sanitize_bytes(outer)
        self.assertNotIn(b"Exif", cleaned)
        self.assertNotIn(b"SampleCam", cleaned)
        self.assertTrue(report.gps)
        self.assertTrue(any("내장 이미지" in warning for warning in report.warnings))
        self.assertTrue(any(item.get("where") == "inner" for item in report.stripped))

        before = [item.raw for item in photo_sanitizer.parse_segments(outer) if item.marker == photo_sanitizer.SCAN]
        after = [item.raw for item in photo_sanitizer.parse_segments(cleaned) if item.marker == photo_sanitizer.SCAN]
        self.assertEqual(before[0], after[0])
        trailer = [item.raw for item in photo_sanitizer.parse_segments(cleaned) if item.marker == photo_sanitizer.TRAILER]
        self.assertTrue(trailer)
        self.assertEqual(photo_sanitizer.parse_segments(trailer[0])[0].name, "SOI")

    def test_unreadable_trailer_with_metadata_is_not_written(self):
        data = jpeg_bytes(build_exif()) + b"\xff\xd8garbage-with-Exif"
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "a.jpg"
            source.write_bytes(data)
            target = Path(tmp) / "out" / "a.jpg"
            result = photo_sanitizer.sanitize_file(source, out_path=target)
            self.assertFalse(result.ok)
            self.assertIn("꼬리", result.error)
            self.assertTrue(result.gps)
            self.assertFalse(target.exists())

    def test_non_jpeg_trailer_is_left_alone(self):
        outer = jpeg_bytes() + b"MP4VIDEO-DATA"
        cleaned, report = photo_sanitizer.sanitize_bytes(outer)
        self.assertTrue(cleaned.endswith(b"MP4VIDEO-DATA"))
        self.assertFalse(report.gps)

    def test_big_endian_exif_is_read(self):
        data = jpeg_bytes(build_exif(byte_order="MM"))
        _cleaned, report = photo_sanitizer.sanitize_bytes(data)
        self.assertTrue(report.gps)
        self.assertIn("GPS", report.metadata)

    def test_untouched_file_has_nothing_to_strip(self):
        data = jpeg_bytes()
        cleaned, report = photo_sanitizer.sanitize_bytes(data)
        self.assertEqual(cleaned, data)
        self.assertEqual(report.stripped, [])
        self.assertTrue(report.warnings)

    def test_rejects_non_jpeg(self):
        with self.assertRaises(photo_sanitizer.JpegError):
            photo_sanitizer.sanitize_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        with self.assertRaises(photo_sanitizer.JpegError):
            photo_sanitizer.sanitize_bytes(b"")
        with self.assertRaises(photo_sanitizer.JpegError):
            photo_sanitizer.sanitize_bytes(b"\xff\xd8\xff\xe1\x00\x40short")

    def test_verify_reports_changed_scan(self):
        data = jpeg_bytes(build_exif())
        cleaned, _report = photo_sanitizer.sanitize_bytes(data)
        tampered = cleaned.replace(scan_bytes(cleaned), b"\x00" * len(scan_bytes(cleaned)))
        problems = photo_sanitizer.verify_clean(data, tampered)
        self.assertTrue(any("달라졌습니다" in item for item in problems))

    def test_unknown_strip_preset(self):
        with self.assertRaises(ValueError):
            photo_sanitizer.normalize_strip("everything")


class SanitizeFolderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-photo-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.folder = self.root / "현장사진"
        (self.folder / "101동").mkdir(parents=True)
        (self.folder / "a.jpg").write_bytes(jpeg_bytes(build_exif(), comment=b"note"))
        (self.folder / "101동" / "b.JPG").write_bytes(jpeg_bytes(build_exif(gps=False)))
        (self.folder / "clean.jpg").write_bytes(jpeg_bytes())
        (self.folder / "memo.txt").write_text("사진 아님", encoding="utf-8")
        self.db_path = self.root / "loop_runs.db"

    def connect(self):
        conn = db.connect(self.db_path)
        self.addCleanup(conn.close)
        return conn

    def test_dry_run_writes_nothing_and_records(self):
        conn = self.connect()
        summary = photo_sanitizer.sanitize_folder(conn, self.folder, dry_run=True)
        self.assertTrue(summary["dry_run"])
        self.assertEqual(summary["counts"]["scanned"], 3)
        self.assertEqual(summary["counts"]["gps"], 1)
        self.assertEqual(summary["counts"]["sanitized"], 0)
        self.assertFalse((self.root / "현장사진_clean").exists())
        run = db.get_run(conn, summary["run_id"])
        self.assertEqual(run["kind"], "sanitize")
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["detail"]["gps"], 1)
        self.assertEqual(run["detail"]["dry_run"], True)

    def test_out_dir_copies_tree_and_strips(self):
        conn = self.connect()
        summary = photo_sanitizer.sanitize_folder(conn, self.folder)
        out = self.root / "현장사진_clean"
        self.assertTrue((out / "a.jpg").is_file())
        self.assertTrue((out / "101동" / "b.JPG").is_file())
        self.assertTrue((out / "clean.jpg").is_file())
        self.assertFalse((out / "memo.txt").exists())
        self.assertNotIn(b"Exif", (out / "a.jpg").read_bytes())
        self.assertEqual((self.folder / "a.jpg").read_bytes(), jpeg_bytes(build_exif(), comment=b"note"))
        self.assertEqual(summary["counts"]["sanitized"], 2)
        self.assertEqual(summary["counts"]["copied"], 1)
        self.assertEqual(summary["counts"]["gps"], 1)
        self.assertEqual(sorted(summary["gps_files"]), ["a.jpg"])
        alerts = db.list_alerts(conn)
        self.assertTrue(any("GPS" in alert["title"] for alert in alerts))
        self.assertEqual(alerts[0]["severity"], "warning")

    def test_records_relative_paths_only(self):
        conn = self.connect()
        summary = photo_sanitizer.sanitize_folder(conn, self.folder, out_dir=self.root / "정리본")
        paths = [item["path"] for item in summary["files"]]
        self.assertEqual(sorted(paths), ["101동/b.JPG", "a.jpg", "clean.jpg"])
        self.assertFalse(any(str(self.root) in path for path in paths))

    def test_inplace_overwrites_shrinks_and_verifies(self):
        conn = self.connect()
        before = (self.folder / "a.jpg").stat().st_size
        summary = photo_sanitizer.sanitize_folder(conn, self.folder, inplace=True)
        after = (self.folder / "a.jpg").stat().st_size
        self.assertLess(after, before)
        self.assertNotIn(b"Exif", (self.folder / "a.jpg").read_bytes())
        self.assertTrue(summary["inplace"])
        # 이미 정리된 사진을 다시 돌려도 화소는 그대로입니다.
        second = photo_sanitizer.sanitize_folder(conn, self.folder, inplace=True)
        self.assertEqual(second["counts"]["sanitized"], 0)
        self.assertEqual(second["counts"]["skipped"], 3)

    def test_no_recursive_only_top_folder(self):
        conn = self.connect()
        summary = photo_sanitizer.sanitize_folder(conn, self.folder, recursive=False, dry_run=True)
        self.assertEqual(sorted(item["path"] for item in summary["files"]), ["a.jpg", "clean.jpg"])

    def test_no_record_leaves_db_empty(self):
        conn = self.connect()
        summary = photo_sanitizer.sanitize_folder(conn, self.folder, record=False)
        self.assertIsNone(summary["run_id"])
        self.assertEqual(db.counts(conn)["runs"], 0)

    def test_failed_file_marks_summary_not_ok(self):
        conn = self.connect()
        (self.folder / "broken.jpg").write_bytes(b"not a jpeg at all")
        summary = photo_sanitizer.sanitize_folder(conn, self.folder)
        self.assertFalse(summary["ok"])
        self.assertEqual(summary["counts"]["failed"], 1)
        self.assertTrue(summary["errors"])
        self.assertEqual(db.get_run(conn, summary["run_id"])["status"], "failed")

    def test_inplace_with_out_dir_is_rejected(self):
        conn = self.connect()
        with self.assertRaises(ValueError):
            photo_sanitizer.sanitize_folder(
                conn, self.folder, inplace=True, out_dir=self.root / "정리본", record=False
            )

    def test_collect_images_pattern(self):
        found = photo_sanitizer.collect_images(self.folder, patterns=("*.jpg",))
        self.assertEqual(sorted(item.name for item in found), ["a.jpg", "b.JPG", "clean.jpg"])
        top = photo_sanitizer.collect_images(self.folder, recursive=False)
        self.assertEqual(sorted(item.name for item in top), ["a.jpg", "clean.jpg"])


class SanitizeCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-photocli-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.folder = self.root / "현장사진"
        self.folder.mkdir()
        (self.folder / "a.jpg").write_bytes(jpeg_bytes(build_exif()))
        self.db_path = self.root / "loop_runs.db"

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def test_cli_dry_run_json(self):
        result = self.cli(str(self.folder), "--dry-run", "--json", "--db", str(self.db_path))
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["counts"]["scanned"], 1)
        self.assertEqual(payload["counts"]["gps"], 1)
        self.assertFalse((self.root / "현장사진_clean").exists())

    def test_cli_creates_clean_copy(self):
        result = self.cli(str(self.folder), "--db", str(self.db_path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("사진 정리", result.stdout)
        cleaned = (self.root / "현장사진_clean" / "a.jpg").read_bytes()
        self.assertNotIn(b"Exif", cleaned)

    def test_cli_missing_folder_is_usage_error(self):
        result = self.cli(str(self.root / "없는폴더"), "--db", str(self.db_path))
        self.assertEqual(result.returncode, 2)
        self.assertIn("폴더가 없습니다", result.stderr)

    def test_cli_broken_file_exit_one(self):
        (self.folder / "broken.jpg").write_bytes(b"nope")
        result = self.cli(str(self.folder), "--db", str(self.db_path))
        self.assertEqual(result.returncode, 1)
        self.assertIn("실패", result.stdout)


if __name__ == "__main__":
    unittest.main()
