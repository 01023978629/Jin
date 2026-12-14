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
  sources/            — 원천 자료가 있는지 (개수만)
  data/ 쓰기 권한      — 런타임 파일을 만들 수 있는지
  포트 바인딩          — 8765 를 이 서버가 쓰는지, 아니면 쓸 수 있는지
  HTTP 가드            — sources/ · 런타임 JSON 이 HTTP 로 새지 않는지

원칙
  · 절대 경로 · 사용자 이름 · 계정 · 토큰을 밖으로 내보내지 않습니다.
    (경로는 'data/live-state.json' 처럼 저장소 기준 상대 이름만 씁니다.)
  · 없는 도구는 실패(fail)가 아니라 '확인(warn)'으로 두는 항목도 있습니다.
    Jin 은 도구가 없어도 안전 폴백(dry-run · local-check)으로 계속 돕니다.
"""

import argparse
import json
import os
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
import kakaobot_status                                    # noqa: E402
from console import fits, safe_console                     # noqa: E402

NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}

SOURCE_MARKERS = [
    "github.json",
    "meta.json",
]

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"


def now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


def _row(cid, label, status, detail="", hint=""):
    return {"id": cid, "label": label, "status": status, "detail": detail, "hint": hint}


def _run(args, timeout=12):
    """짧은 명령을 안전하게 실행하고 (코드, 표준출력, 표준에러)를 돌려줍니다."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace", **NO_WINDOW)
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
    # 동기화는 gh 로 PR 을 읽으므로, 설치만이 아니라 로그인까지 확인합니다.
    auth_rc, _, _ = _run([exe, "auth", "status", "--hostname", "github.com"], timeout=10)
    if auth_rc != 0:
        return _row("gh", "GitHub CLI", WARN, "설치됨 · GitHub 로그인 확인 실패",
                    "gh auth login -h github.com 으로 로그인하거나 인증 상태를 확인해 주세요")
    return _row("gh", "GitHub CLI", OK, _first_line(out) + " · 로그인 확인됨", "")


def check_cli(name, label, hint):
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


def check_kakaobot():
    s = kakaobot_status.summarize()
    if not s.get("found"):
        return _row("kakaobot", "카톡봇", WARN, "이 PC 에서 카톡봇 폴더를 찾지 못함",
                    "카톡봇이 다른 폴더에 있으면 환경변수 JIN_KAKAOBOT_DIR 에 그 폴더를 적어 주세요")
    status = {"on": OK, "check": WARN}.get(s.get("state"), WARN)
    hint = ""
    if s.get("state") == "off":
        hint = "바탕화면 '카톡봇 켜기·끄기' 아이콘이나 '카톡봇 관리' 창에서 켤 수 있습니다"
    elif s.get("roomsErr"):
        hint = "읽기 오류 난 방은 PC 카톡에서 그 방 창을 열어 두면 다시 읽습니다"
    return _row("kakaobot", "카톡봇", status, kakaobot_status.detail_text(s), hint)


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


def run_checks(port=8765):
    checks = [
        check_python(),
        check_git(),
        check_gh(),
        check_cli("claude", "Claude CLI", "없어도 내장 로컬 점검(dry-run)으로 계속 돕니다"),
        check_cli("codex", "Codex CLI", "없어도 내장 로컬 점검(dry-run)으로 계속 돕니다"),
        check_live(),
        check_sources(),
        check_kakaobot(),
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
    args = ap.parse_args()
    safe_console()

    doc = run_checks(port=args.port)
    if args.json:
        print(json.dumps(doc, ensure_ascii=False))
        return 0 if doc["ok"] else 2

    # 콘솔(cp949 등)이 못 찍는 표시는 글자로 바꿉니다
    mark = {OK: fits("✓", "OK"), WARN: "!", FAIL: fits("✗", "X"), SKIP: fits("‑", "-")}
    print("Jin PC 환경 진단 · %s · 포트 %d" % (doc["at"][11:16], doc["port"]))
    print("─" * 52)
    for c in doc["checks"]:
        print(" %s %-14s %s" % (mark.get(c["status"], "?"), c["label"], c["detail"]))
        if c["hint"]:
            print("   └ %s" % c["hint"])
    s = doc["summary"]
    print("─" * 52)
    print("정상 %d · 확인 %d · 실패 %d (모두 %d항목)" % (s["ok"], s["warn"], s["fail"], s["total"]))
    return 0 if doc["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
