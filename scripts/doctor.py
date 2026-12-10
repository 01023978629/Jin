"""환경 진단 CLI — ``git pull`` 직후 한 번 실행합니다.

    python scripts/doctor.py                 # 사람이 읽는 점검표
    python scripts/doctor.py --json          # 대시보드·다른 프로그램이 읽기
    python scripts/doctor.py --fix-hints     # 고칠 것과 복사해 실행할 명령만
    python scripts/doctor.py --db data\\loop_runs.db --root .

종료 코드: 문제가 없으면 0, ``fail`` 항목이 있으면 1.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, doctor  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Jin 환경 진단 (프로그램·설정·경로·DB·디스크)")
    parser.add_argument("--root", help="저장소 폴더 (기본: 이 파일의 상위 폴더)")
    parser.add_argument("--db", help="SQLite 파일 경로 (기본: data/loop_runs.db)")
    parser.add_argument("--json", action="store_true", help="JSON 으로 출력")
    parser.add_argument("--fix-hints", action="store_true", help="고칠 항목과 해결 명령만 출력")
    parser.add_argument("--only-problems", action="store_true", help="정상 항목은 감춥니다")
    parser.add_argument("--no-probe", action="store_true", help="claude·codex --version 확인 생략 (빠름)")
    parser.add_argument("--no-record", action="store_true", help="runs(env) 기록을 남기지 않습니다")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    base = Path(args.root).expanduser() if args.root else ROOT
    report = doctor.run_doctor(
        base,
        db_path=args.db,
        probe_versions=not args.no_probe,
        probe=None if args.no_probe else doctor.default_probe,
    )

    if not args.no_record:
        try:
            conn = db.connect(args.db or (base / "data" / db.DEFAULT_DB_NAME))
            try:
                run_id = db.start_run(
                    conn,
                    kind="env",
                    mode="doctor",
                    detail={
                        "script": "scripts/doctor.py",
                        "counts": report["counts"],
                        "items": [
                            {"id": item["id"], "status": item["status"], "detail": item["detail"]}
                            for item in report["items"]
                        ],
                    },
                )
                db.finish_run(
                    conn,
                    run_id,
                    "completed" if report["ok"] else "failed",
                    error=None
                    if report["ok"]
                    else "실패 항목: "
                    + ", ".join(item["label"] for item in report["items"] if item["status"] == doctor.FAIL),
                )
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 - 기록 실패가 점검 결과를 가리지 않게
            print(f"(runs 기록을 남기지 못했습니다: {exc})", file=sys.stderr)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    if args.fix_hints:
        hints = [item for item in report["items"] if item["status"] != doctor.OK]
        if not hints:
            print("고칠 것이 없습니다.")
        for item in hints:
            print(f"[{doctor.STATUS_LABELS[item['status']]}] {item['label']} — {item['detail']}")
            if item.get("fix_hint"):
                print(f"    {item['fix_hint']}")
        for note in report.get("notes") or []:
            print()
            print(note)
        return 0 if report["ok"] else 1

    for line in doctor.format_lines(report, only_problems=args.only_problems):
        print(line)
    failed = [item["label"] for item in report["items"] if item["status"] == doctor.FAIL]
    if failed:
        print()
        print("이대로는 안 됩니다: " + ", ".join(failed))
        print("  자세한 해결 명령: python scripts\\doctor.py --fix-hints")
        return 1
    print()
    print("준비됐습니다. 다음: python scripts\\run_24h.py run --cycles 0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
