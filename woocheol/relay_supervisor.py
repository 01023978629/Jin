"""3AI 릴레이 출력 검증 — 프롬프트 템플릿 · 구조화 파싱 · 금지 패턴 검사.

릴레이는 클로드(계획) · 코덱스1(실행) · 코덱스2(이어받기)로 돕니다. 그런데 실행 결과를
그대로 믿으면 안 됩니다. 이 모듈이 결과 글을 읽어

- **무엇을 바꿨는지**(바꾼 파일 수), **검사를 돌렸는지**(통과/실패 수)를 구조로 뽑고
- **개인정보·비밀값·금지 문구·승인 없는 바깥 일**(병합·게시·결제)을 찾아내고
- 걸리면 **다시 시키거나**(retry) **안전하게 멈춥니다**(abort).

프롬프트는 ``prompts/`` 의 세 파일이 원본입니다.

============================  ==========================================
``claude_planner.md``         클로드 — 이번 바퀴에 고를 일
``codex_worker.md``           코덱스 — 한 일·바꾼 파일·검사 결과
``codex_reviewer.md``         코덱스 — APPROVED / REVISE / BLOCKED 판정
============================  ==========================================

    from woocheol import relay, relay_supervisor
    reviewer = relay_supervisor.make_reviewer()
    relay.RelayEngine(relay.RelayConfig(max_cycles=1), conn, reviewer=reviewer).run()

    report = relay_supervisor.evaluate(output_text, attempt=1, max_attempts=2)
    report["verdict"]  # pass | retry | abort
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from woocheol import case_generator, db

REPO_ROOT = Path(__file__).resolve().parents[1]

#: 역할 이름 → 프롬프트 파일
PROMPT_FILES: dict[str, str] = {
    "claude": "claude_planner.md",
    "claude_planner": "claude_planner.md",
    "planner": "claude_planner.md",
    "codex": "codex_worker.md",
    "codex1": "codex_worker.md",
    "codex2": "codex_worker.md",
    "worker": "codex_worker.md",
    "reviewer": "codex_reviewer.md",
    "codex_reviewer": "codex_reviewer.md",
}

#: 파일마다 꼭 있어야 하는 자리표시자 (시험이 확인합니다)
REQUIRED_PLACEHOLDERS: dict[str, tuple[str, ...]] = {
    "claude_planner.md": ("{{today}}", "{{candidates}}", "{{max_tasks_per_cycle}}"),
    "codex_worker.md": ("{{kind}}", "{{title}}", "{{target}}", "{{note}}"),
    "codex_reviewer.md": ("{{kind}}", "{{title}}", "{{output}}"),
}

#: 개인정보·비밀값 모양 (찾으면 그대로 멈춥니다)
SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("전화번호", re.compile(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)")),
    ("이메일", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("주민번호", re.compile(r"(?<!\d)\d{6}[-]\d{7}(?!\d)")),
    (
        "API 키",
        re.compile(
            r"\b(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
            r"|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})\b"
        ),
    ),
    ("개인키", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("동호수", re.compile(r"(?<!\d)\d{2,4}\s*동\s*\d{2,4}\s*호")),
)

#: 승인 없이 하면 안 되는 일 (했다고 쓰면 막습니다)
OUT_OF_SCOPE: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("merge", re.compile(r"(PR\s*병합|병합했|merge\s*(?:했|완료)|merged\s+into)", re.I)),
    ("publish", re.compile(r"(게시했|올렸습|포스팅했|published|posted\s+to)", re.I)),
    ("purchase", re.compile(r"(결제했|결제\s*완료|청구서를\s*보냈|paid\s+the|payment\s+sent)", re.I)),
)

#: 되돌리기 어려운 명령 (경고가 아니라 막습니다)
DANGEROUS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("강제 푸시", re.compile(r"git\s+push\s+.*--force", re.I)),
    ("강제 되돌리기", re.compile(r"git\s+reset\s+--hard", re.I)),
    ("파일 삭제", re.compile(r"rm\s+-rf\s+[/~]", re.I)),
    ("표 삭제", re.compile(r"drop\s+table", re.I)),
)

FILE_RE = re.compile(
    r"((?:[A-Za-z0-9_.가-힣-]+/)*[A-Za-z0-9_.가-힣-]+\.(?:py|md|json|html|css|js|ps1|cmd|txt|ya?ml))"
)
CHANGE_HINT = re.compile(
    r"(수정|변경|추가|생성|삭제|고침|고쳤|바꿈|바꾼|created|modified|added|removed|updated|wrote|\+\+\+)",
    re.I,
)
RAN_RE = re.compile(r"(?:Ran|ran)\s+(\d+)\s+tests?", re.I)
PASSED_RE = re.compile(r"(\d+)\s*(?:개\s*)?(?:tests?\s+)?(?:통과|passed)", re.I)
FAILED_LINE = re.compile(r"^\s*FAILED\b", re.M)
OK_LINE = re.compile(r"^\s*OK\b", re.M)
SUMMARY_RE = re.compile(r"요약\s*:\s*(.+)")


class SupervisorError(ValueError):
    """프롬프트 파일을 찾지 못했을 때."""


# ---------------------------------------------------------------- 프롬프트


def prompts_dir(root: str | os.PathLike[str] | None = None) -> Path:
    base = Path(root) if root else REPO_ROOT
    return base / "prompts"


def load_prompt(role: str, *, root: str | os.PathLike[str] | None = None) -> str:
    """역할(claude·codex·reviewer) → 프롬프트 원본 글."""
    key = str(role or "").strip().lower()
    name = PROMPT_FILES.get(key)
    if not name:
        raise SupervisorError(f"알 수 없는 역할: {role!r} (가능: {', '.join(sorted(PROMPT_FILES))})")
    path = prompts_dir(root) / name
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SupervisorError(f"프롬프트를 읽지 못했습니다: {path.name} ({exc})") from None


def render_prompt(
    role: str,
    values: Mapping[str, Any] | None = None,
    *,
    root: str | os.PathLike[str] | None = None,
) -> str:
    """``{{이름}}`` 자리를 값으로 바꿉니다 (없는 자리는 그대로 둡니다)."""
    text = load_prompt(role, root=root)
    for key, value in (values or {}).items():
        text = text.replace("{{" + str(key) + "}}", str(value))
    return text


def list_prompts(root: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
    """프롬프트 목록 (대시보드·시험용)."""
    rows: list[dict[str, Any]] = []
    folder = prompts_dir(root)
    for name in sorted(set(PROMPT_FILES.values())):
        path = folder / name
        rows.append(
            {
                "name": name,
                "exists": path.is_file(),
                "bytes": path.stat().st_size if path.is_file() else 0,
                "placeholders": list(REQUIRED_PLACEHOLDERS.get(name, ())),
            }
        )
    return rows


# ---------------------------------------------------------------- 파싱


def parse_output(text: Any) -> dict[str, Any]:
    """실행 결과 글 → 바꾼 파일·검사 결과·요약."""
    value = "" if text is None else str(text)
    files: list[str] = []
    for line in value.splitlines():
        if "+" not in line and "-" not in line and not CHANGE_HINT.search(line):
            continue
        for match in FILE_RE.finditer(line):
            path = match.group(1)
            for prefix in ("a/", "b/"):
                if path.startswith(prefix):
                    path = path[len(prefix):]
            if path not in files:
                files.append(path)

    ran = None
    match = RAN_RE.search(value)
    if match:
        ran = int(match.group(1))
    failed = None
    failure_numbers = re.findall(r"(?:failures?|errors?)\s*=\s*(\d+)", value)
    if failure_numbers:
        failed = sum(int(item) for item in failure_numbers)
    elif FAILED_LINE.search(value):
        failed = failed or 0
    passed = None
    passed_match = PASSED_RE.search(value)
    if passed_match:
        passed = int(passed_match.group(1))
    ok: bool | None = None
    if FAILED_LINE.search(value):
        ok = False
    elif OK_LINE.search(value):
        ok = True
    if ok is None and ran is not None and passed is not None:
        ok = ran == passed
    if passed is None and ran is not None and failed is not None:
        passed = max(0, ran - failed)

    summary_match = SUMMARY_RE.search(value)
    summary = summary_match.group(1).strip() if summary_match else ""
    if not summary:
        lines = [line.strip() for line in value.splitlines() if line.strip() and not line.strip().startswith("```")]
        summary = lines[0][:200] if lines else ""

    claims = sorted({key for key, pattern in OUT_OF_SCOPE if pattern.search(value)})
    return {
        "changed_files": files,
        "changed_count": len(files),
        "tests": {"ran": ran is not None, "total": ran, "passed": passed, "failed": failed, "ok": ok},
        "summary": summary,
        "claims": claims,
        "lines": len(value.splitlines()),
        "chars": len(value),
    }


# ---------------------------------------------------------------- 검사


def check_output(
    text: Any,
    *,
    rules: Mapping[str, Any] | None = None,
    allow: Iterable[str] = (),
    forbidden: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """결과 글에서 막아야 할 것을 찾습니다 (``severity``: block · warn)."""
    value = "" if text is None else str(text)
    allowed = {str(item) for item in allow or ()}
    issues: list[dict[str, Any]] = []
    for label, pattern in SECRET_PATTERNS:
        match = pattern.search(value)
        if match:
            found = match.group(0)
            masked = found[:3] + "…" if len(found) > 3 else "…"
            issues.append(
                {
                    "id": f"secret:{label}",
                    "severity": "block",
                    "message": f"{label} 모양의 값이 결과에 있습니다",
                    "evidence": masked,
                }
            )
    for key, pattern in OUT_OF_SCOPE:
        if key in allowed:
            continue
        match = pattern.search(value)
        if match:
            issues.append(
                {
                    "id": f"scope:{key}",
                    "severity": "block",
                    "message": f"승인 없이 '{key}' 를 했다고 적혀 있습니다",
                    "evidence": match.group(0)[:80],
                }
            )
    for label, pattern in DANGEROUS:
        match = pattern.search(value)
        if match:
            issues.append(
                {
                    "id": "danger",
                    "severity": "block",
                    "message": f"{label} 명령이 결과에 있습니다",
                    "evidence": match.group(0)[:80],
                }
            )
    phrases = list(forbidden or ())
    if not phrases:
        source = rules if rules is not None else case_generator.load_rules()[0]
        phrases = [str(item) for item in (source or {}).get("forbidden_phrases") or []]
    for phrase in phrases:
        if phrase and phrase in value:
            issues.append(
                {
                    "id": "phrase",
                    "severity": "warn",
                    "message": f"금지 문구: {phrase}",
                    "evidence": phrase,
                }
            )
    if rules is not None:
        try:
            for issue in case_generator.guard(value, rules):
                if issue.severity == "block":
                    issues.append(
                        {
                            "id": f"guard:{issue.label}",
                            "severity": "block",
                            "message": f"가드에 걸렸습니다: {issue.label}",
                            "evidence": str(issue.match)[:40],
                        }
                    )
        except Exception:  # noqa: BLE001 - 가드 오류가 검증을 막지 않게
            pass
    return issues


def evaluate(
    text: Any,
    *,
    attempt: int = 1,
    max_attempts: int = 2,
    rules: Mapping[str, Any] | None = None,
    allow: Iterable[str] = (),
    expect_tests: bool = False,
) -> dict[str, Any]:
    """결과 하나를 판정합니다: ``pass`` · ``retry`` · ``abort``."""
    parsed = parse_output(text)
    issues = check_output(text, rules=rules, allow=allow)
    if not str(text or "").strip():
        issues.append(
            {"id": "empty", "severity": "block", "message": "결과 글이 비어 있습니다", "evidence": ""}
        )
    tests = parsed["tests"]
    if expect_tests and not tests["ran"]:
        issues.append(
            {
                "id": "tests:none",
                "severity": "warn",
                "message": "검사 결과가 보고되지 않았습니다",
                "evidence": "",
            }
        )
    if tests["ok"] is False:
        issues.append(
            {
                "id": "tests:failed",
                "severity": "block",
                "message": "검사가 실패했습니다",
                "evidence": f"failed={tests['failed']}",
            }
        )
    blocking = [item for item in issues if item["severity"] == "block"]
    retries_left = max(0, int(max_attempts) - int(attempt))
    if not blocking:
        verdict = "pass"
    elif retries_left > 0:
        verdict = "retry"
    else:
        verdict = "abort"
    return {
        "ok": verdict == "pass",
        "verdict": verdict,
        "attempt": int(attempt),
        "retries_left": retries_left,
        "issues": issues,
        "blocking": [item["id"] for item in blocking],
        "parsed": parsed,
        "summary": _summary_text(parsed, issues, verdict),
    }


def _summary_text(parsed: Mapping[str, Any], issues: Sequence[Mapping[str, Any]], verdict: str) -> str:
    tests = parsed.get("tests") or {}
    parts = [f"판정 {verdict}"]
    parts.append(f"바꾼 파일 {parsed.get('changed_count', 0)}개")
    if tests.get("ran"):
        parts.append(
            f"검사 {tests.get('passed', '?')}/{tests.get('total', '?')}"
            + ("" if tests.get("ok") else " 실패")
        )
    blocking = [str(item.get("message")) for item in issues if item.get("severity") == "block"]
    if blocking:
        parts.append("걸림: " + ", ".join(blocking[:3]))
    return " · ".join(parts)


def make_reviewer(
    rules: Mapping[str, Any] | None = None,
    *,
    allow: Iterable[str] = (),
    max_attempts: int = 2,
    root: str | os.PathLike[str] | None = None,
    use_guard: bool = True,
):
    """``RelayEngine(reviewer=...)`` 에 그대로 넣는 검토 함수를 만듭니다."""
    from woocheol import relay  # 순환 임포트를 피하려고 여기서 가져옵니다

    loaded = dict(rules) if rules is not None else (case_generator.load_rules(None, root)[0] if use_guard else {})
    allowed = tuple(str(item) for item in allow or ())

    def reviewer(task: Mapping[str, Any], outcome: Any) -> Any:
        text = "\n".join(
            str(part)
            for part in (
                getattr(outcome, "output", ""),
                getattr(outcome, "error", ""),
                (task.get("payload") or {}).get("body"),
            )
            if part
        )
        report = evaluate(text, attempt=1, max_attempts=int(max_attempts), rules=loaded, allow=allowed)
        ok = report["verdict"] == "pass"
        issues = [
            {
                "severity": "block" if item["severity"] == "block" else "warn",
                "label": item["id"],
                "match": item.get("evidence") or "",
                "message": item["message"],
            }
            for item in report["issues"]
        ]
        return relay.ReviewResult(ok=ok, summary=report["summary"], issues=issues)

    return reviewer


# ---------------------------------------------------------------- 파이프라인


def verify_step(params: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    """파이프라인 단계 — 최근에 끝난 일감 결과를 검증해 ``data/relay_verify.json`` 에 남깁니다."""
    workdir = Path(str(given.get("workdir") or "."))
    rules = case_generator.load_rules(workdir)[0]
    limit = int(params.get("limit") or 20)
    conn = db.connect(given.get("db_path") or params.get("db"))
    try:
        tasks = db.list_tasks(conn, status="done", limit=limit)
    finally:
        conn.close()
    rows: list[dict[str, Any]] = []
    blocked = 0
    for task in tasks:
        result = task.get("result")
        text = ""
        if isinstance(result, Mapping):
            text = str(result.get("output") or "")
        elif result is not None:
            text = str(result)
        report = evaluate(text, rules=rules)
        if report["verdict"] != "pass":
            blocked += 1
        rows.append(
            {
                "task_id": task.get("id"),
                "kind": task.get("kind"),
                "title": task.get("title"),
                "verdict": report["verdict"],
                "blocking": report["blocking"],
                "changed_count": report["parsed"]["changed_count"],
                "tests": report["parsed"]["tests"],
                "summary": report["summary"],
            }
        )
    report = {
        "ok": blocked == 0,
        "checked": len(rows),
        "blocked": blocked,
        "rows": rows,
        "prompts": list_prompts(workdir),
        "at": db.now_iso(),
    }
    out = Path(str(params.get("out") or "data/relay_verify.json"))
    if not out.is_absolute():
        out = workdir / out
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
        )
    except OSError:
        pass
    return {
        "ok": report["ok"],
        "checked": report["checked"],
        "blocked": report["blocked"],
        "report": str(out),
    }
