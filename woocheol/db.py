"""SQLite 실행 기록 저장소.

`data/loop_runs.db` 한 파일에 모든 실행·현장·사례·알림을 남깁니다. 운영부(Python)는
이 파일을 읽기 전용으로 열어 화면에 표시하면 되고, 쓰기는 이 저장소의 스크립트만 합니다.

표:

- ``runs``           — 실행 한 번에 한 줄 (파이프라인·검토·빌드·화면 검증 등)
- ``findings``       — 실행에서 나온 지적 사항
- ``pipeline_steps`` — 파이프라인 단계별 체크포인트 (재개·중단 복구용)
- ``sites``          — 현장 (거래처·주소·상태)
- ``cases``          — 시공 사례 (현장에 연결, 사진·작업 종류·상태)
- ``alerts``         — 오류·한도·완료 알림 큐 (운영부가 읽어 표시)
- ``watcher_state``  — 폴더 감시가 마지막으로 본 파일 크기·수정시각·해시 (v3)
- ``backups``        — DB 백업 기록 (경로·크기·만든 시각, v3)
- ``work_queue``     — 클로드가 정하고 코덱스가 집어 가는 일감 큐 (v4)
- ``approval_queue`` — 대표 승인이 필요한 일 (병합·게시·돈, v4)
- ``relay_runs``     — 24시간 3AI 릴레이 실행과 심장박동·체크포인트 (v4)
- ``one_cycle_sites``— 원싸이클 7단계 현장 판정 결과 (v4)
- ``publish_queue``  — 채널 게시 큐와 당근 하루 5건 한도 (v4)
- ``meta``           — 스키마 버전

시간은 모두 ISO 8601 문자열에 로컬 시간대 오프셋을 붙여 저장합니다
(예: ``2026-12-10T13:05:00+09:00``). 정렬·비교에는 ``started_epoch`` 를 쓰세요.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping

SCHEMA_VERSION = "4"
MIGRATABLE_VERSIONS = ("1", "2", "3")
DEFAULT_DB_NAME = "loop_runs.db"

STATUSES = ("running", "completed", "failed", "interrupted", "abandoned")
VERDICTS = ("APPROVED", "REVISE", "BLOCKED")
KINDS = (
    "review",
    "build",
    "inspect",
    "check",
    "roles",
    "env",
    "verify",
    "pipeline",
    "qa",
    "sync",
    "sanitize",
    "estimate",
)

STEP_STATUSES = ("pending", "running", "completed", "failed", "skipped")
ALERT_KINDS = ("error", "quota", "completed", "info")
ALERT_SEVERITIES = ("info", "warning", "critical")
SITE_STATUSES = ("active", "paused", "done")
CASE_STATUSES = ("draft", "ready", "published")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kind          TEXT NOT NULL,
    mode          TEXT,
    host          TEXT,
    builder       TEXT,
    provider      TEXT,
    plan_path     TEXT,
    plan_sha256   TEXT,
    status        TEXT NOT NULL,
    verdict       TEXT,
    exit_code     INTEGER,
    artifacts     TEXT,
    error         TEXT,
    detail        TEXT,
    started_at    TEXT NOT NULL,
    started_epoch REAL NOT NULL,
    finished_at   TEXT,
    duration_s    REAL
);

CREATE INDEX IF NOT EXISTS ix_runs_started ON runs(started_epoch DESC);
CREATE INDEX IF NOT EXISTS ix_runs_status  ON runs(status);
CREATE INDEX IF NOT EXISTS ix_runs_kind    ON runs(kind);

CREATE TABLE IF NOT EXISTS findings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id     INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    finding_id TEXT NOT NULL,
    severity   TEXT NOT NULL,
    path       TEXT,
    evidence   TEXT,
    fix        TEXT
);

CREATE INDEX IF NOT EXISTS ix_findings_run ON findings(run_id, severity);

CREATE TABLE IF NOT EXISTS pipeline_steps (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    step_id     TEXT NOT NULL,
    name        TEXT,
    idx         INTEGER,
    kind        TEXT,
    status      TEXT NOT NULL,
    attempt     INTEGER NOT NULL DEFAULT 0,
    provider    TEXT,
    exit_code   INTEGER,
    output      TEXT,
    checkpoint  TEXT,
    error       TEXT,
    started_at  TEXT,
    finished_at TEXT,
    duration_s  REAL,
    UNIQUE(run_id, step_id)
);

CREATE INDEX IF NOT EXISTS ix_steps_run ON pipeline_steps(run_id, idx);

CREATE TABLE IF NOT EXISTS sites (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    site_key   TEXT NOT NULL UNIQUE,
    name       TEXT NOT NULL,
    address    TEXT,
    contact    TEXT,
    status     TEXT NOT NULL DEFAULT 'active',
    notes      TEXT,
    data       TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_sites_status ON sites(status);

CREATE TABLE IF NOT EXISTS cases (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    case_key    TEXT NOT NULL UNIQUE,
    site_key    TEXT,
    title       TEXT NOT NULL,
    work_type   TEXT,
    work_date   TEXT,
    status      TEXT NOT NULL DEFAULT 'draft',
    photo_count INTEGER NOT NULL DEFAULT 0,
    notes       TEXT,
    data        TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_cases_site   ON cases(site_key);
CREATE INDEX IF NOT EXISTS ix_cases_status ON cases(status);

CREATE TABLE IF NOT EXISTS alerts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    severity   TEXT NOT NULL DEFAULT 'info',
    title      TEXT NOT NULL,
    message    TEXT,
    source     TEXT,
    run_id     INTEGER,
    status     TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    acked_at   TEXT
);

CREATE INDEX IF NOT EXISTS ix_alerts_status ON alerts(status, id DESC);

CREATE TABLE IF NOT EXISTS usage (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    day        TEXT NOT NULL,
    provider   TEXT,
    kind       TEXT,
    units      REAL NOT NULL DEFAULT 1,
    run_id     INTEGER,
    step_id    TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_usage_day ON usage(day);

CREATE TABLE IF NOT EXISTS watcher_state (
    watch_key  TEXT NOT NULL,
    path       TEXT NOT NULL,
    size       INTEGER NOT NULL DEFAULT 0,
    mtime      REAL NOT NULL DEFAULT 0,
    sha256     TEXT,
    seen_at    TEXT NOT NULL,
    PRIMARY KEY (watch_key, path)
);

CREATE TABLE IF NOT EXISTS backups (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    label      TEXT,
    path       TEXT NOT NULL,
    bytes      INTEGER NOT NULL DEFAULT 0,
    kind       TEXT NOT NULL DEFAULT 'db',
    source     TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_backups_created ON backups(created_at DESC, id DESC);

CREATE VIEW IF NOT EXISTS v_latest_runs AS
    SELECT * FROM runs ORDER BY id DESC;

CREATE TABLE IF NOT EXISTS work_queue (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    task_key     TEXT NOT NULL UNIQUE,
    source       TEXT,
    kind         TEXT NOT NULL,
    title        TEXT NOT NULL,
    payload      TEXT,
    priority     INTEGER NOT NULL DEFAULT 5,
    status       TEXT NOT NULL DEFAULT 'queued',
    attempts     INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    worker       TEXT,
    run_id       INTEGER,
    not_before   TEXT,
    lease_until  REAL,
    claimed_at   TEXT,
    finished_at  TEXT,
    error        TEXT,
    result       TEXT,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_work_status ON work_queue(status, priority DESC, id);
CREATE INDEX IF NOT EXISTS ix_work_worker ON work_queue(worker, status);

CREATE TABLE IF NOT EXISTS approval_queue (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    item_key      TEXT NOT NULL UNIQUE,
    kind          TEXT NOT NULL,
    title         TEXT NOT NULL,
    summary       TEXT,
    payload       TEXT,
    risk          TEXT NOT NULL DEFAULT 'medium',
    status        TEXT NOT NULL DEFAULT 'pending',
    requested_by  TEXT,
    run_id        INTEGER,
    decided_by    TEXT,
    decision_note TEXT,
    created_at    TEXT NOT NULL,
    decided_at    TEXT
);

CREATE INDEX IF NOT EXISTS ix_approval_status ON approval_queue(status, id DESC);
CREATE INDEX IF NOT EXISTS ix_approval_kind   ON approval_queue(kind, status);

CREATE TABLE IF NOT EXISTS relay_runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_key        TEXT,
    status           TEXT NOT NULL,
    stage            TEXT,
    active_provider  TEXT,
    workers          TEXT,
    cycles_completed INTEGER NOT NULL DEFAULT 0,
    tasks_done       INTEGER NOT NULL DEFAULT 0,
    tasks_failed     INTEGER NOT NULL DEFAULT 0,
    checkpoint       TEXT,
    detail           TEXT,
    error            TEXT,
    started_at       TEXT NOT NULL,
    started_epoch    REAL NOT NULL,
    heartbeat_at     TEXT,
    finished_at      TEXT,
    duration_s       REAL
);

CREATE INDEX IF NOT EXISTS ix_relay_status ON relay_runs(status, id DESC);

CREATE TABLE IF NOT EXISTS one_cycle_sites (
    site_key    TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    aliases     TEXT,
    sources     TEXT,
    stages      TEXT,
    open_stages TEXT,
    blocked     TEXT,
    work_date   TEXT,
    partner     TEXT,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_one_cycle_open ON one_cycle_sites(work_date DESC);

CREATE TABLE IF NOT EXISTS publish_queue (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key     TEXT UNIQUE,
    channel       TEXT NOT NULL,
    case_key      TEXT,
    title         TEXT,
    body          TEXT,
    status        TEXT NOT NULL DEFAULT 'queued',
    scheduled_for TEXT,
    posted_at     TEXT,
    url           TEXT,
    origin        TEXT NOT NULL DEFAULT 'local',
    approval_id   INTEGER,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_publish_channel_day ON publish_queue(channel, scheduled_for);
CREATE INDEX IF NOT EXISTS ix_publish_status ON publish_queue(status, id DESC);
"""


class SchemaError(RuntimeError):
    """DB 의 스키마 버전이 이 코드와 다를 때."""


def default_db_path() -> Path:
    """기본 DB 경로. ``WOOCHEOL_DB`` 환경 변수로 덮어쓸 수 있습니다."""
    override = os.environ.get("WOOCHEOL_DB")
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parents[1] / "data" / DEFAULT_DB_NAME


def now_iso() -> str:
    """현지 시간대가 붙은 ISO 8601 문자열."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def connect(path: str | os.PathLike[str] | None = None) -> sqlite3.Connection:
    """DB 를 열고 스키마를 보장합니다. 폴더가 없으면 만듭니다."""
    target = Path(path).expanduser() if path else default_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        try:
            # WAL 은 동시 읽기에 유리하지만 네트워크·동기화 폴더에서는 실패할 수 있습니다.
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        ensure_schema(conn)
    except BaseException:
        # 스키마가 안 맞는 등으로 못 열면 연결을 닫습니다. 안 닫으면 Windows 에서 DB 파일이 잠긴 채로 남습니다.
        conn.close()
        raise
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    """스키마를 만들고, 예전 DB 는 새 표를 더해 v3 로 올립니다 (기존 행 보존)."""
    conn.executescript(_SCHEMA)
    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,)
        )
    else:
        current = str(row["value"])
        if current == SCHEMA_VERSION:
            pass
        elif current in MIGRATABLE_VERSIONS:
            # v1·v2 → v3: 표만 더하고 기존 행은 그대로 둡니다 (CREATE IF NOT EXISTS).
            conn.execute(
                "UPDATE meta SET value = ? WHERE key = 'schema_version'", (SCHEMA_VERSION,)
            )
        else:
            raise SchemaError(
                f"DB 스키마 버전이 {current} 인데 코드는 {SCHEMA_VERSION} 입니다. "
                "기존 DB 를 백업하고 새로 만드세요."
            )
    conn.commit()


def schema_version(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    return str(row["value"]) if row else None


def _json(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _loads(value: Any) -> Any:
    if not value:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- runs


def start_run(
    conn: sqlite3.Connection,
    kind: str,
    *,
    mode: str | None = None,
    host: str | None = None,
    builder: str | None = None,
    provider: str | None = None,
    plan_path: str | os.PathLike[str] | None = None,
    plan_sha256: str | None = None,
    artifacts: str | os.PathLike[str] | None = None,
    detail: Mapping[str, Any] | None = None,
) -> int:
    """실행 시작을 기록하고 ``runs.id`` 를 돌려줍니다."""
    started = datetime.now().astimezone()
    cur = conn.execute(
        """
        INSERT INTO runs (kind, mode, host, builder, provider, plan_path, plan_sha256,
                          status, artifacts, detail, started_at, started_epoch)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'running', ?, ?, ?, ?)
        """,
        (
            kind,
            mode,
            host,
            builder,
            provider,
            str(plan_path) if plan_path else None,
            plan_sha256,
            str(artifacts) if artifacts else None,
            _json(dict(detail)) if detail else None,
            started.isoformat(timespec="seconds"),
            started.timestamp(),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    status: str,
    *,
    exit_code: int | None = None,
    verdict: str | None = None,
    error: str | None = None,
    detail: Mapping[str, Any] | None = None,
    duration_s: float | None = None,
) -> None:
    """실행 종료를 기록합니다. ``detail`` 을 주면 기존 값을 대체합니다."""
    if status not in STATUSES:
        raise ValueError(f"알 수 없는 상태: {status}")
    row = conn.execute("SELECT started_epoch FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise KeyError(f"runs.id={run_id} 가 없습니다")
    if duration_s is None:
        duration_s = round(datetime.now().timestamp() - float(row["started_epoch"]), 2)
    conn.execute(
        """
        UPDATE runs
           SET status = ?, exit_code = ?, verdict = ?, error = ?,
               detail = COALESCE(?, detail), finished_at = ?, duration_s = ?
         WHERE id = ?
        """,
        (
            status,
            exit_code,
            verdict,
            error,
            _json(dict(detail)) if detail is not None else None,
            now_iso(),
            round(float(duration_s), 2),
            run_id,
        ),
    )
    conn.commit()


def set_run_artifacts(conn: sqlite3.Connection, run_id: int, artifacts: str | os.PathLike[str]) -> None:
    """산출물 폴더를 나중에 붙입니다 (파이프라인 로그 폴더는 run id 가 생긴 뒤 정해집니다)."""
    conn.execute("UPDATE runs SET artifacts = ? WHERE id = ?", (str(artifacts), int(run_id)))
    conn.commit()


def reopen_run(conn: sqlite3.Connection, run_id: int, detail: Mapping[str, Any] | None = None) -> None:
    """중단·실패한 실행을 이어서 돌릴 때 다시 ``running`` 으로 되돌립니다."""
    conn.execute(
        """
        UPDATE runs
           SET status = 'running', finished_at = NULL, error = NULL,
               exit_code = NULL, duration_s = NULL,
               detail = COALESCE(?, detail)
         WHERE id = ?
        """,
        (_json(dict(detail)) if detail is not None else None, run_id),
    )
    conn.commit()


def add_findings(conn: sqlite3.Connection, run_id: int, findings: Iterable[Mapping[str, Any]]) -> int:
    """한 실행의 지적 사항을 저장하고 저장한 개수를 돌려줍니다."""
    rows = []
    for item in findings or []:
        if not isinstance(item, Mapping):
            continue
        rows.append(
            (
                run_id,
                str(item.get("id") or ""),
                str(item.get("severity") or ""),
                str(item.get("path") or ""),
                str(item.get("evidence") or ""),
                str(item.get("fix") or ""),
            )
        )
    if not rows:
        return 0
    conn.executemany(
        "INSERT INTO findings (run_id, finding_id, severity, path, evidence, fix) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    return len(rows)


def get_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    return _row_to_dict(row) if row else None


def recent_runs(
    conn: sqlite3.Connection, limit: int = 20, kind: str | None = None
) -> list[dict[str, Any]]:
    if kind:
        rows = conn.execute(
            "SELECT * FROM runs WHERE kind = ? ORDER BY id DESC LIMIT ?", (kind, int(limit))
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
    return [_row_to_dict(row) for row in rows]


def run_findings(conn: sqlite3.Connection, run_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT finding_id, severity, path, evidence, fix FROM findings "
        "WHERE run_id = ? ORDER BY id",
        (run_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def recent_findings(
    conn: sqlite3.Connection, limit: int = 50, severity: str | None = None
) -> list[dict[str, Any]]:
    """여러 실행을 가로질러 최근 지적 사항을 봅니다 (대시보드용)."""
    sql = (
        "SELECT f.id, f.run_id, f.finding_id, f.severity, f.path, f.evidence, f.fix, "
        "       r.kind AS run_kind, r.started_at AS run_started_at "
        "  FROM findings f JOIN runs r ON r.id = f.run_id"
    )
    params: list[Any] = []
    if severity:
        sql += " WHERE f.severity = ?"
        params.append(severity)
    sql += " ORDER BY f.id DESC LIMIT ?"
    params.append(int(limit))
    return [dict(row) for row in conn.execute(sql, params)]


def stats(conn: sqlite3.Connection) -> dict[str, Any]:
    """운영부 대시보드용 요약."""
    by_status = {
        row["status"]: row["n"]
        for row in conn.execute("SELECT status, COUNT(*) AS n FROM runs GROUP BY status")
    }
    by_verdict = {
        row["verdict"]: row["n"]
        for row in conn.execute(
            "SELECT verdict, COUNT(*) AS n FROM runs WHERE verdict IS NOT NULL GROUP BY verdict"
        )
    }
    last = conn.execute("SELECT MAX(started_at) AS t FROM runs").fetchone()
    return {
        "total": sum(by_status.values()),
        "by_status": by_status,
        "by_verdict": by_verdict,
        "last_started_at": last["t"] if last else None,
    }


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    """표별 행 수 — 대시보드 카드에 씁니다."""
    def one(sql: str, *params: Any) -> int:
        row = conn.execute(sql, params).fetchone()
        return int(row[0]) if row else 0

    return {
        "runs": one("SELECT COUNT(*) FROM runs"),
        "findings": one("SELECT COUNT(*) FROM findings"),
        "sites": one("SELECT COUNT(*) FROM sites"),
        "cases": one("SELECT COUNT(*) FROM cases"),
        "open_alerts": one("SELECT COUNT(*) FROM alerts WHERE status = 'open'"),
        "work_queued": one("SELECT COUNT(*) FROM work_queue WHERE status = 'queued'"),
        "approvals_pending": one("SELECT COUNT(*) FROM approval_queue WHERE status = 'pending'"),
        "one_cycle_open": one(
            "SELECT COUNT(*) FROM one_cycle_sites"
            " WHERE open_stages IS NOT NULL AND open_stages NOT IN ('[]', '')"
        ),
        "publish_queued": one("SELECT COUNT(*) FROM publish_queue WHERE status IN ('queued', 'staged')"),
    }


def close_stale(
    conn: sqlite3.Connection, minutes: int = 180, status: str = "abandoned"
) -> int:
    """오래 ``running`` 으로 남은 행을 정리합니다.

    작업 스케줄러가 창을 닫거나 PC 가 꺼져 래퍼가 끝을 못 남긴 경우입니다.
    """
    cutoff = (datetime.now().astimezone() - timedelta(minutes=minutes)).timestamp()
    cur = conn.execute(
        """
        UPDATE runs
           SET status = ?, error = COALESCE(error, '래퍼가 종료를 기록하지 못했습니다'),
               finished_at = ?, duration_s = ROUND(? - started_epoch, 2)
         WHERE status = 'running' AND started_epoch < ?
        """,
        (status, now_iso(), datetime.now().timestamp(), cutoff),
    )
    conn.commit()
    return cur.rowcount


# ---------------------------------------------------------------- pipeline steps


def begin_step(
    conn: sqlite3.Connection,
    run_id: int,
    step_id: str,
    *,
    name: str | None = None,
    idx: int | None = None,
    kind: str | None = None,
    provider: str | None = None,
    attempt: int = 1,
) -> None:
    """단계 실행 시작을 체크포인트에 남깁니다 (없으면 만들고, 있으면 갱신)."""
    conn.execute(
        """
        INSERT INTO pipeline_steps (run_id, step_id, name, idx, kind, status, attempt,
                                    provider, started_at)
        VALUES (?, ?, ?, ?, ?, 'running', ?, ?, ?)
        ON CONFLICT(run_id, step_id) DO UPDATE SET
            name = COALESCE(excluded.name, pipeline_steps.name),
            idx = COALESCE(excluded.idx, pipeline_steps.idx),
            kind = COALESCE(excluded.kind, pipeline_steps.kind),
            status = 'running',
            attempt = excluded.attempt,
            provider = COALESCE(excluded.provider, pipeline_steps.provider),
            started_at = excluded.started_at,
            finished_at = NULL,
            duration_s = NULL,
            error = NULL
        """,
        (run_id, step_id, name, idx, kind, int(attempt), provider, now_iso()),
    )
    conn.commit()


def finish_step(
    conn: sqlite3.Connection,
    run_id: int,
    step_id: str,
    status: str,
    *,
    exit_code: int | None = None,
    output: str | None = None,
    checkpoint: Mapping[str, Any] | None = None,
    error: str | None = None,
    provider: str | None = None,
    duration_s: float | None = None,
) -> None:
    """단계 결과를 체크포인트에 남깁니다."""
    if status not in STEP_STATUSES:
        raise ValueError(f"알 수 없는 단계 상태: {status}")
    if duration_s is None:
        row = conn.execute(
            "SELECT started_at FROM pipeline_steps WHERE run_id = ? AND step_id = ?",
            (run_id, step_id),
        ).fetchone()
        duration_s = _elapsed_since(row["started_at"]) if row and row["started_at"] else None
    conn.execute(
        """
        UPDATE pipeline_steps
           SET status = ?, exit_code = ?, output = ?, checkpoint = ?, error = ?,
               provider = COALESCE(?, provider), finished_at = ?, duration_s = ?
         WHERE run_id = ? AND step_id = ?
        """,
        (
            status,
            exit_code,
            output,
            _json(dict(checkpoint)) if checkpoint is not None else None,
            error,
            provider,
            now_iso(),
            round(float(duration_s), 2) if duration_s is not None else None,
            run_id,
            step_id,
        ),
    )
    conn.commit()


def step_rows(conn: sqlite3.Connection, run_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM pipeline_steps WHERE run_id = ? ORDER BY COALESCE(idx, 9999), id",
        (run_id,),
    ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["checkpoint"] = _loads(item.get("checkpoint"))
        result.append(item)
    return result


def completed_step_ids(conn: sqlite3.Connection, run_id: int) -> set[str]:
    return {
        row["step_id"]
        for row in conn.execute(
            "SELECT step_id FROM pipeline_steps WHERE run_id = ? AND status = 'completed'",
            (run_id,),
        )
    }


# ---------------------------------------------------------------- sites / cases


def upsert_site(
    conn: sqlite3.Connection,
    *,
    site_key: str,
    name: str,
    address: str | None = None,
    contact: str | None = None,
    status: str = "active",
    notes: str | None = None,
    data: Mapping[str, Any] | None = None,
) -> int:
    """현장을 키 기준으로 넣거나 갱신합니다. 기존 행은 지우지 않습니다."""
    if not str(site_key or "").strip():
        raise ValueError("site_key 가 필요합니다")
    if not str(name or "").strip():
        raise ValueError("name 이 필요합니다")
    if status not in SITE_STATUSES:
        raise ValueError(f"알 수 없는 현장 상태: {status}")
    stamp = now_iso()
    conn.execute(
        """
        INSERT INTO sites (site_key, name, address, contact, status, notes, data,
                           created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(site_key) DO UPDATE SET
            name = excluded.name,
            address = COALESCE(excluded.address, sites.address),
            contact = COALESCE(excluded.contact, sites.contact),
            status = excluded.status,
            notes = COALESCE(excluded.notes, sites.notes),
            data = COALESCE(excluded.data, sites.data),
            updated_at = excluded.updated_at
        """,
        (
            str(site_key).strip(),
            str(name).strip(),
            address,
            contact,
            status,
            notes,
            _json(dict(data)) if data is not None else None,
            stamp,
            stamp,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT id FROM sites WHERE site_key = ?", (str(site_key).strip(),)).fetchone()
    return int(row["id"])


def upsert_case(
    conn: sqlite3.Connection,
    *,
    case_key: str,
    title: str,
    site_key: str | None = None,
    work_type: str | None = None,
    work_date: str | None = None,
    status: str = "draft",
    notes: str | None = None,
    photo_count: int = 0,
    data: Mapping[str, Any] | None = None,
) -> int:
    """사례를 키 기준으로 넣거나 갱신합니다."""
    if not str(case_key or "").strip():
        raise ValueError("case_key 가 필요합니다")
    if not str(title or "").strip():
        raise ValueError("title 이 필요합니다")
    if status not in CASE_STATUSES:
        raise ValueError(f"알 수 없는 사례 상태: {status}")
    stamp = now_iso()
    conn.execute(
        """
        INSERT INTO cases (case_key, site_key, title, work_type, work_date, status,
                           photo_count, notes, data, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(case_key) DO UPDATE SET
            site_key = COALESCE(excluded.site_key, cases.site_key),
            title = excluded.title,
            work_type = COALESCE(excluded.work_type, cases.work_type),
            work_date = COALESCE(excluded.work_date, cases.work_date),
            status = excluded.status,
            photo_count = CASE WHEN excluded.photo_count > 0
                               THEN excluded.photo_count ELSE cases.photo_count END,
            notes = COALESCE(excluded.notes, cases.notes),
            data = COALESCE(excluded.data, cases.data),
            updated_at = excluded.updated_at
        """,
        (
            str(case_key).strip(),
            site_key,
            str(title).strip(),
            work_type,
            work_date,
            status,
            int(photo_count),
            notes,
            _json(dict(data)) if data is not None else None,
            stamp,
            stamp,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT id FROM cases WHERE case_key = ?", (str(case_key).strip(),)).fetchone()
    return int(row["id"])


def get_site(conn: sqlite3.Connection, site_key: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM sites WHERE site_key = ?", (site_key,)).fetchone()
    return _decode_row(row) if row else None


def list_sites(conn: sqlite3.Connection, limit: int = 200, status: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM sites"
    params: list[Any] = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY updated_at DESC, id DESC LIMIT ?"
    params.append(int(limit))
    return [_decode_row(row) for row in conn.execute(sql, params)]


def list_cases(
    conn: sqlite3.Connection, limit: int = 200, site_key: str | None = None, status: str | None = None
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if site_key:
        clauses.append("site_key = ?")
        params.append(site_key)
    if status:
        clauses.append("status = ?")
        params.append(status)
    sql = "SELECT * FROM cases"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY COALESCE(work_date, created_at) DESC, id DESC LIMIT ?"
    params.append(int(limit))
    return [_decode_row(row) for row in conn.execute(sql, params)]


def _decode_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    if "data" in item:
        item["data"] = _loads(item.get("data"))
    return item


# ---------------------------------------------------------------- alerts


def add_alert(
    conn: sqlite3.Connection,
    kind: str,
    title: str,
    *,
    message: str | None = None,
    severity: str = "info",
    source: str | None = None,
    run_id: int | None = None,
) -> int:
    """운영부 알림 큐에 한 줄 넣습니다. 같은 알림이라도 지우지 않고 쌓습니다."""
    if kind not in ALERT_KINDS:
        raise ValueError(f"알 수 없는 알림 종류: {kind}")
    if severity not in ALERT_SEVERITIES:
        raise ValueError(f"알 수 없는 심각도: {severity}")
    cur = conn.execute(
        """
        INSERT INTO alerts (kind, severity, title, message, source, run_id, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 'open', ?)
        """,
        (kind, severity, str(title), message, source, run_id, now_iso()),
    )
    conn.commit()
    return int(cur.lastrowid)


def record_usage(
    conn: sqlite3.Connection,
    *,
    provider: str | None,
    kind: str,
    units: float = 1.0,
    run_id: int | None = None,
    step_id: str | None = None,
) -> None:
    """모델 호출 한 번을 사용량 원장에 남깁니다 (하루 단위 집계)."""
    day = datetime.now().astimezone().date().isoformat()
    conn.execute(
        "INSERT INTO usage (day, provider, kind, units, run_id, step_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (day, provider, kind, float(units), run_id, step_id, now_iso()),
    )
    conn.commit()


def usage_today(conn: sqlite3.Connection, budget: int | None = None) -> dict[str, Any]:
    """오늘 모델 호출 수와 예산 대비 비율.

    Claude/Codex 구독 잔여량은 스크립트에 공개되지 않습니다. 이 값은 로컬에서
    정한 하루 호출 예산(``budget``)에 대한 사용률이고, 파이프라인이 이 비율이
    ``max_usage_pct`` 를 넘으면 새 모델 단계를 시작하지 않습니다.
    """
    day = datetime.now().astimezone().date().isoformat()
    row = conn.execute(
        "SELECT COUNT(*) AS calls, COALESCE(SUM(units), 0) AS units FROM usage WHERE day = ?",
        (day,),
    ).fetchone()
    by_provider = {
        (item["provider"] or "-"): item["n"]
        for item in conn.execute(
            "SELECT provider, COUNT(*) AS n FROM usage WHERE day = ? GROUP BY provider", (day,)
        )
    }
    calls = int(row["calls"] or 0)
    units = float(row["units"] or 0)
    pct = round(units / budget * 100, 1) if budget else None
    return {
        "day": day,
        "calls": calls,
        "units": units,
        "budget": budget,
        "pct": pct,
        "by_provider": by_provider,
    }


def list_alerts(
    conn: sqlite3.Connection, limit: int = 50, status: str | None = "open", kind: str | None = None
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    sql = "SELECT * FROM alerts"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    return [dict(row) for row in conn.execute(sql, params)]


def ack_alert(conn: sqlite3.Connection, alert_id: int) -> bool:
    cur = conn.execute(
        "UPDATE alerts SET status = 'ack', acked_at = ? WHERE id = ? AND status = 'open'",
        (now_iso(), int(alert_id)),
    )
    conn.commit()
    return cur.rowcount > 0


# ---------------------------------------------------------------- watcher state


def watcher_rows(conn: sqlite3.Connection, watch_key: str | None = None) -> dict[str, dict[str, Any]]:
    """감시 상태를 ``path`` 기준 사전으로 돌려줍니다."""
    if watch_key:
        rows = conn.execute(
            "SELECT * FROM watcher_state WHERE watch_key = ?", (watch_key,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM watcher_state").fetchall()
    return {row["path"]: dict(row) for row in rows}


def upsert_watcher_state(
    conn: sqlite3.Connection,
    *,
    watch_key: str,
    path: str,
    size: int = 0,
    mtime: float = 0.0,
    sha256: str | None = None,
) -> None:
    """파일 하나의 마지막으로 본 상태를 남깁니다."""
    conn.execute(
        """
        INSERT INTO watcher_state (watch_key, path, size, mtime, sha256, seen_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(watch_key, path) DO UPDATE SET
            size = excluded.size,
            mtime = excluded.mtime,
            sha256 = COALESCE(excluded.sha256, watcher_state.sha256),
            seen_at = excluded.seen_at
        """,
        (str(watch_key), str(path), int(size), float(mtime), sha256, now_iso()),
    )
    conn.commit()


def delete_watcher_state(conn: sqlite3.Connection, watch_key: str, path: str) -> bool:
    cur = conn.execute(
        "DELETE FROM watcher_state WHERE watch_key = ? AND path = ?", (str(watch_key), str(path))
    )
    conn.commit()
    return cur.rowcount > 0


# ---------------------------------------------------------------- backups


def add_backup(
    conn: sqlite3.Connection,
    path: str | os.PathLike[str],
    *,
    size: int = 0,
    label: str | None = None,
    kind: str = "db",
    source: str | None = None,
) -> int:
    """백업 파일 한 건을 기록합니다 (파일 자체는 지우지 않습니다)."""
    cur = conn.execute(
        """
        INSERT INTO backups (label, path, bytes, kind, source, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (label, str(path), int(size), str(kind), source, now_iso()),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_backups(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM backups ORDER BY id DESC LIMIT ?", (int(limit),)
    ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------- work queue (v4)

WORK_STATUSES = ("queued", "running", "done", "failed", "cancelled", "blocked")
DEFAULT_PRIORITY = 5
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_LEASE_S = 900.0


def _epoch(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except ValueError:
        return None


def _due(value: str | None) -> bool:
    """``not_before`` 가 지났는지 (비어 있으면 바로 할 수 있음)."""
    stamp = _epoch(value)
    return stamp is None or stamp <= datetime.now().timestamp()


def enqueue_task(
    conn: sqlite3.Connection,
    *,
    task_key: str,
    kind: str,
    title: str,
    payload: Mapping[str, Any] | None = None,
    source: str | None = None,
    priority: int = DEFAULT_PRIORITY,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    not_before: str | None = None,
    run_id: int | None = None,
) -> dict[str, Any]:
    """일감을 큐에 넣습니다. 같은 ``task_key`` 가 있으면 그 행을 돌려줍니다.

    이미 있는 일은 다시 넣어도 새 행을 만들지 않습니다(중복 방지). 끝난 일을
    다시 하려면 ``requeue_task`` 로 되살리세요.
    """
    key = str(task_key or "").strip()
    if not key:
        raise ValueError("task_key 가 필요합니다")
    if not str(title or "").strip():
        raise ValueError("title 이 필요합니다")
    stamp = now_iso()
    cur = conn.execute(
        """
        INSERT INTO work_queue (task_key, source, kind, title, payload, priority, status,
                                attempts, max_attempts, run_id, not_before, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, 'queued', 0, ?, ?, ?, ?, ?)
        ON CONFLICT(task_key) DO NOTHING
        """,
        (
            key,
            source,
            str(kind),
            str(title).strip(),
            _json(dict(payload)) if payload is not None else None,
            int(priority),
            max(1, int(max_attempts)),
            run_id,
            not_before,
            stamp,
            stamp,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM work_queue WHERE task_key = ?", (key,)).fetchone()
    task = _decode_task(row)
    task["created"] = cur.rowcount > 0
    return task


def _decode_task(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    item = dict(row)
    item["payload"] = _loads(item.get("payload"))
    item["result"] = _loads(item.get("result"))
    return item


def get_task(conn: sqlite3.Connection, task_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM work_queue WHERE id = ?", (int(task_id),)).fetchone()
    return _decode_task(row)


def get_task_by_key(conn: sqlite3.Connection, task_key: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM work_queue WHERE task_key = ?", (str(task_key),)).fetchone()
    return _decode_task(row)


def expire_leases(conn: sqlite3.Connection, now: float | None = None) -> int:
    """임대 시간이 지난 ``running`` 일을 다시 대기로 돌립니다 (PC 꺼짐·중단 복구)."""
    stamp = float(now) if now is not None else datetime.now().timestamp()
    cur = conn.execute(
        """
        UPDATE work_queue
           SET status = 'queued', worker = NULL, lease_until = NULL,
               error = COALESCE(error, '임대 시간이 지나 되돌렸습니다'), updated_at = ?
         WHERE status = 'running' AND lease_until IS NOT NULL AND lease_until < ?
        """,
        (now_iso(), stamp),
    )
    conn.commit()
    return cur.rowcount


def claim_task(
    conn: sqlite3.Connection,
    *,
    worker: str | None = None,
    lease_s: float = DEFAULT_LEASE_S,
    kinds: Iterable[str] | None = None,
    exclude_kinds: Iterable[str] | None = None,
    only_ids: Iterable[int] | None = None,
    now: float | None = None,
) -> dict[str, Any] | None:
    """가장 급한 대기 일감 하나를 집어 ``running`` 으로 바꿉니다.

    우선순위가 높은 것(숫자가 큰 것) 먼저, 같으면 먼저 들어온 것 먼저입니다.
    ``not_before`` 가 아직인 일(한도 대기·재시도 대기)은 건너뜁니다.
    """
    stamp_now = float(now) if now is not None else datetime.now().timestamp()
    expire_leases(conn, now=stamp_now)
    sql = (
        "SELECT * FROM work_queue WHERE status = 'queued' "
        "  AND (not_before IS NULL OR not_before <= ?)"
    )
    params: list[Any] = [now_iso()]
    kinds_list = [str(item) for item in kinds] if kinds else []
    exclude_list = [str(item) for item in exclude_kinds] if exclude_kinds else []
    if kinds_list:
        sql += " AND kind IN (" + ",".join("?" * len(kinds_list)) + ")"
        params.extend(kinds_list)
    if exclude_list:
        sql += " AND kind NOT IN (" + ",".join("?" * len(exclude_list)) + ")"
        params.extend(exclude_list)
    ids_list = [int(item) for item in only_ids] if only_ids else []
    if ids_list:
        sql += " AND id IN (" + ",".join("?" * len(ids_list)) + ")"
        params.extend(ids_list)
    sql += " ORDER BY priority DESC, id ASC LIMIT 1"
    row = conn.execute(sql, params).fetchone()
    if row is None:
        return None
    conn.execute(
        """
        UPDATE work_queue
           SET status = 'running', worker = ?, attempts = attempts + 1,
               claimed_at = ?, lease_until = ?, updated_at = ?
         WHERE id = ? AND status = 'queued'
        """,
        (
            worker,
            now_iso(),
            stamp_now + float(lease_s),
            now_iso(),
            int(row["id"]),
        ),
    )
    conn.commit()
    return get_task(conn, int(row["id"]))


def finish_task(
    conn: sqlite3.Connection,
    task_id: int,
    *,
    result: Mapping[str, Any] | str | None = None,
    status: str = "done",
    worker: str | None = None,
) -> bool:
    """일감을 끝냅니다(``done``·``blocked``·``cancelled``)."""
    if status not in ("done", "blocked", "cancelled"):
        raise ValueError(f"끝 상태로 쓸 수 없습니다: {status}")
    if isinstance(result, Mapping):
        result_text = _json(dict(result))
    else:
        result_text = str(result) if result is not None else None
    cur = conn.execute(
        """
        UPDATE work_queue
           SET status = ?, result = COALESCE(?, result), worker = COALESCE(?, worker),
               lease_until = NULL, finished_at = ?, updated_at = ?, error = NULL
         WHERE id = ? AND status = 'running'
        """,
        (status, result_text, worker, now_iso(), now_iso(), int(task_id)),
    )
    conn.commit()
    return cur.rowcount > 0


def fail_task(
    conn: sqlite3.Connection,
    task_id: int,
    error: str,
    *,
    retry_backoff_s: float = 30.0,
    now: float | None = None,
) -> dict[str, Any] | None:
    """일감 실패. 시도가 남았으면 ``not_before`` 를 미뤄 다시 대기시킵니다."""
    task = get_task(conn, int(task_id))
    if task is None:
        return None
    stamp_now = float(now) if now is not None else datetime.now().timestamp()
    attempts = int(task.get("attempts") or 0)
    max_attempts = int(task.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)
    if attempts >= max_attempts:
        conn.execute(
            """
            UPDATE work_queue
               SET status = 'failed', error = ?, lease_until = NULL,
                   finished_at = ?, updated_at = ?
             WHERE id = ?
            """,
            (str(error), now_iso(), now_iso(), int(task_id)),
        )
        conn.commit()
        return get_task(conn, int(task_id))
    delay = max(0.0, float(retry_backoff_s)) * (2 ** max(0, attempts - 1))
    not_before = datetime.fromtimestamp(stamp_now + delay).astimezone().isoformat(timespec="seconds")
    conn.execute(
        """
        UPDATE work_queue
           SET status = 'queued', error = ?, worker = NULL, lease_until = NULL,
               not_before = ?, updated_at = ?
         WHERE id = ?
        """,
        (str(error), not_before, now_iso(), int(task_id)),
    )
    conn.commit()
    return get_task(conn, int(task_id))


def requeue_task(conn: sqlite3.Connection, task_id: int, *, reset_attempts: bool = True) -> bool:
    """끝난·실패한 일을 다시 대기로 되살립니다."""
    sql = (
        "UPDATE work_queue SET status = 'queued', worker = NULL, not_before = NULL,"
        " lease_until = NULL, finished_at = NULL, error = NULL, updated_at = ?"
    )
    if reset_attempts:
        sql += ", attempts = 0"
    sql += " WHERE id = ?"
    cur = conn.execute(sql, (now_iso(), int(task_id)))
    conn.commit()
    return cur.rowcount > 0


def cancel_task(conn: sqlite3.Connection, task_id: int, reason: str | None = None) -> bool:
    cur = conn.execute(
        """
        UPDATE work_queue SET status = 'cancelled', worker = NULL, lease_until = NULL,
               error = COALESCE(?, error), finished_at = ?, updated_at = ?
         WHERE id = ? AND status IN ('queued', 'running', 'failed', 'blocked')
        """,
        (reason, now_iso(), now_iso(), int(task_id)),
    )
    conn.commit()
    return cur.rowcount > 0


def list_tasks(
    conn: sqlite3.Connection,
    *,
    status: str | None = None,
    kind: str | None = None,
    worker: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(str(status))
    if kind:
        clauses.append("kind = ?")
        params.append(str(kind))
    if worker:
        clauses.append("worker = ?")
        params.append(str(worker))
    sql = "SELECT * FROM work_queue"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY priority DESC, id ASC LIMIT ?"
    params.append(int(limit))
    return [_decode_task(row) for row in conn.execute(sql, params)]  # type: ignore[misc]


def task_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    by_status = {
        row["status"]: int(row["n"])
        for row in conn.execute("SELECT status, COUNT(*) AS n FROM work_queue GROUP BY status")
    }
    due = conn.execute(
        "SELECT COUNT(*) AS n FROM work_queue WHERE status = 'queued'"
        " AND (not_before IS NULL OR not_before <= ?)",
        (now_iso(),),
    ).fetchone()
    return {
        "total": sum(by_status.values()),
        "by_status": by_status,
        "due": int(due["n"]) if due else 0,
    }


# ---------------------------------------------------------------- approval queue (v4)

APPROVAL_STATUSES = ("pending", "approved", "rejected", "cancelled", "expired")
APPROVAL_KINDS = ("merge", "publish", "billing", "deploy", "purchase", "other")
APPROVAL_RISKS = ("low", "medium", "high")


def request_approval(
    conn: sqlite3.Connection,
    *,
    item_key: str,
    kind: str,
    title: str,
    summary: str | None = None,
    payload: Mapping[str, Any] | None = None,
    risk: str = "medium",
    requested_by: str = "claude",
    run_id: int | None = None,
) -> dict[str, Any]:
    """대표 승인 큐에 항목을 넣습니다 (같은 ``item_key`` 는 한 번만)."""
    key = str(item_key or "").strip()
    if not key:
        raise ValueError("item_key 가 필요합니다")
    if kind not in APPROVAL_KINDS:
        raise ValueError(f"알 수 없는 승인 종류: {kind}")
    if risk not in APPROVAL_RISKS:
        raise ValueError(f"알 수 없는 위험도: {risk}")
    if not str(title or "").strip():
        raise ValueError("title 이 필요합니다")
    cur = conn.execute(
        """
        INSERT INTO approval_queue (item_key, kind, title, summary, payload, risk, status,
                                    requested_by, run_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
        ON CONFLICT(item_key) DO NOTHING
        """,
        (
            key,
            str(kind),
            str(title).strip(),
            summary,
            _json(dict(payload)) if payload is not None else None,
            str(risk),
            requested_by,
            run_id,
            now_iso(),
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM approval_queue WHERE item_key = ?", (key,)).fetchone()
    item = _decode_approval(row)
    item["created"] = cur.rowcount > 0
    return item


def _decode_approval(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    item = dict(row)
    item["payload"] = _loads(item.get("payload"))
    return item


def get_approval(conn: sqlite3.Connection, item_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM approval_queue WHERE id = ?", (int(item_id),)).fetchone()
    return _decode_approval(row)


def decide_approval(
    conn: sqlite3.Connection,
    item_id: int,
    *,
    approve: bool,
    decided_by: str = "owner",
    note: str | None = None,
) -> dict[str, Any] | None:
    """대표 결정을 기록합니다. ``pending`` 인 항목만 바꿉니다 (한 번만)."""
    row = conn.execute("SELECT * FROM approval_queue WHERE id = ?", (int(item_id),)).fetchone()
    if row is None:
        return None
    status = "approved" if approve else "rejected"
    if str(row["status"]) != "pending":
        item = _decode_approval(row)
        item["changed"] = False  # type: ignore[index]
        return item
    conn.execute(
        """
        UPDATE approval_queue SET status = ?, decided_by = ?, decision_note = ?, decided_at = ?
         WHERE id = ? AND status = 'pending'
        """,
        (status, decided_by, note, now_iso(), int(item_id)),
    )
    conn.commit()
    item = get_approval(conn, int(item_id))
    item["changed"] = True  # type: ignore[index]
    return item


def list_approvals(
    conn: sqlite3.Connection,
    *,
    status: str | None = "pending",
    kind: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(str(status))
    if kind:
        clauses.append("kind = ?")
        params.append(str(kind))
    sql = "SELECT * FROM approval_queue"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    return [_decode_approval(row) for row in conn.execute(sql, params)]  # type: ignore[misc]


def approval_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    by_status = {
        row["status"]: int(row["n"])
        for row in conn.execute("SELECT status, COUNT(*) AS n FROM approval_queue GROUP BY status")
    }
    by_kind = {
        row["kind"]: int(row["n"])
        for row in conn.execute(
            "SELECT kind, COUNT(*) AS n FROM approval_queue WHERE status = 'pending' GROUP BY kind"
        )
    }
    return {"by_status": by_status, "pending_by_kind": by_kind, "pending": by_status.get("pending", 0)}


def expire_approvals(conn: sqlite3.Connection, hours: float = 72.0) -> int:
    """오래된 대기 항목을 만료 처리합니다 (그대로 두면 쌓이기만 합니다)."""
    cutoff = (datetime.now().astimezone() - timedelta(hours=float(hours))).isoformat(timespec="seconds")
    cur = conn.execute(
        "UPDATE approval_queue SET status = 'expired', decided_at = ?"
        " WHERE status = 'pending' AND created_at < ?",
        (now_iso(), cutoff),
    )
    conn.commit()
    return cur.rowcount


# ---------------------------------------------------------------- relay runs (v4)

RELAY_STATUSES = ("running", "cooldown", "completed", "failed", "interrupted", "stopped")
RELAY_STAGES = ("idle", "plan", "dispatch", "execute", "review", "stage", "cooldown")


def start_relay_run(
    conn: sqlite3.Connection,
    *,
    cycle_key: str | None = None,
    workers: Iterable[str] | None = None,
    detail: Mapping[str, Any] | None = None,
) -> int:
    """24시간 릴레이 실행 하나를 시작합니다."""
    started = datetime.now().astimezone()
    cur = conn.execute(
        """
        INSERT INTO relay_runs (cycle_key, status, stage, workers, checkpoint, detail,
                                started_at, started_epoch, heartbeat_at)
        VALUES (?, 'running', 'idle', ?, ?, ?, ?, ?, ?)
        """,
        (
            cycle_key,
            _json(list(workers)) if workers else None,
            _json({"cycle": 0}),
            _json(dict(detail)) if detail else None,
            started.isoformat(timespec="seconds"),
            started.timestamp(),
            started.isoformat(timespec="seconds"),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def heartbeat_relay(
    conn: sqlite3.Connection,
    relay_id: int,
    *,
    stage: str | None = None,
    status: str | None = None,
    provider: str | None = None,
    checkpoint: Mapping[str, Any] | None = None,
    cycles_completed: int | None = None,
    tasks_done: int | None = None,
    tasks_failed: int | None = None,
    error: str | None = None,
) -> None:
    """심장박동과 단계·체크포인트를 남깁니다 (끊겨도 여기서부터 이어집니다)."""
    if stage is not None and stage not in RELAY_STAGES:
        raise ValueError(f"알 수 없는 릴레이 단계: {stage}")
    if status is not None and status not in RELAY_STATUSES:
        raise ValueError(f"알 수 없는 릴레이 상태: {status}")
    conn.execute(
        """
        UPDATE relay_runs
           SET heartbeat_at = ?,
               stage = COALESCE(?, stage),
               status = COALESCE(?, status),
               active_provider = COALESCE(?, active_provider),
               checkpoint = COALESCE(?, checkpoint),
               cycles_completed = COALESCE(?, cycles_completed),
               tasks_done = COALESCE(?, tasks_done),
               tasks_failed = COALESCE(?, tasks_failed),
               error = COALESCE(?, error)
         WHERE id = ?
        """,
        (
            now_iso(),
            stage,
            status,
            provider,
            _json(dict(checkpoint)) if checkpoint is not None else None,
            cycles_completed,
            tasks_done,
            tasks_failed,
            error,
            int(relay_id),
        ),
    )
    conn.commit()


def finish_relay_run(
    conn: sqlite3.Connection,
    relay_id: int,
    status: str,
    *,
    error: str | None = None,
    detail: Mapping[str, Any] | None = None,
) -> None:
    if status not in RELAY_STATUSES:
        raise ValueError(f"알 수 없는 릴레이 상태: {status}")
    row = conn.execute("SELECT started_epoch FROM relay_runs WHERE id = ?", (int(relay_id),)).fetchone()
    duration = round(datetime.now().timestamp() - float(row["started_epoch"]), 2) if row else None
    conn.execute(
        """
        UPDATE relay_runs
           SET status = ?, error = ?, stage = 'idle', heartbeat_at = ?,
               finished_at = ?, duration_s = ?,
               detail = COALESCE(?, detail)
         WHERE id = ?
        """,
        (
            status,
            error,
            now_iso(),
            now_iso(),
            duration,
            _json(dict(detail)) if detail is not None else None,
            int(relay_id),
        ),
    )
    conn.commit()


def _decode_relay(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    item = dict(row)
    item["workers"] = _loads(item.get("workers")) or []
    item["checkpoint"] = _loads(item.get("checkpoint")) or {}
    item["detail"] = _loads(item.get("detail")) or {}
    for key in ("heartbeat_at", "started_at"):
        stamp = _epoch(item.get(key))
        item[key + "_age_s"] = round(datetime.now().timestamp() - stamp, 1) if stamp else None
    return item


def get_relay_run(conn: sqlite3.Connection, relay_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM relay_runs WHERE id = ?", (int(relay_id),)).fetchone()
    return _decode_relay(row)


def latest_relay_run(conn: sqlite3.Connection) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM relay_runs ORDER BY id DESC LIMIT 1").fetchone()
    return _decode_relay(row)


def list_relay_runs(conn: sqlite3.Connection, limit: int = 20) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM relay_runs ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    return [_decode_relay(row) for row in rows]  # type: ignore[misc]


def mark_relay_interrupted(conn: sqlite3.Connection, minutes: float = 10.0) -> int:
    """심장박동이 끊긴 ``running``·``cooldown`` 릴레이를 중단으로 표시합니다."""
    cutoff = (datetime.now().astimezone() - timedelta(minutes=float(minutes))).timestamp()
    rows = conn.execute(
        "SELECT id, heartbeat_at, started_at FROM relay_runs WHERE status IN ('running', 'cooldown')"
    ).fetchall()
    changed = 0
    for row in rows:
        stamp = _epoch(row["heartbeat_at"]) or _epoch(row["started_at"]) or 0.0
        if stamp < cutoff:
            conn.execute(
                "UPDATE relay_runs SET status = 'interrupted', error = COALESCE(error, '심장박동이 끊겼습니다'),"
                " finished_at = ? WHERE id = ?",
                (now_iso(), int(row["id"])),
            )
            changed += 1
    conn.commit()
    return changed


def resumable_relay_run(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """이어서 돌릴 수 있는 마지막 릴레이(중단·쿨다운)를 찾습니다."""
    row = conn.execute(
        "SELECT * FROM relay_runs WHERE status IN ('interrupted', 'cooldown', 'running')"
        " ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return _decode_relay(row)


# ---------------------------------------------------------------- one-cycle board (v4)


def upsert_one_cycle_site(
    conn: sqlite3.Connection,
    *,
    site_key: str,
    name: str,
    aliases: Iterable[str] | None = None,
    sources: Iterable[str] | None = None,
    stages: Mapping[str, Any] | None = None,
    open_stages: Iterable[str] | None = None,
    blocked: Iterable[Mapping[str, Any]] | None = None,
    work_date: str | None = None,
    partner: str | None = None,
) -> None:
    """원싸이클 판정 한 현장을 저장합니다 (계산은 ``one_cycle`` 모듈이 합니다)."""
    if not str(site_key or "").strip():
        raise ValueError("site_key 가 필요합니다")
    conn.execute(
        """
        INSERT INTO one_cycle_sites (site_key, name, aliases, sources, stages, open_stages,
                                     blocked, work_date, partner, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(site_key) DO UPDATE SET
            name = excluded.name,
            aliases = excluded.aliases,
            sources = excluded.sources,
            stages = excluded.stages,
            open_stages = excluded.open_stages,
            blocked = excluded.blocked,
            work_date = COALESCE(excluded.work_date, one_cycle_sites.work_date),
            partner = COALESCE(excluded.partner, one_cycle_sites.partner),
            updated_at = excluded.updated_at
        """,
        (
            str(site_key).strip(),
            str(name).strip(),
            _json(list(aliases)) if aliases is not None else None,
            _json(list(sources)) if sources is not None else None,
            _json(dict(stages)) if stages is not None else None,
            _json(list(open_stages)) if open_stages is not None else None,
            _json([dict(item) for item in blocked]) if blocked is not None else None,
            work_date,
            partner,
            now_iso(),
        ),
    )
    conn.commit()


def _decode_one_cycle(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    for key in ("aliases", "sources", "stages", "open_stages", "blocked"):
        item[key] = _loads(item.get(key))
    item["aliases"] = item["aliases"] or []
    item["sources"] = item["sources"] or []
    item["stages"] = item["stages"] or {}
    item["open_stages"] = item["open_stages"] or []
    item["blocked"] = item["blocked"] or []
    return item


def list_one_cycle_sites(
    conn: sqlite3.Connection, *, limit: int = 500, only_open: bool = False
) -> list[dict[str, Any]]:
    sql = "SELECT * FROM one_cycle_sites"
    if only_open:
        sql += " WHERE open_stages IS NOT NULL AND open_stages NOT IN ('[]', '')"
    sql += " ORDER BY COALESCE(work_date, '') DESC, site_key LIMIT ?"
    rows = conn.execute(sql, (int(limit),)).fetchall()
    return [_decode_one_cycle(row) for row in rows]


def get_one_cycle_site(conn: sqlite3.Connection, site_key: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM one_cycle_sites WHERE site_key = ?", (str(site_key),)).fetchone()
    return _decode_one_cycle(row) if row else None


def prune_one_cycle_sites(conn: sqlite3.Connection, keep_keys: Iterable[str]) -> int:
    """이번 계산에 없는 현장 판정을 지웁니다 (판정은 언제든 다시 계산됩니다)."""
    keys = [str(key) for key in keep_keys]
    if not keys:
        cur = conn.execute("DELETE FROM one_cycle_sites")
    else:
        marks = ",".join("?" * len(keys))
        cur = conn.execute(f"DELETE FROM one_cycle_sites WHERE site_key NOT IN ({marks})", keys)
    conn.commit()
    return cur.rowcount


# ---------------------------------------------------------------- publish queue (v4)

PUBLISH_STATUSES = ("queued", "staged", "posted", "skipped", "blocked")


def enqueue_publish(
    conn: sqlite3.Connection,
    *,
    channel: str,
    title: str | None = None,
    body: str | None = None,
    case_key: str | None = None,
    scheduled_for: str | None = None,
    dedup_key: str | None = None,
    origin: str = "local",
    approval_id: int | None = None,
    status: str = "queued",
) -> dict[str, Any]:
    """채널 게시 큐에 한 건 넣습니다. 같은 ``dedup_key`` 는 새로 만들지 않습니다."""
    if not str(channel or "").strip():
        raise ValueError("channel 이 필요합니다")
    if status not in PUBLISH_STATUSES:
        raise ValueError(f"알 수 없는 게시 상태: {status}")
    cur = conn.execute(
        """
        INSERT INTO publish_queue (dedup_key, channel, case_key, title, body, status,
                                   scheduled_for, origin, approval_id, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(dedup_key) DO NOTHING
        """,
        (
            dedup_key,
            str(channel).strip(),
            case_key,
            title,
            body,
            status,
            scheduled_for,
            origin,
            approval_id,
            now_iso(),
            now_iso(),
        ),
    )
    conn.commit()
    if dedup_key:
        row = conn.execute("SELECT * FROM publish_queue WHERE dedup_key = ?", (dedup_key,)).fetchone()
    else:
        row = conn.execute("SELECT * FROM publish_queue WHERE id = ?", (int(cur.lastrowid),)).fetchone()
    item = dict(row) if row else {}
    item["created"] = cur.rowcount > 0
    return item


def list_publish(
    conn: sqlite3.Connection,
    *,
    status: str | None = None,
    channel: str | None = None,
    day: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(str(status))
    if channel:
        clauses.append("channel = ?")
        params.append(str(channel))
    if day:
        clauses.append("substr(COALESCE(scheduled_for, posted_at, created_at), 1, 10) = ?")
        params.append(str(day))
    sql = "SELECT * FROM publish_queue"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY COALESCE(scheduled_for, created_at), id LIMIT ?"
    params.append(int(limit))
    return [dict(row) for row in conn.execute(sql, params)]


def mark_publish(
    conn: sqlite3.Connection,
    item_id: int,
    status: str,
    *,
    url: str | None = None,
    posted_at: str | None = None,
) -> bool:
    if status not in PUBLISH_STATUSES:
        raise ValueError(f"알 수 없는 게시 상태: {status}")
    cur = conn.execute(
        """
        UPDATE publish_queue
           SET status = ?, url = COALESCE(?, url),
               posted_at = CASE WHEN ? = 'posted' THEN COALESCE(?, ?) ELSE posted_at END,
               updated_at = ?
         WHERE id = ?
        """,
        (status, url, status, posted_at, now_iso(), now_iso(), int(item_id)),
    )
    conn.commit()
    return cur.rowcount > 0


def publish_counts(conn: sqlite3.Connection, day: str) -> dict[str, int]:
    """그날 채널별로 잡힌(게시·대기) 건수 — 당근 5건 한도 확인용."""
    rows = conn.execute(
        "SELECT channel, COUNT(*) AS n FROM publish_queue "
        " WHERE substr(COALESCE(scheduled_for, posted_at, created_at), 1, 10) = ?"
        "   AND status IN ('queued', 'staged', 'posted') GROUP BY channel",
        (str(day),),
    ).fetchall()
    return {row["channel"]: int(row["n"]) for row in rows}


# ---------------------------------------------------------------- helpers


def summarize_result(record: Mapping[str, Any]) -> dict[str, Any]:
    """러너의 ``result.json`` 을 표에 넣기 좋은 형태로 줄입니다."""
    record = record or {}
    response = record.get("response") if isinstance(record.get("response"), Mapping) else {}
    detail_keys = (
        "cli_version",
        "session_id",
        "requested_model",
        "requested_effort",
        "effective_model",
        "effective_effort",
        "effective_sandbox",
        "usage",
        "elapsed_seconds",
        "provider",
        "roles",
        "exit_code",
        "disabled_mcp_servers",
    )
    detail = {key: record[key] for key in detail_keys if record.get(key) not in (None, [], {})}
    detail["artifacts"] = record.get("artifacts")
    summary = {
        "status": "completed" if record.get("status") == "completed" else "failed",
        "verdict": response.get("verdict"),
        "error": record.get("error"),
        "detail": detail,
        "findings": list(response.get("findings") or []),
    }
    return summary


def _elapsed_since(stamp: str | None) -> float | None:
    if not stamp:
        return None
    try:
        started = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return (datetime.now().astimezone() - started).total_seconds()


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    if value.get("detail"):
        value["detail"] = _loads(value["detail"]) or value["detail"]
    return value
