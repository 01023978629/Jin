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
EXTERNAL = {"kakaobot": "카톡봇", "memory": "메모리", "disk": "저장소 디스크",
            "drive": "피클 드라이브", "git": "Git", "gh": "GitHub CLI",
            "claude": "Claude CLI", "codex": "Codex CLI", "keeper": "지킴이 등록"}


def run(*args, cwd, encoding=None, launch=None):
    """시험만 종료 코드와 출력을 돌려준다. gh 등은 실패 출력을 노출하지 않는다."""
    if launch:
        return subprocess.Popen(launch["command"], executable=launch["exe"], cwd=cwd,
                                creationflags=subprocess.CREATE_NO_WINDOW,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    env = dict(os.environ, GH_PROMPT_DISABLED="1", GIT_TERMINAL_PROMPT="0",
               GIT_OPTIONAL_LOCKS="0")
    if encoding:
        env["PYTHONIOENCODING"] = encoding
        env["NO_COLOR"] = "1"
        # discover -s tests가 추가한 모듈 검색 경로를 개별 재시험에서도 유지한다.
        if args[3] != "discover":
            env["PYTHONPATH"] = os.pathsep.join(filter(None, (
                str(Path(cwd) / "tests"), env.get("PYTHONPATH"))))
        return subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              encoding=encoding, errors="replace")
    proc = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True)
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
    doctor = get("doctor")
    return {
        "briefing": {k: briefing[k] for k in ("times", "morningAt", "eveningAt")},
        "watchdog": json.loads(watchdog.read_text(encoding="utf-8-sig")) if watchdog.exists() else None,
        "pickleDrive": {k: drive[k] for k in ("enabled", "folder")},
        "allowLiveCli": get("runtime")["runtime"]["settings"]["allowLiveCli"],
        "doctor": {**doctor["summary"], "failures": [
            {"id": row.get("id") or "unknown", "detail": row.get("detail") or ""}
            for row in doctor.get("checks", []) if row["status"] == "fail"]},
    }


def check_doctor(doctor, warnings):
    errors = []
    for row in doctor["failures"]:
        key = row["id"]
        if key in EXTERNAL:
            warnings.append(f"{EXTERNAL[key]} 진단 실패(바깥 사정)")
        else:
            detail = " ".join(row["detail"].split())[:160] or "상세 없음"
            errors.append(f"{key} · {detail}")
    if doctor["fail"] != len(doctor["failures"]):
        errors.append("doctor · 실패 수와 항목 불일치")
    if errors:
        raise RuntimeError("허브 진단 실패 · " + " / ".join(errors))


def check_pr(call, number, sha, allow_merged=False):
    info = json.loads(call("gh", "pr", "view", number, "--json", FIELDS))
    if sha and info["headRefOid"] != sha:
        raise RuntimeError(f"PR #{number} SHA 불일치")
    if allow_merged and info["state"] == "MERGED":
        if info["baseRefName"] != "main" or not (info.get("mergeCommit") or {}).get("oid"):
            raise RuntimeError(f"PR #{number} main 병합 미확인")
        return info
    if info["state"] != "OPEN":
        raise RuntimeError(f"PR #{number} 열림 상태 또는 SHA 불일치")
    checks = json.loads(call("gh", "pr", "checks", number, "--json", "bucket"))
    if not checks or any(c["bucket"] != "pass" for c in checks):
        raise RuntimeError(f"PR #{number} 검사 미통과")
    return info


def failed_tests(output):
    """구버전의 (모듈.클래스)와 신버전의 (모듈.클래스.메서드)를 모두 읽는다."""
    names = []
    headers = re.findall(r"^(?:FAIL|ERROR): (.*)$", output, re.M)
    for header in headers:
        match = re.match(r"(\w+) \((\w+(?:\.\w+)+)\)", header)
        if not match:
            continue
        method, path = match.groups()
        if not path.endswith("." + method):
            path += "." + method
        if all(part.isidentifier() for part in path.split(".")):
            names.append(path)
    totals = re.search(r"^FAILED \((.+)\)\s*\Z", output, re.M)
    summary = totals[1] if totals else ""
    count = sum(map(int, re.findall(r"\b(?:errors|failures)=(\d+)", summary)))
    complete = (0 < len(names) == len(headers) == count and "unexpected successes" not in summary)
    return list(dict.fromkeys(names)), complete


def log_failure(root, result, label, proc, names):
    if "testLog" not in result:
        folder = root / "data/install-logs"
        folder.mkdir(parents=True, exist_ok=True)
        result["testLog"] = str(folder / datetime.now().strftime("%Y%m%d_%H%M%S_%f_test.log"))
    result["failedTests"] = list(dict.fromkeys(result.get("failedTests", []) + names))[:20]
    tail = (proc.stdout + "\n" + proc.stderr).splitlines()[-200:]
    with Path(result["testLog"]).open("a", encoding="utf-8") as log:
        print(label, "실패", *names, sep="\n", file=log)
        for line in tail:
            if re.search(r"token|password|passwd|secret|authorization|api[_-]?key|cookie|bearer|"
                         r"gh[pousr]_|github_pat_|\bsk-|://[^/\s]+@|\d{6,}:[\w-]{30,}", line, re.I):
                line = "[인증 정보 생략]"
            print(line, file=log)


def run_suite(call, work, root, result, enc):
    def invoke(*args):
        return call(sys.executable, "-m", "unittest", *args, cwd=work, encoding=enc)

    proc = invoke("discover", "-s", "tests")
    stats = re.search(r"^Ran (\d+) tests? in ([\d.]+)s", proc.stderr, re.M)
    if proc.returncode:
        names, complete = failed_tests(proc.stderr)
        log_failure(root, result, enc, proc, names)
        if not complete:
            raise RuntimeError(f"{enc} 전체 시험 실패 · 재시험 대상 확인 필요")
        retry = invoke(*names)
        if retry.returncode or not re.search(rf"^Ran {len(names)} tests? in [\d.]+s\s+OK\s*\Z",
                                             retry.stderr, re.M):
            log_failure(root, result, enc + " 재시험", retry, names)
            raise RuntimeError(f"{enc} 재시험 미통과")
        result["warnings"].append(f"흔들린 시험 {len(names)}개 ({', '.join(names[:20])}) · {enc}")
    if not stats or not int(stats[1]):
        raise RuntimeError(f"{enc} 시험 수 확인 필요")
    result["steps"].append(f"{enc} 전체 시험 {stats[1]}개 · {stats[2]}초" +
                           (" · 재시험 통과" if proc.returncode else " · 통과"))


def test_stack(call, prs, base, root, result):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "jin"
        call("git", "worktree", "add", "--detach", str(work), base)
        try:
            for number, sha in prs:
                call("git", "fetch", "--no-tags", "origin", f"refs/pull/{number}/head", cwd=work)
                if call("git", "rev-parse", "FETCH_HEAD", cwd=work) != sha:
                    raise RuntimeError(f"PR #{number} 가져온 SHA 불일치")
                try:
                    call("git", "merge", "--no-edit", "--no-gpg-sign", sha, cwd=work)
                except RuntimeError as exc:
                    raise RuntimeError(f"PR #{number} 임시 병합 실패 · 충돌 확인 필요") from exc
            for enc in ("utf-8", "cp949"):
                run_suite(call, work, root, result, enc)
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
    if "testLog" in result:
        rows.append("- 시험 기록 " + result["testLog"])
    return "\n".join(rows) + "\n"


def check_helper(call, upstream):
    path = "scripts/install_prs.py"
    try:
        remote_sha = call("gh", "api", f"repos/{{owner}}/{{repo}}/contents/{path}?ref={upstream}",
                          "--jq", ".sha")
        # 실행 중인 파일에 저장소의 줄바꿈 규칙을 적용한다. -w 없이 객체는 쓰지 않는다.
        local_sha = call("git", "hash-object", "--path=" + path, str(Path(__file__).resolve()))
    except (OSError, RuntimeError) as exc:
        raise RuntimeError("원격 main과 설치 도우미 일치 여부 미확인") from exc
    if not re.fullmatch(r"[0-9a-f]{40}", remote_sha):
        raise RuntimeError("원격 main 설치 도우미 SHA 미확인")
    if local_sha != remote_sha:
        raise RuntimeError("원격 main과 설치 도우미가 다릅니다. 새 도우미로 다시 실행하세요")


def install(prs, backup_root, apply=False, root=ROOT, runner=run, get=api, self_update_check=False):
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

    result = {"ok": False, "dryRun": not apply, "prs": [f"#{n} {s or ''}".rstrip() for n, s in prs],
              "steps": [], "warnings": [], "merged": [], "rolledBack": False}
    steps = result["steps"]
    backup = launch = None
    pulling = False
    try:
        base = clean_main()
        upstream = remote()
        call("gh", "auth", "status")
        if self_update_check:
            check_helper(call, upstream)
            steps.append("원격 main과 설치 도우미 일치 확인")
        if base != upstream:
            if apply:
                call("git", "fetch", "--no-tags", "origin", "main")
                if call("git", "rev-parse", "FETCH_HEAD") != upstream:
                    raise RuntimeError("가져오는 중 원격 main 변경")
                call("git", "merge-base", "--is-ancestor", base, upstream)
            elif call("gh", "api", f"repos/{{owner}}/{{repo}}/compare/{base}...{upstream}",
                      "--jq", ".status") != "ahead":
                raise RuntimeError("main fast-forward 불가")
            steps.append("앞선 원격 main 포함 " + upstream)
        branches = {"main"}
        pending = []
        for index, (number, sha) in enumerate(prs):
            info = check_pr(call, number, sha, allow_merged=True)
            sha = info["headRefOid"]
            result["prs"][index] = f"#{number} {sha}"
            if info["baseRefName"] not in branches:
                raise RuntimeError(f"PR #{number} 앞선 기반 PR 필요")
            branches.add(info["headRefName"])
            if info["state"] == "MERGED":
                commit = info["mergeCommit"]["oid"]
                if apply:
                    call("git", "merge-base", "--is-ancestor", commit, upstream)
                else:
                    try:
                        status = call("gh", "api", f"repos/{{owner}}/{{repo}}/compare/{commit}...{upstream}",
                                      "--jq", ".status")
                    except (OSError, RuntimeError) as exc:
                        raise RuntimeError(f"PR #{number} main 병합 미확인") from exc
                    if status not in ("ahead", "identical"):
                        raise RuntimeError(f"PR #{number} main 병합 미확인 ({status})")
                steps.append(f"PR #{number} 이미 main 병합 확인")
            else:
                pending.append((number, sha))
        steps.append("main 및 PR 상태와 검사 통과")
        if not pending and base == upstream:
            result.update(ok=True, message="이미 설치된 main · 병합 확인 완료")
            return result
        folder = Path(backup_root).resolve() / ("_보관_github-jin_" + datetime.now().strftime("%Y%m%d_%H%M"))
        if root.resolve() in folder.parents or folder.exists():
            raise RuntimeError("저장소 밖의 새 백업 폴더 필요")
        result["backup"] = str(folder)
        if not apply:
            steps.extend(["예정 · 최종 트리 전체 시험 UTF-8 / CP949", f"예정 · 백업 {folder}",
                          "예정 · 필요시 main 전환 및 초안 해제 후 순서대로 병합",
                          "예정 · fast-forward, 재시작, 진단 및 설정 대조, 실패 시 로컬 복구"])
            result.update(ok=True, message="모의 실행 완료")
            return result

        tree = test_stack(call, pending, upstream, root, result)
        if not json.loads(call(*RESTART, "-WhatIf"))["ok"]:
            raise RuntimeError("허브 재시작 사전 점검 실패")
        if clean_main() != base or remote() != upstream:
            raise RuntimeError("시험 중 main 변경")
        folder.mkdir(parents=True)
        backup = folder
        call("git", "bundle", "create", str(folder / "repo.bundle"), "--all")
        shutil.copytree(root / "data", folder / "data")
        before = snapshot(root, get)
        (folder / "snapshot.json").write_text(json.dumps(before, ensure_ascii=False, indent=2), encoding="utf-8")
        steps.append("저장소, data, 설정 백업 완료")

        target = upstream
        for number, sha in pending:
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
        check_doctor(after["doctor"], result["warnings"])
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
        if result["merged"] or (pulling and upstream != base):
            result["warnings"].append("깃허브 main 은 앞서 있음")
    if result["ok"]:
        try:
            if __package__:
                from . import atlas_map
            else:
                import atlas_map
            reason = atlas_map.rebuild(root)["reason"]
            steps.append("코드 지도 갱신 " + ("실패 · " + reason if reason else "ok"))
        except Exception:
            steps.append("코드 지도 갱신 실패")
    if backup:
        try:
            (backup / "설치결과.md").write_text(summary(result), encoding="utf-8")
        except OSError as error:
            result["warnings"].append("결과 저장 실패 " + str(error))
    return result


def pr_arg(value):
    if re.fullmatch(r"[1-9][0-9]*", value):
        return value, None
    if not re.fullmatch(r"[1-9][0-9]*:[0-9a-fA-F]{40}", value):
        raise argparse.ArgumentTypeError("PR번호 또는 PR번호:40자리SHA 형식 필요")
    return tuple(value.lower().split(":"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pr", action="append", type=pr_arg, required=True,
                        help="PR번호 또는 PR번호:40자리SHA (번호만 주면 첫 조회의 SHA로 고정)")
    parser.add_argument("--backup-root", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--self-update-check", action="store_true",
                        help="시작 시 원격 main과 설치 도우미가 다르거나 확인할 수 없으면 중단")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if len({n for n, _ in args.pr}) != len(args.pr):
        parser.error("PR 번호 중복")
    output = install(args.pr, args.backup_root, args.apply, self_update_check=args.self_update_check)
    sys.stdout.reconfigure(errors="backslashreplace")
    print(json.dumps(output) if args.json else summary(output))
    sys.exit(0 if output["ok"] else 1)
