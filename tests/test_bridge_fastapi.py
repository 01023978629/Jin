"""FastAPI 업무 연동 브리지(scripts/bridge_fastapi.py) 초안 시험.

CI 에는 fastapi · uvicorn · httpx 가 없으므로 표준 라이브러리만으로 확인합니다.
  · 공통 처리(BridgeApp.handle) — 인증 · 작업 등록/조회/결과 · 저장 원자성
  · 표준 라이브러리 HTTP 서버 실제 왕복
  · create_app() 이 돌려주는 ASGI 앱(FastAPI 또는 대체 앱) 호출
"""

import asyncio
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bridge_fastapi as bridge  # noqa: E402

TOKEN = "bridge-test-token-0123456789"
AUTH = {"Authorization": "Bearer " + TOKEN}


def call(app, method, path, query=None, headers=None, body=b""):
    """handle 결과를 (상태, 헤더, JSON 본문) 으로 풀어 줍니다."""
    if isinstance(body, (dict, list)):
        body = json.dumps(body, ensure_ascii=False).encode("utf-8")
    status, resp_headers, raw = app.handle(method, path, query, headers, body)
    payload = json.loads(raw.decode("utf-8")) if raw else {}
    return status, resp_headers, payload


class BridgeCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data_file = Path(self._tmp.name) / "data" / "bridge_tasks.json"
        self.store = bridge.BridgeStore(self.data_file)
        self.app = bridge.BridgeApp(self.store)
        self._env = patch.dict(os.environ, {bridge.TOKEN_ENV: TOKEN}, clear=False)
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def create(self, **fields):
        body = {"title": "욕실 방수 견적 정리"}
        body.update(fields)
        status, _, payload = call(self.app, "POST", "/api/bridge/tasks", headers=AUTH, body=body)
        self.assertEqual(status, 201, payload)
        return payload["task"]


class AuthTest(BridgeCase):
    def test_health_is_public_and_minimal(self):
        status, headers, payload = call(self.app, "GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"ok": True, "service": "jin-bridge"})
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    def test_health_without_token_env_still_works(self):
        with patch.dict(os.environ, {bridge.TOKEN_ENV: ""}):
            status, _, payload = call(self.app, "GET", "/health")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])

    def test_missing_token_setting_blocks_with_503(self):
        target = {"title": "x"}
        for method, path, body in (
            ("GET", "/api/bridge/tasks", b""),
            ("POST", "/api/bridge/tasks", target),
            ("POST", "/api/bridge/tasks/bt-abc/result", {"status": "done"}),
        ):
            with patch.dict(os.environ, {bridge.TOKEN_ENV: ""}):
                status, _, payload = call(self.app, method, path, headers=AUTH, body=body)
            self.assertEqual(status, 503, path)
            self.assertEqual(payload["error"], "bridge_disabled")
        with patch.dict(os.environ, {bridge.TOKEN_ENV: "   "}):
            status, _, _ = call(self.app, "GET", "/api/bridge/tasks", headers=AUTH)
        self.assertEqual(status, 503)

    def test_wrong_or_missing_token_is_401(self):
        for headers in (
            None,
            {},
            {"Authorization": "Bearer wrong-token-0123456789"},
            {"Authorization": "Bearer " + TOKEN[:-1]},
            {"Authorization": "Bearer " + TOKEN + "x"},
            {"Authorization": "Basic " + TOKEN},
            {"Authorization": TOKEN},
            {"Authorization": "Bearer "},
        ):
            status, resp_headers, payload = call(self.app, "GET", "/api/bridge/tasks", headers=headers)
            self.assertEqual(status, 401, headers)
            self.assertEqual(payload["error"], "unauthorized")
            self.assertEqual(resp_headers.get("WWW-Authenticate"), "Bearer")

    def test_unknown_path_also_requires_auth(self):
        status, _, payload = call(self.app, "GET", "/api/bridge/unknown")
        self.assertEqual(status, 401)
        self.assertEqual(payload["error"], "unauthorized")
        status, _, payload = call(self.app, "GET", "/api/bridge/unknown", headers=AUTH)
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "not_found")

    def test_header_name_and_scheme_case_insensitive(self):
        status, _, _ = call(self.app, "GET", "/api/bridge/tasks",
                            headers={"authorization": "bearer " + TOKEN})
        self.assertEqual(status, 200)
        status, _, _ = call(self.app, "GET", "/api/bridge/tasks",
                            headers={"AUTHORIZATION": "BEARER " + TOKEN})
        self.assertEqual(status, 200)

    def test_token_is_read_at_request_time(self):
        status, _, _ = call(self.app, "GET", "/api/bridge/tasks", headers=AUTH)
        self.assertEqual(status, 200)
        with patch.dict(os.environ, {bridge.TOKEN_ENV: "rotated-token-9876543210"}):
            status, _, _ = call(self.app, "GET", "/api/bridge/tasks", headers=AUTH)
            self.assertEqual(status, 401)
            status, _, _ = call(self.app, "GET", "/api/bridge/tasks",
                                headers={"Authorization": "Bearer rotated-token-9876543210"})
            self.assertEqual(status, 200)


class TaskApiTest(BridgeCase):
    def test_create_defaults_and_shape(self):
        task = self.create(body="101동 욕실 우수관 점검 후 견적", )
        self.assertEqual(task["title"], "욕실 방수 견적 정리")
        self.assertEqual(task["body"], "101동 욕실 우수관 점검 후 견적")
        self.assertEqual(task["source"], "pickle")
        self.assertEqual(task["target"], "pc")
        self.assertEqual(task["priority"], "normal")
        self.assertEqual(task["status"], "todo")
        self.assertEqual(task["result"], "")
        self.assertTrue(task["id"].startswith("bt-"))
        self.assertEqual(task["createdAt"], task["updatedAt"])
        self.assertEqual(task["history"][0]["status"], "todo")
        self.assertTrue(self.data_file.exists())

    def test_create_normalizes_labels(self):
        task = self.create(source=" PC ", target="Pickle", priority="HIGH")
        self.assertEqual((task["source"], task["target"], task["priority"]), ("pc", "pickle", "high"))

    def test_create_validation(self):
        bad_bodies = (
            {},
            {"title": ""},
            {"title": "   "},
            {"title": 123},
            {"title": "x" * (bridge.MAX_TITLE + 1)},
            {"title": "ok", "priority": "긴급"},
            {"title": "ok", "priority": 1},
            {"title": "ok", "body": ["a"]},
            {"title": "ok", "source": "s" * (bridge.MAX_LABEL + 1)},
            {"title": "ok", "target": {"a": 1}},
            {"title": "ok", "body": "가" * (bridge.MAX_TEXT + 1)},
        )
        for body in bad_bodies:
            status, _, payload = call(self.app, "POST", "/api/bridge/tasks", headers=AUTH, body=body)
            self.assertEqual(status, 400, body if len(str(body)) < 120 else "…")
            self.assertFalse(payload["ok"])
        self.assertFalse(self.data_file.exists())   # 거절된 요청은 파일을 만들지 않습니다

    def test_create_rejects_bad_json_and_oversize(self):
        status, _, payload = call(self.app, "POST", "/api/bridge/tasks", headers=AUTH, body=b"{not json")
        self.assertEqual((status, payload["error"]), (400, "invalid_body"))
        status, _, payload = call(self.app, "POST", "/api/bridge/tasks", headers=AUTH, body=b"[]")
        self.assertEqual((status, payload["error"]), (400, "invalid_body"))
        status, _, payload = call(self.app, "POST", "/api/bridge/tasks", headers=AUTH, body=b"")
        self.assertEqual((status, payload["error"]), (400, "invalid_body"))
        huge = json.dumps({"title": "ok", "body": "a" * (bridge.MAX_BODY + 10)}).encode("utf-8")
        status, _, payload = call(self.app, "POST", "/api/bridge/tasks", headers=AUTH, body=huge)
        self.assertEqual((status, payload["error"]), (413, "body_too_large"))

    def test_list_is_newest_first_with_filters(self):
        first = self.create(title="첫 작업", source="pickle", target="pc", priority="low")
        second = self.create(title="둘째 작업", source="pickle", target="pc", priority="high")
        third = self.create(title="셋째 작업", source="pc", target="pickle", priority="normal")
        status, _, payload = call(self.app, "GET", "/api/bridge/tasks", headers=AUTH)
        self.assertEqual(status, 200)
        self.assertEqual([t["id"] for t in payload["tasks"]], [third["id"], second["id"], first["id"]])
        self.assertEqual(payload["count"], 3)
        self.assertEqual(payload["total"], 3)
        self.assertEqual(payload["counts"], {"todo": 3, "doing": 0, "done": 0, "failed": 0})

        def ids(query):
            status_, _, payload_ = call(self.app, "GET", "/api/bridge/tasks", query=query, headers=AUTH)
            self.assertEqual(status_, 200, payload_)
            return [t["id"] for t in payload_["tasks"]]

        self.assertEqual(ids({"source": "pickle"}), [second["id"], first["id"]])
        self.assertEqual(ids({"source": "PC"}), [third["id"]])
        self.assertEqual(ids({"target": "pickle"}), [third["id"]])
        self.assertEqual(ids({"priority": "high"}), [second["id"]])
        self.assertEqual(ids({"limit": "2"}), [third["id"], second["id"]])
        self.assertEqual(ids("source=pc&target=pickle"), [third["id"]])
        self.assertEqual(ids({"status": "done"}), [])
        self.assertEqual(ids({"status": "todo,done"}), [third["id"], second["id"], first["id"]])

    def test_list_filter_validation(self):
        for query in ({"status": "finished"}, {"limit": "0"}, {"limit": "501"}, {"limit": "abc"}):
            status, _, payload = call(self.app, "GET", "/api/bridge/tasks", query=query, headers=AUTH)
            self.assertEqual(status, 400, query)
            self.assertFalse(payload["ok"])

    def test_result_update_lifecycle(self):
        task = self.create(title="우수관 보수 견적")
        path = "/api/bridge/tasks/%s/result" % task["id"]
        status, _, payload = call(self.app, "POST", path, headers=AUTH,
                                  body={"status": "doing", "result": "견적서 작성 중"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["task"]["status"], "doing")
        self.assertEqual(payload["task"]["result"], "견적서 작성 중")
        self.assertEqual(payload["task"]["createdAt"], task["createdAt"])

        status, _, payload = call(self.app, "POST", path, headers=AUTH,
                                  body={"status": "done", "message": "견적서 올렸습니다"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["task"]["status"], "done")
        self.assertEqual(payload["task"]["result"], "견적서 올렸습니다")
        self.assertEqual([h["status"] for h in payload["task"]["history"]], ["todo", "doing", "done"])
        self.assertEqual(payload["task"]["history"][-1]["note"], "견적서 올렸습니다")

        # 결과 글만 바꾸면 상태는 그대로
        status, _, payload = call(self.app, "POST", path, headers=AUTH, body={"result": "재확인 완료"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["task"]["status"], "done")
        self.assertEqual(payload["task"]["result"], "재확인 완료")

        # 저장 파일에도 그대로 남아 있고 목록 필터에 반영됨
        status, _, payload = call(self.app, "GET", "/api/bridge/tasks", query={"status": "done"}, headers=AUTH)
        self.assertEqual([t["id"] for t in payload["tasks"]], [task["id"]])
        saved = json.loads(self.data_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["tasks"][0]["status"], "done")
        self.assertEqual(saved["tasks"][0]["result"], "재확인 완료")

    def test_result_update_errors(self):
        task = self.create()
        path = "/api/bridge/tasks/%s/result" % task["id"]
        for body, code in (
            ({"status": "completed"}, "invalid_status"),
            ({"status": 1}, "invalid_status"),
            ({}, "empty_update"),
            ({"note": "x"}, "empty_update"),
            ({"result": ["x"]}, "invalid_result"),
        ):
            status, _, payload = call(self.app, "POST", path, headers=AUTH, body=body)
            self.assertEqual((status, payload["error"]), (400, code), body)
        status, _, payload = call(self.app, "POST", "/api/bridge/tasks/bt-missing/result",
                                  headers=AUTH, body={"status": "done"})
        self.assertEqual((status, payload["error"]), (404, "not_found"))
        for bad_id in ("../etc", "a" * 65, "id with space", "%2e%2e"):
            status, _, payload = call(self.app, "POST", "/api/bridge/tasks/%s/result" % bad_id,
                                      headers=AUTH, body={"status": "done"})
            self.assertEqual(status, 404, bad_id)
        # 상태는 그대로 남아 있어야 합니다
        status, _, payload = call(self.app, "GET", "/api/bridge/tasks", headers=AUTH)
        self.assertEqual(payload["tasks"][0]["status"], "todo")

    def test_method_not_allowed_and_trailing_slash(self):
        task = self.create()
        status, headers, payload = call(self.app, "DELETE", "/api/bridge/tasks", headers=AUTH)
        self.assertEqual((status, payload["error"]), (405, "method_not_allowed"))
        self.assertIn("GET", headers["Allow"])
        status, headers, _ = call(self.app, "GET", "/api/bridge/tasks/%s/result" % task["id"], headers=AUTH)
        self.assertEqual(status, 405)
        self.assertEqual(headers["Allow"], "POST")
        status, _, _ = call(self.app, "POST", "/health")
        self.assertEqual(status, 405)
        status, _, payload = call(self.app, "GET", "/api/bridge/tasks/", headers=AUTH)
        self.assertEqual(status, 200)
        self.assertEqual(payload["count"], 1)

    def test_head_has_no_body(self):
        status, headers, raw = self._raw("HEAD", "/health", headers=None)
        self.assertEqual(status, 200)
        self.assertEqual(raw, b"")
        self.assertEqual(int(headers["Content-Length"]) > 0, True)

    def _raw(self, method, path, query=None, headers=None, body=b""):
        if isinstance(body, dict):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        return self.app.handle(method, path, query, headers, body)


class StorageTest(BridgeCase):
    def test_saved_file_is_utf8_and_no_tmp_left(self):
        self.create(title="한글 제목 ✓", body="줄1\r\n줄2 — 확인")
        raw = self.data_file.read_bytes()
        doc = json.loads(raw.decode("utf-8"))
        self.assertEqual(doc["tasks"][0]["title"], "한글 제목 ✓")
        self.assertEqual(doc["tasks"][0]["body"], "줄1\n줄2 — 확인")
        leftovers = list(self.data_file.parent.glob("*.tmp"))
        self.assertEqual(leftovers, [])

    def test_cp949_file_is_read_then_rewritten_utf8(self):
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        legacy = {"version": 1, "tasks": [{
            "id": "bt-legacy01", "title": "예전 메모장 제목", "body": "cp949 저장",
            "source": "pc", "target": "pickle", "priority": "normal",
            "status": "todo", "result": "", "createdAt": "2026-12-21T10:00:00+09:00",
            "updatedAt": "2026-12-21T10:00:00+09:00", "history": [],
        }]}
        self.data_file.write_bytes(json.dumps(legacy, ensure_ascii=False).encode("cp949"))
        status, _, payload = call(self.app, "GET", "/api/bridge/tasks", headers=AUTH)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["tasks"][0]["title"], "예전 메모장 제목")
        self.create(title="새 작업")
        doc = json.loads(self.data_file.read_bytes().decode("utf-8"))
        self.assertEqual({t["title"] for t in doc["tasks"]}, {"예전 메모장 제목", "새 작업"})

    def test_corrupt_file_is_quarantined_not_destroyed(self):
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        self.data_file.write_bytes(b"{broken json")
        status, _, payload = call(self.app, "GET", "/api/bridge/tasks", headers=AUTH)
        self.assertEqual(status, 200)
        self.assertEqual(payload["count"], 0)
        corrupt = self.data_file.with_name(self.data_file.name + ".corrupt")
        self.assertTrue(corrupt.exists())
        self.assertEqual(corrupt.read_bytes(), b"{broken json")

    def test_wrong_shape_file_is_quarantined(self):
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        self.data_file.write_text('{"tasks": "nope"}', encoding="utf-8")
        status, _, payload = call(self.app, "GET", "/api/bridge/tasks", headers=AUTH)
        self.assertEqual(status, 200)
        self.assertEqual(payload["count"], 0)

    def test_returned_objects_are_copies(self):
        task = self.create(title="원본")
        task["title"] = "바꿈"
        task["history"].append({"at": "x", "status": "done", "note": "조작"})
        status, _, payload = call(self.app, "GET", "/api/bridge/tasks", headers=AUTH)
        self.assertEqual(payload["tasks"][0]["title"], "원본")
        self.assertEqual(len(payload["tasks"][0]["history"]), 1)
        payload["tasks"][0]["status"] = "failed"
        status, _, payload = call(self.app, "GET", "/api/bridge/tasks", headers=AUTH)
        self.assertEqual(payload["tasks"][0]["status"], "todo")

    def test_env_data_path_and_default_path(self):
        other = Path(self._tmp.name) / "other" / "tasks.json"
        store = bridge.BridgeStore()
        with patch.dict(os.environ, {bridge.DATA_ENV: str(other)}):
            self.assertEqual(store.path, other)
            app = bridge.BridgeApp(store)
            status, _, payload = call(app, "POST", "/api/bridge/tasks", headers=AUTH,
                                      body={"title": "경로 시험"})
            self.assertEqual(status, 201)
            self.assertTrue(other.exists())
        with patch.dict(os.environ, {bridge.DATA_ENV: ""}):
            self.assertEqual(store.path, bridge.DEFAULT_DATA)
            self.assertEqual(bridge.DEFAULT_DATA.parent.name, "data")

    def test_save_is_atomic_when_replace_fails(self):
        self.create(title="첫 작업")
        before = self.data_file.read_bytes()
        with patch.object(bridge.os, "replace", side_effect=OSError("disk full")):
            status, _, payload = call(self.app, "POST", "/api/bridge/tasks", headers=AUTH,
                                      body={"title": "실패할 작업"})
        self.assertEqual((status, payload["error"]), (500, "server_error"))
        self.assertEqual(self.data_file.read_bytes(), before)
        tmp = self.data_file.with_name(self.data_file.name + ".tmp")
        self.assertTrue(tmp.exists())           # tmp 에 남아 원본은 손상되지 않음
        tmp.unlink()
        status, _, payload = call(self.app, "GET", "/api/bridge/tasks", headers=AUTH)
        self.assertEqual([t["title"] for t in payload["tasks"]], ["첫 작업"])

    def test_history_is_capped(self):
        task = self.create()
        path = "/api/bridge/tasks/%s/result" % task["id"]
        for i in range(bridge.MAX_HISTORY + 5):
            status, _, payload = call(self.app, "POST", path, headers=AUTH,
                                      body={"status": "doing", "result": "진행 %d" % i})
            self.assertEqual(status, 200)
        self.assertEqual(len(payload["task"]["history"]), bridge.MAX_HISTORY)
        self.assertEqual(payload["task"]["history"][-1]["note"], "진행 %d" % (bridge.MAX_HISTORY + 4))


class HttpServerTest(BridgeCase):
    def setUp(self):
        super().setUp()
        handler = bridge.make_http_handler(self.app)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        super().tearDown()

    def request(self, method, path, body=None, token=TOKEN):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = Request("http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", "Bearer " + token)
        try:
            with urlopen(req, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def test_round_trip(self):
        status, headers, raw = self.request("GET", "/health", token=None)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw.decode("utf-8")), {"ok": True, "service": "jin-bridge"})
        self.assertIn("application/json", headers.get("Content-Type", ""))

        status, _, _ = self.request("GET", "/api/bridge/tasks", token=None)
        self.assertEqual(status, 401)
        status, _, _ = self.request("GET", "/api/bridge/tasks", token="wrong-token-000000000")
        self.assertEqual(status, 401)

        status, _, raw = self.request("POST", "/api/bridge/tasks",
                                      {"title": "현장 사진 정리", "body": "어제 작업분", "priority": "high"})
        self.assertEqual(status, 201, raw)
        task = json.loads(raw.decode("utf-8"))["task"]
        self.assertEqual(task["title"], "현장 사진 정리")

        status, _, raw = self.request("GET", "/api/bridge/tasks?status=todo&target=pc")
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(status, 200)
        self.assertEqual([t["id"] for t in payload["tasks"]], [task["id"]])

        status, _, raw = self.request("POST", "/api/bridge/tasks/%s/result" % task["id"],
                                      {"status": "done", "result": "정리 완료"})
        self.assertEqual(status, 200, raw)
        self.assertEqual(json.loads(raw.decode("utf-8"))["task"]["status"], "done")

        status, _, _ = self.request("GET", "/api/bridge/nope", token=None)
        self.assertEqual(status, 401)
        status, _, _ = self.request("GET", "/api/bridge/nope")
        self.assertEqual(status, 404)
        status, _, _ = self.request("POST", "/api/bridge/tasks", {"title": ""})
        self.assertEqual(status, 400)

    def test_bad_content_length_is_413(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.putrequest("POST", "/api/bridge/tasks")
            conn.putheader("Authorization", "Bearer " + TOKEN)
            conn.putheader("Content-Length", str(bridge.MAX_BODY + 1))
            conn.endheaders()
            resp = conn.getresponse()
            body = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(resp.status, 413)
            self.assertEqual(body["error"], "body_too_large")
        finally:
            conn.close()


class AsgiTest(BridgeCase):
    def asgi_call(self, app, method, path, headers=None, body=b"", query=b""):
        raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()]
        if body:
            raw_headers.append((b"content-length", str(len(body)).encode("latin-1")))
        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1", "method": method, "scheme": "http",
            "path": path, "raw_path": path.encode("latin-1"), "root_path": "",
            "query_string": query, "headers": raw_headers,
            "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 8787),
        }
        sent_request = False

        async def receive():
            nonlocal sent_request
            if not sent_request:
                sent_request = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        sent = []

        async def send(message):
            sent.append(message)

        asyncio.run(app(scope, receive, send))
        start = next(m for m in sent if m["type"] == "http.response.start")
        payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        return start["status"], payload

    def test_create_app_is_asgi_callable_for_health(self):
        app = bridge.create_app(self.store)
        status, payload = self.asgi_call(app, "GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload.decode("utf-8")), {"ok": True, "service": "jin-bridge"})

    def test_create_app_requires_token_on_tasks(self):
        app = bridge.create_app(self.store)
        status, _ = self.asgi_call(app, "GET", "/api/bridge/tasks")
        self.assertEqual(status, 401)
        status, payload = self.asgi_call(app, "POST", "/api/bridge/tasks", headers=AUTH,
                                         body=json.dumps({"title": "ASGI 등록"}).encode("utf-8"))
        self.assertEqual(status, 201, payload)
        task = json.loads(payload.decode("utf-8"))["task"]
        status, payload = self.asgi_call(
            app, "POST", "/api/bridge/tasks/%s/result" % task["id"], headers=AUTH,
            body=json.dumps({"status": "done", "result": "끝"}).encode("utf-8"))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload.decode("utf-8"))["task"]["status"], "done")
        status, payload = self.asgi_call(app, "GET", "/api/bridge/tasks",
                                         headers=AUTH, query=b"status=done")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload.decode("utf-8"))["count"], 1)

    def test_fallback_asgi_handles_lifespan_and_other_scope(self):
        fallback = bridge.BridgeASGI(self.app)
        sent = []

        async def receive():
            return {"type": "lifespan.startup"}

        async def send(message):
            sent.append(message)
            if message["type"] == "lifespan.startup.complete":
                return

        async def run_lifespan():
            messages = iter([
                {"type": "lifespan.startup"}, {"type": "lifespan.shutdown"},
            ])

            async def recv():
                return next(messages)

            await fallback({"type": "lifespan"}, recv, send)

        asyncio.run(run_lifespan())
        self.assertEqual([m["type"] for m in sent],
                         ["lifespan.startup.complete", "lifespan.shutdown.complete"])
        asyncio.run(fallback({"type": "websocket"}, receive, send))   # 조용히 무시
        status, payload = self.asgi_call(fallback, "GET", "/health")
        self.assertEqual(status, 200)

    def test_fallback_asgi_rejects_oversize_body(self):
        fallback = bridge.BridgeASGI(self.app)
        big = b"a" * (bridge.MAX_BODY + 5)
        status, payload = self.asgi_call(fallback, "POST", "/api/bridge/tasks", headers=AUTH, body=big)
        self.assertEqual(status, 413)
        self.assertEqual(json.loads(payload.decode("utf-8"))["error"], "body_too_large")


class ModuleShapeTest(unittest.TestCase):
    def test_module_app_and_constants(self):
        self.assertTrue(callable(bridge.app))
        self.assertTrue(callable(bridge.create_app))
        self.assertEqual(bridge.STATUSES, ("todo", "doing", "done", "failed"))
        self.assertEqual(bridge.TOKEN_ENV, "JIN_BRIDGE_TOKEN")
        self.assertEqual(bridge.DEFAULT_DATA, Path(bridge.__file__).resolve().parent.parent / "data" / "bridge_tasks.json")
        self.assertEqual(bridge.TASK_ID_RE.match("bt-0123456789").group(0), "bt-0123456789")
        self.assertIsNone(bridge.TASK_ID_RE.match("bt-01/../x"))

    def test_module_app_serves_health_without_token(self):
        self.assertTrue(callable(bridge.app))
        inner = getattr(bridge.app, "bridge", None)   # fastapi 가 없으면 BridgeASGI 가 내놓습니다
        if inner is not None:
            status, _, payload = call(inner, "GET", "/health")
            self.assertEqual(status, 200)
            self.assertEqual(payload["service"], "jin-bridge")

    def test_main_refuses_missing_token_with_warning(self, ):
        import contextlib
        import io
        out = io.StringIO()
        with patch.dict(os.environ, {bridge.TOKEN_ENV: ""}), \
                patch.object(bridge, "serve_http") as serve, \
                contextlib.redirect_stderr(out), contextlib.redirect_stdout(io.StringIO()):
            code = bridge.main(["--server", "stdlib", "--port", "0"])
        self.assertEqual(code, 0)
        self.assertTrue(serve.called)
        self.assertIn("JIN_BRIDGE_TOKEN", out.getvalue())


if __name__ == "__main__":
    unittest.main()
