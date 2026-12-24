#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin — 실제 AI 코딩 · 점검 실행 엔진 (scripts/ai_runner.py)

표준 라이브러리만 씁니다. pip 패키지 0개.

하는 일
  · 지시 유형(auto · coding · sync · doctor · cli)과 대상 저장소
    (Jin · manmool · hyeonjang)를 받아 **실제로** 실행합니다.
  · coding : T3 라운드 검증 루프(만들기 → 검토하기 → 판정)를 돌립니다.
             1) 만들기 — 허용되면 배정된 AI 계정을 비대화형으로 실행(기본 600초 제한), 아니면
                점검 대상(변경점 · 파일 수 · git 상태)을 실제로 준비합니다(local-check).
             2) 검토하기 — py_compile · unittest · git diff --stat · JSON 문법 · JS 문법을
                실제로 실행해 고칠 점(issues_found)과 테스트 통과 수(tests_passed/tests_total)를 셉니다.
             3) 판정 — 통과/되돌림/중단을 정하고, 중단 조건 4종(runtime-state.json loop_rules)을 지킵니다.
             loop_enabled=false 면 예전처럼 한 번만 만들고 한 번만 검토합니다.
  · sync · doctor : server.py 의 실행기를 그대로 쓰고 결과를 실행 기록에 남깁니다.
  · 모든 실행 상세(프롬프트 · 모드 · 종료코드 · 소요시간 · 출력 요약 · diff_stat ·
    점검 결과)를 data/ai-runs/{run_id}.json 에 저장합니다.
    절대 경로 · 토큰 · 주민번호 · 동·호수 · 이메일은 마스킹합니다.

지키는 선
  · 외부 채널 게시 · 푸시 · 결제는 하지 않습니다. 점검 결과만 만듭니다.
  · 커밋 · 푸시도 하지 않습니다. 변경은 작업 폴더에만 남깁니다.
  · CLI 가 없는 PC 에서도 죽지 않고 local-check 로 내려갑니다.

단독 실행
    python3 scripts/ai_runner.py --kind doctor --json
    python3 scripts/ai_runner.py --kind coding  --repo Jin --text "문법 검사" --max-rounds 2
    python3 scripts/ai_runner.py --kind coding  --repo Jin --no-loop --text "문법 검사"
"""

import argparse
import codecs
import io
from collections import deque
from contextlib import ExitStack, contextmanager, nullcontext
from contextvars import ContextVar
import threading
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import heavy_queue
import claude_api_credential
import claude_meter
import jin_api_gate
import jin_switch

try:
    from error_log import record_swallowed_error
except Exception:                             # noqa: BLE001 — 기록 모듈 없이도 동작
    def record_swallowed_error(where, exc):
        pass


KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RUNS_DIR = DATA / "ai-runs"
LIVE_FILE = DATA / "live-state.json"
LIVE_LOCAL = DATA / "live-state.local.json"     # 이 PC 에서 동기화한 결과가 있으면 그쪽을 먼저 읽습니다
RUNTIME_FILE = DATA / "runtime-state.json"
REPO_PATHS_FILE = DATA / "repo-paths.json"

KINDS = ("auto", "coding", "sync", "doctor", "cli")
REPOS = ("Jin", "manmool", "hyeonjang", "mm-kakaobot")
AGENT_ACCOUNTS = {
    "claude": {"label": "클로드", "cli": "claude", "home": ""},
    "claude-api": {"label": "클로드 API (사용량 과금)", "cli": "claude", "home": ""},
    "codex":  {"label": "코덱스1", "cli": "codex", "home": ".codex"},
    "codex2": {"label": "코덱스2", "cli": "codex", "home": ".codex-2"},
    "codex3": {"label": "코덱스3", "cli": "codex", "home": ".codex-3"},
    "muse":   {"label": "뮤즈", "cli": "muse", "home": ""},
    # 앱에서 답을 받는 계정 — CLI 가 없어 부르지 않고, 지시를 그 에이전트 수신함(작업방)으로 넘깁니다.
    "dots1":   {"label": "다츠1", "cli": "", "home": "", "app": "dots1"},
    "dots2":   {"label": "다츠2", "cli": "", "home": "", "app": "dots2"},
    "dots3":   {"label": "다츠3", "cli": "", "home": "", "app": "dots3"},
    "pickle1": {"label": "피클1", "cli": "", "home": "", "app": "pickle1"},
    "pickle2": {"label": "피클2", "cli": "", "home": "", "app": "pickle2"},
    "pickle3": {"label": "피클3", "cli": "", "home": "", "app": "pickle3"},
    "pickle4": {"label": "피클4", "cli": "", "home": "", "app": "pickle4"},
    "none":   {"label": "부르지 않음", "cli": "", "home": ""},
}
APP_ACCOUNT_REASON = "앱에서 답을 받아 옵니다 · 자동 실행 아님"
WHO_ACCOUNT = {"클로드": "claude", "코덱스1": "codex", "코덱스2": "codex2", "코덱스3": "codex3"}
CLI_TIMEOUT_DEFAULT = 600
CLI_STALL_DEFAULT = 20
SECONDS_PER_MINUTE = 60
_STALL_MIN = ContextVar("cli_stall_min", default=CLI_STALL_DEFAULT)
CLI_TIMEOUT_MIN = 60
CLI_TIMEOUT_MAX = 3600
CLI_TIMEOUT = CLI_TIMEOUT_DEFAULT   # 기존 이름과 호환
CLI_DISABLED_MESSAGE = "실제 AI 실행이 꺼져 있어 CLI 를 부르지 않았습니다"
CHECK_TIMEOUT = 900              # unittest discover — 새 PC 에서 1,008개가 3~7분 걸려 60초로는 늘 끊겼습니다
                                 # JIN_CHECK_TIMEOUT(초, 60~3600)으로 바꿀 수 있습니다
GIT_TIMEOUT = 20
WORKTREE_BRANCH_PREFIX = "jin-ai/"
WORKTREE_DIR_NAME = "jin-ai-worktrees"
RUN_KEEP = 200                   # 실행 기록 보존 개수
STDOUT_KEEP = 6000               # 실행 기록에 남기는 출력 길이

# ── T3 라운드 루프 (v5.6) ──────────────────────────────────────────────────
# 중단 조건 4종 — runtime-state.json 의 loop_rules 에 저장되고 화면에서 바꿉니다.
LOOP_RULE_DEFAULTS = {
    "require_tests_pass": True,      # 테스트가 통과해야 통과
    "require_zero_issues": True,     # 고칠 점이 0건이어야 통과
    "stop_on_no_progress": True,     # 고칠 점이 줄지 않으면 반복 대신 안전 중단
    "ask_before_commit_pr": True,    # 커밋 · PR 은 자동 실행하지 않고 승인 대기
}
LOOP_RULES_FILE_KEY = "loop_rules"
LOOP_MAX_ROUNDS = 5
LOOP_MIN_ROUNDS = 1
LOOP_DEFAULT_ROUNDS = 3
LOOP_STATUS_LABEL = {
    "passed": "통과",
    "pending_approval": "통과 · 커밋·PR 승인 대기",
    "stopped_no_progress": "안전 중단 · 진전 없음",
    "stopped_max_rounds": "중단 · 최대 라운드",
    "stopped_canceled": "중단 · 취소 요청",
    "stopped_no_repo": "중단 · 저장소 없음",
    "running": "진행 중",
}
VERDICT_LABEL = {"passed": "통과", "retry": "되돌림", "stopped": "중단"}

RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{3,63}$")

# 마스킹 — 값은 남기지 않고 자리만 표시합니다.
TOKEN_RE = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9]{8,}"
    r"|github_pat_[A-Za-z0-9_]{10,}"
    r"|sk-[A-Za-z0-9_-]{10,}"
    r"|xox[baprs]-[A-Za-z0-9-]{8,}"
    r"|AKIA[0-9A-Z]{12,}"
    r"|(?i:bearer)\s+[A-Za-z0-9._\-]{8,})"
)
JUMIN_RE = re.compile(r"\b\d{6}\s*-\s*\d{7}\b")
DONGHO_RE = re.compile(r"\b\d{1,4}\s*동\s*\d{1,4}\s*호")
# 긴 CLI 출력 한 줄에서 같은 이메일 후보를 매 글자마다 다시 검사하지 않습니다.
EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+\.[\w.]+")
PHONE_RE = re.compile(r"\b01\d[- ]?\d{3,4}[- ]?\d{4}\b")
ABS_RE = re.compile(r"(?:/home/[^/\s]+|/Users/[^/\s]+|[A-Za-z]:\\Users\\[^\\\s]+)")
WS_RE = re.compile(r"/workspace/[^\s\"'<>]+")


# ── T3 루프 규칙 ────────────────────────────────────────────────────────────
def normalize_loop_rules(value):
    """loop_rules 를 4개 불리언 + maxRounds 로 정규화합니다 (모르는 키는 버립니다)."""
    out = dict(LOOP_RULE_DEFAULTS)
    src = value if isinstance(value, dict) else {}
    for key in LOOP_RULE_DEFAULTS:
        if key in src:
            out[key] = bool(src[key])
    try:
        rounds = int(src.get("maxRounds", LOOP_DEFAULT_ROUNDS))
    except (TypeError, ValueError):
        rounds = LOOP_DEFAULT_ROUNDS
    out["maxRounds"] = max(LOOP_MIN_ROUNDS, min(LOOP_MAX_ROUNDS, rounds))
    return out


def load_loop_rules():
    """data/runtime-state.json 의 loop_rules — 없으면 기본값."""
    rt = read_json(RUNTIME_FILE, {}) or {}
    return normalize_loop_rules(rt.get(LOOP_RULES_FILE_KEY))


def normalize_loop(cfg=None, rules=None):
    """실행 하나의 루프 설정. enabled 기본 true, maxRounds 1~5, 규칙은 저장값을 씁니다."""
    src = cfg if isinstance(cfg, dict) else {}
    enabled = src.get("enabled", True)
    try:
        rounds = int(src.get("maxRounds", src.get("max_rounds", LOOP_DEFAULT_ROUNDS)))
    except (TypeError, ValueError):
        rounds = LOOP_DEFAULT_ROUNDS
    base_rules = normalize_loop_rules(rules if rules is not None else load_loop_rules())
    # 실행별로 넘어온 규칙이 있으면 그것을 우선합니다 (테스트 · 스크립트용)
    if isinstance(src.get("rules"), dict):
        base_rules = normalize_loop_rules(dict(base_rules, **src["rules"]))
    rounds = max(LOOP_MIN_ROUNDS, min(LOOP_MAX_ROUNDS, rounds))
    base_rules["maxRounds"] = rounds
    return {"enabled": bool(enabled), "maxRounds": rounds, "rules": base_rules}


# ── 공통 ────────────────────────────────────────────────────────────────────
def now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


def new_run_id():
    return datetime.now(KST).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception as e:                                    # noqa: BLE001
        record_swallowed_error("ai_runner.read_json", e)
        return default


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def tail(text, n=STDOUT_KEEP):
    text = (text or "").strip()
    return text[-n:] if len(text) > n else text


def digits(value):
    return re.sub(r"\D", "", value or "")


def allowed_contact():
    live = read_json(LIVE_LOCAL if LIVE_LOCAL.is_file() else LIVE_FILE, {}) or {}
    contact = str(((live.get("settings") or {}).get("contact")) or "")
    if not contact:
        contact = str(((live.get("profile") or {}).get("contact")) or "")
    return contact


def mask_text(text, *, mask_numbers=True):
    """실행 기록에 남기기 전에 민감 경로 · 토큰 · 개인정보를 가립니다."""
    if not text:
        return ""
    t = str(text)
    allowed = digits(allowed_contact()) if mask_numbers else ""

    def phone_sub(m):
        hit = m.group(0)
        return hit if allowed and digits(hit) == allowed else "010-****-****"

    t = TOKEN_RE.sub("[토큰 가림]", t)
    if mask_numbers:
        t = JUMIN_RE.sub("######-#######", t)
    t = DONGHO_RE.sub("OO동 OO호", t)
    t = EMAIL_RE.sub("***@***", t)
    if mask_numbers:
        t = PHONE_RE.sub(phone_sub, t)
    t = ABS_RE.sub("<home>", t)
    t = WS_RE.sub("<path>", t)
    try:
        t = t.replace(str(ROOT), "<repo>")
    except Exception as e:                                    # noqa: BLE001
        record_swallowed_error("ai_runner.mask", e)
        pass
    return t


# ── 저장소 경로 ──────────────────────────────────────────────────────────────
def repo_path(name):
    """대상 저장소 경로를 찾습니다.

    우선순위: data/repo-paths.json → 환경변수 JIN_REPO_<NAME> → 이 저장소의 형제 폴더 → 하위 폴더.
    Jin 은 지금 이 저장소(server.py 가 있는 곳)입니다.
    """
    name = name if name in REPOS else "Jin"
    if name == "Jin":
        return ROOT
    conf = read_json(REPO_PATHS_FILE, {}) or {}
    cands = []
    if isinstance(conf, dict) and conf.get(name):
        cands.append(Path(str(conf[name])))
    env = os.environ.get("JIN_REPO_" + name.upper())
    if env:
        cands.append(Path(env))
    cands.append(ROOT.parent / name)
    cands.append(ROOT / name)
    for c in cands:
        try:
            if c and (c / ".git").exists():
                return c.resolve()
            if c and c.is_dir() and (c / "README.md").exists():
                return c.resolve()
        except OSError:
            continue
    return None


def mask_repo_paths(text, path):
    if not text or not path:
        return text or ""
    if os.name == "nt":
        pattern = r"[\\/]+".join(map(re.escape, re.split(r"[\\/]+", str(path))))
        return re.sub(pattern, "<repo>", str(text), flags=re.IGNORECASE)
    return str(text).replace(str(path), "<repo>")


# ── 실행 도우미 ─────────────────────────────────────────────────────────────
# 윈도우 작업 스케줄러로 돌 때 git · node · CLI 창이 깜빡이지 않게 합니다.
NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}


def normalize_cli_stall(value):
    return value if type(value) is int and value > 0 else CLI_STALL_DEFAULT


@contextmanager
def cli_stall_limit(minutes):
    """동시에 도는 작업방과 코딩 작업의 설정을 분리합니다."""
    token = _STALL_MIN.set(normalize_cli_stall(minutes))
    try:
        yield
    finally:
        _STALL_MIN.reset(token)


def is_stall(rc, err):
    return rc == 124 and bool(re.fullmatch(r"멈춤 — [0-9]+분 동안 출력 없음", err))


CLAUDE_API_STOP = "클로드 API 실행 실패"
CLAUDE_API_NOT_READY = "클로드 API 시작 불가"


def _stop_reason(rc, err):
    if rc == 126 and err.startswith("구독 실행 중단"):
        return "subscription_unavailable"
    if rc == 126 and err.startswith(CLAUDE_API_NOT_READY):
        return "claude_api_not_ready"
    if rc == 125 and err.startswith(CLAUDE_API_STOP):
        return "claude_api_failed"
    if is_stall(rc, err):
        return "cli_stall"
    if rc == 124 and re.fullmatch(r"[0-9]+초 제한을 넘겨 중단했습니다", err):
        return "cli_timeout"
    return None


def _communicate_cli(p, prompt, timeout, stop, answer_limit, preserve_stdout=False):
    # 줄바꿈 없는 진행 표시도 활동입니다. 입력 쓰기가 막혀도 감시는 계속합니다.
    started = last = time.monotonic()
    minutes = _STALL_MIN.get()
    idle = min(minutes * SECONDS_PER_MINUTE, timeout)  # 전체 제한보다 늦게 감지할 필요가 없습니다
    streams = [deque(), deque()]
    errors = []

    answer = []

    def read(pipe, lines):
        nonlocal last
        size = 0
        left = answer_limit if pipe is p.stdout else 0
        decoder = io.IncrementalNewlineDecoder(codecs.getincrementaldecoder("utf-8")("replace"), True)
        try:
            with pipe:
                while True:
                    chunk = pipe.read1(16384)
                    if left:
                        part = decoder.decode(chunk, final=not chunk)[:left]
                        answer.append(part)
                        left -= len(part)
                    if not chunk:
                        break
                    last = time.monotonic()
                    lines.append(chunk)
                    size += len(chunk)
                    # 실행 로그 끝부분과 마스킹 경계 앞뒤를 보존합니다.
                    while size > 1_000_000:
                        size -= len(lines.popleft())
        except OSError as exc:
            errors.append(exc)

    def write():
        try:
            with p.stdin:
                p.stdin.write(prompt.encode("utf-8"))
        except BrokenPipeError:
            pass
        except OSError as exc:
            errors.append(exc)

    threads = [threading.Thread(target=read, args=(pipe, lines), daemon=True)
               for pipe, lines in zip((p.stdout, p.stderr), streams)]
    threads.append(threading.Thread(target=write, daemon=True))
    for thread in threads:
        thread.start()
    # 파이프가 열려 있는 동안에는 부모를 회수하지 않아 그룹 번호 재사용을 막습니다.
    while any(t.is_alive() for t in threads) or p.poll() is None:
        now = time.monotonic()
        deadline = last + idle
        remaining = min(started + timeout, deadline) - now
        if remaining <= 0:
            stop()
            end = time.monotonic() + 0.5
            try:
                p.wait(timeout=0.5)
            except subprocess.TimeoutExpired as exc:
                record_swallowed_error("ai_runner.stop_delay", exc)
            for thread in threads:
                thread.join(timeout=max(0, end - time.monotonic()))
            if any(t.is_alive() for t in threads):
                record_swallowed_error("ai_runner.pipe_delay", TimeoutError("CLI 출력 통로 정리 지연"))
            if deadline < started + timeout:
                return 124, "", "멈춤 — %d분 동안 출력 없음" % minutes
            return 124, "", "%d초 제한을 넘겨 중단했습니다" % timeout
        time.sleep(min(0.05, remaining))
    if errors:
        raise errors[0]
    out, err = (b"".join(lines).decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
                for lines in streams)
    if answer_limit and p.returncode == 0:
        out = "".join(answer)
    return p.returncode, (out if preserve_stdout else out.strip()), err.strip()


def run_cmd(args, cwd, timeout=30, env=None, input_text=None, *, answer_limit=0, on_started=None,
            preserve_stdout=False, claude_api=False):
    t0 = time.time()
    e = dict(os.environ)
    if claude_api:
        # Do not inherit alternate auth providers, proxies configured via
        # Claude variables, or a user/project Claude configuration directory.
        e = {k: v for k, v in e.items() if not k.upper().startswith(
            ("ANTHROPIC_", "CLAUDE_")) and k.upper() != "DISABLE_BARE"}
    e.update(env or {})
    p = None
    try:
        if input_text is not None:
            from cli_process import cli_process
            with cli_process(args, cwd, e) as (cli, stop):
                if on_started:
                    try:
                        on_started()
                    except Exception as exc:
                        record_swallowed_error("ai_runner.on_started", exc)
                rc, out, err = _communicate_cli(cli, input_text, timeout, stop, answer_limit, preserve_stdout)
            return rc, out, err, round((time.time() - t0) * 1000)
        p = subprocess.Popen(args, cwd=str(cwd), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             encoding="utf-8", errors="replace", env=e, **NO_WINDOW)
        out, err = p.communicate(input_text, timeout=timeout)
        return p.returncode, (out if preserve_stdout else (out or "").strip()), (err or "").strip(), round((time.time() - t0) * 1000)
    except FileNotFoundError as ex:
        return 127, "", "실행 파일을 찾지 못했습니다: %s" % ex, round((time.time() - t0) * 1000)
    except subprocess.TimeoutExpired:
        kill_tree(p)
        return 124, "", "%d초 제한을 넘겨 중단했습니다" % timeout, round((time.time() - t0) * 1000)
    except Exception as ex:                              # noqa: BLE001
        record_swallowed_error("ai_runner.run_cli", ex)
        kill_tree(p)
        return 1, "", str(ex), round((time.time() - t0) * 1000)


def kill_tree(p, wait=5):
    """제한 시간을 넘긴 프로세스를 자식까지 끝냅니다.

    윈도우에서 claude.cmd · codex.cmd 는 cmd /c 를 거쳐 뜨므로 cmd 만 죽이면 진짜 CLI(node)가 남아
    출력 통로를 잡고 있고, 그동안 부른 쪽도 CLI 가 스스로 끝날 때까지 돌아오지 못했습니다.
    taskkill /T 로 자식까지 끝내고, 그래도 통로가 안 닫히면 wait 초만 기다리고 돌아옵니다."""
    if p is None or p.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=10, **NO_WINDOW)
        except Exception as e:                                # noqa: BLE001 — 아래 kill 로 넘어갑니다
            record_swallowed_error("ai_runner.kill_tree", e)
            pass
    try:
        p.kill()
    except ProcessLookupError:
        pass
    except Exception as e:                                    # noqa: BLE001
        record_swallowed_error("ai_runner.kill_tree", e)
        pass
    try:
        p.communicate(timeout=wait)
    except Exception as e:                                    # noqa: BLE001
        record_swallowed_error("ai_runner.kill_tree", e)
        pass


# ── 작업 폴더 ────────────────────────────────────────────────────────────────
def worktree_root(path) -> Path:
    root = os.environ.get("JIN_AI_WORKTREE_ROOT")
    return Path(root) if root else Path(path).resolve().parent / WORKTREE_DIR_NAME


def _worktree_error(message, origin_path, path):
    """Git 오류에서 첫 줄만 취하고 작업 폴더와 원본 경로를 가립니다."""
    line = message.splitlines()[0] if message else "Git 오류"
    for hidden_path in (path, path.parent, Path(origin_path).resolve()):
        line = mask_repo_paths(line, hidden_path)
    return mask_text(line)


def make_worktree(path, repo, run_id) -> dict:
    rc, base, _err, _ms = run_cmd(["git", "rev-parse", "--verify", "HEAD"], path, timeout=GIT_TIMEOUT)
    if rc != 0 or not base:
        return {"ok": False, "reason": "git 저장소가 아니거나 커밋이 없습니다"}

    branch = WORKTREE_BRANCH_PREFIX + run_id
    try:
        workdir = worktree_root(path).resolve() / ("%s-%s" % (repo, run_id))
        workdir.parent.mkdir(parents=True, exist_ok=True)
    except (OSError, RuntimeError, ValueError):
        return {"ok": False, "reason": "작업 폴더를 만들지 못했습니다: 상위 폴더를 준비할 수 없습니다"}

    rc, out, err, _ms = run_cmd(["git", "worktree", "add", "-b", branch, str(workdir), base],
                              path, timeout=GIT_TIMEOUT * 3)
    if rc != 0:
        return {"ok": False, "reason": "작업 폴더를 만들지 못했습니다: " + _worktree_error(err or out, path, workdir)}
    return {"ok": True, "path": workdir, "branch": branch, "base": base[:12],
            "label": "%s/%s" % (WORKTREE_DIR_NAME, workdir.name)}


def finish_worktree(origin_path, wt) -> dict:
    path = wt["path"]
    meta = {"used": True, "ok": True, "branch": wt["branch"], "base": wt["base"], "label": wt["label"],
            "changed": 0, "kept": True, "removed": False, "reason": ""}
    rc, out, err, _ms = run_cmd(["git", "status", "--porcelain"], path, timeout=GIT_TIMEOUT)
    if rc != 0:
        # 상태 확인에 실패한 폴더는 삭제하지 않습니다.
        meta["reason"] = "작업 폴더 상태를 확인하지 못했습니다: " + _worktree_error(err or out, origin_path, path)
        return meta
    meta["changed"] = len(out.splitlines())
    if meta["changed"]:
        return meta

    rc, out, err, _ms = run_cmd(["git", "worktree", "remove", str(path)], origin_path, timeout=GIT_TIMEOUT)
    if rc != 0:
        meta["reason"] = "작업 폴더를 지우지 못했습니다: " + _worktree_error(err or out, origin_path, path)
        return meta

    meta["kept"] = False
    rc, out, err, _ms = run_cmd(["git", "branch", "-D", wt["branch"]], origin_path, timeout=GIT_TIMEOUT)
    if rc != 0:
        meta["reason"] = "작업 브랜치를 지우지 못했습니다: " + _worktree_error(err or out, origin_path, path)
    else:
        meta["removed"] = True
    return meta


def normalize_cli_timeout(value) -> int:
    if isinstance(value, bool):
        return CLI_TIMEOUT_DEFAULT
    if not isinstance(value, (int, float)) and not (isinstance(value, str) and value.isdecimal()):
        return CLI_TIMEOUT_DEFAULT
    try:
        seconds = int(value)
    except (ValueError, OverflowError):
        return CLI_TIMEOUT_DEFAULT
    return max(CLI_TIMEOUT_MIN, min(CLI_TIMEOUT_MAX, seconds))


def _account_id(account):
    return account if isinstance(account, str) and account in AGENT_ACCOUNTS else "none"


def normalize_agent_accounts(value) -> dict:
    if not isinstance(value, dict):
        return {}
    return {team: account for team, account in value.items()
            if isinstance(team, str) and 1 <= len(team) <= 32
            and isinstance(account, str) and account in AGENT_ACCOUNTS and (account != "muse" or team == "meta")}


def account_for(executor="", executor_who="", accounts=None) -> str:
    accounts = normalize_agent_accounts(accounts)
    if isinstance(executor, str) and executor in accounts:
        return accounts[executor]
    if executor == "meta":
        return "muse"
    return WHO_ACCOUNT.get((executor_who or "").strip(), "none")


def agent_home_root() -> Path:
    root = os.environ.get("JIN_AGENT_HOME_ROOT")
    return Path(root) if root else Path.home()


def is_app_account(account) -> bool:
    """CLI 없이 앱에서 답을 받는 팀 계정인지 (다츠1~3 · 피클1~4)."""
    return bool(AGENT_ACCOUNTS.get(_account_id(account), {}).get("app"))


def app_agent_id(account) -> str:
    """앱 계정에 연결된 작업방 에이전트 id — CLI 계정 · none 이면 빈 글."""
    return AGENT_ACCOUNTS.get(_account_id(account), {}).get("app") or ""


def batch_args(args):
    exe = args[0]
    if os.name == "nt" and str(exe).lower().endswith((".cmd", ".bat")):
        # /s /c가 바깥 한 쌍만 벗기도록 완성한 명령줄을 Popen에 그대로 넘깁니다.
        if any(any(c in str(arg) for c in '"\r\n%') for arg in args):
            raise ValueError("배치 파일 인자에 지원하지 않는 문자가 있습니다")
        command = " ".join(f'"{arg}"' for arg in args)
        return f'cmd /d /s /c "{command}"'
    return args


_muse_lock = threading.Condition()
_muse_busy = False
_muse_cache = ("", 0, "")
MUSE_NO_PLAN = "뮤즈 요금제 없음 — 대표님이 요금제를 고르면 켜져요"
MUSE_LOGIN = "뮤즈 로그인 필요 — 대표님이 터미널에서 muse login"


def muse_executable():
    exe = shutil.which("muse")
    if exe:
        return exe
    local = os.getenv("LOCALAPPDATA")
    if local:
        path = Path(local) / "Programs" / "muse" / "muse.cmd"
        if path.is_file():
            return str(path)
    return ""


def _probe_muse(exe):
    """usage 원문은 저장하거나 화면에 보내지 않습니다."""
    global _muse_cache, _muse_busy
    reason = "뮤즈 로그인 상태 확인 불가"
    try:
        for flags in (["--json"], []):
            args = batch_args([exe, "usage", *flags])
            rc, out, err, _ = run_cmd(args, ROOT, timeout=15, env={"NO_COLOR": "1"}, input_text="")
            message = (out + err).lower()
            if "not logged in" in message:
                reason = MUSE_LOGIN
                break
            if "no_allowance" in message or "no subscription allowance" in message:
                reason = MUSE_NO_PLAN
                break
            if rc == 124:
                break
            if rc or not out.strip():
                continue
            try:
                usage = json.loads(out)
            except ValueError:
                if not flags and not out.lstrip().startswith(("{", "[")):
                    reason = ""
                continue
            if isinstance(usage, dict):
                reason = MUSE_NO_PLAN if usage.get("allowance") is None else ""
                break
    except ValueError:
        reason = "뮤즈 실행 경로 확인 필요"
    except OSError as exc:
        record_swallowed_error("ai_runner.muse_usage", exc)
    finally:
        with _muse_lock:
            _muse_cache = (exe, time.monotonic() + 30, reason)
            _muse_busy = False
            _muse_lock.notify_all()


def muse_reason(exe, wait=True):
    global _muse_busy
    if not exe:
        return "뮤즈 코드가 설치돼 있지 않아요"
    with _muse_lock:
        while True:
            previous, until, reason = _muse_cache
            if previous == exe and time.monotonic() < until:
                return reason
            if not _muse_busy:
                _muse_busy = True
                try:
                    threading.Thread(target=_probe_muse, args=(exe,), daemon=True).start()
                except RuntimeError:
                    _muse_busy = False
                    return "뮤즈 로그인 상태 확인 불가"
            if not wait:
                return "뮤즈 로그인 상태 확인 중"
            _muse_lock.wait()


_CODEX_APP_DIR = {"added": ""}      # ensure_codex_on_path() 가 PATH 끝에 붙인 Codex 앱 폴더
_CODEX_PACKAGES = (r"Software\Classes\Local Settings\Software\Microsoft\Windows"
                   r"\CurrentVersion\AppModel\Repository\Packages")


def codex_app_dir() -> str:
    """Codex 앱(Microsoft Store)에 딸린 codex.exe 가 있는 폴더 — 윈도우에서만, 없으면 빈 글.

    앱 버전마다 설치 폴더 이름이 바뀌므로 사용자 레지스트리의 패키지 목록에서 가장 높은 버전을 고릅니다."""
    if os.name != "nt":
        return ""
    try:
        import winreg
    except ImportError:
        return ""
    found = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _CODEX_PACKAGES) as root:
            for i in range(4096):
                try:
                    name = winreg.EnumKey(root, i)
                except OSError:
                    break
                if not name.startswith("OpenAI.Codex_"):
                    continue
                try:
                    with winreg.OpenKey(root, name) as sub:
                        folder = winreg.QueryValueEx(sub, "PackageRootFolder")[0]
                    version = tuple(int(x) for x in name.split("_")[1].split("."))
                except (OSError, ValueError, IndexError):
                    continue
                exe = Path(folder) / "app" / "resources" / "codex.exe"
                try:
                    if exe.is_file():
                        found.append((version, str(exe.parent)))
                except OSError:
                    continue
    except OSError:
        return ""
    return max(found)[1] if found else ""


def ensure_codex_on_path(refresh=False) -> str:
    """PATH 에 codex 가 없으면 Codex 앱 폴더를 PATH 끝에 붙이고, 찾은 codex 경로(없으면 빈 글)를 돌려줍니다.

    Jin 이 Codex 앱 안에서 켜지면 앱의 PATH 를 물려받아 codex 를 찾지만, 로그인 때 시작 프로그램으로
    켜지면 PATH 에 없어 코덱스 팀이 모두 'codex CLI 를 찾지 못했습니다' 로 멈췄습니다.
    따로 설치한 codex 가 PATH 에 있으면 그것이 먼저입니다. JIN_CODEX_APP_PATH=0 이면 하지 않습니다.
    refresh=True 는 앱이 업데이트돼 예전에 붙인 폴더가 사라졌을 때 새 폴더로 바꿉니다."""
    if os.environ.get("JIN_CODEX_APP_PATH") == "0":
        return shutil.which("codex") or ""
    old = _CODEX_APP_DIR["added"]
    if refresh and old:
        parts = os.environ.get("PATH", "").split(os.pathsep)
        os.environ["PATH"] = os.pathsep.join(p for p in parts if p != old)
        _CODEX_APP_DIR["added"] = ""
    exe = shutil.which("codex")
    if exe:
        return exe
    folder = codex_app_dir()
    if not folder:
        return ""
    os.environ["PATH"] = os.environ.get("PATH", "").rstrip(os.pathsep) + os.pathsep + folder
    _CODEX_APP_DIR["added"] = folder
    return shutil.which("codex") or ""


def resolve_agent(account, *, wait=True) -> dict:
    account = _account_id(account)
    config = AGENT_ACCOUNTS[account]
    label, cli = config["label"], config["cli"]
    agent = {"account": account, "label": label, "cli": cli, "exe": "", "env": {},
             "ready": False, "reason": ""}
    if config.get("app"):
        # 앱에서 답을 받는 계정은 준비된 것으로 보되, CLI 자동 실행은 아니라고 알립니다.
        agent["ready"] = True
        agent["reason"] = APP_ACCOUNT_REASON
        return agent
    if not cli:
        agent["reason"] = "이 팀에는 부를 AI 계정이 정해져 있지 않습니다"
        return agent
    if cli == "muse":
        agent["exe"] = muse_executable()
        agent["reason"] = muse_reason(agent["exe"], wait)
        agent["ready"] = not agent["reason"]
        return agent
    agent["exe"] = shutil.which(cli) or ""
    if not agent["exe"] and cli == "codex" and _CODEX_APP_DIR["added"]:
        # 서버가 붙여 둔 Codex 앱 폴더가 앱 업데이트로 사라졌으면 새 폴더로 바꿉니다.
        agent["exe"] = ensure_codex_on_path(refresh=True)
    if not agent["exe"]:
        agent["reason"] = "%s CLI 를 찾지 못했습니다" % cli
        return agent
    if account == "claude-api" and not claude_api_credential.is_registered():
        agent["reason"] = "클로드 API 키를 Windows 자격 증명 관리자에 등록하세요"
        return agent
    if config["home"]:
        home = agent_home_root() / config["home"]
        agent["env"] = {"CODEX_HOME": str(home)}
        # 로그인 파일은 존재만 확인하고 내용을 읽지 않습니다.
        try:
            has_auth = (home / "auth.json").is_file()
        except OSError:
            has_auth = False
        if not has_auth:
            agent["reason"] = "%s 로그인 정보가 없습니다 (codex login 필요)" % label
            return agent
    agent["ready"] = True
    return agent


def cli_env(agent) -> dict:
    """현재 계정의 CLI에만 넘길 환경 변수. Jin의 PATH는 바꾸지 않습니다."""
    env = {"CI": "1", "NO_COLOR": "1", **agent["env"]}
    if os.name != "nt" or agent["cli"] != "codex":
        return env

    # Store판 pwsh는 코덱스의 unelevated 샌드박스에서 시작되지 않습니다.
    # 별칭 또는 패키지 경로가 있으면 PowerShell 7도 빼서 Windows PowerShell 5.1을 쓰게 합니다.
    parts = env.get("PATH", os.environ.get("PATH", "")).split(os.pathsep)
    store, ps7 = set(), set()
    for entry in parts:
        folder = Path(entry.strip().strip('"'))
        name, parent = folder.name.lower(), folder.parent.name.lower()
        if name == "windowsapps" or (parent == "windowsapps" and name.startswith("microsoft.powershell_")):
            if os.path.isfile(folder / "pwsh.exe"):
                store.add(entry)
        elif parent == "powershell" and name == "7":
            ps7.add(entry)
    if store:
        env["PATH"] = os.pathsep.join(p for p in parts if p not in store and p not in ps7)
    return env


def cli_args(agent, workdir) -> list:
    exe = agent["exe"]
    if agent["cli"] == "claude":
        args = [exe, "-p"]
        if agent.get("account") == "claude-api":
            # Bare print mode uses the explicit API key, not session OAuth.
            # Only file-editing tools: a shell or plugin could inherit the key.
            args += ["--model", claude_meter.MODEL, "--bare", "--permission-mode", "acceptEdits", "--setting-sources=", "--disable-slash-commands", "--tools", "Read,Edit,Write,Grep,Glob",
                     "--strict-mcp-config", "--no-session-persistence", "--disallowed-tools", "mcp__*"]
    else:
        args = [exe, "exec", "--cd", str(workdir), "--sandbox", "workspace-write", "--color", "never", "-"]
    # 프롬프트는 cmd /c 를 지나지 않도록 표준 입력으로 넘깁니다.
    if os.name == "nt" and str(exe).lower().endswith((".cmd", ".bat")):
        args = ["cmd", "/c"] + args
    return args


def infer_kind(text):
    """한 줄 지시에서 실행 유형을 읽습니다 (명시 kind 가 없을 때)."""
    t = (text or "").lower()

    def has(*words):
        return any(w in t for w in words)

    if has("진단", "doctor", "pc 상태", "환경 점검", "환경점검"):
        return "doctor"
    if has("동기화", "새로고침", "sync", "수집", "업데이트"):
        return "sync"
    if has("코드", "개발", "테스트", "버그", "리팩터", "리펙터", "pr ", "pr점검", "깃허브",
           "배포", "저장소", "빌드", "build", "compile", "문법", "diff", "커밋", "code"):
        return "coding"
    if has("claude", "클로드", "codex", "코덱스", "cli"):
        return "cli"
    return "dry-run"


# ── 기록 ────────────────────────────────────────────────────────────────────
def save_run(doc):
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    doc["masked"] = True
    write_json(RUNS_DIR / (doc["id"] + ".json"), doc)
    try:
        files = sorted(RUNS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[RUN_KEEP:]:
            old.unlink()
    except OSError:
        pass
    return doc


def list_runs(limit=20):
    try:
        limit = max(1, min(100, int(limit)))
    except (TypeError, ValueError):
        limit = 20
    out = []
    if not RUNS_DIR.is_dir():
        return out
    files = []
    for p in RUNS_DIR.glob("*.json"):
        try:
            files.append((p.stat().st_mtime, p))
        except OSError:
            continue
    files.sort(key=lambda x: x[0], reverse=True)
    # 기록이 200개까지 쌓여도 최근 것만 읽습니다 (목록 API 가 자주 불립니다).
    for _mtime, p in files[:max(limit * 2, 60)]:
        doc = read_json(p, None)
        if not isinstance(doc, dict) or not doc.get("id"):
            continue
        out.append({
            "id": doc.get("id"),
            "kind": doc.get("kind"),
            "repo": doc.get("repo"),
            "mode": doc.get("mode"),
            "ok": bool(doc.get("ok")),
            "summary": doc.get("summary", ""),
            "startedAt": doc.get("startedAt", ""),
            "finishedAt": doc.get("finishedAt", ""),
            "durationMs": doc.get("durationMs", 0),
            "exitCode": doc.get("exitCode"),
            "queueId": doc.get("queueId", ""),
            "executorWho": doc.get("executorWho", ""),
            "loopEnabled": bool((doc.get("loop") or {}).get("enabled")),
            "loopStatus": ((doc.get("loop") or {}).get("status") or ""),
            "loopRounds": ((doc.get("loop") or {}).get("roundsRun") or 0),
            "loopMax": ((doc.get("loop") or {}).get("maxRounds") or 0),
        })
        if len(out) >= limit:
            break
    return out


def load_run(run_id):
    rid = str(run_id or "")
    if not RUN_ID_RE.match(rid):
        return None
    return read_json(RUNS_DIR / (rid + ".json"), None)



# ── 글자 수 제한 ────────────────────────────────────────────────────────────
def _limit(text, n):
    text = " ".join(str(text or "").split())
    if n and len(text) > n:
        return text[:max(0, n - 1)].rstrip() + "…"
    return text


# ── 코딩 · 테스트 ───────────────────────────────────────────────────────────
def _cli_prompt(text, repo):
    return (
        "Jin v5.6 자동 코딩 실행입니다. 저장소: %s\n"
        "지시: %s\n\n"
        "지켜 주세요:\n"
        "- Python 표준 라이브러리만 사용하고 외부 패키지를 추가하지 않습니다.\n"
        "- 기존 테스트를 깨지 않게 하고, 가능하면 테스트를 함께 보강합니다.\n"
        "- 커밋 · 푸시 · 배포 · 외부 전송은 하지 않습니다. 작업 폴더의 변경만 남깁니다.\n"
        "- 개인정보(동·호수 · 고객명 · 전화번호 · 토큰)를 새로 쓰지 않습니다.\n"
        "- 마지막에 무엇을 바꿨는지 3줄 이내로 요약합니다.\n"
    ) % (repo, (text or "").strip() or "현재 상태 점검")


def _loop_prompt(text, repo, round_no, prev_issues=None):
    """2라운드부터는 검토가 돌려준 고칠 점을 프롬프트에 그대로 넣습니다."""
    base = _cli_prompt(text, repo)
    items = [i for i in (prev_issues or []) if isinstance(i, dict)]
    if round_no <= 1 or not items:
        return base
    lines = ["", "라운드 %d — 2번(검토)에서 돌아온 고칠 점입니다. 이것만 고칩니다:" % round_no]
    for it in items[:8]:
        lines.append("- [%s] %s · %s" % (it.get("kind") or "점검", it.get("title") or "",
                                        _limit(it.get("detail") or "", 160)))
    lines.append("고친 뒤 바뀐 파일과 이유를 3줄로 요약합니다.")
    return base + "\n".join(lines)


# ── 라운드 루프 : 공통 ──────────────────────────────────────────────────────
def _call_pause(pause_check, where):
    """서버가 넘긴 일시정지 게이트. 실제로 멈췄다 돌아왔으면 True."""
    if not callable(pause_check):
        return False
    try:
        return bool(pause_check(where))
    except Exception as e:                                    # noqa: BLE001
        record_swallowed_error("ai_runner.pause_check", e)
        return False


def _call_stop(should_stop):
    """서버가 넘긴 취소 확인 — 실행 중 취소 요청이면 True."""
    if not callable(should_stop):
        return False
    try:
        return bool(should_stop())
    except Exception as e:                                    # noqa: BLE001
        record_swallowed_error("ai_runner.stop_check", e)
        return False


def _pycache_env():
    """py_compile · unittest 가 저장소에 __pycache__ 를 남기지 않게 임시 캐시로 보냅니다."""
    try:
        cache = Path(tempfile.gettempdir()) / "jin-pycache"
        cache.mkdir(parents=True, exist_ok=True)
        return {"PYTHONPYCACHEPREFIX": str(cache), "PYTHONDONTWRITEBYTECODE": "1"}
    except OSError:
        return {"PYTHONDONTWRITEBYTECODE": "1"}


def _check_timeout():
    """검토 단계 unittest 제한 시간(초). JIN_CHECK_TIMEOUT 이 있으면 60~3600 사이로 씁니다."""
    try:
        value = int(os.environ.get("JIN_CHECK_TIMEOUT") or CHECK_TIMEOUT)
    except ValueError:
        value = CHECK_TIMEOUT
    return max(60, min(3600, value))


def _test_python():
    """unittest 를 돌릴 파이썬과 덧붙일 환경 변수.

    윈도우 venv 의 python.exe 는 바탕 파이썬을 자식으로 한 번 더 띄우는 런처라, 테스트가 띄운
    시험 서버의 PID 가 어긋나 'PID 불일치' 오류가 수십 건 납니다. 그래서 venv 의 바탕 파이썬을 쓰고,
    venv 에 깔린 패키지는 PYTHONPATH 로 이어 줍니다.
    pythonw.exe 로 시작하면 테스트의 자식 프로세스가 출력 통로를 상속하지 못할 수 있어
    같은 폴더의 콘솔용 python.exe 를 우선합니다."""
    if os.name != "nt":
        return sys.executable, {}
    exe = sys.executable
    extra = {}
    base = getattr(sys, "_base_executable", "")
    if sys.prefix != sys.base_prefix and base and Path(base).is_file():
        exe = base
        site = Path(sys.prefix) / "Lib" / "site-packages"
        if site.is_dir():
            extra["PYTHONPATH"] = os.pathsep.join(p for p in (str(site), os.environ.get("PYTHONPATH", "")) if p)
    if Path(exe).name.lower() == "pythonw.exe":
        console = Path(exe).with_name("python.exe")
        if console.is_file():
            exe = str(console)
    return exe, extra


def _review_node():
    """검토용 node와 unittest가 같은 실행 파일을 찾도록 덧붙일 환경 변수."""
    node = shutil.which("node")
    if node or os.name != "nt":
        return node, {}

    try:
        exe = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe"
    except RuntimeError:  # 사용자 홈을 알 수 없어도 앱 폴더는 확인합니다.
        exe = None
    if exe is None or not os.path.isfile(exe):
        folder = codex_app_dir()
        if not folder:
            return None, {}
        exe = Path(folder) / "cua_node/bin/node.exe"
        if not os.path.isfile(exe):
            return None, {}
    path = os.environ.get("PATH", "").rstrip(os.pathsep)
    return str(exe), {"PATH": os.pathsep.join(p for p in (path, str(exe.parent)) if p)}


def _python_files(path):
    skip = {".git", "sources", "__pycache__", "node_modules", ".venv", "venv", "tests"}
    out = []
    for p in path.rglob("*.py"):
        if any(part in skip for part in p.parts):
            continue
        out.append(p)
        if len(out) >= 80:
            break
    return out


def _rel(path, target):
    try:
        return str(target.relative_to(path))
    except ValueError:
        return target.name


def _git_snapshot(path):
    rc, status, err, _ms = run_cmd(["git", "status", "--short"], path, timeout=GIT_TIMEOUT)
    rc_log, log_out, _e, _m = run_cmd(["git", "log", "-3", "--oneline"], path, timeout=GIT_TIMEOUT)
    rc_diff, diff_stat, _e, _m = run_cmd(["git", "diff", "--stat"], path, timeout=GIT_TIMEOUT)
    changed = []
    if rc == 0:
        for line in status.splitlines():
            line = line.strip()
            if not line:
                continue
            changed.append(line[3:].strip() if len(line) > 3 else line)
    return {
        "ok": rc == 0,
        "gitStatus": status if rc == 0 else "",
        "log": log_out if rc_log == 0 else "",
        "diffStat": diff_stat if rc_diff == 0 else "",
        "changed": changed,
        "clean": bool(rc == 0 and not changed),
        "err": "" if rc == 0 else tail(err, 160),
    }


# ── 라운드 루프 : 1 · 만들기 ────────────────────────────────────────────────
def paid_run(path, prompt, timeout, room=False):
    status = claude_meter.summary()
    blocked = status.get("blocked") if status else "크레딧 확인 필요"
    if blocked:
        return 125, "", CLAUDE_API_STOP + " · " + blocked, 0
    agent = resolve_agent("claude-api")
    key = claude_api_credential.read_api_key() if agent["ready"] else None
    if not key:
        return 126, "", CLAUDE_API_NOT_READY, 0
    args = cli_args(agent, path)
    if room:
        args[args.index("--tools")+1] = ""
    with jin_api_gate.relay(key) as gate:
        env = {"CI":"1", "NO_COLOR":"1", "ANTHROPIC_API_KEY":gate.token,
               "ANTHROPIC_BASE_URL":"http://127.0.0.1:%d" % gate.server_port,
               "DISABLE_PROMPT_CACHING":"1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC":"1",
               "CLAUDE_CODE_MAX_OUTPUT_TOKENS":"8192", "NO_PROXY":"127.0.0.1,localhost"}
        rc,out,err,ms = run_cmd(args,path,timeout=timeout,input_text=prompt,env=env,claude_api=True)
        if gate.error or not gate.finished or rc:
            return 125, "", CLAUDE_API_STOP + " · " + (gate.error or "호출 중단 또는 응답 미확인"), ms
        return rc, out.replace(gate.token,"[redacted]").replace(key,"[redacted]"), "", ms


def masked_skip_reasons(skipped, path):
    """만들기와 작업방 기록에 남길 계정별 준비 실패 사유입니다."""
    return {name: mask_text(mask_repo_paths(reason, path)) for name, reason in skipped.items()}


def subscription_note(hits, skipped):
    """교대 사유를 구분하고, 유료 경로 앞에는 실제 한도 소진 계정을 표시합니다."""
    parts = []
    if skipped:
        parts.append("준비 안 됨")
        for name, reason in skipped.items():
            label = AGENT_ACCOUNTS[name]["label"]
            parts.append(reason if reason.startswith(label) else "[%s] %s" % (label, reason))
    if hits:
        parts.append("한도 소진 · " + " → ".join(hits))
    return " · ".join(parts)


def _make_pass(path, repo, text, round_no=1, prev_issues=None, pause_check=None, allow_live=False,
               account="none", cli_timeout=CLI_TIMEOUT_DEFAULT, cli_slot=nullcontext):
    """1 · 만들기 — 실행이 허용되면 배정된 구독 계정부터 준비된 계정을 찾습니다.

    allow_live 는 설정 화면의 '실제 AI 실행 허용'(기본 꺼짐)입니다. 꺼져 있으면 CLI 를 부르지 않아
    구독 사용량을 쓰지 않습니다 (테스트 · 자동 루프에서 모르게 실행되는 일을 막습니다)."""
    t0 = time.time()
    _call_pause(pause_check, "만들기")
    stdout_parts, stderr_parts = [], []
    account = _account_id(account)
    label = AGENT_ACCOUNTS[account]["label"]
    timeout = normalize_cli_timeout(cli_timeout)
    cli_name = ""
    mode = "local-check"
    rc = 0
    hits, skipped = [], {}
    handoff = ""
    agent = resolve_agent(account) if allow_live and account != "muse" else None
    if agent and (account in jin_switch.SUBS or (agent["ready"] and agent.get("cli"))):
        prompt = _loop_prompt(text, repo, round_no, prev_issues)
        last_agent = None
        # 처음 실행할 때만 자리를 얻고, 교대 중에는 같은 자리를 유지합니다.
        with ExitStack() as stack:
            def invoke(active):
                nonlocal last_agent
                if last_agent is None:
                    stack.enter_context(cli_slot())
                last_agent = active
                _call_pause(pause_check, "계정 전환 확인")
                env = {"PYTHONDONTWRITEBYTECODE": "1", **cli_env(active)}
                return run_cmd(cli_args(active, path), path, timeout=timeout, env=env, input_text=prompt)

            def api():
                if last_agent is None:
                    stack.enter_context(cli_slot())
                _call_pause(pause_check, "API 예산 확인")
                return paid_run(path, prompt, timeout)

            if account in jin_switch.SUBS:
                account, result, hits, skipped = jin_switch.choose(
                    account, resolve_agent, invoke, api, first_agent=agent)
                label = AGENT_ACCOUNTS[account]["label"]
                skipped = masked_skip_reasons(skipped, path)
                if hits or skipped:
                    note = subscription_note(hits, skipped)
                    if account not in skipped and account not in hits:
                        handoff = note + " → "
                        note = handoff + (account if hits else label)
                    stdout_parts.append(note)
                rc, out, err, ms = result
                if account in skipped:
                    err = "구독 실행 중단 · " + skipped[account] + " · API 미사용"
                elif account in hits:
                    rc, err = 126, "구독 실행 중단 · " + label + " 한도 소진 · API 미사용"
                elif rc and account != "claude-api" and not _stop_reason(rc, err):
                    rc, err = 126, "구독 실행 중단 · " + label + " 로그인 또는 실행 오류 · API 미사용"
            elif account == "claude-api":
                rc, out, err, ms = api()
            else:
                rc, out, err, ms = invoke(agent)
        # CLI 출력에 로그인 경로가 있어도 실행 기록에는 남기지 않습니다.
        home = last_agent["env"].get("CODEX_HOME") if last_agent else None
        if home:
            pattern = re.compile(r"[\\/]".join(map(re.escape, re.split(r"[\\/]", home))),
                                 re.IGNORECASE if os.name == "nt" else 0)
            out = pattern.sub("<home>", out)
            err = pattern.sub("<home>", err)
        out, err = tail(mask_text(mask_repo_paths(out, path))), tail(mask_text(mask_repo_paths(err, path)))
        if account not in skipped:
            mode = "live-cli"
            cli_name = AGENT_ACCOUNTS[account]["cli"]
            stdout_parts.append("[%s 비대화형 실행 · 라운드 %d] %s\n%s" % (
                cli_name, round_no, "성공" if rc == 0 else "종료코드 %d" % rc, out))
        if err:
            stderr_parts.append(err)
    elif agent and account == "claude-api":
        rc = 126
        stderr_parts.append(CLAUDE_API_NOT_READY + " · " + agent["reason"])
    else:
        stdout_parts.append("[%s] %s" % (label, agent["reason"]) if agent else CLI_DISABLED_MESSAGE)
    snap = _git_snapshot(path)
    py_files = _python_files(path)
    if mode == "local-check":
        stdout_parts.insert(0, "[local-check · 만들기] 점검 대상 준비\n대상 저장소 %s · Python 파일 %d개" % (
            repo, len(py_files)))
    if snap.get("log"):
        stdout_parts.append("[최근 커밋]\n" + snap["log"])
    if _stop_reason(rc, "\n\n".join(stderr_parts)):
        summary = "\n\n".join(stderr_parts)
    elif mode == "live-cli":
        summary = "만들기 · %s(%s) · %s · %.1f초" % (
            handoff + label, cli_name, "성공" if rc == 0 else "종료코드 %d" % rc, ms / 1000)
    else:
        summary = "만들기 · local-check · 점검 대상 %d개 파일 · %s" % (
            len(py_files), ("변경 %d개" % len(snap["changed"])) if snap["changed"] else "변경 없음(clean)")
    return {
        "phase": "make",
        "label": "1 · 만들기",
        "round": round_no,
        "mode": mode,
        "account": account,
        "accountLabel": label,
        "hits": hits,
        "skipped": skipped,
        "cli": cli_name,
        "timeoutSec": timeout,
        "exitCode": rc,
        "durationMs": round((time.time() - t0) * 1000),
        "stdout": mask_text(mask_repo_paths("\n\n".join([p for p in stdout_parts if p]), path)),
        "stderr": mask_text(mask_repo_paths("\n\n".join([p for p in stderr_parts if p]), path)),
        "gitStatus": mask_text(mask_repo_paths(snap.get("gitStatus") or "", path)),
        "diffStat": mask_text(mask_repo_paths(snap.get("diffStat") or "", path)),
        "changed": [mask_repo_paths(c, path) for c in snap.get("changed") or []][:20],
        "summary": summary,
    }


# ── 라운드 루프 : 2 · 검토하기 ──────────────────────────────────────────────
def _js_structure_problems(text):
    """node 가 없는 PC 용 간이 JS 구조 검사 — 문자열 · 주석 · 정규식을 걷어내고 괄호 짝을 봅니다.

    완전한 파서가 아닙니다. 실제 문법 확인은 node --check 가 있으면 그것으로 하고,
    화면은 브라우저(Playwright 테스트)에서 로딩 오류 0건으로 다시 확인합니다.
    """
    s = text or ""
    out = []
    i, n = 0, len(s)
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    line = 1
    prev = ""                      # 앞의 의미 있는 글자 (정규식 / 나눗셈 구분용)
    regex_ok = set("(,=:[!&|?{};+-*%^~<>")

    def scan_regex(j):
        """j 는 여는 / 다음 위치. 끝 / 다음 위치를 돌려줍니다."""
        in_class = False
        while j < n:
            c2 = s[j]
            if c2 == "\\":
                j += 2
                continue
            if c2 == "\n":
                return j              # 한 줄을 넘으면 정규식이 아님
            if c2 == "[":
                in_class = True
            elif c2 == "]":
                in_class = False
            elif c2 == "/" and not in_class:
                return j + 1
            j += 1
        return j

    while i < n:
        c = s[i]
        if c == "\n":
            line += 1
            i += 1
            continue
        if c in " \t\r":
            i += 1
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "/":
            j = s.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "*":
            j = s.find("*/", i + 2)
            seg = s[i:(n if j < 0 else j + 2)]
            line += seg.count("\n")
            i = n if j < 0 else j + 2
            continue
        if c == "/" and (prev == "" or prev in regex_ok or prev == "return"):
            j = scan_regex(i + 1)
            if j > i + 1:
                i = j
                prev = ")"
                continue
        if c in ("'", '"', "`"):
            q = c
            i += 1
            while i < n:
                if s[i] == "\\":
                    i += 2
                    continue
                if s[i] == q:
                    break
                if s[i] == "\n":
                    line += 1
                i += 1
            i += 1
            prev = "x"
            continue
        if c in "([{":
            stack.append((c, line))
            prev = c
            i += 1
            continue
        if c in ")]}":
            if not stack:
                out.append("%d행: 닫는 괄호 '%s' 짝이 없습니다" % (line, c))
                break
            op, op_line = stack.pop()
            if op != pairs[c]:
                out.append("%d행: '%s' 가 %d행 '%s' 와 맞지 않습니다" % (line, c, op_line, op))
                break
            prev = c
            i += 1
            continue
        if c.isalnum() or c in "_$":
            j = i
            while j < n and (s[j].isalnum() or s[j] in "_$"):
                j += 1
            word = s[i:j]
            prev = word if word in ("return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw") else "x"
            i = j
            continue
        prev = c
        i += 1
    for op, op_line in stack[-3:]:
        out.append("%d행: 여는 괄호 '%s' 가 닫히지 않았습니다" % (op_line, op))
    return out


def _review_pass(path, repo):
    """2 · 검토하기 — py_compile · unittest · git diff --stat · JSON/JS 문법을 실제로 돌립니다."""
    t0 = time.time()
    checks = []
    issues = []

    def add_issue(kind, title, detail, file=""):
        """고칠 점 기록 — 절대 경로 · 토큰 · 개인정보는 남기기 전에 가립니다."""
        issues.append({
            "kind": kind,
            "title": mask_text(mask_repo_paths(str(title or ""), path)),
            "detail": mask_text(mask_repo_paths(str(detail or ""), path)),
            "file": mask_text(mask_repo_paths(str(file or ""), path)),
        })

    stdout_parts, stderr_parts = [], []
    exit_code = 0
    env_py = _pycache_env()

    # 1) Python 문법 (py_compile 실제 실행)
    py_files = _python_files(path)
    bad = []
    for p in py_files:
        rc, out, err, _ms = run_cmd([sys.executable, "-m", "py_compile", str(p)], path,
                                    timeout=30, env=env_py)
        if rc != 0:
            bad.append((_rel(path, p), tail(err or out, 160)))
    checks.append({"name": "Python 문법(py_compile)", "ok": not bad,
                   "detail": ("%d개 통과" % len(py_files)) if not bad
                   else "%d개 실패 · %s" % (len(bad), bad[0][0])})
    for rel, msg in bad[:6]:
        add_issue("문법", "%s — Python 문법 오류" % rel, msg, rel)

    # 2) 테스트 (unittest 실제 실행)
    node, node_env = _review_node()
    tests_total, tests_passed, tests_ok = 0, 0, True
    if (path / "tests").is_dir():
        test_py, test_env = _test_python()
        rc, out, err, ms = run_cmd(
            [test_py, "-m", "unittest", "discover", "-s", "tests", "-q"],
            path, timeout=_check_timeout(), env={**env_py, **test_env, **node_env})
        text_all = (out or "") + "\n" + (err or "")
        m = re.search(r"Ran (\d+) test", text_all)
        tests_total = int(m.group(1)) if m else 0
        n_fail = re.search(r"failures=(\d+)", text_all)
        n_err = re.search(r"errors=(\d+)", text_all)
        bad_n = (int(n_fail.group(1)) if n_fail else 0) + (int(n_err.group(1)) if n_err else 0)
        tests_passed = max(0, tests_total - bad_n)
        tests_ok = (rc == 0)
        detail = ("테스트 %d개 · %d개 통과" % (tests_total, tests_passed)) if tests_total else "테스트 0개"
        if not tests_ok:
            detail += " · 실패 %d" % bad_n
        checks.append({"name": "unittest", "ok": tests_ok, "detail": detail})
        stdout_parts.append("[unittest]\n" + tail(text_all, 2000))
        if not tests_ok:
            exit_code = exit_code or 1
            first = [l for l in text_all.splitlines() if l.startswith(("FAIL:", "ERROR:"))]
            add_issue("테스트", "테스트 %d개 중 %d개 실패" % (tests_total, bad_n or 1),
                      (first[0][:200] if first else tail(text_all, 200)), "tests/")
    else:
        checks.append({"name": "unittest", "ok": True, "detail": "tests/ 없음 — 건너뜀"})

    # 3) git diff --stat · status (실제 실행 — git 이 없으면 건너뜀으로 기록)
    snap = _git_snapshot(path)
    checks.append({"name": "git status", "ok": True,
                   "detail": ((("%d개 변경" % len(snap["changed"])) if snap.get("changed")
                               else "변경 없음 (clean)") if snap.get("ok")
                              else ("건너뜀 · " + (mask_repo_paths(snap.get("err"), path) or "git 없음")))})
    checks.append({"name": "git diff --stat", "ok": True,
                   "detail": mask_repo_paths(snap["diffStat"].splitlines()[-1], path) if snap.get("diffStat")
                   else ("변경 없음" if snap.get("ok") else "건너뜀 · git 없음")})

    # 4) JSON 문법
    json_bad = []
    json_count = 0
    data_dir = path / "data"
    if data_dir.is_dir():
        for p in sorted(data_dir.glob("*.json")):
            json_count += 1
            try:
                with open(p, encoding="utf-8") as f:
                    json.load(f)
            except Exception as ex:                      # noqa: BLE001
                record_swallowed_error("ai_runner.json_check", ex)
                json_bad.append((p.name, str(ex)[:120]))
    checks.append({"name": "JSON 문법(data/*.json)", "ok": not json_bad,
                   "detail": ("%d개 정상" % json_count) if not json_bad
                   else "깨짐: " + ", ".join(n for n, _e in json_bad)})
    for name, msg in json_bad[:4]:
        add_issue("JSON", "data/%s — JSON 문법 오류" % name, msg, "data/" + name)
    if json_bad:
        exit_code = exit_code or 1

    # 5) JS 문법 (node --check 가 있으면 실제 파싱, 없으면 간이 구조 검사)
    js_files = [p for p in (path / "app.js", path / "data" / "boot.js",
                            path / "data" / "mock-state.js") if p.is_file()]
    js_bad = []
    if js_files and node:
        for p in js_files:
            rc, out, err, _ms = run_cmd([node, "--check", str(p)], path, timeout=30, env=node_env)
            if rc != 0:
                js_bad.append((p.name, tail(err or out, 160)))
        label = "JS 문법(node --check)"
        ok_detail = "%d개 통과" % len(js_files)
    elif js_files:
        for p in js_files:
            try:
                problems = _js_structure_problems(p.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                problems = ["읽지 못했습니다"]
            if problems:
                js_bad.append((p.name, problems[0]))
        label = "JS 구조 검사(node 없음)"
        ok_detail = "node 없음 · 간이 검사 %d개 통과" % len(js_files)
    else:
        label, ok_detail = "JS 문법", "JS 파일 없음"
    checks.append({"name": label, "ok": not js_bad,
                   "detail": ok_detail if not js_bad else "%d개 문제 · %s" % (len(js_bad), js_bad[0][0])})
    for name, msg in js_bad[:4]:
        add_issue("JS", "%s — JS 문법/구조 문제" % name, msg, name)
    if js_bad:
        exit_code = exit_code or 1

    ok = (exit_code == 0) and all(c["ok"] for c in checks)
    return {
        "phase": "review",
        "label": "2 · 검토하기",
        "ok": ok,
        "exitCode": exit_code,
        "durationMs": round((time.time() - t0) * 1000),
        "issues": issues[:12],
        "issues_found": len(issues),
        "tests_passed": tests_passed,
        "tests_total": tests_total,
        "tests_ok": tests_ok,
        "checks": checks,
        "stdout": mask_text(mask_repo_paths("\n\n".join([p for p in stdout_parts if p]), path)),
        "stderr": mask_text(mask_repo_paths("\n\n".join([p for p in stderr_parts if p]), path)),
        "diffStat": mask_text(mask_repo_paths(snap.get("diffStat") or "", path)),
        "gitStatus": mask_text(mask_repo_paths(snap.get("gitStatus") or "", path)),
        "changed": [mask_repo_paths(c, path) for c in snap.get("changed") or []][:20],
        "clean": bool(snap.get("clean")),
    }


# ── 라운드 루프 : 판정 ──────────────────────────────────────────────────────
def _verdict_of(review, rules, prev_issues, round_no, max_rounds):
    """통과 / 되돌림 / 중단 — 중단 조건 4종을 그대로 적용합니다."""
    problems = []
    if rules.get("require_tests_pass") and not review.get("tests_ok", True):
        problems.append("테스트 미통과 (%s/%s)" % (review.get("tests_passed", 0), review.get("tests_total", 0)))
    if rules.get("require_zero_issues") and int(review.get("issues_found") or 0) > 0:
        problems.append("고칠 점 %d건" % int(review.get("issues_found") or 0))
    if not problems:
        return "passed", "", []
    found = int(review.get("issues_found") or 0)
    if rules.get("stop_on_no_progress") and prev_issues is not None and found >= int(prev_issues):
        return "stopped", "no_progress", problems
    if round_no >= max_rounds:
        return "stopped", "max_rounds", problems
    return "retry", "", problems


def _loop_summary_head(review, rounds, max_rounds):
    last = review or {}
    return "라운드 %d/%d · 고칠 점 %d · 테스트 %d/%d" % (
        len(rounds), max_rounds, int(last.get("issues_found") or 0),
        int(last.get("tests_passed") or 0), int(last.get("tests_total") or 0))


def _stopped_result(make, cfg, rounds, started):
    """멈춘 만들기를 검토 성공으로 덮거나 다음 라운드에서 다시 부르지 않습니다."""
    reason = make["stderr"]
    code = _stop_reason(make["exitCode"], reason)
    rounds.append({"n": make["round"], "make": make, "review": None, "verdict": "stopped",
                   "verdictLabel": VERDICT_LABEL["stopped"], "reason": code,
                   "problems": [reason], "durationMs": make["durationMs"]})
    loop = {"enabled": cfg["enabled"], "mode": "round" if cfg["enabled"] else "single",
            "maxRounds": cfg["maxRounds"] if cfg["enabled"] else 1, "roundsRun": len(rounds),
            "status": "stopped", "statusLabel": reason, "stoppedReason": code,
            "verdict": "stopped", "rounds": rounds, "rules": cfg["rules"], "approval": None,
            "summary": reason, "durationMs": round((time.time() - started) * 1000)}
    return {"ok": False, "mode": "t3-loop" if cfg["enabled"] else "live-cli", "exit_code": make["exitCode"],
            "summary": reason, "stderr": reason, "loop": loop, "detail": {"cli": make["cli"]},
            "git_status": make["gitStatus"], "diff_stat": make["diffStat"]}


def _coding_loop(path, repo, text, loop_cfg, pause_check=None, should_stop=None, hooks=None, allow_live=False,
                 account="none", cli_timeout=CLI_TIMEOUT_DEFAULT, cli_slot=nullcontext):
    """T3 라운드 검증 루프 — 만들기 → 검토하기 → 판정을 통과할 때까지 되풀이합니다."""
    rules = loop_cfg["rules"]
    max_rounds = loop_cfg["maxRounds"]
    started = time.time()
    rounds = []
    prev_issues = None
    status, stopped_reason = "stopped_max_rounds", "max_rounds"
    last_review = None
    paused_ms = 0

    for n in range(1, max_rounds + 1):
        if _call_stop(should_stop):
            status, stopped_reason = "stopped_canceled", "cancel"
            break
        t_round = time.time()
        prev_items = None
        if rounds:
            prev_items = ((rounds[-1].get("review") or {}).get("issues") or [])
        make = _make_pass(path, repo, text, n, prev_items, pause_check, allow_live,
                          account=account, cli_timeout=cli_timeout, cli_slot=cli_slot)
        if _stop_reason(make.get("exitCode"), make.get("stderr")):
            return _stopped_result(make, loop_cfg, rounds, started)
        if _call_stop(should_stop):
            rounds.append({"n": n, "make": make, "review": None, "verdict": "stopped",
                           "verdictLabel": VERDICT_LABEL["stopped"], "reason": "cancel",
                           "problems": ["취소 요청"], "durationMs": round((time.time() - t_round) * 1000)})
            status, stopped_reason = "stopped_canceled", "cancel"
            break
        _call_pause(pause_check, "검토하기")
        review = _review_pass(path, repo)
        # 검토를 마친 뒤 판정 전에도 한 번 더 멈출 수 있게 합니다 (일시정지 반응을 빠르게)
        if _call_pause(pause_check, "판정"):
            review["note"] = "검토 뒤 일시정지했다가 재개했습니다"
        if callable(hooks):
            # 테스트 · 모의 검증용 훅 — 운영 경로에서는 넘기지 않습니다 (허위 기록 방지)
            try:
                review = hooks(review, n) or review
            except Exception as ex:                      # noqa: BLE001
                record_swallowed_error("ai_runner.review_hook", ex)
                review["note"] = "hook 오류: " + str(ex)[:120]
        verdict, reason, problems = _verdict_of(review, rules, prev_issues, n, max_rounds)
        rounds.append({
            "n": n,
            "make": make,
            "review": review,
            "verdict": verdict,
            "verdictLabel": VERDICT_LABEL[verdict],
            "reason": reason,
            "problems": problems,
            "durationMs": round((time.time() - t_round) * 1000),
        })
        last_review = review
        if verdict == "passed":
            status, stopped_reason = "passed", ""
            break
        if verdict == "stopped":
            status = "stopped_no_progress" if reason == "no_progress" else "stopped_max_rounds"
            stopped_reason = reason
            break
        prev_issues = int(review.get("issues_found") or 0)

    approval = None
    if status == "passed":
        if rules.get("ask_before_commit_pr"):
            status = "pending_approval"
            approval = {
                "required": True,
                "state": "pending",
                "label": "커밋 · PR 승인 대기",
                "note": "통과했습니다. 커밋 · PR 은 자동으로 하지 않고 대표님 승인 뒤에만 진행합니다.",
            }
        else:
            approval = {
                "required": False,
                "state": "not_requested",
                "label": "승인 규칙 꺼짐",
                "note": "커밋·PR 규칙이 꺼져 있어 승인 대기 없이 결과만 남깁니다. 이 엔진은 커밋하지 않습니다.",
            }

    last = last_review or {}
    head = _loop_summary_head(last, rounds, max_rounds)
    label = LOOP_STATUS_LABEL.get(status, status)
    if status == "pending_approval":
        summary = "T3 루프 · %s · %s · 커밋·PR 승인 대기" % (label, head)
    elif status == "passed":
        summary = "T3 루프 · %s · %s" % (label, head)
    else:
        why = "고칠 점이 줄지 않아 안전 중단" if stopped_reason == "no_progress" else (
            "최대 라운드 도달" if stopped_reason == "max_rounds" else "취소 요청")
        summary = "T3 루프 · %s(%s) · %s" % (label, why, head)

    ok = status in ("passed", "pending_approval")
    detail = {
        "repo": repo,
        "repoPath": mask_repo_paths(str(path), path),
        "cli": ((rounds[0].get("make") or {}).get("cli") if rounds else "") or "",
        "gitStatus": last.get("gitStatus") or "",
        "files": len(_python_files(path)),
        "js": [p.name for p in (path / "app.js", path / "data" / "boot.js") if p.is_file()],
        "unittest": (path / "tests").is_dir(),
        "loopStatus": status,
        "rounds": len(rounds),
    }
    loop_doc = {
        "enabled": True,
        "mode": "round",
        "maxRounds": max_rounds,
        "roundsRun": len(rounds),
        "status": status,
        "statusLabel": label,
        "verdict": (rounds[-1].get("verdict") if rounds else ""),
        "stoppedReason": stopped_reason,
        "rules": dict(rules),
        "rounds": rounds,
        "approval": approval,
        "summary": head,
        "durationMs": round((time.time() - started) * 1000),
        "pausedMs": paused_ms,
    }
    return {
        "ok": ok,
        "mode": "t3-loop",
        "exit_code": 0 if ok else 1,
        "summary": summary,
        "detail": detail,
        "loop": loop_doc,
        "stdout": last.get("stdout") or "",
        "stderr": last.get("stderr") or "",
        "diff_stat": last.get("diffStat") or "",
        "git_status": last.get("gitStatus") or "",
        "checks": last.get("checks") or [],
    }


def _single_coding(path, repo, text, loop_cfg, pause_check=None, allow_live=False,
                   account="none", cli_timeout=CLI_TIMEOUT_DEFAULT, cli_slot=nullcontext):
    """loop_enabled=false — 예전처럼 한 번 만들고 한 번 검토합니다."""
    started = time.time()
    make = _make_pass(path, repo, text, 1, None, pause_check, allow_live,
                      account=account, cli_timeout=cli_timeout, cli_slot=cli_slot)
    if _stop_reason(make.get("exitCode"), make.get("stderr")):
        return _stopped_result(make, loop_cfg, [], started)
    review = _review_pass(path, repo)
    checks = review["checks"]
    ok = bool(review["ok"])
    cli_name = make.get("cli") or ""
    if make.get("mode") == "live-cli":
        summary = "코딩·테스트 실행 · live-cli(%s) · %s" % (cli_name, "정상" if ok else "확인 필요")
    else:
        summary = "코딩·테스트 실행 · local-check · %s · 검사 %d/%d" % (
            "정상" if ok else "확인 필요", len([c for c in checks if c["ok"]]), len(checks))
    return {
        "ok": ok,
        "mode": make["mode"] if make["mode"] == "live-cli" else "local-check",
        "exit_code": review["exitCode"],
        "summary": summary,
        "detail": {
            "repo": repo,
            "repoPath": mask_repo_paths(str(path), path),
            "cli": cli_name,
            "cliMs": make.get("durationMs", 0),
            "gitStatus": review.get("gitStatus") or "",
            "files": len(_python_files(path)),
            "js": [p.name for p in (path / "app.js", path / "data" / "boot.js") if p.is_file()],
            "unittest": (path / "tests").is_dir(),
            "loopStatus": "",
        },
        "loop": {
            "enabled": False,
            "mode": "single",
            "maxRounds": 1,
            "roundsRun": 1,
            "status": "passed" if ok else "stopped",
            "statusLabel": "통과" if ok else "확인 필요",
            "verdict": "passed" if ok else "stopped",
            "stoppedReason": "" if ok else "issues",
            "rules": dict(loop_cfg["rules"]),
            "rounds": [{
                "n": 1,
                "make": make,
                "review": review,
                "verdict": "passed" if ok else "stopped",
                "verdictLabel": VERDICT_LABEL["passed" if ok else "stopped"],
                "reason": "" if ok else "issues",
                "problems": [] if ok else ["고칠 점 %d건" % review["issues_found"]],
                "durationMs": review["durationMs"],
            }],
            "approval": None,
            "summary": "라운드 1/1 · 고칠 점 %d · 테스트 %d/%d" % (
                review["issues_found"], review["tests_passed"], review["tests_total"]),
            "durationMs": make.get("durationMs", 0) + review["durationMs"],
        },
        "stdout": (make.get("stdout") or "") + "\n\n" + (review.get("stdout") or ""),
        "stderr": (make.get("stderr") or "") + "\n\n" + (review.get("stderr") or ""),
        "diff_stat": review.get("diffStat") or "",
        "git_status": review.get("gitStatus") or "",
        "checks": checks,
    }


def _coding(repo, text, loop_cfg=None, pause_check=None, should_stop=None, hooks=None, allow_live=False,
            account="none", cli_timeout=CLI_TIMEOUT_DEFAULT, run_id="", cli_slot=nullcontext):
    path = repo_path(repo)
    loop_cfg = normalize_loop(loop_cfg)
    wt = make_worktree(path, repo, run_id or new_run_id()) if allow_live and path is not None else None
    live = bool(wt and wt["ok"])
    worktree = {"used": False, "ok": True, "reason": ""}
    prefix = ""
    if allow_live and not live:
        worktree.update(ok=False, reason=wt["reason"] if wt else "대상 저장소를 찾지 못했습니다")
        prefix = "작업 폴더를 만들지 못해 AI 를 부르지 않았습니다 · "
    if path is None:
        return {
            "ok": False, "mode": "local-check", "exit_code": 2,
            "summary": prefix + ("대상 저장소를 찾지 못했습니다 · %s" % repo),
            "detail": {"reason": "repo_missing", "repo": repo,
                       "hint": "data/repo-paths.json 또는 JIN_REPO_%s 환경변수로 경로를 지정하세요" % repo.upper()},
            "checks": [{"name": "저장소 경로", "ok": False, "detail": "찾지 못함"}],
            "loop": {"enabled": bool(loop_cfg["enabled"]), "mode": "round" if loop_cfg["enabled"] else "single",
                     "maxRounds": loop_cfg["maxRounds"], "roundsRun": 0, "status": "stopped_no_repo",
                     "statusLabel": LOOP_STATUS_LABEL["stopped_no_repo"], "verdict": "", "stoppedReason": "no_repo",
                     "rules": dict(loop_cfg["rules"]), "rounds": [], "approval": None,
                     "summary": "저장소 없음", "durationMs": 0},
            "git_status": "", "diff_stat": "", "stdout": "", "stderr": "",
            "worktree": worktree,
        }

    workdir = wt["path"] if live else path
    try:
        if loop_cfg["enabled"]:
            res = _coding_loop(workdir, repo, text, loop_cfg, pause_check, should_stop, hooks, live,
                               account=account, cli_timeout=cli_timeout, cli_slot=cli_slot)
        else:
            res = _single_coding(workdir, repo, text, loop_cfg, pause_check, live,
                                 account=account, cli_timeout=cli_timeout, cli_slot=cli_slot)
    except (heavy_queue.WaitExpired, heavy_queue.Canceled):
        raise
    except Exception as ex:                              # noqa: BLE001
        if not live:
            raise
        record_swallowed_error("ai_runner.coding", ex)
        # 오류가 나도 작업 폴더 정리 결과를 기록하고 경로는 가립니다.
        res = {"ok": False, "mode": "error", "exit_code": 1,
               "summary": "실행 중 오류: " + _worktree_error(str(ex), path, workdir)[:140]}
    finally:
        if live:
            worktree = finish_worktree(path, wt)
    res["summary"] = prefix + res["summary"]
    res["worktree"] = worktree
    return res


# ── 동기화 · 진단 · CLI 점검 ────────────────────────────────────────────────
def _sync(adapters):
    fn = (adapters or {}).get("sync")
    if not callable(fn):
        return {"ok": False, "mode": "sync-fallback", "exit_code": 2,
                "summary": "동기화 실행기를 찾지 못했습니다", "detail": {}, "checks": []}
    r = fn(days=14, quick=False) or {}
    live = r.get("live") or {}
    if r.get("ok") and not r.get("fallback"):
        summary = "동기화 완료 · " + (live.get("generatedLabel") or "")
    else:
        summary = "동기화 안전 폴백 · " + str(r.get("message") or r.get("reason") or "")
    return {
        "ok": bool(r.get("ok")),
        "mode": "live-sync" if not r.get("fallback") else "sync-fallback",
        "exit_code": 0 if r.get("ok") else 1,
        "summary": summary,
        "detail": {"reason": r.get("reason", ""), "sources": len(r.get("sources") or []),
                   "elapsedMs": r.get("elapsedMs", 0)},
        "checks": [{"name": "원천 동기화", "ok": bool(r.get("ok")), "detail": summary}],
    }


def _doctor(adapters):
    fn = (adapters or {}).get("doctor")
    if not callable(fn):
        return {"ok": False, "mode": "local-check", "exit_code": 2,
                "summary": "진단 실행기를 찾지 못했습니다", "detail": {}, "checks": []}
    d = fn() or {}
    s = d.get("summary") or {}
    fails = [c.get("label") for c in (d.get("checks") or []) if c.get("status") == "fail"]
    summary = "PC 진단 · 정상 %s · 확인 %s · 실패 %s" % (s.get("ok", 0), s.get("warn", 0), s.get("fail", 0))
    return {
        "ok": bool(d.get("ok")),
        "mode": "local-check",
        "exit_code": 0 if d.get("ok") else 1,
        "summary": summary,
        "detail": {"worst": d.get("worst"), "fail": fails[:4], "elapsedMs": d.get("elapsedMs", 0)},
        "checks": [{"name": c.get("label", ""), "ok": c.get("status") in ("ok", "warn", "skip"),
                    "detail": c.get("detail", "")} for c in (d.get("checks") or [])][:12],
    }


def _cli_check(allow_live=True):
    """AI 계정 준비 상태만 확인합니다. 뮤즈는 usage 결과를 잠시 재사용합니다."""
    off = "" if allow_live else " · 실제 AI 실행은 꺼져 있음"
    found = []
    checks = []
    for account in AGENT_ACCOUNTS:
        if account == "none":
            continue
        agent = resolve_agent(account)
        label, ready, reason = agent["label"], agent["ready"], agent["reason"]
        if ready and agent.get("cli"):
            found.append(label)
        checks.append({"label": label, "ready": ready, "reason": reason,
                       "name": label, "ok": ready, "detail": reason or "준비됨"})
    if found:
        return {"ok": True, "mode": "cli-check", "exit_code": 0,
                "summary": "CLI 상태 점검 · " + " · ".join(found) + off,
                "detail": {"cli": found}, "checks": checks}
    return {"ok": False, "mode": "cli-check", "exit_code": 1,
            "summary": "준비된 AI 계정 없음 — 로컬 점검(local-check)으로 대체합니다" + off,
            "detail": {"cli": []}, "checks": checks}


def _dry_run(text):
    hits = []
    if PHONE_RE.search(text or ""):
        hits.append("연락처")
    if DONGHO_RE.search(text or ""):
        hits.append("동·호수")
    summary = "지시 접수 · 기록만 남김 (dry-run · 외부 전송 없음)"
    if hits:
        summary = "지시 접수 · 개인정보 표현 감지(%s) — 실행 전 확인이 필요합니다" % ", ".join(hits)
    return {"ok": True, "mode": "dry-run", "exit_code": 0, "summary": summary,
            "detail": {"guard": hits}, "checks": []}


# ── 실행 ────────────────────────────────────────────────────────────────────
def run(kind="auto", repo="Jin", text="", queue_id="", executor="", executor_who="",
        adapters=None, loop=None, pause_check=None, should_stop=None, hooks=None, allow_live=False,
        account=None, cli_timeout=None, cli_stall_min=None):
    """지시 하나를 실제로 실행하고 실행 기록을 남깁니다.

    loop = {"enabled": bool, "maxRounds": 1~5, "rules": {...}} — 생략하면 기본 켜짐(3라운드)이고
    중단 조건은 data/runtime-state.json 의 loop_rules 를 따릅니다.
    pause_check(where) · should_stop() 은 서버(일시정지/취소)가 넘기는 게이트입니다.
    hooks 는 테스트 전용 — 운영 경로에서는 넘기지 않습니다.
    allow_live=True 일 때만 claude/codex CLI 를 실제로 부릅니다 (서버는 설정의 allowLiveCli 를 넘깁니다).
    account 를 생략하면 담당자 이름으로 계정을 정하고, cli_timeout 을 생략하면 기본 제한 시간을 씁니다.
    """
    kind = (kind or "auto").strip().lower()
    if kind not in KINDS and kind != "dry-run":
        kind = "auto"
    repo = repo if repo in REPOS else "Jin"
    account = account_for(executor, executor_who) if account is None else _account_id(account)
    cli_timeout = normalize_cli_timeout(cli_timeout)
    loop_cfg = normalize_loop(loop)
    run_id = new_run_id()
    started = now_iso()
    t0 = time.time()

    resolved = infer_kind(text) if kind == "auto" else kind
    doc = {
        "schema": "jin-ai-run/1",
        "id": run_id,
        "kind": resolved,
        "requestedKind": kind,
        "repo": repo,
        "queueId": str(queue_id or ""),
        "executor": str(executor or ""),
        "executorWho": str(executor_who or ""),
        "account": account,
        "accountLabel": AGENT_ACCOUNTS[account]["label"],
        "cliTimeoutSec": cli_timeout,
        "cliStallMin": normalize_cli_stall(cli_stall_min),
        "prompt": mask_text(text),
        "startedAt": started,
        "finishedAt": "",
        "durationMs": 0,
        "mode": "dry-run",
        "ok": True,
        "exitCode": 0,
        "stdout": "",
        "stderr": "",
        "diffStat": "",
        "gitStatus": "",
        "checks": [],
        "summary": "",
        "detail": {},
        "loop": {},
        "note": "표준 라이브러리만 사용 · 외부 게시/푸시 없음 · 구독 소진 시 API 비용 발생 가능 · 민감정보 마스킹",
    }
    try:
        if is_app_account(account):
            # 앱에서 답을 받는 계정 — CLI · 작업 사본 · T3 라운드 루프를 돌리지 않습니다.
            res = {"ok": True, "mode": "app-inbox", "exit_code": 0,
                   "summary": "%s에게 넘김(앱에서 답 받기)" % AGENT_ACCOUNTS[account]["label"],
                   "detail": {"account": account, "appAgent": app_agent_id(account)}, "checks": []}
        elif resolved == "coding":
            with cli_stall_limit(cli_stall_min):
                res = _coding(repo, text, loop_cfg, pause_check, should_stop, hooks, allow_live,
                              account=account, cli_timeout=cli_timeout, run_id=run_id,
                              cli_slot=(adapters or {}).get("cli_slot", nullcontext))
        elif resolved == "sync":
            res = _sync(adapters)
        elif resolved == "doctor":
            res = _doctor(adapters)
        elif resolved == "cli":
            res = _cli_check(allow_live=allow_live)
        else:
            res = _dry_run(text)
    except (heavy_queue.WaitExpired, heavy_queue.Canceled):
        raise
    except Exception as ex:                              # noqa: BLE001
        record_swallowed_error("ai_runner.run", ex)
        import traceback
        traceback.print_exc()
        res = {"ok": False, "mode": "error", "exit_code": 1,
               "summary": "실행 중 오류: " + str(ex)[:140], "detail": {}, "checks": []}

    doc["ok"] = bool(res.get("ok"))
    doc["mode"] = res.get("mode") or "error"
    doc["exitCode"] = res.get("exit_code", 0)
    doc["stdout"] = mask_text(res.get("stdout") or "")
    doc["stderr"] = mask_text(res.get("stderr") or "")
    doc["diffStat"] = mask_text(res.get("diff_stat") or "")
    doc["gitStatus"] = mask_text(res.get("git_status") or "")
    doc["checks"] = res.get("checks") or []
    doc["summary"] = res.get("summary") or ""
    doc["detail"] = res.get("detail") or {}
    doc["worktree"] = (res.get("worktree") or {}) if resolved == "coding" else {}
    loop_doc = res.get("loop")
    if isinstance(loop_doc, dict) and loop_doc:
        doc["loop"] = loop_doc
    else:
        doc["loop"] = {
            "enabled": False, "mode": "none",
            "maxRounds": loop_cfg["maxRounds"], "roundsRun": 0,
            "status": "", "statusLabel": "", "verdict": "", "stoppedReason": "",
            "rules": dict(loop_cfg["rules"]), "rounds": [], "approval": None,
            "summary": "", "durationMs": 0,
            "note": "T3 라운드 루프는 코딩·테스트 실행에만 적용됩니다",
        }
    doc["finishedAt"] = now_iso()
    doc["durationMs"] = res.get("duration_ms") or round((time.time() - t0) * 1000)
    doc["detail"]["runId"] = run_id
    doc["detail"]["loopStatus"] = (doc["loop"] or {}).get("status", "")
    save_run(doc)
    return doc


def main():
    from console import safe_console       # 스크립트로 띄울 때만 씁니다(같은 폴더)
    safe_console()
    ap = argparse.ArgumentParser(description="Jin AI 코딩 · 점검 실행 엔진")
    ap.add_argument("--kind", default="auto", choices=list(KINDS) + ["dry-run"])
    ap.add_argument("--repo", default="Jin", choices=list(REPOS))
    ap.add_argument("--text", default="")
    ap.add_argument("--queue-id", default="")
    ap.add_argument("--no-loop", action="store_true", help="T3 라운드 루프 없이 한 번만 만들고 검토합니다")
    ap.add_argument("--max-rounds", type=int, default=LOOP_DEFAULT_ROUNDS, help="최대 라운드 (1~5)")
    ap.add_argument("--json", action="store_true", help="실행 기록 전체를 JSON 으로 출력")
    ap.add_argument("--live", action="store_true", help="claude/codex CLI 를 실제로 부릅니다 (기본은 로컬 점검만)")
    ap.add_argument("--account", choices=AGENT_ACCOUNTS, help="실행할 AI 계정")
    ap.add_argument("--timeout", type=int, help="AI CLI 제한 시간(초, 기본 600)")
    args = ap.parse_args()
    loop_cfg = {"enabled": not args.no_loop, "maxRounds": args.max_rounds}
    doc = run(kind=args.kind, repo=args.repo, text=args.text, queue_id=args.queue_id, loop=loop_cfg,
              allow_live=args.live, account=args.account, cli_timeout=args.timeout)
    if args.json:
        print(json.dumps(doc, ensure_ascii=False, indent=1))
    else:
        print("[%s] %s · %s · %s" % (doc["mode"], doc["kind"], "OK" if doc["ok"] else "FAIL", doc["summary"]))
        lp = doc.get("loop") or {}
        if lp.get("enabled"):
            for r in lp.get("rounds") or []:
                rv = r.get("review") or {}
                print("  라운드 %s · %s · 고칠 점 %s · 테스트 %s/%s" % (
                    r.get("n"), r.get("verdictLabel"), rv.get("issues_found", 0),
                    rv.get("tests_passed", 0), rv.get("tests_total", 0)))
            print("  판정: %s" % lp.get("statusLabel"))
        print("기록: data/ai-runs/%s.json" % doc["id"])
    return 0 if doc["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
