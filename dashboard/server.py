"""지역 웹 대시보드 + REST API.

파이썬 표준 라이브러리 ``http.server`` 만 씁니다. 기본값은 ``127.0.0.1:8787`` 이고,
바깥에서 접속할 수 없도록 루프백에만 바인딩합니다.

    python scripts/run_dashboard.py
    python scripts/run_dashboard.py --port 8788 --open

API (모두 JSON):

- ``GET  /api/summary``            요약 카드 + 최근 실행 + 오늘 사용량
- ``GET  /api/runs?limit=20``      실행 목록
- ``GET  /api/runs/<id>``          실행 하나 + 단계 + 지적 사항
- ``GET  /api/findings?limit=50``  최근 지적 사항
- ``GET  /api/sites`` ``/api/cases``  현장·사례
- ``GET  /api/alerts?status=open`` 알림 큐
- ``GET  /api/pipelines``          pipelines/ 템플릿과 단계
- ``GET  /api/usage``              오늘 모델 호출 사용량
- ``GET  /api/report?run_id=7``    실행 보고서 (JSON, ``&format=md`` 면 Markdown)
- ``POST /api/run``                파이프라인 실행 {"pipeline": "site-qa-check.json"}
- ``POST /api/stale``              오래된 실행 정리 {"minutes": 180}
- ``POST /api/alerts/<id>/ack``    알림 확인 처리
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import parse_qs, urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db, pipeline, report  # noqa: E402

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
INDEX_PATH = Path(__file__).resolve().parent / "index.html"
MAX_BODY = 1_000_000
LOCK = threading.Lock()


class DashboardError(ValueError):
    """요청이 잘못됐을 때 (400 으로 응답)."""


def resolve_pipeline(name: str, pipelines_dir: Path) -> Path:
    """파이프라인 폴더 안의 파일만 허용합니다 (경로 탈출 방지)."""
    raw = str(name or "").strip()
    if not raw:
        raise DashboardError("pipeline 값이 필요합니다")
    candidate = (pipelines_dir / Path(raw).name).resolve()
    root = pipelines_dir.resolve()
    if candidate.parent != root:
        raise DashboardError(f"파이프라인 폴더 밖은 실행할 수 없습니다: {raw}")
    if candidate.suffix.lower() not in (".json", ".yaml", ".yml"):
        raise DashboardError("파이프라인 파일은 .json/.yaml/.yml 이어야 합니다")
    if not candidate.is_file():
        raise DashboardError(f"파이프라인 파일이 없습니다: {candidate.name}")
    return candidate


def spawn_pipeline(path: Path, db_path: Path) -> int:
    """파이프라인을 백그라운드에서 시작하고 PID 를 돌려줍니다."""
    log_dir = db_path.parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"dashboard-run-{datetime.now():%Y%m%d-%H%M%S}.log"
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    command = [
        sys.executable,
        str(REPO_ROOT / "scripts" / "run_pipeline.py"),
        "run",
        str(path),
        "--db",
        str(db_path),
    ]
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with log_file.open("ab") as handle:
        proc = subprocess.Popen(
            command,
            cwd=str(REPO_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            **kwargs,
        )
    return int(proc.pid)


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "woocheol-dashboard/1.0"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------ 라우팅

    def do_GET(self) -> None:  # noqa: N802 (http.server 규약)
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
        try:
            if method == "GET" and path in ("/", "/index.html"):
                self._serve_index()
                return
            if method == "POST":
                payload = self._read_json()
                self._route_post(path, payload)
                return
            if method == "GET":
                self._route_get(path, query)
                return
            self._error(405, "지원하지 않는 메서드입니다")
        except DashboardError as exc:
            self._error(400, str(exc))
        except Exception as exc:  # noqa: BLE001 - 대시보드가 죽지 않게 JSON 으로 알립니다
            self._error(500, f"{type(exc).__name__}: {exc}")

    def _route_get(self, path: str, query: Mapping[str, str]) -> None:
        if path == "/api/health":
            self._json({"ok": True, "app": "woocheol-dashboard", "version": "1.0"})
            return
        if path == "/api/summary":
            self._with_db(self._summary)
            return
        if path == "/api/runs":
            limit = _int(query.get("limit"), 20, minimum=1, maximum=200)
            kind = query.get("kind") or None
            self._with_db(lambda conn: self._json(
                {"runs": db.recent_runs(conn, limit=limit, kind=kind)}
            ))
            return
        if path.startswith("/api/runs/"):
            run_id = _int(path.rsplit("/", 1)[-1], None)
            if run_id is None:
                raise DashboardError("run id 가 올바르지 않습니다")
            self._with_db(lambda conn: self._run_detail(conn, run_id))
            return
        if path == "/api/findings":
            limit = _int(query.get("limit"), 50, minimum=1, maximum=500)
            severity = query.get("severity") or None
            self._with_db(lambda conn: self._json(
                {"findings": db.recent_findings(conn, limit=limit, severity=severity)}
            ))
            return
        if path == "/api/sites":
            limit = _int(query.get("limit"), 200, minimum=1, maximum=1000)
            self._with_db(lambda conn: self._json({"sites": db.list_sites(conn, limit=limit)}))
            return
        if path == "/api/cases":
            limit = _int(query.get("limit"), 200, minimum=1, maximum=1000)
            site_key = query.get("site_key") or None
            self._with_db(lambda conn: self._json(
                {"cases": db.list_cases(conn, limit=limit, site_key=site_key)}
            ))
            return
        if path == "/api/alerts":
            status = None if query.get("status") == "all" else (query.get("status") or "open")
            limit = _int(query.get("limit"), 50, minimum=1, maximum=500)
            self._with_db(lambda conn: self._json(
                {"alerts": db.list_alerts(conn, limit=limit, status=status)}
            ))
            return
        if path == "/api/pipelines":
            self._json({"pipelines": pipeline.list_pipelines(self.server.pipelines_dir)})  # type: ignore[attr-defined]
            return
        if path == "/api/usage":
            budget = _int(query.get("budget"), int(os.environ.get("WOOCHEOL_USAGE_BUDGET", pipeline.DEFAULT_USAGE_BUDGET)), minimum=1)
            max_pct = float(os.environ.get("WOOCHEOL_MAX_USAGE_PCT", pipeline.DEFAULT_MAX_USAGE_PCT))
            self._with_db(lambda conn: self._json(
                {**db.usage_today(conn, budget=budget), "max_usage_pct": max_pct}
            ))
            return
        if path == "/api/report":
            run_id = _int(query.get("run_id"), None)
            if run_id is None:
                raise DashboardError("run_id 가 필요합니다")
            self._with_db(lambda conn: self._report(conn, run_id, query.get("format", "json")))
            return
        self._error(404, "없는 주소입니다")

    def _route_post(self, path: str, payload: Mapping[str, Any]) -> None:
        if path == "/api/run":
            name = str(payload.get("pipeline") or "")
            target = resolve_pipeline(name, self.server.pipelines_dir)  # type: ignore[attr-defined]
            launcher: Callable[[Path, Path], int] = self.server.launcher  # type: ignore[attr-defined]
            with LOCK:
                pid = launcher(target, self.server.db_path)  # type: ignore[attr-defined]
            self._json({"ok": True, "pipeline": target.name, "pid": pid}, status=202)
            return
        if path == "/api/stale":
            minutes = _int(payload.get("minutes"), 180, minimum=1, maximum=100000)
            self._with_db(lambda conn: self._json(
                {"closed": db.close_stale(conn, minutes=minutes)}
            ))
            return
        if path.startswith("/api/alerts/") and path.endswith("/ack"):
            alert_id = _int(path.split("/")[3], None)
            if alert_id is None:
                raise DashboardError("알림 id 가 올바르지 않습니다")
            self._with_db(lambda conn: self._json({"ok": db.ack_alert(conn, alert_id)}))
            return
        self._error(404, "없는 주소입니다")

    # ------------------------------------------------------------ 응답

    def _with_db(self, function: Callable[[Any], None]) -> None:
        conn = db.connect(self.server.db_path)  # type: ignore[attr-defined]
        try:
            function(conn)
        finally:
            conn.close()

    def _summary(self, conn) -> None:
        budget = int(os.environ.get("WOOCHEOL_USAGE_BUDGET", pipeline.DEFAULT_USAGE_BUDGET))
        max_pct = float(os.environ.get("WOOCHEOL_MAX_USAGE_PCT", pipeline.DEFAULT_MAX_USAGE_PCT))
        stats = db.stats(conn)
        counts = db.counts(conn)
        completed = stats["by_status"].get("completed", 0)
        failed = stats["by_status"].get("failed", 0) + stats["by_status"].get("abandoned", 0)
        finished = completed + failed
        self._json(
            {
                "stats": stats,
                "counts": counts,
                "success_rate": round(completed / finished * 100, 1) if finished else None,
                "usage": {**db.usage_today(conn, budget=budget), "max_usage_pct": max_pct},
                "runs": db.recent_runs(conn, limit=8),
                "alerts": db.list_alerts(conn, limit=5),
                "pipelines": pipeline.list_pipelines(self.server.pipelines_dir),  # type: ignore[attr-defined]
                "now": db.now_iso(),
            }
        )

    def _run_detail(self, conn, run_id: int) -> None:
        run = db.get_run(conn, run_id)
        if run is None:
            self._error(404, f"run #{run_id} 가 없습니다")
            return
        self._json(
            {
                "run": run,
                "steps": db.step_rows(conn, run_id),
                "findings": db.run_findings(conn, run_id),
            }
        )

    def _report(self, conn, run_id: int, fmt: str) -> None:
        if db.get_run(conn, run_id) is None:
            self._error(404, f"run #{run_id} 가 없습니다")
            return
        data = report.build_report(conn, run_id)
        if fmt == "md":
            body = report.render_markdown(data).encode("utf-8")
            self._bytes(body, "text/markdown; charset=utf-8", f"run-{run_id:04d}.md", download=True)
            return
        self._json(data, download=f"run-{run_id:04d}.json")

    def _serve_index(self) -> None:
        try:
            body = INDEX_PATH.read_bytes()
        except OSError:
            self._error(500, "dashboard/index.html 을 읽을 수 없습니다")
            return
        self._bytes(body, "text/html; charset=utf-8")

    def _read_json(self) -> dict[str, Any]:
        length = _int(self.headers.get("Content-Length"), 0, minimum=0)
        if length > MAX_BODY:
            raise DashboardError("요청 본문이 너무 큽니다")
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise DashboardError("JSON 본문을 읽지 못했습니다") from None
        if not isinstance(payload, Mapping):
            raise DashboardError("JSON 객체가 필요합니다")
        return dict(payload)

    def _json(self, data: Any, status: int = 200, download: str | None = None) -> None:
        body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        self._bytes(body, "application/json; charset=utf-8", status=status, download=download)

    def _bytes(
        self,
        body: bytes,
        content_type: str,
        filename: str | None = None,
        *,
        status: int = 200,
        download: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if download:
            name = filename or "report.json"
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, message: str) -> None:
        self._json({"ok": False, "error": message}, status=status)

    def log_message(self, fmt: str, *args: Any) -> None:
        # 콘솔을 요청 로그로 채우지 않고, 오류만 남깁니다.
        pass


def _int(value: Any, default: int | None, *, minimum: int | None = None, maximum: int | None = None) -> int | None:
    if value is None or value == "":
        return default
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise DashboardError(f"숫자가 아닙니다: {value!r}") from None
    if minimum is not None and number < minimum:
        raise DashboardError(f"{minimum} 이상이어야 합니다: {number}")
    if maximum is not None and number > maximum:
        raise DashboardError(f"{maximum} 이하여야 합니다: {number}")
    return number


def create_server(
    db_path: str | os.PathLike[str] | None = None,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    pipelines_dir: str | os.PathLike[str] | None = None,
    launcher: Callable[[Path, Path], int] | None = None,
) -> ThreadingHTTPServer:
    """대시보드 서버를 만듭니다 (아직 서브 루프를 돌리지 않음)."""
    target_db = Path(db_path).expanduser() if db_path else db.default_db_path()
    conn = db.connect(target_db)  # 표가 없으면 여기서 만듭니다.
    conn.close()
    server = ThreadingHTTPServer((host, int(port)), DashboardHandler)
    server.daemon_threads = True
    server.db_path = target_db  # type: ignore[attr-defined]
    server.pipelines_dir = Path(pipelines_dir).expanduser() if pipelines_dir else REPO_ROOT / "pipelines"  # type: ignore[attr-defined]
    server.launcher = launcher or spawn_pipeline  # type: ignore[attr-defined]
    return server


def main(argv: list[str] | None = None) -> int:
    import argparse
    import webbrowser

    parser = argparse.ArgumentParser(description="Jin 지역 대시보드 (127.0.0.1 전용)")
    parser.add_argument("--host", default=DEFAULT_HOST, help="바인딩 주소 (기본 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="포트 (기본 8787)")
    parser.add_argument("--db", help="SQLite 파일 경로 (기본 data/loop_runs.db)")
    parser.add_argument("--pipelines", help="파이프라인 폴더 (기본 pipelines/)")
    parser.add_argument("--open", action="store_true", help="브라우저를 엽니다")
    args = parser.parse_args(argv)

    server = create_server(
        db_path=args.db, host=args.host, port=args.port, pipelines_dir=args.pipelines
    )
    url = f"http://{args.host}:{server.server_address[1]}/"
    print(f"Jin 대시보드: {url}")
    print("  중지: Ctrl+C")
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("  경고: 루프백이 아닌 주소에 바인딩했습니다. 같은 네트워크에 화면이 열립니다.")
    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n중지했습니다.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
