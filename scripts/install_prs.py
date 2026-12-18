"""검사한 Jin PR을 순서대로 설치합니다. 기본 동작은 읽기 전용입니다."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
RESTART = (
    "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
    "-File", str(ROOT / "scripts" / "restart_jin.ps1"),
)
FIELDS = "state,headRefOid,baseRefName,headRefName,isDraft,mergeCommit"


def run(*args, cwd, encoding=None, launch=None):
    """외부 명령의 유일한 실행 지점. 명령 출력과 인증 정보는 보고서에 남기지 않는다."""
    if launch:
        return subprocess.Popen(launch["command"], executable=launch["exe"], cwd=cwd,
                                creationflags=subprocess.CREATE_NO_WINDOW,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    env = dict(os.environ, GH_PROMPT_DISABLED="1", GIT_TERMINAL_PROMPT="0",
               GIT_OPTIONAL_LOCKS="0")
    if encoding:
        env["PYTHONIOENCODING"] = encoding
    proc = subprocess.run(args, cwd=cwd, env=env, capture_output=True)
    out = proc.stdout.decode("utf-8", "replace").strip()
    if proc.returncode and not (args[0] == "powershell" and out):
        raise RuntimeError("명령 실패 " + " ".join(args[:3]) + " " + (encoding or ""))
    return out


def api(name):
    with urlopen("http://127.0.0.1:8765/api/" + name, timeout=100 if name == "doctor" else 5) as r:
        return json.load(r)


def snapshot(root, get):
    watchdog = root / "data/watchdog.json"
    briefing = get("briefing")["briefing"]
    drive = get("pickle-drive")["status"]
    return {
        "briefing": {k: briefing[k] for k in ("times", "morningAt", "eveningAt")},
        "watchdog": json.loads(watchdog.read_text(encoding="utf-8-sig")) if watchdog.exists() else None,
        "pickleDrive": {k: drive[k] for k in ("enabled", "folder")},
        "allowLiveCli": get("runtime")["runtime"]["settings"]["allowLiveCli"],
        "doctor": get("doctor")["summary"],
    }


def check_pr(call, number, sha):
    info = json.loads(call("gh", "pr", "view", number, "--json", FIELDS))
    if info["state"] != "OPEN" or info["headRefOid"] != sha:
        raise RuntimeError(f"PR #{number} 열림 상태 또는 SHA 불일치")
    checks = json.loads(call("gh", "pr", "checks", number, "--json", "bucket"))
    if not checks or any(c["bucket"] != "pass" for c in checks):
        raise RuntimeError(f"PR #{number} 검사 미통과")
    return info


def test_stack(call, prs, base):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "jin"
        call("git", "worktree", "add", "--detach", str(work), base)
        try:
            for number, sha in prs:
                call("git", "fetch", "--no-tags", "origin", f"refs/pull/{number}/head", cwd=work)
                if call("git", "rev-parse", "FETCH_HEAD", cwd=work) != sha:
                    raise RuntimeError(f"PR #{number} 가져온 SHA 불일치")
                call("git", "merge", "--no-edit", "--no-gpg-sign", sha, cwd=work)
                for enc in ("utf-8", "cp949"):
                    call("py", "-3", "-m", "unittest", "discover", "-s", "tests", cwd=work, encoding=enc)
            return call("git", "rev-parse", "HEAD^{tree}", cwd=work)
        finally:
            call("git", "worktree", "remove", "--force", str(work))


def healthy(get):
    h = get("health")
    return h.get("ok") is True and h.get("server") == "jin-local-backend" and h.get("port") == 8765


def recover_hub(call, get, launch):
    if not launch:
        if not json.loads(call(*RESTART))["ok"] or not healthy(get):
            raise RuntimeError("이전 허브 재시작 실패")
        return
    # 새 프로세스가 이미 종료된 경우에만 원래 명령줄로 직접 실행한다.
    child = call(launch=launch)
    for _ in range(60):
        if child.poll() is not None:
            break
        try:
            if healthy(get):
                return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError("이전 허브 시작 실패")


def summary(result):
    rows = ["# Jin 아침 설치 결과", "", "대상 " + ", ".join(result["prs"]),
            "결과 " + result["message"]]
    rows.extend("- " + line for line in result["steps"])
    rows.extend("- 경고 " + line for line in result["warnings"])
    return "\n".join(rows) + "\n"


def install(prs, backup_root, apply=False, root=ROOT, runner=run, get=api):
    def call(*args, **kw):
        kw.setdefault("cwd", root)
        return runner(*args, **kw)

    def clean_main():
        if call("git", "branch", "--show-current") != "main" or call(
                "git", "status", "--porcelain", "--untracked-files=no"):
            raise RuntimeError("main 가지 또는 추적 파일 상태 확인 필요")
        return call("git", "rev-parse", "HEAD")

    def remote():
        return call("git", "ls-remote", "--exit-code", "origin", "refs/heads/main").split()[0]

    result = {"ok": False, "dryRun": not apply, "prs": [f"#{n} {s}" for n, s in prs],
              "steps": [], "warnings": [], "merged": [], "rolledBack": False}
    steps = result["steps"]
    backup = launch = None
    pulling = False
    try:
        base = clean_main()
        if base != call("git", "rev-parse", "origin/main") or base != remote():
            raise RuntimeError("origin/main 불일치")
        call("gh", "auth", "status")
        branches = {"main"}
        for number, sha in prs:
            info = check_pr(call, number, sha)
            if info["baseRefName"] not in branches:
                raise RuntimeError(f"PR #{number} 앞선 기반 PR 필요")
            branches.add(info["headRefName"])
        steps.append("main 및 PR 상태와 검사 통과")
        folder = Path(backup_root).resolve() / ("_보관_github-jin_" + datetime.now().strftime("%Y%m%d_%H%M"))
        if root.resolve() in folder.parents or folder.exists():
            raise RuntimeError("저장소 밖의 새 백업 폴더 필요")
        result["backup"] = str(folder)
        if not apply:
            steps.extend(["예정 · 누적 시험 UTF-8 / CP949", f"예정 · 백업 {folder}",
                          "예정 · 필요시 main 전환 및 초안 해제 후 순서대로 병합",
                          "예정 · fast-forward, 재시작, 진단 및 설정 대조, 실패 시 로컬 복구"])
            result.update(ok=True, message="모의 실행 완료")
            return result

        tree = test_stack(call, prs, base)
        steps.append("누적 시험 UTF-8 / CP949 통과")
        if not json.loads(call(*RESTART, "-WhatIf"))["ok"]:
            raise RuntimeError("허브 재시작 사전 점검 실패")
        if clean_main() != base or remote() != base:
            raise RuntimeError("시험 중 main 변경")
        folder.mkdir(parents=True)
        backup = folder
        call("git", "bundle", "create", str(folder / "repo.bundle"), "--all")
        shutil.copytree(root / "data", folder / "data")
        before = snapshot(root, get)
        (folder / "snapshot.json").write_text(json.dumps(before, ensure_ascii=False, indent=2), encoding="utf-8")
        steps.append("저장소, data, 설정 백업 완료")

        target = base
        for number, sha in prs:
            info = check_pr(call, number, sha)
            if info["baseRefName"] != "main":
                call("gh", "pr", "edit", number, "--base", "main")
            if info["isDraft"]:
                call("gh", "pr", "ready", number)
            if remote() != target:
                raise RuntimeError("병합 중 원격 main 변경")
            call("gh", "pr", "merge", number, "--merge", "--match-head-commit", sha)
            merged = json.loads(call("gh", "pr", "view", number, "--json", FIELDS))
            if merged["state"] != "MERGED" or merged["baseRefName"] != "main":
                raise RuntimeError(f"PR #{number} main 병합 미확인")
            result["merged"].append(number)
            steps.append(f"PR #{number} 병합 완료")
            target = merged["mergeCommit"]["oid"]

        if clean_main() != base or remote() != target:
            raise RuntimeError("설치 직전 main 변경")
        pulling = True
        call("git", "pull", "--ff-only", "origin", "main")
        if (clean_main() != target or call("git", "rev-parse", "origin/main") != target
                or call("git", "rev-parse", "HEAD^{tree}") != tree):
            raise RuntimeError("설치본과 병합 또는 시험 결과 불일치")
        restart = json.loads(call(*RESTART, "-CaptureLaunch"))
        if not restart["ok"]:
            launch = restart.get("launch")
            raise RuntimeError("허브 재시작 실패 " + restart["message"])
        if not healthy(get):
            raise RuntimeError("허브 상태 이상")
        after = snapshot(root, get)
        if after["doctor"]["fail"] != 0:
            raise RuntimeError("허브 진단 실패")
        for key in before:
            if key != "doctor" and before[key] != after[key]:
                result["warnings"].append(key + " 설정 변경")
        result.update(ok=True, message="설치 및 재시작 확인 완료")
    except Exception as exc:
        result["message"] = str(exc)
        if pulling:
            try:
                head = clean_main()
                if head != base:
                    if head != target:
                        raise RuntimeError("예상 밖의 커밋이라 자동 복구 중단")
                    call("git", "reset", "--hard", base)
                    result["rolledBack"] = True
                    steps.append("설치 폴더 되돌림 " + base)
                    recover_hub(call, get, launch)
                    steps.append("이전 허브 정상 확인")
            except Exception as error:
                result["warnings"].append("복구 확인 필요 " + str(error))
        if result["merged"]:
            result["warnings"].append("깃허브 main 은 앞서 있음")
    if backup:
        try:
            (backup / "설치결과.md").write_text(summary(result), encoding="utf-8")
        except OSError as error:
            result["warnings"].append("결과 저장 실패 " + str(error))
    return result


def pr_arg(value):
    if not re.fullmatch(r"[1-9][0-9]*:[0-9a-fA-F]{40}", value):
        raise argparse.ArgumentTypeError("PR번호:40자리SHA 형식 필요")
    return tuple(value.lower().split(":"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pr", action="append", type=pr_arg, required=True)
    parser.add_argument("--backup-root", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if len({n for n, _ in args.pr}) != len(args.pr):
        parser.error("PR 번호 중복")
    output = install(args.pr, args.backup_root, args.apply)
    sys.stdout.reconfigure(errors="backslashreplace")
    print(json.dumps(output) if args.json else summary(output))
    sys.exit(0 if output["ok"] else 1)
