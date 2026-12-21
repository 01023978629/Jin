#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin 로컬 백엔드 API 통합 테스트 (저장소 안에서 재현 가능한 판).

README 의 'API 통합' 검사를 저장소 밖 스크립트 대신 여기서 돌립니다.
저장소를 임시 폴더로 복사한 뒤 그 안의 server.py 를 실제로 띄우고 HTTP 로만 확인합니다.
진짜 data/ 파일 · 홈 폴더의 계정 기록 · 네트워크는 건드리지 않습니다
(동기화 /api/sync 는 외부 명령을 부르므로 여기서 돌리지 않습니다).
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPY_TOP = ["index.html", "app.js", "styles.css", "server.py", "scripts", "tests"]
COPY_DATA = ["boot.js", "live-state.json", "mock-state.js"]
BACKUP_MARK = "BACKUP-SECRET-"


def stub_default_folder(path, folder):
    """서버 사본의 rooms_drive.py 에서 DEFAULT_FOLDER 한 줄을 folder 로 바꿉니다.

    윈도우 경로의 역슬래시를 re.sub 의 치환 문자열이 먹지 않도록 함수로 바꿔 넣습니다
    (그대로 넣으면 역슬래시가 이스케이프로 읽혀 사본 모듈이 문법 오류로 죽습니다).
    """
    text, n = re.subn(r"(?m)^DEFAULT_FOLDER = .*$",
                      lambda m: "DEFAULT_FOLDER = %r" % str(folder),
                      path.read_text(encoding="utf-8"), count=1)
    if n != 1:
        raise AssertionError("사본에서 DEFAULT_FOLDER 줄을 찾지 못했습니다: %s" % path)
    path.write_text(text, encoding="utf-8")
    return str(folder)


def make_copy(base):
    """서버가 쓸 저장소 사본. 런타임 파일은 스케줄러를 끈 상태로 미리 둡니다."""
    for name in COPY_TOP:
        src = ROOT / name
        if src.is_dir():
            shutil.copytree(src, base / name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(src, base / name)
    # 임시 서버의 /api/health 가 실제 드라이브를 확인하거나 폴더를 만들지 않게 합니다.
    stub_default_folder(base / "scripts" / "rooms_drive.py", base / "test-drive")
    (base / "data").mkdir()
    for name in COPY_DATA:
        shutil.copy2(ROOT / "data" / name, base / "data" / name)
    sys.path.insert(0, str(base))
    sys.path.insert(0, str(base / "scripts"))
    try:
        import server  # noqa: WPS433 — 사본의 기본 런타임 모양을 그대로 씁니다
        rt = server.runtime_default()
    finally:
        sys.path.remove(str(base))
        sys.path.remove(str(base / "scripts"))
        sys.modules.pop("server", None)
    rt.setdefault("scheduler", {})
    rt["scheduler"]["enabled"] = False
    (base / "data" / "runtime-state.json").write_text(json.dumps(rt, ensure_ascii=False), encoding="utf-8")
    # 진짜 원천(sources/)은 일부러 만들지 않습니다 — 동기화는 이 테스트에서 돌리지 않습니다.
    return base


class ServerProcess:
    def __init__(self, base, worker, extra=(), *, phone_test=False):
        self.base = base
        home = base / "_home"
        home.mkdir(exist_ok=True)
        env = dict(os.environ)
        env.update({"HOME": str(home), "USERPROFILE": str(home), "PYTHONUTF8": "1",
                    "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
        env.pop("T3CODE_HOME", None)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with tempfile.TemporaryDirectory(dir=home) as channel:
            channel = Path(channel).resolve()
            args = [sys.executable, str(base / "tests" / "_serve.py"), str(channel),
                    "phone" if phone_test else "main", "--port", "0", "--quiet"]
            if not worker:
                args.append("--no-worker")
            self.proc = subprocess.Popen(args + list(extra), cwd=str(base), env=env,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            try:
                self._wait_ready(channel)
            except BaseException:
                self.stop()
                raise

    def _wait_ready(self, channel):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("server.py 가 바로 끝났습니다: " +
                                   self.proc.stderr.read().decode("utf-8", "replace")[-800:])
            ready = next(channel.iterdir(), None)
            if ready is not None:
                self.port = int(ready.name)
                status, doc = self.json("/api/health")
                if (status != 200 or doc.get("port") != self.port
                        or doc.get("viewOnly") is not False or doc.get("ok") is not True):
                    raise RuntimeError("시험 서버의 로컬 health 확인 실패")
                return
            time.sleep(0.05)
        raise RuntimeError("server.py 가 20초 안에 뜨지 않았습니다")

    def url(self, path):
        return "http://127.0.0.1:%d%s" % (self.port, path)

    def request(self, path, method="GET", body=None, headers=None):
        data = None
        hdrs = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        hdrs.update(headers or {})
        req = urllib.request.Request(self.url(path), data=data, method=method, headers=hdrs)
        try:
            response = self.opener.open(req, timeout=15)
        except urllib.error.HTTPError as e:
            response = e
        with response as res:
            if res.headers.get("X-Jin-Test-Pid") != str(self.proc.pid):
                raise RuntimeError("시험 서버 PID 불일치 (port=%d)" % self.port)
            return res.status, res.read()

    def get(self, path, headers=None):
        return self.request(path, headers=headers)

    def json(self, path, method="GET", body=None, headers=None):
        status, raw = self.request(path, method, body, headers)
        try:
            return status, json.loads(raw.decode("utf-8"))
        except ValueError:
            return status, {"_raw": raw.decode("utf-8", "replace")[:300]}

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)
        if self.proc.stderr:
            self.proc.stderr.close()


class QueueRestartTest(unittest.TestCase):
    def start_with(self, items):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = make_copy(Path(tmp.name))
        queue = base / "data" / "command-queue.json"
        queue.write_text(json.dumps({"items": items}), encoding="utf-8")
        srv = ServerProcess(base, worker=True, extra=("--idle-worker",))
        self.addCleanup(srv.stop)
        status, health = srv.json("/api/health")
        self.assertEqual(status, 200)
        logs = json.loads((base / "data" / "server-logs.json").read_text(encoding="utf-8"))["logs"]
        return health["queue"], json.loads(queue.read_text(encoding="utf-8"))["items"], logs

    def test_second_server_leaves_live_command_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = make_copy(Path(tmp))
            queue = base / "data" / "command-queue.json"
            queue.write_text(json.dumps({"items": [{"id": "live", "status": "queued"}]}), encoding="utf-8")
            owner = ServerProcess(base, True, extra=("--hold-command",))
            try:
                for _ in range(100):
                    if owner.json("/api/health")[1]["queue"]["running"] == 1:
                        break
                    time.sleep(0.05)
                before = queue.read_bytes()
                self.assertEqual(json.loads(before)["items"][0]["status"], "running")
                for worker in (False, True):
                    other = ServerProcess(base, worker)
                    try:
                        self.assertEqual(other.json("/api/health")[1]["queue"]["running"], 1)
                        self.assertEqual(queue.read_bytes(), before)
                        self.assertIn(other.get("/data/worker.lock")[0], (403, 404))
                        logs = json.loads((base / "data" / "server-logs.json").read_text(encoding="utf-8"))["logs"]
                        reason = "다른 허브가 큐를 맡고 있어" if worker else "--no-worker"
                        self.assertIn(reason, next(log["message"] for log in logs
                                                   if "워커를 켜지 않음" in log["message"]))
                    finally:
                        other.stop()
            finally:
                owner.stop()
            next_owner = ServerProcess(base, True)
            try:
                self.assertEqual(next_owner.json("/api/health")[1]["queue"]["failed"], 1)
            finally:
                next_owner.stop()

    def test_restart_finishes_interrupted_commands_before_health(self):
        loop, handoff = {"enabled": True, "maxRounds": 3}, {"team": "lead"}
        stats, items, logs = self.start_with([
            {"id": "a", "status": "running", "loop": loop, "handoff": handoff, "paused": True},
            {"id": "b", "status": "running", "cancel_requested": True},
        ])
        self.assertEqual(stats["active"], 0)
        self.assertEqual([item["status"] for item in items], ["failed", "canceled"])
        for item in items:
            self.assertEqual(item["result_summary"], "허브 재시작으로 중단 — 다시 실행 버튼으로 다시")
            self.assertTrue(item["finished_at"])
        self.assertEqual((items[0]["loop"], items[0]["handoff"]), (loop, handoff))
        self.assertEqual(sum(log["message"] == "허브 재시작으로 중단" for log in logs), 1)

    def test_restart_keeps_queued_and_finished_commands(self):
        unchanged = [{"id": "b", "status": "queued"}, {"id": "c", "status": "done"}]
        stats, items, _ = self.start_with([{"id": "a", "status": "running"}] + unchanged)
        self.assertEqual(items[1:], unchanged)
        self.assertEqual((stats["active"], stats["queued"], stats["running"]), (1, 1, 0))


class LocalLiveFileTest(unittest.TestCase):
    """이 PC 에서 동기화한 data/live-state.local.json 이 있으면 화면은 그 파일을 받습니다."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = make_copy(Path(cls._tmp.name))
        doc = json.loads((cls.base / "data" / "live-state.json").read_text(encoding="utf-8"))
        doc["live"]["generatedLabel"] = "로컬 동기화 표시"
        (cls.base / "data" / "live-state.local.json").write_text(json.dumps(doc, ensure_ascii=False),
                                                                encoding="utf-8")
        cls.srv = ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls._tmp.cleanup()

    def test_served_instead_of_repo_file(self):
        status, raw = self.srv.get("/data/live-state.json")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw.decode("utf-8"))["live"]["generatedLabel"], "로컬 동기화 표시")

    def test_repo_file_untouched(self):
        doc = json.loads((self.base / "data" / "live-state.json").read_text(encoding="utf-8"))
        self.assertNotEqual(doc["live"]["generatedLabel"], "로컬 동기화 표시")

    def test_health_reads_local(self):
        status, doc = self.srv.json("/api/health")
        self.assertEqual(status, 200)
        self.assertIn("로컬 동기화 표시", json.dumps(doc, ensure_ascii=False))


class OrderStatusTest(unittest.TestCase):
    def test_queue_wins_over_saved_and_posted_orders_including_older_commands(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = make_copy(Path(folder.name))
        queue = base / "data" / "command-queue.json"
        runtime = base / "data" / "runtime-state.json"
        items = [{"id": str(i), "status": "done"} for i in range(40)]
        items.append({"id": "old", "status": "failed", "text": "older-command-body"})
        queue.write_text(json.dumps({"items": items}), encoding="utf-8")
        orders = [{"id": key, "status": "진행 중"} for key in ("old", "0", "local")]
        rt = json.loads(runtime.read_text(encoding="utf-8"))
        runtime.write_text(json.dumps(dict(rt, orders=orders)), encoding="utf-8")
        srv = ServerProcess(base, worker=False)
        self.addCleanup(srv.stop)

        before = runtime.read_bytes()
        status, doc = srv.json("/api/queue")
        self.assertEqual(status, 200)
        self.assertEqual((len(doc["items"]), doc["truncated"]), (40, 1))
        self.assertEqual(doc["olderStatuses"], {"old": "failed"})
        self.assertNotIn("older-command-body", str(doc))
        expected = ["failed", "done", "진행 중"]
        status, doc = srv.json("/api/runtime")
        self.assertEqual(status, 200)
        self.assertEqual([o["status"] for o in doc["runtime"]["orders"]], expected)
        self.assertEqual(runtime.read_bytes(), before)
        status, doc = srv.json("/api/runtime", "POST", {"orders": orders})
        self.assertEqual(status, 200)
        self.assertEqual([o["status"] for o in doc["runtime"]["orders"]], expected)
        saved = json.loads(runtime.read_text(encoding="utf-8"))
        self.assertEqual([o["status"] for o in saved["orders"]], expected)
        self.assertEqual(json.loads(queue.read_text(encoding="utf-8"))["items"], items)


class ApiWithoutWorkerTest(unittest.TestCase):
    """--no-worker 로 HTTP 만 띄워 API 모양 · 저장 · 정적 가드를 확인합니다."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = make_copy(Path(cls._tmp.name))
        # 상태 백업 사본도 정적 파일로 새지 않는지 보기 위해 표식이 든 파일을 둡니다.
        backup_dir = cls.base / "data" / "backups" / "20261218-2200"
        backup_dir.mkdir(parents=True)
        (backup_dir / "rooms.json").write_text('{"marker": "' + BACKUP_MARK + 'ROOMS"}',
                                                encoding="utf-8")
        cls.srv = ServerProcess(cls.base, worker=False)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls._tmp.cleanup()

    def test_health(self):
        status, doc = self.srv.json("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(doc.get("ok"))
        self.assertEqual(doc.get("mode"), "local-backend")

    def test_manmul_summary(self):
        status, doc = self.srv.json("/api/manmul")
        self.assertEqual(status, 200)
        self.assertTrue(doc["local"])
        self.assertIn("contracts", doc["sources"])
        self.assertNotIn(str(self.base), str(doc))

    def test_other_server_health_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = ServerProcess(make_copy(Path(tmp)), worker=False)
            try:
                self.assertNotEqual(self.srv.port, other.port)
                other.port = self.srv.port
                with self.assertRaisesRegex(RuntimeError, "PID"):
                    other.get("/api/health")
            finally:
                other.stop()

    def test_health_includes_swallowed_error_summary(self):
        status, doc = self.srv.json("/api/health")
        self.assertEqual(status, 200)
        errs = doc.get("errors")
        self.assertIsInstance(errs, dict, doc)
        self.assertEqual(errs.get("last24h"), 0)
        self.assertEqual(errs.get("recent"), [])
        self.assertIn("summary", errs)
        self.assertNotIn(str(self.base), json.dumps(errs, ensure_ascii=False))

    def test_index_has_backend_marker(self):
        status, raw = self.srv.get("/")
        self.assertEqual(status, 200)
        self.assertIn('name="jin-backend"', raw.decode("utf-8"))

    def test_static_files(self):
        for path in ("/app.js", "/styles.css", "/data/boot.js", "/data/live-state.json"):
            status, _ = self.srv.get(path)
            self.assertEqual(status, 200, path)

    def test_static_guards(self):
        blocked = ["/sources/calendar.json", "/data/runtime-state.json", "/data/command-queue.json",
                   "/data/server-logs.json", "/data/t3.json", "/data/ai-runs/x.json",
                   "/data/generated/x.md", "/data/backups/20261218-2200/rooms.json",
                   "/data/install-logs/example_test.log", "/.gitignore", "/data/../server.py"]
        for path in blocked:
            status, _ = self.srv.get(path)
            self.assertIn(status, (403, 404), path)

    def test_static_guard_blocks_state_backups(self):
        for path in ("/data/backups/20261218-2200/rooms.json",
                     "/DATA/Backups/20261218-2200/rooms.json",
                     "/data/backups%2F20261218-2200%2Frooms.json",
                     "/data/backups/20261218-2200/"):
            status, raw = self.srv.get(path)
            self.assertEqual(status, 403, path)
            self.assertNotIn(BACKUP_MARK, raw.decode("utf-8", "replace"), path)

    def test_runtime_loop_rules_clamped(self):
        status, doc = self.srv.json("/api/runtime", "POST",
                                    {"loop_rules": {"maxRounds": 9, "require_tests_pass": False}})
        self.assertEqual(status, 200, doc)
        status, doc = self.srv.json("/api/runtime")
        self.assertEqual(status, 200)
        rules = doc.get("loop_rules") or (doc.get("runtime") or {}).get("loop_rules") or {}
        self.assertEqual(rules.get("maxRounds"), 5)
        self.assertIs(rules.get("require_tests_pass"), False)
        self.srv.json("/api/runtime", "POST", {"loop_rules": {"maxRounds": 3, "require_tests_pass": True}})

    def test_command_lifecycle_without_worker(self):
        status, doc = self.srv.json("/api/actions/command", "POST",
                                    {"text": "API 테스트 지시", "team": "lead", "kind": "doctor"})
        self.assertEqual(status, 200, doc)
        iid = doc["item"]["id"]
        self.assertEqual(doc["item"]["status"], "queued")

        status, doc = self.srv.json("/api/actions/command/%s" % iid)
        self.assertEqual(status, 200)
        self.assertEqual(doc["item"]["status"], "queued")

        status, doc = self.srv.json("/api/actions/command/%s/pause" % iid, "POST", {})
        self.assertEqual(status, 409, doc)

        status, doc = self.srv.json("/api/actions/command/%s/cancel" % iid, "POST", {})
        self.assertEqual(status, 200, doc)
        status, doc = self.srv.json("/api/actions/command/%s" % iid)
        self.assertEqual(doc["item"]["status"], "canceled")

    def test_command_rejects_bad_input(self):
        self.assertEqual(self.srv.json("/api/actions/command", "POST", {"text": ""})[0], 400)
        self.assertEqual(self.srv.json("/api/actions/command", "POST", {"text": "x", "kind": "nope"})[0], 400)
        # 홍보 초안(content)은 Jin 에서 뺐습니다 — 만물 현장 앱 · 카톡봇이 맡습니다.
        self.assertEqual(self.srv.json("/api/actions/command", "POST", {"text": "x", "kind": "content"})[0], 400)
        self.assertEqual(self.srv.json("/api/actions/command", "POST", {"text": "x", "repo": "other"})[0], 400)
        self.assertEqual(self.srv.json("/api/actions/command", "POST", {"text": "x", "loop": "many"})[0], 400)
        # 숫자가 아닌 maxRounds 는 거절하지 않고 기본 3라운드로 받습니다 (server.normalize_loop_request).
        status, doc = self.srv.json("/api/actions/command", "POST",
                                    {"text": "x", "kind": "doctor", "loop": {"maxRounds": "many"}})
        self.assertEqual(status, 200, doc)
        self.assertEqual((doc["item"].get("loop") or {}).get("maxRounds"), 3, doc["item"])
        self.srv.json("/api/actions/command/%s/cancel" % doc["item"]["id"], "POST", {})

    def test_queue_runs_scheduler_logs(self):
        status, doc = self.srv.json("/api/queue")
        self.assertEqual(status, 200)
        self.assertIn("stats", doc)
        status, doc = self.srv.json("/api/runs")
        self.assertEqual(status, 200)
        status, doc = self.srv.json("/api/scheduler")
        self.assertEqual(status, 200)
        status, doc = self.srv.json("/api/logs")
        self.assertEqual(status, 200)
        self.assertEqual(self.srv.json("/api/runs/does-not-exist")[0], 404)
        # 예전 초안 API 는 없습니다.
        self.assertEqual(self.srv.json("/api/outputs")[0], 404)
        self.assertIn(self.srv.json("/api/outputs/..%2Fserver")[0], (403, 404))

    def test_unknown_api(self):
        self.assertEqual(self.srv.json("/api/nothing-here")[0], 404)

    def test_account_usage_local_only(self):
        status, doc = self.srv.json("/api/account-usage")
        self.assertEqual(status, 200, doc)
        status, _ = self.srv.json("/api/account-usage", headers={"Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        status, _ = self.srv.json("/api/account-usage", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 403)


class BackupStartupTest(unittest.TestCase):
    def test_unwritable_backup_does_not_stop_hub(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = make_copy(Path(tmp))
            (base / "data" / "backups").write_text("blocked", encoding="utf-8")
            hub = ServerProcess(base, worker=True)
            try:
                deadline = time.monotonic() + 5
                while True:
                    status, health = hub.json("/api/health")
                    self.assertEqual(status, 200)
                    self.assertTrue(health["ok"])
                    if any(e["where"] == "backup" for e in health["errors"]["recent"]):
                        break
                    if time.monotonic() >= deadline:
                        self.fail("백업 실패 기록 없음")
                    time.sleep(0.05)
            finally:
                hub.stop()


class ApiWorkerTest(unittest.TestCase):
    """워커를 켜고, 외부 호출이 없는 일반 지시(dry-run)가 실제로 끝까지 도는지 봅니다."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base = make_copy(Path(cls._tmp.name))
        cls.srv = ServerProcess(cls.base, worker=True)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls._tmp.cleanup()

    def wait_done(self, iid, seconds=60):
        deadline = time.time() + seconds
        item = {}
        while time.time() < deadline:
            _, doc = self.srv.json("/api/actions/command/%s" % iid)
            item = doc.get("item") or {}
            if item.get("status") in ("done", "failed", "canceled"):
                return item
            time.sleep(0.5)
        self.fail("작업이 %d초 안에 끝나지 않았습니다: %s" % (seconds, item.get("status")))

    def test_plain_order_runs_to_done(self):
        status, doc = self.srv.json("/api/actions/command", "POST",
                                    {"text": "오늘 루프 상태 정리해 줘", "team": "lead", "kind": "auto"})
        self.assertEqual(status, 200, doc)
        item = self.wait_done(doc["item"]["id"])
        self.assertEqual(item.get("status"), "done", item)

        status, runs = self.srv.json("/api/runs?limit=5")
        self.assertEqual(status, 200)
        listed = runs.get("runs") or runs.get("items") or []
        self.assertTrue(listed, runs)
        run_id = listed[0].get("id")
        status, detail = self.srv.json("/api/runs/%s" % run_id)
        self.assertEqual(status, 200, detail)
        self.assertEqual((detail.get("run") or {}).get("mode"), "dry-run", detail)

        # 실행 상세는 정적 경로로는 읽히지 않습니다.
        status, _ = self.srv.get("/data/ai-runs/%s.json" % run_id)
        self.assertIn(status, (403, 404))


class SwallowedErrorSummaryTest(unittest.TestCase):
    """최근 24시간 삼켜진 예외 요약 (server.py) — 모듈을 직접 불러 함수 단위로 확인합니다."""

    @classmethod
    def setUpClass(cls):
        cls._prev = sys.modules.pop("server", None)
        for p in (str(ROOT / "scripts"), str(ROOT)):
            if p not in sys.path:
                sys.path.insert(0, p)
        import server as srv
        cls.srv = srv
        with srv.SWALLOWED_LOCK:
            cls._saved = list(srv.SWALLOWED_ERRORS)

    @classmethod
    def tearDownClass(cls):
        with cls.srv.SWALLOWED_LOCK:
            cls.srv.SWALLOWED_ERRORS.clear()
            cls.srv.SWALLOWED_ERRORS.extend(cls._saved)
        sys.modules.pop("server", None)
        if cls._prev is not None:
            sys.modules["server"] = cls._prev

    def setUp(self):
        with self.srv.SWALLOWED_LOCK:
            self.srv.SWALLOWED_ERRORS.clear()

    def test_summary_filters_24h_limits_recent_and_masks_paths(self):
        srv = self.srv
        srv.record_swallowed_error("worker", RuntimeError("old failed C:\\Users\\minji\\Jin\\data\\rooms.json"))
        with srv.SWALLOWED_LOCK:
            srv.SWALLOWED_ERRORS[-1]["ts"] -= 86401       # 24시간보다 오래된 항목
        for i in range(6):
            srv.record_swallowed_error("http_get", ValueError("/home/minji/jin/%d boom" % i))

        out = srv.swallowed_errors_summary()
        self.assertEqual(out["last24h"], 6)
        self.assertEqual(len(out["recent"]), 5)
        self.assertIn("http_get 6", out["summary"])
        self.assertEqual(out["recent"][0]["message"], "(경로 가림) boom")   # 최신이 앞에 · 경로 가림
        for item in out["recent"]:
            self.assertEqual(item["where"], "http_get")
            self.assertEqual(item["type"], "ValueError")
            self.assertIn("(경로 가림)", item["message"])
            self.assertNotIn("/home/", item["message"])
        self.assertNotIn("minji", json.dumps(out, ensure_ascii=False))

        phone = srv.swallowed_errors_summary(include_recent=False)   # 휴대폰 보기
        self.assertEqual(phone["last24h"], 6)
        self.assertNotIn("recent", phone)
        self.assertIn("summary", phone)

    def test_empty_summary(self):
        out = self.srv.swallowed_errors_summary()
        self.assertEqual(out["last24h"], 0)
        self.assertEqual(out["recent"], [])
        self.assertIn("없음", out["summary"])

    def test_read_json_records_corrupt_file_only(self):
        srv = self.srv
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{bad", encoding="utf-8")
            self.assertEqual(srv.read_json(bad, {"fallback": True}), {"fallback": True})
            self.assertEqual(srv.read_json(Path(tmp) / "missing.json", {"x": 1}), {"x": 1})
        out = srv.swallowed_errors_summary()
        self.assertEqual(out["last24h"], 1)
        self.assertEqual(out["recent"][0]["where"], "read_json")
        self.assertEqual(out["recent"][0]["type"], "JSONDecodeError")


if __name__ == "__main__":
    unittest.main()
