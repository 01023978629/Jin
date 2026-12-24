#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin FastAPI 업무 연동 브리지 (초안) — 피클 ↔ Jin(PC) 작업 · 결과 주고받기.

휴대폰의 피클이 PC 의 Jin(클로드)에게 일을 넘기고, PC 가 남긴 결과를 다시 휴대폰에서
읽는 작은 HTTP 다리입니다. 공인 HTTPS 는 cloudflared 터널이 맡고, 이 모듈은 PC 의
127.0.0.1:8787 에만 붙습니다.

    python scripts/bridge_fastapi.py --port 8787              # 표준 라이브러리 서버(설치 없음)
    python -m uvicorn bridge_fastapi:app --app-dir scripts --host 127.0.0.1 --port 8787
    cloudflared tunnel --url http://127.0.0.1:8787

원칙
  · JIN_BRIDGE_TOKEN 환경변수가 없으면 /health 를 뺀 모든 요청을 503 으로 막습니다.
  · 토큰은 Authorization: Bearer <token> 헤더로만 받고 hmac.compare_digest 로 견줍니다.
  · 저장은 data/bridge_tasks.json — .tmp 에 쓰고 flush · fsync 뒤 os.replace 로 바꿉니다.
    파일은 언제나 UTF-8 로 읽고 씁니다(윈도우 cp949 파일도 읽을 수 있게 두 번째로 시도).
  · CI 에는 fastapi · uvicorn 이 없습니다. create_app() 은 fastapi 가 있으면 FastAPI
    앱을, 없으면 같은 규칙의 최소 ASGI 앱을 돌려주므로 어느 쪽이든 import · 시험이 깨지지 않습니다.
"""

import argparse
import copy
import hmac
import json
import os
import re
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA = ROOT / "data" / "bridge_tasks.json"
SERVICE = "jin-bridge"
VERSION = "0.1.0"
TOKEN_ENV = "JIN_BRIDGE_TOKEN"
DATA_ENV = "JIN_BRIDGE_DATA"
MAX_BODY = 512 * 1024
STATUSES = ("todo", "doing", "done", "failed")
PRIORITIES = ("low", "normal", "high", "urgent")
MAX_TITLE = 200
MAX_TEXT = 20000
MAX_LABEL = 40
MAX_HISTORY = 50
TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class BridgeError(Exception):
    """요청을 거절할 때 상태 코드 · 오류 코드 · 안내 문구를 함께 들고 다닙니다."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _now():
    return datetime.now(KST).isoformat(timespec="seconds")


def _default_doc():
    return {"version": 1, "tasks": []}


def _json_resp(status, payload, extra=None):
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Length": str(len(raw)),
    }
    if extra:
        headers.update(extra)
    return status, headers, raw


class BridgeStore:
    """data/bridge_tasks.json 하나를 읽고 원자적으로 바꿉니다."""

    def __init__(self, path=None):
        self._path = Path(path) if path else None
        self._lock = threading.Lock()

    @property
    def path(self):
        if self._path is not None:
            return self._path
        env = (os.environ.get(DATA_ENV) or "").strip()
        return Path(env) if env else DEFAULT_DATA

    def _read_text(self, path):
        raw = path.read_bytes()
        # utf-8-sig(BOM) → utf-8 → 윈도우 메모장이 남긴 cp949 순서로 읽습니다.
        for enc in ("utf-8-sig", "utf-8", "cp949"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")

    def _quarantine(self):
        # 깨진 파일은 지우지 않고 옆에 옮겨 둔 뒤 빈 목록으로 시작합니다.
        try:
            os.replace(self.path, self.path.with_name(self.path.name + ".corrupt"))
        except OSError:
            pass
        return _default_doc()

    def load(self):
        path = self.path
        if not path.exists():
            return _default_doc()
        try:
            doc = json.loads(self._read_text(path))
        except (OSError, ValueError):
            return self._quarantine()
        if not isinstance(doc, dict) or not isinstance(doc.get("tasks"), list):
            return self._quarantine()
        doc = copy.deepcopy(doc)
        doc["version"] = 1
        doc["tasks"] = [t for t in doc["tasks"] if isinstance(t, dict)]
        return doc

    def save(self, doc):
        # 호출자가 들고 있는 객체가 바뀌어도 저장 내용은 그 시점의 사본으로 고정합니다.
        snapshot = copy.deepcopy(doc)
        text = json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n"
        payload = text.encode("utf-8")          # 윈도우 콘솔 글자판(cp949)과 상관없이 UTF-8 고정
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)


def _clean_text(value, field, limit, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise BridgeError(400, "invalid_" + field, "%s 는 문자열이어야 합니다" % field)
    value = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if required and not value:
        raise BridgeError(400, "invalid_" + field, "%s 는 비울 수 없습니다" % field)
    if len(value) > limit:
        raise BridgeError(400, "invalid_" + field, "%s 는 %d자까지입니다" % (field, limit))
    return value


def _clean_label(value, field, default):
    if value is None or value == "":
        return default
    if not isinstance(value, str):
        raise BridgeError(400, "invalid_" + field, "%s 는 문자열이어야 합니다" % field)
    value = value.strip().lower()
    if not value:
        return default
    if len(value) > MAX_LABEL:
        raise BridgeError(400, "invalid_" + field, "%s 는 %d자까지입니다" % (field, MAX_LABEL))
    return value


def _clean_priority(value):
    if value is None or value == "":
        return "normal"
    if not isinstance(value, str):
        raise BridgeError(400, "invalid_priority", "priority 는 문자열이어야 합니다")
    value = value.strip().lower()
    if value not in PRIORITIES:
        raise BridgeError(400, "invalid_priority", "priority 는 %s 중 하나여야 합니다" % " · ".join(PRIORITIES))
    return value


def _clean_status(value):
    if not isinstance(value, str) or value.strip().lower() not in STATUSES:
        raise BridgeError(400, "invalid_status", "status 는 %s 중 하나여야 합니다" % " · ".join(STATUSES))
    return value.strip().lower()


def _parse_json(body):
    if not body:
        raise BridgeError(400, "invalid_body", "JSON 본문이 비어 있습니다")
    if len(body) > MAX_BODY:
        raise BridgeError(413, "body_too_large", "본문이 너무 큽니다(최대 %d 바이트)" % MAX_BODY)
    try:
        data = json.loads(body.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise BridgeError(400, "invalid_body", "JSON 을 읽지 못했습니다")
    if not isinstance(data, dict):
        raise BridgeError(400, "invalid_body", "JSON 객체로 보내 주세요")
    return data


def _first(query, key):
    """parse_qs 결과에서 첫 값을 꺼냅니다. dict 에 문자열이 바로 와도 받습니다."""
    value = query.get(key) if isinstance(query, dict) else None
    if isinstance(value, (list, tuple)):
        return str(value[0]) if value else ""
    if value is None:
        return ""
    return str(value)


class BridgeApp:
    """프레임워크에 기대지 않는 공통 처리 — (상태, 헤더 dict, 본문 bytes) 를 돌려줍니다."""

    def __init__(self, store=None):
        self.store = store or BridgeStore()

    # ── 인증 ──────────────────────────────────────────────────────────────
    def _authorize(self, header):
        token = (os.environ.get(TOKEN_ENV) or "").strip()
        if not token:
            return _json_resp(503, {
                "ok": False, "error": "bridge_disabled",
                "message": "JIN_BRIDGE_TOKEN 이 설정되지 않아 요청을 받지 않습니다",
            })
        supplied = ""
        if header:
            parts = str(header).strip().split(None, 1)
            if len(parts) == 2 and parts[0].lower() == "bearer":
                supplied = parts[1].strip()
        if not supplied or not hmac.compare_digest(supplied.encode("utf-8"), token.encode("utf-8")):
            return _json_resp(401, {
                "ok": False, "error": "unauthorized",
                "message": "Authorization: Bearer <JIN_BRIDGE_TOKEN> 이 필요합니다",
            }, {"WWW-Authenticate": "Bearer"})
        return None

    # ── 처리 ──────────────────────────────────────────────────────────────
    def handle(self, method, path, query=None, headers=None, body=b""):
        method = (method or "GET").upper()
        try:
            status, resp_headers, payload = self._dispatch(method, path, query, headers, body or b"")
        except BridgeError as exc:
            status, resp_headers, payload = _json_resp(
                exc.status, {"ok": False, "error": exc.code, "message": exc.message})
        except Exception:                       # noqa: BLE001 — 어떤 예외도 서버를 죽이지 않습니다
            status, resp_headers, payload = _json_resp(500, {
                "ok": False, "error": "server_error", "message": "처리 중 오류가 났습니다"})
        if method == "HEAD":
            payload = b""
        return status, resp_headers, payload

    def _dispatch(self, method, path, query, headers, body):
        path = path or "/"
        if len(path) > 1 and path.endswith("/"):
            path = path.rstrip("/")
        lowered = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        if isinstance(query, str):
            query = parse_qs(query, keep_blank_values=True)
        elif query is None:
            query = {}
        if path == "/health":
            if method not in ("GET", "HEAD"):
                return _json_resp(405, {"ok": False, "error": "method_not_allowed",
                                        "message": "GET 으로 불러 주세요"}, {"Allow": "GET, HEAD"})
            return _json_resp(200, {"ok": True, "service": SERVICE})
        denied = self._authorize(lowered.get("authorization"))
        if denied is not None:
            return denied
        segments = [unquote(s) for s in path.split("/") if s]
        if segments == ["api", "bridge", "tasks"]:
            if method in ("GET", "HEAD"):
                return _json_resp(200, self.list_tasks(query))
            if method == "POST":
                data = _parse_json(body)
                return _json_resp(201, {"ok": True, "task": self.create_task(data)})
            return _json_resp(405, {"ok": False, "error": "method_not_allowed",
                                    "message": "GET · POST 로 불러 주세요"}, {"Allow": "GET, HEAD, POST"})
        if len(segments) == 5 and segments[:3] == ["api", "bridge", "tasks"] and segments[4] == "result":
            if method != "POST":
                return _json_resp(405, {"ok": False, "error": "method_not_allowed",
                                        "message": "POST 로 불러 주세요"}, {"Allow": "POST"})
            data = _parse_json(body)
            return _json_resp(200, {"ok": True, "task": self.update_result(segments[3], data)})
        return _json_resp(404, {"ok": False, "error": "not_found", "message": "없는 경로입니다"})

    # ── 작업 등록 · 조회 · 결과 ─────────────────────────────────────────────
    def create_task(self, data):
        if not isinstance(data, dict):
            raise BridgeError(400, "invalid_body", "JSON 객체로 보내 주세요")
        title = _clean_text(data.get("title"), "title", MAX_TITLE, required=True)
        content = _clean_text(data.get("body"), "body", MAX_TEXT)
        source = _clean_label(data.get("source"), "source", "pickle")
        target = _clean_label(data.get("target"), "target", "pc")
        priority = _clean_priority(data.get("priority"))
        now = _now()
        with self.store._lock:
            doc = self.store.load()
            existing = {t.get("id") for t in doc["tasks"]}
            task_id = "bt-" + uuid.uuid4().hex[:10]
            while task_id in existing:
                task_id = "bt-" + uuid.uuid4().hex[:10]
            task = {
                "id": task_id,
                "title": title,
                "body": content,
                "source": source,
                "target": target,
                "priority": priority,
                "status": "todo",
                "result": "",
                "createdAt": now,
                "updatedAt": now,
                "history": [{"at": now, "status": "todo", "note": "등록"}],
            }
            doc["tasks"].append(task)
            doc["updatedAt"] = now
            self.store.save(doc)
        return copy.deepcopy(task)

    def list_tasks(self, query):
        query = query if isinstance(query, dict) else {}
        statuses = None
        raw_status = _first(query, "status").strip()
        if raw_status:
            statuses = {s.strip().lower() for s in raw_status.split(",") if s.strip()}
            bad = statuses - set(STATUSES)
            if bad:
                raise BridgeError(400, "invalid_status",
                                  "status 는 %s 중 하나여야 합니다" % " · ".join(STATUSES))
        target = _first(query, "target").strip().lower()
        source = _first(query, "source").strip().lower()
        priority = _first(query, "priority").strip().lower()
        limit = None
        raw_limit = _first(query, "limit").strip()
        if raw_limit:
            try:
                limit = int(raw_limit)
            except ValueError:
                raise BridgeError(400, "invalid_limit", "limit 은 1~500 정수여야 합니다")
            if not 1 <= limit <= 500:
                raise BridgeError(400, "invalid_limit", "limit 은 1~500 정수여야 합니다")
        if target and (len(target) > MAX_LABEL):
            raise BridgeError(400, "invalid_target", "target 은 %d자까지입니다" % MAX_LABEL)
        if source and (len(source) > MAX_LABEL):
            raise BridgeError(400, "invalid_source", "source 는 %d자까지입니다" % MAX_LABEL)
        with self.store._lock:
            doc = self.store.load()
        counts = {s: 0 for s in STATUSES}
        for t in doc["tasks"]:
            st = str(t.get("status", "")).lower()
            if st in counts:
                counts[st] += 1
        tasks = list(reversed(doc["tasks"]))     # 최신 등록이 먼저
        if statuses:
            tasks = [t for t in tasks if str(t.get("status", "")).lower() in statuses]
        if target:
            tasks = [t for t in tasks if str(t.get("target", "")).lower() == target]
        if source:
            tasks = [t for t in tasks if str(t.get("source", "")).lower() == source]
        if priority:
            tasks = [t for t in tasks if str(t.get("priority", "")).lower() == priority]
        if limit:
            tasks = tasks[:limit]
        return {
            "ok": True, "service": SERVICE, "count": len(tasks),
            "total": len(doc["tasks"]), "counts": counts, "tasks": copy.deepcopy(tasks),
        }

    def update_result(self, task_id, data):
        if not isinstance(task_id, str) or not TASK_ID_RE.match(task_id):
            raise BridgeError(404, "not_found", "없는 작업입니다")
        if not isinstance(data, dict):
            raise BridgeError(400, "invalid_body", "JSON 객체로 보내 주세요")
        has_status = "status" in data and data.get("status") not in (None, "")
        has_result = "result" in data or "message" in data
        if not has_status and not has_result:
            raise BridgeError(400, "empty_update", "status 또는 result 를 보내 주세요")
        status = _clean_status(data.get("status")) if has_status else None
        text_in = data.get("result") if data.get("result") is not None else data.get("message")
        result_text = _clean_text(text_in, "result", MAX_TEXT) if has_result else None
        now = _now()
        with self.store._lock:
            doc = self.store.load()
            task = next((t for t in doc["tasks"] if t.get("id") == task_id), None)
            if task is None:
                raise BridgeError(404, "not_found", "없는 작업입니다: %s" % task_id)
            if status is not None:
                task["status"] = status
            if result_text is not None:
                task["result"] = result_text
            task["updatedAt"] = now
            history = task.get("history")
            if not isinstance(history, list):
                history = []
            history.append({
                "at": now,
                "status": task.get("status", "todo"),
                "note": (result_text or "")[:200],
            })
            task["history"] = history[-MAX_HISTORY:]
            doc["updatedAt"] = now
            self.store.save(doc)
        return copy.deepcopy(task)


class BridgeASGI:
    """fastapi 가 없는 환경(CI · 표준 라이브러리만 있는 PC)에서도 uvicorn 으로 띄우는 최소 ASGI 앱."""

    def __init__(self, bridge=None):
        self.bridge = bridge or BridgeApp()

    async def __call__(self, scope, receive, send):
        kind = scope.get("type")
        if kind == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
            return
        if kind != "http":
            return
        chunks = []
        size = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            chunk = message.get("body") or b""
            chunks.append(chunk)
            size += len(chunk)
            if not message.get("more_body", False) or size > MAX_BODY:
                break
        body = b"".join(chunks)
        if size > MAX_BODY:
            status, headers, payload = _json_resp(413, {
                "ok": False, "error": "body_too_large",
                "message": "본문이 너무 큽니다(최대 %d 바이트)" % MAX_BODY})
        else:
            raw_headers = {}
            for key, value in scope.get("headers") or []:
                raw_headers[key.decode("latin-1").lower()] = value.decode("latin-1")
            query = (scope.get("query_string") or b"").decode("latin-1")
            status, headers, payload = self.bridge.handle(
                scope.get("method", "GET"), scope.get("path", "/"), query, raw_headers, body)
        await send({
            "type": "http.response.start", "status": status,
            "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers.items()],
        })
        await send({"type": "http.response.body", "body": payload, "more_body": False})


def create_app(store=None):
    """FastAPI 앱을 우선 돌려주고, fastapi 가 없으면 같은 규칙의 ASGI 앱을 돌려줍니다."""
    bridge = BridgeApp(store)
    try:
        from fastapi import FastAPI, Request
        from fastapi.responses import Response
    except Exception:                           # noqa: BLE001 — 미설치 · 깨진 설치는 ASGI 대체로
        return BridgeASGI(bridge)

    def respond(result):
        status, headers, payload = result
        headers = dict(headers)
        media = headers.pop("Content-Type", "application/json; charset=utf-8")
        return Response(content=payload, status_code=status, headers=headers, media_type=media)

    api = FastAPI(
        title="Jin 업무 연동 브리지", version=VERSION,
        docs_url=None, redoc_url=None, openapi_url=None,   # 문서 화면은 인증 없이 열리므로 끕니다
    )

    @api.get("/health")
    async def health(request: Request):
        return respond(bridge.handle("GET", "/health"))

    @api.api_route("/{full_path:path}",
                   methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
    async def catch_all(full_path: str, request: Request):
        body = await request.body()
        if len(body) > MAX_BODY:
            return respond(_json_resp(413, {
                "ok": False, "error": "body_too_large",
                "message": "본문이 너무 큽니다(최대 %d 바이트)" % MAX_BODY}))
        return respond(bridge.handle(request.method, request.url.path, request.url.query,
                                     dict(request.headers), body))

    return api


def make_http_handler(bridge=None):
    """표준 라이브러리 http.server 용 핸들러 — 의존성 없이 바로 띄울 때 씁니다."""
    bridge = bridge or BridgeApp()

    class Handler(BaseHTTPRequestHandler):
        server_version = "JinBridge/" + VERSION

        def _serve(self):
            parts = urlsplit(self.path)
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                status, headers, payload = _json_resp(413, {
                    "ok": False, "error": "body_too_large",
                    "message": "본문이 너무 큽니다(최대 %d 바이트)" % MAX_BODY})
                self.close_connection = True
            else:
                body = self.rfile.read(length) if length else b""
                status, headers, payload = bridge.handle(
                    self.command, parts.path, parts.query, dict(self.headers.items()), body)
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            if payload:
                self.wfile.write(payload)

        do_GET = _serve
        do_HEAD = _serve
        do_POST = _serve
        do_PUT = _serve
        do_PATCH = _serve
        do_DELETE = _serve
        do_OPTIONS = _serve

        def log_message(self, fmt, *args):      # noqa: A003 — 표준 시그니처
            if os.environ.get("JIN_BRIDGE_LOG"):
                sys.stderr.write("[bridge] %s\n" % (fmt % args))

    return Handler


def serve_http(host="127.0.0.1", port=8787, bridge=None):
    """의존성 없는 HTTP 서버. host 기본값은 127.0.0.1 이라 PC 바깥에서는 안 보입니다."""
    server = ThreadingHTTPServer((host, int(port)), make_http_handler(bridge))
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="Jin FastAPI 업무 연동 브리지 (초안)")
    parser.add_argument("--host", default="127.0.0.1", help="기본 127.0.0.1 — 바깥에 직접 열지 마세요")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--data", default="", help="작업 저장 파일 경로(기본 data/bridge_tasks.json)")
    parser.add_argument("--server", choices=("auto", "stdlib", "uvicorn"), default="auto")
    args = parser.parse_args(argv)
    if args.data:
        os.environ[DATA_ENV] = args.data
    token = (os.environ.get(TOKEN_ENV) or "").strip()
    if not token:
        sys.stderr.write("경고: %s 이 없습니다. /health 를 뺀 모든 요청이 503 으로 거절됩니다.\n" % TOKEN_ENV)
    elif len(token) < 16:
        sys.stderr.write("경고: %s 이 짧습니다. 16자 이상의 무작위 값을 권합니다.\n" % TOKEN_ENV)
    use_uvicorn = args.server == "uvicorn"
    if args.server == "auto":
        try:
            import uvicorn  # noqa: F401
            import fastapi  # noqa: F401
            use_uvicorn = True
        except Exception:                       # noqa: BLE001
            use_uvicorn = False
    if use_uvicorn:
        import uvicorn
        uvicorn.run(create_app(), host=args.host, port=args.port, log_level="info")
        return 0
    sys.stdout.write("jin-bridge http://%s:%d (표준 라이브러리 서버)\n" % (args.host, args.port))
    sys.stdout.flush()
    serve_http(args.host, args.port)
    return 0


app = create_app()

if __name__ == "__main__":
    raise SystemExit(main())
