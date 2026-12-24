import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import doctor
import manmul_board
import manmul_paths as paths
import server


class ManmulPathsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.local = self.data / paths.LOCAL
        self.bot = self.data / "bot"
        (self.bot / "data").mkdir(parents=True)
        self.company = self.data / "회사"
        self.company.mkdir()
        env = patch.dict(os.environ, JIN_MANMUL_DIR="", JIN_PROMO_JOURNAL="",
                         JIN_KAKAOBOT_DIR=str(self.bot), LOCALAPPDATA=str(self.data),
                         JIN_COMPANY_CONFIG="")
        env.start()
        self.addCleanup(env.stop)

    def test_priority(self):
        with patch.object(paths, "desktop", return_value=self.data):
            self.assertEqual(paths.folder(self.data), self.data / "만물")
        config = self.bot / "config.json"
        config.write_text(json.dumps({"manmulFolder": str(self.company)}), "utf-8-sig")
        self.assertEqual(paths.folder(self.data), self.company)
        self.local.write_text(json.dumps({"manmulFolder": str(self.data)}), "utf-8")
        self.assertEqual(paths.folder(self.data), self.data)
        os.environ["JIN_MANMUL_DIR"] = str(self.bot)
        self.assertEqual(paths.folder(self.data), self.bot)

    def test_company_folder(self):
        folder = self.company / "만물"
        folder.mkdir()
        config = self.data / "Jin" / "company.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"jin": str(self.data), "root": str(folder),
                                     "previous": str(self.data), "drive": str(self.data / "drive")}),
                          "utf-8-sig")
        (self.bot / "config.json").write_text(json.dumps({"manmulFolder": str(self.bot)}), "utf-8")
        with patch.object(doctor, "DATA", self.data):
            self.assertIn(str(folder), doctor.check_manmul(True)["detail"])
            self.assertNotIn(str(folder), doctor.check_manmul(False)["detail"])
        self.assertFalse(self.local.exists())
        os.environ["JIN_COMPANY_CONFIG"] = str(config)
        self.local.write_text(json.dumps({"manmulFolder": str(self.company)}), "utf-8")
        self.assertEqual(paths.folder(self.data), self.company)
        journal = self.company / "사례 작성" / "홍보_게시기록.md"
        journal.parent.mkdir()
        journal.write_text("| 날짜 | 현장·공정 | 채널 | 링크 | 비고 |", "utf-8")
        board = manmul_board.snapshot(self.data, {}, health={})
        self.assertIn("value", board["sources"]["promo"])

    def test_board(self):
        os.environ["JIN_MANMUL_DIR"] = str(self.company)
        journal = self.company / "사례 작성" / "홍보_게시기록.md"
        journal.parent.mkdir()
        journal.write_text("| 날짜 | 현장·공정 | 채널 | 링크 | 비고 |", "utf-8")
        def promo():
            return manmul_board.snapshot(self.data, {}, bot=self.bot, health={})["sources"]["promo"]
        self.assertIn("value", promo())
        os.environ["JIN_PROMO_JOURNAL"] = str(self.data / "missing")
        self.assertIn("error", promo())

    def test_missing(self):
        os.environ["JIN_MANMUL_DIR"] = str(self.company / "missing")
        self.assertEqual(paths.diagnosis(self.data), (False, "없음"))
        self.assertIn("폴더 없음 · _현장.json 없음", paths.diagnosis(self.data, True)[1])

    def request(self, route, value=None, phone=False, origin=None):
        handler = server.PhoneHandler if phone else server.Handler
        with server.ThreadingHTTPServer(("127.0.0.1", int(os.getenv("JIN_TEST_MANMUL_PORT", 0))), handler) as httpd, \
                patch.dict(server.PHONE_DOOR, httpd=httpd), patch.object(server, "DATA", self.data):
            thread = threading.Thread(target=httpd.handle_request, daemon=True)
            thread.start()
            conn = http.client.HTTPConnection(*httpd.server_address, timeout=5)
            headers = {"Connection": "close", "Content-Type": "application/json"}
            if origin:
                headers["Origin"] = origin
            body = json.dumps({"manmulFolder": str(value)}) if value is not None else None
            conn.request("POST" if body else "GET", route, body, headers)
            response = conn.getresponse()
            doc = json.loads(response.read())
            conn.close()
            thread.join(2)
            return response.status, doc

    def test_save_and_guard(self):
        route = "/api/manmul-folder"
        self.assertEqual(self.request(route, self.company, phone=True)[0], 403)
        self.assertEqual(self.request(route, self.company, origin="https://example.org")[0], 403)
        self.assertEqual(self.request(route, self.data / "missing")[0], 400)
        self.assertFalse(self.local.exists())
        self.local.write_text('{"other": 1}', "utf-8")
        self.assertEqual(self.request(route, self.local)[0], 400)
        self.assertEqual(self.request(route, self.company)[0], 200)
        self.assertEqual(paths.read_settings(self.local), {"other": 1, "manmulFolder": str(self.company)})

    def test_doctor_phone_after_pc(self):
        os.environ["JIN_MANMUL_DIR"] = str(self.company)
        (self.company / "_현장.json").touch()
        cached = {"ok": True, "checks": [doctor.check_manmul()]}
        with patch.object(server, "run_doctor", return_value=cached):
            pc = self.request("/api/doctor")[1]["checks"][0]
            self.assertIn(str(self.company), pc["detail"])
            self.assertIn("_현장.json 있음", pc["detail"])
            phone = self.request("/api/doctor", phone=True)[1]["checks"][0]
            self.assertEqual(phone["detail"], "설정됨")
            self.assertEqual(cached["checks"][0]["detail"], "설정됨")
        self.assertIsNone(self.request("/api/health", phone=True)[1].get("manmulFolder"))

    def test_static_denied(self):
        for name in ("paths.local.json", "paths.local.json.tmp", "PATHS.LOCAL.JSON."):
            self.assertEqual(server.static_blocked(("data", name))[0], 404)

    def test_normalize_quotes_and_whitespace(self):
        self.assertEqual(paths.normalize(f'  "{self.company}"  '), str(self.company))
        self.assertEqual(paths.normalize(f"  '{self.company}'  "), str(self.company))
        self.assertEqual(paths.normalize(f' " {self.company} " '), str(self.company))
        self.assertEqual(paths.normalize('"/only/left'), '"/only/left')
        for empty in ("", "   ", '""', "''", '  "  "  ', "\x00/bad", None, 123):
            self.assertEqual(paths.normalize(empty), "")

    def test_quotes_and_empty_fallback(self):
        config = self.bot / "config.json"
        config.write_text(json.dumps({"manmulFolder": f'"{self.company}"'}), "utf-8")
        self.local.write_text(json.dumps({"manmulFolder": ' "  " '}), "utf-8")
        os.environ["JIN_MANMUL_DIR"] = " '' "
        self.assertEqual(paths.folder(self.data), self.company)

        os.environ["JIN_MANMUL_DIR"] = f"  '{self.bot}'  "
        self.assertEqual(paths.folder(self.data), self.bot)

        os.environ["JIN_MANMUL_DIR"] = ""
        self.local.write_text(json.dumps({"manmulFolder": None}), "utf-8")
        config.write_text(json.dumps({"manmulFolder": '""'}), "utf-8")
        with patch.object(paths, "desktop", return_value=self.data):
            self.assertEqual(paths.folder(self.data), self.data / "만물")
