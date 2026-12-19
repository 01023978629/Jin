"""반복 예약의 LIVE 빌드와 실제 백엔드 화면."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from test_routines import routines, item
from test_api import ROOT, ServerProcess, make_copy
import build_live_state as live

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None


NOW = datetime(2026, 12, 9, 12, tzinfo=routines.KST)
SECRETS = ("SECRET-TEXT", "SECRET-CWD", "SECRET-BODY")


def seed(data, anchor, corrupt=False):
    prompts = data / "routine-prompts"
    prompts.mkdir()
    (prompts / "x.md").write_text(SECRETS[2], encoding="utf-8")
    routines.atomic_json(data / "routines.local.json", [
        item("evening", title="저녁 게시", time="18:30", team="pickle1", promptFile="x.md",
             text=SECRETS[0], cwd="C:/work/" + SECRETS[1]),
        item("week", rule={"weekdays": ["mon", "wed", "fri"]}, enabled=False),
        item("month", rule={"monthlyNth": {"weekday": "fri", "nth": 1}}),
        item("bad", promptFile="folder/x.md"),
    ])
    runs = {}
    for offset, status in ((-1, "done"), (-2, "failed"), (-3, "missed")):
        day = (anchor + timedelta(days=offset)).isoformat()
        runs[day] = {"evening": dict(item("evening", team="pickle1", title="저녁 게시", time="18:30"),
                                    date=day, status=status, statusLabel=routines.LABELS[status],
                                    reason="예시 결과", manual=False, at=day + "T18:30:00+09:00",
                                    text=SECRETS[0], cwd="C:/work/" + SECRETS[1])}
    if corrupt:
        runs[anchor.isoformat()] = {"week": {"status": []}}
    routines.atomic_json(data / "routine-state.local.json",
                         dict(schema=routines.STATE_SCHEMA, runs=runs, manual={}))


class RoutineLiveBuildTest(unittest.TestCase):
    def test_local_and_public(self):
        anchor = date(2026, 12, 6)  # 일요일에서 다음 주로 이어집니다.
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            seed(data, anchor, corrupt=True)
            with patch.object(routines, "read_snapshot", side_effect=AssertionError("공개 빌드에서 읽음")):
                self.assertNotIn("routines", live.build(folder, anchor.isoformat(), NOW, data_dir=data))
            for mode in ("--public", "--local"):
                out = data / "live.json"
                subprocess.run(
                    [sys.executable, str(ROOT / "scripts/build_live_state.py"), mode, "--out", str(out),
                     "--sources", folder, "--anchor", anchor.isoformat(), "--now", NOW.isoformat()],
                    check=True, capture_output=True, cwd=folder,
                )
                raw = out.read_text(encoding="utf-8")
                doc = json.loads(raw)
                if mode == "--public":
                    self.assertNotIn('"routines"', raw)
                    continue
                self.assertEqual(doc, live.build(folder, anchor.isoformat(), NOW, public=False, data_dir=data))
                self.assertFalse(live.privacy_issues(raw, []))
                for secret in SECRETS:
                    self.assertNotIn(secret, raw)
                view = doc["routines"]
                self.assertEqual({i["id"] for i in view["items"]}, {"evening", "week", "month"})
                evening = next(i for i in view["items"] if i["id"] == "evening")
                self.assertEqual(evening["promptFile"], "x.md")
                self.assertTrue(evening["hasText"] and evening["hasCwd"])
                days = {day["date"]: {i["id"]: i for i in day["items"]} for day in view["days"]}
                self.assertEqual(list(days), sorted(set(doc["loops"]) | {
                    (anchor + n * routines.DAY).isoformat() for n in range(7)
                }))
                self.assertEqual([d for d, rows in days.items() if "month" in rows], ["2026-12-04"])
                self.assertEqual([d for d, rows in days.items() if "week" in rows],
                                 ["2026-11-30", "2026-12-02", "2026-12-04",
                                  "2026-12-07", "2026-12-09", "2026-12-11"])
                self.assertFalse(days["2026-12-11"]["week"]["enabled"])
                self.assertEqual([days[d]["evening"]["status"] for d in
                                  ("2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06",
                                   "2026-12-08", "2026-12-09", "2026-12-10")],
                                 ["missed", "failed", "done", "", "", "pending", "pending"])
                self.assertEqual([r["status"] for r in view["recent"]], ["done", "failed", "missed"])

    def test_missing_and_broken_files(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            for corrupt in (False, True):
                if corrupt:
                    for name in ("routines.local.json", "routine-state.local.json"):
                        (data / name).write_text("{", encoding="utf-8")
                doc = live.build(folder, NOW.date().isoformat(), NOW, public=False, data_dir=data)
                self.assertEqual(doc["routines"]["items"], [])
                self.assertEqual(doc["routines"]["recent"], [])
                self.assertTrue(set(doc["loops"]) <= {d["date"] for d in doc["routines"]["days"]})
                self.assertTrue(all(not day["items"] for day in doc["routines"]["days"]))


@unittest.skipUnless(sync_playwright, "Playwright 필요")
class RoutineBrowserTest(unittest.TestCase):
    def setUp(self):
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        exe = shutil.which("chromium") or pw.chromium.executable_path
        if not Path(exe).is_file():
            self.skipTest("Chromium 필요")
        self.browser = pw.chromium.launch(executable_path=exe)
        self.addCleanup(self.browser.close)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = make_copy(Path(folder.name))
        self.data = self.base / "data"
        seed(self.data, NOW.date())
        snapshot = live.build(folder.name, NOW.date().isoformat(), NOW)
        routines.atomic_json(self.data / "live-state.local.json", snapshot)
        # 수요일을 기준으로 어제와 내일을 재현합니다.
        (self.base / "server.py").rename(self.base / "jin_server.py")
        (self.base / "server.py").write_text(
            "from datetime import datetime\nimport jin_server as server\n"
            f"server.ROUTINES.now = lambda: datetime.fromisoformat({NOW.isoformat()!r})\n"
            "raise SystemExit(server.main())\n", encoding="utf-8")
        with patch.dict(os.environ, JIN_ROUTINES_OFF="1"):
            self.api = ServerProcess(self.base, worker=True)
        self.addCleanup(self.api.stop)

    def open(self, url, **options):
        page = self.browser.new_page(**options)
        self.addCleanup(page.close)
        page.set_default_timeout(7000)
        page.goto(url)
        return page

    def settings(self, page):
        page.locator('[data-tab="settings"]:visible').first.click()
        card = page.locator(".routine-card")
        expect(card.get_by_role("heading", name="반복 예약", exact=True)).to_be_visible()
        return card

    def assert_private(self, page):
        for secret in SECRETS:
            for content in (page.content(), page.locator("body").inner_text(),
                            page.evaluate("JSON.stringify(localStorage)")):
                self.assertNotIn(secret, content)

    def test_pc_and_phone(self):
        page = self.open(self.api.url("/"))
        row = page.locator('#step-4 [data-routine-id="evening"]')
        for text in ("저녁 게시", "피클1", "18:30", "예약"):
            expect(row).to_contain_text(text)
        page.get_by_role("tab", name="어제", exact=False).click()
        expect(row).to_have_attribute("data-routine-status", "done")
        expect(row).to_contain_text("완료 · 예시 결과")
        page.get_by_role("tab", name="내일", exact=False).click()
        expect(row).to_contain_text("예약")
        self.assert_private(page)

        card = self.settings(page)
        evening = card.locator(".routine-row").filter(has_text="저녁 게시")
        toggle = evening.get_by_role("switch")
        run = evening.get_by_role("button", name="지금 실행")
        expect(evening).to_contain_text("매일 · 18:30 · 피클1 · x.md")
        expect(card).to_contain_text("매주 월·수·금")
        expect(card).to_contain_text("매달 첫째 금요일")
        display = card.locator(".routine-row").filter(has_text="매달 첫째 금요일")
        expect(display.locator(".routine-result")).to_have_text("표시만")
        expect(display.get_by_role("button", name="지금 실행")).to_be_disabled()
        expect(toggle).to_have_attribute("aria-checked", "true")
        route = self.api.url("/api/routines/evening/")
        with page.expect_response(route + "toggle") as event:
            toggle.click()
        self.assertEqual((event.value.request.method, event.value.status), ("POST", 200))
        expect(toggle).to_have_attribute("aria-checked", "false")
        self.assertIs(json.loads((self.data / "routines.local.json").read_text())["items"][0]["enabled"], False)
        with page.expect_response(route + "run-now") as event:
            run.click()
        self.assertEqual((event.value.request.method, event.value.status), ("POST", 200))
        expect(page.locator(".toast").get_by_text("지금 실행했어요 · 넘김")).to_be_visible()
        expect(evening.locator(".routine-result")).to_have_text("12/9 12:00 · 넘김")
        with page.expect_response(route + "run-now") as event:
            run.click()
        self.assertEqual(event.value.status, 409)
        expect(page.locator(".toast").get_by_text("앞 실행이 아직 돌고 있습니다")).to_be_visible()
        self.assert_private(page)

        schedule = page.locator("#sch-time-4")
        schedule.fill("19:00")
        schedule.press("Tab")
        page.locator('[data-tab="loop"]:visible').first.click()
        expect(page.locator('#step-3 [data-routine-id="evening"]')).to_have_text(
            "저녁 게시피클1 · 18:30꺼짐")
        expect(row).to_have_count(0)

        status, doc = self.api.json("/api/phone-view", "POST", {"on": True})
        self.assertEqual(status, 200, doc)
        phone = self.open("http://127.0.0.1:%d/" % doc["port"],
                          viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        expect(phone.locator("body")).to_have_attribute("data-view", "1")
        card = self.settings(phone)
        expect(card).to_contain_text("휴대폰 보기에서는 바꿀 수 없어요 — PC의 Jin 화면에서 해 주세요")
        expect(card.locator(".routine-controls button")).to_have_count(6)
        for button in card.locator(".routine-controls button").all():
            expect(button).to_be_disabled()
            expect(button).to_have_attribute("aria-disabled", "true")
        self.assert_private(phone)

    def test_static_local_and_public(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_default_timeout(7000)
        index = (self.base / "index.html").read_text(encoding="utf-8")
        page.route(self.api.url("/"), lambda route: route.fulfill(body=index, content_type="text/html"))
        url = self.api.url("/data/live-state.json*")
        folder = str(self.base / "sources")
        local = live.build(folder, NOW.date().isoformat(), NOW, public=False, data_dir=self.data)
        page.route(url, lambda route: route.fulfill(json=local))
        page.goto(self.api.url("/"))
        card = self.settings(page)
        expect(card).to_contain_text("PC 서버에 연결되면 켜기/끄기 · 지금 실행을 할 수 있어요")
        expect(card.get_by_role("switch").first).to_be_disabled()
        expect(card.get_by_role("button", name="지금 실행").first).to_be_disabled()
        self.assert_private(page)
        page.unroute(url)
        page.route(url, lambda route: route.fulfill(json=live.build(folder, NOW.date().isoformat(), NOW)))
        page.reload()
        expect(page.locator(".routine-card")).to_contain_text("반복 예약이 없습니다")
        expect(page.locator(".routine-card .routine-row")).to_have_count(0)
