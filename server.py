#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""만물인테리어 24시 AI 운영 허브 — 로컬 백엔드 (server.py)

표준 라이브러리만으로 도는 HTTP + API 서버입니다. 외부 패키지를 설치하지 않아도
Python 3 하나로 바로 뜹니다.

    python3 server.py --port 8765          # macOS · Linux
    start_jin.bat                          # Windows (더블클릭)
    python server.py --port 8765 --open    # 뜨자마자 브라우저까지 열기

하는 일
  · 정적 파일(index.html · app.js · styles.css · data/...)을 그대로 서빙합니다.
  · GET  /api/health          서버 상태 · 모드 · 마지막 동기화 · 큐/로그 건수
  · POST /api/sync            collect_live_sources.py → build_live_state.py 를 실제로 돌려
                              data/live-state.local.json(이 PC 전용, Git 제외)을 새로 만듭니다. 원천(sources/)이 없거나
                              빌드가 실패하면 기존 파일을 지우지 않고 안전하게 폴백합니다.
  · GET  /api/routines        반복 예약 설정 요약 · 오늘 · 앞으로 7일 · 날짜별 예약 · 최근 결과
  · POST /api/routines/{id}/toggle · /run-now   반복 예약 켜기/끄기 · 지금 한 번 (이 PC 화면만)
  · GET  /api/runtime         브라우저에서 내린 지시 큐 · 승인 결정 · 설정
  · POST /api/runtime         위 상태를 data/runtime-state.json 에 영속 저장 (병합)
  · GET/POST /api/agent-settings  팀별 AI 계정 · CLI 제한 시간 조회/저장
  · POST /api/actions/command 대표님 작업 지시를 data/command-queue.json 에 기록
  · GET  /api/queue           큐 워커 상태 · 작업 목록 · 통계 (2~3초 폴링용)
  · POST /api/actions/command/{id}/cancel · /retry · /pause · /resume   대기 취소 · 다시 실행 · 루프 일시정지/재개
  · GET  /api/runs · /api/runs/{id}   AI 실행 기록 목록 · 상세 (v5.5)
  · POST /api/actions/decision 승인/보류/재시도 결정을 기록하고 필요하면 후속 작업을 큐에 넣습니다
  · GET  /api/scheduler       24시 자동 루프 설정 · 지금 단계 · 팀 사용률 · 다음 실행
  · POST /api/scheduler       켜기/끄기 · 동기화 주기 변경 · 지금 1회 사이클(run_now)
  · GET  /api/doctor          PC 환경 자가 진단(scripts/doctor.py) 결과
  · GET  /api/logs            최근 백엔드 실행 로그 (data/server-logs.json)
  · GET/POST /api/phone-view  휴대폰 보기(같은 와이파이의 휴대폰에서 화면 보기) 상태 · 켜기/끄기 — 이 PC 화면에서만
  · GET/POST /api/watchdog    멈춘 작업방 · 연결 오류 자동 감시 상태 · 설정 · 지금 한 번 점검 (계획 2차)
  · GET/POST /api/briefing    아침 · 저녁 자동 브리핑 — 최근 브리핑 · 지금 만들기 · 설정 (계획 3차)
  · GET/POST /api/fast-mode   ⚡ 고속 모드 — 켜면 24시 자동 루프를 1·3·5분 같은 짧은 간격으로 반복

휴대폰 보기 — 같은 와이파이의 휴대폰에서 Jin 화면을 봅니다 (보기 전용)
  · 이 PC 의 Jin 화면 설정에서 스위치를 켜면 '포트 + 1'(기본 8766)에 보기 전용 문이 하나 더 열립니다.
    휴대폰 주소창에 화면이 알려 주는 주소(http://192.168.x.x:8766/)를 넣으면 같은 화면이 열립니다.
  · 다른 기기에서는 보기만 됩니다. 지시 · 승인 · 설정 · 작업방 쓰기처럼 바꾸는 요청(POST)은
    어느 문으로 들어와도 이 PC 의 Jin 화면이 아니면 403 local_only 로 거절합니다.
  · 텔레그램 설정 · 계정 사용량은 지금처럼 다른 기기에서 보이지 않습니다.

v5.6 — T3 라운드 검증 루프 · 중단 조건 · 일시정지
  · coding 실행은 기본으로 T3 라운드 루프(만들기 → 검토하기 → 판정)를 돕니다.
    요청마다 loop={enabled, maxRounds(1~5)} 를 주면 그대로 쓰고, 없으면 켜짐 · 3라운드입니다.
    중단 조건 4종은 data/runtime-state.json 의 loop_rules 에 저장되고 화면에서 바꿉니다.
    (require_tests_pass · require_zero_issues · stop_on_no_progress · ask_before_commit_pr)
  · POST /api/actions/command/{id}/pause · /resume 실행 중인 루프를 단계 사이에서 멈추고 다시 폅니다.
  · 라운드 · 고칠 점 · 테스트 통과 수 · 판정은 data/ai-runs/{run_id}.json 의 loop 블록에 남습니다.

v5.5 — 실제 AI 코딩 · 점검 실행 엔진
  · scripts/ai_runner.py 가 지시 유형(auto · coding · sync · doctor)과
    대상 저장소(Jin · manmool · hyeonjang)를 받아 실제로 실행합니다.
    coding 은 claude/codex CLI(live-cli, 60초) 또는 git·py_compile·unittest 점검(local-check)입니다.
  · 홍보 초안 · 현장 · 정산처럼 만물 현장 앱과 카톡봇이 하는 일은 Jin 이 하지 않습니다.
    Jin 은 AI 팀 운영(작업 큐 · 승인 · 실행 기록 · 사용량 · PR · PC 상태)만 맡습니다.
  · 모든 실행 상세는 data/ai-runs/{run_id}.json 에 남기고 화면은 API 로만 읽습니다.

v5.4 — 24시 자율 실행 엔진
  · CommandWorker  background thread: command-queue.json 의 queued 항목을 오래된 것부터
    running → done / failed 로 옮기며 started_at · finished_at · duration_ms ·
    result_summary · executor 를 남깁니다. 지시 내용을 읽어 동기화 · PC 진단 ·
    Claude/Codex CLI 점검 · 내장 dry-run 중 알맞은 실행기로 보냅니다.
  · AI 팀 70% 자동 교대: 팀별 일일 사용률(runtime-state.json teams 카운터 + LIVE 팀 사용률)이
    설정 상한(기본 70%)에 닿으면 클로드 → 코덱스1 → 코덱스2 → 코덱스3 → 피클 · 레몬 순서로 넘기고
    실행 로그에 교대 사유를 남깁니다.
  · LoopScheduler background thread: scheduler.enabled 이면 sync_interval_min(기본 30분)마다
    동기화 + 지금 루프 단계 점검을 돌리고 nextAt · cycles · lastCycle 을 기록합니다.

계속 지키는 선
  · 외부로 메시지 · 게시 · 결제를 보내지 않습니다. 워커는 이 PC 안에서 읽고 만드는 일만 합니다.
  · CLI 가 없는 PC 에서도 죽지 않고 local-check / dry-run 으로 구분해 기록합니다.

원칙
  · sources/ 에는 동·호수·고객 이름이 들어갈 수 있어 **절대 서빙하지 않습니다.**
    (윈도우에서 이름의 대소문자 · 끝의 점 · 짧은 이름(SOURCE~1)으로 바꿔 불러도 막습니다 — static_blocked)
  · 런타임 파일(runtime-state.json · command-queue.json · server-logs.json)은 Git에 올리지 않습니다.
    (.gitignore 참고 — 서버가 없으면 화면은 지금처럼 localStorage 로 계속 동작합니다.)
  · 서버는 기본으로 127.0.0.1 에만 열립니다. 휴대폰에서 보려면 화면 설정의 '휴대폰에서 Jin 화면 보기' 를 켜세요
    (서버 전체를 와이파이에 여는 --host 0.0.0.0 도 그대로 되지만, 그때도 다른 기기는 보기만 됩니다).
"""

import argparse
import ipaddress
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit, parse_qs

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
SCRIPTS = ROOT / "scripts"
SOURCES = ROOT / "sources"
sys.path.insert(0, str(SCRIPTS))
import company_config

COMPANY_FILE = company_config.installed_file(ROOT)
if COMPANY_FILE is not None:
    os.environ["JIN_ROUTINES_OFF"] = "1"
    os.environ["JIN_BRIEFING_OFF"] = "1"
    os.environ["JIN_COMPANY_CONFIG"] = str(COMPANY_FILE)

LIVE_REPO = DATA / "live-state.json"           # 저장소에 커밋된 파일 (공개)
LIVE_LOCAL = DATA / "live-state.local.json"    # 이 PC 의 동기화 결과 (Git 제외 · 카톡봇 상태 포함)
LIVE_FILE = LIVE_LOCAL                         # 동기화가 쓰는 곳
LIVE_NEXT = DATA / ".live-state.next.json"


def live_file():
    """화면에 내보낼 LIVE 파일 — 이 PC 에서 동기화한 파일이 있으면 그것, 없으면 저장소 파일.

    동기화 결과를 커밋된 data/live-state.json 에 덮어쓰지 않아서, git pull 이 막히지 않고
    카톡봇 상태 같은 이 PC 만의 값이 공개 저장소로 올라가지 않습니다."""
    return LIVE_LOCAL if LIVE_LOCAL.is_file() else LIVE_REPO
RUNTIME_FILE = DATA / "runtime-state.json"
FAST_MODE_FILE = DATA / "fast-mode.json"       # ⚡ 고속 모드 설정 (이 PC 전용 · Git 제외)
QUEUE_FILE = DATA / "command-queue.json"
LOGS_FILE = DATA / "server-logs.json"
AI_RUNS_DIR = DATA / "ai-runs"
DOCTOR_SCRIPT = SCRIPTS / "doctor.py"


def say(text=""):
    """콘솔에 한 줄 씁니다 — 콘솔이 못 찍는 글자가 있어도 멈추지 않습니다.

    한글 윈도우에서 출력을 파일이나 다른 프로그램으로 돌리면 콘솔 글자표가 cp949 라서
    긴 줄표(—) 같은 글자에서 UnicodeEncodeError 가 납니다. 그 한 줄 때문에 로그 기록이나
    24시 루프 사이클이 중간에 끊기지 않게, 못 찍는 글자만 '?' 로 바꿔 찍습니다.
    pythonw 처럼 콘솔이 없으면(sys.stdout 이 None) 아무것도 하지 않습니다."""
    out = sys.stdout
    if out is None:
        return
    line = str(text) + "\n"
    try:
        try:
            out.write(line)
        except UnicodeEncodeError:
            enc = getattr(out, "encoding", None) or "ascii"
            out.write(line.encode(enc, "replace").decode(enc, "replace"))
        out.flush()
    except (OSError, ValueError):
        pass                                    # 닫힌 콘솔 — 실행 로그 파일에는 이미 남았습니다


def is_loopback_peer(addr):
    """요청을 보낸 곳이 이 PC 자신인가 — 127.0.0.0/8 · ::1 · ::ffff:127.0.0.1 만 True."""
    try:
        ip = ipaddress.ip_address(str(addr).split("%")[0])
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback

# v5.5 실행 엔진 — scripts/ai_runner.py (표준 라이브러리만)
import http_rooms
import doc_convert
import keepawake
import heavy_queue
import muse_review
from build_live_state import TEAMS
import keeper
import routines
import fast_mode
import manmul_board
import manmul_paths
from account_usage import LiveCodexUsage, account_usage, read_live_limits, LiveError
from error_log import SWALLOWED_ERRORS, SWALLOWED_LOCK, _ERR_PATH_RE, record_swallowed_error, swallowed_errors_summary
from server_helpers import MAX_BODY, ResponseMixin
import atlas_map

# 코덱스 계정 실시간 한도(codex app-server) — 5분마다 한 번, 화면 [새로 확인] 은 바로. JIN_USAGE_LIVE=0 이면 끔
def guarded_limits(home, now):
    try:
        with HEAVY.slot():
            return read_live_limits(home, now)
    except (heavy_queue.WaitExpired, heavy_queue.Canceled):
        raise LiveError("대기 시간 초과 또는 취소") from None


USAGE_LIVE = None if os.environ.get("JIN_USAGE_LIVE") == "0" else LiveCodexUsage(reader=guarded_limits)
try:
    import claude_key_form
    import ai_runner                                        # noqa: E402
    AI_ENGINE = True
except Exception as _ai_err:                                # noqa: BLE001
    record_swallowed_error("import.ai_runner", _ai_err)
    ai_runner = None
    AI_ENGINE = False
    say("[ai_runner] 불러오지 못했습니다: %s" % _ai_err)

try:
    import state_backup as jin_backup                        # noqa: E402 — 런타임 상태 자동 백업 · 복구(계획 12차)
except Exception as _backup_err:                            # noqa: BLE001
    record_swallowed_error("import.state_backup", _backup_err)
    jin_backup = None
    say("[state_backup] 불러오지 못했습니다: %s" % _backup_err)

try:
    import rooms                                            # noqa: E402 — 작업방(Agents Room) · 칸반
    ROOMS = rooms.RoomStore(DATA)
    ROOMS.log_fn = lambda message: add_log("rooms", message, ok=False)   # 카톡 알림 실패도 실행 로그 한 줄
    import rooms_telegram                                   # noqa: E402 — 작업방 ↔ 텔레그램(여러 휴대폰)
    TELEGRAM = rooms_telegram.TelegramRelay(ROOMS, DATA)
except Exception as _rooms_err:                             # noqa: BLE001
    record_swallowed_error("import.rooms", _rooms_err)
    rooms = None
    ROOMS = None
    rooms_telegram = None
    TELEGRAM = None
    say("[rooms] 불러오지 못했습니다: %s" % _rooms_err)

try:
    import rooms_runner                                     # noqa: E402 — 작업방 자동 실행(클로드 · 코덱스 CLI)
except Exception as _runner_err:                            # noqa: BLE001
    record_swallowed_error("import.rooms_runner", _runner_err)
    rooms_runner = None
    say("[rooms_runner] 불러오지 못했습니다: %s" % _runner_err)

try:
    import droidpod_link                                    # noqa: E402 — 휴대폰 공기계(DroidPod) 알림 · 답장
    DROIDPOD = droidpod_link.DroidPodLink(DATA, ROOMS)
except Exception as _droidpod_err:                          # noqa: BLE001
    record_swallowed_error("import.droidpod_link", _droidpod_err)
    droidpod_link = None
    DROIDPOD = None
    say("[droidpod] 불러오지 못했습니다: %s" % _droidpod_err)

try:
    import rooms_drive                                    # noqa: E402 — 작업방 요청 · 답을 구글 드라이브 폴더로(피클1 몫)
    PICKLE_DRIVE = rooms_drive.PickleDrive(DATA, ROOMS) if ROOMS is not None else None
except Exception as _drive_err:                            # noqa: BLE001
    record_swallowed_error("import.rooms_drive", _drive_err)
    rooms_drive = None
    PICKLE_DRIVE = None
    say("[rooms_drive] 불러오지 못했습니다: %s" % _drive_err)

try:
    import watchdog as jin_watchdog                         # noqa: E402 — 멈춘 작업방 · 연결 오류 자동 감시
    WATCHDOG = jin_watchdog.Watchdog(DATA, ROOMS, PICKLE_DRIVE, DROIDPOD, TELEGRAM)
    WATCHDOG.errlog = lambda message: add_log("watchdog", "자동 감시 오류", message, ok=False)
except Exception as _watchdog_err:                          # noqa: BLE001
    record_swallowed_error("import.watchdog", _watchdog_err)
    jin_watchdog = None
    WATCHDOG = None
    say("[watchdog] 불러오지 못했습니다: %s" % _watchdog_err)

try:
    import daily_briefing as jin_briefing                   # noqa: E402 — 아침 · 저녁 자동 브리핑(계획 3차)
    BRIEFING = jin_briefing.Briefing(DATA, live=lambda: read_json(live_file(), {}) or {},
                                     rooms=ROOMS, watchdog_obj=WATCHDOG, drive=PICKLE_DRIVE,
                                     schedule=lambda: briefing_times(), sync=lambda sec: briefing_sync(sec),
                                     log=lambda message: add_log("briefing", message))
    BRIEFING.errlog = lambda message: add_log("briefing", "아침·저녁 브리핑 오류", message, ok=False)
except Exception as _briefing_err:                          # noqa: BLE001
    record_swallowed_error("import.daily_briefing", _briefing_err)
    jin_briefing = None
    BRIEFING = None
    say("[briefing] 불러오지 못했습니다: %s" % _briefing_err)

ROOMS_INBOX_POLL = 6.0              # 작업방 수신함의 답 파일을 확인하는 주기(초) — 화면이 읽는 주기와 같습니다
ROOMS_RUN_POLL = 3.0                # 자동 실행할 단계가 생겼는지 보는 주기(초)
ROOMS_WORK = DATA / "rooms-work"    # 자동 실행이 CLI 를 부르는 빈 작업 폴더 (저장소 파일을 건드리지 않게)

SERVER_NAME = "jin-local-backend"
SERVER_VERSION = "1.6"
MODE = "local-backend"
LOG_KEEP = 200
RUNTIME_KEEP = 200

# sources/ 안에서 '원천이 있다'고 볼 파일들 (build_live_state.py 가 읽는 것)
SOURCE_MARKERS = [
    "github.json",
]

# 서빙을 막는 경로 — 개인정보가 들어갈 수 있는 원천과 숨김 파일
DENY_TOP = {"sources"}
DENY_DIRS = {("data", "muse-reviews"), ("data", "atlas"), ("data", "convert-cache"), ("data", "room-attachments"),
             ("data", "ai-runs"), ("data", "generated"), ("data", "rooms-inbox"),
             ("data", "rooms-work"), ("data", "backups"), ("data", "install-logs"), ("data", "routine-prompts")}
DENY_NAMES = {"attach.local.json", "attach.local.json.tmp", "worker.lock", ".live-deny.txt", "server-logs.json", "runtime-state.json", "command-queue.json", "t3.json",
              "keepawake.local.json",
              "keeper-hold.local.json", "keeper-state.local.json", "keeper.log", "keeper.lock",
              "paths.local.json", "paths.local.json.tmp", "repo-paths.json", "rooms.json", "rooms.json.tmp", "telegram.json",                                  # 이 PC 의 절대 경로가 들어 있음
              "droidpod.json", "droidpod-inbox.json",                   # 휴대폰 공기계 토큰 · 받은 알림(손님 글)
              "pickle-drive.json",                                     # 드라이브 폴더 경로(이 PC 의 절대 경로)
              "watchdog.json", "watchdog-state.json",                     # 감시 설정 · 마지막 점검 기록
              "briefing.json", "briefing-state.json", "routines.local.json", "routine-state.local.json",
              "fast-mode.json", "fast-mode.json.tmp"}                   # 브리핑 설정 · 보낸 기록 · 미리보기 · 고속 모드 설정(임시 파일 포함)


def static_blocked(parts):
    """정적 파일로 내보내지 않는 경로인지 — 막히면 (상태 코드, 오류 코드, 메시지), 괜찮으면 None.

    윈도우(와 맥)는 이름의 대소문자를 가리지 않고, 끝에 붙은 점 · 공백도 떼고 엽니다
    ('Sources/' · 'telegram.json.' 도 막아 둔 파일이 열립니다). 그래서 이름은 소문자로,
    끝의 점 · 공백은 떼고 견줍니다. 짧은 이름(TELEGR~1.JSO)은 _static 이 실제 경로로 한 번 더 봅니다."""
    names = [p.lower() for p in parts]
    bare = [n.rstrip(". ") for n in names]
    if bare and bare[0] in DENY_TOP:
        return 403, "forbidden", "원천 자료(sources/)는 서버가 내보내지 않습니다"
    if len(bare) >= 2 and (bare[0], bare[1]) in DENY_DIRS:
        if bare[1] == "atlas":
            return 404, "not_found", "없는 파일입니다"
        if (bare[0], bare[1]) == ("data", "install-logs"):
            return 403, "forbidden", "설치 시험 기록은 정적 파일로 내보내지 않습니다"
        if bare[1] == "routine-prompts":
            return 403, "forbidden", "반복 예약 프롬프트는 정적 파일로 내보내지 않습니다"
        if bare[1] == "backups":
            return 403, "forbidden", "상태 백업은 정적 파일로 내보내지 않습니다"
        return 403, "forbidden", "실행 상세는 API(/api/runs)로만 읽습니다"
    if bare and re.fullmatch(r"hub-\d+\.lock", bare[-1]):
        return 404, "not_found", "없는 파일입니다"
    if any(n.startswith(".") for n in names) or (bare and bare[-1] in DENY_NAMES):
        return 404, "not_found", "없는 파일입니다"
    return None


# 반복 예약도 설정을 읽으므로 두 잠금이 모두 필요하면 ROUTINES.lock을 먼저 잡습니다.
STATE_LOCK = threading.RLock()          # 파일 읽기/쓰기 직렬화
SYNC_LOCK = threading.Lock()            # 동기화는 한 번에 하나
SYNC_STATE = {"running": False, "last": None, "startedAt": ""}
STARTED_AT = datetime.now(KST)

# ── 24시 엔진 설정 ──────────────────────────────────────────────────────────
TEAM_IDS = [t[0] for t in TEAMS]
TEAM_CHAIN = [tid for tid in TEAM_IDS if tid != "meta"]  # 유료 뮤즈는 작업방 전용
TEAM_WHO = {t[0]: t[3] for t in TEAMS}
TEAM_NAME = {t[0]: t[1] for t in TEAMS}
STEP_TITLES = {1: "밤사이 수집", 2: "아침 점검", 3: "낮 작업 실행", 4: "저녁 검수·승인", 5: "마감 점검"}
TEAM_CALL_WEIGHT = 5            # 작업 1건 = 일일 한도의 5%p 로 세는 추정치
DEFAULT_THRESHOLD = 70
WORKER_POLL = 0.9               # 큐 워커가 새 지시를 찾는 간격(초)
SCHED_POLL = 2.0                # 스케줄러가 nextAt 을 보는 간격(초)
BOUND_PORT = 8765
BOUND_HOST = "127.0.0.1"            # main() 이 --host 값으로 바꿉니다
PHONE_PORT_TRIES = 10               # 휴대폰 보기 문은 포트 + 1 부터 비어 있는 번호를 찾습니다
PHONE_LOCK = threading.Lock()
PHONE_DOOR = {"httpd": None, "port": 0, "error": "", "ips": [], "ipsAt": 0.0}
QUIET = False                       # --quiet 면 요청 한 줄 로그를 남기지 않습니다
STOP = threading.Event()        # 서버 종료 신호
WAKE = threading.Event()        # 새 지시 · 재실행으로 워커를 깨우는 신호
CYCLE_LOCK = threading.Lock()   # 24시 사이클은 한 번에 하나
SCHED_STATE = {"running": False, "last": None}
QUIET_CYCLE = threading.local()         # 고속 모드의 사이 사이클 — 성공 기록을 남기지 않습니다
FULL_CYCLE = {"at": None}               # 기록 · 백업까지 한 마지막 사이클(monotonic)
DOCTOR_CACHE = {"at": 0.0, "doc": None}

# v5.6 — 실행 중인 루프 일시정지 (작업 id → threading.Event, set 이면 멈춤)
PAUSE_LOCK = threading.Lock()
PAUSE_EVENTS = {}
PAUSE_POLL = 0.2                # 일시정지 중 확인 간격(초)


# ── 공통 ────────────────────────────────────────────────────────────────────
def now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


def hhmm():
    return datetime.now(KST).strftime("%H:%M")


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception as e:                              # noqa: BLE001
        record_swallowed_error("read_json", e)
        return default


def write_json(path, obj):
    """임시 파일에 쓴 뒤 바꿔치기 — 쓰다 죽어도 원본이 깨지지 않습니다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


# ── 작업방 ↔ LIVE PR 검사 상태 ────────────────────────────────────────────
# 작업방 답 · 요청 글에서 찾은 PR(scripts/rooms.py 의 linkedPrs)에 LIVE 파일의 검사 상태를 붙입니다.
# LIVE 파일이 바뀔 때만 다시 읽고, 못 찾은 PR 은 번호 · 링크만 그대로 둡니다(지어내지 않음).
_PR_CI_CACHE = {"key": None, "index": {}}


def _repo_key(repo):
    """저장소 이름 비교용 — '01023978629/Jin' 과 'Jin' 을 같은 'jin' 으로 봅니다."""
    return str(repo or "").rstrip("/").split("/")[-1].lower()


def _checks_badge(checks):
    """LIVE 의 검사 목록 → 배지 값 (통과 · 실패 · 도는 중 · 정보 없음)."""
    total = ok = bad = 0
    for c in checks or []:
        if not isinstance(c, dict):
            continue
        total += 1
        if c.get("ok") is True:
            ok += 1
        elif c.get("ok") is False:
            bad += 1
    if not total:
        return {"ci": "none", "ciLabel": "검사 정보 없음", "checks": 0, "ok": 0}
    if bad:
        return {"ci": "fail", "ciLabel": "검사 실패 %d건" % bad, "checks": total, "ok": ok}
    if ok == total:
        return {"ci": "pass", "ciLabel": "검사 %d/%d 통과" % (ok, total), "checks": total, "ok": ok}
    return {"ci": "run", "ciLabel": "검사 도는 중 %d/%d" % (ok, total), "checks": total, "ok": ok}


def live_pr_ci():
    """LIVE 파일의 PR — ('저장소 짧은 이름', '번호') 로 찾는 표."""
    path = live_file()
    try:
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return {}
    if _PR_CI_CACHE["key"] == key:
        return _PR_CI_CACHE["index"]
    doc = read_json(path, {}) or {}
    index = {}
    for o in doc.get("outputs") or []:
        if not isinstance(o, dict) or o.get("type") != "pr":
            continue
        num = str(o.get("prNumber") or "")
        if not num:
            continue
        item = _checks_badge((o.get("pr") or {}).get("checks"))
        item.update({"state": "merged" if o.get("status") == "done" else "open",
                     "draft": o.get("draft") is True, "url": o.get("url") or ""})
        index[(_repo_key(o.get("repo")), num)] = item
    _PR_CI_CACHE["key"], _PR_CI_CACHE["index"] = key, index
    return index


def parse_room_pr(body):
    import re
    from collect_live_sources import JIN_REPO

    if "pr" not in body:
        return body.get("repo"), body.get("number")
    raw = body["pr"]
    if isinstance(raw, str):
        slug = r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+"
        # 뒤에 /files · ?w=1 · #issuecomment-... 같은 경로·질의·해시가 붙어도 같은 PR 주소로 봅니다
        match = re.match(rf"https?://(?:www\.)?github\.com/({slug})/pull/([0-9]+)(?:[/?#].*)?$", raw.strip(), re.I)
        if not match:
            match = re.fullmatch(rf"(?:({slug})(?:#|\s+)|#?)([0-9]+)", raw.strip())
        if match and len(match[2]) <= 18 and int(match[2]) > 0:
            return match[1] or JIN_REPO, int(match[2])
    raise rooms.RoomError("bad_pr", "PR 번호나 GitHub PR 주소를 확인해 주세요")


def with_pr_ci(view):
    """작업방 보기의 linkedPrs 에 LIVE 검사 상태를 붙입니다 — 매칭되는 PR 이 없으면 번호 · 링크만 남습니다."""
    prs = view.get("linkedPrs") if isinstance(view, dict) else None
    if not prs:
        return view
    index = live_pr_ci()
    for p in prs:
        if not isinstance(p, dict):
            continue
        hit = index.get((_repo_key(p.get("repo")), str(p.get("number") or "")))
        if hit:
            p.update(hit)
            if not p.get("url") and hit.get("url"):
                p["url"] = hit["url"]
    return view


def watch_summary(watch):
    """watch_prs 결과를 lastSync 에 남길 작은 요약으로 — 변화 건수와 바뀐 작업방 id."""
    watch = watch if isinstance(watch, dict) else {}
    events = watch.get("events") if isinstance(watch.get("events"), list) else []
    room_ids = []
    for event in events:
        room_id = event.get("roomId") if isinstance(event, dict) else None
        if isinstance(room_id, str) and room_id and room_id not in room_ids:
            room_ids.append(room_id)
    try:
        count = int(watch.get("count") or 0)
    except (TypeError, ValueError):
        count = 0
    return {"count": count, "roomId": room_ids[0] if room_ids else "", "roomIds": room_ids}


RUNTIME_SIG = {"sig": None}       # 같은 상태를 반복 저장할 때 로그가 쌓이지 않도록


def add_log(kind, message, detail="", ok=True, ms=None):
    """실행 로그 한 줄. 화면의 '실행 로그' 패널이 이 파일을 읽습니다."""
    detail = " ".join(str(detail or "").split())[:180]
    entry = {"at": now_iso(), "kind": kind, "message": message, "detail": detail, "ok": bool(ok)}
    if ms is not None:
        entry["ms"] = int(ms)
    if ok and getattr(QUIET_CYCLE, "on", False):
        return entry                        # 고속 모드의 잦은 성공 기록이 다른 기록 200줄을 밀어내지 않게
    with STATE_LOCK:
        doc = read_json(LOGS_FILE, {"schema": "jin-server-logs/1", "logs": []})
        logs = doc.get("logs") if isinstance(doc.get("logs"), list) else []
        logs.insert(0, entry)
        doc = {"schema": "jin-server-logs/1", "updatedAt": now_iso(), "logs": logs[:LOG_KEEP]}
        write_json(LOGS_FILE, doc)
    tail = (" · " + detail) if detail else ""
    say("[%s] %-8s %s%s" % (entry["at"][11:], kind, message, tail))
    return entry


def scheduler_default():
    return {
        "enabled": True,                     # 24시 자동 루프 기본 ON (읽기·생성만 하는 일이라 안전)
        "sync_interval_min": 30,
        "auto_stage_check": True,
        "lastCycleAt": "",
        "nextAt": "",
        "cycles": 0,
        "lastCycle": {},
        "note": "24시 자동 루프 — 주기마다 원천 동기화 + 지금 루프 단계 점검. 화면에서 언제든 끕니다.",
    }


def normalize_scheduler(v):
    base = scheduler_default()
    if isinstance(v, dict):
        base.update({k: v[k] for k in base if k in v})
    try:
        base["sync_interval_min"] = max(5, min(720, int(base["sync_interval_min"])))
    except (TypeError, ValueError):
        base["sync_interval_min"] = 30
    base["enabled"] = bool(base["enabled"])
    base["auto_stage_check"] = bool(base["auto_stage_check"])
    try:
        base["cycles"] = max(0, int(base.get("cycles") or 0))
    except (TypeError, ValueError):
        base["cycles"] = 0
    if not isinstance(base.get("lastCycle"), dict):
        base["lastCycle"] = {}
    if not base["enabled"]:
        base["nextAt"] = ""
    return base


def valid_muse_model(model):
    return isinstance(model, str) and (not model or bool(re.fullmatch(r"[a-zA-Z0-9][\w.:/-]{0,127}", model, re.ASCII)))


def runtime_default():
    return {
        "schema": "jin-runtime/1",
        "savedAt": "",
        "orders": [],
        "decisions": [],
        "settings": {**heavy_queue.DEFAULTS, "allowLiveCli": False, "cliTimeoutSec": 600, "cliStallMin": 20, "agentAccounts": {}, "phoneView": False},
        "ui": {},
        "scheduler": scheduler_default(),
        "teams": {},
        "loop_rules": loop_rules_default(),
        "note": "브라우저에서 내린 작업 지시·승인·설정을 서버에 두는 파일입니다. Git에 올리지 않습니다.",
    }


def loop_rules_default():
    """중단 조건 4종 기본값 — ai_runner 와 같은 값을 씁니다 (엔진이 없을 때 대비)."""
    if ai_runner is not None:
        return ai_runner.normalize_loop_rules(None)
    return {"require_tests_pass": True, "require_zero_issues": True,
            "stop_on_no_progress": True, "ask_before_commit_pr": True, "maxRounds": 3}


def normalize_loop_rules(value):
    if ai_runner is not None:
        return ai_runner.normalize_loop_rules(value)
    base = loop_rules_default()
    src = value if isinstance(value, dict) else {}
    for k in ("require_tests_pass", "require_zero_issues", "stop_on_no_progress", "ask_before_commit_pr"):
        if k in src:
            base[k] = bool(src[k])
    try:
        base["maxRounds"] = max(1, min(5, int(src.get("maxRounds", base["maxRounds"]))))
    except (TypeError, ValueError):
        pass
    return base


def load_runtime():
    with STATE_LOCK:
        doc = read_json(RUNTIME_FILE, None)
        if not isinstance(doc, dict):
            doc = runtime_default()
        base = runtime_default()
        base.update({k: v for k, v in doc.items() if k in base and k != "settings"})
        if not isinstance(base["orders"], list):
            base["orders"] = []
        if not isinstance(base["decisions"], list):
            base["decisions"] = []
        settings = base["settings"]
        if isinstance(doc.get("settings"), dict):
            settings.update(doc["settings"])
        # 예전 화면(현장 체크리스트 · 금지 문구 · 연락처 · 새 사진 자동 초안) 설정은 더 쓰지 않습니다
        for old in ("phrases", "contact", "newPhotoAuto", "rules"):
            settings.pop(old, None)
        if not valid_muse_model(settings.get("museModel", "")):
            settings.pop("museModel", None)
        settings.update(heavy_queue.normalize(settings))
        settings["phoneView"] = settings.get("phoneView") is True
        if ai_runner is not None:
            settings["cliStallMin"] = ai_runner.normalize_cli_stall(settings.get("cliStallMin"))
            settings["cliTimeoutSec"] = ai_runner.normalize_cli_timeout(settings["cliTimeoutSec"])
            settings["agentAccounts"] = ai_runner.normalize_agent_accounts(settings["agentAccounts"])
        if not isinstance(base["ui"], dict):
            base["ui"] = {}
        if not isinstance(base["teams"], dict):
            base["teams"] = {}
        base["scheduler"] = normalize_scheduler(base.get("scheduler"))
        base["loop_rules"] = normalize_loop_rules(base.get("loop_rules"))
        return base


HEAVY = heavy_queue.HeavyQueue(lambda: heavy_queue.normalize(load_runtime()["settings"]), STOP.is_set)


def queue_doc():
    with STATE_LOCK:
        doc = read_json(QUEUE_FILE, None)
        if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
            doc = {"schema": "jin-command-queue/1", "updatedAt": "", "items": []}
        return doc


def command_statuses(items):
    return {item["id"]: item["status"] for item in items
            if isinstance(item, dict) and isinstance(item.get("id"), str) and item.get("status")}


def sync_order_statuses(orders, statuses):
    """큐에 연결된 지시만 서버 코드로 맞춥니다. 브라우저에만 있던 지시는 그대로 둡니다."""
    changed = False
    for order in orders:
        if not isinstance(order, dict) or not isinstance(order.get("id"), str):
            continue
        status = statuses.get(order["id"])
        if status and status != order.get("status"):
            order["status"] = status
            changed = True
    return changed


def sync_saved_orders(items, rt=None):
    """STATE_LOCK 안에서 저장합니다. 접수·수정 외에는 상태가 달라진 경우에만 씁니다."""
    edited = rt is not None
    if not edited:
        rt = read_json(RUNTIME_FILE, None)
    if not isinstance(rt, dict) or not isinstance(rt.get("orders"), list):
        return
    changed = sync_order_statuses(rt["orders"], command_statuses(items))
    if changed or edited:
        try:
            write_json(RUNTIME_FILE, rt)
        except OSError as exc:
            # 큐는 이미 저장됐습니다. 보조 기록 문제로 워커를 멈추거나 작업을 다시 실행하지 않습니다.
            record_swallowed_error("queue.runtime", exc)


def save_queue_statuses(doc, rt=None):
    write_json(QUEUE_FILE, doc)
    sync_saved_orders(doc["items"], rt)


def live_stamp():
    """LIVE 파일의 도장(바뀐 시각 · 크기) — 파일을 읽지 않고 stat 만 봅니다.
    화면이 2.5초마다 받아 보고, 도장이 바뀌면 새 데이터를 다시 읽습니다. 파일이 없으면 빈 글."""
    try:
        st = live_file().stat()
    except OSError:
        return ""
    return "%d-%d" % (st.st_mtime_ns, st.st_size)


def live_meta():
    """지금 화면이 읽는 LIVE 파일의 live 블록과 파일 시각."""
    path = live_file()
    doc = read_json(path, None)
    if not isinstance(doc, dict):
        return {"generatedAt": "", "generatedLabel": "", "exists": False}
    live = doc.get("live") or {}
    try:
        mtime = datetime.fromtimestamp(path.stat().st_mtime, KST).isoformat(timespec="seconds")
    except OSError:
        mtime = ""
    return {
        "generatedAt": live.get("generatedAt", ""),
        "generatedLabel": live.get("generatedLabel", ""),
        "fileAt": mtime,
        "exists": True,
        "counts": {
            "outputs": len(doc.get("outputs") or []),
            "approvals": len(doc.get("approvals") or []),
            "loops": len(doc.get("loops") or {}),
            "teams": len(team_roster(doc)),
        },
    }


def sources_summary():
    found = []
    for rel in SOURCE_MARKERS:
        p = SOURCES / rel
        if p.exists():
            found.append({"path": rel, "bytes": p.stat().st_size,
                          "at": datetime.fromtimestamp(p.stat().st_mtime, KST).isoformat(timespec="minutes")})
    return found


# 윈도우: 하위 파이썬이 한글을 UTF-8 로 내보내게 하고, 작업 스케줄러로 돌 때 콘솔 창이 깜빡이지 않게 합니다.
NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}


def child_env():
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def run_cmd(args, timeout=240):
    t0 = time.time()
    try:
        p = subprocess.run(args, cwd=str(ROOT), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace",
                           env=child_env(), **NO_WINDOW)
    except FileNotFoundError as e:
        return False, "", "실행 파일을 찾지 못했습니다: %s" % e, round((time.time() - t0) * 1000)
    except subprocess.TimeoutExpired:
        return False, "", "%d초 안에 끝나지 않았습니다" % timeout, round((time.time() - t0) * 1000)
    except Exception as e:                              # noqa: BLE001
        record_swallowed_error("run_cmd", e)
        return False, "", str(e), round((time.time() - t0) * 1000)
    out = (p.stdout or "").strip()
    err = (p.stderr or "").strip()
    return p.returncode == 0, out, err, round((time.time() - t0) * 1000)


def tail(text, n=600):
    text = (text or "").strip()
    return text[-n:] if len(text) > n else text


# ── 24시 엔진 : 팀 · 한도 · 지시 해석 ────────────────────────────────────
def team_roster(live=None):
    """LIVE 데이터의 팀 이름을 쓰되, 체인 순서(클로드 → 코덱스1 → 코덱스2 → 코덱스3 → 피클 · 레몬)는 지킵니다."""
    if live is None:
        live = read_json(live_file(), {}) or {}
    by_id = {}
    for t in (live.get("teams") or []):
        if isinstance(t, dict) and t.get("id"):
            by_id[t["id"]] = t
    out = []
    for tid in TEAM_IDS:
        t = by_id.get(tid) or {}
        who = t.get("who") or TEAM_WHO[tid]
        if tid == "publish" and who == "피클":
            who = TEAM_WHO[tid]
        out.append({"id": tid, "who": who, "name": t.get("name") or TEAM_NAME[tid]})
    for tid, t in by_id.items():
        if tid not in TEAM_IDS:
            out.append({"id": tid, "who": t.get("who") or tid, "name": t.get("name") or ""})
    return out


def agent_settings_view(settings):
    """팀별 실제 배정과 계정 준비 상태를 경로 없이 내보냅니다."""
    if ai_runner is None:
        return {**heavy_queue.normalize(settings), "cliTimeoutSec": 600, "cliStallMin": 20, "agentAccounts": {t["id"]: "none" for t in team_roster()},
                "accounts": []}
    assignments = {t["id"]: ai_runner.account_for(t["id"], t["who"], settings["agentAccounts"])
                   for t in team_roster()}
    # 뮤즈는 캐시한 로그인 상태만 공개합니다.
    accounts = []
    for account in ai_runner.AGENT_ACCOUNTS:
        agent = ai_runner.resolve_agent(account, wait=False)
        accounts.append({"id": account, "label": agent["label"], "cli": agent["cli"],
                         "ready": agent["ready"], "reason": agent["reason"]})
    return {**heavy_queue.normalize(settings), "cliTimeoutSec": settings["cliTimeoutSec"], "cliStallMin": settings.get("cliStallMin", 20),
            "agentAccounts": assignments, "accounts": accounts, "museModel": settings.get("museModel", "")}


def team_usage(rt=None):
    """팀별 오늘 사용률 = LIVE 팀 사용률(기준값) + 오늘 워커가 맡은 작업 × 5%p.

    실제 모델 콘솔의 잔여량을 읽는 것이 아니라, 이 허브가 아는 작업량으로 만든 추정치입니다.
    그래도 '누가 한도에 가까운지' 를 화면에서 바로 보고 교대를 판단하기에 충분합니다.
    """
    live = read_json(live_file(), {}) or {}
    base_usage = {}
    for t in (live.get("teams") or []):
        if isinstance(t, dict) and t.get("id"):
            try:
                base_usage[t["id"]] = int(t.get("usage") or 0)
            except (TypeError, ValueError):
                base_usage[t["id"]] = 0
    rt = rt if isinstance(rt, dict) else load_runtime()
    counters = rt.get("teams") if isinstance(rt.get("teams"), dict) else {}
    today = datetime.now(KST).strftime("%Y-%m-%d")
    out = []
    for r in team_roster(live):
        c = counters.get(r["id"]) if isinstance(counters.get(r["id"]), dict) else {}
        try:
            calls = int(c.get("calls") or 0) if c.get("day") == today else 0
        except (TypeError, ValueError):
            calls = 0
        base = base_usage.get(r["id"], 0)
        out.append({"id": r["id"], "who": r["who"], "name": r["name"],
                    "calls": calls, "base": base, "pct": min(100, base + calls * TEAM_CALL_WEIGHT)})
    return out


def _limit_setting(key, rt=None):
    """한도 설정 한 칸 — 화면 설정(runtime) 값과 LIVE 파일 값을 (화면, LIVE) 로 돌려줍니다.

    설정이 사전(dict)이 아니면 없는 것으로 봅니다 — 화면이 이상한 값을 보내도 서버가 넘어지지 않게."""
    rt = rt if isinstance(rt, dict) else load_runtime()
    st = rt.get("settings")
    lim = st.get("limit") if isinstance(st, dict) else None
    mine = lim.get(key) if isinstance(lim, dict) else None
    live = read_json(live_file(), {}) or {}
    lst = live.get("settings") if isinstance(live, dict) else None
    llim = lst.get("limit") if isinstance(lst, dict) else None
    theirs = llim.get(key) if isinstance(llim, dict) else None
    return mine, theirs


def limit_threshold():
    """교대 기준 % — 화면 설정(runtime) → LIVE 설정 → 기본 70."""
    v, live_v = _limit_setting("threshold")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        v = live_v
    try:
        n = DEFAULT_THRESHOLD if isinstance(v, bool) else int(v)
    except (TypeError, ValueError, OverflowError):
        n = DEFAULT_THRESHOLD
    return max(10, min(100, n))


def limit_auto_switch():
    """한도 교대 스위치 — 화면 설정(runtime) → LIVE 설정 → 기본 켜짐.

    꺼 두면 한도(%)에 닿아도 요청한 팀이 그대로 맡습니다. 일시정지한 팀을 비켜 가는 것은 스위치와 상관없이 그대로입니다."""
    v, live_v = _limit_setting("autoSwitch")
    if not isinstance(v, bool):
        v = live_v
    return v if isinstance(v, bool) else True


def bump_team(tid):
    """작업을 맡은 팀의 오늘 호출 카운터를 하나 올립니다."""
    today = datetime.now(KST).strftime("%Y-%m-%d")
    with STATE_LOCK:
        rt = load_runtime()
        teams = rt.get("teams") if isinstance(rt.get("teams"), dict) else {}
        c = teams.get(tid) if isinstance(teams.get(tid), dict) else {}
        if c.get("day") != today:
            c = {"day": today, "calls": 0}
        c["calls"] = int(c.get("calls") or 0) + 1
        c["at"] = now_iso()
        teams[tid] = c
        rt["teams"] = teams
        write_json(RUNTIME_FILE, rt)
        return c["calls"]


def paused_teams():
    """화면에서 일시정지한 팀 id 목록(runtime settings.pausedTeams). 모르는 id 는 버립니다."""
    v = (load_runtime().get("settings") or {}).get("pausedTeams")
    if not isinstance(v, list):
        return []
    known = set(TEAM_CHAIN)
    out = []
    for x in v:
        if isinstance(x, str) and x in known and x not in out:
            out.append(x)
    return out


def pick_executor(requested):
    """요청 팀이 한도(기본 70%)에 닿았거나 일시정지면 체인 순서로 다음 가용 팀에 넘깁니다.

    모든 팀이 일시정지면 일을 멈춰 둘 곳이 없으므로 일시정지는 없는 것으로 보고 고릅니다.
    설정에서 '한도에 닿으면 다음 모델로 교대' 를 꺼 두면 한도는 보지 않습니다 —
    요청한 팀이 그대로 맡고(일시정지면 멈추지 않은 다음 팀), 한도를 넘긴 채 맡았다는 것만 기록합니다."""
    usage = [u for u in team_usage() if u["id"] in TEAM_CHAIN]
    order = [u["id"] for u in usage]
    thr = limit_threshold()
    auto = limit_auto_switch()
    paused = set(paused_teams())
    if paused >= set(order):
        paused = set()
    start = order.index(requested) if requested in order else 0
    for k in range(len(order)):
        u = usage[(start + k) % len(order)]
        if u["id"] in paused:
            continue
        if u["pct"] < thr or not auto:
            handoff = None
            if k:
                handoff = {"from": order[start], "fromWho": usage[start]["who"],
                           "fromPct": usage[start]["pct"], "to": u["id"], "toWho": u["who"],
                           "threshold": thr}
                if order[start] in paused:
                    handoff["paused"] = True
            if not auto and u["pct"] >= thr:
                # 교대를 꺼 둬서 한도를 넘긴 팀이 그대로 맡음 — 왜 안 넘겼는지 로그 · 화면에 남깁니다
                handoff = dict(handoff or {"from": u["id"], "fromWho": u["who"], "fromPct": u["pct"],
                                           "to": u["id"], "toWho": u["who"], "threshold": thr})
                handoff["switchOff"] = True
                handoff["toPct"] = u["pct"]
            return u, handoff
    if order[start] in paused:
        # 요청 팀은 멈춰 있고 나머지는 모두 한도 — 멈추지 않은 팀 중 체인 순서로 첫 팀이 맡습니다
        for k in range(1, len(order)):
            u = usage[(start + k) % len(order)]
            if u["id"] not in paused:
                return u, {"from": order[start], "fromWho": usage[start]["who"],
                           "fromPct": usage[start]["pct"], "to": u["id"], "toWho": u["who"],
                           "paused": True, "allCapped": True, "threshold": thr}
    return usage[start], {"from": order[start], "fromWho": usage[start]["who"],
                          "to": order[start], "toWho": usage[start]["who"],
                          "fromPct": usage[start]["pct"], "allCapped": True, "threshold": thr}


def classify_command(text):
    """지시 한 줄을 실행기로 나뉩니다 — sync · doctor · cli · generic."""
    t = (text or "").lower()

    def has(*words):
        return any(w in t for w in words)

    if has("진단", "doctor"):
        return "doctor"
    if has("동기화", "새로고침", "sync", "수집", "업데이트"):
        return "sync"
    if has("점검", "환경", "pc 상태"):
        return "doctor"
    if has("claude", "클로드", "codex", "코덱스", "cli"):
        return "cli"
    return "generic"


def privacy_scan(text):
    """개인정보가 될 수 있는 표현이 들어 있는지만 셉니다(값은 저장하지 않습니다)."""
    import re
    hits = []
    t = text or ""
    if re.search(r"0\d{1,2}-?\d{3,4}-?\d{4}", t):
        hits.append("연락처")
    if re.search(r"\d{1,4}\s*동\s*\d{1,4}\s*호", t):
        hits.append("동·호수")
    if re.search(r"\d{6}\s*-\s*\d{7}", t):
        hits.append("주민번호")
    return hits


def _hhmm_to_min(v):
    try:
        hh, mm = str(v).split(":")[:2]
        h, m = int(hh), int(mm)
    except (ValueError, TypeError):
        return None
    if not (0 <= h <= 24 and 0 <= m <= 59):
        return None
    return (h % 24) * 60 + m


def effective_schedule(live=None):
    """24시 루프 시간표 — LIVE 시간표 위에 화면에서 바꾼 시각 · 켜기/끄기(runtime)를 얹습니다.

    돌려주는 값은 [{"n", "start", "on"}] (n 순). 화면에서 고친 시각이 틀린 꼴이면 LIVE 값을 씁니다."""
    if live is None:
        live = read_json(live_file(), {}) or {}
    rows = {}
    for s in ((live.get("settings") or {}).get("schedule") or []):
        if not isinstance(s, dict):
            continue
        try:
            n = int(s.get("n") or 0)
        except (TypeError, ValueError):
            continue
        if n <= 0 or _hhmm_to_min(s.get("start")) is None:
            continue
        rows[n] = {"n": n, "start": str(s["start"]), "on": s.get("on") is not False}
    custom = (load_runtime().get("settings") or {}).get("schedule")
    for s in (custom if isinstance(custom, list) else []):
        if not isinstance(s, dict):
            continue
        try:
            n = int(s.get("n") or 0)
        except (TypeError, ValueError):
            continue
        if n <= 0:
            continue
        row = rows.get(n)
        mins = _hhmm_to_min(s.get("start"))
        if row is None:
            if mins is None:
                continue
            row = rows[n] = {"n": n, "start": "", "on": True}
        if mins is not None:
            row["start"] = "%02d:%02d" % (mins // 60, mins % 60)
        if isinstance(s.get("on"), bool):
            row["on"] = s["on"]
    return [rows[k] for k in sorted(rows)]


def compute_stage(now=None):
    """5단계 시간표(화면에서 바꾼 값 포함)로 지금 몇 단계인지, 다음 단계는 언제인지 계산합니다.

    화면에서 끈 단계는 건너뜁니다. 모두 꺼져 있으면 n=0 · allOff=True 입니다."""
    now = now or datetime.now(KST)
    live = read_json(live_file(), {}) or {}
    titles = {}
    for s in (live.get("loopSteps") or []):
        if isinstance(s, dict) and s.get("n"):
            try:
                titles[int(s["n"])] = s.get("title") or s.get("short") or ""
            except (TypeError, ValueError):
                pass
    sched = effective_schedule(live)
    off = [s["n"] for s in sched if not s["on"]]
    rows = [(_hhmm_to_min(s["start"]), s["n"]) for s in sched if s["on"]]
    cur_min = now.hour * 60 + now.minute
    if not rows:
        return {"n": 0, "title": "", "start": "", "at": now.strftime("%H:%M"), "nextAt": "",
                "off": off, "allOff": bool(sched)}
    rows.sort()
    pick = rows[-1]
    for r in rows:
        if r[0] <= cur_min:
            pick = r
    nxt = None
    for r in rows:
        if r[0] > cur_min:
            nxt = r
            break
    if nxt is None:
        nxt = (rows[0][0] + 24 * 60, rows[0][1])
    return {
        "n": pick[1],
        "title": titles.get(pick[1]) or STEP_TITLES.get(pick[1], ""),
        "start": "%02d:%02d" % (pick[0] // 60, pick[0] % 60),
        "at": now.strftime("%H:%M"),
        "nextN": nxt[1],
        "nextAt": "%02d:%02d" % ((nxt[0] % 1440) // 60, nxt[0] % 60),
        "off": off,
    }


def briefing_times():
    """아침·저녁 브리핑 시각 — 5단계 시간표의 2단계(아침 점검) · 4단계(저녁 검수·승인) 시작 시각.

    화면에서 시각을 바꾸면 그 값이 그대로 반영됩니다. 끈 단계는 `off` 로 함께 넘겨
    그 브리핑도 자동 발송에서 빠지게 합니다(시각은 화면에 보여 주려고 그대로 넘깁니다)."""
    out = {}
    off = []
    for row in effective_schedule():
        slot = "morning" if row["n"] == 2 else ("evening" if row["n"] == 4 else "")
        if not slot:
            continue
        out[slot] = row["start"]
        if row.get("on") is False:
            off.append(slot)
    out["off"] = off
    return out


def run_doctor(port=None, cache_sec=3.0, skip_cli=False):
    """scripts/doctor.py --json 을 돌려 결과를 받습니다 (짧게 캐시)."""
    now = time.time()
    if cache_sec and DOCTOR_CACHE["doc"] and (now - DOCTOR_CACHE["at"]) < cache_sec:
        return DOCTOR_CACHE["doc"]
    port = int(port or BOUND_PORT)
    args = [sys.executable, str(DOCTOR_SCRIPT), "--json", "--port", str(port)]
    if skip_cli:
        args.append("--skip-cli")
    ok, out, err, ms = run_cmd(args, timeout=90)
    doc = None
    try:
        doc = json.loads(out) if out else None
    except Exception as e:                                    # noqa: BLE001
        record_swallowed_error("run_doctor", e)
        doc = None
    if not isinstance(doc, dict):
        doc = {"ok": False, "schema": "jin-doctor/1", "at": now_iso(), "port": port,
               "worst": "fail", "summary": {"ok": 0, "warn": 0, "fail": 1, "skip": 0, "total": 0},
               "checks": [{"id": "doctor", "label": "진단 스크립트", "status": "fail",
                            "detail": "실행하지 못했습니다", "hint": tail(err or out, 160)}],
               "message": "scripts/doctor.py 를 실행하지 못했습니다", "elapsedMs": ms}
    doc["elapsedMs"] = ms
    if not skip_cli:
        DOCTOR_CACHE["at"], DOCTOR_CACHE["doc"] = now, doc
    return doc


# ── 24시 엔진 : 큐 ──────────────────────────────────────────────────────
# 프로세스가 끝날 때까지 잠금 파일을 열어 둡니다.
_WORKER_LOCK = None


def acquire_worker_lock():
    global _WORKER_LOCK
    try:
        handle = QUEUE_FILE.with_name("worker.lock").open("a+b")
    except OSError:
        return False
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    _WORKER_LOCK = handle
    return True


def recover_interrupted_commands():
    """포트를 확보한 뒤 워커가 시작하기 전에 이전 프로세스의 작업만 정리합니다."""
    with STATE_LOCK:
        doc = queue_doc()
        interrupted = [it for it in doc["items"] if isinstance(it, dict) and it.get("status") == "running"]
        if not interrupted:
            # 이전 버전에서 이미 끝났지만 '진행 중'으로 남은 지시도 시작할 때 한 번 맞춥니다.
            sync_saved_orders(doc["items"])
            return
        stamp = now_iso()
        for item in interrupted:
            item["status"] = "canceled" if item.pop("cancel_requested", False) else "failed"
            item["finished_at"] = stamp
            item["result_summary"] = "허브 재시작으로 중단 — 다시 실행 버튼으로 다시"
            for key in ("paused", "paused_at", "paused_where"):
                item.pop(key, None)
        doc["updatedAt"] = stamp
        save_queue_statuses(doc)
    add_log("command", "허브 재시작으로 중단", "이전 실행 작업 %d건 정리" % len(interrupted), ok=False)


def queue_stats(items):
    st = {"queued": 0, "running": 0, "done": 0, "failed": 0, "wait_timeout": 0, "canceled": 0, "total": len(items)}
    paused = 0
    for i in items:
        s = i.get("status") if isinstance(i, dict) else None
        if s in st:
            st[s] += 1
        if isinstance(i, dict) and s == "running" and i.get("paused"):
            paused += 1
    st["active"] = st["queued"] + st["running"]
    st["paused"] = paused
    return st


def normalize_loop_request(loop):
    """화면이 보낸 loop={enabled, maxRounds} 를 검사해 저장 모양으로 만듭니다."""
    if isinstance(loop, dict):
        out = {"enabled": bool(loop.get("enabled", True))}
        try:
            out["maxRounds"] = max(1, min(5, int(loop.get("maxRounds", loop.get("max_rounds", 3)))))
        except (TypeError, ValueError):
            out["maxRounds"] = 3
        return out
    if isinstance(loop, bool):
        return {"enabled": loop, "maxRounds": 3}
    return None


# ── v5.6 일시정지 / 재개 ─────────────────────────────────────────────────
def pause_event(iid, create=False):
    with PAUSE_LOCK:
        ev = PAUSE_EVENTS.get(iid)
        if ev is None and create:
            ev = threading.Event()
            PAUSE_EVENTS[iid] = ev
        return ev


def set_item_flag(iid, **flags):
    with STATE_LOCK:
        doc = queue_doc()
        for idx, cur in enumerate(doc["items"]):
            if isinstance(cur, dict) and cur.get("id") == iid:
                new = dict(cur)
                new.update(flags)
                if flags.get("paused") is False:
                    new.pop("paused_at", None)
                doc["items"][idx] = new
                doc["updatedAt"] = now_iso()
                save_queue_statuses(doc)
                return new
    return None


def pause_gate(iid, where=""):
    """워커(루프)가 단계 사이마다 부릅니다 — 일시정지면 재개될 때까지 기다립니다."""
    ev = pause_event(iid)
    if ev is None or not ev.is_set():
        return False
    set_item_flag(iid, paused=True, paused_at=now_iso(), paused_where=where)
    add_log("loop", "루프 일시정지", "%s단계 앞에서 멈췄습니다 · %s" % (where, iid))
    t0 = time.time()
    while ev.is_set() and not STOP.is_set():
        time.sleep(PAUSE_POLL)
    waited = round((time.time() - t0) * 1000)
    set_item_flag(iid, paused=False)
    add_log("loop", "루프 재개", "%.1f초 멈춰 있었습니다 · %s" % (waited / 1000.0, iid))
    return True


def pause_item(iid, paused):
    """실행 중인 루프 작업을 일시정지 / 재개합니다."""
    with STATE_LOCK:
        doc = queue_doc()
        cur = None
        for it in doc["items"]:
            if isinstance(it, dict) and it.get("id") == iid:
                cur = it
                break
        if cur is None:
            return {"ok": False, "error": "not_found", "message": "그 작업을 찾지 못했습니다"}
        status = cur.get("status")
        if status != "running":
            msg = ("아직 시작하지 않은 작업입니다 — 대기 중이면 취소를 쓸 수 있습니다" if status == "queued"
                   else "이미 끝난 작업입니다")
            return {"ok": False, "error": "not_running", "message": msg, "item": cur}
    ev = pause_event(iid, create=True)
    if paused:
        ev.set()
    else:
        ev.clear()
    new = set_item_flag(iid, paused=bool(paused))
    add_log("command", "루프 일시정지 요청" if paused else "루프 재개 요청", tail((cur or {}).get("text"), 80))
    return {"ok": True, "mode": "paused" if paused else "resumed", "item": new or cur}


def order_from_command(item):
    """화면에 보낼 지시 정보만 복사합니다. 실행 결과와 로그는 큐에 남깁니다."""
    order = {key: item[key] for key in ("id", "text", "team", "who", "status", "step", "stepDate")
             if key in item}
    order.update(at=item["at"][11:16], origin="rep", run_kind=item.get("run_kind", ""),
                 repo=item.get("repo", ""), loop=item.get("loop") or {})
    return order


def enqueue_command(text, team="auto", who="", source="api", kind="지시", ref="", item_id=None,
                    run_kind="", repo="", loop=None, step=None, step_date=None):
    """큐에 새 지시를 넣고 워커를 깨웁니다. 이미 열려 있는 큐 문서를 안전하게 다룹니다.

    run_kind 는 실행 유형(auto · coding · sync · doctor), repo 는 코딩 대상 저장소입니다.
    kind 는 화면에 보이는 분류 라벨(지시 · 후속)이고, 둘은 다른 값입니다.
    loop 는 T3 라운드 루프 설정({enabled, maxRounds}) — 코딩 실행에만 적용됩니다.
    """
    import uuid
    item = {
        "id": (item_id or ("c" + uuid.uuid4().hex[:10]))[:40],
        "at": now_iso(),
        "text": (text or "")[:500],
        "team": (team or "auto")[:40],
        "who": (who or "")[:60],
        "source": (source or "api")[:40],
        "kind": (kind or "지시")[:20],
        "status": "queued",
        "attempts": 0,
    }
    if run_kind:
        item["run_kind"] = run_kind[:20]
    if repo:
        item["repo"] = repo[:20]
    if loop is not None:
        cfg = normalize_loop_request(loop)
        if cfg:
            item["loop"] = cfg
    if ref:
        item["ref"] = ref[:80]
    # 다른 탭과 휴대폰도 접수한 날짜의 같은 단계에만 태스크를 표시합니다.
    if (type(step) is int and 1 <= step <= 5 and isinstance(step_date, str)
            and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", step_date)):
        item.update(step=step, stepDate=step_date)
    with STATE_LOCK:
        doc = queue_doc()
        doc["items"] = ([item] + [i for i in doc["items"] if i.get("id") != item["id"]])[:RUNTIME_KEEP]
        doc["updatedAt"] = item["at"]
        # 워커가 먼저 끝낸 지시를 다시 queued로 저장하지 않도록 접수와 기록을 묶습니다.
        rt = None
        if item["kind"] == "지시":
            rt = load_runtime()
            others = [o for o in rt["orders"] if isinstance(o, dict) and o.get("id") != item["id"]]
            rt["orders"] = ([order_from_command(item)] + others)[:RUNTIME_KEEP]
            rt["savedAt"] = item["at"]
        save_queue_statuses(doc, rt)
    WAKE.set()
    return item


def revise_commands(body):
    """Validate the entire batch under the same lock as claim_next before publishing."""
    import uuid
    rows = body.get("rows") if isinstance(body,dict) else None
    mode = body.get("mode") if rows else None
    if mode not in ("create","edit") or not isinstance(rows,list) or not 1 <= len(rows) <= 20:
        raise ValueError("한 번에 1~20건만 처리할 수 있습니다")
    with STATE_LOCK:
        doc = queue_doc()
        rt = load_runtime()
        index = {row["id"]: row for row in doc["items"]}
        stamp = now_iso()
        group = uuid.uuid4().hex[:12]
        changed = {}
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get("text"),str) or not 1 <= len(row["text"].strip()) <= 500:
                raise ValueError("명령마다 1~500자로 입력해 주세요")
            text = row["text"].strip()
            if mode == "edit":
                ident = row.get("id")
                old = index.get(ident)
                if not old or old["status"] != "queued" or old["text"] != row.get("original") or ident in changed:
                    raise ValueError("이미 실행됐거나 바뀐 지시가 있어 전체 수정을 취소했습니다. 목록을 다시 확인해 주세요.")
                old.update(text=text, editedAt=stamp)
                changed[ident] = old
            else:
                repo = row.get("repo")
                team = body.get("team","auto")
                loop = normalize_loop_request(body.get("loop"))
                if repo not in ("Jin","manmool","hyeonjang","mm-kakaobot") or team not in ["auto"] + TEAM_CHAIN or not loop:
                    raise ValueError("대상 저장소와 팀, 루프 설정을 확인하세요")
                ident = "c" + uuid.uuid4().hex[:16]
                changed[ident] = dict(id=ident,at=stamp,text=text,team=team,who=TEAM_WHO.get(team,"자동"),
                    source="revision",kind="수정",run_kind="coding",repo=repo,loop=loop,
                    status="queued",attempts=0,batch=group)
        if mode == "create":
            new = list(reversed(list(changed.values())))
            merged = new + doc["items"]
            if any(r["status"] in ("queued","running") for r in merged[RUNTIME_KEEP:]):
                raise ValueError("대기 중인 작업이 많아 새 지시를 받지 못했습니다")
            doc["items"] = merged[:RUNTIME_KEEP]
            rt["orders"] = ([order_from_command(r) for r in new] + rt["orders"])[:RUNTIME_KEEP]
        else:
            for order in rt["orders"]:
                if order.get("id") in changed:
                    order["text"] = changed[order["id"]]["text"]
        doc["updatedAt"] = rt["savedAt"] = stamp
        save_queue_statuses(doc, rt)
    WAKE.set()
    return list(changed.values())


def claim_next():
    """가장 오래된 queued 항목을 running 으로 바꿔 옴깁니다 (워커 한 개만 씁니다)."""
    with STATE_LOCK:
        doc = queue_doc()
        cands = [i for i in doc["items"] if isinstance(i, dict) and i.get("status") == "queued"]
        if not cands:
            return None
        cands.reverse()  # 새 항목이 앞에 저장되므로 같은 초에는 삽입 순서로 실행
        cands.sort(key=lambda i: str(i.get("at") or ""))
        head = dict(cands[0])
        requested = str(head.get("team") or "auto")
        if requested == "auto":
            requested = TEAM_CHAIN[0]
        pick, handoff = pick_executor(requested)
        head.pop("finished_at", None)
        head.pop("duration_ms", None)
        head["status"] = "running"
        head["started_at"] = now_iso()
        head["attempts"] = int(head.get("attempts") or 0) + 1
        head["requested_team"] = requested
        head["executor"] = pick["id"]
        head["executor_who"] = pick["who"]
        head["handoff"] = handoff
        for idx, cur in enumerate(doc["items"]):
            if isinstance(cur, dict) and cur.get("id") == head["id"]:
                new = dict(cur)
                new.update({k: head[k] for k in ("status", "started_at", "attempts", "requested_team",
                                                 "executor", "executor_who", "handoff")})
                new.pop("finished_at", None)
                new.pop("duration_ms", None)
                doc["items"][idx] = new
                break
        doc["updatedAt"] = now_iso()
        save_queue_statuses(doc)
        head["text"] = head.get("text") or ""
        return head


def app_agent_handoff(item, account):
    """CLI 없이 앱에서 답을 받는 계정(다츠1~3 · 피클1~4)으로 가는 지시를 수신함 작업방으로 넘깁니다.

    그 지시 글로 단계 하나짜리 작업방을 만들어 그 에이전트 수신함에 넣고,
    (ok, mode, summary, detail) 를 돌려줍니다. CLI · 작업 사본 · T3 라운드 루프는 돌리지 않습니다.
    """
    label = ai_runner.AGENT_ACCOUNTS[account]["label"]
    agent = ai_runner.app_agent_id(account)
    text = (item.get("text") or "").strip()
    if ROOMS is None:
        return False, "error", "작업방 모듈을 불러오지 못해 %s에게 넘기지 못했습니다" % label, {}
    first = (text.splitlines() or [""])[0].strip()
    title = " ".join(first.split())[:60] or ("%s에게 넘긴 지시" % label)
    request = text or title
    try:
        room = ROOMS.create_room(title, request, [{"name": "작업", "agent": agent}],
                                 approval="each", origin="팀 지시")
    except Exception as e:                                # noqa: BLE001
        record_swallowed_error("app_agent_handoff", e)
        return False, "error", "작업방을 만들지 못했습니다: " + str(e)[:140], {}
    rooms_wake()
    summary = "작업방 %s · %s에게 넘김(앱에서 답 받기)" % (room["id"], label)
    detail = {"roomId": room["id"], "account": account, "appAgent": agent,
              "inbox": "%s-%d.request.md" % (room["id"], 1)}
    return True, "app-inbox", summary, detail


def queue_wait(iid, message):
    with STATE_LOCK:
        doc = queue_doc()
        for row in doc["items"]:
            if row.get("id") == iid and row.get("status") == "running":
                if message:
                    row["heavyWait"] = message
                else:
                    row.pop("heavyWait", None)
                doc["updatedAt"] = now_iso()
                save_queue_statuses(doc)
                break


def recover_waiters():
    """재시작 전 실제 실행을 시작하지 않은 항목만 복구한다."""
    with STATE_LOCK:
        doc = queue_doc()
        changed = False
        for row in doc["items"]:
            if row.get("status") == "running" and row.pop("heavyWait", None):
                changed = True
                row.pop("started_at", None)
                if row.pop("cancel_requested", False):
                    row.update(status="canceled", finished_at=now_iso(), result_summary="대기 중 취소")
                else:
                    row["status"] = "queued"
        if changed:
            doc["updatedAt"] = now_iso()
            save_queue_statuses(doc)


def run_command_action(item):
    iid = item.get("id")
    kind = item.get("run_kind") or "auto"
    if kind == "auto" and ai_runner:
        kind = ai_runner.infer_kind(item.get("text"))

    def canceled():
        if kind == "coding" and load_runtime()["settings"].get("allowLiveCli") is not True:
            return True
        return any(row.get("id") == iid and row.get("cancel_requested") for row in queue_doc()["items"])

    def cli_slot():
        return HEAVY.slot(canceled, lambda msg: queue_wait(iid, msg))

    try:
        if ai_runner and kind in ("coding", "sync", "cli"):
            return _command_action(item, cli_slot)
        with cli_slot():
            return _command_action(item, cli_slot)
    except heavy_queue.WaitExpired:
        return False, "wait_timeout", "대기 시간 초과", {}
    except heavy_queue.Canceled:
        return False, "canceled", "대기 중 취소", {}


def _command_action(item, cli_slot):
    """지시 하나를 실제로 처리합니다. (ok, mode, summary, detail) 를 돌려줍니다.

    v5.5 — 실행은 scripts/ai_runner.py 로 넘기고, 결과 상세는 data/ai-runs/{run_id}.json 에
    남깁니다. 여기서 돌려주는 detail 에는 runId 가 들어 있어 큐 화면이 상세를 열 수 있습니다.
    앱에서 답을 받는 팀 계정이면 CLI 대신 그 지시 글로 수신함 작업방을 만들어 넘깁니다.
    """
    text = item.get("text") or ""

    if ai_runner is not None:
        rt = load_runtime()
        settings = rt["settings"]
        executor = item.get("executor") or ""
        executor_who = item.get("executor_who") or ""
        account = ai_runner.account_for(executor, executor_who, settings.get("agentAccounts"))
        if ai_runner.is_app_account(account):
            return app_agent_handoff(item, account)
        loop_cfg = dict(item.get("loop") or {})
        loop_cfg["rules"] = rt.get("loop_rules") or loop_rules_default()
        iid = item.get("id") or ""

        def should_stop():
            """실행 중 취소 요청이면 다음 단계로 가지 않습니다."""
            with STATE_LOCK:
                for it in queue_doc().get("items") or []:
                    if isinstance(it, dict) and it.get("id") == iid:
                        return bool(it.get("cancel_requested"))
            return STOP.is_set()

        doc = ai_runner.run(kind=item.get("run_kind") or "auto",
                            repo=item.get("repo") or "Jin",
                            text=text,
                            queue_id=iid,
                            executor=executor,
                            executor_who=executor_who,
                            adapters={"sync": worker_sync, "doctor": run_doctor, "cli_slot": cli_slot},
                            allow_live=settings.get("allowLiveCli") is True,
                            account=account,
                            cli_stall_min=settings.get("cliStallMin"),
                            cli_timeout=ai_runner.normalize_cli_timeout(settings.get("cliTimeoutSec")),
                            loop=loop_cfg,
                            pause_check=(lambda where: pause_gate(iid, where)),
                            should_stop=should_stop)
        detail = dict(doc.get("detail") or {})
        detail["runId"] = doc.get("id")
        detail["kind"] = doc.get("kind")
        detail["repo"] = doc.get("repo")
        detail["exitCode"] = doc.get("exitCode")
        detail["worktree"] = doc.get("worktree") or {}
        lp = doc.get("loop") or {}
        detail["loop"] = {
            "enabled": bool(lp.get("enabled")),
            "status": lp.get("status", ""),
            "statusLabel": lp.get("statusLabel", ""),
            "verdict": lp.get("verdict", ""),
            "roundsRun": lp.get("roundsRun", 0),
            "maxRounds": lp.get("maxRounds", 0),
            "summary": lp.get("summary", ""),
            "approval": lp.get("approval") or None,
        }
        return bool(doc.get("ok")), doc.get("mode") or "error", doc.get("summary") or "", detail

    # 엔진을 불러오지 못한 PC — 예전처럼 안전한 점검만 합니다.
    kind = classify_command(text)

    if kind == "sync":
        r = worker_sync(days=14, quick=False)
        live = r.get("live") or {}
        if r.get("ok") and not r.get("fallback"):
            summary = "동기화 완료 · " + (live.get("generatedLabel") or "")
        else:
            summary = "동기화 안전 폴백 · " + (r.get("message") or r.get("reason") or "")
        detail = {"reason": r.get("reason", ""), "sources": len(r.get("sources") or []),
                  "outputs": (live.get("counts") or {}).get("outputs", 0), "elapsedMs": r.get("elapsedMs", 0)}
        return bool(r.get("ok")), ("live-sync" if not r.get("fallback") else "sync-fallback"), summary, detail

    if kind == "doctor":
        d = run_doctor()
        s = d.get("summary") or {}
        fails = [c.get("label") for c in (d.get("checks") or []) if c.get("status") == "fail"]
        summary = "PC 진단 · 정상 %s · 확인 %s · 실패 %s" % (s.get("ok", 0), s.get("warn", 0), s.get("fail", 0))
        detail = {"worst": d.get("worst"), "fail": fails[:4], "elapsedMs": d.get("elapsedMs", 0)}
        return bool(d.get("ok")), "local-check", summary, detail

    if kind == "cli":
        found = []
        import shutil as _shutil
        for name, label in (("claude", "Claude CLI"), ("codex", "Codex CLI")):
            exe = _shutil.which(name)
            if not exe:
                continue
            rc, out, err, _ms = run_cmd([exe, "--version"], timeout=20)
            first = ((out or err or "").splitlines() or [""])[0][:40]
            if rc == 0:
                found.append((label + " " + first).strip())
        if found:
            return True, "live-cli", "CLI 상태 점검 · " + " · ".join(found), {"cli": found}
        d = run_doctor()
        s = d.get("summary") or {}
        return (bool(d.get("ok")), "local-check",
                "CLI 없음 — 내장 로컬 점검으로 대체 (정상 %s · 확인 %s · 실패 %s)" % (
                    s.get("ok", 0), s.get("warn", 0), s.get("fail", 0)),
                {"cli": [], "worst": d.get("worst")})

    # generic — 외부로 나가는 일은 하지 않습니다. 기록만 남기고 dry-run 으로 명시합니다.
    hits = privacy_scan(text)
    if hits:
        return (True, "dry-run",
                "지시 접수 · 개인정보 표현 감지(%s) — 실행 전 확인이 필요합니다" % ", ".join(hits), {"guard": hits})
    return True, "dry-run", "지시 접수 · 기록만 남김 (dry-run · 외부 전송 없음)", {"guard": hits}


def finish_item(item):
    """워커가 집어 온 항목을 실행하고 결과를 큐 파일에 확정합니다."""
    handoff = item.get("handoff") or None
    if isinstance(handoff, dict) and handoff.get("paused") and handoff.get("from") != handoff.get("to"):
        add_log("shift", "일시정지 교대 · %s → %s" % (handoff.get("fromWho"), handoff.get("toWho")),
                "%s 일시정지 중 · 새 지시는 %s 담당" % (handoff.get("fromWho"), handoff.get("toWho")))
    elif isinstance(handoff, dict) and handoff.get("from") and handoff.get("from") != handoff.get("to"):
        add_log("shift", "한도 교대 · %s → %s" % (handoff.get("fromWho"), handoff.get("toWho")),
                "%s %s%% ≥ %s%% 기준" % (handoff.get("fromWho"), handoff.get("fromPct", 0),
                                         handoff.get("threshold", DEFAULT_THRESHOLD)))
    elif isinstance(handoff, dict) and handoff.get("allCapped"):
        add_log("shift", "모든 팀이 한도 — %s 가 그대로 맡습니다" % handoff.get("fromWho"),
                "%s%% ≥ %s%% 기준" % (handoff.get("fromPct", 0), handoff.get("threshold", DEFAULT_THRESHOLD)))
    if isinstance(handoff, dict) and handoff.get("switchOff"):
        add_log("shift", "한도 교대 꺼짐 — %s 가 한도를 넘긴 채 맡습니다" % handoff.get("toWho"),
                "%s%% ≥ %s%% 기준 · 설정에서 교대를 꺼 둠" % (
                    handoff.get("toPct", 0), handoff.get("threshold", DEFAULT_THRESHOLD)))

    add_log("command", "작업 실행 · " + (item.get("executor_who") or ""),
            "%s · %s" % (item.get("run_kind") or classify_command(item.get("text")), tail(item.get("text"), 80)))
    t0 = time.time()
    ok, mode, summary, detail = True, "dry-run", "", {}
    try:
        ok, mode, summary, detail = run_command_action(item)
    except Exception as e:                                # noqa: BLE001
        record_swallowed_error("run_command_action", e)
        traceback.print_exc()
        ok, mode, summary, detail = False, "error", "실행 중 오류: " + str(e)[:140], {}
    ms = round((time.time() - t0) * 1000)
    if mode not in ("wait_timeout", "canceled"):
        bump_team(item.get("executor") or "lead")

    final = mode if mode in ("wait_timeout", "canceled") else ("done" if ok else "failed")
    with STATE_LOCK:
        doc = queue_doc()
        for idx, cur in enumerate(doc["items"]):
            if isinstance(cur, dict) and cur.get("id") == item.get("id"):
                new = dict(cur)
                new.pop("heavyWait", None)
                canceled = bool(cur.get("cancel_requested"))
                new.update({
                    "status": "canceled" if canceled else final,
                    "finished_at": now_iso(),
                    "duration_ms": ms,
                    "result_summary": (("실행 중 취소 요청 — " if canceled else "") + (summary or ""))[:300],
                    "result": detail if isinstance(detail, dict) else {},
                    "mode": mode,
                    "run_id": (detail.get("runId") if isinstance(detail, dict) else "") or "",
                    "executor": item.get("executor"),
                    "executor_who": item.get("executor_who"),
                })
                lp = (detail.get("loop") if isinstance(detail, dict) else None)
                if isinstance(lp, dict) and lp:
                    merged = dict(cur.get("loop") or {})
                    merged.update({k: lp[k] for k in ("enabled", "status", "statusLabel", "verdict",
                                                     "roundsRun", "maxRounds", "summary", "approval")
                                   if k in lp})
                    new["loop"] = merged
                new.pop("paused", None)
                new.pop("paused_at", None)
                new.pop("paused_where", None)
                new.pop("cancel_requested", None)
                doc["items"][idx] = new
                break
        doc["updatedAt"] = now_iso()
        save_queue_statuses(doc)
    with PAUSE_LOCK:
        PAUSE_EVENTS.pop(item.get("id") or "", None)

    label = "취소됨" if (summary or "").startswith("실행 중 취소") else ("완료" if ok else "실패")
    if mode in ("wait_timeout", "canceled"):
        label = summary
    add_log("command", "작업 %s · %s" % (label, item.get("executor_who") or ""),
            summary or "", ok=ok or mode in ("wait_timeout", "canceled"), ms=ms)
    return ok


def cancel_item(iid):
    """대기 중이면 바로 취소, 실행 중이면 취소 요청을 남깁니다."""
    with STATE_LOCK:
        doc = queue_doc()
        for idx, cur in enumerate(doc["items"]):
            if not isinstance(cur, dict) or cur.get("id") != iid:
                continue
            st = cur.get("status")
            if st == "queued":
                new = dict(cur)
                new.update({"status": "canceled", "finished_at": now_iso(), "duration_ms": 0,
                            "result_summary": "대기 중 취소 — 실행하지 않았습니다"})
                doc["items"][idx] = new
                doc["updatedAt"] = now_iso()
                save_queue_statuses(doc)
                add_log("command", "작업 취소 · 대기", tail(cur.get("text"), 80))
                return {"ok": True, "mode": "canceled", "item": new}
            if st == "running":
                new = dict(cur)
                new["cancel_requested"] = True
                doc["items"][idx] = new
                doc["updatedAt"] = now_iso()
                save_queue_statuses(doc)
                add_log("command", "취소 요청 · 실행 중", tail(cur.get("text"), 80))
                return {"ok": True, "mode": "cancel_requested", "item": new}
            return {"ok": False, "error": "not_cancelable",
                    "message": "이미 끝난 작업입니다 — 재실행을 눌러 주세요", "item": cur}
    return {"ok": False, "error": "not_found", "message": "그 작업을 찾지 못했습니다"}


def retry_item(iid):
    """끝난 작업을 다시 대기열 맨 앞으로 되돌립니다."""
    with STATE_LOCK:
        doc = queue_doc()
        for idx, cur in enumerate(doc["items"]):
            if not isinstance(cur, dict) or cur.get("id") != iid:
                continue
            if cur.get("status") == "running":
                return {"ok": False, "error": "already_running",
                        "message": "지금 실행 중입니다 — 끝난 뒤에 다시 눌러 주세요", "item": cur}
            new = dict(cur)
            new["status"] = "queued"
            new["at"] = now_iso()
            new["retried"] = int(cur.get("retried") or 0) + 1
            for k in ("started_at", "finished_at", "duration_ms", "result_summary", "result",
                      "mode", "handoff", "cancel_requested", "run_id", "paused", "paused_at", "paused_where"):
                new.pop(k, None)
            # 루프 설정은 지키고, 지난 라운드 결과 요약은 지웁니다
            lp = new.get("loop")
            if isinstance(lp, dict) and lp:
                new["loop"] = {"enabled": bool(lp.get("enabled", True)),
                               "maxRounds": lp.get("maxRounds", 3)}
            doc["items"][idx] = new
            doc["updatedAt"] = now_iso()
            save_queue_statuses(doc)
            add_log("command", "재실행 대기열에 넣음", tail(cur.get("text"), 80))
            WAKE.set()
            return {"ok": True, "item": new}
    return {"ok": False, "error": "not_found", "message": "그 작업을 찾지 못했습니다"}


# ── 24시 엔진 : 스케줄러 ────────────────────────────────────────────────
def parse_iso(value):
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def scheduler_state():
    rt = load_runtime()
    sch = normalize_scheduler(rt.get("scheduler"))
    return {
        "ok": True,
        "scheduler": sch,
        "stage": compute_stage(),
        "running": SCHED_STATE["running"],
        "last": SCHED_STATE["last"],
        "teams": team_usage(rt),
        "threshold": limit_threshold(),
        "autoSwitch": limit_auto_switch(),
        "at": now_iso(),
    }


def fast_mode_state():
    """⚡ 고속 모드 설정과 지금 적용되는 루프 반복 간격 — 화면이 그대로 그립니다."""
    rt = load_runtime()
    sch = normalize_scheduler(rt.get("scheduler"))
    cfg = fast_mode.read(FAST_MODE_FILE)
    normal = fast_mode.normal_interval_sec(sch)
    effective = fast_mode.effective_interval_sec(sch, cfg)
    return {
        "ok": True,
        "enabled": cfg["enabled"],
        "interval_sec": cfg["interval_sec"],
        "interval_label": fast_mode.interval_label(cfg["interval_sec"]),
        "presets": list(fast_mode.PRESETS_SEC),
        "min_sec": fast_mode.MIN_INTERVAL_SEC,
        "max_sec": fast_mode.MAX_INTERVAL_SEC,
        "loop_interval_sec": normal,
        "loop_interval_min": normal // 60,
        "loop_interval_label": fast_mode.interval_label(normal),
        "effective_interval_sec": effective,
        "effective_interval_label": fast_mode.interval_label(effective),
        "scheduler_enabled": sch["enabled"],
        "nextAt": sch.get("nextAt", ""),
        "updatedAt": cfg.get("updatedAt", ""),
        "at": now_iso(),
    }


def automatic_backup(only_if_due=False):
    """CYCLE_LOCK 안에서 호출합니다. 별도 프로세스인 doctor와 실패 표시를 공유합니다."""
    data = RUNTIME_FILE.parent
    marker = data / "backups" / ".failed"
    try:
        if only_if_due and not jin_backup.backup_due(data):
            return None
        with ROUTINES.lock:
            doc = jin_backup.run_backup(data)
        if not doc.get("ok"):
            raise RuntimeError("backup failed")
        marker.unlink(missing_ok=True)
        return doc
    except Exception as exc:
        record_swallowed_error("backup", exc)
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
        except OSError:
            pass
        try:
            add_log("backup", "상태 자동 백업 실패", type(exc).__name__, ok=False)
        except OSError:
            say("[backup] 상태 자동 백업 실패")
        return {"ok": False}


def daily_backup_worker():
    """시작 즉시 확인하고 실행 중 루프 설정 변경도 반영합니다."""
    while not STOP.is_set():
        delay = 60
        with STATE_LOCK:
            enabled = normalize_scheduler(load_runtime().get("scheduler"))["enabled"]
        if not enabled and CYCLE_LOCK.acquire(blocking=False):
            try:
                result = automatic_backup(only_if_due=True)
                if result and not result["ok"]:
                    delay = 3600
            finally:
                CYCLE_LOCK.release()
        STOP.wait(delay)


def run_cycle(reason="auto"):
    """24시 루프 한 사이클 — 동기화 1회 + 지금 단계 점검."""
    if not CYCLE_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "cycle_running", "message": "이미 사이클이 돌고 있습니다"}
    SCHED_STATE["running"] = True
    t0 = time.time()
    # 고속 모드에서는 동기화만 자주 하고, 백업과 성공 기록은 원래 주기에 한 번만 남깁니다.
    # 1분마다 백업하면 일주일에 1만 개가 쌓입니다. 실패는 언제나 기록합니다.
    normal = fast_mode.normal_interval_sec(normalize_scheduler(load_runtime().get("scheduler")))
    QUIET_CYCLE.on = (reason == "auto" and fast_mode.read(FAST_MODE_FILE)["enabled"]
                      and FULL_CYCLE["at"] is not None and time.monotonic() - FULL_CYCLE["at"] < normal)
    add_log("loop", "24시 루프 사이클 시작 · " + ("자동" if reason == "auto" else "수동"),
            "원천 동기화 + 지금 단계 점검")
    result = {"sync": None, "stage": None}
    try:
        if _begin_sync():
            try:
                result["sync"] = do_sync(days=14, quick=False)
                SYNC_STATE["last"] = {
                    "at": now_iso(),
                    "ok": bool(result["sync"].get("ok")),
                    "fallback": bool(result["sync"].get("fallback")),
                    "message": result["sync"].get("message", ""),
                    "label": (result["sync"].get("live") or {}).get("generatedLabel", ""),
                    "watchSummary": watch_summary(result["sync"].get("watchSummary")),
                    "elapsedMs": result["sync"].get("elapsedMs", 0),
                    "by": "scheduler",
                }
            finally:
                _end_sync()
        else:
            add_log("loop", "동기화가 이미 돌고 있어 단계 점검만 합니다", "", ok=True)

        rt = load_runtime()
        sch = normalize_scheduler(rt.get("scheduler"))
        if sch["auto_stage_check"]:
            stage = compute_stage()
            result["stage"] = stage
            add_log("loop", "지금 단계 · %s단계 %s" % (stage.get("n"), stage.get("title", "")),
                    "다음 %s단계 %s" % (stage.get("nextN", ""), stage.get("nextAt", "")), ok=True)

        now = datetime.now(KST)
        sync_doc = result.get("sync") or {}
        cycle = {
            "at": now.isoformat(timespec="seconds"),
            "reason": reason,
            "ms": round((time.time() - t0) * 1000),
            "ok": bool(sync_doc.get("ok")) if sync_doc else True,
            "message": sync_doc.get("message", "") if sync_doc else "",
        }
        SCHED_STATE["last"] = cycle
        # 동기화하는 동안 화면에서 스케줄러를 끄거나 주기를 바꿨을 수 있으므로,
        # 사이클 시작 때 읽은 값이 아니라 지금 저장된 값 위에 결과만 덧붙입니다.
        with STATE_LOCK:
            latest = load_runtime()
            sch = normalize_scheduler(latest.get("scheduler"))
            sch["lastCycleAt"] = cycle["at"]
            fast = fast_mode.read(FAST_MODE_FILE)
            sch["nextAt"] = (fast_mode.next_at(now, sch, fast).isoformat(timespec="seconds")
                             if sch["enabled"] else "")
            sch["cycles"] = int(sch.get("cycles") or 0) + 1
            sch["lastCycle"] = cycle
            latest["scheduler"] = sch
            write_json(RUNTIME_FILE, latest)
        # 30분마다 도는 이 사이클에서 런타임 상태를 자동 백업합니다 (계획 12차).
        # 백업은 실패해도 사이클을 멈추지 않고 /api/health errors 에 남깁니다.
        if jin_backup is not None and not QUIET_CYCLE.on:
            result["backup"] = automatic_backup()
        add_log("loop", "24시 루프 사이클 종료", "다음 %s" % (sch["nextAt"][11:16] or "—"),
                ok=cycle["ok"], ms=cycle["ms"])
        if not QUIET_CYCLE.on:
            # 백업 · 기록까지 마친 전체 사이클만 다음 일반 주기의 기준으로 삼습니다.
            # 자동 백업에 닿기 전에 예외로 끊긴 사이클은 기준을 옮기지 않아 다음 사이클에서 다시 시도합니다.
            FULL_CYCLE["at"] = time.monotonic()
        return {"ok": cycle["ok"], "cycle": cycle, "stage": result.get("stage"),
                "scheduler": sch, "backup": result.get("backup"),
                "sync": ({k: sync_doc.get(k) for k in ("ok", "fallback", "message", "reason")}
                         if sync_doc else None)}
    finally:
        QUIET_CYCLE.on = False
        SCHED_STATE["running"] = False
        CYCLE_LOCK.release()


class CommandWorker(threading.Thread):
    """command-queue.json 의 queued 항목을 오래된 순서로 실행하는 백그라운드 스레드."""

    def __init__(self):
        super().__init__(name="jin-command-worker", daemon=True)
        self.processed = 0
        self.current = ""

    def run(self):
        say("[worker] 큐 워커 시작 · %.1f초마다 확인" % WORKER_POLL)
        while not STOP.is_set():
            did = False
            try:
                MUSE_REVIEWS.poll()
            except Exception as exc:
                record_swallowed_error("muse_review", exc)
            try:
                item = claim_next()
                if item:
                    self.current = item.get("id") or ""
                    PC.wake()
                    try:
                        finish_item(item)
                    finally:
                        self.current = ""
                        PC.wake()
                        self.processed += 1
                    did = True
            except Exception as e:                       # noqa: BLE001
                traceback.print_exc()
                record_swallowed_error("worker", e)
            if not did:
                WAKE.wait(WORKER_POLL)
                WAKE.clear()
        say("[worker] 큐 워커 종료")


class LoopScheduler(threading.Thread):
    """scheduler.nextAt 이 되면 동기화 + 단계 점검을 도는 백그라운드 스레드."""

    def __init__(self):
        super().__init__(name="jin-loop-scheduler", daemon=True)

    def run(self):
        say("[scheduler] 24시 루프 스케줄러 시작")
        while not STOP.is_set():
            try:
                self.tick()
            except Exception as e:                       # noqa: BLE001
                traceback.print_exc()
                record_swallowed_error("scheduler", e)
            STOP.wait(SCHED_POLL)
        say("[scheduler] 스케줄러 종료")

    def tick(self):
        with STATE_LOCK:
            rt = load_runtime()
            sch = normalize_scheduler(rt.get("scheduler"))
            if not sch["enabled"]:
                return
            now = datetime.now(KST)
            fast = fast_mode.read(FAST_MODE_FILE)
            interval = fast_mode.effective_interval_sec(sch, fast)
            next_at = parse_iso(sch.get("nextAt"))
            if next_at is None:
                sch["nextAt"] = (now + timedelta(seconds=interval)).isoformat(timespec="seconds")
                rt["scheduler"] = sch
                write_json(RUNTIME_FILE, rt)
                return
            # ⚡ 고속 모드가 켜져 있는데 다음 실행이 더 먼 장래로 잡혀 있으면 지금부터 짧은 간격으로 당깁니다.
            if fast.get("enabled") and next_at > now + timedelta(seconds=interval):
                sch["nextAt"] = (now + timedelta(seconds=interval)).isoformat(timespec="seconds")
                rt["scheduler"] = sch
                write_json(RUNTIME_FILE, rt)
                return
            if now < next_at:
                return
        run_cycle("auto")


WORKER = CommandWorker()
SCHEDULER = LoopScheduler()


# ── 작업방 자동 실행 ────────────────────────────────────────────────────────
def _room_run_settings():
    """'실제 AI 실행 허용' 이 꺼져 있으면 자동 실행도 CLI 를 부르지 않습니다."""
    settings = load_runtime()["settings"]
    return {"allow": settings.get("allowLiveCli") is True, "timeout": settings.get("cliTimeoutSec"),
            "stall": settings.get("cliStallMin"), "museModel": settings.get("museModel", "")}


MUSE_REVIEWS = muse_review.Reviews(DATA, HEAVY, _room_run_settings, write_json)


def _room_run_called(account):
    """자동 실행으로 CLI 를 부를 때도 그 계정을 맡은 팀의 오늘 호출 수를 올립니다(사용률 추정)."""
    PC.wake()
    accounts = load_runtime()["settings"].get("agentAccounts")
    for t in team_roster():
        if ai_runner.account_for(t["id"], t["who"], accounts) == account:
            bump_team(t["id"])
            return


def _room_run_log(message, detail="", ok=True, ms=None):
    add_log("rooms", message, detail, ok=ok, ms=ms)


RUNNER = None
if rooms_runner is not None and ROOMS is not None:
    RUNNER = rooms_runner.RoomRunner(ROOMS, _room_run_settings, ROOMS_WORK,
                                     log=_room_run_log, on_call=_room_run_called, heavy=HEAVY)


def rooms_auto_view():
    """작업방 화면에 보여 줄 자동 실행 상태 — 스위치 · 지금 실행 중인 단계 · 에이전트 준비(경로 없이)."""
    allowed = load_runtime()["settings"].get("allowLiveCli") is True
    if RUNNER is None or not RUNNER.started:
        return {"available": False, "allowed": allowed, "busy": None, "agents": {}}
    return {"available": True, "allowed": allowed, **RUNNER.view()}


def rooms_for_others(doc):
    """다른 기기(휴대폰 보기 · 같은 와이파이)에 보낼 작업방 목록 — 이 PC 에서만 다루는 방(pcOnly)은 뺍니다.

    휴대폰 공기계 답장 초안 방은 요청 글에 손님이 보낸 글이 들어 있어서, 텔레그램에서와 마찬가지로 없는 방처럼 둡니다."""
    shown = [r for r in doc.get("rooms", []) if not r.get("pcOnly")]
    hidden = {r["id"] for r in doc.get("rooms", []) if r.get("pcOnly")}
    return dict(doc, rooms=shown,
                cards=[c for c in doc.get("cards", []) if c.get("roomId") not in hidden],
                pendingApprovals=sum(1 for r in shown if r.get("needsApproval")),
                waiting=sum(1 for r in shown if r.get("waiting")))


def rooms_auto_for_others(auto):
    """다른 기기에는 이 PC 에서만 다루는 방이 자동 실행 중인 것도 알리지 않습니다."""
    busy = auto.get("busy")
    if busy and ROOMS is not None and ROOMS.pc_only(busy.get("room")):
        return dict(auto, busy=None)
    return auto


def rooms_wake():
    """작업방이 바뀌었을 때 자동 실행이 기다리지 않고 바로 보게 합니다."""
    if RUNNER is not None:
        RUNNER.wake()


def routine_room_status(room_id):
    try:
        return ROOMS.detail(room_id)["status"]
    except rooms.RoomError as e:
        if e.code == "not_found":
            return "stopped"
        raise


ROUTINES = routines.Routines(
    DATA / "routines.local.json", DATA / "routine-state.local.json",
    settings=lambda: load_runtime()["settings"], wake_pc=lambda: PC.wake(), heavy=HEAVY,
    create_room=lambda *args, **kwargs: ROOMS.create_room(*args, **kwargs),
    room_status=routine_room_status, wake_rooms=lambda: rooms_wake(),
    save_run=lambda doc: ai_runner.save_run(doc),
    error=record_swallowed_error, log=lambda msg: add_log("routines", msg, ok=False), stop=STOP,
)


if TELEGRAM is not None:
    # 휴대폰에서 새 작업방을 만들 때 [자동 실행으로 만들기] 를 보여 줄지 — 지금 쓸 수 있을 때만 보여 줍니다.
    TELEGRAM.auto_state = rooms_auto_view


def pc_working():
    # 명령 AI는 finish_item 안에서, 작업방 AI는 busy가 설정된 동안 실행됩니다.
    return bool(WORKER.current or ROUTINES.busy.is_set() or (RUNNER and RUNNER.busy) or SYNC_STATE["running"])


PC = keepawake.Monitor(DATA / "keepawake.local.json", pc_working, add_log)


# ── 동기화 ──────────────────────────────────────────────────────────────────
def _begin_sync():
    if not SYNC_LOCK.acquire(blocking=False):
        return False
    SYNC_STATE.update(running=True, startedAt=now_iso())
    PC.wake()
    return True


def _end_sync():
    SYNC_STATE["running"] = False
    SYNC_LOCK.release()
    PC.wake()


def worker_sync(*args, **kwargs):
    if not _begin_sync():
        return {"ok": False, "reason": "busy"}
    try:
        return do_sync(*args, **kwargs)
    finally:
        _end_sync()


def briefing_sync(timeout):
    """브리핑만 기다림을 끝내고, 실행 중인 작업의 잠금은 작업자가 끝날 때 풉니다."""
    deadline = time.monotonic() + timeout
    result = {}

    def run():
        try:
            result.update(worker_sync(quick=False, deadline=deadline))
        except Exception as exc:
            record_swallowed_error("briefing.sync", exc)
            result.update(ok=False, reason="failed")

    worker = threading.Thread(target=run, name="jin-briefing-sync", daemon=True)
    worker.start()
    worker.join(max(0, deadline - time.monotonic()))
    if worker.is_alive() or time.monotonic() >= deadline:
        return {"ok": False, "reason": "timeout"}
    return result


def do_sync(days=14, quick=False, deadline=None):
    """원천 수집 → LIVE 상태 생성. 실패해도 기존 live-state.json 은 그대로 둡니다."""
    started = time.time()
    steps = []

    if not quick:
        add_log("sync", "원천 수집 시작", "collect_live_sources.py --days %d" % days)
        ok, out, err, ms = run_cmd(
            [sys.executable, str(SCRIPTS / "collect_live_sources.py"), "--out", "sources", "--days", str(days)],
            timeout=300 if deadline is None else min(300, max(0, deadline - time.monotonic())))
        steps.append({"step": "collect", "ok": ok, "ms": ms, "out": tail(out, 400), "err": tail(err, 400)})
        saved = len([l for l in out.splitlines() if l.strip().startswith("saved")])
        failed = len([l for l in out.splitlines() if l.strip().startswith("!")])
        detail = ("원천 %d개 저장" % saved) if saved else ""
        if failed:
            detail = (detail + " · " if detail else "") + "건너뜀 %d개" % failed
        add_log("sync", "원천 수집 " + (("일부 건너뜀" if failed else "완료") if ok else "실패"),
                detail or tail(out, 120) or tail(err, 120), ok=ok, ms=ms)
        if not ok:
            # 수집기 자체가 실패하면(예외 · 시간 초과) 반쯤 쓴 원천으로 화면을 다시 만들지 않습니다.
            return {"ok": False, "fallback": True, "reason": "collection_failed",
                    "message": "원천 수집을 끝내지 못해 기존 LIVE 데이터를 그대로 둡니다",
                    "steps": steps, "sources": sources_summary(), "live": live_meta(),
                    "elapsedMs": round((time.time() - started) * 1000)}

    found = sources_summary()
    if not found:
        # 원천이 하나도 없으면 다시 만들지 않습니다 — 화면 데이터를 나쁘게 덮어쓰지 않으려는 안전장치.
        msg = "원천 자료(sources/)가 없어 기존 LIVE 데이터를 그대로 둡니다"
        add_log("sync", "동기화 건너뜀 · 안전 폴백", msg, ok=True, ms=round((time.time() - started) * 1000))
        return {
            "ok": True,
            "fallback": True,
            "reason": "sources_missing",
            "message": msg,
            "steps": steps,
            "sources": [],
            "live": live_meta(),
            "elapsedMs": round((time.time() - started) * 1000),
        }

    add_log("sync", "LIVE 상태 생성 시작", "build_live_state.py → data/live-state.local.json")
    try:
        if LIVE_NEXT.exists():
            LIVE_NEXT.unlink()
    except OSError:
        pass
    ok, out, err, ms = run_cmd(
        [sys.executable, str(SCRIPTS / "build_live_state.py"),
         "--sources", "sources", "--out", str(LIVE_NEXT.relative_to(ROOT)), "--local"],
        timeout=180 if deadline is None else max(0, deadline - time.monotonic()))
    steps.append({"step": "build", "ok": ok, "ms": ms, "out": tail(out, 400), "err": tail(err, 400)})

    if not ok:
        try:
            if LIVE_NEXT.exists():
                LIVE_NEXT.unlink()
        except OSError:
            pass
        msg = "LIVE 상태 생성에 실패해 기존 파일을 그대로 둡니다"
        add_log("sync", "동기화 실패 · 안전 폴백", tail(err, 400) or tail(out, 400) or msg, ok=False, ms=ms)
        return {
            "ok": False,
            "fallback": True,
            "reason": "build_failed",
            "message": msg,
            "steps": steps,
            "sources": found,
            "live": live_meta(),
            "elapsedMs": round((time.time() - started) * 1000),
        }

    # 새 파일 검증 — 형식이 어긋나면 바꿔치기하지 않습니다.
    new_doc = read_json(LIVE_NEXT, None)
    if not isinstance(new_doc, dict) or not all(k in new_doc for k in ("loops", "teams", "settings")):
        try:
            LIVE_NEXT.unlink()
        except OSError:
            pass
        msg = "새 LIVE 파일의 형식이 맞지 않아 기존 파일을 그대로 둡니다"
        add_log("sync", "동기화 중단 · 형식 오류", msg, ok=False, ms=ms)
        return {
            "ok": False,
            "fallback": True,
            "reason": "invalid_state",
            "message": msg,
            "steps": steps,
            "sources": found,
            "live": live_meta(),
            "elapsedMs": round((time.time() - started) * 1000),
        }

    # 원천이 일부만 모였을 때(예: 깃허브 조회만 실패) 결과물이 크게 줄어든 새 파일로
    # 대표님이 보던 화면을 덮어쓰지 않습니다. 24시 자동 루프가 이 길로 자주 지나갑니다.
    # PR 카드만 셉니다. 예전 파일에 있던 홍보 · 안내문 카드는 이제 만들지 않으므로 비교에서 뺍니다.
    prev = read_json(live_file(), {}) or {}

    github = (new_doc.get("live") or {}).get("github") or {}
    github_failed = github.get("allFailed") is True

    def pr_cards(doc):
        return sum(1 for o in (doc.get("outputs") or []) if isinstance(o, dict) and o.get("type") == "pr")
    try:
        prev_outputs = pr_cards(prev)
        new_outputs = pr_cards(new_doc)
    except Exception as e:                                    # noqa: BLE001
        record_swallowed_error("do_sync.pr_cards", e)
        prev_outputs = new_outputs = 0
    gap = prev_outputs >= 4 and new_outputs < max(1, int(prev_outputs * 0.4))
    if github_failed and prev.get("live"):
        # 원천 캐시가 직전 LIVE보다 오래됐을 수 있어 실패 표시만 갱신합니다.
        old = prev["live"]
        previous_github = old.get("github") or {}
        previous_github.setdefault("observedAt", old.get("generatedAt", ""))
        previous_github.update(allFailed=True, failedRepos=github.get("failedRepos", []))
        old["github"] = previous_github
        write_json(LIVE_NEXT, prev)
    elif gap:
        try:
            LIVE_NEXT.unlink()
        except OSError:
            pass
        msg = "원천이 일부만 모여(PR 카드 %d→%d) 기존 LIVE 를 그대로 둡니다" % (prev_outputs, new_outputs)
        add_log("sync", "동기화 보류 · 원천 부족 안전 폴백", msg, ok=True, ms=ms)
        return {
            "ok": True,
            "fallback": True,
            "reason": "source_gap",
            "message": msg,
            "steps": steps,
            "sources": found,
            "live": live_meta(),
            "elapsedMs": round((time.time() - started) * 1000),
        }

    if deadline is not None and time.monotonic() >= deadline:
        LIVE_NEXT.unlink(missing_ok=True)
        return {"ok": False, "reason": "timeout"}
    os.replace(LIVE_NEXT, LIVE_FILE)
    if github_failed:
        msg = "GitHub PR 조회 전부 실패 · 지난 자료 유지"
        add_log("sync", msg, "", ok=False, ms=ms)
        return {"ok": False, "reason": "github_failed", "message": msg, "steps": steps,
                "sources": found, "live": live_meta(), "elapsedMs": round((time.time() - started) * 1000)}
    watch = {"events": [], "count": 0}
    if ROOMS and (SOURCES / "github.json").is_file():
        try:
            with (SOURCES / "github.json").open(encoding="utf-8") as source:
                watch = ROOMS.watch_prs(json.load(source))
        except Exception as exc:                            # noqa: BLE001
            record_swallowed_error("do_sync.watch_prs", exc)
            watch["error"] = type(exc).__name__
            add_log("rooms", "연결 PR 감시 실패", watch["error"], ok=False)
    meta = live_meta()
    label = meta.get("generatedLabel") or hhmm()
    add_log("sync", "동기화 완료 · " + label,
            "결과물 %s · 루프 %s일" % (
                (meta.get("counts") or {}).get("outputs", 0),
                (meta.get("counts") or {}).get("loops", 0)),
            ok=True, ms=round((time.time() - started) * 1000))
    return {
        "ok": True,
        "fallback": False,
        "message": "최신 데이터로 동기화했어요",
        "watchSummary": watch,
        "steps": steps,
        "sources": found,
        "live": meta,
        "elapsedMs": round((time.time() - started) * 1000),
    }


# ── HTTP ────────────────────────────────────────────────────────────────────
MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
}


# ── 휴대폰 보기 (같은 와이파이의 휴대폰에서 화면 보기 · 보기 전용) ──────────────
def lan_addresses():
    """이 PC 가 집 · 사무실 와이파이에서 쓰는 IPv4 주소 목록 (사설 주소만, 중복 없이)."""
    found = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("192.0.2.1", 9))                 # 아무것도 보내지 않습니다 — 나가는 길의 내 주소만 봅니다
            found.append(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        pass
    try:
        found.extend(socket.gethostbyname_ex(socket.gethostname())[2])
    except (OSError, UnicodeError):
        pass
    out = []
    for raw in found:
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if ip.version != 4 or not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            continue
        if raw not in out:
            out.append(raw)
    return out


def phone_host_ok(value, port):
    """휴대폰 보기 문의 Host 머리글 확인 — '숫자 주소:포트' 이거나 이 PC 이름이어야 합니다.

    남의 도메인 이름을 이 PC 주소로 돌려 화면 데이터를 읽는 일(DNS 리바인딩)을 막습니다.
    숫자 주소(IPv4)는 다른 곳으로 돌릴 수 없으므로 그대로 받습니다."""
    name, sep, tail = str(value).rpartition(":")
    if not sep or not name or tail != str(port):
        return False
    try:
        return ipaddress.ip_address(name).version == 4
    except ValueError:
        pass
    pc = (socket.gethostname() or "").lower()
    return name.lower() == "localhost" or (bool(pc) and name.lower() in (pc, pc + ".local"))


def phone_fixed():
    """서버를 처음부터 와이파이에 열어 시작했는가(--host 0.0.0.0 등) — 그때는 문을 따로 열지 않습니다."""
    return BOUND_HOST not in ("127.0.0.1", "localhost")


def phone_door_open():
    """휴대폰 보기 문을 엽니다. 이미 열려 있으면 그대로 둡니다. 열렸으면 True."""
    with PHONE_LOCK:
        if PHONE_DOOR["httpd"] is not None:
            return True
        for n in range(1, PHONE_PORT_TRIES + 1):
            port = BOUND_PORT + n
            if port > 65535:
                break
            try:
                httpd = PhoneServer(("0.0.0.0", port), PhoneHandler)
            except OSError:
                continue
            threading.Thread(target=httpd.serve_forever, name="jin-phone-door", daemon=True).start()
            PHONE_DOOR.update(httpd=httpd, port=port, error="", ips=[], ipsAt=0.0)
            return True
        PHONE_DOOR.update(httpd=None, port=0, ips=[], ipsAt=0.0,
                          error="휴대폰 보기용 포트(%d~%d)를 열지 못했습니다"
                                % (BOUND_PORT + 1, BOUND_PORT + PHONE_PORT_TRIES))
        return False


def phone_door_close():
    """휴대폰 보기 문을 닫습니다. 이미 이어져 있던 연결도 다음 요청부터 거절합니다(_phone_check)."""
    with PHONE_LOCK:
        httpd = PHONE_DOOR["httpd"]
        PHONE_DOOR.update(httpd=None, port=0, error="", ips=[], ipsAt=0.0)
    if httpd is not None:
        httpd.shutdown()
        httpd.server_close()


def phone_view_doc():
    """휴대폰 보기 상태 — 이 PC 화면이 스위치와 휴대폰에 넣을 주소를 그릴 때 씁니다."""
    fixed = phone_fixed()
    with PHONE_LOCK:
        on = fixed or PHONE_DOOR["httpd"] is not None
        port = BOUND_PORT if fixed else PHONE_DOOR["port"]
        error = "" if fixed else PHONE_DOOR["error"]
        if on and time.time() - PHONE_DOOR["ipsAt"] > 30:
            PHONE_DOOR.update(ips=lan_addresses(), ipsAt=time.time())
        ips = list(PHONE_DOOR["ips"]) if on else []
    return {"on": on, "fixed": fixed, "port": port if on else 0,
            "addresses": ["http://%s:%d/" % (ip, port) for ip in ips],
            "error": error}


class Handler(ResponseMixin, BaseHTTPRequestHandler):
    server_version = "JinLocalBackend/" + SERVER_VERSION
    protocol_version = "HTTP/1.1"
    phone_door = False                                  # 휴대폰 보기 문(PhoneHandler)만 True

    # 로그를 우리 형식으로 짧게
    def log_message(self, fmt, *args):                  # noqa: A003
        # pythonw(창 없는 실행 · 시작 프로그램)에서는 sys.stderr 가 None 이라 그대로 쓰면
        # 응답을 보내기 전에 오류가 나서 연결이 끊깁니다.
        if QUIET or sys.stderr is None:
            return
        sys.stderr.write("  · %s %s\n" % (self.address_string(), fmt % args))

    def _local_guard(self, method, path):
        """127.0.0.1 에 묶인 서버는 이 PC 의 Jin 화면에서 온 요청만 받습니다.
        막히면 (상태 코드, 오류 코드, 메시지) 를, 괜찮으면 None 을 돌려줍니다."""
        if self.phone_door:
            return self._phone_check(path)
        if self.server.server_address[0] != "127.0.0.1":
            return None
        return self._screen_check(method, path)

    def _phone_check(self, path):
        """휴대폰 보기 문으로 온 요청 확인 — 문이 열려 있고, 주소창에 넣은 주소가 이 PC 의 것이어야 합니다."""
        if PHONE_DOOR["httpd"] is not self.server:
            # 스위치를 끈 뒤에도 이어져 있던 연결(keep-alive)이 계속 읽지 못하게 합니다.
            return 403, "phone_view_off", "휴대폰 보기가 꺼져 있습니다. PC의 Jin 화면에서 켜 주세요"
        port = self.server.server_address[1]
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        fetch_sites = self.headers.get_all("Sec-Fetch-Site", [])
        if (len(hosts) != 1
                or not phone_host_ok(hosts[0], port)
                or (origins and origins != ["http://" + hosts[0]])
                or (path.startswith("/api/") and fetch_sites
                    and fetch_sites not in (["same-origin"], ["none"]))):
            return 403, "phone_origin_required", "PC의 Jin 화면이 알려 준 휴대폰 주소로 열어 주세요"
        return None

    def _is_this_pc(self, method, path):
        """'이 PC 화면에서만' 인 API 가 보는 값 — 서버를 와이파이에 열어도(--host 0.0.0.0) 기준이 같습니다.

        보낸 곳이 이 PC 자신(루프백 주소)이고 _screen_check 를 통과해야 합니다.
        같은 와이파이의 다른 기기는 루프백으로 들어올 수 없으므로, 텔레그램 연결 코드 · 계정 사용량 ·
        작업방과 설정 바꾸기는 와이파이에 열어도 이 PC 화면에서만 됩니다.
        휴대폰 보기 문으로 온 요청은 어디서 왔든 '다른 기기' 로 다룹니다(보기 전용)."""
        if self.phone_door:
            return False
        peer = getattr(self, "client_address", None) or ("",)
        return is_loopback_peer(peer[0]) and self._screen_check(method, path) is None

    def _screen_check(self, method, path):
        """이 PC 의 Jin 화면(주소창이 127.0.0.1 · localhost)에서 온 요청인지 요청 머리글로 확인합니다.

        다른 웹사이트가 브라우저를 시켜 /api/* 를 부르거나(CSRF), 남의 도메인 이름을
        127.0.0.1 로 돌려 화면 데이터를 읽는 일(DNS 리바인딩)을 막습니다.
        막히면 (상태 코드, 오류 코드, 메시지) 를, 괜찮으면 None 을 돌려줍니다."""
        port = self.server.server_address[1]
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        fetch_sites = self.headers.get_all("Sec-Fetch-Site", [])
        if (len(hosts) != 1
                or hosts[0] not in ("127.0.0.1:%d" % port, "localhost:%d" % port)
                or (origins and origins != ["http://" + hosts[0]])
                or (path.startswith("/api/") and fetch_sites
                    and fetch_sites not in (["same-origin"], ["none"]))):
            return 403, "local_origin_required", "Jin 로컬 화면에서만 연결할 수 있습니다"
        if method == "POST":
            ctype = self.headers.get("Content-Type")
            # 본문이 있으면 JSON 이어야 합니다 — 폼 · text/plain 처럼 사전 확인 없이 보낼 수 있는 요청을 막습니다.
            if (ctype is not None or self._raw) and self.headers.get_content_type() != "application/json":
                return 415, "json_required", "JSON 요청만 받습니다"
        return None

    # ── 라우팅 ──
    def do_GET(self):
        try:
            self._route("GET")
        except Exception as e:                           # noqa: BLE001
            traceback.print_exc()
            record_swallowed_error("http_get", e)
            self._err(500, "server_error", "서버에서 예상하지 못한 오류가 났습니다")

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        try:
            self._route("POST")
        except ValueError as e:
            self._err(400, "invalid_body", str(e))
        except Exception as e:                           # noqa: BLE001
            traceback.print_exc()
            record_swallowed_error("http_post", e)
            self._err(500, "server_error", "서버에서 예상하지 못한 오류가 났습니다")

    def do_PUT(self):
        self._route_unsupported("PUT")

    def do_DELETE(self):
        self._route_unsupported("DELETE")

    def do_PATCH(self):
        self._route_unsupported("PATCH")

    def do_OPTIONS(self):
        self._route_unsupported("OPTIONS")

    def _route_unsupported(self, method):
        """GET · HEAD · POST 외의 요청 방식 — 본문을 읽지 않고 405 로 거절합니다(연결은 끊습니다)."""
        try:
            self._route(method)
        except Exception as e:                           # noqa: BLE001
            traceback.print_exc()
            record_swallowed_error("http_" + method.lower(), e)
            self._err(500, "server_error", "서버에서 예상하지 못한 오류가 났습니다")

    def _route(self, method):
        parts = urlsplit(self.path)
        path = unquote(parts.path)
        query = parse_qs(parts.query)

        self._raw = None
        if method == "POST":
            # 핸들러가 본문을 읽지 않는 경로(/cancel · /retry · /sync)도 있으므로
            # 여기서 한 번 받아 두지 않으면 keep-alive 연결이 어긋납니다.
            try:
                self._read_body()
            except ValueError as e:
                self.close_connection = True
                return self._err(400, "invalid_body", str(e), {"Connection": "close"})

        blocked = self._local_guard(method, path)
        if blocked:
            self.close_connection = True
            return self._err(*blocked)
        if method not in ("GET", "HEAD", "POST"):
            # PUT · DELETE · PATCH · OPTIONS 는 받지 않습니다 — 본문을 읽지 않고 연결을 끊어
            # 남은 본문이 다음 요청(keep-alive)을 망치지 않게 합니다.
            self.close_connection = True
            return self._err(405, "method_not_allowed", "GET 또는 POST 로 불러 주세요")
        self._this_pc = self._is_this_pc(method, path)
        if method == "POST" and not self._this_pc:
            # 다른 기기(같은 와이파이의 휴대폰 등)는 보기만 됩니다 — 지시 · 승인 · 설정 · 동기화까지 전부.
            return self._err(403, "local_only",
                             "바꾸는 일은 이 PC의 Jin 화면에서만 할 수 있습니다. 다른 기기에서는 보기만 됩니다")

        if path in ("/atlas/", "/api/atlas/status", "/api/atlas/rebuild"):
            if not self._this_pc or self.client_address[0] != "127.0.0.1":
                return self._err(403, "local_only", "코드 지도는 PC에서만 볼 수 있어요")
            if path == "/api/atlas/status" and method == "GET":
                return self._json(dict(ok=True, **atlas_map.status(ROOT)))
            if path == "/api/atlas/rebuild" and method == "POST":
                info = atlas_map.rebuild(ROOT)
                return self._json(dict(ok=not info["reason"], **info))
            if path == "/atlas/" and method == "GET":
                try:
                    page = (ROOT / "data/atlas/atlas.html").read_bytes()
                except OSError:
                    return self._err(404, "not_found", "코드 지도가 없습니다")
                return self._send(200, page, "text/html; charset=utf-8", {
                    "Content-Security-Policy": "sandbox allow-scripts; frame-ancestors 'none'; connect-src 'none'",
                    "Referrer-Policy": "no-referrer"})
            return self._err(405, "method", "허용되지 않은 요청입니다")
        if path == "/api/muse-review" and method == "GET":
            return self._json(MUSE_REVIEWS.view(self._this_pc))
        if path == "/api/muse-review/settings" and method == "POST":
            MUSE_REVIEWS.update(self._body())
            return self._json(MUSE_REVIEWS.view(True))
        if path == "/api/phone-view":
            return self._api_phone_view(method)
        if path == "/api/account-usage" and method == "GET":
            if not self._this_pc:
                return self._err(403, "local_only", "계정 사용량은 이 PC의 Jin 화면에서만 볼 수 있습니다")
            refresh = (query.get("refresh") or [""])[0] == "1"
            report = account_usage(DATA / "t3.json", live=USAGE_LIVE, refresh=refresh)
            if ai_runner:
                report["claudeApi"] = ai_runner.claude_meter.summary()
                muse = ai_runner.resolve_agent("muse", wait=False)
                status = "로그인 필요" if muse["reason"] == ai_runner.MUSE_LOGIN else muse["reason"] or "로그인됨"
                report["accounts"].append({"provider": "muse", "label": "뮤즈", "status": status,
                                           "windows": [], "usedPct": None})
            return self._json(report)
        if path == "/api/manmul-folder" and method == "POST":
            return self._save_manmul_folder()
        if path == "/api/manmul" and method == "GET":
            return self._json(manmul_board.snapshot(
                DATA, rooms.AGENT_NAME if rooms else {}, local=self._this_pc))

        if path == "/api/claude-api-key":
            return self._api_claude_api_key(method, parts)
        if path == "/api/health":
            return self._api_health()
        if path == "/api/keepawake" and method == "GET":
            return self._json(PC.status)
        if path == "/api/sync" and method == "POST":
            return self._api_sync(query)
        if path == "/api/sync":
            return self._err(405, "method_not_allowed", "POST 로 불러 주세요")
        if path == "/api/routines" and method == "GET":
            return self._json(ROUTINES.view(read_only=_WORKER_LOCK is None))
        if method == "POST":
            routine_action = re.fullmatch(r"/api/routines/([^/]+)/(toggle|run-now)", path)
            if routine_action:
                return self._api_routine_action(*routine_action.groups())
        if path == "/api/runtime":
            return self._api_runtime(method)
        if path == "/api/live-agents" and method == "POST":
            return self._api_live_agents()
        if path == "/api/agent-settings":
            return self._api_agent_settings(method)
        if path == "/api/actions/revisions" and method == "POST":
            if not self._this_pc:
                return self._err(403, "local_only", "이 PC에서만 가능합니다")
            try:
                return self._json({"ok":True, "items": revise_commands(self._body())})
            except (ValueError, TypeError, KeyError) as exc:
                return self._err(400, "bad_revision", str(exc))
        if path == "/api/actions/command" and method == "POST":
            return self._api_command()
        if path.startswith("/api/actions/command/") and method == "POST":
            return self._api_command_action(path)
        if path.startswith("/api/actions/command/") and method == "GET":
            return self._api_command_get(path)
        if path == "/api/actions/decision" and method == "POST":
            return self._api_decision()
        if path == "/api/queue":
            return self._api_queue()
        if path == "/api/runs":
            return self._api_runs(query)
        if path.startswith("/api/runs/"):
            return self._api_run_detail(path)
        if path == "/api/scheduler":
            return self._api_scheduler(method)
        if path == "/api/fast-mode":
            return self._api_fast_mode(method)
        if path == "/api/doctor":
            return self._api_doctor()
        if path == "/api/logs":
            return self._api_logs(query)
        if path == "/api/telegram":
            return self._api_telegram(method)
        if path == "/api/droidpod":
            return self._api_droidpod(method)
        if path == "/api/pickle-drive":
            return self._api_pickle_drive(method)
        if path == "/api/watchdog":
            return self._api_watchdog(method)
        if path == "/api/briefing":
            return self._api_briefing(method)
        if path in ("/api/convert", "/api/convert/status", "/api/convert/settings"):
            if not self._this_pc:
                return self._err(403, "local_only", "첨부는 이 PC에서만 사용할 수 있습니다")
            if path == "/api/convert/status" and method == "GET":
                return self._json({"ok": True, **doc_convert.status(), "attachRoots": doc_convert.roots()})
            if method != "POST" or path == "/api/convert/status":
                return self._err(405, "method_not_allowed", "요청 방식을 확인하세요")
            try:
                body = self._body()
                if path == "/api/convert/settings":
                    roots = doc_convert.validate_roots(body.get("attachRoots"))
                    with STATE_LOCK:
                        write_json(DATA / "attach.local.json", {"attachRoots": roots})
                    return self._json({"ok": True, "attachRoots": roots})
                doc = doc_convert.convert(body.get("path"))
                if not doc["ok"]:
                    return self._err(400, "bad_attachment", doc["reason"])
                doc["preview"] = doc.pop("text")[:2000]
                return self._json(doc)
            except ValueError as exc:
                return self._err(400, "bad_attachment", str(exc))
        if path == "/api/rooms" or path.startswith("/api/rooms/") or path == "/api/cards" or path.startswith("/api/cards/"):
            return self._api_rooms(method, path)
        if path.startswith("/api/"):
            return self._err(404, "not_found", "없는 API 입니다: " + path)

        if method != "GET" and method != "HEAD":
            return self._err(405, "method_not_allowed", "정적 파일은 GET 만 됩니다")
        return self._static(path)

    # ── API ──
    def _api_routine_action(self, rid, action):
        try:
            body = self._body()
        except ValueError:
            return self._err(400, "invalid_body", "JSON 객체를 보내 주세요")
        if _WORKER_LOCK is None:
            return self._err(409, "no_worker", "큐를 맡은 허브에서만 예약을 변경하거나 실행할 수 있습니다")
        try:
            if action == "toggle":
                if "enabled" in body and type(body["enabled"]) is not bool:
                    return self._err(400, "invalid_body", "enabled는 true 또는 false여야 합니다")
                return self._json(dict(ok=True, id=rid, enabled=ROUTINES.toggle(rid, body.get("enabled"))))
            if "retry" in body and not isinstance(body["retry"], dict):
                return self._err(400, "invalid_body", "재실행할 기록을 확인해 주세요")
            record = ROUTINES.run_now(rid, retry=body.get("retry"))
            return self._json(dict(ok=True, id=rid, manual=True, record=record))
        except routines.StaleRetry:
            return self._err(409, "stale_retry", "실행 기록이나 설정이 바뀌었습니다. 최신 결과를 확인하세요")
        except routines.UnknownRoutine:
            return self._err(404, "not_found", "없는 반복 예약입니다")
        except routines.DisplayOnly:
            return self._err(409, "display_only", "표시 전용 항목은 실행할 수 없습니다")
        except routines.AlreadyRunning:
            return self._err(409, "running", "앞 실행이 아직 돌고 있습니다")
        except Exception as e:
            record_swallowed_error("routines.api", RuntimeError(type(e).__name__))
            return self._err(500, "server_error", "반복 예약을 처리하지 못했습니다")


    def _api_claude_api_key(self, method, parts):
        headers = {"Referrer-Policy": "no-referrer"}
        if (not self._this_pc or self.server.server_address[0] != "127.0.0.1"
                or parts.query):
            return self._err(403, "local_only", "이 PC의 Jin 화면에서만 등록할 수 있습니다")
        if method == "GET":
            return self._send(200, claude_key_form.PAGE.encode("utf-8"), "text/html; charset=utf-8",
                              {**headers, "Content-Security-Policy": claude_key_form.CSP})
        if (self.headers.get_all("Origin", []) != ["http://" + self.headers.get("Host", "")]
                or self.headers.get_all("Sec-Fetch-Site", []) != ["same-origin"]
                or self.headers.get_content_type() != "application/json"):
            return self._err(403, "local_only", "Jin의 키 등록 화면에서 다시 시도해 주세요")
        try:
            if not self._raw or len(self._raw) > 2048:
                return self._err(400, "invalid_key", "키 형식을 확인해 주세요")
            data = self._body()
            key = data.get("key")
            if set(data) != {"key"} or not isinstance(key, str) or not ai_runner.claude_api_credential.valid_api_key(key):
                return self._err(400, "invalid_key", "키 형식을 확인해 주세요")
            with STATE_LOCK:
                store = ai_runner.claude_api_credential
                if store.is_registered():
                    return self._err(409, "already_registered", "이미 등록된 키가 있습니다")
                if not store._save(key):
                    return self._err(503, "save_failed", "Windows 자격 증명에 저장하지 못했습니다")
            return self._send(200, b'{"ok":true}', "application/json; charset=utf-8", headers)
        except (ValueError, TypeError, AttributeError, OSError):
            return self._err(400, "invalid_key", "키를 등록하지 못했습니다")
        finally:
            self._raw = None

    def _api_phone_view(self, method):
        """휴대폰 보기 스위치 — 보기도 바꾸기도 이 PC 의 Jin 화면에서만 됩니다."""
        if not self._this_pc:
            return self._err(403, "local_only", "휴대폰 보기는 이 PC의 Jin 화면에서만 켜고 끌 수 있습니다")
        if method == "POST":
            want = self._body().get("on")
            if type(want) is not bool:
                return self._err(400, "bad_setting", "on 값은 true 또는 false 여야 합니다")
            if phone_fixed():
                return self._err(409, "phone_view_fixed",
                                 "서버를 와이파이에 열어 시작했습니다(--host). 휴대폰 보기는 서버를 끄기 전까지 켜져 있습니다",
                                 phone_view_state())
            opened = phone_door_open() if want else False
            if not want:
                phone_door_close()
            with STATE_LOCK:
                rt = load_runtime()
                rt["settings"]["phoneView"] = opened
                write_json(RUNTIME_FILE, rt)
            doc = phone_view_doc()
            if want and not opened:
                add_log("settings", "대표 설정 · 휴대폰 보기를 켜지 못함", doc["error"], ok=False)
                return self._err(503, "phone_door_failed", doc["error"], phone_view_state())
            add_log("settings", "대표 설정 · 휴대폰 보기 " + ("켜짐" if opened else "꺼짐"),
                    " · ".join(doc["addresses"]))
            return self._json({"ok": True, **doc})
        return self._json({"ok": True, **phone_view_doc()})

    def _api_health(self):
        rt = load_runtime()
        q = queue_doc()
        logs = read_json(LOGS_FILE, {"logs": []}).get("logs") or []
        meta = live_meta()
        this_pc = getattr(self, "_this_pc", True)
        self._json({
            "ok": True,
            "mode": MODE,
            "viewOnly": not this_pc,                    # 다른 기기(휴대폰)에서는 보기만 됩니다
            "phoneView": phone_view_doc() if this_pc else None,
            "manmulFolder": str(manmul_paths.folder(DATA)) if this_pc else None,
            "server": SERVER_NAME,
            "version": SERVER_VERSION,
            "python": sys.version.split()[0],
            "host": socket.gethostname(),
            "port": self.server.server_address[1],
            "startedAt": STARTED_AT.isoformat(timespec="seconds"),
            "uptimeSec": int((datetime.now(KST) - STARTED_AT).total_seconds()),
            "syncing": SYNC_STATE["running"],
            "pc": PC.pc,
            "lastSync": SYNC_STATE["last"],
            "live": meta,
            "counts": {
                "queue": len(q.get("items") or []),
                "orders": len(rt["orders"]),
                "decisions": len(rt["decisions"]),
                "logs": len(logs),
            },
            "heavy": HEAVY.snapshot(),
            "queue": queue_stats(q.get("items") or []),
            "loop": {"rules": rt.get("loop_rules") or loop_rules_default(),
                     "paused": len([1 for ev in list(PAUSE_EVENTS.values()) if ev.is_set()])},
            "ai": {"engine": AI_ENGINE,
                    "allowLiveCli": rt["settings"].get("allowLiveCli") is True,
                    "runs": len(list(AI_RUNS_DIR.glob("*.json"))) if AI_RUNS_DIR.is_dir() else 0,
                    **agent_settings_view(rt["settings"])},
            "pickleDrive": (PICKLE_DRIVE.status(show_folder=this_pc) if PICKLE_DRIVE is not None else None),
            "watchdog": (WATCHDOG.status() if WATCHDOG is not None else None),
            "briefing": (BRIEFING.status() if BRIEFING is not None else None),
            "briefingDisabledBy": company_config.briefing_disabled_by(),
            "worker": {"alive": WORKER.is_alive(), "processed": WORKER.processed,
                       "current": WORKER.current or ("routine" if ROUTINES.busy.is_set() else ""), "pollSec": WORKER_POLL},
            "scheduler": {"enabled": bool((rt.get("scheduler") or {}).get("enabled")),
                          "nextAt": (rt.get("scheduler") or {}).get("nextAt", ""),
                          "running": SCHED_STATE["running"],
                          "intervalMin": (rt.get("scheduler") or {}).get("sync_interval_min")},
            # 최근 24시간 조용히 삼켜진 예외 요약 — 휴대폰 보기에는 recent 목록을 빼고 줍니다
            "errors": swallowed_errors_summary(include_recent=bool(this_pc)),
            "runtimeSavedAt": rt.get("savedAt", ""),
            "sources": sources_summary(),
            "root": str(ROOT) if this_pc else "",       # 이 PC 의 폴더 경로는 다른 기기에 알리지 않습니다
        })

    def _api_sync(self, query):
        if not _begin_sync():
            return self._json({
                "ok": False, "error": "sync_in_progress",
                "message": "지금 동기화가 돌고 있습니다. 끝나면 다시 눌러 주세요.",
                "lastSync": SYNC_STATE["last"],
            }, 409)
        try:
            days = 14
            try:
                if query.get("days"):
                    days = max(1, min(60, int(query["days"][0])))
            except (ValueError, IndexError):
                days = 14
            quick = (query.get("quick", [""])[0] in ("1", "true", "yes"))
            result = do_sync(days=days, quick=quick)
            SYNC_STATE["last"] = {
                "at": now_iso(),
                "ok": bool(result.get("ok")),
                "fallback": bool(result.get("fallback")),
                "message": result.get("message", ""),
                "label": (result.get("live") or {}).get("generatedLabel", ""),
                "watchSummary": watch_summary(result.get("watchSummary")),
                "elapsedMs": result.get("elapsedMs", 0),
            }
            result["lastSync"] = SYNC_STATE["last"]
            result["logs"] = (read_json(LOGS_FILE, {"logs": []}).get("logs") or [])[:8]
            return self._json(result, 200 if result.get("ok") else 502)
        finally:
            _end_sync()

    def _api_live_agents(self):
        """실제 AI(claude · codex CLI) 실행 허용 스위치 — 이 PC 의 로컬 화면에서만 바꿉니다."""
        if not self._this_pc:
            return self._err(403, "local_only", "실제 AI 실행 설정은 이 PC 의 로컬 화면에서만 바꿀 수 있습니다")
        enabled = self._body().get("allowLiveCli")
        if type(enabled) is not bool:
            return self._err(400, "bad_setting", "allowLiveCli 값은 true 또는 false 여야 합니다")
        with ROUTINES.lock, STATE_LOCK:
            rt = load_runtime()
            rt["settings"]["allowLiveCli"] = enabled
            write_json(RUNTIME_FILE, rt)
        add_log("settings", "대표 설정 · 실제 AI 실행 " + ("켜짐" if enabled else "꺼짐"))
        rooms_wake()                                    # 켜기를 기다리던 작업방 자동 실행이 바로 시작합니다
        return self._json({"ok": True, "allowLiveCli": enabled})

    def _api_pickle_drive(self, method):
        """피클1 작업방 요청 · 답을 구글 드라이브 폴더로 주고받기 — 보기도 바꾸기도 이 PC 화면에서만."""
        this_pc = getattr(self, "_this_pc", True)
        if PICKLE_DRIVE is None:
            return self._err(503, "drive_off", "피클 드라이브를 쓸 수 없습니다 — 작업방 모듈을 불러오지 못했습니다")
        if method != "POST":
            return self._json({"ok": True, "status": PICKLE_DRIVE.status(show_folder=this_pc)})
        if not this_pc:
            return self._err(403, "local_only", "피클 드라이브 설정은 이 PC 의 Jin 화면에서만 바꿀 수 있습니다")
        try:
            body = self._body()
        except ValueError:
            return self._err(400, "bad_json", "본문을 JSON 으로 보내 주세요")
        try:
            status = PICKLE_DRIVE.update_settings(body.get("enabled"), body.get("folder"), body.get("pollSec"))
        except rooms_drive.DriveError as e:
            add_log("drive", "피클 드라이브 설정을 바꾸지 못함", e.message, ok=False)
            return self._err(e.status, e.code, e.message, {"status": PICKLE_DRIVE.status()})
        add_log("drive", "피클 드라이브 설정 바꿈", "%s · %d초마다 · %s" % (
            "켜짐" if status["enabled"] else "꺼짐", status["pollSec"], status.get("folder", "")))
        return self._json({"ok": True, "status": status})

    def _api_watchdog(self, method):
        ctx = SimpleNamespace(
            watchdog=WATCHDOG, watchdog_error=getattr(jin_watchdog, "WatchdogError", ()),
            add_log=add_log,
        )
        return http_rooms.api_watchdog(self, method, ctx)

    def _api_briefing(self, method):
        """아침 · 저녁 자동 브리핑 — 보기는 어디서나, 만들기 · 보내기 · 설정은 이 PC 화면에서만."""
        if BRIEFING is None:
            return self._err(503, "briefing_off", "아침·저녁 브리핑을 쓸 수 없습니다 — 모듈을 불러오지 못했습니다")
        this_pc = getattr(self, "_this_pc", True)
        if method in ("GET", "HEAD"):
            return self._json({"ok": True, "briefing": BRIEFING.status()})
        if not this_pc:
            return self._err(403, "local_only", "브리핑 설정은 이 PC 의 Jin 화면에서만 바꿀 수 있습니다")
        try:
            body = self._body()
        except ValueError:
            return self._err(400, "bad_json", "본문을 JSON 으로 보내 주세요")
        if body.get("build") is True:
            # [지금 브리핑 만들기] 는 미리보기만, [카톡으로 받기](send=true) 는 그 슬롯을 오늘 보낸 것으로 남깁니다.
            try:
                doc = BRIEFING.build_now(body.get("slot") or "auto", send=body.get("send") is True)
            except jin_briefing.BriefingError as e:
                return self._err(e.status, e.code, e.message, {"briefing": BRIEFING.status()})
            sent = doc.get("send") or {}
            add_log("briefing", "브리핑 만들기 · " + doc.get("title", "브리핑"),
                    ("카톡 보냄" if sent.get("sentAt") else ("카톡 못 보냄" if sent else "미리보기")) +
                    " · %d자" % len(doc.get("text") or ""))
            return self._json({"ok": True, "briefing": BRIEFING.status(), "built": doc})
        try:
            BRIEFING.update_settings(body.get("enabled"), body.get("sendKakao"),
                                     body.get("morningAt"), body.get("eveningAt"), body.get("pollSec"),
                                     sync_before=body.get("syncBefore"), sync_before_min=body.get("syncBeforeMin"),
                                     sync_timeout_sec=body.get("syncTimeoutSec"))
        except jin_briefing.BriefingError as e:
            add_log("briefing", "브리핑 설정을 바꾸지 못함", e.message, ok=False)
            return self._err(e.status, e.code, e.message, {"briefing": BRIEFING.status()})
        st = BRIEFING.status()
        add_log("briefing", "브리핑 설정 바꿈",
                "%s · 카톡 %s · 아침 %s · 저녁 %s" % ("켜짐" if st["enabled"] else "꺼짐",
                                                "보냄" if st["sendKakao"] else "미리보기만",
                                                st["times"]["morning"], st["times"]["evening"]))
        return self._json({"ok": True, "briefing": st})

    def _api_telegram(self, method):
        """작업방 텔레그램 중계 설정 — 토큰은 받기만 하고 돌려주지 않습니다."""
        if TELEGRAM is None:
            return self._err(503, "telegram_off", "텔레그램 중계 모듈을 불러오지 못했습니다")
        # 보기도 이 PC 화면에서만 — 연결 코드와 휴대폰 이름은 와이파이에 열어 둘 값이 아닙니다.
        # (서버를 와이파이에 열어도 이 PC 의 화면에서는 그대로 열립니다)
        if not self._this_pc:
            return self._err(403, "local_only", "텔레그램 설정은 이 PC 의 로컬 화면에서만 볼 수 있습니다")
        if method in ("GET", "HEAD"):
            return self._json({"ok": True, **TELEGRAM.status()})
        try:
            body = self._body()
        except ValueError:
            return self._err(400, "bad_body", "JSON 객체로 보내 주세요")
        act = body.get("action")
        try:
            if act == "token":
                doc = TELEGRAM.set_token(body.get("token"))
                add_log("telegram", "텔레그램 봇 연결", "@" + (doc.get("bot") or "?"))
            elif act == "clear":
                doc = TELEGRAM.clear_token()
                add_log("telegram", "텔레그램 봇 연결 끊음")
            elif act == "pair":
                doc = TELEGRAM.start_pairing()
            elif act == "chat":
                doc = TELEGRAM.update_chat(body.get("key"), body.get("agents"), body.get("approvals"), body.get("name"),
                                           body.get("create"), body.get("createAuto"), body.get("results"))
                if isinstance(body.get("results"), bool):
                    add_log("telegram", "텔레그램 휴대폰 · 완료 알림 · 결과 받기 설정 바꿈",
                            "켜짐" if body.get("results") is True else "꺼짐")
                if "create" in body or "createAuto" in body:
                    add_log("telegram", "텔레그램 휴대폰 · 새 작업방 만들기 설정 바꿈",
                            "만들기 %s · 자동 실행으로 만들기 %s" % tuple(
                                "켜짐" if body.get(k) is True else "꺼짐" if body.get(k) is False else "그대로"
                                for k in ("create", "createAuto")))
            elif act == "remove":
                doc = TELEGRAM.remove_chat(body.get("key"))
                add_log("telegram", "텔레그램 휴대폰 연결 끊음")
            else:
                return self._err(400, "bad_action", "token · clear · pair · chat · remove 만 됩니다")
        except rooms.RoomError as e:
            return self._err(e.status, e.code, e.message)
        return self._json({"ok": True, **doc})

    def _api_droidpod(self, method):
        """휴대폰 공기계(DroidPod) — 토큰 · 기기 코드 · 답장 열쇠는 돌려주지 않습니다.
        요청 코드 · 받은 알림(손님 글)은 이 PC 화면에서만 보고, 실행 로그에는 알림 글 · 이름 · 코드를 남기지 않습니다."""
        if DROIDPOD is None:
            return self._err(503, "droidpod_off", "휴대폰 공기계 모듈을 불러오지 못했습니다")
        if not self._this_pc:
            return self._err(403, "local_only", "휴대폰 공기계 설정과 알림은 이 PC 의 로컬 화면에서만 볼 수 있습니다")
        if method in ("GET", "HEAD"):
            return self._json({"ok": True, **DROIDPOD.status(), "auto": rooms_auto_view()})
        try:
            body = self._body()
        except ValueError:
            return self._err(400, "bad_body", "JSON 객체로 보내 주세요")
        act = body.get("action")
        try:
            if act == "url":
                doc = DROIDPOD.set_url(body.get("url"))
                add_log("droidpod", "휴대폰 공기계 주소 저장")
            elif act == "pair":
                doc = DROIDPOD.start_pairing()
                add_log("droidpod", "휴대폰 공기계 연결 시작",                 # 요청 코드는 로그에 남기지 않습니다
                        "읽기 · 답장 권한 요청" if (doc.get("pairing") or {}).get("control") else "읽기 권한만 요청")
            elif act == "cancel":
                doc = DROIDPOD.cancel_pairing()
                add_log("droidpod", "휴대폰 공기계 연결 취소")
            elif act == "unpair":
                doc = DROIDPOD.unpair()
                add_log("droidpod", "휴대폰 공기계 연결 끊음", "이 PC 의 토큰을 지움 · 휴대폰에서도 Revoke 필요")
            elif act == "settings":
                doc = DROIDPOD.update_settings(body.get("enabled"), body.get("pollSec"), body.get("apps"),
                                               body.get("wantControl"))
                add_log("droidpod", "휴대폰 공기계 설정 바꿈", "알림 받기 %s · %d초 · 답장 요청 %s" % (
                    "켜짐" if doc["enabled"] else "꺼짐", doc["pollSec"], "켜짐" if doc["wantControl"] else "꺼짐"))
            elif act == "fetch":
                doc = {"new": DROIDPOD.check_and_fetch(), **DROIDPOD.status()}
            elif act == "inbox":
                doc = DROIDPOD.inbox(body.get("show") or "open", body.get("limit"))
            elif act == "done":
                done = body.get("done", True)
                doc = {"item": DROIDPOD.mark_done(body.get("id"), done)}
            elif act == "draft":
                room = DROIDPOD.make_draft(body.get("id"), body.get("agent") or "claude", body.get("autoRun") is True)
                add_log("rooms", "작업방 만들기 · " + room["title"], "휴대폰 공기계 답장 초안 · 이 PC 에서만")
                rooms_wake()
                doc = {"room": room}
            elif act == "draft-text":
                doc = {"text": DROIDPOD.draft_text(body.get("id"))}
            elif act == "send":
                doc = DROIDPOD.send_reply(body.get("id"), body.get("text"))
                add_log("droidpod", "휴대폰 답장 · " + doc["label"], doc["item"].get("app") or "",   # 받는 사람 · 글은 남기지 않습니다
                        ok=doc["outcome"] == "sent")
            else:
                return self._err(400, "bad_action", "url · pair · cancel · unpair · settings · fetch · inbox · done · "
                                                    "draft · draft-text · send 만 됩니다")
        except rooms.RoomError as e:
            return self._err(e.status, e.code, e.message)
        except droidpod_link.DroidPodError as e:
            return self._err(502, "phone_unreachable", e.message)
        return self._json({"ok": True, **doc})

    def _api_rooms(self, method, path):
        ctx = SimpleNamespace(
            rooms=ROOMS, drive=PICKLE_DRIVE, room_error=getattr(rooms, "RoomError", ()),
            add_log=add_log, rooms_wake=rooms_wake,
            with_pr_ci=with_pr_ci, parse_room_pr=parse_room_pr,
            rooms_auto_view=rooms_auto_view, rooms_for_others=rooms_for_others,
            rooms_auto_for_others=rooms_auto_for_others, read_json=read_json, sources=SOURCES,
        )
        return http_rooms.api_rooms(self, method, path, ctx)

    def _api_agent_settings(self, method):
        if method == "GET":
            return self._json({"ok": True, **agent_settings_view(load_runtime()["settings"])})
        if not self._this_pc:
            return self._err(403, "local_only", "AI 계정 설정은 이 PC 의 로컬 화면에서만 바꿀 수 있습니다")
        if ai_runner is None:
            return self._err(503, "engine_off", "AI 실행 엔진을 불러오지 못했습니다")
        try:
            body = self._body()
        except ValueError:
            return self._err(400, "bad_setting", "AI 계정 설정은 JSON 객체로 보내 주세요")

        has_timeout = "cliTimeoutSec" in body
        has_accounts = "agentAccounts" in body
        timeout = body.get("cliTimeoutSec")
        assignments = body.get("agentAccounts")
        stall = body.get("cliStallMin")
        if "cliStallMin" in body and (type(stall) is not int or stall <= 0):
            return self._err(400, "bad_setting", "CLI 출력 대기 시간은 양의 정수(분)여야 합니다")
        limits = {k: body[k] for k in heavy_queue.DEFAULTS if k in body}
        if any(not heavy_queue.valid(k, v) for k, v in limits.items()):
            return self._err(400, "bad_setting", "메모리 대기 설정 범위를 확인해 주세요")
        model = body.get("museModel", "")
        if not valid_muse_model(model):
            return self._err(400, "bad_setting", "뮤즈 모델 ID를 확인해 주세요")
        if not (has_timeout or has_accounts or limits or stall is not None or "museModel" in body):
            return self._err(400, "bad_setting", "CLI 제한 시간이나 팀별 AI 계정을 보내 주세요")
        if has_timeout and (type(timeout) is not int
                            or not ai_runner.CLI_TIMEOUT_MIN <= timeout <= ai_runner.CLI_TIMEOUT_MAX):
            return self._err(400, "bad_setting", "CLI 제한 시간은 60~3600초 사이의 정수여야 합니다")
        if has_accounts:
            teams = {t["id"] for t in team_roster()}.union(TEAM_CHAIN)
            if (not isinstance(assignments, dict)
                    or assignments != ai_runner.normalize_agent_accounts(assignments)
                    or not teams.issuperset(assignments)):
                return self._err(400, "bad_setting", "팀 id 와 AI 계정 id 를 확인해 주세요")

        with STATE_LOCK:
            rt = load_runtime()
            settings = rt["settings"]
            if stall is not None:
                settings["cliStallMin"] = stall
            if "museModel" in body:
                settings["museModel"] = model
            settings.update(limits)
            if has_timeout:
                settings["cliTimeoutSec"] = timeout
            if has_accounts:
                settings["agentAccounts"].update(assignments)
            write_json(RUNTIME_FILE, rt)
        add_log("settings", "대표 설정 · AI 계정 설정 저장")
        return self._json({"ok": True, **agent_settings_view(settings)})

    def _api_runtime(self, method):
        if method == "GET":
            with STATE_LOCK:
                rt = load_runtime()
                sync_order_statuses(rt["orders"], command_statuses(queue_doc()["items"]))
            return self._json({"ok": True, "runtime": rt,
                               "logs": (read_json(LOGS_FILE, {"logs": []}).get("logs") or [])[:8]})
        try:
            body = self._body()
        except ValueError as e:
            return self._err(400, "invalid_body", str(e))

        with ROUTINES.lock, STATE_LOCK:
            rt = load_runtime()
            statuses = command_statuses(queue_doc()["items"])
            if isinstance(body.get("orders"), list):
                # 다른 탭의 예전 목록(최대 60건)이 서버에서 접수·수정한 지시를 지우지 않게 합니다.
                saved = [o for o in rt["orders"] if isinstance(o, dict)
                         and isinstance(o.get("id"), str) and o["id"] in statuses]
                known = {o["id"] for o in saved}
                incoming = [o for o in body["orders"] if isinstance(o, dict)
                            and isinstance(o.get("id"), str) and o["id"] not in known]
                rt["orders"] = (saved + incoming)[:RUNTIME_KEEP]
            sync_order_statuses(rt["orders"], statuses)
            if isinstance(body.get("decisions"), list):
                seen = {d.get("id") for d in rt["decisions"] if isinstance(d, dict)}
                merged = [d for d in body["decisions"] if isinstance(d, dict) and d.get("id") not in seen]
                rt["decisions"] = (merged + rt["decisions"])[:RUNTIME_KEEP]
            if isinstance(body.get("settings"), dict):
                for key in heavy_queue.DEFAULTS:
                    if key in body["settings"] and not heavy_queue.valid(key, body["settings"][key]):
                        return self._err(400, "bad_setting", "메모리 대기 설정 범위를 확인해 주세요")
                for k, v in body["settings"].items():
                    if k in ("phrases", "contact", "newPhotoAuto", "rules",
                             "allowLiveCli", "cliTimeoutSec", "cliStallMin", "agentAccounts", "museModel", "phoneView", "attachRoots"):
                        continue                    # AI 설정 · 휴대폰 보기는 전용 API 로만 바꿉니다
                    if k == "limit" and not isinstance(v, dict):
                        continue                    # 한도 설정은 {threshold, autoSwitch, …} 꼴만 받습니다
                    if k == "limit" and isinstance(v, dict) and isinstance(rt["settings"].get("limit"), dict):
                        rt["settings"]["limit"].update(v)
                    else:
                        rt["settings"][k] = v
            if isinstance(body.get("ui"), dict):
                rt["ui"].update(body["ui"])
            if isinstance(body.get("loop_rules"), dict):
                rt["loop_rules"] = normalize_loop_rules(dict(rt.get("loop_rules") or {}, **{
                    k: v for k, v in body["loop_rules"].items()
                    if k in ("require_tests_pass", "require_zero_issues", "stop_on_no_progress",
                             "ask_before_commit_pr", "maxRounds")}))
            if isinstance(body.get("note"), str):
                rt["note"] = body["note"][:400]
            rt["savedAt"] = now_iso()
            write_json(RUNTIME_FILE, rt)

        # 내용이 실제로 바뀔 때만 로그 한 줄 (같은 상태를 반복 저장하면 로그가 지저분해집니다)
        st = rt.get("settings") or {}
        sig = (len(rt["orders"]), len(rt["decisions"]),
               repr([(a.get("id"), a.get("mode")) for a in (st.get("autonomy") or [])]),
               repr(st.get("limit")),
               repr(sorted((rt.get("loop_rules") or {}).items())))
        if sig != RUNTIME_SIG["sig"]:
            RUNTIME_SIG["sig"] = sig
            add_log("runtime", "화면 상태 저장",
                    "지시 %d · 결정 %d" % (len(rt["orders"]), len(rt["decisions"])))
        self._json({"ok": True, "savedAt": rt["savedAt"], "runtime": rt})

    def _api_command(self):
        try:
            body = self._body()
        except ValueError as e:
            return self._err(400, "invalid_body", str(e))
        text = str(body.get("text") or "").strip()
        if not text:
            return self._err(400, "empty_text", "지시할 내용이 비어 있습니다")
        team = str(body.get("team") or "auto")[:40]
        who = str(body.get("who") or "")[:60]
        wanted_id = str(body.get("id") or "").strip() or None
        run_kind = str(body.get("kind") or "auto").strip().lower()
        if run_kind not in ("auto", "coding", "sync", "doctor", "dry-run"):
            return self._err(400, "bad_kind", "kind 는 auto · coding · sync · doctor · dry-run 중 하나입니다")
        repo = str(body.get("repo") or "Jin").strip()
        if repo not in ("Jin", "manmool", "hyeonjang", "mm-kakaobot"):
            return self._err(400, "bad_repo", "repo 는 Jin · manmool · hyeonjang 중 하나입니다")
        loop_cfg = normalize_loop_request(body.get("loop"))
        if body.get("loop") is not None and loop_cfg is None:
            return self._err(400, "bad_loop", "loop 는 {enabled, maxRounds(1~5)} 또는 true/false 입니다")
        item = enqueue_command(text, team=team, who=who,
                               source=str(body.get("source") or "ui")[:40], item_id=wanted_id,
                               run_kind=run_kind, repo=repo, loop=loop_cfg,
                               step=body.get("step"), step_date=body.get("stepDate"))
        total = len(queue_doc()["items"])

        add_log("command", "작업 지시 접수 · " + (item["who"] or item["team"]), item["text"])
        self._json({
            "ok": True,
            "item": item,
            "queueCount": total,
            "message": "서버에 지시를 저장했어요",
            "logs": (read_json(LOGS_FILE, {"logs": []}).get("logs") or [])[:8],
        })

    def _api_command_action(self, path):
        """POST /api/actions/command/{id}/cancel · /retry · /pause · /resume"""
        tail_part = path[len("/api/actions/command/"):].strip("/")
        bits = [b for b in tail_part.split("/") if b]
        if len(bits) != 2 or bits[1] not in ("cancel", "retry", "pause", "resume"):
            return self._err(404, "not_found", "없는 API 입니다: " + path)
        iid, verb = unquote(bits[0]), bits[1]
        if verb == "cancel":
            result = cancel_item(iid)
        elif verb == "retry":
            result = retry_item(iid)
        else:
            result = pause_item(iid, verb == "pause")
        if not result.get("ok"):
            return self._json(result, 409 if result.get("error") in
                              ("already_running", "not_cancelable", "not_running") else 404)
        doc = queue_doc()
        result.update({"stats": queue_stats(doc.get("items") or []),
                       "items": doc.get("items") or [],
                       "logs": (read_json(LOGS_FILE, {"logs": []}).get("logs") or [])[:8]})
        return self._json(result)

    def _api_command_get(self, path):
        """GET /api/actions/command/{id} — 작업 하나의 지금 상태(일시정지 여부 포함)."""
        iid = unquote(path[len("/api/actions/command/"):].strip("/"))
        for it in queue_doc().get("items") or []:
            if isinstance(it, dict) and it.get("id") == iid:
                return self._json({"ok": True, "item": it})
        return self._err(404, "not_found", "그 작업을 찾지 못했습니다")

    def _api_queue(self):
        doc = queue_doc()
        all_items = doc.get("items") or []
        # 2.5초마다 보내는 상세는 최근 40건으로 제한하고, 이전 지시는 팀별 큐에 필요한 상태만 보냅니다.
        items = all_items[:40]
        self._json({
            "ok": True,
            "items": items,
            "olderStatuses": command_statuses(all_items[len(items):]),
            "truncated": max(0, len(all_items) - len(items)),
            "stats": queue_stats(all_items),
            "worker": {"alive": WORKER.is_alive(), "processed": WORKER.processed,
                       "current": WORKER.current, "pollSec": WORKER_POLL},
            "scheduler": scheduler_state(),
            "liveAt": live_stamp(),
            "updatedAt": doc.get("updatedAt", ""),
            "at": now_iso(),
        })

    def _api_runs(self, query):
        """GET /api/runs — 최근 AI 실행 기록 목록 (본문 제외)."""
        try:
            limit = max(1, min(100, int((query.get("limit") or ["20"])[0])))
        except (ValueError, IndexError):
            limit = 20
        if ai_runner is None:
            return self._json({"ok": True, "runs": [], "engine": False,
                               "message": "AI 실행 엔진을 불러오지 못했습니다"})
        runs = ai_runner.list_runs(limit)
        self._json({"ok": True, "engine": True, "runs": runs, "count": len(runs),
                    "at": now_iso()})

    def _api_run_detail(self, path):
        """GET /api/runs/{id} — 실행 상세 (프롬프트 · 출력 · diff · 가드)."""
        rid = path[len("/api/runs/"):].strip("/")
        if ai_runner is None:
            return self._err(503, "engine_off", "AI 실행 엔진을 불러오지 못했습니다")
        doc = ai_runner.load_run(rid)
        if not isinstance(doc, dict):
            return self._err(404, "not_found", "그 실행 기록을 찾지 못했습니다")
        if doc.get("kind") == "routine":
            doc.pop("outputTail", None)  # CLI가 지시문 일부를 그대로 출력할 수 있습니다.
        self._json({"ok": True, "run": doc})

    def _api_scheduler(self, method):
        if method == "GET":
            return self._json(scheduler_state())
        try:
            body = self._body()
        except ValueError as e:
            return self._err(400, "invalid_body", str(e))

        run_now = bool(body.get("run_now"))
        changed = []
        with STATE_LOCK:
            rt = load_runtime()
            sch = normalize_scheduler(rt.get("scheduler"))
            if isinstance(body.get("enabled"), bool):
                if sch["enabled"] != body["enabled"]:
                    sch["enabled"] = body["enabled"]
                    changed.append("24시 자동 루프 " + ("켬" if body["enabled"] else "껐음"))
                    if body["enabled"]:
                        fast = fast_mode.read(FAST_MODE_FILE)
                        sch["nextAt"] = fast_mode.next_at(datetime.now(KST), sch, fast).isoformat(timespec="seconds")
            if body.get("sync_interval_min") is not None:
                try:
                    v = max(5, min(720, int(body["sync_interval_min"])))
                except (TypeError, ValueError):
                    return self._err(400, "bad_interval", "동기화 주기는 5~720분 사이 숫자로 주세요")
                if v != sch["sync_interval_min"]:
                    sch["sync_interval_min"] = v
                    changed.append("주기 %d분" % v)
                fast = fast_mode.read(FAST_MODE_FILE)
                sch["nextAt"] = fast_mode.next_at(datetime.now(KST), sch, fast).isoformat(timespec="seconds")
            if isinstance(body.get("auto_stage_check"), bool):
                if sch["auto_stage_check"] != body["auto_stage_check"]:
                    sch["auto_stage_check"] = body["auto_stage_check"]
                    changed.append("단계 점검 " + ("켬" if body["auto_stage_check"] else "껐음"))
            rt["scheduler"] = sch
            write_json(RUNTIME_FILE, rt)

        if changed:
            add_log("loop", "스케줄러 설정 · " + " · ".join(changed),
                    "다음 " + (sch.get("nextAt", "")[11:16] or "—"))

        cycle = None
        if run_now:
            threading.Thread(target=run_cycle, args=("manual",), daemon=True).start()
            add_log("loop", "스케줄러 수동 1회 실행", "요청으로 사이클을 시작했습니다")
            cycle = {"started": True}

        out = scheduler_state()
        out["changed"] = changed
        out["runNow"] = cycle
        return self._json(out)

    def _api_fast_mode(self, method):
        """⚡ 고속 모드 — 보기는 어디서나, 바꾸기는 이 PC 의 Jin 화면에서만(POST 는 _route 가 먼저 막습니다)."""
        if method == "GET":
            return self._json(fast_mode_state())
        if method != "POST":
            return self._err(405, "method_not_allowed", "GET 또는 POST 로 불러 주세요")
        try:
            body = self._body()
        except ValueError as e:
            return self._err(400, "invalid_body", str(e))
        with STATE_LOCK:
            current = fast_mode.read(FAST_MODE_FILE)
            try:
                updated, changed = fast_mode.apply_update(current, body)
            except ValueError as e:
                return self._err(400, "bad_fast_mode", str(e), {"fastMode": fast_mode_state()})
            rescheduled = (current["enabled"] != updated["enabled"]
                           or (updated["enabled"] and current["interval_sec"] != updated["interval_sec"]))
            fast_mode.write(FAST_MODE_FILE, updated)
            if rescheduled:
                rt = load_runtime()
                sch = normalize_scheduler(rt.get("scheduler"))
                if sch["enabled"]:
                    # 다음 실행 시각을 새 간격으로 다시 잡습니다 — 끄면 원래(일반) 주기로 돌아갑니다.
                    sch["nextAt"] = fast_mode.next_at(datetime.now(KST), sch, updated).isoformat(timespec="seconds")
                    rt["scheduler"] = sch
                    write_json(RUNTIME_FILE, rt)
        if changed:
            detail = ("⚡ %s마다 반복" % fast_mode.interval_label(updated["interval_sec"])
                      if updated["enabled"] else "일반 주기로 복귀")
            add_log("loop", "고속 모드 설정 · " + " · ".join(changed), detail)
        out = fast_mode_state()
        out["changed"] = changed
        return self._json(out)

    def _save_manmul_folder(self):
        # _route에서 PC 여부와 Origin을 확인한 POST만 도달한다.
        value = self._body().get("manmulFolder")
        value = value.strip() if isinstance(value, str) else ""
        try:
            valid = Path(value).is_absolute() and Path(value).is_dir()
        except (OSError, ValueError):
            valid = False
        if not valid:
            return self._err(400, "invalid_folder", "존재하는 폴더의 전체 경로를 입력해 주세요")
        path = DATA / manmul_paths.LOCAL
        try:
            with STATE_LOCK:
                settings = manmul_paths.read_settings(path)
                settings["manmulFolder"] = value
                write_json(path, settings)
                DOCTOR_CACHE["at"] = 0.0
        except (OSError, ValueError, RecursionError):
            return self._err(500, "paths_error", "기존 경로 설정을 확인해 주세요")
        return self._json({"ok": True, "manmulFolder": str(manmul_paths.folder(DATA)),
                           "envOverride": bool(os.environ.get("JIN_MANMUL_DIR", "").strip())})

    def _api_doctor(self):
        # 진단 화면은 자리가 없어도 대기열을 볼 수 있게 버전 조회만 생략한다.
        try:
            with HEAVY.slot(wait=False):
                doc = run_doctor()
        except (heavy_queue.WaitExpired, heavy_queue.Canceled):
            doc = run_doctor(cache_sec=0, skip_cli=True)
        # 공유 캐시와 작업 기록에는 요약만 남긴다.
        doc = {**doc, "ok": bool(doc.get("ok"))}
        if self._this_pc and "checks" in doc:
            doc["checks"] = [{**row, "detail": manmul_paths.diagnosis(DATA, True)[1]}
                             if row.get("id") == "manmul" else row for row in doc["checks"]]
            doc["note"] = "만물 폴더 경로는 이 PC에서만 표시합니다."
        return self._json(doc, 200)

    def _api_decision(self):
        try:
            body = self._body()
        except ValueError as e:
            return self._err(400, "invalid_body", str(e))
        action = str(body.get("action") or "").strip()
        if action not in ("approve", "hold", "retry", "restore"):
            return self._err(400, "bad_action", "action 은 approve · hold · retry · restore 중 하나입니다")
        target = str(body.get("targetId") or body.get("id") or "").strip()
        if not target:
            return self._err(400, "missing_target", "targetId 가 필요합니다")
        entry = {
            "id": "%s-%s" % (target, int(time.time() * 1000)),
            "targetId": target,
            "action": action,
            "title": str(body.get("title") or "")[:200],
            "kind": str(body.get("kind") or "")[:40],
            "at": now_iso(),
            "source": str(body.get("source") or "ui")[:40],
        }
        with STATE_LOCK:
            rt = load_runtime()
            rt["decisions"] = ([entry] + rt["decisions"])[:RUNTIME_KEEP]
            rt["savedAt"] = entry["at"]
            write_json(RUNTIME_FILE, rt)
            total = len(rt["decisions"])

        label = {"approve": "승인", "hold": "보류", "retry": "재시도", "restore": "다시 올림"}[action]
        add_log("decision", "대표 결정 · " + label, entry["title"] or target)

        # 재시도는 재점검을 큐에 넣습니다. 승인은 기록만 합니다 (게시 같은 바깥 일은 Jin 이 하지 않습니다).
        follow = None
        if action == "retry":
            title = entry["title"] or target
            fitem = enqueue_command("재점검 · " + title, team="auto", source="decision", kind="후속", ref=target)
            follow = {"queueId": fitem["id"], "text": fitem["text"], "team": fitem["team"],
                      "status": fitem["status"]}
            add_log("decision", "후속 작업 큐에 넣음 · " + label, fitem["text"])

        self._json({
            "ok": True,
            "entry": entry,
            "decisionCount": total,
            "followUp": follow,
            "message": "서버에 결정을 기록했어요",
            "logs": (read_json(LOGS_FILE, {"logs": []}).get("logs") or [])[:8],
        })

    def _api_logs(self, query):
        try:
            limit = max(1, min(LOG_KEEP, int((query.get("limit") or ["40"])[0])))
        except (ValueError, IndexError):
            limit = 40
        doc = read_json(LOGS_FILE, {"logs": []})
        logs = (doc.get("logs") or [])[:limit]
        self._json({"ok": True, "logs": logs, "total": len(doc.get("logs") or []),
                    "updatedAt": doc.get("updatedAt", "")})

    # ── 정적 파일 ──
    def _static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        rel = path.lstrip("/")
        # ':' 는 윈도우에서 드라이브 이름 · NTFS 숨은 스트림(telegram.json::$DATA)으로 읽혀 막아 둔 파일을 비켜 갑니다.
        if ".." in Path(rel).parts or ":" in rel or "\x00" in rel:
            return self._err(403, "forbidden", "허용되지 않은 경로입니다")
        blocked = static_blocked(Path(rel).parts)
        if blocked:
            return self._err(*blocked)

        try:
            target = (ROOT / rel).resolve()
        except (OSError, ValueError):                   # 윈도우가 받지 않는 이름(a<b 등)
            return self._err(404, "not_found", "없는 파일입니다")
        if rel == "data/live-state.json" and LIVE_LOCAL.is_file():
            target = LIVE_LOCAL.resolve()              # 이 PC 에서 동기화한 최신 상태
        try:
            real = target.relative_to(ROOT)
        except ValueError:
            return self._err(403, "forbidden", "허용되지 않은 경로입니다")
        # 실제로 열릴 경로로 한 번 더 봅니다 — 윈도우는 'Telegram.json' · 'telegram.json.' · 'TELEGR~1.JSO' 를
        # 모두 telegram.json 으로 열고, resolve() 는 그 진짜 이름을 돌려줍니다.
        blocked = static_blocked(real.parts)
        if blocked:
            return self._err(*blocked)
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            return self._err(404, "not_found", "없는 파일입니다: " + rel)

        ctype = MIME.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        try:
            body = target.read_bytes()
        except OSError:
            return self._err(500, "read_error", "파일을 읽지 못했습니다")

        # 이 페이지는 server.py 가 직접 내보낸다는 표시. 화면(app.js)은 이 표시가 있을 때만
        # /api/health 를 확인하고, 정적 호스팅(GitHub Pages 등)에서는 404 없이 바로 정적 모드로 갑니다.
        if target.name == "index.html":
            text = body.decode("utf-8", "replace")
            if 'name="jin-backend"' not in text:
                text = text.replace("<head>", '<head>\n<meta name="jin-backend" content="%s" />' % MODE, 1)
            body = text.encode("utf-8")

        self._send(200, body, ctype)


def phone_view_state():
    """오류 응답에 붙이는 스위치 상태 — 'error' 자리는 오류 코드가 쓰므로 뺍니다."""
    doc = phone_view_doc()
    doc.pop("error", None)
    return doc


class PhoneHandler(Handler):
    """휴대폰 보기 문으로 들어온 요청 — 언제나 '다른 기기' 로 다뤄 보기만 됩니다."""
    phone_door = True


class PhoneServer(ThreadingHTTPServer):
    daemon_threads = True
    # 윈도우에서는 주소 재사용을 켜면 남이 쓰는 포트에도 겹쳐 열려 버려서, 빈 포트를 찾지 못합니다.
    allow_reuse_address = os.name != "nt"


# ── 시작 ────────────────────────────────────────────────────────────────────
def main():
    global QUIET
    ap = argparse.ArgumentParser(description="만물인테리어 24시 AI 운영 허브 — 로컬 백엔드")
    ap.add_argument("--host", default="127.0.0.1", help="기본 127.0.0.1 (이 PC에서만). 와이파이 공개는 0.0.0.0")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--open", action="store_true", help="서버가 뜨면 브라우저를 엽니다")
    ap.add_argument("--quiet", action="store_true", help="요청 로그를 줄입니다")
    ap.add_argument("--no-worker", action="store_true",
                    help="큐 워커 · 24시 스케줄러를 켜지 않고 HTTP 만 띄웁니다 (점검 · 테스트용)")
    args = ap.parse_args()
    QUIET = bool(args.quiet)
    # 포트 0은 바인딩할 때 OS가 빈 포트를 배정하므로 공유할 잠금 대상이 없다.
    if args.port == 0:
        return run_hub(args)
    # 시작 프로그램으로 켜지면 PATH 에 codex 가 없습니다 — Codex 앱에 딸린 codex 를 찾아 PATH 에 붙입니다.
    if ai_runner is not None:
        try:
            ai_runner.ensure_codex_on_path()
        except Exception as e:                           # noqa: BLE001
            record_swallowed_error("codex_path", e)
    with keeper.hub_lock(DATA, args.port) as acquired:
        if not acquired:
            keeper.log_result(DATA / "keeper.log", "duplicate-hub port=%d" % args.port)
            say("Jin already running on port %d." % args.port)
            return 0
        return run_hub(args)


def run_hub(args):
    global BOUND_PORT, BOUND_HOST
    previous_stop = keeper.stop_snapshot(DATA)

    for p in (RUNTIME_FILE, QUEUE_FILE, LOGS_FILE):
        if not p.exists():
            if p is RUNTIME_FILE:
                write_json(p, runtime_default())
            elif p is QUEUE_FILE:
                write_json(p, {"schema": "jin-command-queue/1", "updatedAt": "", "items": []})
            else:
                write_json(p, {"schema": "jin-server-logs/1", "updatedAt": "", "logs": []})

    try:
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        say("\n포트 %d 를 열지 못했습니다: %s" % (args.port, e))
        say("이미 서버가 떠 있거나 다른 프로그램이 쓰고 있습니다. --port 8766 처럼 다른 번호로 열어 보세요.\n")
        return 1

    httpd.daemon_threads = True
    BOUND_PORT = httpd.server_address[1]
    BOUND_HOST = args.host
    url = "http://%s:%d/" % ("127.0.0.1" if args.host in ("0.0.0.0", "") else args.host, BOUND_PORT)

    add_log("server", "서버 시작", "%s · Python %s" % (url, sys.version.split()[0]))
    if args.no_worker:
        worker_note = "--no-worker 옵션으로 워커를 켜지 않음"
    elif acquire_worker_lock():
        recover_waiters()
        recover_interrupted_commands()
    else:
        args.no_worker = True
        worker_note = "다른 허브가 큐를 맡고 있어 워커를 켜지 않음"

    # 휴대폰 보기 — 화면 설정에서 켜 둔 PC 는 서버가 뜰 때 보기 전용 문도 같이 엽니다.
    phone_note = "꺼짐 (화면 설정에서 켭니다)"
    if phone_fixed():
        phone_note = "서버를 와이파이에 열어 시작함(--host) · 다른 기기는 보기만 됩니다"
        if args.host not in ("0.0.0.0", ""):
            # 이 PC 의 화면인지는 127.0.0.1 로 들어온 요청으로만 알 수 있습니다.
            phone_note += "\n            · 이 주소로만 열면 이 PC 에서도 보기만 됩니다. 바꾸는 일까지 하려면 --host 0.0.0.0 으로 켜세요"
    elif load_runtime()["settings"].get("phoneView") is True:
        if phone_door_open():
            phone_doc = phone_view_doc()
            phone_note = "켜짐 · 보기 전용 · " + (" ".join(phone_doc["addresses"]) or "포트 %d" % phone_doc["port"])
            add_log("server", "휴대폰 보기 문 열림", " · ".join(phone_doc["addresses"]) or "포트 %d" % phone_doc["port"])
        else:
            phone_note = "켜지 못함 · " + PHONE_DOOR["error"]
            add_log("server", "휴대폰 보기 문을 열지 못함", PHONE_DOOR["error"], ok=False)

    sch = normalize_scheduler(load_runtime().get("scheduler"))
    if not args.no_worker:
        WORKER.start()
        SCHEDULER.start()
        if jin_backup is not None:
            threading.Thread(target=daily_backup_worker, name="jin-daily-backup", daemon=True).start()
        add_log("server", "24시 엔진 시작",
                "큐 워커 + 스케줄러 · %s · %d분 주기" % ("ON" if sch["enabled"] else "OFF",
                                                     sch["sync_interval_min"]))
    else:
        add_log("server", worker_note, "HTTP 만 동작합니다")

    if TELEGRAM is not None and not args.no_worker and not os.environ.get("JIN_TELEGRAM_OFF"):
        _tg_last = {"msg": ""}

        def _tg_log(msg):
            if msg != _tg_last["msg"]:
                _tg_last["msg"] = msg
                add_log("telegram", "텔레그램 중계 오류", msg, ok=False)

        def _tg_info(title, detail):
            add_log("rooms", title, detail)
            rooms_wake()                                # 휴대폰에서 만든 작업방도 자동 실행이 바로 보게 합니다

        threading.Thread(target=rooms_telegram.run_forever, args=(TELEGRAM, STOP, _tg_log, _tg_info),
                         name="jin-telegram", daemon=True).start()

    if DROIDPOD is not None and not args.no_worker and not os.environ.get("JIN_DROIDPOD_OFF"):
        # 휴대폰 공기계 — 주소를 넣고 연결하기 전에는 아무것도 묻지 않습니다(설정 파일만 봅니다).
        _dp_last = {"msg": ""}

        def _dp_log(msg):
            if msg != _dp_last["msg"]:
                _dp_last["msg"] = msg
                add_log("droidpod", "휴대폰 공기계 오류", msg, ok=False)

        def _dp_info(title, detail):
            add_log("droidpod", title, detail)

        threading.Thread(target=droidpod_link.run_forever, args=(DROIDPOD, STOP, _dp_log, _dp_info),
                         name="jin-droidpod", daemon=True).start()

    if PICKLE_DRIVE is not None and not args.no_worker and not os.environ.get("JIN_PICKLE_DRIVE_OFF"):
        # 피클1 몫 작업방 요청 · 답 — 화면 없이도 드라이브 폴더를 30초(설정)마다 봅니다. 꺼 두면 폴더만 보지 않습니다.
        def _pd_log(msg):
            add_log("drive", "피클 드라이브 오류", msg, ok=False)

        def _pd_info(title, detail, ok=True):
            add_log("drive", title, detail, ok=ok)

        threading.Thread(target=rooms_drive.run_forever, args=(PICKLE_DRIVE, STOP, _pd_log, _pd_info),
                         name="jin-pickle-drive", daemon=True).start()

    if WATCHDOG is not None and not args.no_worker and not os.environ.get("JIN_WATCHDOG_OFF"):
        # 멈춘 작업방 · 연결 오류 — 60초(설정)마다 살피고, 새 문제나 쿨다운이 지난 문제를 카톡으로 한 번 알립니다.
        def _wd_log(msg):
            add_log("watchdog", "자동 감시 오류", msg, ok=False)

        def _wd_info(title, detail):
            add_log("watchdog", title, detail)

        threading.Thread(target=jin_watchdog.run_forever, args=(WATCHDOG, STOP, _wd_log, _wd_info),
                         name="jin-watchdog", daemon=True).start()

    if not args.no_worker and not os.environ.get("JIN_ROUTINES_OFF"):
        threading.Thread(target=ROUTINES.run_forever, name="jin-routines", daemon=True).start()
        add_log("routines", "반복 예약 시작", "%d초 주기" % routines.POLL_SEC)

    if BRIEFING is not None and not args.no_worker and not company_config.briefing_disabled_by():
        # 아침 · 저녁 브리핑 — 60초마다 시각을 보고, 루프 2 · 4단계 시각이 되면 카톡으로 한 번 보냅니다.
        def _bf_log(msg):
            add_log("briefing", "아침·저녁 브리핑 오류", msg, ok=False)

        def _bf_info(title, detail):
            add_log("briefing", title, detail)

        threading.Thread(target=jin_briefing.run_forever, args=(BRIEFING, STOP, _bf_log, _bf_info),
                         name="jin-briefing", daemon=True).start()

    if ROOMS is not None and not args.no_worker:
        # 화면을 열어 두지 않아도 수신함의 답 파일을 반영합니다(휴대폰으로 승인 알림이 가려면 필요).
        threading.Thread(target=rooms.watch_inbox, args=(ROOMS, STOP, ROOMS_INBOX_POLL,
                                                         lambda msg: add_log("rooms", "수신함 확인 오류", msg, ok=False)),
                         name="jin-rooms-inbox", daemon=True).start()

    if RUNNER is not None and not args.no_worker:
        # 작업방 자동 실행 — '실제 AI 실행 허용' 과 그 작업방의 자동 실행이 둘 다 켜져 있을 때만 CLI 를 부릅니다.
        threading.Thread(target=RUNNER.run_forever, args=(STOP, ROOMS_RUN_POLL),
                         name="jin-rooms-runner", daemon=True).start()

    say("""
  만물인테리어 24시 AI 운영 허브 — 로컬 백엔드 v%s
  ────────────────────────────────────────────────
  주소      %s
  폴더      %s
  모드      %s
  휴대폰 보기 %s
  24시 엔진  %s · 동기화 %d분 주기 · 다음 %s
  동기화    POST %sapi/sync
  큐        GET  %sapi/queue
  진단      GET  %sapi/doctor
  상태 확인 GET  %sapi/health
  ────────────────────────────────────────────────
  끄려면 이 창에서 Ctrl+C
""" % (SERVER_VERSION, url, ROOT, MODE, phone_note,
       (worker_note if args.no_worker else ("켜짐" if sch["enabled"] else "꺼짐")),
       sch["sync_interval_min"], (sch.get("nextAt") or "")[11:16] or "—",
       url, url, url, url))

    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    pc_thread = threading.Thread(target=PC.run, args=(STOP, record_swallowed_error),
                                 name="jin-pc-health", daemon=True)
    pc_thread.start()
    try:
        keeper.clear_previous_stop(DATA, previous_stop)
        httpd.serve_forever()
    except KeyboardInterrupt:
        say("\n서버를 끕니다…")
    finally:
        STOP.set()
        WAKE.set()
        PC.wake()
        pc_thread.join()
        ROUTINES.wait_for_worker()
        phone_door_close()
        httpd.server_close()
        add_log("server", "서버 종료", "Ctrl+C")
    return 0


if __name__ == "__main__":
    sys.exit(main())
