#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""작업방 ↔ 구글 드라이브 다리 — 피클1 몫 요청 · 답만 드라이브 폴더로 오갑니다.

피클 앱은 이 PC 의 Jin(127.0.0.1)에 직접 붙지 못합니다. 지금은 사람이 요청 글을 피클 채팅에
붙이고 답을 '답변 등록' 으로 넣습니다. 이 모듈은 그 사이를 구글 드라이브 동기화 폴더
(Drive for desktop 의 `G:\\내 드라이브\\Jin_피클`)로 잇습니다.

- 켜져 있으면 30초마다(설정에서 바꿀 수 있음) 한 번씩 봅니다.
- **피클1 몫으로 지금 답을 기다리는 단계만** 요청 글을 `<폴더>\\요청\\rN-k.request.md` 로 복사합니다
  (내용이 같으면 건너뜁니다). 복사본에서는 전화번호 · 계좌번호 · 동·호수 꼴을 가립니다
  (Jin 의 기존 가림 함수 `ai_runner.mask_text` 를 그대로 쓰고 계좌번호 · 전화번호를 더 가립니다).
  복사본의 `답 쓰는 곳` 줄은 이 파일 옆이 아니라 드라이브 `답\\rN-k.answer.md` 를 가리키게 바꿉니다
  (수신함 원본 `data/rooms-inbox` 의 글은 그대로 둡니다).
- `<폴더>\\답\\rN-k.answer.md` 가 있으면 수신함(data/rooms-inbox/)으로 넘겨 **기존 수신 길**로 반영합니다.
  카톡 알림(#29) · 승인 · 다음 단계는 예전 그대로입니다. 넘긴 원본은 `<폴더>\\_처리함\\` 으로 옮기고 지우지 않습니다.
- 단계가 끝나거나 중단되면 요청 폴더의 그 요청도 `_처리함` 으로 옮깁니다.
- 답은 이름이 `rN-k.answer.md` 꼴이고, 지금 피클1 몫으로 기다리는 단계 것만, 20KB(20480바이트)까지 읽고 초과하면 안내를 붙입니다.
  방의 두 번째 피클 요청부터 수정 · 다시 열기를 포함해 요청과 답 이름에 -r2, -r3 등을 붙입니다.
  지난 회차 답은 반영하지 않고 _처리함으로 옮깁니다.
  나머지는 그대로 두고 실행 로그에 한 줄만 남깁니다(같은 파일로 다시 시끄럽지 않게 한 번만).
- 드라이브 폴더가 없거나 못 쓰면 로그 한 줄 + 화면 상태만 바뀌고, 서버는 그대로 돕니다.
- 클로드 · 코덱스 · 다츠 · 피클2~4 방은 드라이브로 보내지 않습니다.

표준 라이브러리만 씁니다.
"""

import codecs
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:         # 같은 폴더 모듈(ai_runner) — 서버 말고 불러도 되게
    sys.path.insert(0, str(SCRIPTS))

from build_live_state import ALLOWED_PHONE

try:
    import ai_runner                     # 기존 개인정보 가림 함수(mask_text)를 그대로 씁니다
except Exception:                        # noqa: BLE001 — 없어도 이 모듈은 돌아야 합니다
    ai_runner = None

KST = timezone(timedelta(hours=9))

AGENT = "pickle1"                                    # 이 다리는 피클1 몫만 오갑니다
AGENT_NAME = "피클1"
DEFAULT_FOLDER = "G:\\내 드라이브\\Jin_피클"          # Drive for desktop 기본 경로
POLL_DEFAULT = 30                                    # 확인 주기(초) — 설정에서 바꿀 수 있습니다
POLL_MIN = 5
POLL_MAX = 3600
RETRY_MAX = 300
ANSWER_MAX_BYTES = 20 * 1024                         # 답 파일 크기 상한 (20480바이트)
PROBE_TTL = 10.0                                     # 폴더 확인 결과를 기억하는 시간(초) — 끊긴 드라이브를 계속 찌르지 않게

REQUEST_DIR = "요청"
ANSWER_DIR = "답"
DONE_DIR = "_처리함"

# 요청 회차는 드라이브에서만 붙입니다. 수신함은 기존 방 id · 단계 이름을 유지합니다.
ANSWER_NAME_RE = re.compile(r"^(?P<base>(?P<step>[a-z][a-z0-9]{0,15}-[1-9])(?:-r(?P<round>[1-9][0-9]*))?)\.answer\.md$")
REQUEST_NAME_RE = re.compile(r"^(?P<base>[a-z][a-z0-9]{0,15}-[1-9](?:-r[1-9][0-9]*)?)\.request\.md$")

# 계좌번호 · (하이픈 없는) 전화번호 꼴 — 가린 뒤에는 '***-***-****'
ACCOUNT_RE = re.compile(r"(?<![\d-])\d{2,6}[-\s]?\d{2,6}[-\s]?\d{4,7}(?:[-\s]?\d{2,3})?(?![\d-])")
LONG_DIGITS_RE = re.compile(r"(?<![\d-])\d{10,16}(?![\d-])")

MASKED = "***-***-****"


class DriveError(ValueError):
    """화면 · API 로 그대로 돌려줄 오류."""

    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


KEEP_NUMBER_RE = re.compile(r"""(https?://[^\s<>"'()「」\[\]{}‘’“”，·。；、！？;]+|(?<![\d-])"""
                            + ALLOWED_PHONE.replace("-", "[- ]?") + r"(?![\d-]))", re.I)
DOMAIN_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
DOMAIN_RE = re.compile(rf"(?:{DOMAIN_LABEL}\.)+[a-z][a-z0-9-]{{0,61}}[a-z0-9]", re.I | re.ASCII)


def _mask_url_candidate(candidate):
    # 경로의 a,b는 유지하되 쉼표 뒤 번호나 본문까지 주소로 보지 않습니다.
    url = re.split(r",(?=\d|[^\x00-\x7f])", candidate, maxsplit=1)[0].rstrip(".,!")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        if (len(host) > 253 or not DOMAIN_RE.fullmatch(host) or "@" in parsed.netloc
                or parsed.netloc.endswith(":") or parsed.port == 0):
            return _mask_numbers(candidate)
    except ValueError:  # 잘못된 포트나 호스트는 가림에서 제외하지 않습니다.
        return _mask_numbers(candidate)
    return url + _mask_numbers(candidate[len(url):])


def _mask_numbers(text):
    text = re.sub(r"\b\d{6}\s*-\s*\d{7}\b", "######-#######", text)
    text = re.sub(r"(?<!\d)01\d[- ]?\d{3,4}[- ]?\d{4}(?!\d)", "010-****-****", text)
    return LONG_DIGITS_RE.sub(MASKED, ACCOUNT_RE.sub(MASKED, text))


def mask_copy(text):
    """주소와 회사 공개 번호만 숫자 가림에서 제외합니다. 토큰 등은 주소 안에서도 가립니다."""
    t = str(text or "")
    if ai_runner is not None:
        t = ai_runner.mask_text(t, mask_numbers=False)
    else:
        t = re.sub(r"\b\d{1,4}\s*동\s*\d{1,4}\s*호", "OO동 OO호", t)
    parts = KEEP_NUMBER_RE.split(t)
    for i in range(0, len(parts), 2):
        parts[i] = _mask_numbers(parts[i])
    for i in range(1, len(parts), 2):
        if "://" in parts[i]:
            parts[i] = _mask_url_candidate(parts[i])
    return "".join(parts)


ANSWER_HINT = "- 답 쓰는 곳:"          # 수신함 요청 글에서 답을 어디에 쓰는지 알려 주는 줄


def drive_answer_hint(base):
    """드라이브 복사본에서 답을 어디에 쓰는지 — 이 파일 옆이 아니라 드라이브 답 폴더입니다."""
    return "%s 드라이브 Jin_피클/%s/%s.answer.md (이름 같게)" % (ANSWER_HINT, ANSWER_DIR, base)


def rewrite_answer_hint(text, base):
    """수신함 글의 `답 쓰는 곳` 줄을 드라이브 답 폴더 경로로 바꿉니다.

    그 줄이 없는 옛 글에는 제목(`# …`) 바로 뒤에 넣습니다 — 드라이브로 나간 복사본이
    이 파일 옆에 답을 쓰라고 잘못 안내하지 않게."""
    hint = drive_answer_hint(base)
    lines = str(text or "").split("\n")
    for i, line in enumerate(lines):
        if line.lstrip().startswith(ANSWER_HINT):
            lines[i] = hint
            return "\n".join(lines)
    for i, line in enumerate(lines):
        if line.startswith("# "):
            lines.insert(i + 1, hint)
            return "\n".join(lines)
    return hint + "\n" + "\n".join(lines)


def _abs_path(text):
    """전체 경로인지 — 윈도우 드라이브 꼴(G:\\… · \\\\서버\공유)은 다른 OS 에서도 전체 경로로 봅니다."""
    t = str(text or "")
    if re.match(r"^[A-Za-z]:[\\/]", t) or t.startswith("\\\\"):
        return True
    return Path(t).is_absolute()


def _int(value, default, low, high):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, n))


class PickleDrive:
    """설정 · 상태 · 한 번 확인(tick) · 백그라운드 스레드(run_forever)."""

    def __init__(self, data_dir, rooms, store=None):
        self.data = Path(data_dir)
        self.rooms = rooms
        self.file = Path(store) if store else self.data / "pickle-drive.json"
        self.lock = threading.RLock()
        self._probe = (0.0, False, "", ())        # (시각, 켜도 되는지, 이유, (요청, 답, _처리함))
        self._seen = {}                            # 이미 로그에 남긴 파일 이름 → 남긴 글
        self.events = []                           # 실행 로그로 넘길 한 줄들
        self.last_result = {"at": "", "copied": 0, "answers": 0, "moved": 0, "ignored": 0, "error": ""}
        self.last_at = ""
        self.last_ok_at = ""
        self.last_error = ""
        self._missing_since = None
        self._retry_sec = 0

    # ── 설정 파일 ──
    @staticmethod
    def _defaults():
        return {"schema": "jin-pickle-drive/1", "enabled": False, "folder": DEFAULT_FOLDER,
                "pollSec": POLL_DEFAULT, "savedAt": ""}

    def _load(self):
        doc = None
        try:
            with open(self.file, encoding="utf-8") as f:
                doc = json.load(f)
        except FileNotFoundError:
            doc = None
        except (OSError, ValueError):
            doc = None                       # 깨진 설정은 기본값으로 — 서버는 그대로 돕니다
        out = self._defaults()
        if isinstance(doc, dict):
            if doc.get("enabled") is True:
                out["enabled"] = True
            folder = doc.get("folder")
            if isinstance(folder, str) and folder.strip():
                out["folder"] = folder.strip()
            out["pollSec"] = _int(doc.get("pollSec"), POLL_DEFAULT, POLL_MIN, POLL_MAX)
            if isinstance(doc.get("savedAt"), str):
                out["savedAt"] = doc["savedAt"]
        return out

    def _save(self, doc):
        doc = dict(doc)
        doc["schema"] = "jin-pickle-drive/1"
        doc["savedAt"] = now_iso()
        self.data.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_name(self.file.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, self.file)

    def settings(self):
        with self.lock:
            return self._load()

    # ── 폴더 확인 ──
    def probe(self, root, write=False):
        """폴더가 있고(있으면 만들 수 있고) 쓸 수 있는지. 결과를 잠깐 기억해 끊긴 드라이브를 계속 찌르지 않습니다."""
        root = Path(root) if root else None
        fresh = time.time() - self._probe[0] < PROBE_TTL
        if root is None:
            return False, "드라이브 폴더가 설정되어 있지 않습니다", ()
        if not write and fresh and self._probe[3] and Path(self._probe[3][0]).parent == root:
            return self._probe[1], self._probe[2], self._probe[3]
        if not _abs_path(str(root)):
            why = "드라이브 폴더는 전체 경로(G:\\… 처럼)로 적어 주세요"
            self._probe = (time.time(), False, why, ())
            return False, why, ()
        dirs = []
        try:
            if not root.is_dir():
                why = "드라이브 폴더를 찾지 못했습니다 — Drive for desktop 이 켜져 있는지, 폴더 이름이 맞는지 확인해 주세요"
                self._probe = (time.time(), False, why, ())
                return False, why, ()
            for name in (REQUEST_DIR, ANSWER_DIR, DONE_DIR):
                d = root / name
                d.mkdir(parents=True, exist_ok=True)
                if not d.is_dir():
                    raise OSError("%s 폴더를 만들지 못했습니다" % name)
                dirs.append(d)
            if write:
                probe = dirs[2] / ".pickle-probe.tmp"
                with open(probe, "wb") as f:
                    f.write(b"jin")
                probe.unlink()
        except OSError as e:
            why = "드라이브 폴더를 쓰지 못했습니다 (%s)" % (getattr(e, "strerror", None) or type(e).__name__)
            self._probe = (time.time(), False, why, ())
            return False, why, ()
        self._probe = (time.time(), True, "", tuple(dirs))
        return True, "", tuple(dirs)

    # ── 설정 바꾸기 ──
    def update_settings(self, enabled=None, folder=None, poll_sec=None):
        """켜기 · 폴더 · 주기를 바꿉니다. 켜는 순간 폴더에 실제로 써 보고, 안 되면 켜지 않습니다."""
        with self.lock:
            doc = self._load()
            want_folder = doc["folder"]
            if folder is not None:
                if not isinstance(folder, str) or not folder.strip():
                    raise DriveError("bad_folder", "드라이브 폴더 경로를 적어 주세요")
                want_folder = folder.strip()
                if len(want_folder) > 400:
                    raise DriveError("bad_folder", "드라이브 폴더 경로가 너무 깁니다")
            if poll_sec is not None:
                if type(poll_sec) is not int or not POLL_MIN <= poll_sec <= POLL_MAX:
                    raise DriveError("bad_poll", "확인 주기는 %d~%d초 사이의 정수여야 합니다" % (POLL_MIN, POLL_MAX))
                doc["pollSec"] = poll_sec
            want_on = doc["enabled"] if enabled is None else (enabled is True)
            if enabled is not None and type(enabled) is not bool:
                raise DriveError("bad_setting", "켜기 값은 true 또는 false 여야 합니다")
            folder_changed = want_folder != doc["folder"]
            if want_on or (folder_changed and doc["enabled"]):
                ok, why, _ = self.probe(want_folder, write=True)
                if not ok:
                    raise DriveError("folder_missing", why, 409)
            doc["folder"] = want_folder
            doc["enabled"] = want_on
            self._save(doc)
            self._missing_since = None
            self._retry_sec = 0
            self._probe = (0.0, False, "", ())       # 폴더가 바뀌었을 수 있으니 다시 확인합니다
            return self.status()

    # ── 상태 ──
    def status(self, show_folder=True):
        with self.lock:
            doc = self._load()
        ready, why = False, "드라이브 폴더가 설정되어 있지 않습니다"
        since = self._missing_since
        if since is not None:
            # 화면과 감시가 자주 상태를 읽어도 재시도 간격은 지킵니다.
            why = self.last_error or self._probe[2]
        elif doc["folder"]:
            ready, why, _ = self.probe(doc["folder"], write=False)
            if doc["enabled"] and not ready:
                since = self._missing_since = time.monotonic()
        missing = int((time.monotonic() - since) // 60) if since is not None else None
        out = {
            "retrySec": self._retry_sec or doc["pollSec"],
            "folderMissingMinutes": missing,
            "folderStatus": "폴더 안 보임 %d분째" % missing if missing is not None else "",
            "agent": AGENT, "agentName": AGENT_NAME,
            "enabled": doc["enabled"] is True,
            "pollSec": doc["pollSec"], "pollMin": POLL_MIN, "pollMax": POLL_MAX,
            "ready": ready, "folderError": "" if ready else why,
            "answerMaxBytes": ANSWER_MAX_BYTES,
            "lastAt": self.last_at, "lastOkAt": self.last_ok_at, "lastError": self.last_error,
            "last": dict(self.last_result),
        }
        if show_folder:
            out["folder"] = doc["folder"]
        return out

    # ── 한 번 확인 ──
    def waiting_count(self):
        """지금 피클1 몫으로 답을 기다리는 요청 수 — 건수만 셉니다.

        드라이브 폴더를 만들거나 읽지 않고, 작업방 파일만 읽습니다(브리핑 · 진단이 부를 때
        이 PC 사정을 건드리지 않게). 셀 수 없으면 0 입니다."""
        if self.rooms is None:
            return 0
        try:
            return len(self._waiting())
        except Exception:                               # noqa: BLE001 — 못 세도 서버는 그대로 돕니다
            return 0

    def _retry(self, result, why, poll, folder=False):
        result["error"] = why
        self._fail(why)
        if folder and self._missing_since is None:
            self._missing_since = time.monotonic()
        self._retry_sec = min(max(RETRY_MAX, poll), max(poll, self._retry_sec * 2))
        return float(self._retry_sec)

    def _read_cloud_answers(self, doc, result):
        if (self.data.resolve() != Path(__file__).resolve().parents[1] / "data"
                or not (self.data / "jin-reader.enabled").is_file()
                or Path(doc["folder"]) != Path(r"H:\내 드라이브\Jin_피클")):
            return
        try:
            from jin_drive_reader import poll
            result["answers"] += poll(self, self._waiting())
            self._reader_error = ""
        except Exception as exc:
            result["readOnlyError"] = type(exc).__name__
            if getattr(self, "_reader_error", "") != type(exc).__name__:
                self._reader_error = type(exc).__name__
                self._note("피클 보조 수신 확인 필요", self._reader_error)

    def tick(self):
        """요청 복사 → 답 넘기기 → 끝난 요청 정리. 다음 확인까지 기다릴 초를 돌려줍니다."""
        doc = self.settings()
        result = {"at": now_iso(), "copied": 0, "answers": 0, "moved": 0, "ignored": 0, "error": ""}
        self.last_result = result
        if not doc["enabled"]:
            return float(doc["pollSec"])
        self.last_at = result["at"]
        if self.rooms is None:
            return self._retry(result, "작업방(rooms)을 불러오지 못해 드라이브로 보내지 못합니다", doc["pollSec"])
        ok, why, dirs = self.probe(doc["folder"], write=False)
        if not ok:
            self._read_cloud_answers(doc, result)
            return self._retry(result, why, doc["pollSec"], folder=True)
        req_dir, ans_dir, done_dir = dirs
        try:
            waiting = self._waiting()
            result["copied"] = self._copy_requests(waiting, req_dir)
            result["answers"] = self._take_answers(waiting, ans_dir, done_dir, result)
            if waiting:
                self._read_cloud_answers(doc, result)
            result["moved"] = self._sweep_requests(waiting, req_dir, done_dir)
        except OSError as e:
            why = "드라이브 폴더를 읽거나 쓰지 못했습니다 (%s)" % (getattr(e, "strerror", None) or type(e).__name__)
            self._probe = (0.0, False, "", ())       # 다음 확인 때 폴더부터 다시 봅니다
            return self._retry(result, why, doc["pollSec"], folder=True)
        except Exception as e:                       # noqa: BLE001 — 작업방 파일이 깨져도 서버는 그대로 돕니다
            why = "작업방 상태를 읽지 못했습니다 (%s)" % type(e).__name__
            return self._retry(result, why, doc["pollSec"])
        self._missing_since = None
        self._retry_sec = 0
        self.last_ok_at = result["at"]
        if self.last_error:
            self.last_error = ""
            self._note("피클 드라이브 다시 연결됨", "요청 · 답을 다시 주고받습니다")
        if result["copied"] or result["answers"] or result["moved"]:
            self._note("피클 드라이브", "요청 %d건 보냄 · 답 %d건 받음 · 정리 %d건" %
                       (result["copied"], result["answers"], result["moved"]))
        return float(doc["pollSec"])

    def _waiting(self):
        """지금 피클1 몫으로 답을 기다리는 단계 — 일시 정지한 방은 빼고 봅니다."""
        out = {}
        for item in self.rooms.open_requests(AGENT):
            if item.get("paused"):
                continue
            base = "%s-%d" % (item["room"], item["step"])
            if item["driveRound"] > 1:
                base += "-r%d" % item["driveRound"]
            out[base] = item
        return out

    def _request_text(self, item):
        path = self.rooms.inbox / Path(item["requestFile"]).name
        try:
            with open(path, encoding="utf-8", newline="") as f:
                return f.read()
        except OSError:
            return self.rooms.request_text(item["room"], item["step"])

    def _copy_requests(self, waiting, req_dir):
        copied = 0
        sent = []
        for base, item in waiting.items():
            dest = req_dir / (base + ".request.md")
            # base는 방·단계·수정 회차별로 다르고 새 회차는 driveSentAt이 초기화됩니다.
            if item.get("hasAttachments") and item.get("driveSentAt") and dest.is_file():
                continue
            try:
                text = (self.rooms.drive_request_text(item) if item.get("hasAttachments")
                        else self._request_text(item))
            except Exception:                       # noqa: BLE001 — 사이에 답이 와서 단계가 넘어갔을 수 있습니다
                continue
            text = rewrite_answer_hint(mask_copy(text), base)
            text = "피클 AI 와 레몬 AI 가 협업 중이니, 이 일은 피클과 레몬 둘 다 함께 하세요(피클이 나누고 레몬도 실제로 맡아 하기).\n" + text
            if not text.endswith("\n"):
                text += "\n"
            if not self._same(dest, text):
                self._write_text(dest, text)
                copied += 1
            sent.append(item)
        self.rooms.mark_drive_sent(sent)
        return copied

    def _archive_answer(self, path, done_dir, result):
        try:
            self._move(path, done_dir)
        except OSError:
            # 다음 확인 때 전달 기록을 보고 원본 보관만 다시 시도합니다.
            result["archivePending"] += 1
            self._note_once(path.name, "답 보관 대기 · 다음 확인 때 다시 옮깁니다")
            return False
        return True

    def _take_answers(self, waiting, ans_dir, done_dir, result):
        taken = 0
        names = []
        history = None
        result["archivePending"] = 0
        for path in sorted(ans_dir.iterdir(), key=lambda p: p.name):
            if not path.is_file():
                continue
            name = path.name
            if name.startswith(".") or name.endswith(".tmp"):
                continue                            # 드라이브가 아직 올리는 중인 파일
            names.append(name)
            m = ANSWER_NAME_RE.match(name)
            if not m:
                result["ignored"] += 1
                self._note_once(name, "답 폴더에 이름 규칙(rN-k.answer.md)과 다른 파일이 있어 무시했습니다")
                continue
            base = m.group("base")
            if history is None:
                history = self.rooms.drive_answer_history()
            current, delivered, closed, legacy = history.get(m.group("step"), (0, None, False, 0))
            number = int(m.group("round") or 1)
            stale = number < current or (closed and number == current and number != delivered)
            if number == delivered or stale:
                if self._archive_answer(path, done_dir, result) and stale:
                    result["ignored"] += 1
                    if number <= legacy:
                        self._note("고치기 전 요청의 답일 수 있어 반영 안 함 — 새 요청에 다시 답해 주세요", name)
                    else:
                        self._note("지난 요청의 답이라 반영 안 함", name)
                continue
            if base not in waiting:
                result["ignored"] += 1
                self._note_once(name, "답 폴더에 지금 피클1 몫으로 기다리는 단계가 아닌 답이 있어 무시했습니다")
                continue
            try:
                with open(path, "rb") as f:
                    raw = f.read(ANSWER_MAX_BYTES + 1)
            except OSError:
                continue  # 동기화 중 잠긴 답은 다음 확인 때 다시 읽습니다.
            if len(raw) > ANSWER_MAX_BYTES:
                # 마지막 글자의 일부만 읽었다면 그 글자만 빼고 원본은 통째로 보관합니다.
                prefix, _ = codecs.utf_8_decode(raw[:ANSWER_MAX_BYTES], "replace", False)
                note = "답이 커서 %d바이트에서 잘랐어요 — 전체는 드라이브 _처리함 의 답 파일" % ANSWER_MAX_BYTES
                raw = (prefix + "\n\n" + note).encode("utf-8")
            if not raw.strip() or not self.rooms.queue_drive_answer(waiting[base], raw):
                continue
            taken += 1
            self._archive_answer(path, done_dir, result)
        self._forget(names)
        return taken

    def _sweep_requests(self, waiting, req_dir, done_dir):
        moved = 0
        for path in sorted(req_dir.iterdir(), key=lambda p: p.name):
            if not path.is_file():
                continue
            name = path.name
            if name.startswith(".") or name.endswith(".tmp"):
                continue
            m = REQUEST_NAME_RE.match(name)
            if not m:
                self._note_once("req:" + name, "요청 폴더에 이름 규칙(rN-k.request.md)과 다른 파일이 있어 그대로 두었습니다")
                continue
            if m.group("base") in waiting:
                continue
            try:
                self._move(path, done_dir)
            except OSError:
                self._note_once("req:" + name, "요청 보관 대기 · 다음 확인 때 다시 옮깁니다")
                continue
            self._seen.pop("req:" + name, None)
            moved += 1
        return moved

    # ── 파일 도우미 ──
    @staticmethod
    def _same(path, text):
        try:
            with open(path, encoding="utf-8", newline="") as f:
                return f.read() == text
        except OSError:
            return False

    @staticmethod
    def _write_text(path, text):
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)

    @staticmethod
    def _move(path, dest_dir):
        """지우지 않고 _처리함 으로 옮깁니다 — 같은 이름이 있으면 시각 · 번호를 붙여 겹치지 않게."""
        dest_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(KST).strftime("%Y%m%d-%H%M%S")
        dest = dest_dir / ("%s__%s" % (stamp, path.name))
        n = 1
        while dest.exists():
            n += 1
            dest = dest_dir / ("%s_%d__%s" % (stamp, n, path.name))
        os.replace(path, dest)

    # ── 로그 ──
    def _note(self, title, detail=""):
        self.events.append({"title": title, "detail": detail, "ok": True})

    def _fail(self, why):
        if why and why != self.last_error:
            self.last_error = why
            self.events.append({"title": "피클 드라이브 연결 안 됨", "detail": why, "ok": False})

    def _note_once(self, key, text):
        """같은 파일로 30초마다 시끄럽지 않게 — 처음 본 것만 로그에 남깁니다."""
        if self._seen.get(key) == text:
            return
        self._seen[key] = text
        self.events.append({"title": text, "detail": "", "ok": True})

    def _forget(self, names):
        keep = set(names)
        for key in list(self._seen):
            if not key.startswith("req:") and key not in keep:
                self._seen.pop(key, None)

    def take_events(self):
        out = self.events
        self.events = []
        return out

    # ── 서버 백그라운드 스레드 ──
    def wait(self, seconds, stop_event):
        try:
            stop_event.wait(max(0.2, float(seconds)))
        except Exception:                              # noqa: BLE001
            pass


def run_forever(drive, stop_event, log=None, info=None):
    """서버 백그라운드 스레드 — 드라이브 폴더가 없어도 죽지 않고 상태만 남깁니다.

    log(글) 은 오류를, info(제목, 덧붙임, ok) 는 실행 로그 한 줄을 남길 때 부릅니다.
    요청 · 답의 글 자체는 어느 쪽에도 넘기지 않습니다."""
    while not stop_event.is_set():
        try:
            wait = drive.tick()
        except Exception as e:                          # noqa: BLE001 — 스레드가 죽지 않게
            wait = float(POLL_DEFAULT)
            if log:
                log(getattr(e, "message", None) or type(e).__name__)
        for ev in drive.take_events():
            if info:
                info(ev["title"], ev["detail"], ev["ok"])
            elif log and not ev.get("ok", True):
                log(ev["title"])
        drive.wait(wait, stop_event)
