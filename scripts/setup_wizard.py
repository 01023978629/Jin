#!/usr/bin/env python3
"""PC 세팅 마법사 — 처음 켠 PC 에 필요한 ``*.local.json`` 초안만 안전하게 만듭니다.

만드는 것(기본: 저장소 ``config/``)::

    config/sources.local.json    카톡봇·현장 앱·만물웹·사례 폴더 경로
    config/relay.local.json      3AI 릴레이 작업자·한도·시간
    config/features.local.json   모듈 프로필·개별 토글

안전 규칙:

- 이미 있는 ``*.local.json`` 은 **덮어쓰지 않습니다**. ``--force`` 를 줘야 바꿉니다.
- 비밀값·전화번호·고객 이름을 넣지 않습니다. 경로와 프로필만 받습니다.
- ``--dry-run`` 이면 무엇을 쓸지 보여 주기만 합니다.

    python scripts/setup_wizard.py                     # 대화형
    python scripts/setup_wizard.py --non-interactive   # 빈 초안 (테스트·자동 설치)
    python scripts/setup_wizard.py --force --profile field_ops

종료 코드: 0 성공 · 2 설정/입력 오류
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from woocheol import profile_manager, settings  # noqa: E402

SOURCE_KEYS = ("kakaobot", "field_app", "manmool", "case_folders")
SOURCE_LABELS = {
    "kakaobot": "카톡봇 폴더",
    "field_app": "현장 앱 JSON (또는 폴더)",
    "manmool": "만물웹 leak-case-index.json (또는 폴더)",
    "case_folders": "드라이브 사례 폴더",
}
DEFAULT_RELAY: dict[str, Any] = {
    "workers": ["codex1", "codex2"],
    "max_tasks_per_cycle": 3,
    "cooldown_s": 600,
    "max_cooldown_s": 21600,
    "retry_backoff_s": 60,
    "lease_s": 900,
    "poll_s": 30,
    "task_timeout_s": 1800,
    "review": True,
}


class WizardError(ValueError):
    """입력이나 설정이 잘못됐을 때."""


def config_dir(root: str | os.PathLike[str]) -> Path:
    return Path(root).expanduser() / "config"


def _read(name: str, root: Path, default: Any) -> dict[str, Any]:
    raw, _ = settings.load_json(name, default, root)
    return dict(raw) if isinstance(raw, Mapping) else dict(default)


def build_sources(base: Mapping[str, Any], answers: Mapping[str, str]) -> dict[str, Any]:
    """경로 답변 → ``sources.local.json`` 초안."""
    payload: dict[str, Any] = {}
    for key in SOURCE_KEYS:
        path = str(answers.get(key) or "").strip()
        if path:
            payload[key] = {"path": path, "enabled": True}
        else:
            payload[key] = {"path": "", "enabled": False}
    payload["partners"] = list(base.get("partners") or ["누수나라", "더케이", "집담"])
    payload["_note"] = (
        "이 PC 전용 자료원 경로입니다(공개 저장소에 올리지 않음). "
        "경로가 비어 있으면 그 자료원은 건너뜁니다."
    )
    return payload


def build_relay(base: Mapping[str, Any], answers: Mapping[str, str]) -> dict[str, Any]:
    """릴레이 초안 — 공개 ``relay.json`` 위에 덮어쓸 값만."""
    payload = {key: base.get(key, value) for key, value in DEFAULT_RELAY.items()}
    workers = str(answers.get("workers") or "").strip()
    if workers:
        payload["workers"] = [item.strip() for item in workers.split(",") if item.strip()]
    payload["_note"] = (
        "이 PC 의 3AI 릴레이 설정입니다(공개 저장소에 올리지 않음). "
        "코덱스2를 다른 계정·CLI 로 돌리려면 commands.codex2 만 바꾸세요."
    )
    if isinstance(base.get("commands"), Mapping):
        payload["commands"] = dict(base["commands"])  # type: ignore[arg-type]
    return payload


def build_features(answers: Mapping[str, str]) -> dict[str, Any]:
    profile = str(answers.get("profile") or "full").strip()
    if profile not in profile_manager.DEFAULT_PROFILES:
        raise WizardError(f"알 수 없는 프로필: {profile!r} (가능: {', '.join(profile_manager.DEFAULT_PROFILES)})")
    return {
        "profile": profile,
        "features": {},
        "_note": "이 PC 전용 모듈 프로필입니다. 필요 없는 기능은 false 로 끄세요.",
    }


def build_plan(
    root: str | os.PathLike[str] = REPO_ROOT,
    answers: Mapping[str, str] | None = None,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """무엇을 어디에 쓸지 계획만 만듭니다 (파일은 아직 안 씀)."""
    base = Path(root).expanduser()
    answers = dict(answers or {})
    sources_base = _read("sources", base, {"partners": ["누수나라", "더케이", "집담"]})
    relay_base = _read("relay", base, DEFAULT_RELAY)
    files = [
        ("sources.local", build_sources(sources_base, answers)),
        ("relay.local", build_relay(relay_base, answers)),
        ("features.local", build_features(answers)),
    ]
    plan = []
    for name, payload in files:
        target = config_dir(base) / f"{name}.json"
        exists = target.is_file()
        action = "overwrite" if exists and force else ("skip" if exists else "create")
        plan.append({"name": name, "path": str(target), "action": action, "payload": payload})
    return {"root": str(base), "config": str(config_dir(base)), "files": plan, "answers": answers}


def apply_plan(plan: Mapping[str, Any], *, dry_run: bool = False) -> dict[str, Any]:
    """계획대로 씁니다 (원자적 교체, 기존 파일은 ``--force`` 없이는 건드리지 않음)."""
    written: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for item in plan.get("files") or []:
        target = Path(str(item["path"]))
        if item.get("action") == "skip":
            skipped.append({"path": item["path"], "reason": "이미 있습니다 (--force 로 덮어쓰기)"})
            continue
        if dry_run:
            written.append({"path": item["path"], "action": "would-" + str(item.get("action"))})
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".tmp")
        temp.write_text(
            json.dumps(item.get("payload") or {}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temp, target)
        written.append({"path": item["path"], "action": str(item.get("action"))})
    return {"ok": True, "written": written, "skipped": skipped, "dry_run": bool(dry_run)}


def ask(prompt: str, default: str, reader: Callable[[str], str]) -> str:
    """한 줄 묻기 — 빈 답·EOF 는 기본값."""
    try:
        answer = reader(f"{prompt}" + (f" [{default}]" if default else "") + ": ")
    except (EOFError, KeyboardInterrupt):
        print()
        return default
    return answer.strip() or default


def interactive_answers(
    root: Path,
    *,
    reader: Callable[[str], str] = input,
    writer: Callable[[str], None] = print,
) -> dict[str, str]:
    """대화형 질문 — 경로 4개와 프로필만."""
    current = _read("sources", root, {})
    answers: dict[str, str] = {}
    writer("PC 세팅 마법사 — 경로는 비워 두면 그 자료원을 건너뜁니다.")
    for key in SOURCE_KEYS:
        raw = current.get(key)
        default = raw.get("path") if isinstance(raw, Mapping) else str(raw or "")
        answers[key] = ask(SOURCE_LABELS[key], str(default or ""), reader).strip().strip('"')
    answers["workers"] = ask("릴레이 작업자(쉼표)", "codex1, codex2", reader)
    answers["profile"] = ask(
        "모듈 프로필 (" + ", ".join(profile_manager.DEFAULT_PROFILES) + ")", "full", reader
    )
    return answers


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="setup_wizard.py", description="PC 세팅 마법사 (로컬 설정 초안)")
    parser.add_argument("--root", help="저장소 폴더 (기본: 이 스크립트의 저장소)")
    parser.add_argument("--non-interactive", action="store_true", help="묻지 않고 빈 초안 만들기")
    parser.add_argument("--force", action="store_true", help="이미 있는 *.local.json 도 덮어쓰기")
    parser.add_argument("--dry-run", action="store_true", help="무엇을 쓸지만 보여 주기")
    parser.add_argument("--profile", default="full", help="모듈 프로필 (기본 full)")
    parser.add_argument("--kakaobot", default="", help="카톡봇 폴더 경로")
    parser.add_argument("--field-app", default="", help="현장 앱 JSON 경로")
    parser.add_argument("--manmool", default="", help="만물웹 사례 목록 경로")
    parser.add_argument("--case-folders", default="", help="드라이브 사례 폴더 경로")
    parser.add_argument("--workers", default="", help="릴레이 작업자 (쉼표)")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 으로")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    args = _parser().parse_args(argv)
    root = Path(args.root).expanduser() if args.root else REPO_ROOT
    try:
        if args.non_interactive:
            answers = {
                "profile": args.profile,
                "kakaobot": args.kakaobot,
                "field_app": args.field_app,
                "manmool": args.manmool,
                "case_folders": args.case_folders,
                "workers": args.workers,
            }
        else:
            answers = interactive_answers(root)
            for key, value in (
                ("kakaobot", args.kakaobot), ("field_app", args.field_app),
                ("manmool", args.manmool), ("case_folders", args.case_folders),
                ("workers", args.workers),
            ):
                if value:
                    answers[key] = value
            if args.profile:
                answers["profile"] = args.profile
        plan = build_plan(root, answers, force=args.force)
        result = apply_plan(plan, dry_run=args.dry_run)
    except (WizardError, OSError, ValueError) as exc:
        print(f"setup_wizard: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({**plan, **result}, ensure_ascii=False, indent=2, default=str))
        return 0
    print(f"설정 폴더: {plan['config']}")
    for item in result["written"]:
        print(f"  ✔ {Path(item['path']).name} — {item['action']}")
    for item in result["skipped"]:
        print(f"  ↷ {Path(item['path']).name} — {item['reason']}")
    if args.dry_run:
        print("(미리보기입니다. 파일은 쓰지 않았습니다.)")
    else:
        print("이제 `python scripts/doctor.py` 로 점검하고, `python scripts/run_pipeline.py run pipelines/24h-autonomous-cycle.json --dry-run` 으로 단계를 확인하세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
