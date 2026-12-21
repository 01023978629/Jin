#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""작업방 자동 실행 — 클로드 · 코덱스 · 뮤즈 단계를 Jin 이 CLI 로 직접 부르고, 나온 글을 그 단계의 답으로 등록합니다.

표준 라이브러리만 씁니다. 순서 · 기록은 scripts/rooms.py 가, CLI 찾기 · 로그인 확인은 scripts/ai_runner.py 가 맡습니다.

언제 부르나 (셋 다 맞을 때만)
  · 설정의 '실제 AI 실행 허용' 이 켜져 있고 (기본 꺼짐 — 꺼져 있으면 구독 사용량을 쓰지 않습니다)
  · 그 작업방의 '자동 실행' 이 켜져 있고
  · 지금 답을 기다리는 단계의 담당이 CLI 가 있는 에이전트(클로드 · 코덱스1~3 · 뮤즈)일 때.
  피클처럼 CLI 가 없는 에이전트 단계는 전과 같이 파일 · MCP · 화면 · 텔레그램으로 답을 받습니다.

지키는 선
  · 글로 된 답만 받습니다. 저장소가 아닌 빈 작업 폴더(data/rooms-work)에서 부르고,
    코덱스는 읽기 전용 샌드박스로, 클로드는 도구(명령 실행 · 파일 고치기 · 웹 · MCP)를 모두 뺀 -p(한 번 답하고 끝) 로 부릅니다.
  · 한 번에 하나씩 부릅니다. 못 불렀거나 답이 비면 이유만 남기고 스스로 다시 하지 않습니다
    (화면의 [다시 실행] 을 눌러야 다시 합니다) — 모르는 사이에 사용량이 새지 않게.
  · CLI 가 도는 동안 수정 요청 · 중단 · 화면 등록이 들어오면 늦게 온 답은 쓰지 않습니다.
    이미 시작한 CLI 는 끝까지(제한 시간까지) 돕니다.
"""

from contextlib import nullcontext

import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

import heavy_queue
import ai_runner
import rooms
import routines

# 작업방 에이전트 id → ai_runner 의 AI 계정 id (이름이 같습니다)
ACCOUNT = {agent: agent for agent in rooms.CLI_AGENTS}
ANSWER_FILE = "last-answer.md"      # 코덱스가 마지막 답만 따로 쓰는 파일
READY_CACHE_SEC = 15.0              # 화면이 6초마다 묻는 '준비됐나' 를 매번 다시 찾지 않습니다
ERR_KEEP = 200
# 예약을 등록하지 않고 기존 검증 함수에서 모델 생략 시의 기본값만 얻습니다.
DEFAULT_CLAUDE_MODEL = routines.validate(dict(
    id="rooms", title="작업방", team="claude", rule="daily", time="00:00", cwd=".", text="작업방"
))["model"]

PROMPT_HEAD = f"""아래는 Jin 작업방의 단계 요청입니다. 이 단계의 답만 글로 써 주세요.

- {rooms.REQUEST_GUIDE}
- 출력한 글이 그대로 이 단계의 답으로 등록됩니다. 도구나 MCP를 사용하지 마세요.
- 승인 여부와 관계없이 파일 생성 · 수정 · 명령 실행 · 설치 · 병합 · 커밋 · 푸시 · 게시 · 결제 · 외부 전송을 하지 마세요.
- 답에 고객 이름 · 동호수 · 전화번호를 넣지 마세요.
- 인사말이나 진행 설명 없이 결과만 적습니다.

────────────────────────

"""


def build_prompt(request_text):
    text = (request_text or "").strip()
    # 수신함용 답 파일 안내와 승인 조건은 CLI에 적용하지 않습니다.
    header, sep, body = text.partition("\n## 대표 요청\n")
    if sep and header.startswith("# Jin 작업방 요청") and "\n- 답 쓰는 곳:" in header:
        text = header.split("\n- 답 쓰는 곳:", 1)[0] + "\n" + sep + body
    return PROMPT_HEAD + text + "\n"


def cli_args(agent, workdir, answer_file):
    """글만 받는 실행 인자. 뮤즈는 임시 파일, 나머지는 표준 입력으로 넘깁니다."""
    exe = agent["exe"]
    if agent["cli"] == "muse":
        args = [exe, "exec", "--prompt-file", str(answer_file), "--workspace", str(workdir),
                "--disable-write", "--disable-shell", "--disable-web-tools", "--disable-request-user-input",
                "--disable-reminders", "--no-foreign-personal-context", "--approval-mode", "never",
                "--max-model-steps", "2", "--no-session-log"]
        if agent.get("model"):
            args.extend(["--model", agent["model"]])
    elif agent["cli"] == "claude":
        model = os.getenv("JIN_ROOMS_CLAUDE_MODEL", "").strip() or DEFAULT_CLAUDE_MODEL
        args = [exe, "-p", "--model", model, "--tools", "", "--disallowedTools", "mcp__*"]
    else:
        args = [exe, "exec", "--cd", str(workdir), "--sandbox", "read-only", "--skip-git-repo-check",
                "--color", "never", "--output-last-message", str(answer_file), "-"]
    return ai_runner.batch_args(args)


def _read(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _remove(path):
    try:
        path.unlink()
    except OSError:
        pass


def _clean_prompt(tmp):
    started = time.monotonic()
    try:
        shutil.rmtree(tmp)
    except OSError as exc:
        ai_runner.record_swallowed_error("rooms_runner.prompt_cleanup", exc)
    if time.monotonic() - started > 0.5:
        ai_runner.record_swallowed_error("rooms_runner.prompt_delay", TimeoutError("뮤즈 임시 파일 정리 지연"))


def execute(account, prompt, timeout, workdir, model="", on_call=None, before_call=None):
    """답과 실행 계정을 돌려주고, 구독 계정의 한도 소진과 준비 실패를 구분합니다."""
    agent = ai_runner.resolve_agent(account)
    label = agent["label"]
    cli = agent.get("cli", "")
    details = {}
    if not agent["ready"] and account not in ai_runner.jin_switch.SUBS:
        return {"ok": False, "text": "", "reason": agent.get("reason", ""), "ms": 0, "label": label, "unavailable": True}
    workdir = Path(workdir)
    if cli == "muse":
        workdir.mkdir(parents=True, exist_ok=True)
        started = (lambda: on_call(account)) if on_call else None
        env = ai_runner.cli_env(agent)
        agent = dict(agent, model=model)
        tmp = tempfile.mkdtemp()
        try:
            path = Path(tmp) / "prompt.txt"
            path.write_bytes(prompt.encode("utf-8"))
            # 빈 stdin으로 기존 CLI 제한 시간과 자식 프로세스 정리를 유지합니다.
            args = cli_args(agent, workdir, path)
            if before_call and not before_call():
                return {"ok": False, "text": "", "reason": "실행 대기", "ms": 0, "label": label}
            rc, out, err, ms = ai_runner.run_cmd(args, workdir, timeout=timeout,
                                                 env=env, input_text="", answer_limit=rooms.MAX_TEXT, on_started=started)
        finally:
            _clean_prompt(tmp)
    elif account in ai_runner.jin_switch.SUBS:
        def invoke(active):
            workdir.mkdir(parents=True, exist_ok=True)
            answer = workdir / ANSWER_FILE
            _remove(answer)
            current = ai_runner.cli_env(active)
            callback = (lambda: on_call(active.get("account",account))) if on_call else None
            code, output, error, elapsed = ai_runner.run_cmd(
                cli_args(active,workdir,answer),workdir,timeout=timeout,env=current,
                input_text=prompt,answer_limit=rooms.MAX_TEXT,on_started=callback)
            if not code and active["cli"] == "codex":
                output = _read(answer).strip() or output
            _remove(answer)
            return code,output,error,elapsed

        chosen, result, hits, skipped = ai_runner.jin_switch.choose(
            account, ai_runner.resolve_agent, invoke,
            lambda: ai_runner.paid_run(workdir, prompt, timeout, room=True), first_agent=agent)
        skipped = ai_runner.masked_skip_reasons(skipped, workdir)
        details = {"account": chosen, "hits": hits, "skipped": skipped}
        if chosen in skipped:
            return {"ok": False, "text": "", "reason": skipped[chosen], "ms": 0, "label": label,
                    "unavailable": True, **details}
        rc, out, err, ms = result
        if chosen != account:
            label = ai_runner.AGENT_ACCOUNTS[chosen]["label"]
            cli = ai_runner.AGENT_ACCOUNTS[chosen]["cli"]
        out = out[:rooms.MAX_TEXT]
    else:
        return {"ok":False,"text":"","reason":"지원하지 않는 계정","ms":0,"label":label}
    text = (out or "").strip()
    if rc != 0:
        tail = ai_runner.mask_text(" ".join((err or out or "").split()))[-ERR_KEEP:]
        if ai_runner.is_stall(rc, err):
            reason = err
        elif cli == "muse" and rc in (1, 2, 130, 143):
            reason = "뮤즈 %s (종료코드 %d)" % ({1: "실행 실패", 2: "인자 오류", 130: "실행 취소", 143: "실행 중단"}[rc], rc)
        elif rc == 124:
            reason = "%s %d초 안에 답하지 못했습니다 (설정의 CLI 제한 시간)" % (rooms.josa(label, "이", "가"), timeout)
        elif rc == 127:
            reason = "%s CLI 를 실행하지 못했습니다" % cli
        else:
            reason = "%s 종료코드 %d 로 끝났습니다" % (rooms.josa(label, "이", "가"), rc) + (" — " + tail if tail else "")
        return {"ok": False, "text": "", "reason": reason, "ms": ms, "label": label, **details}
    if not text:
        return {"ok": False, "text": "", "reason": "%s 빈 답을 돌려줬습니다" % rooms.josa(label, "이", "가"),
                "ms": ms, "label": label, **details}
    return {"ok": True, "text": text, "reason": "", "ms": ms, "label": label, **details}


class RoomRunner:
    """자동 실행할 단계를 하나씩 꺼내 CLI 를 부르는 일꾼. 서버가 스레드 하나로 돌립니다.

    settings() 는 {"allow": '실제 AI 실행 허용' 여부, "timeout": CLI 제한 시간(초)} 을 돌려주는 함수입니다."""

    def __init__(self, store, settings, workdir, log=None, run=None, on_call=None, heavy=None):
        self.heavy = heavy
        self.store = store
        self.settings = settings
        self.workdir = Path(workdir)
        self.log = log
        self.run = run or execute
        self.on_call = on_call                          # CLI 가 시작된 뒤 (계정 id) 로 불립니다 — 사용량 세기
        self.started = False
        self.busy = None                                # 지금 실행 중인 단계 (화면 표시용)
        self._wake = threading.Event()
        self._ready = {"at": 0.0, "agents": {}}
        self._last_error = ""

    def wake(self):
        """새 단계가 생겼을 수 있을 때(만들기 · 승인 · 수정 요청 · 스위치) 기다리지 않고 바로 보게 합니다."""
        self._wake.set()

    def agents(self):
        """에이전트별 준비 상태 — 경로와 계정 원문은 내보내지 않습니다."""
        now = time.monotonic()
        if not self._ready["agents"] or now - self._ready["at"] > READY_CACHE_SEC:
            found = {}
            for agent, account in ACCOUNT.items():
                info = ai_runner.resolve_agent(account, wait=False)
                found[agent] = {"ready": bool(info["ready"]), "reason": info["reason"]}
            self._ready = {"at": now, "agents": found}
        return self._ready["agents"]

    def view(self):
        return {"busy": dict(self.busy) if self.busy else None, "agents": self.agents()}

    def _say(self, message, detail="", ok=True, ms=None):
        if self.log:
            try:
                self.log(message, detail, ok, ms)
            except Exception:                            # noqa: BLE001 — 기록 실패로 실행을 멈추지 않습니다
                pass

    def tick(self):
        """할 일이 있으면 하나 처리하고 True. '실제 AI 실행' 이 꺼져 있으면 아무것도 부르지 않습니다."""
        cfg = self.settings() or {}
        if cfg.get("allow") is not True:
            return False
        self.store.ingest()                             # 파일 · MCP 로 먼저 온 답이 있으면 CLI 를 부르지 않습니다
        jobs = self.store.auto_jobs()
        if not jobs:
            return False
        job = jobs[0]
        self.busy = {"room": job["room"], "step": job["step"], "agent": job["agent"], "since": rooms.now_iso()}

        def canceled():
            return self.settings().get("allow") is not True or job not in self.store.auto_jobs()

        def report(message):
            self.busy["heavyWait"] = message

        try:
            with self.heavy.slot(canceled, report) if self.heavy else nullcontext():
                return self._execute_job(job, self.settings())
        except heavy_queue.Canceled:
            return False
        except heavy_queue.WaitExpired:
            if not canceled():
                self.store.auto_fail(job["room"], job["step"], job["rev"], "대기 시간 초과", timeout=True)
                self._say("작업방 자동 실행 · 대기 시간 초과", job["room"])
            return True
        finally:
            self.busy = None

    def _execute_job(self, job, cfg):
        request = self.store.auto_claim(job["room"], job["step"], job["rev"])
        if request is None:
            return False                                # 그 사이 바뀜 — 다음 차례에 다시 봅니다
        where = "%s %d단계 %s · %s" % (job["room"], job["step"], job["stepName"], job["agentName"])
        try:
            with ai_runner.cli_stall_limit(cfg.get("stall")):
                options = {"model": cfg["museModel"]} if job["agent"] == "muse" and cfg.get("museModel") else {}
                result = self.run(ACCOUNT[job["agent"]], build_prompt(request),
                                  ai_runner.normalize_cli_timeout(cfg.get("timeout")), self.workdir, on_call=self.on_call, **options)
        except Exception as e:                       # noqa: BLE001
            result = {"ok": False, "text": "", "reason": "실행 중 오류: %s" % type(e).__name__, "ms": 0}
        if result.get("label") and result["label"] != job["agentName"]:
            where += " → " + result["label"]
        if result.get("hits") or result.get("skipped"):
            where += " · " + ai_runner.subscription_note(result.get("hits"), result.get("skipped"))
        text = str(result.get("text") or "").strip()
        if result.get("ok") and text:
            outcome = self.store.auto_finish(job["room"], job["step"], job["rev"], text)
            note = {"accepted": "답 등록", "held": "일시 정지 중 — 답을 받아 둠",
                    "stale": "그 사이 단계가 바뀌어 답을 쓰지 않음"}.get(outcome, outcome)
            self._say("작업방 자동 실행 · " + where, note, outcome != "stale", result.get("ms"))
        else:
            reason = result.get("reason") or "빈 답을 받았습니다"
            self.store.auto_fail(job["room"], job["step"], job["rev"], reason)
            self._say("작업방 자동 실행 실패 · " + where, reason, False, result.get("ms"))
        return True

    def run_forever(self, stop_event, interval=3.0):
        self.started = True
        try:
            self.store.auto_reset()
        except Exception:                                # noqa: BLE001
            pass
        while not stop_event.is_set():
            did = False
            try:
                did = self.tick()
                self._last_error = ""
            except Exception as e:                       # noqa: BLE001 — 같은 오류가 이어지면 한 번만 알립니다
                msg = e.message if isinstance(e, rooms.RoomError) else type(e).__name__
                if msg != self._last_error:
                    self._say("작업방 자동 실행 오류", msg, False)
                self._last_error = msg
            if not did:
                self._wake.wait(interval)
                self._wake.clear()
