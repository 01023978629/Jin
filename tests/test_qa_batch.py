"""화면 일괄 검사(qa_batch) 테스트 — 순수 함수 + (가능하면) 실제 브라우저."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCRIPT = ROOT / "scripts" / "qa_batch.py"
SPEC = importlib.util.spec_from_file_location("qa_batch", SCRIPT)
qa = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(qa)

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>QA 테스트</title></head>
<body>
  <div style="width:600px;height:24px;background:#ddd">넓은 상자</div>
  <a href="/missing">깨진 링크</a>
  <a href="#top">앵커</a>
  <script>console.error("테스트 콘솔 오류")</script>
</body></html>
"""

BROWSER: bool | None = None


def browser_available() -> bool:
    global BROWSER
    if BROWSER is None:
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                browser.close()
            BROWSER = True
        except Exception:  # noqa: BLE001 - 미설치 환경
            BROWSER = False
    return BROWSER


class PureFunctionTests(unittest.TestCase):
    def test_overflow_px(self):
        self.assertEqual(qa.overflow_px(320, 320), 0)
        self.assertEqual(qa.overflow_px(321, 320), 0)  # 1px 허용
        self.assertEqual(qa.overflow_px(330, 320), 9)
        self.assertEqual(qa.overflow_px(None, 320), 0)

    def test_normalize_link(self):
        self.assertEqual(
            qa.normalize_link("https://example.com/a/", "b.html"),
            "https://example.com/a/b.html",
        )
        self.assertEqual(
            qa.normalize_link("https://example.com/", "/x#frag"),
            "https://example.com/x",
        )
        for href in ("#top", "mailto:a@example.com", "tel:010", "javascript:void(0)", "data:text/plain,x"):
            with self.subTest(href=href):
                self.assertIsNone(qa.normalize_link("https://example.com/", href))

    def test_console_noise(self):
        self.assertTrue(qa.is_console_noise("favicon.ico 404"))
        self.assertFalse(qa.is_console_noise("Uncaught TypeError: x is undefined"))

    def test_summarize(self):
        results = [
            {"viewports": {"mobile": {}, "desktop": {}}, "issues": [{"code": "overflow"}, {"code": "overflow"}]},
            {"viewports": {"mobile": {}}, "issues": [{"code": "console_error"}]},
        ]
        summary = qa.summarize(results)
        self.assertEqual(summary["urls"], 2)
        self.assertEqual(summary["pages"], 3)
        self.assertEqual(summary["issues"], 3)
        self.assertEqual(summary["by_code"], {"overflow": 2, "console_error": 1})
        self.assertFalse(summary["ok"])

    def test_load_urls(self):
        path = Path(tempfile.mkdtemp(prefix="woocheol-urls-")) / "urls.txt"
        path.write_text("# 주석\nhttps://example.com\n\nhttps://example.com/a\n", encoding="utf-8")
        urls = qa.load_urls(["https://example.com"], str(path))
        self.assertEqual(urls, ["https://example.com", "https://example.com/a"])
        with self.assertRaises(ValueError):
            qa.load_urls(["ftp://example.com"], None)
        with self.assertRaises(ValueError):
            qa.load_urls([], None)
        with self.assertRaises(ValueError):
            qa.load_urls([], str(path.parent / "nope.txt"))


class CliTests(unittest.TestCase):
    def test_help_and_dry_run(self):
        help_done = subprocess.run(
            [sys.executable, str(SCRIPT), "--help"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(help_done.returncode, 0)
        self.assertIn("--urls-file", help_done.stdout)

        dry = subprocess.run(
            [sys.executable, str(SCRIPT), "--url", "https://example.com", "--dry-run"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("검사할 주소 1개", dry.stdout)

    def test_bad_url_is_usage_error(self):
        done = subprocess.run(
            [sys.executable, str(SCRIPT), "--url", "example.com", "--dry-run"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(done.returncode, 2)


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not browser_available():
            raise unittest.SkipTest("Playwright chromium 이 설치되어 있지 않습니다")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if self.path == "/":
                    body = PAGE.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    body = b"not found"
                    self.send_response(404)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            def log_message(self, *args):
                pass

        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}/"
        cls.tmp = tempfile.TemporaryDirectory(prefix="woocheol-qa-")
        cls.shots = Path(cls.tmp.name) / "shots"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def test_checks_overflow_console_and_links(self):
        results = qa.qa_urls(
            [self.url],
            viewports={"mobile": (320, 800), "desktop": (1280, 900)},
            check_links=True,
            max_links=5,
            shot_dir=self.shots,
            timeout_ms=15000,
        )
        self.assertEqual(len(results), 1)
        item = results[0]
        codes = {issue["code"] for issue in item["issues"]}
        self.assertIn("overflow", codes)
        self.assertIn("console_error", codes)
        self.assertIn("broken_link", codes)
        self.assertTrue(item["viewports"]["mobile"]["screenshot"])
        self.assertTrue(Path(item["viewports"]["mobile"]["screenshot"]).is_file())
        self.assertEqual(item["viewports"]["desktop"]["overflow_px"], 0)
        summary = qa.summarize(results)
        self.assertFalse(summary["ok"])

    def test_cli_writes_report_and_db(self):
        db_path = Path(self.tmp.name) / "loop_runs.db"
        report_path = Path(self.tmp.name) / "qa.json"
        done = subprocess.run(
            [
                sys.executable, str(SCRIPT),
                "--url", self.url,
                "--viewport", "mobile",
                "--db", str(db_path),
                "--shot-dir", str(self.shots),
                "--json-out", str(report_path),
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
        self.assertEqual(done.returncode, 1, done.stderr)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertFalse(report["ok"])
        self.assertTrue(report["issues"])

        from woocheol import db

        conn = db.connect(db_path)
        try:
            run = db.recent_runs(conn, limit=1)[0]
            self.assertEqual(run["kind"], "qa")
            self.assertEqual(run["status"], "failed")
            self.assertTrue(db.run_findings(conn, run["id"]))
            self.assertTrue(db.list_alerts(conn, status=None))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
