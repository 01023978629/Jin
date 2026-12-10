"""테스트용 가짜 러너.

실제 `runner.py` 대신 불려서 CLI 호출 없이 result.json 만 남깁니다.
`FAKE_CASE` 환경 변수로 성공·실패·중단 상황을 흉내 냅니다.
"""

import json
import os
import sys
from pathlib import Path


def main(argv):
    mode = argv[0] if argv else "review"
    args = argv[1:]
    artifacts = None
    for index, item in enumerate(args):
        if item == "--artifacts" and index + 1 < len(args):
            artifacts = args[index + 1]
        elif item.startswith("--artifacts="):
            artifacts = item.split("=", 1)[1]
    print("ARGS " + json.dumps(argv, ensure_ascii=False))
    if not artifacts:
        print("--artifacts 가 없습니다", file=sys.stderr)
        return 2

    case = os.environ.get("FAKE_CASE", "ok")
    if case == "crash":
        print("가짜 러너 충돌", file=sys.stderr)
        return 3
    if case == "noresult":
        return 0

    run_dir = Path(artifacts) / "claudex-fake"
    run_dir.mkdir(parents=True, exist_ok=True)
    record = {
        "status": "completed",
        "mode": mode,
        "provider": "codex",
        "repo": os.getcwd(),
        "plan": "PLAN.md",
        "cli_version": "fake-cli 1.0",
        "session_id": "12345678-1234-4567-8123-123456789abc",
        "elapsed_seconds": 0.1,
        "artifacts": str(run_dir),
    }
    findings = []
    if mode == "review":
        verdict = "APPROVED"
        if case == "revise":
            verdict = "REVISE"
            findings = [
                {
                    "id": "R1",
                    "severity": "high",
                    "path": "woocheol/db.py",
                    "evidence": "실패 시 원본을 먼저 지웁니다.",
                    "fix": "새 사본을 확인한 뒤 원본을 지웁니다.",
                }
            ]
        record["response"] = {
            "verdict": verdict,
            "summary": "가짜 검토 결과",
            "findings": findings,
            "coverage": ["PLAN.md"],
            "limitations": [],
        }
    else:
        record["response"] = "가짜 빌드 보고"

    code = 0
    if case == "failed":
        record["status"] = "failed"
        record["error"] = "가짜 러너 실패"
        code = 1

    (run_dir / "result.json").write_text(
        json.dumps(record, ensure_ascii=False), encoding="utf-8"
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
