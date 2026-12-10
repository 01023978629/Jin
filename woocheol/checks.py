"""사례 게시 준비 검사 (``pipelines/case-publish-prep.json`` 에서 사용).

사진 순서·누락, 개인정보(전화·이메일·동/호수) 노출, 초안 필수 항목을 확인합니다.
이 파일은 순수 함수만 두어 모델 호출 없이 테스트할 수 있습니다. 보고서에는
원문 값을 남기지 않고 가린 값(``010-****-5678``)만 씁니다.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

PHONE_RE = re.compile(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
UNIT_RE = re.compile(r"(?<!\d)\d{1,4}\s*동\s*\d{1,4}\s*호")
RESIDENT_RE = re.compile(r"(?<!\d)\d{6}[-.]?\d{7}(?!\d)")

HIGH = "high"
MEDIUM = "medium"
LOW = "low"


def scan_personal_data(text: str) -> list[dict[str, str]]:
    """문자열에서 개인정보로 보이는 값을 찾아 가린 형태로 돌려줍니다."""
    found: list[dict[str, str]] = []
    if not text:
        return found
    for line_number, line in enumerate(str(text).splitlines(), 1):
        for kind, pattern in (
            ("phone", PHONE_RE),
            ("email", EMAIL_RE),
            ("unit", UNIT_RE),
            ("resident_id", RESIDENT_RE),
        ):
            for match in pattern.finditer(line):
                value = match.group(0)
                found.append(
                    {
                        "kind": kind,
                        "masked": mask(value),
                        "line": str(line_number),
                    }
                )
    return found


def mask(value: str) -> str:
    """앞 3글자만 남기고 나머지를 * 로 가립니다."""
    value = str(value)
    if len(value) <= 3:
        return "*" * len(value)
    return value[:3] + "*" * (len(value) - 3)


def photo_issues(photos: Iterable[Any]) -> list[dict[str, str]]:
    """사진 목록의 순서·누락·중복을 확인합니다.

    각 사진은 ``{"file": "…", "phase": "before"|"after"}`` 형태를 기대하고,
    선택적으로 ``order`` 를 받습니다. 정렬은 ``order`` → 목록 순서입니다.
    """
    items = list(photos or [])
    issues: list[dict[str, str]] = []
    if not items:
        return [
            {
                "code": "photo_missing",
                "severity": HIGH,
                "message": "사진이 없습니다. 최소한 시공 전·후 사진이 각 1장 필요합니다.",
            }
        ]

    prepared: list[tuple[int, dict[str, Any]]] = []
    for index, item in enumerate(items):
        if not isinstance(item, Mapping):
            issues.append(
                {
                    "code": "photo_invalid",
                    "severity": HIGH,
                    "message": f"{index + 1}번째 사진이 객체가 아닙니다.",
                }
            )
            continue
        file_name = str(item.get("file") or "").strip()
        phase = str(item.get("phase") or "").strip().lower()
        if not file_name:
            issues.append(
                {
                    "code": "photo_invalid",
                    "severity": HIGH,
                    "message": f"{index + 1}번째 사진에 file 이 없습니다.",
                }
            )
        if phase not in ("before", "after"):
            issues.append(
                {
                    "code": "photo_phase",
                    "severity": HIGH,
                    "message": f"{file_name or index + 1}: phase 는 before 또는 after 여야 합니다.",
                }
            )
        try:
            order = int(item.get("order", index))
        except (TypeError, ValueError):
            order = index
        prepared.append((order, {"index": index, "file": file_name, "phase": phase}))

    prepared.sort(key=lambda pair: (pair[0], pair[1]["index"]))
    phases = [item["phase"] for _, item in prepared]
    seen_after = False
    for position, (_, item) in enumerate(prepared):
        if item["phase"] == "after":
            seen_after = True
        elif item["phase"] == "before" and seen_after:
            issues.append(
                {
                    "code": "photo_order",
                    "severity": MEDIUM,
                    "message": f"{item['file'] or position + 1}: 'after' 사진 뒤에 'before' 사진이 있습니다.",
                }
            )

    if "before" not in phases:
        issues.append(
            {"code": "photo_missing_before", "severity": HIGH, "message": "시공 전(before) 사진이 없습니다."}
        )
    if "after" not in phases:
        issues.append(
            {"code": "photo_missing_after", "severity": HIGH, "message": "시공 후(after) 사진이 없습니다."}
        )

    names = [item["file"] for _, item in prepared if item["file"]]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    for name in duplicates:
        issues.append(
            {"code": "photo_duplicate", "severity": MEDIUM, "message": f"같은 사진이 두 번 들어 있습니다: {name}"}
        )
    return issues


def validate_case_draft(case: Mapping[str, Any]) -> dict[str, Any]:
    """사례 초안 한 건을 검사합니다. ``ok`` 는 치명(high) 문제가 없다는 뜻입니다."""
    issues: list[dict[str, str]] = []
    if not isinstance(case, Mapping):
        return {
            "ok": False,
            "issues": [{"code": "case_invalid", "severity": HIGH, "message": "사례가 객체가 아닙니다."}],
        }

    case_key = str(case.get("case_key") or case.get("key") or "").strip()
    if not case_key:
        issues.append({"code": "case_key", "severity": HIGH, "message": "case_key 가 없습니다."})
    title = str(case.get("title") or "").strip()
    if len(title) < 2:
        issues.append({"code": "title", "severity": HIGH, "message": "제목이 비었거나 너무 짧습니다."})
    if not str(case.get("work_type") or "").strip():
        issues.append({"code": "work_type", "severity": MEDIUM, "message": "작업 종류(work_type)가 없습니다."})
    status = str(case.get("status") or "draft")
    if status not in ("draft", "ready", "published"):
        issues.append(
            {"code": "status", "severity": MEDIUM, "message": f"알 수 없는 상태입니다: {status}"}
        )

    issues.extend(photo_issues(case.get("photos") or []))

    for field in ("title", "notes", "summary", "address"):
        for finding in scan_personal_data(str(case.get(field) or "")):
            issues.append(
                {
                    "code": "personal_data",
                    "severity": HIGH,
                    "message": f"{field} 에 {finding['kind']} 로 보이는 값이 있습니다: {finding['masked']}",
                }
            )

    return {
        "ok": not any(item["severity"] == HIGH for item in issues),
        "case_key": case_key,
        "issues": issues,
    }


def prepare_case_publish(params: Mapping[str, Any], context: Mapping[str, Any]) -> dict[str, Any]:
    workdir = Path(str(context.get("workdir") or "."))
    source = Path(str(params.get("file") or "현장데이터.json"))
    if not source.is_absolute():
        source = workdir / source
    if not source.is_file():
        return _write_report(
            {
                "source": str(source),
                "ok": False,
                "issues": [
                    {
                        "code": "file_missing",
                        "severity": HIGH,
                        "message": f"사례 파일이 없습니다: {source}",
                    }
                ],
                "cases": 0,
                "blocked": 0,
            },
            params,
            workdir,
        )

    try:
        payload = json.loads(source.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        return _write_report(
            {
                "source": str(source),
                "ok": False,
                "issues": [
                    {"code": "file_invalid", "severity": HIGH, "message": f"JSON 을 읽지 못했습니다: {exc}"}
                ],
                "cases": 0,
                "blocked": 0,
            },
            params,
            workdir,
        )

    if isinstance(payload, Mapping):
        cases = payload.get("cases") or []
    elif isinstance(payload, list):
        cases = payload
    else:
        cases = []
    if not isinstance(cases, list) or not cases:
        return _write_report(
            {
                "source": str(source),
                "ok": False,
                "issues": [
                    {"code": "no_cases", "severity": HIGH, "message": "검사할 사례(cases)가 없습니다."}
                ],
                "cases": 0,
                "blocked": 0,
            },
            params,
            workdir,
        )

    report_issues: list[dict[str, Any]] = []
    blocked = 0
    for index, case in enumerate(cases, 1):
        result = validate_case_draft(case)
        if not result["ok"]:
            blocked += 1
        for issue in result["issues"]:
            report_issues.append(
                {
                    "case": result.get("case_key") or f"#{index}",
                    **issue,
                }
            )

    return _write_report(
        {
            "source": str(source),
            "cases": len(cases),
            "blocked": blocked,
            "ok": blocked == 0,
            "issues": report_issues,
        },
        params,
        workdir,
    )


def _write_report(
    report: dict[str, Any], params: Mapping[str, Any], workdir: Path
) -> dict[str, Any]:
    """보고서를 파일로 남깁니다 (실패한 경우에도 판정 단계가 읽을 수 있게)."""
    out = Path(str(params.get("out") or "data/case_publish_report.json"))
    if not out.is_absolute():
        out = workdir / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report["report"] = str(out)
    return report


def gate_report(params: Mapping[str, Any], context: Mapping[str, Any]) -> dict[str, Any]:
    """앞 단계가 남긴 JSON 보고서를 읽어 통과/실패를 정합니다.

    ``{"ok": false, "issues": [...]}`` 형태를 기대합니다 (qa_batch.py,
    prepare_case_publish 가 이 형태로 남깁니다).
    """
    workdir = Path(str(context.get("workdir") or "."))
    path = Path(str(params.get("file") or "data/qa_report.json"))
    if not path.is_absolute():
        path = workdir / path
    if not path.is_file():
        return {
            "ok": False,
            "issues": [
                {"code": "report_missing", "severity": HIGH, "message": f"보고서가 없습니다: {path}"}
            ],
        }
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        return {
            "ok": False,
            "issues": [{"code": "report_invalid", "severity": HIGH, "message": f"JSON 오류: {exc}"}],
        }
    issues = payload.get("issues") or []
    ok = bool(payload.get("ok", not issues))
    return {"ok": ok, "issues": issues, "report": str(path), "summary": payload.get("summary")}
