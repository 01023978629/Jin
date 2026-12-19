"""가짜 저장소와 요청으로 PC 전용 지도 확인."""
from email.message import Message
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import server
from scripts import atlas_map

ROOT = Path(__file__).resolve().parents[1]


class AtlasTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.model = self.root / ".atlas/model.json"
        self.model.parent.mkdir()
        self.folder = self.root / "data/atlas"
        self.folder.mkdir(parents=True)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()

    @unittest.skipUnless(shutil.which("node"), "Node.js 필요")
    def test_private_build_and_clean_tree(self):
        self.git("init", "-q")
        shutil.copytree(ROOT / "vendor/atlas", self.root / "vendor/atlas")
        shutil.copyfile(ROOT / ".gitignore", self.root / ".gitignore")
        (self.root / "hello.py").write_text("print('hidden-body')", encoding="utf-8")
        self.model.write_text(json.dumps(dict(name="Demo", repo="bad", publish=True,
            turns=True, editorUrl="file://{path}", root=dict(id="demo", name="Demo",
            children=[dict(id="hello", name="Hello", paths=["*.py"])]))), encoding="utf-8")
        self.git("add", ".")
        self.git("-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "first")
        info = atlas_map.rebuild(self.root)
        self.assertTrue(info["ready"], info)
        self.assertTrue(info["unplacedKnown"])
        self.assertEqual(info, atlas_map.status(self.root))
        self.assertEqual(info["head"], self.git("rev-parse", "HEAD"))
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertFalse((self.root / ".git/atlas/enabled").exists())
        self.assertEqual({p.name for p in self.folder.iterdir()},
                         {"status.json", "atlas.html", "build.lock"})
        page = (self.folder / "atlas.html").read_text(encoding="utf-8")
        for value in ('"editorUrl":""', '"turns":[]', 'hello.py', 'first'):
            self.assertIn(value, page)
        for value in (self.root.name, "hidden-body", '"repoPath":'):
            self.assertNotIn(value, page)
        self.model.write_text("{")
        failure = atlas_map.rebuild(self.root)
        self.assertTrue(failure["ready"])
        self.assertIn("모델", failure["reason"])
        self.assertEqual(atlas_map.status(self.root), failure)

    @unittest.skipUnless(shutil.which("node"), "Node.js 필요")
    def test_first_build_and_new_file_groups(self):
        self.folder.rmdir()
        self.git("init", "-q")
        shutil.copyfile(ROOT / ".gitignore", self.root / ".gitignore")
        shutil.copytree(ROOT / "vendor/atlas", self.root / "vendor/atlas")
        shutil.copyfile(ROOT / ".atlas/model.json", self.model)
        expected = {"scripts/atlas_map.py": "atlas", "tests/test_atlas_map.py": "test-other",
                    "scripts/doc_convert.py": "rooms", "tests/test_doc_convert.py": "test-room",
                    "scripts/new.py": "tools", "tests/test_new.py": "test-other",
                    "scripts/keeper.py": "keeper", "tests/test_rooms.py": "test-room"}
        for name in [*expected, "outside.py"]:
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.touch()
        self.git("add", ".")
        self.git("-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "first")
        info = atlas_map.rebuild(self.root)
        self.assertTrue(info["ready"], info)
        self.assertEqual(info["unplaced"], 1)
        self.assertEqual(json.loads(self.request("/api/atlas/status")[1])["unplaced"], 1)
        page = (self.folder / "atlas.html").read_text(encoding="utf-8")
        data, _ = json.JSONDecoder().raw_decode(page.split("<script>const DATA=", 1)[1])
        self.assertEqual({n["path"]: n["parent"] for n in data["nodes"]
                          if n["kind"] == "file"}, expected)
        self.model.write_text("{")
        self.assertEqual(atlas_map.rebuild(self.root)["unplaced"], 1)

    @patch.object(shutil, "which", return_value="node")
    @patch.object(atlas_map.error_log, "record_swallowed_error")
    def test_process_failure_details(self, log, which):
        self.model.write_text('{"root":{}}')
        stderr = b"ignored\nfatal: D:\\Private Folder\\demo\n/home/private/file\nEACCES token=FakeToken"
        for stage in ("Git", "Node.js"):
            failure = subprocess.CalledProcessError(7, ["tool"], stderr=stderr)
            with patch.object(subprocess, "check_output", return_value="head",
                              side_effect=failure if stage == "Git" else None), \
                    patch.object(subprocess, "run", side_effect=failure) as run:
                info = atlas_map.rebuild(self.root)
            self.assertEqual(run.call_count, int(stage == "Node.js"))
            self.assertEqual(info, atlas_map.status(self.root))
            self.assertIn(stage, info["reason"])
            self.assertIn("7", info["reason"])
            self.assertNotIn("fatal", info["reason"])
            message = log.call_args.args[1]
            self.assertIn("EACCES", message)
            for value in ("ignored", "private", "folder", "demo", "fatal", "faketoken"):
                self.assertNotIn(value, message.lower())

    def test_git_config_value_not_in_recent_errors(self):
        self.git("init", "-q")
        env = dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.bare",
                   GIT_CONFIG_VALUE_0="DemoSecret123")
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.root,
                                    env=env, stderr=subprocess.PIPE)
        self.assertIn(b"DemoSecret123", caught.exception.stderr)
        reason, _ = atlas_map._failure("Git HEAD 확인", caught.exception)
        recent = atlas_map.error_log.swallowed_errors_summary()["recent"][0]
        self.assertIn(reason, recent["message"])
        self.assertNotIn("DemoSecret123", str(recent))

    @patch.object(shutil, "which", return_value="node")
    def test_status_replace_failure_rolls_back(self, which):
        self.model.write_text('{"root":{}}')
        page = self.folder / "atlas.html"
        record = self.folder / "status.json"
        original = Path.replace

        def replace(path, target):
            if target == record:
                raise PermissionError
            return original(path, target)

        def build(cmd, **kwargs):
            Path(cmd[-1]).write_bytes(b"new")
            return Mock(stdout=b"3 unplaced")

        for existing in (False, True):
            if existing:
                page.write_bytes(b"old")
                record.write_text('{"head":"old","unplaced":2}')
            before = atlas_map.status(self.root)
            with self.subTest(existing=existing), patch.object(Path, "replace", replace), \
                    patch.object(atlas_map.time, "sleep") as sleep, \
                    patch.object(subprocess, "check_output", return_value="new"), \
                    patch.object(subprocess, "run", side_effect=build):
                info = atlas_map.rebuild(self.root)
                sleep.assert_called_once()
                self.assertIn("상태 파일 교체", info["reason"])
                self.assertEqual(info, dict(before, reason=info["reason"]))
                self.assertEqual(atlas_map.status(self.root), before)
                self.assertEqual(self.request("/atlas/")[0], 200 if existing else 404)
                if existing:
                    self.assertEqual(page.read_bytes(), b"old")

    @patch.object(shutil, "which", return_value="node")
    def test_refresh_after_lock(self, which):
        self.model.write_text('{"root":{}}')
        lock = atlas_map.file_lock

        def acquire(path):
            (self.folder / "atlas.html").write_bytes(b"new")
            (self.folder / "status.json").write_text('{"head":"new","unplaced":3}')
            return lock(path)

        with patch.object(atlas_map, "file_lock", acquire), patch.object(atlas_map.time, "sleep"), \
                patch.object(subprocess, "check_output", side_effect=PermissionError) as git:
            info = atlas_map.rebuild(self.root)
        self.assertEqual(git.call_count, 2)
        self.assertEqual(info, atlas_map.status(self.root))
        self.assertTrue(info["ready"] and info["unplacedKnown"])
        self.assertEqual((info["head"], info["unplaced"]), ("new", 3))

    def test_legacy_unknown_count_survives_failure(self):
        (self.folder / "atlas.html").write_bytes(b"old")
        (self.folder / "status.json").write_text('{"head":"old"}')
        self.assertFalse(atlas_map.status(self.root)["unplacedKnown"])
        info = atlas_map.rebuild(self.root)
        self.assertTrue(info["ready"])
        self.assertIn("모델", info["reason"])
        self.assertEqual(info["unplaced"], 0)
        self.assertFalse(info["unplacedKnown"])
        self.assertFalse(json.loads(self.request("/api/atlas/status")[1])["unplacedKnown"])

    @patch.object(shutil, "which", return_value="node")
    @patch.object(atlas_map.error_log, "record_swallowed_error")
    def test_replace_retries_once(self, log, which):
        self.model.write_text('{"root":{}}')
        original = Path.replace
        attempts = []

        def replace(path, target):
            if path.name == "atlas.html":
                attempts.append(target)
                if len(attempts) != 2:
                    raise PermissionError("private")
            return original(path, target)

        def build(cmd, **kwargs):
            Path(cmd[-1]).write_bytes(b"page")
            return Mock(stdout=b"1 placed, 0 unplaced, 0 edges")

        with patch.object(Path, "replace", replace), patch.object(atlas_map.time, "sleep"), \
                patch.object(subprocess, "check_output", return_value="head"), \
                patch.object(subprocess, "run", side_effect=build) as run:
            self.assertEqual(atlas_map.rebuild(self.root)["reason"], "")
            self.assertEqual(len(attempts), 2)
            info = atlas_map.rebuild(self.root)
        self.assertEqual(len(attempts), 4)
        self.assertEqual(run.call_count, 2)
        self.assertTrue(info["ready"])
        self.assertIn("파일 교체", info["reason"])
        self.assertEqual(info, atlas_map.status(self.root))
        self.assertEqual(log.call_count, 3)
        self.assertNotIn("private", str(log.call_args_list))

    def test_missing_inputs(self):
        self.assertIn("모델", atlas_map.rebuild(self.root)["reason"])
        self.model.write_text("{}")
        with patch.object(shutil, "which", return_value=None):
            self.assertIn("Node.js", atlas_map.rebuild(self.root)["reason"])

    def test_concurrent_build(self):
        with atlas_map.file_lock(self.folder / "build.lock") as acquired:
            self.assertTrue(acquired)
            self.assertIn("이미", atlas_map.rebuild(self.root)["reason"])

    def request(self, path, peer="127.0.0.1", phone=False, host="127.0.0.1"):
        h = server.Handler.__new__(server.Handler)
        h.path = path
        h.server = Mock(server_address=("0.0.0.0", 8783))
        h.headers = Message()
        h.headers["Host"] = host + ":8783"
        h.client_address = (peer, 1234)
        h.phone_door = phone
        h._send = Mock()
        h._read_body = Mock()
        with patch.object(server, "ROOT", self.root), patch.dict(server.PHONE_DOOR, httpd=h.server):
            h._route("POST" if path.endswith("rebuild") else "GET")
        return h._send.call_args.args[:2]

    def test_only_pc(self):
        (self.folder / "atlas.html").write_bytes(b"private")
        self.assertEqual(self.request("/atlas/"), (200, b"private"))
        for path in ("/atlas/", "/api/atlas/status", "/api/atlas/rebuild"):
            self.assertEqual(self.request(path, phone=True, host="localhost")[0], 403)
            self.assertEqual(self.request(path, peer="192.0.2.1")[0], 403)
            self.assertEqual(self.request(path, host="example.invalid")[0], 403)
        for path in ("/data/atlas/atlas.html", "/DATA/Atlas./status.json", "/.atlas/model.json"):
            self.assertIn(self.request(path)[0], (403, 404))

    def test_pc_api(self):
        self.assertEqual(self.request("/atlas/")[0], 404)
        self.assertFalse(json.loads(self.request("/api/atlas/status")[1])["ready"])
        self.assertIn("모델", json.loads(self.request("/api/atlas/rebuild")[1])["reason"])
