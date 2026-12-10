"""파이프라인 ``python`` 단계 테스트용 함수."""

from __future__ import annotations


def summarize(params, context):
    return {
        "ok": True,
        "value": int(params.get("a", 0)) + int(params.get("b", 0)),
        "workdir": context.get("workdir"),
        "pipeline": context.get("pipeline"),
    }


def fail(params, context):
    return {
        "ok": False,
        "issues": [{"code": "demo", "severity": "high", "message": "검사 실패"}],
    }
