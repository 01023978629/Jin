#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""만물인테리어 24시 AI 운영 허브 — 로컬 백엔드 (server.py)

표준 라이브러리만으로 도는 HTTP + API 서버입니다. 외부 패키지를 설치하지 않아도
Python 3 하나로 바로 뜹니다.

    python3 server.py --port 8765          # macOS · Linux
    start_jin.bat                          # Windows (더블클릭)
    python server.py --port 8765 --open    # 뜨자마자 브라우저까지 열기

하는 일
  · 정적 파일(index.html · app.js · styles.css · data/...)을 그대로 서빙합니다.
  · GET  /api/health          서버 상태 · 모드 · 마지막 동기화 · 큐/로그 건수
  · POST /api/sync            collect_live_sources.py → build_live_state.py 를 실제로 돌려
                              data/live-state.json 을 새로 만듭니다. 원천(sources/)이 없거나
                              빌드가 실패하면 기존 파일을 지우지 않고 안전하게 폴백합니다.
  · GET  /api/runtime         브라우저에서 내린 지시 큐 · 승인 결정 · 설정 · 체크리스트
  · POST /api/runtime         위 상태를 data/runtime-state.json 에 영속 저장 (병합)
  · POST /api/actions/command 대표님 작업 지시를 data/command-queue.json 에 기록
  · POST /api/actions/decision 승인/보류/재시도 결정을 기록
  · GET  /api/logs            최근 백엔드 실행 로그 (data/server-logs.json)

원칙
  · sources/ 에는 동·호수·고객 이름이 들어갈 수 있어 **절대 서빙하지 않습니다.**
  · 런타임 파일(runtime-state.json · command-queue.json · server-logs.json)은 Git에 올리지 않습니다.
    (.gitignore 참고 — 서버가 없으면 화면은 지금처럼 localStorage 로 계속 동작합니다.)
  · 서버는 기본으로 127.0.0.1 에만 열립니다. 같은 와이파이에 공개하려면 --host 0.0.0.0 을 직접 주세요.
"""

import argparse
import json
import mimetypes
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
SCRIPTS = ROOT / "scripts"
SOURCES = ROOT / "sources"

LIVE_FILE = DATA / "live-state.json"
LIVE_NEXT = DATA / ".live-state.next.json"
RUNTIME_FILE = DATA / "runtime-state.json"
QUEUE_FILE = DATA / "command-queue.json"
LOGS_FILE = DATA / "server-logs.json"

SERVER_NAME = "jin-local-backend"
SERVER_VERSION = "1.0"
MODE = "local-backend"
MAX_BODY = 2 * 1024 * 1024          # 2MB — 브라우저 상태 한 덩어리면 충분합니다
LOG_KEEP = 200
RUNTIME_KEEP = 200

# sources/ 안에서 '원천이 있다'고 볼 파일들 (build_live_state.py 가 읽는 것)
SOURCE_MARKERS = [
    "calendar.json",
    "weather.json",
    "github.json",
    "drive/ledger.json",
    "drive/state.json",
    "postings.md",
    "drive/worklog.csv",
]

# 서빙을 막는 경로 — 개인정보가 들어갈 수 있는 원천과 숨김 파일
DENY_TOP = {"sources"}
DENY_NAMES = {".live-deny.txt", "server-logs.json", "runtime-state.json", "command-queue.json"}

STATE_LOCK = threading.RLock()          # 파일 읽기/쓰기 직렬화
SYNC_LOCK = threading.Lock()            # 동기화는 한 번에 하나
SYNC_STATE = {"running": False, "last": None, "startedAt": ""}
STARTED_AT = datetime.now(KST)


# ── 공통 ────────────────────────────────────────────────────────────────────
def now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


def hhmm():
    return datetime.now(KST).strftime("%H:%M")


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception:                                   # noqa: BLE001
        return default


def write_json(path, obj):
    """임시 파일에 쓴 뒤 바꿔치기 — 쓰다 죽어도 원본이 깨지지 않습니다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


RUNTIME_SIG = {"sig": None}       # 같은 상태를 반복 저장할 때 로그가 쌓이지 않도록


def add_log(kind, message, detail="", ok=True, ms=None):
    """실행 로그 한 줄. 화면의 '실행 로그' 패널이 이 파일을 읽습니다."""
    detail = " ".join(str(detail or "").split())[:180]
    entry = {"at": now_iso(), "kind": kind, "message": message, "detail": detail, "ok": bool(ok)}
    if ms is not None:
        entry["ms"] = int(ms)
    with STATE_LOCK:
        doc = read_json(LOGS_FILE, {"schema": "jin-server-logs/1", "logs": []})
        logs = doc.get("logs") if isinstance(doc.get("logs"), list) else []
        logs.insert(0, entry)
        doc = {"schema": "jin-server-logs/1", "updatedAt": now_iso(), "logs": logs[:LOG_KEEP]}
        write_json(LOGS_FILE, doc)
    tail = (" · " + detail) if detail else ""
    print("[%s] %-8s %s%s" % (entry["at"][11:], kind, message, tail), flush=True)
    return entry


def runtime_default():
    return {
        "schema": "jin-runtime/1",
        "savedAt": "",
        "orders": [],
        "decisions": [],
        "checklist": {},
        "settings": {},
        "ui": {},
        "note": "브라우저에서 내린 작업 지시·승인·설정·체크를 서버에 두는 파일입니다. Git에 올리지 않습니다.",
    }


def load_runtime():
    with STATE_LOCK:
        doc = read_json(RUNTIME_FILE, None)
        if not isinstance(doc, dict):
            doc = runtime_default()
        base = runtime_default()
        base.update({k: v for k, v in doc.items() if k in base})
        if not isinstance(base["orders"], list):
            base["orders"] = []
        if not isinstance(base["decisions"], list):
            base["decisions"] = []
        if not isinstance(base["checklist"], dict):
            base["checklist"] = {}
        if not isinstance(base["settings"], dict):
            base["settings"] = {}
        if not isinstance(base["ui"], dict):
            base["ui"] = {}
        return base


def queue_doc():
    with STATE_LOCK:
        doc = read_json(QUEUE_FILE, None)
        if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
            doc = {"schema": "jin-command-queue/1", "updatedAt": "", "items": []}
        return doc


def live_meta():
    """data/live-state.json 의 live 블록과 파일 시각."""
    doc = read_json(LIVE_FILE, None)
    if not isinstance(doc, dict):
        return {"generatedAt": "", "generatedLabel": "", "exists": False}
    live = doc.get("live") or {}
    try:
        mtime = datetime.fromtimestamp(LIVE_FILE.stat().st_mtime, KST).isoformat(timespec="seconds")
    except OSError:
        mtime = ""
    return {
        "generatedAt": live.get("generatedAt", ""),
        "generatedLabel": live.get("generatedLabel", ""),
        "fileAt": mtime,
        "exists": True,
        "counts": {
            "cases": len(doc.get("cases") or []),
            "outputs": len(doc.get("outputs") or []),
            "approvals": len(doc.get("approvals") or []),
            "loops": len(doc.get("loops") or {}),
            "teams": len(doc.get("teams") or []),
        },
    }


def sources_summary():
    found = []
    for rel in SOURCE_MARKERS:
        p = SOURCES / rel
        if p.exists():
            found.append({"path": rel, "bytes": p.stat().st_size,
                          "at": datetime.fromtimestamp(p.stat().st_mtime, KST).isoformat(timespec="minutes")})
    return found


def run_cmd(args, timeout=240):
    t0 = time.time()
    try:
        p = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
    except FileNotFoundError as e:
        return False, "", "실행 파일을 찾지 못했습니다: %s" % e, round((time.time() - t0) * 1000)
    except subprocess.TimeoutExpired:
        return False, "", "%d초 안에 끝나지 않았습니다" % timeout, round((time.time() - t0) * 1000)
    except Exception as e:                              # noqa: BLE001
        return False, "", str(e), round((time.time() - t0) * 1000)
    out = (p.stdout or "").strip()
    err = (p.stderr or "").strip()
    return p.returncode == 0, out, err, round((time.time() - t0) * 1000)


def tail(text, n=600):
    text = (text or "").strip()
    return text[-n:] if len(text) > n else text


# ── 동기화 ──────────────────────────────────────────────────────────────────
def do_sync(days=14, quick=False):
    """원천 수집 → LIVE 상태 생성. 실패해도 기존 live-state.json 은 그대로 둡니다."""
    started = time.time()
    steps = []

    if not quick:
        add_log("sync", "원천 수집 시작", "collect_live_sources.py --days %d" % days)
        ok, out, err, ms = run_cmd(
            [sys.executable, str(SCRIPTS / "collect_live_sources.py"), "--out", "sources", "--days", str(days)],
            timeout=300)
        steps.append({"step": "collect", "ok": ok, "ms": ms, "out": tail(out, 400), "err": tail(err, 400)})
        saved = len([l for l in out.splitlines() if l.strip().startswith("saved")])
        failed = len([l for l in out.splitlines() if l.strip().startswith("!")])
        detail = ("원천 %d개 저장" % saved) if saved else ""
        if failed:
            detail = (detail + " · " if detail else "") + "건너뜀 %d개" % failed
        add_log("sync", "원천 수집 " + ("완료" if ok else "경고 있음"),
                detail or tail(out, 120) or tail(err, 120), ok=ok, ms=ms)

    found = sources_summary()
    if not found:
        # 원천이 하나도 없으면 다시 만들지 않습니다 — 화면 데이터를 나쁘게 덮어쓰지 않으려는 안전장치.
        msg = "원천 자료(sources/)가 없어 기존 data/live-state.json 을 그대로 둡니다"
        add_log("sync", "동기화 건너뜀 · 안전 폴백", msg, ok=True, ms=round((time.time() - started) * 1000))
        return {
            "ok": True,
            "fallback": True,
            "reason": "sources_missing",
            "message": msg,
            "steps": steps,
            "sources": [],
            "live": live_meta(),
            "elapsedMs": round((time.time() - started) * 1000),
        }

    add_log("sync", "LIVE 상태 생성 시작", "build_live_state.py → data/live-state.json")
    try:
        if LIVE_NEXT.exists():
            LIVE_NEXT.unlink()
    except OSError:
        pass
    ok, out, err, ms = run_cmd(
        [sys.executable, str(SCRIPTS / "build_live_state.py"),
         "--sources", "sources", "--out", str(LIVE_NEXT.relative_to(ROOT))],
        timeout=180)
    steps.append({"step": "build", "ok": ok, "ms": ms, "out": tail(out, 400), "err": tail(err, 400)})

    if not ok:
        try:
            if LIVE_NEXT.exists():
                LIVE_NEXT.unlink()
        except OSError:
            pass
        msg = "LIVE 상태 생성에 실패해 기존 파일을 그대로 둡니다"
        add_log("sync", "동기화 실패 · 안전 폴백", tail(err, 400) or tail(out, 400) or msg, ok=False, ms=ms)
        return {
            "ok": False,
            "fallback": True,
            "reason": "build_failed",
            "message": msg,
            "steps": steps,
            "sources": found,
            "live": live_meta(),
            "elapsedMs": round((time.time() - started) * 1000),
        }

    # 새 파일 검증 — 형식이 어긋나면 바꿔치기하지 않습니다.
    new_doc = read_json(LIVE_NEXT, None)
    if not isinstance(new_doc, dict) or not all(k in new_doc for k in ("loops", "teams", "settings")):
        try:
            LIVE_NEXT.unlink()
        except OSError:
            pass
        msg = "새 LIVE 파일의 형식이 맞지 않아 기존 파일을 그대로 둡니다"
        add_log("sync", "동기화 중단 · 형식 오류", msg, ok=False, ms=ms)
        return {
            "ok": False,
            "fallback": True,
            "reason": "invalid_state",
            "message": msg,
            "steps": steps,
            "sources": found,
            "live": live_meta(),
            "elapsedMs": round((time.time() - started) * 1000),
        }

    os.replace(LIVE_NEXT, LIVE_FILE)
    meta = live_meta()
    label = meta.get("generatedLabel") or hhmm()
    add_log("sync", "동기화 완료 · " + label,
            "사례 %s · 결과물 %s · 루프 %s일" % (
                (meta.get("counts") or {}).get("cases", 0),
                (meta.get("counts") or {}).get("outputs", 0),
                (meta.get("counts") or {}).get("loops", 0)),
            ok=True, ms=round((time.time() - started) * 1000))
    return {
        "ok": True,
        "fallback": False,
        "message": "최신 데이터로 동기화했어요",
        "steps": steps,
        "sources": found,
        "live": meta,
        "elapsedMs": round((time.time() - started) * 1000),
    }


# ── HTTP ────────────────────────────────────────────────────────────────────
MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "JinLocalBackend/" + SERVER_VERSION
    protocol_version = "HTTP/1.1"

    # 로그를 우리 형식으로 짧게
    def log_message(self, fmt, *args):                  # noqa: A003
        sys.stderr.write("  · %s %s\n" % (self.address_string(), fmt % args))

    # ── 응답 도우미 ──
    def _send(self, status, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _json(self, obj, status=200):
        self._send(status, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _err(self, status, code, message, extra=None):
        body = {"ok": False, "error": code, "message": message}
        if extra:
            body.update(extra)
        self._json(body, status)

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            return {}
        if n > MAX_BODY:
            raise ValueError("본문이 너무 큽니다")
        raw = self.rfile.read(n)
        if not raw.strip():
            return {}
        doc = json.loads(raw.decode("utf-8"))
        if not isinstance(doc, dict):
            raise ValueError("JSON 객체가 아닙니다")
        return doc

    # ── 라우팅 ──
    def do_GET(self):
        try:
            self._route("GET")
        except Exception:                                # noqa: BLE001
            traceback.print_exc()
            self._err(500, "server_error", "서버에서 예상하지 못한 오류가 났습니다")

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        try:
            self._route("POST")
        except ValueError as e:
            self._err(400, "invalid_body", str(e))
        except Exception:                                # noqa: BLE001
            traceback.print_exc()
            self._err(500, "server_error", "서버에서 예상하지 못한 오류가 났습니다")

    def _route(self, method):
        parts = urlsplit(self.path)
        path = unquote(parts.path)
        query = parse_qs(parts.query)

        if path == "/api/health":
            return self._api_health()
        if path == "/api/sync" and method == "POST":
            return self._api_sync(query)
        if path == "/api/sync":
            return self._err(405, "method_not_allowed", "POST 로 불러 주세요")
        if path == "/api/runtime":
            return self._api_runtime(method)
        if path == "/api/actions/command" and method == "POST":
            return self._api_command()
        if path == "/api/actions/decision" and method == "POST":
            return self._api_decision()
        if path == "/api/logs":
            return self._api_logs(query)
        if path.startswith("/api/"):
            return self._err(404, "not_found", "없는 API 입니다: " + path)

        if method != "GET" and method != "HEAD":
            return self._err(405, "method_not_allowed", "정적 파일은 GET 만 됩니다")
        return self._static(path)

    # ── API ──
    def _api_health(self):
        rt = load_runtime()
        q = queue_doc()
        logs = read_json(LOGS_FILE, {"logs": []}).get("logs") or []
        meta = live_meta()
        self._json({
            "ok": True,
            "mode": MODE,
            "server": SERVER_NAME,
            "version": SERVER_VERSION,
            "python": sys.version.split()[0],
            "host": socket.gethostname(),
            "port": self.server.server_address[1],
            "startedAt": STARTED_AT.isoformat(timespec="seconds"),
            "uptimeSec": int((datetime.now(KST) - STARTED_AT).total_seconds()),
            "syncing": SYNC_STATE["running"],
            "lastSync": SYNC_STATE["last"],
            "live": meta,
            "counts": {
                "queue": len(q.get("items") or []),
                "orders": len(rt["orders"]),
                "decisions": len(rt["decisions"]),
                "logs": len(logs),
            },
            "runtimeSavedAt": rt.get("savedAt", ""),
            "sources": sources_summary(),
            "root": str(ROOT),
        })

    def _api_sync(self, query):
        if not SYNC_LOCK.acquire(blocking=False):
            return self._json({
                "ok": False, "error": "sync_in_progress",
                "message": "지금 동기화가 돌고 있습니다. 끝나면 다시 눌러 주세요.",
                "lastSync": SYNC_STATE["last"],
            }, 409)
        try:
            SYNC_STATE["running"] = True
            SYNC_STATE["startedAt"] = now_iso()
            days = 14
            try:
                if query.get("days"):
                    days = max(1, min(60, int(query["days"][0])))
            except (ValueError, IndexError):
                days = 14
            quick = (query.get("quick", [""])[0] in ("1", "true", "yes"))
            result = do_sync(days=days, quick=quick)
            SYNC_STATE["last"] = {
                "at": now_iso(),
                "ok": bool(result.get("ok")),
                "fallback": bool(result.get("fallback")),
                "message": result.get("message", ""),
                "label": (result.get("live") or {}).get("generatedLabel", ""),
                "elapsedMs": result.get("elapsedMs", 0),
            }
            result["lastSync"] = SYNC_STATE["last"]
            result["logs"] = (read_json(LOGS_FILE, {"logs": []}).get("logs") or [])[:8]
            return self._json(result, 200 if result.get("ok") else 502)
        finally:
            SYNC_STATE["running"] = False
            SYNC_LOCK.release()

    def _api_runtime(self, method):
        if method == "GET":
            rt = load_runtime()
            return self._json({"ok": True, "runtime": rt,
                               "logs": (read_json(LOGS_FILE, {"logs": []}).get("logs") or [])[:8]})
        try:
            body = self._body()
        except ValueError as e:
            return self._err(400, "invalid_body", str(e))

        with STATE_LOCK:
            rt = load_runtime()
            if isinstance(body.get("orders"), list):
                rt["orders"] = body["orders"][:RUNTIME_KEEP]
            if isinstance(body.get("decisions"), list):
                seen = {d.get("id") for d in rt["decisions"] if isinstance(d, dict)}
                merged = [d for d in body["decisions"] if isinstance(d, dict) and d.get("id") not in seen]
                rt["decisions"] = (merged + rt["decisions"])[:RUNTIME_KEEP]
            if isinstance(body.get("checklist"), dict):
                rt["checklist"].update({k: bool(v) for k, v in body["checklist"].items()})
            if isinstance(body.get("settings"), dict):
                for k, v in body["settings"].items():
                    if k == "limit" and isinstance(v, dict) and isinstance(rt["settings"].get("limit"), dict):
                        rt["settings"]["limit"].update(v)
                    else:
                        rt["settings"][k] = v
            if isinstance(body.get("ui"), dict):
                rt["ui"].update(body["ui"])
            if isinstance(body.get("note"), str):
                rt["note"] = body["note"][:400]
            rt["savedAt"] = now_iso()
            write_json(RUNTIME_FILE, rt)

        # 내용이 실제로 바뀔 때만 로그 한 줄 (같은 상태를 반복 저장하면 로그가 지저분해집니다)
        st = rt.get("settings") or {}
        sig = (len(rt["orders"]), len(rt["decisions"]),
               sum(1 for v in rt["checklist"].values() if v),
               len(st.get("phrases") or []),
               repr([(a.get("id"), a.get("mode")) for a in (st.get("autonomy") or [])]),
               (st.get("limit") or {}).get("threshold"),
               st.get("contact"))
        if sig != RUNTIME_SIG["sig"]:
            RUNTIME_SIG["sig"] = sig
            add_log("runtime", "화면 상태 저장",
                    "지시 %d · 결정 %d · 체크 %d" % (len(rt["orders"]), len(rt["decisions"]),
                                                  sum(1 for v in rt["checklist"].values() if v)))
        self._json({"ok": True, "savedAt": rt["savedAt"], "runtime": rt})

    def _api_command(self):
        try:
            body = self._body()
        except ValueError as e:
            return self._err(400, "invalid_body", str(e))
        text = str(body.get("text") or "").strip()
        if not text:
            return self._err(400, "empty_text", "지시할 내용이 비어 있습니다")
        item = {
            "id": str(body.get("id") or ("c%d" % int(time.time() * 1000))),
            "at": now_iso(),
            "text": text[:500],
            "team": str(body.get("team") or "auto")[:40],
            "who": str(body.get("who") or "")[:60],
            "source": str(body.get("source") or "ui")[:40],
            "status": "queued",
        }
        with STATE_LOCK:
            doc = queue_doc()
            doc["items"] = ([item] + [i for i in doc["items"] if i.get("id") != item["id"]])[:RUNTIME_KEEP]
            doc["updatedAt"] = item["at"]
            write_json(QUEUE_FILE, doc)
            rt = load_runtime()
            order = {"id": item["id"], "at": item["at"][11:16], "text": item["text"],
                     "team": item["team"], "who": item["who"], "status": "queued", "origin": "rep"}
            rt["orders"] = ([order] + [o for o in rt["orders"] if o.get("id") != order["id"]])[:RUNTIME_KEEP]
            rt["savedAt"] = item["at"]
            write_json(RUNTIME_FILE, rt)
            total = len(doc["items"])

        add_log("command", "작업 지시 접수 · " + (item["who"] or item["team"]), item["text"])
        self._json({
            "ok": True,
            "item": item,
            "queueCount": total,
            "message": "서버에 지시를 저장했어요",
            "logs": (read_json(LOGS_FILE, {"logs": []}).get("logs") or [])[:8],
        })

    def _api_decision(self):
        try:
            body = self._body()
        except ValueError as e:
            return self._err(400, "invalid_body", str(e))
        action = str(body.get("action") or "").strip()
        if action not in ("approve", "hold", "retry", "restore"):
            return self._err(400, "bad_action", "action 은 approve · hold · retry · restore 중 하나입니다")
        target = str(body.get("targetId") or body.get("id") or "").strip()
        if not target:
            return self._err(400, "missing_target", "targetId 가 필요합니다")
        entry = {
            "id": "%s-%s" % (target, int(time.time() * 1000)),
            "targetId": target,
            "action": action,
            "title": str(body.get("title") or "")[:200],
            "kind": str(body.get("kind") or "")[:40],
            "at": now_iso(),
            "source": str(body.get("source") or "ui")[:40],
        }
        with STATE_LOCK:
            rt = load_runtime()
            rt["decisions"] = ([entry] + rt["decisions"])[:RUNTIME_KEEP]
            rt["savedAt"] = entry["at"]
            write_json(RUNTIME_FILE, rt)
            total = len(rt["decisions"])

        label = {"approve": "승인", "hold": "보류", "retry": "재시도", "restore": "다시 올림"}[action]
        add_log("decision", "대표 결정 · " + label, entry["title"] or target)
        self._json({
            "ok": True,
            "entry": entry,
            "decisionCount": total,
            "message": "서버에 결정을 기록했어요",
            "logs": (read_json(LOGS_FILE, {"logs": []}).get("logs") or [])[:8],
        })

    def _api_logs(self, query):
        try:
            limit = max(1, min(LOG_KEEP, int((query.get("limit") or ["40"])[0])))
        except (ValueError, IndexError):
            limit = 40
        doc = read_json(LOGS_FILE, {"logs": []})
        logs = (doc.get("logs") or [])[:limit]
        self._json({"ok": True, "logs": logs, "total": len(doc.get("logs") or []),
                    "updatedAt": doc.get("updatedAt", "")})

    # ── 정적 파일 ──
    def _static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        rel = path.lstrip("/")
        if ".." in Path(rel).parts:
            return self._err(403, "forbidden", "허용되지 않은 경로입니다")
        parts = Path(rel).parts
        if parts and parts[0] in DENY_TOP:
            return self._err(403, "forbidden", "원천 자료(sources/)는 서버가 내보내지 않습니다")
        if any(p.startswith(".") for p in parts) or (parts and parts[-1] in DENY_NAMES):
            return self._err(404, "not_found", "없는 파일입니다")

        target = (ROOT / rel).resolve()
        try:
            target.relative_to(ROOT)
        except ValueError:
            return self._err(403, "forbidden", "허용되지 않은 경로입니다")
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            return self._err(404, "not_found", "없는 파일입니다: " + rel)

        ctype = MIME.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        try:
            body = target.read_bytes()
        except OSError:
            return self._err(500, "read_error", "파일을 읽지 못했습니다")

        # 이 페이지는 server.py 가 직접 내보낸다는 표시. 화면(app.js)은 이 표시가 있을 때만
        # /api/health 를 확인하고, 정적 호스팅(GitHub Pages 등)에서는 404 없이 바로 정적 모드로 갑니다.
        if target.name == "index.html":
            text = body.decode("utf-8", "replace")
            if 'name="jin-backend"' not in text:
                text = text.replace("<head>", '<head>\n<meta name="jin-backend" content="%s" />' % MODE, 1)
            body = text.encode("utf-8")

        self._send(200, body, ctype)


# ── 시작 ────────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser(description="만물인테리어 24시 AI 운영 허브 — 로컬 백엔드")
    ap.add_argument("--host", default="127.0.0.1", help="기본 127.0.0.1 (이 PC에서만). 와이파이 공개는 0.0.0.0")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--open", action="store_true", help="서버가 뜨면 브라우저를 엽니다")
    ap.add_argument("--quiet", action="store_true", help="요청 로그를 줄입니다")
    args = ap.parse_args()

    for p in (RUNTIME_FILE, QUEUE_FILE, LOGS_FILE):
        if not p.exists():
            if p is RUNTIME_FILE:
                write_json(p, runtime_default())
            elif p is QUEUE_FILE:
                write_json(p, {"schema": "jin-command-queue/1", "updatedAt": "", "items": []})
            else:
                write_json(p, {"schema": "jin-server-logs/1", "updatedAt": "", "logs": []})

    try:
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        print("\n포트 %d 를 열지 못했습니다: %s" % (args.port, e))
        print("이미 서버가 떠 있거나 다른 프로그램이 쓰고 있습니다. --port 8766 처럼 다른 번호로 열어 보세요.\n")
        return 1

    httpd.daemon_threads = True
    url = "http://%s:%d/" % ("127.0.0.1" if args.host in ("0.0.0.0", "") else args.host, args.port)

    add_log("server", "서버 시작", "%s · Python %s" % (url, sys.version.split()[0]))
    print("""
  만물인테리어 24시 AI 운영 허브 — 로컬 백엔드
  ────────────────────────────────────────────────
  주소      %s
  폴더      %s
  모드      %s
  동기화    POST %sapi/sync
  상태 확인 GET  %sapi/health
  ────────────────────────────────────────────────
  끄려면 이 창에서 Ctrl+C
""" % (url, ROOT, MODE, url, url), flush=True)

    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n서버를 끕니다…", flush=True)
    finally:
        httpd.server_close()
        add_log("server", "서버 종료", "Ctrl+C")
    return 0


if __name__ == "__main__":
    sys.exit(main())
