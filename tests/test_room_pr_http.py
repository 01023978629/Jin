"""실제 HTTP 서버와 작업방 화면. 브라우저 검사는 pip install playwright 후
python -m playwright install chromium 으로 준비합니다. 시스템 chromium 도 지원합니다.
"""
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(ROOT / "tests")]
import server
from test_api import ServerProcess, make_copy
from test_room_pr_link import REPO, snapshot

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None


class RoomPrHttpTest(unittest.TestCase):
    def test_phone_cannot_change_links(self):
        with server.PhoneServer(("127.0.0.1", 0), server.PhoneHandler) as httpd:
            with patch.dict(server.PHONE_DOOR, httpd=httpd):
                thread = threading.Thread(target=httpd.serve_forever)
                thread.start()
                try:
                    for action in ("link_pr", "unlink_pr"):
                        url = f"http://127.0.0.1:{httpd.server_port}/api/rooms/test/{action}"
                        req = urllib.request.Request(url, b'{"pr":"42"}',
                                                     {"Content-Type": "application/json"})
                        with self.assertRaises(urllib.error.HTTPError) as error:
                            urllib.request.urlopen(req, timeout=5)
                        with error.exception as response:
                            self.assertEqual(403, response.code)
                            self.assertEqual("local_only", json.load(response)["error"])
                finally:
                    httpd.shutdown()
                    thread.join()


@unittest.skipUnless(sync_playwright, "Playwright 필요")
class RoomPrBrowserTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        exe = shutil.which("chromium") or pw.chromium.executable_path
        if not Path(exe).is_file():
            self.skipTest("Chromium 필요")
        browser = pw.chromium.launch(executable_path=exe)
        self.addCleanup(browser.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = make_copy(Path(tmp.name))
        (base / "sources").mkdir()
        (base / "sources/github.json").write_text(
            json.dumps(snapshot(checks=["SUCCESS"])), encoding="utf-8")
        # 사본에서 외부 수집만 대체하고 /api/sync 처리와 응답은 서버에 맡깁니다.
        (base / "server.py").rename(base / "jin_server.py")
        (base / "server.py").write_text(
            "import jin_server as server\n"
            "server.do_sync = lambda **kw: {'ok': True, 'watchSummary': {'count': 2}}\n"
            "raise SystemExit(server.main())\n", encoding="utf-8")
        self.api = ServerProcess(base, worker=False)
        self.addCleanup(self.api.stop)
        status, doc = self.api.json("/api/rooms", "POST", {"title": "PR 확인"})
        self.assertEqual(200, status, doc)
        self.room = "/api/rooms/" + doc["room"]["id"]
        self.page = browser.new_page()
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(7000)
        self.page.goto(self.api.url("/"))
        self.page.locator('[data-tab="rooms"]:visible').first.click()
        self.page.locator('[data-ract="room-open"]').filter(has_text="PR 확인").click()
        # 방을 여는 강제 새로고침이 끝나기 전에 입력칸을 채우면 뒤따른 렌더가 값을 지울 수 있어 기다립니다.
        self.page.wait_for_timeout(400)

    def toast(self, message):
        expect(self.page.locator(".toast").filter(has_text=message).last).to_be_visible()

    def action(self, name, status):
        with self.page.expect_response(self.api.url(self.room + "/" + name)) as event:
            self.page.locator(f'[data-ract="{name}"]').click()
        response = event.value
        self.assertEqual(status, response.status, response.text())
        return response.json()

    def test_link_and_unlink(self):
        field = self.page.locator("#rm-pr-input")
        badge = self.page.locator(".rm-pr-editor .rm-pr")
        field.fill("  ")
        self.page.locator('[data-ract="link_pr"]').click()
        self.toast("PR 번호나 주소를 입력해 주세요")
        field.fill("#0")
        error = self.action("link_pr", 400)
        self.assertEqual("bad_pr", error["error"])
        self.toast(error["message"])
        expect(badge).to_have_count(0)
        for ref in ("#42", f"https://github.com/{REPO}/pull/42"):
            field.fill(ref)
            doc = self.action("link_pr", 200)
            link, = doc["room"]["linkedPrs"]
            self.assertEqual((REPO, "42", True, "pass"),
                             (link["repo"], link["number"], link["manual"], link["ciState"]))
            self.toast("PR을 연결했어요")
            expect(badge).to_have_text("#42 통과")
            expect(field).to_have_value("")
        url = f"https://github.com/{REPO}/pull/42"
        self.page.context.route("https://github.com/**", lambda route: route.fulfill(body="PR"))
        for selector in (".rm-pr-editor", ".rm-list"):
            link = self.page.locator(selector + " a.rm-pr")
            expect(link).to_have_attribute("href", url)
            expect(link).to_have_attribute("target", "_blank")
            expect(link).to_have_attribute("rel", "noopener noreferrer")
            with self.page.expect_popup() as popup:
                link.click()
            expect(popup.value).to_have_url(url)
            self.assertTrue(popup.value.evaluate("window.opener === null"))
            popup.value.close()
        self.assertEqual([], self.action("unlink_pr", 200)["room"]["linkedPrs"])
        self.toast("PR 연결을 해제했어요")
        expect(badge).to_have_count(0)
        status, doc = self.api.json(self.room + "/unlink_pr", "POST", {"pr": "#42"})
        self.assertEqual((404, "not_linked"), (status, doc["error"]))

    def test_watch_summary(self):
        with self.page.expect_response(self.api.url("/api/sync")) as event:
            self.page.locator("#sync-btn").click()
        self.assertEqual(2, event.value.json()["watchSummary"]["count"])
        self.toast("연결 PR 변화 2건")
