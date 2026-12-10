#!/usr/bin/env python3
"""파이프라인 실행 CLI.

    python scripts/run_pipeline.py list
    python scripts/run_pipeline.py show pipelines/code-review-and-fix.json
    python scripts/run_pipeline.py run pipelines/site-qa-check.json --dry-run
    python scripts/run_pipeline.py run pipelines/code-review-and-fix.json
    python scripts/run_pipeline.py resume 12
    python scripts/run_pipeline.py usage --check

종료 코드: 0 완료 · 1 실패/사용량 상한 · 2 사용법·정의 오류 · 130 사용자 중단
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import db, pipeline, profile_manager  # noqa: E402


def main(argv: Sequence[str] | None = None) -> int:
    _init_console()
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            return cmd_list(args)
        if args.command == "show":
            return cmd_show(args)
        if args.command == "run":
            return cmd_run(args)
        if args.command == "resume":
            return cmd_resume(args)
        if args.command == "usage":
            return cmd_usage(args)
    except pipeline.PipelineError as exc:
        print(f"run_pipeline: {exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        print("\n중단했습니다. 완료된 단계는 체크포인트에 남아 있습니다.", file=sys.stderr)
        return 130
    return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_pipeline.py",
        description="JSON/YAML 파이프라인 실행 (체크포인트·재개·모델 자동 전환)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    listing = sub.add_parser("list", help="pipelines/ 의 템플릿 보기")
    listing.add_argument("--dir", help="파이프라인 폴더 (기본 pipelines/)")
    listing.add_argument("--json", action="store_true")

    show = sub.add_parser("show", help="파이프라인 정의와 실행 순서 보기")
    show.add_argument("file")
    show.add_argument("--json", action="store_true")

    run = sub.add_parser("run", help="파이프라인 실행")
    run.add_argument("file")
    _common_db(run)
    run.add_argument("--cwd", help="단계를 실행할 작업 폴더 (기본: 파이프라인 파일 위치 기준)")
    run.add_argument("--dry-run", action="store_true", help="실행 순서만 확인하고 끝냅니다")
    run.add_argument("--profile", help="이번 실행에 쓸 모듈 프로필 (minimal·field_ops·marketing·full)")
    run.add_argument("--no-profile", action="store_true", help="프로필을 무시하고 모든 단계를 실행")
    run.add_argument("--json", action="store_true", help="결과 요약을 JSON 으로 출력")

    resume = sub.add_parser("resume", help="끊긴 실행을 완료된 단계는 건너뛰고 이어서 실행")
    resume.add_argument("run_id", type=int)
    _common_db(resume)
    resume.add_argument("--force", action="store_true", help="파이프라인 정의가 바뀌었어도 이어서 실행")
    resume.add_argument("--profile", help="이번 실행에 쓸 모듈 프로필")
    resume.add_argument("--no-profile", action="store_true", help="프로필을 무시하고 모든 단계를 실행")
    resume.add_argument("--json", action="store_true")

    usage = sub.add_parser("usage", help="오늘 모델 호출 사용량과 상한 확인")
    _common_db(usage)
    usage.add_argument("--budget", type=int, default=int(os.environ.get("WOOCHEOL_USAGE_BUDGET", pipeline.DEFAULT_USAGE_BUDGET)))
    usage.add_argument("--max-pct", type=float, default=float(os.environ.get("WOOCHEOL_MAX_USAGE_PCT", pipeline.DEFAULT_MAX_USAGE_PCT)))
    usage.add_argument("--check", action="store_true", help="상한을 넘었으면 종료 코드 1")
    usage.add_argument("--json", action="store_true")
    return parser


def _common_db(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", help="SQLite 파일 경로 (기본 data/loop_runs.db, 환경변수 WOOCHEOL_DB)")


def cmd_list(args: argparse.Namespace) -> int:
    items = pipeline.list_pipelines(args.dir)
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0
    if not items:
        print("파이프라인이 없습니다. pipelines/ 폴더를 확인하세요.")
        return 0
    for item in items:
        if item.get("error"):
            print(f"✘ {item['file']} — {item['error']}")
            continue
        print(f"▷ {item['title']} ({item['file']})")
        print(f"   단계 {len(item['steps'])}개 · 사용량 상한 {item['max_usage_pct']:g}% / 하루 {item['usage_budget_daily']}회")
        print("   " + " → ".join(step["id"] for step in item["steps"]))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    definition = pipeline.load_pipeline(args.file)
    info = pipeline.describe(definition)
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    print(f"{info['title']} ({info['name']})")
    if info["description"]:
        print(f"  {info['description']}")
    print(f"  파일: {info['path']}")
    print(f"  작업 폴더: {info['workdir']}")
    print(f"  사용량 상한: {info['max_usage_pct']:g}% / 하루 {info['usage_budget_daily']}회")
    print("  단계:")
    for index, step in enumerate(info["steps"], 1):
        needs = f" ← {', '.join(step['needs'])}" if step["needs"] else ""
        model = f" [{step['provider'] or '-'}→{step['fallback'] or '-'}]" if step["type"] in pipeline.MODEL_STEP_TYPES else ""
        print(f"    {index}. {step['id']} · {step['name']} ({step['type']}){model}{needs}")
    return 0


def _profile_skip(args: argparse.Namespace, file: str) -> dict[str, str]:
    """프로필에서 꺼진 단계 → {단계: 이유}. ``--no-profile`` 이면 아무것도 끄지 않습니다."""
    if getattr(args, "no_profile", False):
        return {}
    info = profile_manager.resolve(profile=getattr(args, "profile", None))
    definition = pipeline.load_pipeline(file)
    reasons = {
        feature["key"]: f"모듈 프로필 '{info['profile']}' 에서 '{feature['label']}' 기능이 꺼짐"
        for feature in info.get("features") or []
        if not feature.get("enabled")
    }
    steps = {step.id for step in definition.steps}
    skip: dict[str, str] = {}
    for feature in info.get("features") or []:
        if feature.get("enabled"):
            continue
        for step in feature.get("steps") or []:
            if step in steps:
                skip[step] = reasons.get(feature["key"], "모듈 프로필에서 꺼진 단계")
    return skip


def cmd_run(args: argparse.Namespace) -> int:
    summary = pipeline.run_pipeline(
        args.file,
        db_path=args.db,
        workdir=args.cwd,
        dry_run=args.dry_run,
        log=None if not args.json else (lambda message: print(message, file=sys.stderr, flush=True)),
        disabled_steps=_profile_skip(args, args.file),
    )
    if args.json:
        print(json.dumps(_json_summary(summary), ensure_ascii=False, indent=2))
    return 0 if summary["status"] in ("completed", "dry-run") else 1


def cmd_resume(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    try:
        row = db.get_run(conn, args.run_id)
    finally:
        conn.close()
    if row is None:
        print(f"run #{args.run_id} 가 없습니다.", file=sys.stderr)
        return 2
    detail = row.get("detail") or {}
    path = detail.get("pipeline_path")
    if row.get("kind") != "pipeline" or not path:
        print(f"run #{args.run_id} 는 파이프라인 실행이 아닙니다.", file=sys.stderr)
        return 2
    summary = pipeline.run_pipeline(
        path,
        db_path=args.db,
        resume=args.run_id,
        force=args.force,
        log=None if not args.json else (lambda message: print(message, file=sys.stderr, flush=True)),
        disabled_steps=_profile_skip(args, path),
    )
    if args.json:
        print(json.dumps(_json_summary(summary), ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "completed" else 1


def cmd_usage(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    try:
        usage = db.usage_today(conn, budget=args.budget)
    finally:
        conn.close()
    over = usage["pct"] is not None and usage["pct"] >= args.max_pct
    if args.json:
        print(json.dumps({**usage, "max_usage_pct": args.max_pct, "over": over}, ensure_ascii=False, indent=2))
    else:
        mark = "⏸ 상한 도달" if over else "✔ 여유 있음"
        print(f"오늘 모델 호출 {usage['calls']}/{usage['budget']}회 · {usage['pct']}% · 상한 {args.max_pct:g}% → {mark}")
        if usage["by_provider"]:
            print("  " + ", ".join(f"{name} {count}회" for name, count in sorted(usage["by_provider"].items())))
        if over:
            print("  새 모델 단계는 시작하지 않습니다. 내일 또는 예산을 올린 뒤 실행하세요.")
    return 1 if (args.check and over) else 0


def _json_summary(summary: dict) -> dict:
    steps = [
        {
            key: step.get(key)
            for key in ("step_id", "name", "kind", "status", "attempt", "provider",
                        "exit_code", "duration_s", "error")
        }
        for step in summary.get("steps") or []
    ]
    return {
        "run_id": summary.get("run_id"),
        "pipeline": summary.get("pipeline"),
        "status": summary.get("status"),
        "error": summary.get("error"),
        "duration_s": summary.get("duration_s"),
        "usage": summary.get("usage"),
        "steps": steps,
    }


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


if __name__ == "__main__":
    raise SystemExit(main())
