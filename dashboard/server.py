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
- ``GET  /api/runs/<id>/logs``     단계 출력·산출물 로그 파일 (실행 로그 뷰어)
- ``GET  /api/backups``            DB 백업 목록
- ``GET  /api/config``             예산·가드 규칙·감시 폴더·저장소 설정
- ``POST /api/run``                파이프라인 실행 {"pipeline": "site-qa-check.json"}
- ``POST /api/sites`` ``/api/cases``  현장·사례 추가 {"key": ..., "name": ...}
- ``POST /api/draft``              사례 채널별 초안 + 가드 결과 {"case_key": "c1"}
- ``POST /api/watch-once``         폴더 감시 1회 실행
- ``POST /api/github-check``       GitHub PR·CI 감시 1회 실행
- ``POST /api/backup``             DB 백업 지금 하기 {"keep": 14}
- ``POST /api/sanitize-photos``    사진 EXIF·GPS 정리 {"folder": "현장사진", "dry_run": true}
- ``POST /api/parse-estimate``     공사내역서 읽기·반영 {"path": "작업내역서/견적서.xlsx", "dry_run": true}
- ``POST /api/config/budget``      하루 예산·상한 저장 {"usage_budget_daily": 50, "max_usage_pct": 70}
- ``POST /api/stale``              오래된 실행 정리 {"minutes": 180}
- ``POST /api/alerts/<id>/ack``    알림 확인 처리

24시간 운영 (v4):

- ``GET  /api/relay``              3AI 릴레이 상태 (심장박동·제공자 쿨다운·큐·승인 대기)
- ``POST /api/relay/start``        릴레이 시작 {"cycles": 0, "max_tasks": 6, "dry_run": false}
- ``POST /api/relay/stop``         다음 사이클에서 멈춤
- ``POST /api/relay/recover``      끊긴 실행·임대 정리
- ``GET  /api/work-queue``         일감 큐 (종류·상태·우선순위)
- ``GET  /api/approvals``          승인 큐 (한 번에 승인·거절)
- ``POST /api/approvals/<id>/approve`` ``/reject``  대표 결정 {"note": "..."}
- ``GET  /api/one-cycle``          원싸이클 7단계 판 (``?refresh=1`` 로 다시 계산)
- ``GET  /api/billing``            빠진 내역서·미수금
- ``GET  /api/publish-queue``      채널 게시 큐·당근 하루 5건 한도
- ``POST /api/publish-queue``      게시 큐에 넣기
- ``POST /api/publish-queue/<id>/posted``  올린 표시 {"url": "..."}
- ``GET  /api/web-dev``            웹 개발 PR·CI 상태 (data/github_report.json)
- ``GET  /api/codex-todo``         코덱스 할 일 파일 (네이버 일)
- ``POST /api/package``            사례 폴더 한 번에 묶기 {"folder": "...", "dry_run": true}
- ``POST /api/shorts``             9:16 쇼츠 (계획/실행)
- ``POST /api/photo-dedup``        사진 중복 찾기 (기본 계획만)

5차 (진단·정산대사·일일 리포트):

- ``GET  /api/doctor``             환경 진단 요약 (프로그램·설정·경로·DB·디스크)
- ``GET  /api/reconcile``          내역서-수금 대사 현황 (``?format=html&partner=…`` 면 인쇄용 정산서)
- ``POST /api/reconcile/scan``     대사 실행 {"month": "2026-11", "folder": "작업내역서"}
- ``GET  /api/digest``             일일 리포트 (``?format=md`` 면 Markdown)
- ``POST /api/digest/generate``    일일 리포트 만들어 저장
- ``POST /api/kakaobot/sync``      카톡봇 codex_todo.json 양방향 동기화
- ``POST /api/approvals/batch``    승인 큐 다건 일괄 결정 {"ids": [1, 2], "action": "approve"}

6·7차::

- ``GET  /api/warranty``           AS·보증 판 (``?refresh=1`` 로 다시 계산)
- ``POST /api/warranty/scan``      보증 판 다시 계산
- ``GET  /api/alerts``             알림 큐 + 알림 허브(중복 억제·읽음/확인)
- ``POST /api/alerts/ack``         알림 허브 확인 {"keys": ["warranty:…"], "mode": "ack"}
- ``GET/POST /api/profile``        모듈 프로필·기능 토글
- ``POST /api/publish-queue/prepare-approved``  승인된 게시 건만 채널 패키지로 준비

8·9·10차::

- ``GET  /api/quotes``             단가표 + 현장별 예상 마진
- ``POST /api/quotes/calc``        빠른 견적 {"items": [{"trade": "욕실 방수", "qty": 12}]}
- ``GET/POST /api/checklists``     공정별 현장 체크리스트 (작업·사진 컷)
- ``GET  /api/search?q=...``       통합 검색 (현장·사례·수금·보증·일감·게시·알림)
- ``GET  /api/monthly-report``     월간 경영 리포트 (``?format=md`` 면 Markdown)
- ``POST /api/monthly-report/generate``  리포트 파일 저장
- ``POST /api/templates/render``   고객 안내문 초안 (자동 발송 없음)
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
from urllib.parse import parse_qs, quote, urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import (  # noqa: E402
    approval_queue,
    auto_publisher,
    backup,
    billing_cycle,
    case_generator,
    customer_templates,
    daily_digest,
    db,
    doctor,
    estimate_parser,
    github_sync,
    global_search,
    invoice_reconciler,
    kakaobot_bridge,
    notifier,
    one_cycle,
    package_builder,
    photo_dedup,
    photo_sanitizer,
    monthly_report,
    pipeline,
    profile_manager,
    publish_queue,
    quote_engine,
    relay,
    relay_supervisor,
    report,
    settings,
    shorts_maker,
    site_checklist,
    warranty_tracker,
    watcher,
    work_queue,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
INDEX_PATH = Path(__file__).resolve().parent / "index.html"
MAX_BODY = 1_000_000
LOG_TAIL = 20000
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


def resolve_work_path(raw: Any, work_root: str | os.PathLike[str], *, label: str = "경로") -> Path:
    """작업 폴더(work_root) 안의 경로만 허용합니다 (경로 탈출 방지).

    상대 경로는 ``work_root`` 기준으로 풀고, 기호 링크는 ``resolve()`` 로 펼친 뒤
    최종 위치가 작업 폴더 안인지 확인합니다.
    """
    text = str(raw or "").strip()
    if not text:
        raise DashboardError(f"{label}가 필요합니다")
    candidate = Path(text).expanduser()
    root = Path(work_root).expanduser().resolve()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if resolved != root and root not in resolved.parents:
        raise DashboardError(f"작업 폴더 밖은 열 수 없습니다: {text}")
    return resolved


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
        if path.startswith("/api/runs/") and path.endswith("/logs"):
            run_id = _int(path.split("/")[3], None)
            if run_id is None:
                raise DashboardError("run id 가 올바르지 않습니다")
            self._with_db(lambda conn: self._run_logs(conn, run_id))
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
            self._with_db(lambda conn: self._json({
                "alerts": db.list_alerts(conn, limit=limit, status=status),
                "hub": notifier.summary(self.server.work_root),  # type: ignore[attr-defined]
            }))
            return
        if path == "/api/warranty":
            refresh = query.get("refresh") in ("1", "true", "yes")
            self._with_db(lambda conn: self._json(
                warranty_tracker.summary(
                    conn, root=self.server.work_root, refresh=refresh,  # type: ignore[attr-defined]
                )
            ))
            return
        if path == "/api/profile":
            self._json(profile_manager.summary(self.server.config_root))  # type: ignore[attr-defined]
            return
        if path == "/api/pipelines":
            self._json({"pipelines": pipeline.list_pipelines(self.server.pipelines_dir)})  # type: ignore[attr-defined]
            return
        if path == "/api/usage":
            budget_info = settings.load_budget(self.server.config_root)  # type: ignore[attr-defined]
            budget = _int(query.get("budget"), int(budget_info["usage_budget_daily"]), minimum=1)
            max_pct = float(budget_info["max_usage_pct"])
            self._with_db(lambda conn: self._json(
                {**db.usage_today(conn, budget=budget), "max_usage_pct": max_pct}
            ))
            return
        if path == "/api/backups":
            folder = query.get("dir") or str(Path(self.server.db_path).parent / "backups")  # type: ignore[attr-defined]
            limit = _int(query.get("limit"), 50, minimum=1, maximum=500)
            self._json(
                {
                    "backups": backup.list_backups(folder, limit=limit),
                    "dir": folder,
                    "total_bytes": backup.total_bytes(folder),
                }
            )
            return
        if path == "/api/config":
            self._config()
            return
        if path == "/api/report":
            run_id = _int(query.get("run_id"), None)
            if run_id is None:
                raise DashboardError("run_id 가 필요합니다")
            self._with_db(lambda conn: self._report(conn, run_id, query.get("format", "json")))
            return
        if path == "/api/relay":
            self._with_db(self._relay_status)
            return
        if path == "/api/work-queue":
            limit = _int(query.get("limit"), 100, minimum=1, maximum=500)
            status = query.get("status") or None
            kind = query.get("kind") or None
            self._with_db(lambda conn: self._json({
                "queue": work_queue.summary(conn),
                "tasks": db.list_tasks(conn, status=status, kind=kind, limit=limit),
            }))
            return
        if path == "/api/approvals":
            status = None if query.get("status") == "all" else (query.get("status") or "pending")
            limit = _int(query.get("limit"), 100, minimum=1, maximum=500)
            self._with_db(lambda conn: self._json({
                **approval_queue.summary(conn),
                "items": db.list_approvals(conn, status=status, limit=limit),
                "status": status,
            }))
            return
        if path == "/api/one-cycle":
            refresh = query.get("refresh") in ("1", "true", "yes")
            self._with_db(lambda conn: self._one_cycle(conn, refresh))
            return
        if path == "/api/billing":
            month = query.get("month") or None
            folder = query.get("folder") or None
            self._with_db(lambda conn: self._billing(conn, month, folder))
            return
        if path == "/api/publish-queue":
            day = query.get("day") or None
            limits, warnings = publish_queue.load_limits(self.server.config_root)  # type: ignore[attr-defined]
            self._with_db(lambda conn: self._json({
                **publish_queue.summary(conn, day=day, limits=limits), "warnings": warnings,
            }))
            return
        if path == "/api/web-dev":
            self._with_db(self._web_dev)
            return
        if path == "/api/codex-todo":
            raw = query.get("path") or "codex_todo.json"
            target = resolve_work_path(raw, self.server.work_root, label="할 일 파일")  # type: ignore[attr-defined]
            data = publish_queue.read_codex_todo(target)
            waiting = publish_queue.naver_tasks(target)
            done = publish_queue.naver_done(target)
            self._json({
                "path": _display_path(target, Path(self.server.work_root)),  # type: ignore[attr-defined]
                "nextId": data["nextId"],
                "items": data["items"][-50:],
                "waiting_naver": waiting,
                "done": done,
            })
            return
        if path == "/api/doctor":
            report = doctor.run_doctor(
                self.server.work_root,  # type: ignore[attr-defined]
                db_path=self.server.db_path,  # type: ignore[attr-defined]
                probe_versions=False,
            )
            self._json(report)
            return
        if path == "/api/reconcile":
            self._with_db(lambda conn: self._reconcile(conn, query))
            return
        if path == "/api/digest":
            self._with_db(lambda conn: self._digest(conn, query))
            return
        if path == "/api/quotes":
            month = query.get("month") or None
            folder = query.get("folder") or None
            self._with_db(lambda conn: self._json(self._quotes(conn, month, folder)))
            return
        if path == "/api/checklists":
            site = _text(query.get("site"))
            trade = _text(query.get("trade"))
            if site and trade:
                self._json(site_checklist.get(site, trade, root=self.server.work_root))  # type: ignore[attr-defined]
            else:
                self._json(site_checklist.summary(self.server.work_root))  # type: ignore[attr-defined]
            return
        if path == "/api/search":
            q = _text(query.get("q")) or ""
            limit = _int(query.get("limit"), 20, minimum=1, maximum=100) or 20
            self._with_db(lambda conn: self._json(
                global_search.search(conn, q, root=self.server.work_root, limit=limit)  # type: ignore[attr-defined]
            ))
            return
        if path == "/api/monthly-report":
            month = _text(query.get("month"))
            refresh = query.get("refresh") in ("1", "true", "yes")
            self._with_db(lambda conn: self._monthly(conn, month, refresh, query.get("format")))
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
        if path == "/api/sites":
            self._with_db(lambda conn: self._create_site(conn, payload))
            return
        if path == "/api/cases":
            self._with_db(lambda conn: self._create_case(conn, payload))
            return
        if path == "/api/draft":
            self._with_db(lambda conn: self._draft(conn, payload))
            return
        if path == "/api/watch-once":
            self._with_db(lambda conn: self._watch_once(conn, payload))
            return
        if path == "/api/github-check":
            self._with_db(lambda conn: self._github_check(conn, payload))
            return
        if path == "/api/backup":
            self._backup_now(payload)
            return
        if path == "/api/sanitize-photos":
            self._with_db(lambda conn: self._sanitize_photos(conn, payload))
            return
        if path == "/api/parse-estimate":
            self._with_db(lambda conn: self._parse_estimate(conn, payload))
            return
        if path == "/api/config/budget":
            try:
                result = settings.save_budget(
                    payload.get("usage_budget_daily"),
                    payload.get("max_usage_pct"),
                    self.server.config_root,  # type: ignore[attr-defined]
                )
            except ValueError as exc:
                raise DashboardError(str(exc)) from None
            self._json(result)
            return
        if path == "/api/alerts/ack":
            keys = payload.get("keys") if isinstance(payload.get("keys"), list) else []
            ids = payload.get("ids") if isinstance(payload.get("ids"), list) else []
            mode = _text(payload.get("mode")) or "ack"
            try:
                result = notifier.ack(
                    root=self.server.work_root,  # type: ignore[attr-defined]
                    keys=[str(item) for item in keys],
                    ids=[str(item) for item in ids],
                    mode=mode,
                    by=_text(payload.get("by")) or "owner",
                    note=_text(payload.get("note")) or "",
                    all_open=bool(payload.get("all")),
                )
            except notifier.NotifierError as exc:
                raise DashboardError(str(exc)) from None
            self._json(result)
            return
        if path.startswith("/api/alerts/") and path.endswith("/ack"):
            alert_id = _int(path.split("/")[3], None)
            if alert_id is None:
                raise DashboardError("알림 id 가 올바르지 않습니다")
            self._with_db(lambda conn: self._json({"ok": db.ack_alert(conn, alert_id)}))
            return
        if path == "/api/relay/start":
            self._relay_start(payload)
            return
        if path == "/api/relay/stop":
            target = relay.request_stop(self._stop_file())
            self._json({"ok": True, "stop_file": target.name,
                        "note": "지금 사이클을 마치면 멈춥니다"})
            return
        if path == "/api/relay/recover":
            minutes = _int(payload.get("stale_minutes"), 10, minimum=1, maximum=100000)
            self._with_db(lambda conn: self._json({"ok": True, **relay.recover(conn, stale_minutes=float(minutes))}))
            return
        if path == "/api/approvals/batch":
            self._with_db(lambda conn: self._batch_approvals(conn, payload))
            return
        if path.startswith("/api/approvals/") and path.endswith(("/approve", "/reject")):
            decision = path.rsplit("/", 1)[-1]
            item_id = _int(path.split("/")[3], None)
            if item_id is None:
                raise DashboardError("승인 id 가 올바르지 않습니다")
            self._with_db(lambda conn: self._decide(conn, item_id, decision == "approve", payload))
            return
        if path == "/api/one-cycle/refresh":
            self._with_db(lambda conn: self._one_cycle(conn, True))
            return
        if path == "/api/billing/scan":
            month = _text(payload.get("month"))
            folder = _text(payload.get("folder"))
            self._with_db(lambda conn: self._billing(conn, month, folder, notify=bool(payload.get("notify"))))
            return
        if path == "/api/publish-queue":
            self._with_db(lambda conn: self._enqueue_publish(conn, payload))
            return
        if path == "/api/publish-queue/prepare-approved":
            self._with_db(lambda conn: self._json(
                auto_publisher.prepare(
                    conn,
                    root=self.server.work_root,  # type: ignore[attr-defined]
                    out_dir=_text(payload.get("out_dir")),
                    day=_text(payload.get("day")),
                )
            ))
            return
        if path == "/api/warranty/scan":
            self._with_db(lambda conn: self._warranty_scan(conn, payload))
            return
        if path == "/api/profile":
            try:
                result = profile_manager.apply(
                    self.server.config_root,  # type: ignore[attr-defined]
                    profile=_text(payload.get("profile")),
                    features=payload.get("features") if isinstance(payload.get("features"), Mapping) else None,
                )
                if payload.get("reset"):
                    result = profile_manager.reset(self.server.config_root)  # type: ignore[attr-defined]
            except profile_manager.ProfileError as exc:
                raise DashboardError(str(exc)) from None
            self._json(result)
            return
        if path.startswith("/api/publish-queue/") and path.endswith("/posted"):
            item_id = _int(path.split("/")[3], None)
            if item_id is None:
                raise DashboardError("게시 id 가 올바르지 않습니다")
            self._with_db(lambda conn: self._json({
                "ok": publish_queue.mark_posted(conn, item_id, url=_text(payload.get("url")))
            }))
            return
        if path == "/api/package":
            self._package(payload)
            return
        if path == "/api/shorts":
            self._shorts(payload)
            return
        if path == "/api/photo-dedup":
            self._photo_dedup(payload)
            return
        if path == "/api/reconcile/scan":
            self._with_db(lambda conn: self._reconcile_scan(conn, payload))
            return
        if path == "/api/digest/generate":
            self._with_db(lambda conn: self._digest_generate(conn, payload))
            return
        if path == "/api/kakaobot/sync":
            self._with_db(lambda conn: self._kakaobot_sync(conn, payload))
            return
        if path == "/api/quotes/calc":
            items = payload.get("items") if isinstance(payload.get("items"), list) else []
            try:
                result = quote_engine.calc(
                    items,
                    margin_pct=payload.get("margin_pct"),
                    vat=bool(payload.get("vat", True)),
                    config=quote_engine.load_config(self.server.config_root)[0],  # type: ignore[attr-defined]
                )
            except quote_engine.QuoteError as exc:
                raise DashboardError(str(exc)) from None
            self._json(result)
            return
        if path == "/api/checklists":
            site = _text(payload.get("site"))
            trade = _text(payload.get("trade"))
            if not site or not trade:
                raise DashboardError("site 와 trade 가 필요합니다")
            photos = payload.get("photos") if isinstance(payload.get("photos"), Mapping) else None
            item_id = _text(payload.get("item")) or _text(payload.get("item_id")) or ""
            try:
                if not item_id and photos is not None:
                    result = site_checklist.set_photos(
                        site, trade, photos, root=self.server.work_root,  # type: ignore[attr-defined]
                    )
                else:
                    result = site_checklist.update(
                        site, trade,
                        kind=_text(payload.get("kind")) or "task",
                        item_id=item_id,
                        done=bool(payload.get("done", True)),
                        photos=photos,
                        root=self.server.work_root,  # type: ignore[attr-defined]
                    )
            except site_checklist.ChecklistError as exc:
                raise DashboardError(str(exc)) from None
            self._json(result)
            return
        if path == "/api/monthly-report/generate":
            self._with_db(lambda conn: self._monthly_generate(conn, payload))
            return
        if path == "/api/templates/render":
            kind = _text(payload.get("kind")) or ""
            values = payload.get("values") if isinstance(payload.get("values"), Mapping) else {}
            try:
                rendered = customer_templates.render(
                    kind, values,
                    root=self.server.config_root,  # type: ignore[attr-defined]
                    allow_contact=bool(payload.get("allow_contact")),
                )
            except customer_templates.TemplateError as exc:
                raise DashboardError(str(exc)) from None
            if payload.get("approval") and rendered.get("safe"):
                self._with_db(lambda conn: self._json({
                    **rendered,
                    "approval_item": customer_templates.to_approval(
                        conn, rendered,
                        channel=_text(payload.get("channel")) or "kakao",
                        site=_text(payload.get("site")),
                    ),
                }))
                return
            self._json(rendered)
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
        budget_info = settings.load_budget(self.server.config_root)  # type: ignore[attr-defined]
        budget = int(budget_info["usage_budget_daily"])
        max_pct = float(budget_info["max_usage_pct"])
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

    def _run_logs(self, conn, run_id: int) -> None:
        run = db.get_run(conn, run_id)
        if run is None:
            self._error(404, f"run #{run_id} 가 없습니다")
            return
        steps = [
            {
                "step_id": step["step_id"],
                "name": step.get("name"),
                "status": step.get("status"),
                "kind": step.get("kind"),
                "exit_code": step.get("exit_code"),
                "duration_s": step.get("duration_s"),
                "error": step.get("error"),
                "output": (step.get("output") or "")[-LOG_TAIL:],
            }
            for step in db.step_rows(conn, run_id)
        ]
        files: list[dict[str, Any]] = []
        artifacts = run.get("artifacts")
        if artifacts:
            folder = Path(str(artifacts))
            if folder.is_dir():
                for path in sorted(folder.iterdir()):
                    if not path.is_file():
                        continue
                    try:
                        text = path.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    files.append(
                        {
                            "name": path.name,
                            "bytes": path.stat().st_size,
                            "content": text[-LOG_TAIL:],
                            "truncated": len(text) > LOG_TAIL,
                        }
                    )
        self._json(
            {
                "run": {
                    "id": run["id"],
                    "kind": run["kind"],
                    "status": run["status"],
                    "artifacts": artifacts,
                    "error": run.get("error"),
                    "started_at": run.get("started_at"),
                },
                "steps": steps,
                "files": files,
            }
        )

    def _config(self) -> None:
        root = self.server.config_root  # type: ignore[attr-defined]
        budget = settings.load_budget(root)
        guard, guard_warnings = case_generator.load_rules(root)
        watch, watch_warnings = watcher.load_config(None, root)
        repos, repos_warnings = github_sync.load_config(None, root)
        self._json(
            {
                "budget": budget,
                "guard": {
                    "forbidden_phrases": guard.get("forbidden_phrases") or [],
                    "block_phone": guard.get("block_phone", True),
                    "block_unit_number": guard.get("block_unit_number", True),
                    "person_name_count": len(guard.get("person_names") or []),
                },
                "watch": {
                    "interval_sec": watch.get("interval_sec"),
                    "entries": [
                        {"key": entry.key, "path": str(entry.path), "action": entry.action}
                        for entry in watch.get("watch") or []
                    ],
                },
                "repos": {"repos": repos.get("repos") or [], "auto_review": repos.get("auto_review")},
                "channels": [
                    {"key": spec.key, "label": spec.label, "title_limit": spec.title_limit, "body_limit": spec.body_limit}
                    for spec in case_generator.CHANNELS.values()
                ],
                "warnings": budget.get("warnings", []) + guard_warnings + watch_warnings + repos_warnings,
            }
        )

    def _create_site(self, conn, payload: Mapping[str, Any]) -> None:
        key = str(payload.get("site_key") or payload.get("key") or "").strip()
        name = str(payload.get("name") or "").strip()
        if not key:
            raise DashboardError("site_key(key) 가 필요합니다")
        if not name:
            raise DashboardError("name 이 필요합니다")
        status = str(payload.get("status") or "active")
        try:
            db.upsert_site(
                conn,
                site_key=key,
                name=name,
                address=_text(payload.get("address")),
                contact=_text(payload.get("contact")),
                status=status,
                notes=_text(payload.get("notes")),
            )
        except ValueError as exc:
            raise DashboardError(str(exc)) from None
        self._json({"ok": True, "site": db.get_site(conn, key)}, status=201)

    def _create_case(self, conn, payload: Mapping[str, Any]) -> None:
        key = str(payload.get("case_key") or payload.get("key") or "").strip()
        title = str(payload.get("title") or "").strip()
        if not key:
            raise DashboardError("case_key(key) 가 필요합니다")
        if len(title) < 2:
            raise DashboardError("title 이 필요합니다")
        site_key = _text(payload.get("site_key"))
        if site_key and db.get_site(conn, site_key) is None:
            raise DashboardError(f"없는 현장입니다: {site_key}")
        try:
            photo_count = int(payload.get("photo_count") or 0)
        except (TypeError, ValueError):
            raise DashboardError("photo_count 는 숫자여야 합니다") from None
        try:
            db.upsert_case(
                conn,
                case_key=key,
                title=title,
                site_key=site_key,
                work_type=_text(payload.get("work_type")),
                work_date=_text(payload.get("work_date")),
                status=str(payload.get("status") or "draft"),
                notes=_text(payload.get("notes")),
                photo_count=max(0, photo_count),
            )
        except ValueError as exc:
            raise DashboardError(str(exc)) from None
        row = conn.execute("SELECT * FROM cases WHERE case_key = ?", (key,)).fetchone()
        self._json({"ok": True, "case": dict(row) if row else None}, status=201)

    def _draft(self, conn, payload: Mapping[str, Any]) -> None:
        case_key = str(payload.get("case_key") or payload.get("key") or "").strip()
        if not case_key:
            raise DashboardError("case_key 가 필요합니다")
        raw = payload.get("channels")
        if isinstance(raw, str):
            channels = [part.strip() for part in raw.split(",") if part.strip()]
        elif isinstance(raw, list):
            channels = [str(part).strip() for part in raw if str(part).strip()]
        else:
            channels = None
        rules, warnings = case_generator.load_rules(self.server.config_root)  # type: ignore[attr-defined]
        try:
            result = case_generator.generate(conn, case_key, channels=channels, rules=rules)
        except KeyError as exc:
            raise DashboardError(str(exc).strip("'\"")) from None
        except ValueError as exc:
            raise DashboardError(str(exc)) from None
        saved = None
        try:
            saved = str(case_generator.save_drafts(result, Path(self.server.db_path).parent / "case_drafts"))  # type: ignore[attr-defined]
        except OSError:
            saved = None
        self._json({**result, "saved": saved, "warnings": warnings})

    def _watch_once(self, conn, payload: Mapping[str, Any]) -> None:
        config_path = _text(payload.get("config"))
        dry_run = bool(payload.get("dry_run"))
        try:
            summary = watcher.run_once(
                conn,
                config_path=config_path,
                root=self.server.work_root,  # type: ignore[attr-defined]
                db_path=self.server.db_path,  # type: ignore[attr-defined]
                dry_run=dry_run,
            )
        except ValueError as exc:
            raise DashboardError(str(exc)) from None
        self._json(summary)

    def _github_check(self, conn, payload: Mapping[str, Any]) -> None:
        try:
            config, warnings = github_sync.load_config(_text(payload.get("config")), self.server.config_root)  # type: ignore[attr-defined]
        except ValueError as exc:
            raise DashboardError(str(exc)) from None
        repos = payload.get("repos")
        if isinstance(repos, list) and repos:
            config["repos"] = [str(item).strip() for item in repos if str(item).strip()]
        if payload.get("auto_review"):
            config["auto_review"] = True
        config["warnings"] = list(config.get("warnings") or []) + warnings
        budget = settings.load_budget(self.server.config_root)  # type: ignore[attr-defined]
        usage = db.usage_today(conn, budget=int(budget["usage_budget_daily"]))
        summary = github_sync.check(
            conn,
            config,
            db_path=self.server.db_path,  # type: ignore[attr-defined]
            usage_pct=usage.get("pct"),
        )
        self._json(summary)

    def _backup_now(self, payload: Mapping[str, Any]) -> None:
        keep = _int(payload.get("keep"), 14, minimum=1, maximum=365)
        label = _text(payload.get("label")) or "dashboard"
        result = backup.backup_database(
            self.server.db_path,  # type: ignore[attr-defined]
            Path(self.server.db_path).parent / "backups",  # type: ignore[attr-defined]
            keep=int(keep or 14),
            label=label,
            source="dashboard",
        )
        if not result.get("ok"):
            self._json(result, status=500)
            return
        self._json(result, status=201)

    def _sanitize_photos(self, conn, payload: Mapping[str, Any]) -> None:
        """사진 폴더의 EXIF·GPS 구간을 정리합니다 (기본은 사본)."""
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        folder = resolve_work_path(payload.get("folder"), root, label="사진 폴더")
        if not folder.is_dir():
            raise DashboardError(f"폴더가 없습니다: {folder.name}")
        dry_run = bool(payload.get("dry_run"))
        inplace = bool(payload.get("inplace"))
        if inplace and not payload.get("confirm_inplace"):
            raise DashboardError("원본을 덮어쓰려면 confirm_inplace: true 를 함께 보내세요")
        try:
            strip_name = photo_sanitizer.normalize_strip(payload.get("strip") or "default")
        except ValueError as exc:
            raise DashboardError(str(exc)) from None
        out_dir: Path | None = None
        if not inplace:
            raw_out = _text(payload.get("out_dir"))
            out_dir = (
                resolve_work_path(raw_out, root, label="출력 폴더")
                if raw_out
                else folder.parent / f"{folder.name}_clean"
            )
            if out_dir.resolve() == folder.resolve():
                raise DashboardError("출력 폴더가 원본 폴더와 같습니다")
        try:
            summary = photo_sanitizer.sanitize_folder(
                conn,
                folder,
                out_dir=out_dir,
                inplace=inplace,
                dry_run=dry_run,
                recursive=bool(payload.get("recursive", True)),
                strip=strip_name,
            )
        except (ValueError, OSError) as exc:
            raise DashboardError(str(exc)) from None
        summary["folder"] = folder.name
        summary["out_dir"] = _display_path(out_dir, root) if out_dir else None
        self._json(summary)

    def _parse_estimate(self, conn, payload: Mapping[str, Any]) -> None:
        """공사내역서를 읽어 미리보기(기본) 또는 현장·사례로 반영합니다."""
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        path = resolve_work_path(payload.get("path"), root, label="내역서 파일")
        if not path.is_file():
            raise DashboardError(f"파일이 없습니다: {path.name}")
        if path.suffix.lower() not in estimate_parser.EXTENSIONS:
            raise DashboardError("내역서는 .xlsx · .csv · .json 만 읽습니다")
        raw_dry = payload.get("dry_run")
        dry_run = True if raw_dry is None else bool(raw_dry)
        try:
            estimate = estimate_parser.parse_estimate(path, sheet=_text(payload.get("sheet")))
            result = estimate_parser.run_import(
                conn,
                estimate,
                dry_run=dry_run,
                site_key=_text(payload.get("site_key")),
                case_key=_text(payload.get("case_key")),
            )
        except estimate_parser.EstimateError as exc:
            raise DashboardError(str(exc)) from None
        data = estimate.as_dict()
        data["source"] = path.name
        self._json({"ok": True, "path": path.name, "estimate": data, "import": result})

    # ------------------------------------------------------------ 24시간 운영

    def _stop_file(self) -> Path:
        return relay.default_stop_file(self.server.work_root)  # type: ignore[attr-defined]

    def _relay_status(self, conn) -> None:
        info = relay.status(conn)
        raw, warnings = relay.load_config(self.server.config_root)  # type: ignore[attr-defined]
        limits, limit_warnings = publish_queue.load_limits(self.server.config_root)  # type: ignore[attr-defined]
        budget = settings.load_budget(self.server.config_root)  # type: ignore[attr-defined]
        self._json(
            {
                **info,
                "config": {
                    "workers": raw.get("workers"),
                    "cooldown_s": raw.get("cooldown_s"),
                    "max_cooldown_s": raw.get("max_cooldown_s"),
                    "max_tasks_per_cycle": raw.get("max_tasks_per_cycle"),
                },
                "stop_requested": self._stop_file().exists(),
                "budget": budget,
                "publish_limits": limits,
                "warnings": warnings + limit_warnings,
                "now": db.now_iso(),
            }
        )

    def _relay_start(self, payload: Mapping[str, Any]) -> None:
        cycles = _int(payload.get("cycles"), 0, minimum=0, maximum=10000)
        max_tasks = _int(payload.get("max_tasks"), 0, minimum=0, maximum=10000)
        dry_run = bool(payload.get("dry_run"))
        if bool(payload.get("clear_stop", True)):
            relay.clear_stop(self._stop_file())
        if dry_run:
            raw, warnings = relay.load_config(self.server.config_root)  # type: ignore[attr-defined]
            config = relay.config_from(
                raw,
                max_cycles=cycles or 1,
                max_tasks=max_tasks,
                dry_run=True,
                idle_stop_cycles=1,
            )
            summary = None
            conn = db.connect(self.server.db_path)  # type: ignore[attr-defined]
            try:
                summary = relay.RelayEngine(config, conn).run()
            finally:
                conn.close()
            self._json({"ok": True, "dry_run": True, "summary": summary, "warnings": warnings})
            return
        launcher = self.server.relay_launcher  # type: ignore[attr-defined]
        pid = launcher(self.server.db_path, cycles or 0, max_tasks or 0)  # type: ignore[attr-defined]
        self._json({"ok": True, "pid": pid, "cycles": cycles or 0, "max_tasks": max_tasks or 0}, status=202)

    def _decide(self, conn, item_id: int, approve: bool, payload: Mapping[str, Any]) -> None:
        item = approval_queue.approve(conn, item_id, note=_text(payload.get("note"))) if approve else (
            approval_queue.reject(conn, item_id, note=_text(payload.get("note")))
        )
        if item is None:
            self._error(404, f"승인 항목 #{item_id} 가 없습니다")
            return
        self._json({"ok": True, "item": item, "changed": bool(item.get("changed"))})

    def _one_cycle(self, conn, refresh: bool) -> None:
        if refresh:
            board = one_cycle.build_board(conn, root=self.server.work_root)  # type: ignore[attr-defined]
        else:
            board = one_cycle.summary_from_db(conn)
            board["channel_gap"] = one_cycle.channel_matrix(
                board["sites"], db.list_publish(conn, limit=500)
            )
        self._json(
            {
                **board,
                "stages": [{"key": key, "label": label, "owner": one_cycle.STAGE_OWNER[key]}
                           for key, label in one_cycle.STAGES],
                "refreshed": bool(refresh),
            }
        )

    def _billing(self, conn, month: str | None, folder: str | None, *, notify: bool = False) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        target = resolve_work_path(folder, root, label="내역서 폴더") if folder else None
        config, warnings = billing_cycle.load_config(None, self.server.config_root)  # type: ignore[attr-defined]
        report = billing_cycle.run(
            conn, month=month, folder=target, config=config, notify=notify,
        )
        self._json({**report, "folder": _display_path(target, root) if target else None, "warnings": warnings})

    # ------------------------------------------------------------ 6차: 보증

    def _warranty_scan(self, conn, payload: Mapping[str, Any]) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        report = warranty_tracker.build(conn=conn, root=root, today=_text(payload.get("today")))
        path = warranty_tracker.default_report_path(root)
        try:
            warranty_tracker.save(report, path)
        except OSError:
            path = None  # type: ignore[assignment]
        self._json({**report, "provisional": False, "report": _display_path(path, root) if path else None})

    # ------------------------------------------------------------ 8·9·10차: 견적·검색·월간

    def _quotes(self, conn, month: str | None, folder: str | None) -> dict[str, Any]:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        target = resolve_work_path(folder, root, label="내역서 폴더") if folder else None
        report = quote_engine.summary(conn, root=root, month=month, folder=target)
        report["folder"] = _display_path(target, root) if target else None
        return report

    def _monthly(self, conn, month: str | None, refresh: bool, fmt: str | None) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        report = monthly_report.summary(conn, month=month, root=root, refresh=refresh)
        if fmt == "md":
            self._bytes(str(report["markdown"]).encode("utf-8"), "text/markdown; charset=utf-8")
            return
        self._json(report)

    def _monthly_generate(self, conn, payload: Mapping[str, Any]) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        report = monthly_report.build(conn, month=_text(payload.get("month")), root=root)
        try:
            saved = monthly_report.save(report, root=root)
        except OSError as exc:
            raise DashboardError(f"리포트를 쓰지 못했습니다: {exc}") from None
        self._json({**report, **saved, "ok": True, "markdown": report.get("headline", "")}, status=201)

    # ------------------------------------------------------------ 5차: 진단·정산 대사·리포트

    def _reconcile(self, conn, query: Mapping[str, str]) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        report_path = root / "data" / "reconcile.json"
        data = invoice_reconciler.load_report(report_path)
        provisional = data is None
        if data is None:
            data = invoice_reconciler.summary(conn, month=_text(query.get("month")))
        month = _text(query.get("month")) or data.get("month")
        if query.get("format") == "html":
            partner = _text(query.get("partner"))
            if not partner:
                raise DashboardError("partner 가 필요합니다")
            rows = [row for row in data.get("rows") or [] if str(row.get("partner")) == partner]
            if not rows:
                match = next(
                    (item for item in data.get("partners") or [] if str(item.get("partner")) == partner),
                    None,
                )
                rows = list((match or {}).get("rows") or [])
            page = invoice_reconciler.render_partner_statement_html(partner, rows, month=month)
            self._bytes(page.encode("utf-8"), "text/html; charset=utf-8")
            return
        html_urls = {
            str(item.get("partner")): "/api/reconcile?format=html&partner="
            + quote(str(item.get("partner")))
            + (f"&month={quote(str(month))}" if month else "")
            for item in data.get("partners") or []
        }
        self._json(
            {
                **data,
                "provisional": provisional,
                "report": _display_path(report_path, root) if report_path.is_file() else None,
                "html_urls": html_urls,
                "now": db.now_iso(),
            }
        )

    def _reconcile_scan(self, conn, payload: Mapping[str, Any]) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]

        def resolve(key: str, label: str) -> Path | None:
            raw = _text(payload.get(key))
            return resolve_work_path(raw, root, label=label) if raw else None

        result = invoice_reconciler.scan(
            conn,
            month=_text(payload.get("month")),
            folder=resolve("folder", "내역서 폴더"),
            csv_path=resolve("csv_path", "수금 파일"),
            field_app=resolve("field_app", "현장 앱 JSON"),
            out_dir=resolve("out_dir", "리포트 폴더"),
            notify=bool(payload.get("notify", True)),
            root=root,
        )
        try:
            invoice_reconciler.save_report(result, root / "data" / "reconcile.json")
        except OSError:
            pass
        self._json({**result, "ok": True})

    def _digest(self, conn, query: Mapping[str, str]) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        digest = daily_digest.build(conn, day=_text(query.get("day")), work_root=root)
        markdown = daily_digest.render_markdown(digest)
        if query.get("format") == "md":
            self._bytes(markdown.encode("utf-8"), "text/markdown; charset=utf-8")
            return
        self._json(
            {
                "ok": True,
                "day": digest["day"],
                "headline": digest["headline"],
                "counts": digest["counts"],
                "digest": digest,
                "markdown": markdown,
            }
        )

    def _digest_generate(self, conn, payload: Mapping[str, Any]) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        out_dir = _text(payload.get("out_dir"))
        try:
            result = daily_digest.save(
                conn,
                day=_text(payload.get("day")),
                lookback_h=_int(payload.get("lookback_h"), 24, minimum=1, maximum=720) or 24,
                work_root=root,
                out_dir=resolve_work_path(out_dir, root, label="리포트 폴더") if out_dir else None,
            )
        except OSError as exc:
            raise DashboardError(f"리포트를 쓰지 못했습니다: {exc}") from None
        self._json(
            {
                "ok": True,
                "day": result["day"],
                "headline": result["headline"],
                "counts": result["counts"],
                "markdown": result["markdown"],
                "md": _display_path(Path(result["md"]), root),
                "json": _display_path(Path(result["json"]), root),
            },
            status=201,
        )

    def _kakaobot_sync(self, conn, payload: Mapping[str, Any]) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        target = resolve_work_path(
            payload.get("path") or "codex_todo.json", root, label="할 일 파일"
        )
        result = kakaobot_bridge.sync(
            conn, target, dry_run=bool(payload.get("dry_run")),
            limit=_int(payload.get("limit"), 200, minimum=1, maximum=1000) or 200,
        )
        result["path"] = _display_path(target, root)
        self._json(result)

    def _batch_approvals(self, conn, payload: Mapping[str, Any]) -> None:
        raw = payload.get("ids")
        if isinstance(raw, str):
            values = [part for part in raw.replace(",", " ").split() if part]
        elif isinstance(raw, list):
            values = raw
        else:
            raise DashboardError("ids 목록이 필요합니다")
        if not values:
            raise DashboardError("결정할 승인 항목이 없습니다")
        if len(values) > 200:
            raise DashboardError("한 번에 200건까지 결정할 수 있습니다")
        action = str(payload.get("action") or "approve").strip().lower()
        if action in ("approve", "approved", "ok", "승인"):
            approve = True
        elif action in ("reject", "rejected", "거절"):
            approve = False
        else:
            raise DashboardError(f"알 수 없는 결정입니다: {action!r} (approve · reject)")
        note = _text(payload.get("note"))
        changed = skipped = 0
        items: list[dict[str, Any]] = []
        for value in values:
            try:
                item_id = int(str(value).strip())
            except (TypeError, ValueError):
                raise DashboardError(f"승인 id 가 올바르지 않습니다: {value!r}") from None
            item = approval_queue.decide(conn, item_id, approve=approve, note=note)
            if item is None:
                skipped += 1
                continue
            if item.get("changed"):
                changed += 1
            items.append({"id": item.get("id"), "status": item.get("status"),
                          "changed": bool(item.get("changed"))})
        self._json(
            {
                "ok": True,
                "action": "approve" if approve else "reject",
                "requested": len(values),
                "changed": changed,
                "skipped": skipped,
                "items": items,
            }
        )

    def _enqueue_publish(self, conn, payload: Mapping[str, Any]) -> None:
        limits, warnings = publish_queue.load_limits(self.server.config_root)  # type: ignore[attr-defined]
        try:
            result = publish_queue.enqueue(
                conn,
                channel=str(payload.get("channel") or ""),
                title=_text(payload.get("title")),
                body=_text(payload.get("body")),
                case_key=_text(payload.get("case_key")),
                day=_text(payload.get("day")),
                limits=limits,
                force=bool(payload.get("force")),
            )
        except ValueError as exc:
            raise DashboardError(str(exc)) from None
        if not result.get("ok"):
            self._json({**result, "warnings": warnings}, status=400)
            return
        self._json({**result, "warnings": warnings}, status=201 if result.get("created") else 200)

    def _package(self, payload: Mapping[str, Any]) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        folder = resolve_work_path(payload.get("folder"), root, label="사례 폴더")
        if not folder.is_dir():
            raise DashboardError(f"폴더가 없습니다: {folder.name}")
        out_dir = _text(payload.get("out_dir"))
        target = resolve_work_path(out_dir, root, label="출력 폴더") if out_dir else None
        raw_dry = payload.get("dry_run")
        dry_run = True if raw_dry is None else bool(raw_dry)
        try:
            result = package_builder.build_package(
                folder, out_dir=target, dry_run=dry_run,
                make_shorts=bool(payload.get("shorts", True)),
            )
        except (ValueError, OSError) as exc:
            raise DashboardError(str(exc)) from None
        result["folder"] = _display_path(folder, root)
        self._json(result)

    def _shorts(self, payload: Mapping[str, Any]) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        folder = resolve_work_path(payload.get("folder"), root, label="사진 폴더")
        if not folder.is_dir():
            raise DashboardError(f"폴더가 없습니다: {folder.name}")
        raw_dry = payload.get("dry_run")
        dry_run = True if raw_dry is None else bool(raw_dry)
        result = shorts_maker.build_shorts(
            folder,
            _text(payload.get("out")),
            per_image_s=float(payload.get("per_image_s") or shorts_maker.PER_IMAGE_S),
            title=_text(payload.get("title")),
            dry_run=dry_run,
        )
        plan = result.get("plan") or {}
        plan["images"] = [Path(item).name for item in plan.get("images") or []]
        plan.pop("concat", None)
        self._json({"ok": bool(result.get("ok")), **{k: v for k, v in result.items() if k != "plan"},
                    "plan": plan})

    def _photo_dedup(self, payload: Mapping[str, Any]) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        folder = resolve_work_path(payload.get("folder"), root, label="사진 폴더")
        if not folder.is_dir():
            raise DashboardError(f"폴더가 없습니다: {folder.name}")
        threshold = _int(payload.get("threshold"), photo_dedup.DEFAULT_THRESHOLD, minimum=0, maximum=64)
        result = photo_dedup.find_duplicates(folder, threshold=int(threshold or 0))
        rows = photo_dedup.to_rows(result)
        out = _text(payload.get("out_csv"))
        if out and not bool(payload.get("dry_run", True)):
            target = resolve_work_path(out, root, label="CSV 경로")
            photo_dedup.write_csv(rows, target)
            result["csv"] = _display_path(target, root)
        result["rows"] = rows
        result["folder"] = _display_path(folder, root)
        self._json(result)

    def _web_dev(self, conn) -> None:
        root = Path(self.server.work_root)  # type: ignore[attr-defined]
        report_path = root / "data" / "github_report.json"
        report: dict[str, Any] = {}
        if report_path.is_file():
            try:
                loaded = json.loads(report_path.read_text(encoding="utf-8-sig"))
                if isinstance(loaded, Mapping):
                    report = dict(loaded)
            except (OSError, ValueError):
                report = {}
        dev_tasks = [
            task for task in db.list_tasks(conn, limit=100)
            if task.get("kind") in ("dev_patch", "dev_test", "dev_pr", "review")
        ]
        self._json(
            {
                "report": report,
                "report_at": (
                    db.now_iso() if not report_path.is_file()
                    else datetime.fromtimestamp(report_path.stat().st_mtime).astimezone().isoformat(timespec="seconds")
                ),
                "prs": report.get("prs") or [],
                "failed_runs": report.get("failed_runs") or [],
                "summary": report.get("summary") or {},
                "dev_tasks": dev_tasks,
                "now": db.now_iso(),
            }
        )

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


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _display_path(path: Path, root: Path) -> str:
    """작업 폴더 안이면 상대 경로로, 바깥이면 파일 이름만 보여 줍니다."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix() or "."
    except (ValueError, OSError):
        return path.name


def spawn_relay(db_path: Path, cycles: int = 0, max_tasks: int = 0, interval: float = 30.0) -> int:
    """24시간 릴레이를 백그라운드로 시작하고 PID 를 돌려줍니다."""
    log_dir = db_path.parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"relay-{datetime.now():%Y%m%d-%H%M%S}.log"
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    command = [
        sys.executable,
        str(REPO_ROOT / "scripts" / "run_24h.py"),
        "run",
        "--cycles",
        str(int(cycles)),
        "--max-tasks",
        str(int(max_tasks)),
        "--interval",
        str(float(interval)),
        "--db",
        str(db_path),
        "--clear-stop",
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


def create_server(
    db_path: str | os.PathLike[str] | None = None,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    pipelines_dir: str | os.PathLike[str] | None = None,
    launcher: Callable[[Path, Path], int] | None = None,
    config_root: str | os.PathLike[str] | None = None,
    work_root: str | os.PathLike[str] | None = None,
    relay_launcher: Callable[[Path, int, int], int] | None = None,
) -> ThreadingHTTPServer:
    """대시보드 서버를 만듭니다 (아직 서브 루프를 돌리지 않음).

    ``config_root`` 는 ``config/`` 를 찾을 기준 폴더 (기본 저장소 루트),
    ``work_root`` 는 감시 폴더의 상대 경로 기준 (기본 저장소 루트)입니다.
    """
    target_db = Path(db_path).expanduser() if db_path else db.default_db_path()
    conn = db.connect(target_db)  # 표가 없으면 여기서 만듭니다.
    conn.close()
    server = ThreadingHTTPServer((host, int(port)), DashboardHandler)
    server.daemon_threads = True
    server.db_path = target_db  # type: ignore[attr-defined]
    server.pipelines_dir = Path(pipelines_dir).expanduser() if pipelines_dir else REPO_ROOT / "pipelines"  # type: ignore[attr-defined]
    server.launcher = launcher or spawn_pipeline  # type: ignore[attr-defined]
    server.relay_launcher = relay_launcher or spawn_relay  # type: ignore[attr-defined]
    server.config_root = Path(config_root).expanduser() if config_root else REPO_ROOT  # type: ignore[attr-defined]
    server.work_root = Path(work_root).expanduser() if work_root else REPO_ROOT  # type: ignore[attr-defined]
    return server


def main(argv: list[str] | None = None) -> int:
    import argparse
    import webbrowser

    parser = argparse.ArgumentParser(description="Jin 지역 대시보드 (127.0.0.1 전용)")
    parser.add_argument("--host", default=DEFAULT_HOST, help="바인딩 주소 (기본 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="포트 (기본 8787)")
    parser.add_argument("--db", help="SQLite 파일 경로 (기본 data/loop_runs.db)")
    parser.add_argument("--pipelines", help="파이프라인 폴더 (기본 pipelines/)")
    parser.add_argument("--config", help="설정 폴더 기준 (기본 저장소 루트의 config/)")
    parser.add_argument("--open", action="store_true", help="브라우저를 엽니다")
    args = parser.parse_args(argv)

    server = create_server(
        db_path=args.db, host=args.host, port=args.port, pipelines_dir=args.pipelines,
        config_root=args.config,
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
