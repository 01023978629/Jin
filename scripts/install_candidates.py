"""Jin 아침 설치 후보를 확인하고 install_prs.py 모의 실행 결과를 요약합니다."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import kakaobot_notify
from collect_live_sources import JIN_REPO, KST
from console import safe_console

ROOT = Path(__file__).resolve().parents[1]
LABEL = "설치후보"
FIELDS = "number,headRefOid,labels,mergeable,statusCheckRollup"
COMMAND_ERRORS = (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError)


def read_json(*args):
    # 자식 프로세스의 오류, 인증 정보, 백업 경로를 콘솔에 전달하지 않습니다.
    proc = subprocess.run(args, cwd=ROOT, capture_output=True, timeout=180, check=True,
                          env=dict(os.environ, GH_PROMPT_DISABLED="1", GIT_TERMINAL_PROMPT="0",
                                   PYTHONIOENCODING="utf-8"))
    return json.loads(proc.stdout)


def ci_reason(checks):
    pending = not checks
    for check in checks or []:
        if "state" in check:
            state = check["state"]  # StatusContext
        elif check.get("status") == "COMPLETED":
            state = check.get("conclusion")
        else:
            state = "PENDING"
        if state in ("PENDING", "EXPECTED"):
            pending = True
        elif state != "SUCCESS":
            return "CI 실패"
    return "CI 대기" if pending else ""


def select(prs):
    args, skipped = [], []
    for pr in sorted(prs, key=lambda item: item["number"]):
        number = pr["number"]
        if type(number) is not int or number < 1:
            raise ValueError
        reasons = []
        if not any(label["name"] == LABEL for label in pr["labels"]):
            reasons.append("라벨 없음")
        ci = ci_reason(pr.get("statusCheckRollup"))
        if ci:
            reasons.append(ci)
        if pr.get("mergeable") != "MERGEABLE":
            reasons.append("충돌" if pr.get("mergeable") == "CONFLICTING" else "충돌 확인 대기")
        sha = pr.get("headRefOid") or ""
        if not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
            reasons.append("SHA 확인 필요")
        if reasons:
            skipped.append({"number": number, "reasons": reasons})
        else:
            args.extend(["--pr", f"{number}:{sha.lower()}"])
    return args, skipped


def report():
    try:
        prs = read_json("gh", "pr", "list", "-R", JIN_REPO, "--state", "open",
                        "--limit", "100000", "--json", FIELDS)
        args, skipped = select(prs)
        labeled = any(LABEL == label["name"] for pr in prs for label in pr["labels"])
        if not labeled:
            pages = read_json("gh", "api", "--paginate", "--slurp",
                              f"repos/{JIN_REPO}/labels?per_page=100")
            labeled = any(label["name"] == LABEL for page in pages for label in page)
    except COMMAND_ERRORS:
        return {"ok": False, "summary": "Jin PR 또는 라벨 조회 실패"}
    hint = "" if labeled else "GitHub의 Jin 저장소 Labels에서 '설치후보' 라벨을 만들어 주세요."
    ok = True
    status = "후보 없음으로 생략"
    if args:
        try:
            result = read_json(sys.executable, "scripts/install_prs.py", "--json",
                               "--backup-root", str(ROOT.parent), *args)
            ok = result.get("ok") is True and result.get("dryRun") is True
        except COMMAND_ERRORS:
            ok = False
        status = "통과" if ok else "실패 (main 상태와 PR 검사 결과 확인 필요)"
    pins = [item.split(":") for item in args[1::2]]
    candidates = ", ".join(f"#{number} {sha[:8]}" for number, sha in pins) or "없음"
    lines = [f"Jin 아침 설치 후보 {len(pins)}건 · 제외 {len(skipped)}건",
             "모의 실행 " + status]
    if hint:
        lines.append(hint)
    lines.append("후보 " + candidates)
    try:
        reviews = json.loads((ROOT / "data/muse-reviews/state.json").read_text(encoding="utf-8"))["jobs"]
    except (OSError, ValueError, TypeError, KeyError):
        reviews = {}
    for number, sha in pins:
        job = reviews.get(sha) if isinstance(reviews, dict) else None
        found = (isinstance(job, dict) and job.get("number") == int(number)
                 and job.get("status") == "완료")
        note = "의견 없음"
        if found:
            count = job.get("count")
            detail = "원문 확인" if type(count) is not int else (f"지적 {count}건" if count else "지적 없음")
            note = "의견 있음 · " + detail
        lines.append(f"#{number} 뮤즈 {note}")
    lines.extend(f"제외 #{row['number']} " + ", ".join(row["reasons"]) for row in skipped)
    return {"ok": ok, "args": args, "skipped": skipped, "hint": hint,
            "dryRun": status, "summary": "\n".join(lines)}


def notify(doc, data, dirs=None):
    text = doc["summary"][:kakaobot_notify.NOTICE_MAX]
    day = datetime.now(KST).date().isoformat()
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    result = kakaobot_notify.send_notice(data, text, f"install:{day}:{digest}", dirs=dirs)
    if not result.get("ok"):
        return "실패"
    return "중복 생략" if result.get("skipped") else "큐 등록"


def main(argv=None):
    safe_console()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--json", action="store_true", help="JSON으로 출력")
    parser.add_argument("--notify", action="store_true", help="나와의 채팅에 하루 한 번 같은 요약 요청")
    options = parser.parse_args(argv)
    doc = report()
    if options.notify:
        try:
            doc["notify"] = notify(doc, ROOT / "data")
        except OSError:
            doc["notify"] = "실패"
        if doc["notify"] == "실패":
            doc["ok"] = False
    if options.json:
        print(json.dumps(doc))
    else:
        print(doc["summary"])
        if doc.get("args"):
            print(" ".join(doc["args"]))
        if options.notify:
            print("카톡 " + doc["notify"])
    return 0 if doc["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
