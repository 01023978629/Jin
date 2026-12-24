#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""만물인테리어 24시 AI 운영 허브 — PC 환경 자가 진단 (doctor.py)

한 번 돌려 이 PC 가 Jin 을 24시간 돌릴 수 있는 상태인지 JSON 으로 알려 줍니다.
외부 패키지 없이 표준 라이브러리만 씁니다.

    python3 scripts/doctor.py            # 사람이 읽는 줄글
    python3 scripts/doctor.py --json     # server.py · 자동화가 읽는 JSON
    python3 scripts/doctor.py --port 8765 --json

점검 항목
  python · git · gh · claude · codex  — 명령이 있는지, 버전
  LIVE 데이터          — data/live-state.local.json(이 PC 동기화) 또는 data/live-state.json 이
                         있는지 · 얼마나 오래됐는지 · 형식이 맞는지
  카톡봇               — 켜져 있는지 · 멈춤 · 읽기 오류 난 방 개수 (이름은 내보내지 않음)
  피클 드라이브 · 자동 감시 · 아침·저녁 브리핑 — 켜짐 · 오류 여부 · 마지막 확인/발송 (읽기만)
  상태 백업            — 마지막 백업 시각 · 보존 건수 (data/backups · 읽기만)
  sources/            — 원천 자료가 있는지 (개수만)
  data/ 쓰기 권한      — 런타임 파일을 만들 수 있는지
  포트 바인딩          — 8765 를 이 서버가 쓰는지, 아니면 쓸 수 있는지
  HTTP 가드            — sources/ · 런타임 JSON 이 HTTP 로 새지 않는지

원칙
  · 절대 경로 · 사용자 이름 · 계정 · 토큰을 밖으로 내보내지 않습니다.
    (경로는 'data/live-state.json' 처럼 저장소 기준 상대 이름만 씁니다.)
  · 피클 드라이브 · 자동 감시 · 브리핑은 읽기만 합니다 — 드라이브 폴더(G:\\)를 만들거나 쓰지 않고,
    서버가 켜져 있으면 /api/health 가 들려준 상태를 그대로 씁니다.
  · 없는 도구는 실패(fail)가 아니라 '확인(warn)'으로 두는 항목도 있습니다.
    Jin 은 도구가 없어도 안전 폴백(dry-run · local-check)으로 계속 돕니다.
"""

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SOURCES = ROOT / "sources"
LIVE_REPO = DATA / "live-state.json"
LIVE_LOCAL = DATA / "live-state.local.json"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import company_config
import kakaobot_status                                    # noqa: E402
import keepawake
import manmul_paths
import watchdog
from console import fits, safe_console                     # noqa: E402

NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}

SOURCE_MARKERS = [
    "github.json",
    "meta.json",
]

# 켜 둔 연결 · 자동화의 설정 · 상태 파일 (읽기만 합니다 — 경로가 들어 있어 HTTP 로는 나가지 않습니다)
DRIVE_SETTINGS = "pickle-drive.json"
WATCHDOG_SETTINGS = "watchdog.json"
WATCHDOG_STATE = "watchdog-state.json"
BRIEFING_SETTINGS = "briefing.json"
BRIEFING_STATE = "briefing-state.json"

# 이보다 오래 점검 기록이 없으면 '돌고 있나?' 로 봅니다 (감시 · 브리핑은 60초마다 한 번씩 봅니다)
STALE_TICK_MIN = 15

# 상태 자동 백업이 이보다 오래됐으면 확인이 필요합니다 (24시 루프 사이클마다 쌓입니다)
BACKUP_STALE_HOURS = 24
_BACKUP_NAME_RE = re.compile(r"^\d{8}-\d{4}$")

# 경로로 보이는 글 — 진단 줄에 싣지 않습니다(드라이브 폴더 · 이 PC 사정)
_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/][^\s]*|(?:\\\\|//)[^\s]*"
                      r"|/(?:Users|home|tmp|var|private|root)/[^\s]*)")

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"


def now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


def _row(cid, label, status, detail="", hint=""):
    return {"id": cid, "label": label, "status": status, "detail": detail, "hint": hint}


def _run(args, timeout=12):
    """짧은 명령을 안전하게 실행하고 (코드, 표준출력, 표준에러)를 돌려줍니다."""
    try:
        # schtasks의 한글 오류는 Windows OEM 코드 페이지(보통 CP949)로 출력됩니다.
        encoding = "oem" if os.name == "nt" and args[0] == "schtasks.exe" else "utf-8"
        p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
                           encoding=encoding, errors="replace", **NO_WINDOW)
        return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()
    except FileNotFoundError:
        return 127, "", "not found"
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except Exception as e:                                  # noqa: BLE001
        return 126, "", str(e)


def _first_line(text, limit=70):
    line = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    return line[:limit]


def _clean(text, limit=120):
    """진단 줄에 싣는 한 줄 — 줄바꿈을 합치고 경로는 가립니다."""
    t = " ".join(str(text or "").split())
    t = _PATH_RE.sub("(경로 가림)", t)
    return t[:limit]


def _read_json(path):
    """설정 · 상태 파일 하나 — 없거나 깨졌으면 None (진단은 계속 돕니다)."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _clock_text(stamp):
    """'2026-12-18T12:03:05+09:00' → '12:03'. 못 읽으면 ''."""
    text = str(stamp or "")
    return text[11:16] if len(text) >= 16 and text[10] in "T " else ""


def _minutes_since(stamp, now=None):
    """그 때가 몇 분 전인지 — 못 읽으면 None."""
    try:
        dt = datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    secs = ((now or datetime.now(KST)) - dt).total_seconds()
    return int(max(0, secs) // 60)


# ── 개별 점검 ────────────────────────────────────────────────────────────────
def check_python():
    v = sys.version.split()[0]
    major, minor = sys.version_info[0], sys.version_info[1]
    ok = (major, minor) >= (3, 8)
    return _row("python", "Python", OK if ok else FAIL, v,
                "" if ok else "Python 3.8 이상이 필요합니다 (지금 %s)" % v)


def check_git():
    exe = shutil.which("git")
    if not exe:
        return _row("git", "Git", WARN, "명령 없음",
                    "Git 을 설치하면 실행 로그 · 버전 기록이 남습니다")
    rc, out, err = _run([exe, "--version"], timeout=10)
    ver = _first_line(out or err)
    if rc != 0:
        return _row("git", "Git", WARN, ver or "버전 확인 실패", "Git 설치 상태를 확인해 주세요")
    rc2, out2, _ = _run([exe, "-C", str(ROOT), "rev-parse", "--is-inside-work-tree"], timeout=10)
    repo = out2.strip() == "true"
    return _row("git", "Git", OK, ver + (" · 저장소 연결됨" if repo else " · 저장소 아님"),
                "" if repo else "Jin 폴더가 Git 저장소가 아닙니다 (압축을 풀기만 한 경우)")


def check_gh():
    exe = shutil.which("gh")
    if not exe:
        return _row("gh", "GitHub CLI", WARN, "명령 없음", "PR · CI 를 자동으로 다루려면 gh 를 설치하세요")
    rc, out, err = _run([exe, "--version"], timeout=10)
    if rc != 0:
        return _row("gh", "GitHub CLI", WARN, _first_line(out or err) or "버전 확인 실패",
                    "gh 실행을 확인해 주세요")
    from jin_local_github import ACCOUNT, available, github_env
    if os.name == "nt" and available():
        try:
            github_env()
        except (OSError, RuntimeError, subprocess.SubprocessError):
            return _row("gh", "GitHub CLI", WARN, "Git 계정 인증 실패", "Git Credential Manager 계정을 확인하세요")
        return _row("gh", "GitHub CLI", OK, "Git Credential Manager · " + ACCOUNT + " 인증 확인")
    # 동기화는 gh 로 PR 을 읽으므로, 설치만이 아니라 로그인까지 확인합니다.
    auth_rc, _, _ = _run([exe, "auth", "status", "--hostname", "github.com"], timeout=10)
    if auth_rc != 0:
        return _row("gh", "GitHub CLI", WARN, "설치됨 · GitHub 로그인 확인 실패",
                    "gh auth login -h github.com 으로 로그인하거나 인증 상태를 확인해 주세요")
    return _row("gh", "GitHub CLI", OK, _first_line(out) + " · 로그인 확인됨", "")


def check_cli(name, label, hint, skip=False):
    if skip:
        return _row(name, label, SKIP, "메모리 대기 · 버전 확인 생략")
    exe = shutil.which(name)
    if not exe:
        return _row(name, label, WARN, "명령 없음", hint)
    rc, out, err = _run([exe, "--version"], timeout=10)
    ver = _first_line(out or err) or "명령 있음"
    return _row(name, label, OK if rc == 0 else WARN, ver,
                "" if rc == 0 else "설치되어 있지만 실행 확인에 실패했습니다")


def check_live():
    LIVE_FILE = LIVE_LOCAL if LIVE_LOCAL.is_file() else LIVE_REPO
    if not LIVE_FILE.exists():
        return _row("live", "LIVE 데이터", FAIL, "data/live-state.json 없음",
                    "지금 동기화를 한 번 누르면 만들어집니다")
    try:
        doc = json.loads(LIVE_FILE.read_text(encoding="utf-8"))
    except Exception:                                     # noqa: BLE001
        return _row("live", "LIVE 데이터", FAIL, "JSON 형식 오류",
                    "data/live-state.json 을 다시 만들려면 동기화를 실행하세요")
    if not isinstance(doc, dict) or not all(k in doc for k in ("loops", "teams", "settings")):
        return _row("live", "LIVE 데이터", FAIL, "형식이 맞지 않음 (loops · teams · settings 필요)",
                    "동기화를 다시 실행해 주세요")
    try:
        age = datetime.now(KST) - datetime.fromtimestamp(LIVE_FILE.stat().st_mtime, KST)
    except OSError:
        age = timedelta(0)
    hours = age.total_seconds() / 3600.0
    label = (doc.get("live") or {}).get("generatedLabel") or ""
    detail = "최근 %d분 전 · %s" % (int(age.total_seconds() // 60), label or "라벨 없음")
    if hours <= 24:
        return _row("live", "LIVE 데이터", OK, detail, "")
    return _row("live", "LIVE 데이터", WARN, "%d시간 지남 · %s" % (int(hours), label or ""),
                "24시 자동 루프를 켜면 30분마다 새로 맞춥니다")


def check_sources():
    if not SOURCES.exists():
        return _row("sources", "원천 자료", WARN, "sources/ 없음",
                    "원천이 없으면 동기화는 기존 LIVE 를 지키는 안전 폴백으로 돕니다")
    found = [rel for rel in SOURCE_MARKERS if (SOURCES / rel).exists()]
    if not found:
        return _row("sources", "원천 자료", WARN, "sources/ 비어 있음",
                    "동기화를 한 번 돌리면 깃허브 PR · 검사 기록이 들어옵니다")
    return _row("sources", "원천 자료", OK, "원천 %d / %d종" % (len(found), len(SOURCE_MARKERS)), "")


def check_manmul(local=False):
    exists, detail = manmul_paths.diagnosis(DATA, local)
    return _row("manmul", "만물 폴더", OK if exists else WARN, detail)


def check_kakaobot():
    s = kakaobot_status.summarize()
    if not s.get("found"):
        return _row("kakaobot", "카톡봇", WARN, "이 PC 에서 카톡봇 폴더를 찾지 못함",
                    "카톡봇이 다른 폴더에 있으면 환경변수 JIN_KAKAOBOT_DIR 에 그 폴더를 적어 주세요")
    status = {"on": OK, "check": WARN}.get(s.get("state"), WARN)
    hint = ""
    if s.get("state") == "off":
        hint = "바탕화면 '카톡봇 켜기·끄기' 아이콘이나 '카톡봇 관리' 창에서 켤 수 있습니다"
    elif not s.get("paused") and (s.get("roomsErr") or s.get("reason")):
        # PC 카카오톡 상태는 모든 방에 영향을 줘도 허브 자체의 장애가 아닙니다.
        status = WARN
        hint = {
            "카톡 숨김·잠김": "PC에서 카카오톡 본 창을 열어 주세요(잠겨 있으면 비밀번호로 풀기) — 방을 하나씩 열 필요 없음",
            "검색에 다른 방": "검색에서 다른 방이 먼저 열려요. PC 카톡에서 읽기 오류 난 방 창을 열어 두면 다시 읽습니다",
            "방 이름": "감시할 방 이름이 PC 카카오톡의 방 이름과 같은지 확인해 주세요",
            "복사 실패": "PC 카카오톡에서 대화 내용을 복사할 수 있는지 확인해 주세요",
            "카톡 꺼짐": "PC에서 카카오톡을 켜고 로그인해 주세요",
        }.get(s.get("reason"), "카톡봇 관리 창에서 읽기 오류를 확인해 주세요")
    elif s.get("heldNotices") and not s.get("paused"):
        hint = "PC 카카오톡에서 나와의 채팅 창을 열어 주세요"
    return _row("kakaobot", "카톡봇", status, kakaobot_status.detail_text(s), hint)


def check_pickle_drive(health=None):
    """피클 드라이브 — 켜짐 · 폴더 연결 · 마지막 확인.

    드라이브 폴더(G:\\)는 만들거나 쓰지 않습니다. 서버가 켜져 있으면 /api/health 가 들려준 상태를
    그대로 쓰고, 꺼져 있으면 설정을 읽고 폴더가 있는지만 봅니다."""
    live = _health_part(health, "pickleDrive")
    doc = live if live is not None else _read_json(DATA / DRIVE_SETTINGS)
    if not isinstance(doc, dict):
        return _row("drive", "피클 드라이브", WARN, "설정 없음 · 꺼짐",
                    "켜면 피클1 몫 요청을 드라이브 폴더로 보내고 답을 받아 옵니다")
    if doc.get("enabled") is not True:
        return _row("drive", "피클 드라이브", WARN, "꺼짐",
                    "피클1 몫 요청 · 답을 드라이브로 주고받으려면 설정에서 켜 주세요")
    poll = doc.get("pollSec")
    period = ("%d초마다" % poll) if isinstance(poll, int) and not isinstance(poll, bool) and poll > 0 \
        else "확인 주기는 설정대로"
    if live is not None:                     # 서버가 보고 있는 상태 그대로
        if live.get("ready") is not True:
            why = _clean(live.get("folderError") or "", 90)
            return _row("drive", "피클 드라이브", WARN, "켜짐 · 드라이브 폴더를 쓸 수 없음",
                        why or "Drive for desktop 이 켜져 있는지, 폴더 이름이 맞는지 확인해 주세요")
        at = _clock_text(live.get("lastAt"))
        err = _clean(live.get("lastError") or "", 90)
        if err:
            return _row("drive", "피클 드라이브", WARN,
                        "켜짐 · 마지막 확인 실패" + (" · " + at if at else ""), err)
        return _row("drive", "피클 드라이브", OK,
                    "켜짐 · 연결됨 · " + (("마지막 확인 " + at) if at else "아직 확인 전") + " · " + period,
                    "")
    folder = doc.get("folder")
    if not isinstance(folder, str) or not folder.strip():
        return _row("drive", "피클 드라이브", WARN, "켜짐 · 폴더가 설정되지 않음",
                    "드라이브 폴더 경로를 전체 경로로 적어 주세요 (예: G:\\내 드라이브\\Jin_피클)")
    try:
        found = Path(folder.strip()).is_dir()          # 읽기만 — 폴더를 만들지 않습니다
    except OSError:
        found = False
    if not found:
        return _row("drive", "피클 드라이브", WARN, "켜짐 · 드라이브 폴더를 찾지 못함",
                    "Drive for desktop 이 켜져 있는지, 폴더 이름이 맞는지 확인해 주세요")
    return _row("drive", "피클 드라이브", OK, "켜짐 · 드라이브 폴더 확인됨 · " + period, "")


def check_watchdog(health=None):
    """자동 감시 — 켜짐 · 쌓인 문제 · 마지막 점검 (읽기만 합니다)."""
    live = _health_part(health, "watchdog")
    if live is not None:
        enabled = live.get("enabled") is True
        state = live
    else:
        saved = _read_json(DATA / WATCHDOG_SETTINGS) or {}
        state = _read_json(DATA / WATCHDOG_STATE) or {}
        enabled = saved.get("enabled") is not False        # 기본은 켜짐
    if not enabled:
        return _row("watchdog", "자동 감시", WARN, "꺼짐",
                    "켜면 오래된 답 · 승인 대기와 연결 오류를 카톡으로 알립니다")
    tick = state.get("lastTickAt") or ""
    at = _clock_text(tick)
    mins = _minutes_since(tick) if at else None
    if not at:
        return _row("watchdog", "자동 감시", WARN, "켜짐 · 아직 점검 기록 없음",
                    "server.py 를 켜 두면 60초마다 한 번씩 살펴봅니다")
    if mins is not None and mins > STALE_TICK_MIN:
        return _row("watchdog", "자동 감시", WARN, "켜짐 · 마지막 점검 %d분 전" % mins,
                    "감시 스레드가 멈췄는지 확인해 주세요 — server.py 를 다시 켜면 다시 돕니다")
    # 저장 파일과 구버전 서버에는 승인 대기를 나눈 집계가 없습니다.
    if state.get("issues") and "reviewCount" not in state:
        state = watchdog.issue_summary([i for i in state["issues"] if isinstance(i, dict)])
    count = int(state.get("count") or 0)
    if count:
        summary = _clean(state.get("summary"))
        reviews = int(state.get("reviewCount") or 0)
        detail = summary or "문제 %d건" % count
        if reviews:
            hint = "작업방에서 승인해 주세요"
            if count > reviews:
                hint += " · 나머지 항목은 설정 → 자동 감시에서 확인해 주세요"
        else:
            hint = "Jin 화면 → 설정 → 자동 감시에서 확인해 주세요"
        return _row("watchdog", "자동 감시", WARN, "켜짐 · %s · 마지막 점검 %s" % (detail, at), hint)
    return _row("watchdog", "자동 감시", OK, "켜짐 · 이상 없음 · 마지막 점검 %s" % at, "")


def _briefing_slot_word(slot, sent, queued, off):
    """오늘 이 슬롯이 어떻게 되었는지 — 단계 꺼짐 → 카톡봇 대기 → 보냄 → 대기 순."""
    if slot in off:
        return "단계 꺼짐"
    if queued.get(slot):
        return "카톡봇 대기"
    if sent.get(slot):
        return "보냄"
    return "대기"


def check_briefing(health=None):
    """아침·저녁 브리핑 — 켜짐 · 슬롯 시각 · 오늘 발송 · 마지막 점검 (읽기만 합니다)."""
    live = _health_part(health, "briefing")
    # 설정 파일의 enabled와 별개로 서버가 브리핑 스레드를 막을 수 있습니다.
    # 새 서버가 보낸 빈 값도 존중하고, 구버전 서버의 '켜짐' 경고는 가리지 않습니다.
    if isinstance(health, dict) and "briefingDisabledBy" in health:
        disabled_by = health["briefingDisabledBy"]
    elif live is None or live.get("enabled") is False:
        disabled_by = company_config.briefing_disabled_by(ROOT)
    else:
        disabled_by = ""
    if disabled_by in ("company", "server"):
        reason = "회사 설정(루틴 제거)" if disabled_by == "company" else "서버 설정"
        return _row("briefing", "아침·저녁 브리핑", OK, "꺼짐 · " + reason)
    times = {}
    sent = {}
    queued = {}
    off = []
    if live is not None:
        enabled = live.get("enabled") is True
        kakao = live.get("sendKakao") is not False
        times = live.get("times") if isinstance(live.get("times"), dict) else {}
        sent = live.get("sentToday") if isinstance(live.get("sentToday"), dict) else {}
        queued = live.get("queuedToday") if isinstance(live.get("queuedToday"), dict) else {}
        raw_off = live.get("off")
        if isinstance(raw_off, (list, tuple, set)):
            off = [str(x) for x in raw_off]
        step_off = live.get("stepOff") if isinstance(live.get("stepOff"), dict) else {}
        for slot in ("morning", "evening"):
            if step_off.get(slot) is True and slot not in off:
                off.append(slot)
        tick = live.get("lastTickAt") or ""
    else:
        saved = _read_json(DATA / BRIEFING_SETTINGS) or {}
        state = _read_json(DATA / BRIEFING_STATE) or {}
        enabled = saved.get("enabled") is not False        # 기본은 켜짐
        kakao = saved.get("sendKakao") is not False
        tick = state.get("lastTickAt") or ""
    if not enabled:
        return _row("briefing", "아침·저녁 브리핑", WARN, "꺼짐",
                    "켜면 아침 점검 · 저녁 검수 시각에 맞춰 카톡 한 장을 남깁니다")
    at = _clock_text(tick)
    mins = _minutes_since(tick) if at else None
    if not at:
        return _row("briefing", "아침·저녁 브리핑", WARN, "켜짐 · 아직 점검 기록 없음",
                    "server.py 를 켜 두면 60초마다 시각을 보고 때가 되면 한 장 보냅니다")
    bits = []
    for slot, label in (("morning", "아침"), ("evening", "저녁")):
        when = times.get(slot) if isinstance(times, dict) else ""
        if when:
            word = _briefing_slot_word(slot, sent, queued, off)
            bits.append("%s %s %s" % (label, _clean(when, 5), word))
    if kakao is False:
        bits.append("카톡은 미리보기만")
    detail = "켜짐" + (" · " + " · ".join(bits) if bits else "")
    if mins is not None and mins > STALE_TICK_MIN:
        return _row("briefing", "아침·저녁 브리핑", WARN, detail + " · 점검 %d분 전" % mins,
                    "브리핑 스레드가 멈췄는지 확인해 주세요 — server.py 를 다시 켜면 다시 돕니다")
    return _row("briefing", "아침·저녁 브리핑", OK, detail + " · 점검 " + at, "")


def check_backup():
    """상태 백업 — 마지막 백업 시각 및 보존 건수 (읽기만 합니다)."""
    bdir = DATA / "backups"
    if (bdir / ".failed").exists():
        return _row("backup", "상태 백업", WARN, "최근 자동 백업 실패",
                    "저장 공간과 쓰기 권한을 확인해 주세요")
    if not bdir.is_dir():
        return _row("backup", "상태 백업", WARN, "백업 폴더 없음",
                    "허브 자동 백업을 확인하거나 python3 scripts/state_backup.py 로 백업을 만들어 주세요")
    valid = []
    for p in bdir.iterdir():
        if not p.is_dir() or not _BACKUP_NAME_RE.match(p.name):
            continue
        try:
            dt = datetime.strptime(p.name, "%Y%m%d-%H%M").replace(tzinfo=KST)
        except ValueError:
            continue
        valid.append((dt, p))
    if not valid:
        return _row("backup", "상태 백업", WARN, "보존된 백업 없음",
                    "python3 scripts/state_backup.py 로 첫 백업을 남겨 주세요")
    valid.sort(key=lambda x: x[0], reverse=True)
    latest_dt, latest_dir = valid[0]
    count = len(valid)
    has_json = any(f.is_file() and f.suffix == ".json" and f.name != "manifest.json"
                   for f in latest_dir.iterdir())
    if not has_json:
        return _row("backup", "상태 백업", WARN,
                    "최근 백업 비어 있음 · 보존 %d건" % count,
                    "data/ 에 상태 파일이 있는지 확인한 뒤 다시 백업해 주세요")
    mins = _minutes_since(latest_dt.isoformat(timespec="seconds"))
    if mins is not None and mins > BACKUP_STALE_HOURS * 60:
        return _row("backup", "상태 백업", WARN,
                    "마지막 백업 %d시간 전 · 보존 %d건" % (mins // 60, count),
                    "24시 자동 루프나 백업 실행이 멈췄는지 확인해 주세요")
    when = "방금" if not mins else ("%d분 전" % mins if mins < 60 else "%d시간 전" % (mins // 60))
    return _row("backup", "상태 백업", OK,
                "최근 %s (%s) · 보존 %d건" % (when, latest_dir.name, count), "")


def check_write():
    tmp = DATA / ".doctor-write.tmp"
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp.write_text("ok", encoding="utf-8")
        tmp.unlink()
        return _row("write", "저장소 쓰기", OK, "data/ 에 쓸 수 있음", "")
    except Exception:                                     # noqa: BLE001
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return _row("write", "저장소 쓰기", FAIL, "data/ 에 쓰지 못함",
                    "폴더 권한(읽기 전용)을 풀어 주세요")


def _http_get(url, timeout=1.5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read(2000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:                                     # noqa: BLE001
        return None, ""


def _health_doc(port, timeout=2.5):
    """서버가 켜져 있으면 /api/health 를 그대로 읽어 둡니다 — 피클 드라이브 · 감시 · 브리핑 상태가
    이미 들어 있습니다. 꺼져 있거나 못 읽으면 None (그때는 설정 · 상태 파일만 읽습니다)."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/health" % port, timeout=timeout) as r:
            raw = r.read(512 * 1024)
        doc = json.loads(raw.decode("utf-8", "replace"))
    except Exception:                                     # noqa: BLE001 — 서버가 없으면 그냥 넘어갑니다
        return None
    return doc if isinstance(doc, dict) else None


def _health_part(health, key):
    part = (health or {}).get(key) if isinstance(health, dict) else None
    return part if isinstance(part, dict) else None


def check_keeper():
    if sys.platform != "win32":
        return _row("keeper", "지킴이 등록", SKIP, "Windows 전용")
    rc, out, err = _run(["schtasks.exe", "/Query", "/TN", "JinKeeper"])
    if rc == 0:
        return _row("keeper", "지킴이 등록", OK, "JinKeeper 등록됨")
    # 권한 오류와 작업 없음 모두 종료 코드 1일 수 있어, 명시적인 응답만 미등록으로 봅니다.
    message = (err or out).casefold()
    if rc in (1, 2) and re.search(
            r"지정[된한] (?:파일|작업)을 찾을 수 없습니다|the system cannot find the file specified"
            r"|작업 이름 .*jinkeeper.*시스템에 없습니다|task(?: name .*jinkeeper.*)? does not exist", message):
        return _row("keeper", "지킴이 등록", WARN, "JinKeeper 등록 안 됨",
                    "자동 실행이 필요할 때만 지킴이를 등록하세요")
    reason = {124: "시간 초과", 126: "실행 실패", 127: "실행 파일 없음"}.get(rc, "종료 코드 %d" % rc)
    return _row("keeper", "지킴이 등록", WARN, "JinKeeper 조회 실패 · schtasks " + reason,
                "작업 스케줄러와 조회 권한을 확인해 주세요")


def check_port(port):
    status, body = _http_get("http://127.0.0.1:%d/api/health" % port)
    if status == 200 and "local-backend" in body:
        return _row("port", "포트 %d" % port, OK, "Jin 서버가 이 포트에서 응답 중",
                    ""), True
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("127.0.0.1", port))
        free = True
    except OSError:
        free = False
    finally:
        s.close()
    if free:
        return _row("port", "포트 %d" % port, OK, "비어 있음 · 서버를 켤 수 있습니다",
                    "start_jin.bat 을 더블클릭하면 이 포트로 뜹니다"), False
    return _row("port", "포트 %d" % port, FAIL, "다른 프로그램이 쓰고 있음",
                "server.py --port 8766 처럼 다른 번호로 열어 보세요"), False


def check_http_guard(port, server_up):
    if not server_up:
        return _row("guard", "HTTP 가드", SKIP, "서버가 꺼져 있어 확인하지 않음", "")
    src_status, _ = _http_get("http://127.0.0.1:%d/sources/meta.json" % port)
    rt_status, _ = _http_get("http://127.0.0.1:%d/data/runtime-state.json" % port)
    ok = src_status in (403, 404) and rt_status in (403, 404)
    return _row("guard", "HTTP 가드", OK if ok else FAIL,
                "sources/ %s · 런타임 JSON %s" % (src_status, rt_status),
                "" if ok else "원천 · 런타임 파일이 HTTP 로 열리고 있습니다. server.py 를 다시 켜 주세요")


def _capacity_row(cid, label, free, total, hint, extra=""):
    used_pct = round(100 * (total - free) / total, 1)
    gib = 1024 ** 3
    detail = "전체 %.2f GB 중 %.2f GB 여유 · %.1f%% 사용" % (total / gib, free / gib, used_pct)
    row = _row(cid, label, WARN if hint else OK, detail + extra, hint)
    row["usedPct"] = used_pct
    return row


def check_memory():
    memory = keepawake.memory_status()
    if memory is None:
        return _row("memory", "메모리", SKIP, "메모리 정보를 읽을 수 없음")
    free, commit = memory.percentages()
    hint = ""
    if free < 15 or commit > 90:
        hint = "작업을 저장하고 사용하지 않는 앱이나 탭을 닫은 뒤 다시 점검하세요."
    return _capacity_row("memory", "메모리", memory.availPhys, memory.totalPhys, hint,
                         " · 커밋 사용 %.1f%%" % commit)


def check_disk():
    try:
        usage = shutil.disk_usage(ROOT)
    except OSError:
        return _row("disk", "저장소 디스크", SKIP, "디스크 정보를 읽을 수 없음")
    if usage.total <= 0 or not 0 <= usage.free <= usage.total:
        return _row("disk", "저장소 디스크", SKIP, "디스크 정보를 읽을 수 없음")
    hint = ""
    if usage.free < 5 * 1024 ** 3:
        hint = "여유 공간이 5 GB 미만입니다. 저장소 설정에서 임시 파일과 오래된 설치 파일을 확인하세요."
    return _capacity_row("disk", "저장소 디스크", usage.free, usage.total, hint)


def check_routine_stop():
    state = _read_json(DATA / "routine-state.local.json") or {}
    pids = set()
    for group in ("runs", "manual"):
        dates = state.get(group)
        if not isinstance(dates, dict):
            continue
        for records in dates.values():
            if not isinstance(records, dict):
                continue
            for record in records.values():
                if isinstance(record, dict):
                    match = re.fullmatch(r"종료 확인 실패 · PID ([0-9]{1,10})", str(record.get("reason")))
                    if match:
                        pids.add(match[1])
    if pids:
        return _row("routineStop", "반복 예약 종료", WARN,
                    "보관 기록에 종료 확인 실패 · PID " + ", ".join(sorted(pids)),
                    "PID는 재사용될 수 있습니다. 실행 기록의 시각과 프로세스 시작 시각을 대조하세요.")
    return _row("routineStop", "반복 예약 종료", OK, "종료 확인 실패 기록 없음")


def check_heavy(health):
    stats = (health or {}).get("heavy")
    if not stats:
        return _row("heavy", "무거운 작업", SKIP, "허브 대기열 정보 없음")
    return _row("heavy", "무거운 작업", WARN if stats["waiting"] >= stats["max"] else OK,
                "실행 %(running)d / %(max)d · 대기 %(waiting)d" % stats)


def run_checks(port=8765, skip_cli=False):
    health = _health_doc(port)               # 서버가 켜져 있으면 그 상태를 그대로 씁니다
    checks = [
        check_python(),
        check_memory(),
        check_heavy(health),
        check_routine_stop(),
        check_disk(),
        check_git(),
        check_gh(),
        check_cli("claude", "Claude CLI", "없어도 내장 로컬 점검(dry-run)으로 계속 돕니다", skip_cli),
        check_cli("codex", "Codex CLI", "없어도 내장 로컬 점검(dry-run)으로 계속 돕니다", skip_cli),
        check_live(),
        check_sources(),
        check_kakaobot(),
        check_manmul(),
        check_pickle_drive(health),
        check_watchdog(health),
        check_keeper(),
        check_briefing(health),
        check_backup(),
        check_write(),
    ]
    port_row, server_up = check_port(port)
    checks.append(port_row)
    checks.append(check_http_guard(port, server_up))

    summary = {
        "ok": sum(1 for c in checks if c["status"] == OK),
        "warn": sum(1 for c in checks if c["status"] == WARN),
        "fail": sum(1 for c in checks if c["status"] == FAIL),
        "skip": sum(1 for c in checks if c["status"] == SKIP),
        "total": len(checks),
    }
    worst = FAIL if summary["fail"] else (WARN if summary["warn"] else OK)
    return {
        "ok": summary["fail"] == 0,
        "schema": "jin-doctor/1",
        "at": now_iso(),
        "port": port,
        "serverUp": server_up,
        "worst": worst,
        "summary": summary,
        "checks": checks,
        "note": "절대 경로 · 계정 · 토큰은 내보내지 않습니다. 있는 도구만 이름과 버전으로 적습니다.",
    }


def main():
    ap = argparse.ArgumentParser(description="Jin PC 환경 자가 진단")
    ap.add_argument("--port", type=int, default=8765, help="확인할 로컬 서버 포트 (기본 8765)")
    ap.add_argument("--json", action="store_true", help="JSON 만 출력")
    ap.add_argument("--skip-cli", action="store_true")
    args = ap.parse_args()
    safe_console()

    doc = run_checks(port=args.port, skip_cli=args.skip_cli)
    if args.json:
        print(json.dumps(doc, ensure_ascii=False))
        return 0 if doc["ok"] else 2

    # 콘솔(cp949 등)이 못 찍는 표시는 글자로 바꿉니다
    mark = {OK: fits("✓", "OK"), WARN: "!", FAIL: fits("✗", "X"), SKIP: fits("‑", "-")}
    print("Jin PC 환경 진단 · %s · 포트 %d" % (doc["at"][11:16], doc["port"]))
    print("─" * 52)
    for c in doc["checks"]:
        if c["id"] == "manmul":
            c = check_manmul(local=True)
        print(" %s %-14s %s" % (mark.get(c["status"], "?"), c["label"], c["detail"]))
        if c["hint"]:
            print("   └ %s" % c["hint"])
    s = doc["summary"]
    print("─" * 52)
    print("정상 %d · 확인 %d · 실패 %d (모두 %d항목)" % (s["ok"], s["warn"], s["fail"], s["total"]))
    return 0 if doc["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
