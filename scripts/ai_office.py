#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 비서실 — 총괄 브리핑 · A~F 팀 할 일 보드 · 협업 담당자 분담.

Jin 웹 UI 의 'AI 비서실'(#office) 탭과 /api/ai-office* API 가 함께 쓰는 저장소 · 업무 규칙입니다.

  · 저장: data/ai_office.json (UTF-8, 임시 파일에 쓴 뒤 os.replace 로 바꿔치기 — 쓰다 죽어도 원본이 남습니다)
  · 파일이 없으면 2026-12-21 기준 팀 구성 · 할 일 · 협업 담당자 기본 시드로 시작합니다.
  · 팀(lead, A~F)과 할 일마다 협업 담당자(assignee)와 분담 대화/루프(channel)를 둡니다.
  · 협업 스튜디오: studio_tasks(협업 작업 카드 — todo/doing/review/done) · studio_logs(협업 대화 로그)
  · 피클 답장: pickle_replies(아리 · 레몬 · 피클3 중 누구에게 보낼 답장을 Jin 에 기록)
  · 진행률: 보드(총괄 브리핑 + A~F 할 일) + 협업 작업을 가중 합산(done=1, review=0.75, doing=0.5, todo=0)

    python3 scripts/ai_office.py                  # 오늘 비서실 요약 (한글 콘솔에서도 안전)
    python3 scripts/ai_office.py --json           # 전체 상태 JSON
    python3 scripts/ai_office.py --data-dir DIR   # 다른 data 폴더로 (시험용)
"""

import argparse
import copy
import json
import os
import re
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
FILENAME = "ai_office.json"
VERSION = 1

TEAM_KEYS = ("lead", "A", "B", "C", "D", "E", "F")
TEAM_LABELS = {"lead": "총괄", "A": "A팀", "B": "B팀", "C": "C팀", "D": "D팀", "E": "E팀", "F": "F팀"}

DEFAULT_ASSIGNEE = "미지정"
ASSIGNEE_PRESETS = (
    "피클",
    "레몬(@pikeul251)",
    "아리(@sagwa16)",
    "피클3(@pikeul314)",
    "클로드",
    "대표님",
    DEFAULT_ASSIGNEE,
)
ASSIGNEE_SPLIT_RE = re.compile(r"\s*[·,/&]\s*")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

MAX_NAME = 80
MAX_ROLE = 80
MAX_STATUS = 30
MAX_MEMO = 1000
MAX_ASSIGNEE = 120
MAX_CHANNEL = 120
MAX_TEXT = 300
MAX_SUMMARY = 2000
MAX_TITLE = 120
MAX_POINTS = 30
MAX_TODOS = 50

# ── 협업 스튜디오 · 피클 답장 ───────────────────────────────────────────────
STUDIO_STATUSES = ("todo", "doing", "review", "done")
STUDIO_STATUS_WEIGHTS = {"done": 4, "review": 3, "doing": 2, "todo": 0}   # 1 · 0.75 · 0.5 · 0 을 4분율 정수로
STUDIO_PRIORITIES = ("high", "normal")
REPLY_PEOPLE = {
    "ari": {"name": "아리", "handle": "@sagwa16"},
    "lemon": {"name": "레몬", "handle": "@pikeul251"},
    "pickle3": {"name": "피클3", "handle": "@pikeul314"},
}
REPLY_STATUSES = ("draft", "saved", "sent")
MAX_STUDIO_TASKS = 100
MAX_STUDIO_LOGS = 200
MAX_REPLIES = 200
MAX_STUDIO_TITLE = 200
MAX_STUDIO_OWNER = 120
MAX_STUDIO_NOTE = 500
MAX_STUDIO_FROM = 120
MAX_STUDIO_TEXT = 500
MAX_REPLY_NAME = 80
MAX_REPLY_HANDLE = 40
MAX_REPLY_CONTEXT = 500
MAX_REPLY_MESSAGE = 1000

DATE_LOCK = threading.RLock()


class OfficeNotFound(ValueError):
    """없는 팀 · 없는 할 일 (HTTP 404)."""


def _now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


def _today_kst():
    return datetime.now(KST).strftime("%Y-%m-%d")


# ── 기본 시드 (downloads/office_teams.json · office_board.json + 협업 담당자) ──
def _seed_teams():
    return {
        "lead": {
            "name": "총괄 피클",
            "role": "AI 팀 총괄",
            "status": "가동",
            "memo": "Jin PR #86~#88·만물웹 #295 리뷰, 수정타운 4채널 게시, 태산그린 내역서 7건 정리까지 마쳤어요.",
            "assignee": "피클",
            "channel": "총괄 브리핑",
            "todos": [],
        },
        "A": {
            "name": "A팀 · Jin",
            "role": "Jin 개발",
            "status": "가동",
            "memo": "PR #86·#87(CI 4/4 통과)·#88 상호 리뷰를 마쳤고, 열린 Jin PR 11건 병합과 피클3 첫 PR을 준비 중이에요.",
            "assignee": "피클 · 아리(@sagwa16) · 피클3(@pikeul314)",
            "channel": "Jin 개발 협업 루프",
            "todos": [
                {"id": "a1", "text": "Jin PR #86·#87(CI 4/4 통과)·#88 상호 리뷰 완료", "done": True,
                 "assignee": "아리(@sagwa16)", "channel": "레몬·아리 개발 협업 루프"},
                {"id": "a2", "text": "Jin 열린 초안 PR 11건 클로드 병합 대기", "done": False,
                 "assignee": "클로드", "channel": "클로드 검토·병합"},
                {"id": "a3", "text": "피클3(@pikeul314) 첫 [초안] PR 과제 선정", "done": False,
                 "assignee": "피클3(@pikeul314)", "channel": "피클3 온보딩"},
            ],
        },
        "B": {
            "name": "B팀 · 홍보",
            "role": "당근·스레드·메타 홍보",
            "status": "가동",
            "memo": "수정타운 4채널 게시·관저동 스레드 교체를 마쳤고, 목상동·한신새여울 당근/카카오맵 게시 승인을 기다려요.",
            "assignee": "피클 · 레몬(@pikeul251)",
            "channel": "홍보 협업 루프",
            "todos": [
                {"id": "b1", "text": "수정타운 4채널 게시 & 관저동 스레드 r29-1 교체 완료", "done": True,
                 "assignee": "피클", "channel": "4채널 게시"},
                {"id": "b2", "text": "목상동 평화로운·한신새여울 당근/카카오맵 게시 승인 대기", "done": False,
                 "assignee": "대표님", "channel": "게시 승인"},
                {"id": "b3", "text": "태산그린 10월 우수관 작업 홍보 원고 작성 (승인 시)", "done": False,
                 "assignee": "레몬(@pikeul251)", "channel": "홍보 초안 검토"},
            ],
        },
        "C": {
            "name": "C팀 · 현장웹·카톡봇",
            "role": "현장웹·카톡봇 개발",
            "status": "가동",
            "memo": "만물웹 PR #295(SEO 90점)와 카톡봇 PR #5 리뷰를 마쳤고, 내일 레몬 GitHub 직접 연결을 앞두고 있어요.",
            "assignee": "피클 · 레몬(@pikeul251) · 클로드",
            "channel": "현장웹·카톡봇 협업",
            "todos": [
                {"id": "c1", "text": "만물웹 실측 SEO 90점 확인 및 PR #295 리뷰 완료", "done": True,
                 "assignee": "피클", "channel": "만물웹 SEO 검토"},
                {"id": "c2", "text": "카톡봇 PR #5 포함 열린 초안 PR 5건 병합 대기", "done": False,
                 "assignee": "클로드", "channel": "클로드 검토·병합"},
                {"id": "c3", "text": "내일(12/22) 레몬(@pikeul251) GitHub 직접 연결 전환", "done": False,
                 "assignee": "레몬(@pikeul251)", "channel": "GitHub 연결"},
            ],
        },
        "D": {
            "name": "D팀 · 정산",
            "role": "숫자·내역서 정리",
            "status": "가동",
            "memo": "태산그린 1~11월 계약서·견적서 7건 금액과 세액을 정리했고, PDF 제작 대상 확인을 기다리고 있어요.",
            "assignee": "피클",
            "channel": "정산·내역서 정리",
            "todos": [
                {"id": "d1", "text": "태산그린아파트 1~11월 계약서·견적서 7건 금액·세액 정리", "done": True,
                 "assignee": "피클", "channel": "태산그린 정산"},
                {"id": "d2", "text": "태산그린 지정 날짜 PDF 내역서 제작 (대상 확정 시)", "done": False,
                 "assignee": "대표님", "channel": "내역서 발주 확인"},
            ],
        },
        "E": {
            "name": "E팀 · 전략",
            "role": "아이디어·숨고 개선",
            "status": "가동",
            "memo": "숨고 프로필 부진 원인을 찾았고, 포트폴리오 등록과 홍보 개선 규칙 적용을 준비하고 있어요.",
            "assignee": "피클",
            "channel": "숨고 개선",
            "todos": [
                {"id": "e1", "text": "숨고 공개 프로필·부진 원인 점검 완료", "done": True,
                 "assignee": "피클", "channel": "숨고 프로필 점검"},
                {"id": "e2", "text": "숨고 소셜 계정 로그인 후 첫 포트폴리오·로켓응답 세팅", "done": False,
                 "assignee": "대표님", "channel": "숨고 프로필"},
                {"id": "e3", "text": "다음 홍보 글부터 카카오맵 상호·스레드 5줄 규칙 반영", "done": False,
                 "assignee": "레몬(@pikeul251)", "channel": "홍보 원고 점검"},
            ],
        },
        "F": {
            "name": "F팀 · 자동화",
            "role": "자동화·루틴 점검",
            "status": "가동",
            "memo": "매일 10·15·20시 6채널 점검과 월 09시 주간 반응 리포트, 30분 개발 협업 루프를 돌리고 있어요.",
            "assignee": "피클 · 아리(@sagwa16)",
            "channel": "자동화·루틴 점검",
            "todos": [
                {"id": "f1", "text": "주간 홍보 채널 반응 요약 리포트 루틴(월 09:00) 신설", "done": True,
                 "assignee": "피클", "channel": "주간 리포트 루틴"},
                {"id": "f2", "text": "피클 초대링크 화요일 반복 정지 · 매일 6채널 점검 가동", "done": True,
                 "assignee": "피클", "channel": "6채널 점검 루틴"},
                {"id": "f3", "text": "12/30 중기부 2027 지원사업 통합공고 확인 대비", "done": False,
                 "assignee": "대표님", "channel": "지원사업 일정"},
            ],
        },
    }


def _seed_briefing(day):
    return {
        "date": day,
        "title": "총괄 실장 브리핑 · AI 비서실 가동 현황",
        "summary": "Jin 초안 PR #86~#88과 만물웹 PR #295 리뷰를 마쳤고, 수정타운 4채널 게시와 "
                   "태산그린 내역서 7건 정리를 완료했어요. 오늘은 클로드 병합 대기 PR과 대표님 승인"
                   "(당근·카카오맵 게시, PDF 내역서 대상)이 남아 있어요.",
        "points": [
            "A팀 — Jin PR #86~#88 상호 리뷰 완료, 열린 초안 PR 11건 병합 대기",
            "B팀 — 수정타운 4채널 게시 완료, 목상동·한신새여울 게시 승인 대기",
            "C팀 — 만물웹 SEO 90점 확인(PR #295), 내일 레몬 GitHub 직접 연결 전환",
            "D팀 — 태산그린 1~11월 계약서·견적서 7건 금액·세액 정리 완료",
            "E·F팀 — 숨고 부진 원인 점검, 주간 리포트·6채널 점검 루틴 가동 중",
        ],
        "todos": [
            {"id": "b1", "text": "목상동·한신새여울 당근/카카오맵 게시 승인", "done": False,
             "assignee": "대표님", "channel": "게시 승인"},
            {"id": "b2", "text": "Jin 열린 초안 PR 클로드 검토·병합 확인", "done": False,
             "assignee": "클로드", "channel": "클로드 검토·병합"},
            {"id": "b3", "text": "내일 레몬(@pikeul251) GitHub 직접 연결 전환 준비", "done": False,
             "assignee": "레몬(@pikeul251)", "channel": "GitHub 연결"},
            {"id": "b4", "text": "태산그린 PDF 내역서 대상 확정", "done": False,
             "assignee": "대표님", "channel": "내역서 발주 확인"},
        ],
    }


def _seed_studio_tasks():
    """협업 스튜디오 기본 작업 카드 — 2026-12-22 03:15 KST 미니앱 시드와 같습니다."""
    return [
        {"id": "st1", "title": "Jin PR #87·#92 (MCP·doc_convert) 최종 CI 4/4 통과",
         "owner": "아리(@sagwa16)", "status": "done", "priority": "high", "due": "2026-12-22",
         "note": "c0c2dd7·3d55a06 모두 테스트 및 CI 4/4 통과, 클로드 병합 대기"},
        {"id": "st2", "title": "Jin PR #86·#88·#93 (paths·backup·heavy_queue) diff PR 완료",
         "owner": "레몬(@pikeul251)", "status": "review", "priority": "high", "due": "2026-12-22",
         "note": "3건 모두 CI 4/4 통과, 클로드 병합 대기"},
        {"id": "st3", "title": "피클3 첫 [초안] PR (pickle3/error-log-edgecases) 착수",
         "owner": "피클3(@pikeul314)", "status": "todo", "priority": "normal", "due": "2026-12-22",
         "note": "error_log 경계 방어·테스트 과제 배정 후 회신 확인 중"},
        {"id": "st4", "title": "레몬 오늘(12/22) GitHub 직접 로그인 전환 (lemon/ 브랜치)",
         "owner": "대표님", "status": "todo", "priority": "normal", "due": "2026-12-22",
         "note": "로그인 완료 후 diff 패치에서 직접 PR 방식으로 전환"},
        {"id": "st5", "title": "만물웹 PR #295 (.dp-note CSS 보완) 및 #291~#294 병합",
         "owner": "클로드", "status": "review", "priority": "high", "due": "2026-12-22",
         "note": "수정타운 사례 + designs 8쪽 보강 (실측 SEO 90점)"},
    ]


def _seed_studio_logs(day=None):
    day = day or _today_kst()
    return [
        {"id": "lg1", "from": "아리(@sagwa16)", "date": day,
         "text": "Jin PR #87(c0c2dd7)·#92(3d55a06) CI 4/4 통과, #89·#90 리뷰 보완 커밋도 푸시 완료했습니다."},
        {"id": "lg2", "from": "레몬(@pikeul251)", "date": day,
         "text": "Jin PR #86·#88·#93(614a440) diff PR 완료, 합동 리뷰 이상 없음. 오늘 GitHub 직접 로그인 전환 예정입니다."},
        {"id": "lg3", "from": "피클3(@pikeul314)", "date": day,
         "text": "pickle3/error-log-edgecases 과제를 배정받았고, 착수 여부를 확인 중입니다."},
        {"id": "lg4", "from": "피클", "date": day,
         "text": "Jin PR #91(PC 진단) main(d471cbc) 머지 완료. 열린 PR 24건은 클로드 병합 대기입니다."},
    ]


def _seed_pickle_feedback():
    """피클 최신 피드백(읽기용) — 미니앱이 쓰던 2026-12-22 03:12 회신을 그대로 둡니다."""
    return [
        {"who": "ari", "name": "아리", "handle": "@sagwa16", "at": "2026-12-22T03:12",
         "inProgress": True, "source": "transcript",
         "title": "2026-12-22 03:12 아리(@sagwa16) 비서와 담당자 분담·대기 작업 확인",
         "summary": "현재 대기 중인 안건은 없고 새 독립 과제를 바로 진행할 수 있는 상태예요. 기존 열린 PR과 파일이 "
                    "겹치지 않는 새 브랜치·새 Draft PR로 분리해 착수하면 된다고 회신했어요."},
        {"who": "lemon", "name": "레몬", "handle": "@pikeul251", "at": "2026-12-22T03:12",
         "inProgress": True, "source": "transcript",
         "title": "2026-12-22 03:12 레몬(@pikeul251) 비서와 담당자 분담·대기 작업 확인",
         "summary": "잔여 한도는 비서가 직접 조회할 수 없고 피클2 님 확인을 기다리는 중이에요. 30분 상시 루프는 어렵더라도 "
                    "요청 단위 과제라면 diff 패치 방식으로 새 작업을 이어서 진행할 수 있다고 회신했어요."},
        {"who": "pickle3", "name": "피클3", "handle": "@pikeul314", "at": "2026-12-22T03:12",
         "inProgress": True, "source": "transcript",
         "title": "2026-12-22 03:12 피클3(@pikeul314) 비서와 담당자 분담·대기 작업 확인",
         "summary": "pickle3/error-log-edgecases 과제는 피클3 님 본인 확인을 기다리는 중이에요. 확인이 확정되는 대로 "
                    "착수 계획과 PR 링크를 먼저 회신하겠다고 전했어요."},
    ]


def default_seed(today=None):
    """파일이 없을 때 처음 저장할 비서실 문서 — 깊은 복사로 내보내 시드가 바깥에서 바뀌지 않게 합니다."""
    day = today or _today_kst()
    return copy.deepcopy({
        "version": VERSION,
        "date": day,
        "updatedAt": _now_iso(),
        "briefing": _seed_briefing(day),
        "teams": _seed_teams(),
        "studio_tasks": _seed_studio_tasks(),
        "studio_logs": _seed_studio_logs(day),
        "pickle_feedback": _seed_pickle_feedback(),
        "pickle_replies": [],
    })


# ── 검증 · 정규화 ──────────────────────────────────────────────────────────
def _text(value, label, *, required=False, max_len=MAX_TEXT, default=None, allow_empty=False):
    if value is None:
        if required:
            raise ValueError("%s을(를) 적어 주세요" % label)
        return default
    if not isinstance(value, str):
        raise ValueError("%s은(는) 문자열이어야 합니다" % label)
    cleaned = value.strip()
    if not cleaned and not allow_empty:
        if required:
            raise ValueError("%s을(를) 적어 주세요" % label)
        return default if default is not None else ""
    if len(cleaned) > max_len:
        raise ValueError("%s은(는) %d자까지 적을 수 있습니다" % (label, max_len))
    return cleaned


def _assignee(value, *, default=DEFAULT_ASSIGNEE):
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValueError("담당자은(는) 문자열이어야 합니다")
    cleaned = value.strip()
    if not cleaned:
        return default
    if len(cleaned) > MAX_ASSIGNEE:
        raise ValueError("담당자은(는) %d자까지 적을 수 있습니다" % MAX_ASSIGNEE)
    return cleaned


def _channel(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("분담 대화/루프은(는) 문자열이어야 합니다")
    cleaned = value.strip()
    if len(cleaned) > MAX_CHANNEL:
        raise ValueError("분담 대화/루프은(는) %d자까지 적을 수 있습니다" % MAX_CHANNEL)
    return cleaned


def _date(value):
    if not isinstance(value, str):
        raise ValueError("날짜는 YYYY-MM-DD 문자열이어야 합니다")
    cleaned = value.strip()
    if not DATE_RE.match(cleaned):
        raise ValueError("날짜는 YYYY-MM-DD 형식이어야 합니다")
    try:
        datetime.strptime(cleaned, "%Y-%m-%d")
    except ValueError:
        raise ValueError("달력에 없는 날짜입니다") from None
    return cleaned


def _team_key(team_key):
    if not isinstance(team_key, str):
        raise ValueError("팀 키가 올바르지 않습니다")
    key = team_key.strip()
    if not key:
        raise ValueError("팀 키를 정해 주세요")
    if key not in TEAM_KEYS:
        raise OfficeNotFound("없는 팀입니다: %s" % key)
    return key


def _todo_id(todo_id):
    if not isinstance(todo_id, str) or not todo_id.strip():
        raise ValueError("할 일 번호를 정해 주세요")
    return todo_id.strip()


def assignee_tokens(value):
    """'피클 · 아리(@sagwa16)' → ['피클', '아리(@sagwa16)'] — 담당자별 묶음·필터용."""
    return [part.strip() for part in ASSIGNEE_SPLIT_RE.split(str(value or "")) if part.strip()]


def matches_assignee(assignee, target):
    """담당자 칸이 target 을 포함하는지 — '피클' 이 '피클3(@pikeul314)' 에 걸리지 않게 토큰으로 겁니다."""
    if not target:
        return True
    return str(target).strip() in assignee_tokens(assignee)


def _next_todo_id(team_key, todos):
    prefix = "b" if team_key == "brief" else team_key.lower()
    used = set()
    highest = 0
    for todo in todos:
        tid = str(todo.get("id") or "")
        used.add(tid)
        match = re.fullmatch(re.escape(prefix) + r"(\d+)", tid)
        if match:
            highest = max(highest, int(match.group(1)))
    n = highest + 1
    while "%s%d" % (prefix, n) in used:
        n += 1
    return "%s%d" % (prefix, n)


def _clean_todo(item, fallback_id):
    """저장된 할 일을 읽을 때 쓰는 너그러운 정리 — 빠진 칸은 기본값으로 채웁니다."""
    if isinstance(item, str):
        item = {"text": item}
    if not isinstance(item, dict):
        return None
    text = item.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    tid = item.get("id")
    tid = tid.strip() if isinstance(tid, str) and tid.strip() else fallback_id
    assignee = item.get("assignee")
    channel = item.get("channel")
    return {
        "id": tid,
        "text": text.strip()[:MAX_TEXT],
        "done": item.get("done") is True,
        "assignee": (assignee.strip()[:MAX_ASSIGNEE] if isinstance(assignee, str) and assignee.strip()
                     else DEFAULT_ASSIGNEE),
        "channel": channel.strip()[:MAX_CHANNEL] if isinstance(channel, str) else "",
    }


def _load_todos(items):
    todos = []
    for i, item in enumerate(items if isinstance(items, list) else []):
        todo = _clean_todo(item, "t%d" % (i + 1))
        if todo is not None:
            todos.append(todo)
    return todos


# ── 협업 스튜디오 · 피클 답장: 읽기용 정리 ─────────────────────────────────
def _clean_date_or_empty(value):
    """YYYY-MM-DD 이거나 빈 값. 잘못된 날짜는 빈 값으로 돌립니다(읽기용)."""
    if not isinstance(value, str):
        return ""
    cleaned = value.strip()
    if not cleaned:
        return ""
    try:
        return _date(cleaned)
    except ValueError:
        return ""


def _clean_studio_task(item, fallback_id):
    if not isinstance(item, dict):
        return None
    title = item.get("title")
    if not isinstance(title, str) or not title.strip():
        return None
    tid = item.get("id")
    tid = tid.strip() if isinstance(tid, str) and tid.strip() else fallback_id
    owner = item.get("owner")
    owner = owner.strip()[:MAX_STUDIO_OWNER] if isinstance(owner, str) and owner.strip() else DEFAULT_ASSIGNEE
    status = item.get("status")
    status = status if status in STUDIO_STATUSES else "todo"
    priority = item.get("priority")
    priority = priority if priority in STUDIO_PRIORITIES else "normal"
    note = item.get("note")
    note = note.strip()[:MAX_STUDIO_NOTE] if isinstance(note, str) else ""
    return {
        "id": tid,
        "title": title.strip()[:MAX_STUDIO_TITLE],
        "owner": owner,
        "status": status,
        "priority": priority,
        "due": _clean_date_or_empty(item.get("due")),
        "note": note,
    }


def _load_studio_tasks(items):
    tasks = []
    for i, item in enumerate(items if isinstance(items, list) else []):
        task = _clean_studio_task(item, "st%d" % (i + 1))
        if task is not None and len(tasks) < MAX_STUDIO_TASKS:
            tasks.append(task)
    return tasks


def _clean_studio_log(item, fallback_id, today=None):
    if not isinstance(item, dict):
        return None
    text = item.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    lid = item.get("id")
    lid = lid.strip() if isinstance(lid, str) and lid.strip() else fallback_id
    sender = item.get("from")
    sender = sender.strip()[:MAX_STUDIO_FROM] if isinstance(sender, str) and sender.strip() else "피클"
    date = _clean_date_or_empty(item.get("date")) or (today or _today_kst())
    return {"id": lid, "from": sender, "date": date, "text": text.strip()[:MAX_STUDIO_TEXT]}


def _load_studio_logs(items, today=None):
    logs = []
    for i, item in enumerate(items if isinstance(items, list) else []):
        log = _clean_studio_log(item, "lg%d" % (i + 1), today)
        if log is not None and len(logs) < MAX_STUDIO_LOGS:
            logs.append(log)
    return logs


def _clean_context(value):
    """답장 근거는 짧은 글 또는 {at, title, summary} 객체 — 한 줄 글(500자 이내)로 맞춥니다."""
    if value is None:
        return ""
    if isinstance(value, dict):
        parts = []
        for key in ("at", "title", "summary"):
            part = value.get(key)
            if isinstance(part, str) and part.strip():
                parts.append(part.strip())
        return " · ".join(parts)[:MAX_REPLY_CONTEXT]
    if isinstance(value, str):
        return value.strip()[:MAX_REPLY_CONTEXT]
    raise ValueError("답장 근거(context)는 문자열이어야 합니다")


def _clean_reply(item, fallback_id):
    if not isinstance(item, dict):
        return None
    message = item.get("message")
    if not isinstance(message, str) or not message.strip():
        return None
    who = item.get("who")
    who = who.strip()[:30] if isinstance(who, str) and who.strip() else ""
    if not who:
        return None
    info = REPLY_PEOPLE.get(who, {})
    name = item.get("name")
    name = name.strip()[:MAX_REPLY_NAME] if isinstance(name, str) and name.strip() else info.get("name", who)
    handle = item.get("handle")
    handle = handle.strip()[:MAX_REPLY_HANDLE] if isinstance(handle, str) and handle.strip() else info.get("handle", "")
    rid = item.get("id")
    rid = rid.strip() if isinstance(rid, str) and rid.strip() else fallback_id
    try:
        context = _clean_context(item.get("context"))
    except ValueError:
        context = ""
    created = item.get("createdAt")
    created = created.strip()[:40] if isinstance(created, str) and created.strip() else _now_iso()
    status = item.get("status")
    status = status if status in REPLY_STATUSES else "saved"
    return {
        "id": rid,
        "who": who,
        "name": name,
        "handle": handle,
        "context": context,
        "message": message.strip()[:MAX_REPLY_MESSAGE],
        "createdAt": created,
        "status": status,
    }


def _load_replies(items):
    replies = []
    for i, item in enumerate(items if isinstance(items, list) else []):
        reply = _clean_reply(item, "rp%d" % (i + 1))
        if reply is not None and len(replies) < MAX_REPLIES:
            replies.append(reply)
    return replies


def _normalize(raw, today=None):
    """저장 파일을 지금 형식으로 맞춥니다 — 빠진 팀·칸은 시드에서 채웁니다(지운 기록이 생기지 않게)."""
    seed = default_seed(today)
    if not isinstance(raw, dict):
        return seed
    doc_date = seed["date"]
    if isinstance(raw.get("date"), str) and DATE_RE.match(raw.get("date", "")):
        try:
            doc_date = _date(raw["date"])
        except ValueError:
            pass
    doc = {
        "version": VERSION,
        "date": doc_date,
        "updatedAt": raw.get("updatedAt") if isinstance(raw.get("updatedAt"), str) and raw.get("updatedAt") else _now_iso(),
        "briefing": seed["briefing"],
        "teams": {},
    }
    raw_brief = raw.get("briefing") if isinstance(raw.get("briefing"), dict) else {}
    brief = copy.deepcopy(seed["briefing"])          # 시드와 같은 dict 를 고치지 않게 복사
    if isinstance(raw_brief.get("date"), str) and DATE_RE.match(raw_brief.get("date", "")):
        try:
            brief["date"] = _date(raw_brief["date"])
        except ValueError:
            pass
    for field, max_len, allow_empty in (("title", MAX_TITLE, False), ("summary", MAX_SUMMARY, False)):
        value = raw_brief.get(field)
        if isinstance(value, str) and (value.strip() or allow_empty):
            brief[field] = value.strip()[:max_len]
    if isinstance(raw_brief.get("points"), list):
        points = [p.strip()[:MAX_TEXT] for p in raw_brief["points"] if isinstance(p, str) and p.strip()]
        brief["points"] = points[:MAX_POINTS]
    if isinstance(raw_brief.get("todos"), list):
        brief["todos"] = _load_todos(raw_brief["todos"])
    doc["briefing"] = brief
    raw_teams = raw.get("teams") if isinstance(raw.get("teams"), dict) else {}
    for key in TEAM_KEYS:
        base = seed["teams"][key]
        raw_team = raw_teams.get(key) if isinstance(raw_teams.get(key), dict) else {}
        team = copy.deepcopy(base)                   # todos 목록까지 따로 갖도록 깊은 복사
        for field, max_len in (("name", MAX_NAME), ("role", MAX_ROLE), ("status", MAX_STATUS),
                               ("memo", MAX_MEMO), ("assignee", MAX_ASSIGNEE), ("channel", MAX_CHANNEL)):
            value = raw_team.get(field)
            if isinstance(value, str):
                if field == "memo":
                    team[field] = value.strip()[:max_len]
                elif value.strip():
                    team[field] = value.strip()[:max_len]
        if isinstance(raw_team.get("todos"), list):
            team["todos"] = _load_todos(raw_team["todos"])
        doc["teams"][key] = team
    # 협업 스튜디오 · 피클 답장 — 예전 파일(이 칸이 없음)에는 시드로 채웁니다.
    # 빈 목록([])은 사용자가 지운 상태이므로 그대로 둡니다.
    if isinstance(raw.get("studio_tasks"), list):
        doc["studio_tasks"] = _load_studio_tasks(raw["studio_tasks"])
    else:
        doc["studio_tasks"] = copy.deepcopy(seed["studio_tasks"])
    if isinstance(raw.get("studio_logs"), list):
        doc["studio_logs"] = _load_studio_logs(raw["studio_logs"], today)
    else:
        doc["studio_logs"] = copy.deepcopy(seed["studio_logs"])
    if isinstance(raw.get("pickle_feedback"), list):
        feedback = []
        for fb in raw["pickle_feedback"]:
            if isinstance(fb, dict) and isinstance(fb.get("who"), str) and fb.get("who").strip():
                feedback.append(copy.deepcopy(fb))
        doc["pickle_feedback"] = feedback[:10] if feedback else copy.deepcopy(seed["pickle_feedback"])
    else:
        doc["pickle_feedback"] = copy.deepcopy(seed["pickle_feedback"])
    if isinstance(raw.get("pickle_replies"), list):
        doc["pickle_replies"] = _load_replies(raw["pickle_replies"])
    else:
        doc["pickle_replies"] = copy.deepcopy(seed["pickle_replies"])
    return doc


def _stats(doc):
    brief = doc["briefing"].get("todos") or []
    todos = [todo for key in TEAM_KEYS for todo in doc["teams"][key].get("todos", [])]
    total = len(todos) + len(brief)
    done = sum(1 for todo in todos + brief if todo.get("done"))
    return {"teams": len(TEAM_KEYS), "todos": total, "done": done, "open": total - done}


def _round_half_up(numer, denom):
    """반올림(%) — 화면(Math.round)과 같은 결과가 나오게 정수로 계산합니다."""
    if denom <= 0:
        return 0
    return (numer * 200 + denom) // (2 * denom)


def _board_rows(doc):
    """보드 할 일 — 총괄 브리핑 할 일 + 팀(lead, A~F) 할 일."""
    rows = []
    for todo in (doc["briefing"].get("todos") or []):
        rows.append(("brief", todo))
    for key in TEAM_KEYS:
        for todo in doc["teams"][key].get("todos", []):
            rows.append((key, todo))
    return rows


def progress_stats(doc):
    """종합 진행률 — 보드 완료 + 협업 작업 가중(done 1 · review 0.75 · doing 0.5 · todo 0).

    화면의 실시간 재계산과 같은 공식입니다. 반올림은 4분율 정수로 계산합니다.
    """
    rows = _board_rows(doc)
    board_total = len(rows)
    board_done = sum(1 for _, todo in rows if todo.get("done"))
    counts = {key: 0 for key in STUDIO_STATUSES}
    for task in doc.get("studio_tasks") or []:
        key = task.get("status") if task.get("status") in STUDIO_STATUSES else "todo"
        counts[key] += 1
    studio_total = sum(counts.values())
    studio_quarters = sum(STUDIO_STATUS_WEIGHTS[key] * counts[key] for key in STUDIO_STATUSES)
    studio_weighted = studio_quarters / 4.0
    total = board_total + studio_total
    done_quarters = board_done * 4 + studio_quarters
    pct = _round_half_up(done_quarters, total * 4)

    team_pct = {}
    for key in TEAM_KEYS:
        if key == "lead":
            n, d = board_total, board_done
        else:
            todos = doc["teams"][key].get("todos", [])
            n = len(todos)
            d = sum(1 for todo in todos if todo.get("done"))
        team_pct[key] = {"done": d, "total": n, "pct": _round_half_up(d, n)}

    approvals = []
    for key, todo in rows:
        if todo.get("done") or not matches_assignee(todo.get("assignee"), "대표님"):
            continue
        if key == "brief":
            tag, field = "총괄 브리핑", "ops"
        else:
            tag = doc["teams"][key].get("name") or TEAM_LABELS.get(key, key)
            field = "ops" if key in ("B", "D", "E", "F") else "dev"
        approvals.append({"tag": tag, "text": todo.get("text", ""), "field": field, "kind": "todo", "team": key})
    for task in doc.get("studio_tasks") or []:
        if task.get("status") != "done" and matches_assignee(task.get("owner"), "대표님"):
            approvals.append({"tag": "협업 스튜디오", "text": task.get("title", ""), "field": "collab",
                             "kind": "studio", "team": task.get("id", "")})

    return {
        "pct": pct,
        "total": total,
        "done": board_done + counts["done"],
        "active": counts["review"] + counts["doing"],
        "wait": (board_total - board_done) + counts["todo"],
        "board": {"done": board_done, "total": board_total, "pct": _round_half_up(board_done, board_total)},
        "studio": {
            "done": counts["done"], "review": counts["review"], "doing": counts["doing"], "todo": counts["todo"],
            "total": studio_total, "weighted": studio_weighted,
            "pct": _round_half_up(studio_quarters, studio_total * 4),
        },
        "teams": team_pct,
        "approvals": approvals,
        "approvalCount": len(approvals),
        "weights": {"done": 1, "review": 0.75, "doing": 0.5, "todo": 0},
    }


def public_state(doc):
    """바깥에 돌려주는 상태 — 문서를 그대로 넘기지 않고 깊은 복사해, 반환값을 고쳐도 내부 상태가 오염되지 않습니다."""
    state = {
        "ok": True,
        "version": VERSION,
        "date": doc["date"],
        "updatedAt": doc["updatedAt"],
        "briefing": copy.deepcopy(doc["briefing"]),
        "teams": copy.deepcopy(doc["teams"]),
        "teamOrder": list(TEAM_KEYS),
        "assignees": list(ASSIGNEE_PRESETS),
        "studioTasks": copy.deepcopy(doc.get("studio_tasks") or []),
        "studioLogs": copy.deepcopy(doc.get("studio_logs") or []),
        "pickleFeedback": copy.deepcopy(doc.get("pickle_feedback") or []),
        "pickleReplies": copy.deepcopy(doc.get("pickle_replies") or []),
        "studioStatuses": list(STUDIO_STATUSES),
        "studioPriorities": list(STUDIO_PRIORITIES),
        "replyPeople": copy.deepcopy(REPLY_PEOPLE),
        "replyStatuses": list(REPLY_STATUSES),
    }
    state["stats"] = _stats(doc)
    state["progress"] = progress_stats(doc)
    return state


# ── 파일 입출력 (UTF-8 · tmp + replace) ────────────────────────────────────
def office_path(data_dir=None):
    base = Path(data_dir) if data_dir is not None else DATA_DIR
    return base / FILENAME


def _save(doc, data_dir=None):
    path = office_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        # 쓰다 실패하면 반쯤 쓴 임시 파일을 남기지 않고 원래 오류를 그대로 올립니다.
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _load(data_dir=None, today=None):
    path = office_path(data_dir)
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        doc = default_seed(today)
        _save(doc, data_dir)
        return doc
    except (OSError, ValueError):
        raw = None
    if not isinstance(raw, dict):
        # 깨진 파일은 지우지 않고 곁에 남겨 둔 뒤 기본 시드로 다시 시작합니다.
        try:
            if path.is_file():
                path.with_name(path.name + ".broken").write_bytes(path.read_bytes())
        except OSError:
            pass
        doc = default_seed(today)
        _save(doc, data_dir)
        return doc
    return _normalize(raw, today)


def _mutate(data_dir, change):
    with DATE_LOCK:
        doc = _load(data_dir)
        result = change(doc)
        if result is not False:
            doc["updatedAt"] = _now_iso()
            _save(doc, data_dir)
        return public_state(doc)


# ── 공개 동작 ──────────────────────────────────────────────────────────────
def get_office_state(data_dir=None, today=None):
    """비서실 전체 상태 — 파일이 없으면 기본 시드를 만들어 저장한 뒤 돌려줍니다."""
    with DATE_LOCK:
        return public_state(_load(data_dir, today))


def update_team(team_key, name=None, role=None, status=None, memo=None,
                assignee=None, channel=None, data_dir=None):
    """팀 이름 · 역할 · 상태 · 메모 · 협업 담당자 · 분담 대화/루프를 바꿉니다."""
    key = _team_key(team_key)
    patch = {}
    if name is not None:
        patch["name"] = _text(name, "팀 이름", required=True, max_len=MAX_NAME)
    if role is not None:
        patch["role"] = _text(role, "역할", required=True, max_len=MAX_ROLE)
    if status is not None:
        patch["status"] = _text(status, "상태", required=True, max_len=MAX_STATUS)
    if memo is not None:
        patch["memo"] = _text(memo, "메모", max_len=MAX_MEMO, allow_empty=True)
    if assignee is not None:
        patch["assignee"] = _assignee(assignee)
    if channel is not None:
        patch["channel"] = _channel(channel)
    if not patch:
        raise ValueError("바꿀 팀 정보를 골라 주세요")

    def change(doc):
        doc["teams"][key].update(patch)

    return _mutate(data_dir, change)


def add_todo(team_key, text, assignee=None, channel="", data_dir=None):
    """팀에 새 할 일을 더합니다 — 담당자(assignee)와 분담 대화/루프(channel)를 바로 고릅니다."""
    key = _team_key(team_key)
    cleaned = _text(text, "할 일", required=True, max_len=MAX_TEXT)
    who = _assignee(assignee)
    room = _channel(channel)
    created = {}

    def change(doc):
        todos = doc["teams"][key]["todos"]
        if len(todos) >= MAX_TODOS:
            raise ValueError("팀 할 일은 %d개까지 둘 수 있습니다" % MAX_TODOS)
        todo = {
            "id": _next_todo_id(key, todos),
            "text": cleaned,
            "done": False,
            "assignee": who,
            "channel": room,
        }
        todos.append(todo)
        created.update(todo)

    return _mutate(data_dir, change)


def toggle_todo(team_key, todo_id, done=None, data_dir=None):
    """할 일을 완료/미완료로 바꿉니다. done 을 주지 않으면 지금 상태를 뒤집습니다."""
    key = _team_key(team_key)
    tid = _todo_id(todo_id)
    if done is not None and type(done) is not bool:
        raise ValueError("done 은 true 또는 false 여야 합니다")

    def change(doc):
        for todo in doc["teams"][key]["todos"]:
            if todo.get("id") == tid:
                todo["done"] = (not todo.get("done")) if done is None else done
                return
        raise OfficeNotFound("없는 할 일입니다: %s" % tid)

    return _mutate(data_dir, change)


def update_todo(team_key, todo_id, text=None, assignee=None, channel=None,
                done=None, data_dir=None):
    """할 일의 내용 · 담당자 · 분담 대화/루프 · 완료 여부를 고칩니다."""
    key = _team_key(team_key)
    tid = _todo_id(todo_id)
    patch = {}
    if text is not None:
        patch["text"] = _text(text, "할 일", required=True, max_len=MAX_TEXT)
    if assignee is not None:
        patch["assignee"] = _assignee(assignee)
    if channel is not None:
        patch["channel"] = _channel(channel)
    if done is not None:
        if type(done) is not bool:
            raise ValueError("done 은 true 또는 false 여야 합니다")
        patch["done"] = done
    if not patch:
        raise ValueError("바꿀 할 일 내용을 골라 주세요")

    def change(doc):
        for todo in doc["teams"][key]["todos"]:
            if todo.get("id") == tid:
                todo.update(patch)
                return
        raise OfficeNotFound("없는 할 일입니다: %s" % tid)

    return _mutate(data_dir, change)


def delete_todo(team_key, todo_id, data_dir=None):
    """팀에서 할 일을 지웁니다."""
    key = _team_key(team_key)
    tid = _todo_id(todo_id)

    def change(doc):
        todos = doc["teams"][key]["todos"]
        for i, todo in enumerate(todos):
            if todo.get("id") == tid:
                todos.pop(i)
                return
        raise OfficeNotFound("없는 할 일입니다: %s" % tid)

    return _mutate(data_dir, change)


def _briefing_todos_input(todos):
    if not isinstance(todos, (list, tuple)):
        raise ValueError("브리핑 할 일은 목록이어야 합니다")
    if len(todos) > MAX_TODOS:
        raise ValueError("브리핑 할 일은 %d개까지 둘 수 있습니다" % MAX_TODOS)
    cleaned = []
    for i, item in enumerate(todos):
        if isinstance(item, str):
            item = {"text": item}
        if not isinstance(item, dict):
            raise ValueError("브리핑 할 일 형식이 올바르지 않습니다")
        text = _text(item.get("text"), "브리핑 할 일", required=True, max_len=MAX_TEXT)
        done = item.get("done", False)
        if type(done) is not bool:
            raise ValueError("done 은 true 또는 false 여야 합니다")
        tid = item.get("id")
        if tid is not None and not isinstance(tid, str):
            raise ValueError("할 일 번호가 올바르지 않습니다")
        cleaned.append({
            "id": (tid.strip() if isinstance(tid, str) and tid.strip() else "b%d" % (i + 1)),
            "text": text,
            "done": done,
            "assignee": _assignee(item.get("assignee")),
            "channel": _channel(item.get("channel")),
        })
    # 번호가 겹치면 뒤엣것을 새 번호로 바꿉니다.
    used = set()
    for todo in cleaned:
        if todo["id"] in used:
            todo["id"] = _next_todo_id("brief", cleaned)
        used.add(todo["id"])
    return cleaned


def update_briefing(title=None, summary=None, points=None, todos=None,
                    date=None, data_dir=None):
    """총괄 브리핑의 제목 · 요약 · 핵심 항목 · 할 일 · 날짜를 고칩니다."""
    patch = {}
    if title is not None:
        patch["title"] = _text(title, "브리핑 제목", required=True, max_len=MAX_TITLE)
    if summary is not None:
        patch["summary"] = _text(summary, "브리핑 요약", required=True, max_len=MAX_SUMMARY)
    if points is not None:
        if not isinstance(points, (list, tuple)):
            raise ValueError("핵심 항목은 목록이어야 합니다")
        if len(points) > MAX_POINTS:
            raise ValueError("핵심 항목은 %d개까지 둘 수 있습니다" % MAX_POINTS)
        cleaned = [_text(p, "핵심 항목", required=True, max_len=MAX_TEXT) for p in points]
        patch["points"] = cleaned
    if todos is not None:
        patch["todos"] = _briefing_todos_input(todos)
    if date is not None:
        patch["date"] = _date(date)
    if not patch:
        raise ValueError("바꿀 브리핑 항목을 골라 주세요")

    def change(doc):
        doc["briefing"].update(patch)
        if "date" in patch:
            doc["date"] = patch["date"]

    return _mutate(data_dir, change)


# ── 협업 스튜디오 · 피클 답장: 바꾸기 ─────────────────────────────────────
def _next_id(prefix, items):
    used = set()
    highest = 0
    for item in items:
        iid = str(item.get("id") or "")
        used.add(iid)
        match = re.fullmatch(re.escape(prefix) + r"(\d+)", iid)
        if match:
            highest = max(highest, int(match.group(1)))
    n = highest + 1
    while "%s%d" % (prefix, n) in used:
        n += 1
    return "%s%d" % (prefix, n)


def _studio_title(value):
    return _text(value, "협업 작업 제목", required=True, max_len=MAX_STUDIO_TITLE)


def _studio_owner(value):
    if value is None:
        return DEFAULT_ASSIGNEE
    if not isinstance(value, str):
        raise ValueError("담당자은(는) 문자열이어야 합니다")
    cleaned = value.strip()
    if not cleaned:
        return DEFAULT_ASSIGNEE
    if len(cleaned) > MAX_STUDIO_OWNER:
        raise ValueError("담당자은(는) %d자까지 적을 수 있습니다" % MAX_STUDIO_OWNER)
    return cleaned


def _studio_status(value, *, default="todo"):
    if value is None:
        return default
    if not isinstance(value, str) or value.strip() not in STUDIO_STATUSES:
        raise ValueError("상태는 todo · doing · review · done 중 하나여야 합니다")
    return value.strip()


def _studio_priority(value):
    if value is None:
        return "normal"
    if not isinstance(value, str) or value.strip() not in STUDIO_PRIORITIES:
        raise ValueError("우선순위는 high · normal 중 하나여야 합니다")
    return value.strip()


def _studio_due(value, *, default=""):
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValueError("날짜는 YYYY-MM-DD 문자열이어야 합니다")
    cleaned = value.strip()
    if not cleaned:
        return ""
    return _date(cleaned)


def _studio_note(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("진행 메모은(는) 문자열이어야 합니다")
    cleaned = value.strip()
    if len(cleaned) > MAX_STUDIO_NOTE:
        raise ValueError("진행 메모은(는) %d자까지 적을 수 있습니다" % MAX_STUDIO_NOTE)
    return cleaned


def _task_id(task_id):
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("협업 작업 번호를 정해 주세요")
    return task_id.strip()


def add_studio_task(title, owner=None, status="todo", priority="normal", due="", note="", data_dir=None):
    """협업 스튜디오에 새 작업 카드를 맨 앞에 더합니다."""
    cleaned_title = _studio_title(title)
    cleaned_owner = _studio_owner(owner)
    cleaned_status = _studio_status(status, default="todo")
    cleaned_priority = _studio_priority(priority)
    cleaned_due = _studio_due(due)
    cleaned_note = _studio_note(note)

    def change(doc):
        tasks = doc["studio_tasks"]
        if len(tasks) >= MAX_STUDIO_TASKS:
            raise ValueError("협업 작업은 %d개까지 둘 수 있습니다" % MAX_STUDIO_TASKS)
        tasks.insert(0, {
            "id": _next_id("st", tasks),
            "title": cleaned_title,
            "owner": cleaned_owner,
            "status": cleaned_status,
            "priority": cleaned_priority,
            "due": cleaned_due,
            "note": cleaned_note,
        })

    return _mutate(data_dir, change)


def update_studio_task(task_id, title=None, owner=None, status=None, priority=None,
                       due=None, note=None, data_dir=None):
    """협업 작업의 제목 · 담당 · 상태 · 우선순위 · 날짜 · 메모를 고칩니다."""
    tid = _task_id(task_id)
    patch = {}
    if title is not None:
        patch["title"] = _studio_title(title)
    if owner is not None:
        patch["owner"] = _studio_owner(owner)
    if status is not None:
        patch["status"] = _studio_status(status)
    if priority is not None:
        patch["priority"] = _studio_priority(priority)
    if due is not None:
        patch["due"] = _studio_due(due)
    if note is not None:
        patch["note"] = _studio_note(note)
    if not patch:
        raise ValueError("바꿀 협업 작업 내용을 골라 주세요")

    def change(doc):
        for task in doc["studio_tasks"]:
            if task.get("id") == tid:
                task.update(patch)
                return
        raise OfficeNotFound("없는 협업 작업입니다: %s" % tid)

    return _mutate(data_dir, change)


def delete_studio_task(task_id, data_dir=None):
    """협업 작업 하나를 지웁니다."""
    tid = _task_id(task_id)

    def change(doc):
        tasks = doc["studio_tasks"]
        for i, task in enumerate(tasks):
            if task.get("id") == tid:
                tasks.pop(i)
                return
        raise OfficeNotFound("없는 협업 작업입니다: %s" % tid)

    return _mutate(data_dir, change)


def add_studio_log(text, from_=None, date=None, data_dir=None):
    """협업 대화 로그를 맨 앞에 기록합니다."""
    cleaned_text = _text(text, "협업 로그 내용", required=True, max_len=MAX_STUDIO_TEXT)
    if from_ is None:
        cleaned_from = "피클"
    else:
        cleaned_from = _text(from_, "기록한 사람", required=True, max_len=MAX_STUDIO_FROM)
    cleaned_date = _date(date) if date is not None else _today_kst()

    def change(doc):
        logs = doc["studio_logs"]
        logs.insert(0, {
            "id": _next_id("lg", logs),
            "from": cleaned_from,
            "date": cleaned_date,
            "text": cleaned_text,
        })
        if len(logs) > MAX_STUDIO_LOGS:
            del logs[MAX_STUDIO_LOGS:]

    return _mutate(data_dir, change)


def delete_studio_log(log_id, data_dir=None):
    """협업 로그 한 줄을 지웁니다."""
    lid = _task_id(log_id)

    def change(doc):
        logs = doc["studio_logs"]
        for i, log in enumerate(logs):
            if log.get("id") == lid:
                logs.pop(i)
                return
        raise OfficeNotFound("없는 협업 로그입니다: %s" % lid)

    return _mutate(data_dir, change)


def _reply_who(value):
    if not isinstance(value, str) or value.strip() not in REPLY_PEOPLE:
        raise ValueError("답장 대상은 ari(아리) · lemon(레몬) · pickle3(피클3) 중 하나여야 합니다")
    return value.strip()


def _reply_status(value, *, default="saved"):
    if value is None:
        return default
    if not isinstance(value, str) or value.strip() not in REPLY_STATUSES:
        raise ValueError("답장 상태는 draft · saved · sent 중 하나여야 합니다")
    return value.strip()


def _reply_message(value):
    return _text(value, "답장 내용", required=True, max_len=MAX_REPLY_MESSAGE)


def _reply_id(reply_id):
    if not isinstance(reply_id, str) or not reply_id.strip():
        raise ValueError("답장 번호를 정해 주세요")
    return reply_id.strip()


def add_pickle_reply(who, message, name=None, handle=None, context=None, status=None, data_dir=None):
    """피클(아리 · 레몬 · 피클3)에게 보낼 대표님 답장을 Jin 에 기록합니다."""
    cleaned_who = _reply_who(who)
    info = REPLY_PEOPLE[cleaned_who]
    cleaned_message = _reply_message(message)
    cleaned_name = _text(name, "이름", required=True, max_len=MAX_REPLY_NAME) if name is not None else info["name"]
    cleaned_handle = (_text(handle, "핸들", required=True, max_len=MAX_REPLY_HANDLE)
                      if handle is not None else info["handle"])
    cleaned_context = _clean_context(context)
    cleaned_status = _reply_status(status)
    created = _now_iso()

    def change(doc):
        replies = doc["pickle_replies"]
        replies.insert(0, {
            "id": _next_id("rp", replies),
            "who": cleaned_who,
            "name": cleaned_name,
            "handle": cleaned_handle,
            "context": cleaned_context,
            "message": cleaned_message,
            "createdAt": created,
            "status": cleaned_status,
        })
        if len(replies) > MAX_REPLIES:
            del replies[MAX_REPLIES:]

    return _mutate(data_dir, change)


def update_pickle_reply(reply_id, message=None, status=None, context=None, data_dir=None):
    """기록한 피클 답장의 내용 · 상태 · 근거를 고칩니다."""
    rid = _reply_id(reply_id)
    patch = {}
    if message is not None:
        patch["message"] = _reply_message(message)
    if status is not None:
        patch["status"] = _reply_status(status)
    if context is not None:
        patch["context"] = _clean_context(context)
    if not patch:
        raise ValueError("바꿀 답장 내용을 골라 주세요")

    def change(doc):
        for reply in doc["pickle_replies"]:
            if reply.get("id") == rid:
                reply.update(patch)
                return
        raise OfficeNotFound("없는 답장입니다: %s" % rid)

    return _mutate(data_dir, change)


def delete_pickle_reply(reply_id, data_dir=None):
    """기록한 피클 답장 하나를 지웁니다."""
    rid = _reply_id(reply_id)

    def change(doc):
        replies = doc["pickle_replies"]
        for i, reply in enumerate(replies):
            if reply.get("id") == rid:
                replies.pop(i)
                return
        raise OfficeNotFound("없는 답장입니다: %s" % rid)

    return _mutate(data_dir, change)


# ── CLI ────────────────────────────────────────────────────────────────────
def _emit(text):
    """cp949 콘솔 · pythonw 에서도 멈추지 않게 출력합니다 (server.py 의 say 와 같은 방식)."""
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
        pass


def summary_text(state):
    stats = state["stats"]
    lines = [
        "AI 비서실 · %s (팀 %d · 할 일 %d건 · 완료 %d건)" % (
            state["date"], stats["teams"], stats["todos"], stats["done"]),
        "브리핑: " + state["briefing"]["title"],
    ]
    for key in state["teamOrder"]:
        team = state["teams"][key]
        open_n = sum(1 for todo in team["todos"] if not todo["done"])
        lines.append("%s %s [%s] 담당 %s · 대화 %s · 남은 할 일 %d건" % (
            TEAM_LABELS.get(key, key), team["name"], team["status"],
            team["assignee"], team["channel"] or "-", open_n))
    prog = state.get("progress") or {}
    studio = prog.get("studio") or {}
    lines.append("종합 진행률 %d%% · 보드 %d/%d · 협업 스튜디오 %d건(완료 %d · 검토 %d · 진행 %d · 대기 %d) · 대표 승인 대기 %d건 · 피클 답장 %d건" % (
        prog.get("pct", 0), (prog.get("board") or {}).get("done", 0), (prog.get("board") or {}).get("total", 0),
        studio.get("total", 0), studio.get("done", 0), studio.get("review", 0), studio.get("doing", 0),
        studio.get("todo", 0), prog.get("approvalCount", 0), len(state.get("pickleReplies") or [])))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Jin AI 비서실 상태")
    parser.add_argument("--json", action="store_true", help="전체 상태 JSON 출력")
    parser.add_argument("--data-dir", default=None, help="ai_office.json 이 있는 data 폴더")
    args = parser.parse_args(argv)
    state = get_office_state(data_dir=args.data_dir)
    if args.json:
        _emit(json.dumps(state, ensure_ascii=False))
    else:
        _emit(summary_text(state))
    return 0


if __name__ == "__main__":
    sys.exit(main())
