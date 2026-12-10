"""실행 보고서 — 파이프라인 마지막 단계와 대시보드 내보내기가 같이 씁니다.

``build_report`` 는 DB 에서 실행 한 건의 요약·단계·지적 사항을 모으고,
``render_markdown`` 은 운영부에 붙여 넣기 좋은 Markdown 을 만듭니다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from woocheol import db


def build_report(conn, run_id: int) -> dict[str, Any]:
    run = db.get_run(conn, run_id)
    if run is None:
        raise KeyError(f"runs.id={run_id} 가 없습니다")
    steps = db.step_rows(conn, run_id)
    findings = db.run_findings(conn, run_id)
    detail = run.get("detail") or {}
    return {
        "generated_at": db.now_iso(),
        "run": {
            key: run.get(key)
            for key in (
                "id", "kind", "mode", "status", "verdict", "error", "exit_code",
                "started_at", "finished_at", "duration_s", "artifacts",
            )
        },
        "pipeline": {
            "name": detail.get("pipeline"),
            "title": detail.get("pipeline_title"),
            "path": detail.get("pipeline_path"),
            "max_usage_pct": detail.get("max_usage_pct"),
            "usage_budget_daily": detail.get("usage_budget_daily"),
        },
        "steps": [
            {
                key: step.get(key)
                for key in (
                    "step_id", "name", "kind", "status", "attempt", "provider",
                    "exit_code", "duration_s", "error", "output",
                )
            }
            for step in steps
        ],
        "findings": findings,
    }


def render_markdown(report: Mapping[str, Any]) -> str:
    run = report.get("run") or {}
    pipeline = report.get("pipeline") or {}
    lines = [
        f"# 실행 보고서 — run #{run.get('id')}",
        "",
        f"- 파이프라인: {pipeline.get('title') or pipeline.get('name') or '-'}",
        f"- 상태: {run.get('status')} · 판정: {run.get('verdict') or '-'}",
        f"- 시작: {run.get('started_at')} · 소요: {run.get('duration_s')}초",
    ]
    if pipeline.get("max_usage_pct") is not None:
        lines.append(
            f"- 사용량 상한: {pipeline.get('max_usage_pct')}% / 하루 {pipeline.get('usage_budget_daily')}회"
        )
    if run.get("error"):
        lines.append(f"- 오류: {run['error']}")
    lines += ["", "## 단계", "", "| # | 단계 | 유형 | 상태 | 시도 | 제공자 | 초 |", "|---|---|---|---|---|---|---|"]
    for index, step in enumerate(report.get("steps") or [], 1):
        lines.append(
            "| {n} | {name} | {kind} | {status} | {attempt} | {provider} | {duration} |".format(
                n=index,
                name=step.get("name") or step.get("step_id"),
                kind=step.get("kind") or "-",
                status=step.get("status") or "-",
                attempt=step.get("attempt") or 0,
                provider=step.get("provider") or "-",
                duration=step.get("duration_s") if step.get("duration_s") is not None else "-",
            )
        )
    findings = report.get("findings") or []
    lines += ["", "## 지적 사항", ""]
    if not findings:
        lines.append("없음")
    else:
        for item in findings:
            lines.append(
                f"- **{item.get('severity')}** {item.get('finding_id') or ''} "
                f"`{item.get('path') or '-'}` — {item.get('evidence') or ''}"
            )
            if item.get("fix"):
                lines.append(f"  - 고침: {item['fix']}")
    lines.append("")
    return "\n".join(lines)


def write_pipeline_report(params: Mapping[str, Any], context: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 마지막 단계: 이 실행의 Markdown 보고서를 남깁니다."""
    run_id = int(context.get("run_id") or 0)
    conn = db.connect(str(context.get("db_path") or db.default_db_path()))
    try:
        report = build_report(conn, run_id)
    finally:
        conn.close()
    workdir = Path(str(context.get("workdir") or "."))
    out = Path(str(params.get("out") or f"data/reports/run-{run_id:04d}.md"))
    if not out.is_absolute():
        out = workdir / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_markdown(report), encoding="utf-8")
    json_out = out.with_suffix(".json")
    json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "report": str(out), "json": str(json_out), "run_id": run_id}
