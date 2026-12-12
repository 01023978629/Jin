#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin v5.5 — 실제 AI 코딩 · 초안 실행 엔진 (scripts/ai_runner.py)

표준 라이브러리만 씁니다. pip 패키지 0개.

하는 일
  · 지시 유형(auto · coding · content · sync · doctor · cli)과 대상 저장소
    (Jin · manmool · hyeonjang)를 받아 **실제로** 실행합니다.
  · coding : claude / codex CLI 가 있으면 비대화형(live-cli · 60초 제한)으로 돌리고,
             없으면 저장소의 git status · 최근 커밋 · py_compile · unittest · JSON 검사 ·
             node --check 를 실제로 실행합니다(local-check).
  · content: data/live-state.json 의 최신 현장과 금지 문구 규칙으로 채널별 마크다운 초안
             (data/generated/{run_id}.md)을 실제로 만들고 동·호수 · 고객명 · 원청명 ·
             금지 문구 · 연락처 가드를 검증합니다(generated-draft). 게시는 하지 않습니다.
  · sync · doctor : server.py 의 실행기를 그대로 쓰고 결과를 실행 기록에 남깁니다.
  · 모든 실행 상세(프롬프트 · 모드 · 종료코드 · 소요시간 · 출력 요약 · diff_stat ·
    초안 ID · 가드 결과)를 data/ai-runs/{run_id}.json 에 저장합니다.
    절대 경로 · 토큰 · 주민번호 · 동·호수 · 이메일은 마스킹합니다.

지키는 선
  · 외부 채널 게시 · 푸시 · 결제는 하지 않습니다. 초안과 점검 결과만 만듭니다.
  · 커밋 · 푸시도 하지 않습니다. 변경은 작업 폴더에만 남깁니다.
  · CLI 가 없는 PC 에서도 죽지 않고 local-check 로 내려갑니다.

단독 실행
    python3 scripts/ai_runner.py --kind content --repo Jin --text "대종로 사례 초안" --json
    python3 scripts/ai_runner.py --kind coding  --repo Jin --text "문법 검사"
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RUNS_DIR = DATA / "ai-runs"
GEN_DIR = DATA / "generated"
LIVE_FILE = DATA / "live-state.json"
RUNTIME_FILE = DATA / "runtime-state.json"
REPO_PATHS_FILE = DATA / "repo-paths.json"

KINDS = ("auto", "coding", "content", "sync", "doctor", "cli")
REPOS = ("Jin", "manmool", "hyeonjang")
CLI_TIMEOUT = 60                 # claude -p / codex exec 안전 제한
CHECK_TIMEOUT = 60               # unittest discover
GIT_TIMEOUT = 20
RUN_KEEP = 200                   # 실행 기록 보존 개수
STDOUT_KEEP = 6000               # 실행 기록에 남기는 출력 길이
DEFAULT_PHRASES = ("1인 직접 시공",)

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
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE_RE = re.compile(r"\b01\d[- ]?\d{3,4}[- ]?\d{4}\b")
ABS_RE = re.compile(r"(?:/home/[^/\s]+|/Users/[^/\s]+|[A-Za-z]:\\Users\\[^\\\s]+)")
WS_RE = re.compile(r"/workspace/[^\s\"'<>]+")


# ── 공통 ────────────────────────────────────────────────────────────────────
def now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


def new_run_id():
    return datetime.now(KST).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                                    # noqa: BLE001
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
    live = read_json(LIVE_FILE, {}) or {}
    contact = str(((live.get("settings") or {}).get("contact")) or "")
    if not contact:
        contact = str(((live.get("profile") or {}).get("contact")) or "")
    return contact


def mask_text(text):
    """실행 기록에 남기기 전에 민감 경로 · 토큰 · 개인정보를 가립니다."""
    if not text:
        return ""
    t = str(text)
    allowed = digits(allowed_contact())

    def phone_sub(m):
        hit = m.group(0)
        return hit if allowed and digits(hit) == allowed else "010-****-****"

    t = TOKEN_RE.sub("[토큰 가림]", t)
    t = JUMIN_RE.sub("######-#######", t)
    t = DONGHO_RE.sub("OO동 OO호", t)
    t = EMAIL_RE.sub("***@***", t)
    t = PHONE_RE.sub(phone_sub, t)
    t = ABS_RE.sub("<home>", t)
    t = WS_RE.sub("<path>", t)
    try:
        t = t.replace(str(ROOT), "<repo>")
    except Exception:                                    # noqa: BLE001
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
    return str(text).replace(str(path), "<repo>")


# ── 실행 도우미 ─────────────────────────────────────────────────────────────
def run_cmd(args, cwd, timeout=30, env=None):
    t0 = time.time()
    e = dict(os.environ)
    e.update(env or {})
    try:
        p = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace", env=e)
        return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip(), round((time.time() - t0) * 1000)
    except FileNotFoundError as ex:
        return 127, "", "실행 파일을 찾지 못했습니다: %s" % ex, round((time.time() - t0) * 1000)
    except subprocess.TimeoutExpired:
        return 124, "", "%d초 제한을 넘겨 중단했습니다" % timeout, round((time.time() - t0) * 1000)
    except Exception as ex:                              # noqa: BLE001
        return 1, "", str(ex), round((time.time() - t0) * 1000)


def pick_cli():
    for name in ("claude", "codex"):
        exe = shutil.which(name)
        if exe:
            return name, exe
    return None, None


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
    if has("쇼츠", "초안", "블로그", "사례", "게시", "문구", "카드뉴스", "릴스", "인스타",
           "당근", "카카오맵", "스레드", "유튜브", "홍보", "content"):
        return "content"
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
            "generatedId": ((doc.get("generated") or {}).get("id") or ""),
        })
        if len(out) >= limit:
            break
    return out


def load_run(run_id):
    rid = str(run_id or "")
    if not RUN_ID_RE.match(rid):
        return None
    return read_json(RUNS_DIR / (rid + ".json"), None)


def output_text(run_id):
    rid = str(run_id or "")
    if not RUN_ID_RE.match(rid):
        return None
    p = (GEN_DIR / (rid + ".md")).resolve()
    try:
        p.relative_to(GEN_DIR.resolve())
    except ValueError:
        return None
    if not p.is_file():
        return None
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return None


# ── 내용 만들기 : 사례 · 블로그 · 쇼츠 초안 ────────────────────────────────
CHANNEL_ORDER = ("danggeun", "kakaomap", "meta", "threads", "instagram", "youtube", "manmool")


def _channel_meta(channels):
    out = {}
    for c in channels or []:
        if isinstance(c, dict) and c.get("id"):
            out[c["id"]] = c
    return out


def _limit(text, n):
    text = " ".join(str(text or "").split())
    if n and len(text) > n:
        return text[:max(0, n - 1)].rstrip() + "…"
    return text


def _limit_block(text, n):
    """줄바꿈을 살린 채 글자 수만 제한합니다 (본문용)."""
    text = str(text or "").strip()
    if n and len(text) > n:
        return text[:max(0, n - 1)].rstrip() + "…"
    return text


def _captions(case):
    before = [p.get("caption", "") for p in (case.get("photos") or []) if p.get("phase") == "before"]
    after = [p.get("caption", "") for p in (case.get("photos") or []) if p.get("phase") == "after"]
    return [c for c in before if c], [c for c in after if c]


def build_draft(case, channels, contact, run_id, brief=""):
    """채널별 마크다운 초안을 만듭니다. 게시는 하지 않습니다."""
    meta = _channel_meta(channels)
    title = str(case.get("title") or "시공 사례")
    dong = str(case.get("dong") or "")
    trade = str(case.get("trade") or "")
    date = str(case.get("date") or "")
    before, after = _captions(case)
    process = ", ".join((before + after)[:4]) or trade or "시공"
    contact_line = ("· " + contact) if contact else ""
    tags = " ".join(["#대전인테리어", "#만물인테리어", "#" + re.sub(r"\s+", "", trade) if trade else "#시공사례",
                     "#누수방수", "#전후사진"])

    lines = []
    lines.append("# 사례 초안 · %s" % title)
    lines.append("")
    lines.append("- 실행 ID: `%s`" % run_id)
    lines.append("- 현장: %s · %s · %s" % (dong or "대전", trade or "시공", date))
    lines.append("- 사진: 작업 전 %d장 · 작업 후 %d장" % (len(before), len(after)))
    lines.append("- 공정 메모: %s" % process)
    if brief:
        lines.append("- 추가 지시: %s" % brief)
    lines.append("- 게시: **대표님 승인 뒤에만** 진행합니다 (이 파일은 초안입니다)")
    lines.append("- 금지: 동·호수 · 고객명 · 원청명 · 직접 시공 단정 표현 · 허용 번호 외 연락처")
    lines.append("")

    # 당근
    m = meta.get("danggeun") or {}
    d_title = _limit(title, int(m.get("titleLimit") or 30))
    d_body = "\n".join([
        "대전 %s %s 현장입니다." % (dong, trade),
        "%s 작업을 마쳤습니다." % process,
        "작업 전과 후를 사진 %d장으로 남겼습니다." % ((case.get("photos") or []) and len(case.get("photos") or []) or 1),
        "",
        contact_line,
    ]).strip()
    lines += ["## 1. 당근 (제목 %s자 · 본문 %s자)" % (m.get("titleLimit") or 30, m.get("bodyLimit") or 1000),
              "", "제목: " + d_title, "", "본문:", "", d_body, ""]

    # 카카오맵
    m = meta.get("kakaomap") or {}
    k_body = "\n".join([
        "대전 %s에서 %s 작업을 진행했습니다." % (dong, trade),
        "작업 전 상태와 마무리 후 모습을 사진으로 정리했습니다.",
        "",
        "· 공정: %s" % process,
        "· 사진: 전 %d장 / 후 %d장" % (len(before), len(after)),
        "",
        "상담 %s" % contact if contact else "",
    ]).strip()
    lines += ["## 2. 카카오맵 (제목 %s자)" % (m.get("titleLimit") or 40),
              "", "제목: " + _limit(title, int(m.get("titleLimit") or 40)), "", "본문:", "", k_body, ""]

    # 메타
    m = meta.get("meta") or {}
    m_body = "\n".join([
        "%s %s 시공을 마쳤습니다." % (dong, trade),
        "작업 전 문제와 작업 후 모습을 그대로 담았습니다.",
        "%s" % process,
        "",
        tags,
        contact_line,
    ]).strip()
    lines += ["## 3. 메타 (제목 %s자)" % (m.get("titleLimit") or 120),
              "", "제목: " + _limit(title, int(m.get("titleLimit") or 120)), "", "본문:", "", m_body, ""]

    # 스레드
    m = meta.get("threads") or {}
    th_body = _limit("대전 %s %s 작업 기록. %s. 전·후 사진 %d장. %s" % (
        dong, trade, process, len(before) + len(after), contact_line), int(m.get("bodyLimit") or 500))
    lines += ["## 4. 스레드 (본문 %s자 · 15분 뒤 수정 불가)" % (m.get("bodyLimit") or 500),
              "", th_body, ""]

    # 인스타
    m = meta.get("instagram") or {}
    ig_body = "\n".join([
        "%s · %s" % (dong, trade),
        "",
        "작업 전 → 작업 후",
        "· %s" % " / ".join(before[:3]) if before else "· 작업 전 상태 확인",
        "· %s" % " / ".join(after[:3]) if after else "· 마감 후 확인",
        "",
        "대전 만물인테리어",
        tags,
        contact_line,
    ]).strip()
    lines += ["## 5. 인스타 릴스 (본문 %s자)" % (m.get("bodyLimit") or 2200),
              "", _limit_block(ig_body, int(m.get("bodyLimit") or 2200)), ""]

    # 유튜브 쇼츠
    m = meta.get("youtube") or {}
    y_title = _limit("%s｜대전 %s" % (title, dong), int(m.get("titleLimit") or 100))
    y_body = "\n".join([
        "9:16 쇼츠 · 설명 소리",
        "[00:00] 작업 전",
        "[00:07] 문제 확인",
        "[00:15] 시공",
        "[00:25] 작업 후",
        "",
        "설명: %s %s · %s" % (dong, trade, process),
        contact_line,
        tags,
    ]).strip()
    lines += ["## 6. 유튜브 쇼츠 (제목 %s자)" % (m.get("titleLimit") or 100),
              "", "제목: " + y_title, "", "설명:", "", _limit_block(y_body, int(m.get("bodyLimit") or 5000)), ""]

    # 만물웹
    m = meta.get("manmool") or {}
    w_title = _limit(title + " — 전후 기록", int(m.get("titleLimit") or 80))
    w_body = "\n".join([
        "## 현장", "%s · %s · %s" % (dong, trade, date),
        "", "## 작업", process,
        "", "## 전후", "작업 전: %s" % (" / ".join(before) or "확인"),
        "작업 후: %s" % (" / ".join(after) or "마감"),
        "", "## 안내", "상담 " + contact if contact else "",
    ]).strip()
    lines += ["## 7. 만물웹 (제목 %s자)" % (m.get("titleLimit") or 80),
              "", "제목: " + w_title, "", w_body, ""]

    return "\n".join(lines).strip() + "\n"


def guard_text(text, case=None, phrases=(), contact=""):
    """게시 전 가드 — 값은 저장하지 않고 걸린 항목만 셉니다."""
    t = text or ""
    dongho = sorted(set(DONGHO_RE.findall(t)))
    bad_phrases = sorted({p for p in list(phrases) + list(DEFAULT_PHRASES) if p and p in t})
    names = []
    for key in ("customer", "customerName", "client", "clientName", "원청", "원청명"):
        v = (case or {}).get(key)
        if isinstance(v, str) and v.strip() and v.strip() in t:
            names.append(v.strip())
    allowed = digits(contact)
    phones = PHONE_RE.findall(t)
    bad_phones = sorted({p for p in phones if not allowed or digits(p) != allowed})
    problems = []
    if dongho:
        problems.append("동·호수")
    if names:
        problems.append("고객명·원청명")
    if bad_phrases:
        problems.append("금지 문구")
    if bad_phones:
        problems.append("연락처")
    return {
        "ok": not problems,
        "problems": problems,
        "dongho": len(dongho),
        "phrases": bad_phrases,
        "names": names,
        "phones": len(bad_phones),
        "contact": contact,
        "checked": ["동·호수", "고객명·원청명", "금지 문구", "연락처"],
    }


def _content(text, run_id):
    live = read_json(LIVE_FILE, {}) or {}
    rt = read_json(RUNTIME_FILE, {}) or {}
    cases = [c for c in (live.get("cases") or []) if isinstance(c, dict)]
    if not cases:
        return {"ok": False, "mode": "generated-draft", "exit_code": 2,
                "summary": "LIVE 사례가 없어 초안을 만들지 못했습니다 — 먼저 동기화해 주세요",
                "detail": {"reason": "no_cases"}, "checks": []}
    cases.sort(key=lambda c: str(c.get("date") or ""), reverse=True)
    case = cases[0]
    settings = live.get("settings") or {}
    phrases = [p for p in (settings.get("phrases") or []) if isinstance(p, str)]
    phrases += [p for p in ((rt.get("settings") or {}).get("phrases") or []) if isinstance(p, str)]
    contact = str(settings.get("contact") or (live.get("profile") or {}).get("contact") or "")
    draft = build_draft(case, live.get("channels") or [], contact, run_id, text)
    guard = guard_text(draft, case, phrases, contact)
    GEN_DIR.mkdir(parents=True, exist_ok=True)
    path = GEN_DIR / (run_id + ".md")
    path.write_text(draft, encoding="utf-8")
    ch_n = len([c for c in (live.get("channels") or []) if isinstance(c, dict) and c.get("id")])
    checks = [
        {"name": "초안 파일 생성", "ok": path.is_file(), "detail": "data/generated/%s.md · %d바이트" % (run_id, len(draft.encode("utf-8")))},
        {"name": "채널 초안", "ok": ch_n > 0, "detail": "%d개 채널" % ch_n},
        {"name": "동·호수", "ok": not guard["dongho"], "detail": "0건" if not guard["dongho"] else "%d건" % guard["dongho"]},
        {"name": "금지 문구", "ok": not guard["phrases"], "detail": ", ".join(guard["phrases"]) or "0건"},
        {"name": "고객명·원청명", "ok": not guard["names"], "detail": ", ".join(guard["names"]) or "0건"},
        {"name": "연락처", "ok": not guard["phones"], "detail": contact or "—"},
    ]
    summary = "초안 생성 · %s · %d채널 · 가드 %s" % (
        _limit(case.get("title") or "사례", 36), ch_n, "통과" if guard["ok"] else "확인 필요(%s)" % ", ".join(guard["problems"]))
    return {
        "ok": guard["ok"],
        "mode": "generated-draft",
        "exit_code": 0 if guard["ok"] else 3,
        "summary": summary,
        "detail": {"caseId": case.get("id"), "caseTitle": case.get("title"),
                   "channels": ch_n, "guard": guard, "bytes": len(draft.encode("utf-8"))},
        "guard": guard,
        "generated": {"id": run_id, "path": "data/generated/%s.md" % run_id,
                      "bytes": len(draft.encode("utf-8")), "channels": ch_n},
        "checks": checks,
    }


# ── 코딩 · 테스트 ───────────────────────────────────────────────────────────
def _cli_prompt(text, repo):
    return (
        "Jin v5.5 자동 코딩 실행입니다. 저장소: %s\n"
        "지시: %s\n\n"
        "지켜 주세요:\n"
        "- Python 표준 라이브러리만 사용하고 외부 패키지를 추가하지 않습니다.\n"
        "- 기존 테스트를 깨지 않게 하고, 가능하면 테스트를 함께 보강합니다.\n"
        "- 커밋 · 푸시 · 배포 · 외부 전송은 하지 않습니다. 작업 폴더의 변경만 남깁니다.\n"
        "- 개인정보(동·호수 · 고객명 · 전화번호 · 토큰)를 새로 쓰지 않습니다.\n"
        "- 마지막에 무엇을 바꿨는지 3줄 이내로 요약합니다.\n"
    ) % (repo, (text or "").strip() or "현재 상태 점검")


def _coding(repo, text):
    path = repo_path(repo)
    if path is None:
        return {
            "ok": False, "mode": "local-check", "exit_code": 2,
            "summary": "대상 저장소를 찾지 못했습니다 · %s" % repo,
            "detail": {"reason": "repo_missing", "repo": repo,
                       "hint": "data/repo-paths.json 또는 JIN_REPO_%s 환경변수로 경로를 지정하세요" % repo.upper()},
            "checks": [{"name": "저장소 경로", "ok": False, "detail": "찾지 못함"}],
            "git_status": "", "diff_stat": "", "stdout": "", "stderr": "",
        }

    checks = []
    stdout_parts = []
    stderr_parts = []
    exit_code = 0

    cli_name, cli_exe = pick_cli()
    mode = "local-check"
    duration_cli = 0
    if cli_exe:
        mode = "live-cli"
        prompt = _cli_prompt(text, repo)
        args = [cli_exe, "-p", prompt] if cli_name == "claude" else [cli_exe, "exec", prompt]
        # Windows 에서는 claude.cmd / codex.cmd 를 cmd /c 로 감싸야 실행됩니다.
        if os.name == "nt" and str(cli_exe).lower().endswith((".cmd", ".bat")):
            args = ["cmd", "/c"] + args
        rc, out, err, ms = run_cmd(args, path, timeout=CLI_TIMEOUT,
                                   env={"CI": "1", "NO_COLOR": "1"})
        duration_cli = ms
        exit_code = rc
        stdout_parts.append("[%s 비대화형 실행] %s\n%s" % (cli_name, "성공" if rc == 0 else "종료코드 %d" % rc, out))
        if err:
            stderr_parts.append(err)
        checks.append({"name": "%s CLI 실행" % cli_name, "ok": rc == 0,
                       "detail": "종료코드 %d · %.1f초" % (rc, ms / 1000)})

    # git 상태 · 최근 커밋 · diff (실제 실행)
    rc, status, err, _ms = run_cmd(["git", "status", "--short"], path, timeout=GIT_TIMEOUT)
    git_status = status if rc == 0 else ""
    checks.append({"name": "git status", "ok": rc == 0,
                   "detail": (("%d개 변경" % len([l for l in git_status.splitlines() if l.strip()])) if git_status
                              else ("변경 없음 (clean)" if rc == 0 else tail(err, 120)))})
    rc, log_out, _err, _ms = run_cmd(["git", "log", "-3", "--oneline"], path, timeout=GIT_TIMEOUT)
    if rc == 0 and log_out:
        stdout_parts.append("[최근 커밋]\n" + log_out)
    rc, diff_stat, _err, _ms = run_cmd(["git", "diff", "--stat"], path, timeout=GIT_TIMEOUT)
    diff_stat = diff_stat if rc == 0 else ""
    checks.append({"name": "git diff", "ok": rc == 0,
                   "detail": (diff_stat.splitlines()[-1] if diff_stat else "변경 없음")})

    # Python 문법 검사 (py_compile 실제 실행)
    py_files = []
    skip = {".git", "sources", "__pycache__", "node_modules", ".venv", "venv"}
    for p in path.rglob("*.py"):
        if any(part in skip for part in p.parts):
            continue
        py_files.append(p)
        if len(py_files) >= 80:
            break
    bad = []
    for p in py_files:
        rc, out, err, _ms = run_cmd([sys.executable, "-m", "py_compile", str(p)], path, timeout=30)
        if rc != 0:
            bad.append("%s: %s" % (p.name, tail(err or out, 120)))
    if py_files:
        checks.append({"name": "Python 문법(py_compile)", "ok": not bad,
                       "detail": ("%d개 통과" % len(py_files)) if not bad else "%d개 실패 · %s" % (len(bad), bad[0])})
        if bad:
            exit_code = exit_code or 1
            stderr_parts.append("\n".join(bad[:4]))

    # JS 문법 (node 가 있으면)
    node = shutil.which("node")
    js_files = [p.name for p in (path / "app.js", path / "data" / "boot.js") if p.is_file()]
    if node and js_files:
        rc, out, err, _ms = run_cmd([node, "--check", js_files[0]], path, timeout=30)
        checks.append({"name": "JS 문법(node --check)", "ok": rc == 0, "detail": js_files[0]})
        if rc != 0:
            exit_code = exit_code or 1
            stderr_parts.append(tail(err or out, 300))

    # 테스트 (있으면 실제 실행)
    if (path / "tests").is_dir():
        rc, out, err, ms = run_cmd([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"],
                                   path, timeout=CHECK_TIMEOUT)
        checks.append({"name": "unittest", "ok": rc == 0, "detail": tail(out or err, 200) or ("%.1f초" % (ms / 1000))})
        stdout_parts.append("[unittest]\n" + tail(out or err, 2000))
        if rc != 0:
            exit_code = exit_code or 1
    else:
        checks.append({"name": "unittest", "ok": True, "detail": "tests/ 없음 — 건너뜀"})

    # JSON 데이터 검사
    json_bad = []
    json_count = 0
    for p in sorted((path / "data").glob("*.json")) if (path / "data").is_dir() else []:
        json_count += 1
        if read_json(p, None) is None:
            json_bad.append(p.name)
    checks.append({"name": "data/*.json", "ok": not json_bad,
                   "detail": ("%d개 정상" % json_count) if not json_bad else "깨짐: " + ", ".join(json_bad)})
    if json_bad:
        exit_code = exit_code or 1

    ok = (exit_code == 0) and all(c["ok"] for c in checks)
    if mode == "live-cli":
        summary = "코딩·테스트 실행 · live-cli(%s) · %s" % (cli_name, "정상" if ok else "확인 필요")
    else:
        summary = "코딩·테스트 실행 · local-check · %s · 검사 %d/%d" % (
            "정상" if ok else "확인 필요", len([c for c in checks if c["ok"]]), len(checks))
    return {
        "ok": ok,
        "mode": mode,
        "exit_code": exit_code,
        "summary": summary,
        "detail": {
            "repo": repo,
            "repoPath": mask_repo_paths(str(path), path),
            "cli": cli_name or "",
            "cliMs": duration_cli,
            "gitStatus": mask_repo_paths(git_status, path),
            "files": len(py_files),
            "js": js_files,
            "unittest": (path / "tests").is_dir(),
        },
        "stdout": mask_text(mask_repo_paths("\n\n".join([p for p in stdout_parts if p]), path)),
        "stderr": mask_text(mask_repo_paths("\n\n".join([p for p in stderr_parts if p]), path)),
        "diff_stat": mask_text(mask_repo_paths(diff_stat, path)),
        "git_status": mask_text(mask_repo_paths(git_status, path)),
        "checks": checks,
    }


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


def _cli_check():
    found = []
    checks = []
    for name, label in (("claude", "Claude CLI"), ("codex", "Codex CLI")):
        exe = shutil.which(name)
        if not exe:
            checks.append({"name": label, "ok": False, "detail": "없음"})
            continue
        rc, out, err, _ms = run_cmd([exe, "--version"], ROOT, timeout=20)
        first = ((out or err or "").splitlines() or [""])[0][:60]
        if rc == 0:
            found.append((label + " " + first).strip())
        checks.append({"name": label, "ok": rc == 0, "detail": first or ("종료코드 %d" % rc)})
    if found:
        return {"ok": True, "mode": "cli-check", "exit_code": 0,
                "summary": "CLI 상태 점검 · " + " · ".join(found),
                "detail": {"cli": found}, "checks": checks}
    return {"ok": False, "mode": "cli-check", "exit_code": 1,
            "summary": "CLI 없음 — 로컬 점검(local-check)으로 대체합니다",
            "detail": {"cli": []}, "checks": checks}


def _dry_run(text):
    hits = []
    if PHONE_RE.search(text or ""):
        hits.append("연락처")
    if DONGHO_RE.search(text or ""):
        hits.append("동·호수")
    summary = "지시 접수 · 초안만 기록 (dry-run · 외부 전송 없음)"
    if hits:
        summary = "지시 접수 · 개인정보 표현 감지(%s) — 실행 전 확인이 필요합니다" % ", ".join(hits)
    return {"ok": True, "mode": "dry-run", "exit_code": 0, "summary": summary,
            "detail": {"guard": hits}, "checks": []}


# ── 실행 ────────────────────────────────────────────────────────────────────
def run(kind="auto", repo="Jin", text="", queue_id="", executor="", executor_who="",
        adapters=None):
    """지시 하나를 실제로 실행하고 실행 기록을 남깁니다."""
    kind = (kind or "auto").strip().lower()
    if kind not in KINDS:
        kind = "auto"
    repo = repo if repo in REPOS else "Jin"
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
        "generated": {},
        "guard": {},
        "summary": "",
        "detail": {},
        "note": "표준 라이브러리만 사용 · 외부 게시/푸시/결제 없음 · 민감정보 마스킹",
    }
    try:
        if resolved == "coding":
            res = _coding(repo, text)
        elif resolved == "content":
            res = _content(text, run_id)
        elif resolved == "sync":
            res = _sync(adapters)
        elif resolved == "doctor":
            res = _doctor(adapters)
        elif resolved == "cli":
            res = _cli_check()
        else:
            res = _dry_run(text)
    except Exception as ex:                              # noqa: BLE001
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
    doc["generated"] = res.get("generated") or {}
    doc["guard"] = res.get("guard") or {}
    doc["summary"] = res.get("summary") or ""
    doc["detail"] = res.get("detail") or {}
    doc["finishedAt"] = now_iso()
    doc["durationMs"] = res.get("duration_ms") or round((time.time() - t0) * 1000)
    doc["detail"]["runId"] = run_id
    save_run(doc)
    return doc


def main():
    ap = argparse.ArgumentParser(description="Jin v5.5 AI 코딩 · 초안 실행 엔진")
    ap.add_argument("--kind", default="auto", choices=list(KINDS) + ["dry-run"])
    ap.add_argument("--repo", default="Jin", choices=list(REPOS))
    ap.add_argument("--text", default="")
    ap.add_argument("--queue-id", default="")
    ap.add_argument("--json", action="store_true", help="실행 기록 전체를 JSON 으로 출력")
    args = ap.parse_args()
    doc = run(kind=args.kind, repo=args.repo, text=args.text, queue_id=args.queue_id)
    if args.json:
        print(json.dumps(doc, ensure_ascii=False, indent=1))
    else:
        print("[%s] %s · %s · %s" % (doc["mode"], doc["kind"], "OK" if doc["ok"] else "FAIL", doc["summary"]))
        print("기록: data/ai-runs/%s.json" % doc["id"])
        if doc.get("generated"):
            print("초안: %s" % doc["generated"].get("path"))
    return 0 if doc["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
