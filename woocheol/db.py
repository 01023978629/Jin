"""SQLite 실행 기록 저장소.

`data/loop_runs.db` 한 파일에 모든 실행을 남깁니다. 운영부(Python)는 이 파일을
읽기 전용으로 열어 화면에 표시하면 되고, 쓰기는 `scripts/run_loop.py` 만 합니다.

표 두 개:

- ``runs``     — 실행 한 번에 한 줄 (종류, 상태, 판정, 소요 시간, 오류)
- ``findings`` — 실행에서 나온 지적 사항 (러너 result.json 의 findings)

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

SCHEMA_VERSION = "1"
DEFAULT_DB_NAME = "loop_runs.db"

STATUSES = ("running", "completed", "failed", "interrupted", "abandoned")
VERDICTS = ("APPROVED", "REVISE", "BLOCKED")
KINDS = ("review", "build", "inspect", "check", "roles", "env", "verify")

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

CREATE VIEW IF NOT EXISTS v_latest_runs AS
    SELECT * FROM runs ORDER BY id DESC;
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
        # WAL 은 동시 읽기에 유리하지만 네트워크·동기화 폴더에서는 실패할 수 있습니다.
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.DatabaseError:
        pass
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    ensure_schema(conn)
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,)
        )
    elif str(row["value"]) != SCHEMA_VERSION:
        raise SchemaError(
            f"DB 스키마 버전이 {row['value']} 인데 코드는 {SCHEMA_VERSION} 입니다. "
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


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    if value.get("detail"):
        try:
            value["detail"] = json.loads(value["detail"])
        except ValueError:
            pass
    return value
