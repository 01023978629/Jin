"""KST 반복 예약. 서버의 런타임 설정과 실행 경로는 호출자가 연결합니다."""

import hashlib
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
POLL_SEC = 30
LATE = timedelta(hours=2)
DAY = timedelta(days=1)
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
MAX_TIMEOUT_MIN = float.fromhex("0x1.fffffffffffffp+1023") / 60
TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
CONFIG_SCHEMA = "jin-routines/1"
STATE_SCHEMA = "jin-routine-state/1"
LABELS = dict(display="표시만", pending="대기", sent="넘김", running="실행 중", done="완료",
              failed="실패", timeout="시간 초과", missed="놓침", skipped="건너뜀")
ACTIVE = {"pending", "sent", "running"}
ITEM_FIELDS = ("id", "title", "time", "rule", "team", "enabled", "model", "timeoutMin", "promptFile")
TODAY_FIELDS = ("id", "title", "time", "team", "enabled", "status", "statusLabel", "reason", "manual")
RECORD_FIELDS = ("date", "id", "title", "time", "team", "status", "statusLabel", "reason", "manual",
                 "at", "updatedAt", "claimedAt", "startedAt", "finishedAt", "roomId", "runId",
                 "exitCode", "durationMs", "model")


def valid_rule(rule):
    if rule == "daily":
        return True
    if not isinstance(rule, dict):
        return False
    if rule.keys() == {"weekdays"}:
        days = rule["weekdays"]
        return isinstance(days, list) and bool(days) and all(day in WEEKDAYS for day in days)
    if rule.keys() == {"monthlyNth"}:
        nth = rule["monthlyNth"]
        return (isinstance(nth, dict) and nth.keys() == {"weekday", "nth"}
                and nth["weekday"] in WEEKDAYS and type(nth["nth"]) is int and 1 <= nth["nth"] <= 5)
    return False


def matches(rule, day):
    if rule == "daily":
        return True
    weekday = WEEKDAYS[day.weekday()]
    if "weekdays" in rule:
        return weekday in rule["weekdays"]
    nth = rule["monthlyNth"]
    return weekday == nth["weekday"] and (day.day - 1) // 7 + 1 == nth["nth"]


def validate(raw):
    if not isinstance(raw, dict):
        raise ValueError("항목은 JSON 객체여야 합니다")
    rid, title, when, rule, team = (raw.get(k) for k in ("id", "title", "time", "rule", "team"))
    if not isinstance(rid, str) or not ID.fullmatch(rid):
        raise ValueError("id 형식 오류")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("title이 비어 있습니다")
    if not isinstance(when, str) or not TIME.fullmatch(when):
        raise ValueError("time은 HH:MM이어야 합니다")
    if not valid_rule(rule):
        raise ValueError("rule 형식 오류")
    if team not in ("claude", "pickle1", "jin"):
        raise ValueError("team 형식 오류")
    text, cwd, model = (raw.get(k, default) for k, default in
                        (("text", ""), ("cwd", ""), ("model", "claude-opus-5-5")))
    if not all(isinstance(v, str) and "\0" not in v for v in (text, cwd, model)) or not model.strip():
        raise ValueError("text, cwd 또는 model 형식 오류")
    prompt = raw.get("promptFile")
    if "promptFile" in raw and (not isinstance(prompt, str) or not prompt.endswith(".md")
                                or ".." in prompt or re.search(r'[<>:"/\\|?*\x00-\x1f]', prompt)):
        raise ValueError("promptFile은 .md 파일 이름만 허용합니다")
    if team == "claude" and (not cwd.strip() or not (prompt or text.strip())):
        raise ValueError("claude에는 cwd와 프롬프트가 필요합니다")
    timeout = raw.get("timeoutMin", 60)
    if (type(timeout) not in (int, float) or not 0 < timeout
            or timeout > MAX_TIMEOUT_MIN):
        raise ValueError("timeoutMin은 유한한 양수여야 합니다")
    enabled = raw.get("enabled", True)
    if type(enabled) is not bool:
        raise ValueError("enabled는 true 또는 false여야 합니다")
    try:
        for value in (title, text, cwd, model, prompt or ""):
            value.encode("utf-8")
    except UnicodeError:
        raise ValueError("문자열은 UTF-8로 표현할 수 있어야 합니다") from None
    return dict(id=rid, title=title.strip(), time=when, rule=rule, team=team, text=text, cwd=cwd,
                model=model, promptFile=prompt, timeoutMin=timeout, enabled=enabled)


def parse_config(source, report, error):
    items, valid = [], {}
    try:
        doc = json.loads(source)
        items = doc.get("items") if isinstance(doc, dict) and doc.get("schema") == CONFIG_SCHEMA else doc
        if not isinstance(items, list):
            raise ValueError("반복 예약 설정 형식 오류")
    except (ValueError, RecursionError) as exc:
        report("config", exc)
        return None
    for index, raw in enumerate(items, 1):
        rid = raw.get("id") if isinstance(raw, dict) else None
        key = rid if isinstance(rid, str) and ID.fullmatch(rid) else "#%d" % index
        try:
            item = validate(raw)
            if item["id"] in valid:
                raise ValueError("id 중복")
            valid[item["id"]] = (index - 1, item)
        except ValueError as exc:
            error("routines.item." + key, exc)
    return items, valid


def display_items(items):
    return [dict({k: item[k] for k in ITEM_FIELDS}, hasText=bool(item["text"].strip()),
                 hasCwd=bool(item["cwd"].strip())) for item in items]


def display_days(items, runs, anchor, today):
    monday = anchor - anchor.weekday() * DAY
    days = []
    for offset in range((anchor - monday).days + 7):
        day = monday + offset * DAY
        key = day.isoformat()
        records = runs.get(key, {}) if day <= today else {}
        rows = []
        for item in items:
            if not matches(item["rule"], day):
                continue
            record = records.get(item["id"])
            status = ("pending" if day >= today else "") if record is None else record["status"]
            if item["team"] == "jin":
                record, status = None, "display"
            label = LABELS.get(status, "")
            rows.append(dict(
                {k: item[k] for k in ("id", "title", "time", "team", "enabled")},
                status=status, statusLabel=record.get("statusLabel", label) if record else label,
                reason=record.get("reason", "") if record else "",
                manual=record.get("manual", False) if record else False,
                hasRecord=record is not None,
            ))
        days.append(dict(date=key, weekday=WEEKDAYS[day.weekday()], items=rows))
    return days


def read_snapshot(data_dir, anchor, now):
    """LIVE 파일용 읽기 전용 요약. 스케줄러 복구나 실행 경로를 부르지 않습니다."""
    def ignore_error(where, exc):
        pass

    try:
        source = (data_dir / "routines.local.json").read_bytes()
    except OSError:
        source = b"[]"
    _, valid = parse_config(source, ignore_error, ignore_error) or ([], {})
    items = sorted((item for _, item in valid.values()), key=lambda item: item["time"])
    try:
        state = json.loads((data_dir / "routine-state.local.json").read_bytes())
    except (OSError, ValueError, RecursionError):
        state = {}
    if not isinstance(state, dict) or state.get("schema") != STATE_SCHEMA:
        state = {}
    runs, manual = (_snapshot_records(state.get(group), valid) for group in ("runs", "manual"))
    recent = [r for dates in (runs, manual) for records in dates.values() for r in records.values()
              if r.get("at") or r.get("updatedAt")]
    recent = sorted(reversed(recent), key=lambda r: r.get("at") or r["updatedAt"], reverse=True)
    return dict(items=display_items(items), days=display_days(items, runs, anchor, now.date()),
                recent=recent[:20], lastById=last_results(state, valid, recent))


def last_results(state, valid, recent):
    # 정리 전 상세 기록이 남아 있는 구버전 파일도 즉시 표시합니다.
    last = {}
    for record in recent:
        rid = record["id"]
        if rid in valid and valid[rid][1]["team"] != "jin":
            last.setdefault(rid, {k: record[k] for k in RECORD_FIELDS if k in record})
    for rid, record in state.get("archivedLast", {}).items():
        if rid in last or rid not in valid or valid[rid][1]["team"] == "jin" or not isinstance(record, dict):
            continue
        day = record.get("date")
        if isinstance(day, str):
            clean = _snapshot_records({day: {rid: record}}, valid)
            if day in clean:
                last[rid] = clean[day][rid]
    return last


def job_digest(item, prompt):
    payload = json.dumps([item, prompt], sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()


def _snapshot_records(dates, valid):
    """손상된 항목은 건너뛰고 화면에 필요한 기록 필드만 복사합니다."""
    clean = {}
    if not isinstance(dates, dict):
        return clean
    for day, records in dates.items():
        try:
            if datetime.strptime(day, "%Y-%m-%d").date().isoformat() != day:
                continue
        except ValueError:
            continue
        if not isinstance(records, dict):
            continue
        for key, record in records.items():
            rid = key.split(":", 1)[0]
            if rid not in valid or valid[rid][1]["team"] == "jin" or not isinstance(record, dict):
                continue
            status = record.get("status")
            if not isinstance(status, str) or status not in LABELS:
                continue
            fields = {k: record[k] for k in ("statusLabel", "reason", "at", "updatedAt")
                      if isinstance(record.get(k), str)}
            try:
                for value in fields.values():
                    value.encode("utf-8")
            except UnicodeError:
                continue
            fields.setdefault("statusLabel", LABELS[status])
            clean.setdefault(day, {})[key] = dict(fields, id=rid, date=day, status=status,
                                                  manual=record.get("manual") is True)
    return clean


def atomic_json(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".", suffix=".tmp",
                                    mode="w", encoding="utf-8", newline="\n", delete=False)
    tmp = Path(f.name)
    try:
        with f:
            json.dump(doc, f, ensure_ascii=True, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def claude_command(executable, model, windows):
    args = [executable, "-p", "--model", model, "--permission-mode", "bypassPermissions"]
    if windows and executable.lower().endswith((".cmd", ".bat")):
        # cmd.exe도 모델을 해석하므로 셸 구문을 포함한 모델은 이 경로에서 거절합니다.
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", model):
            raise ValueError("Windows CLI 모델 이름 형식 오류")
        return ["cmd", "/c"] + args
    return args


def run_claude(args, *, cwd, prompt, timeout, stop, kill_windows, stall_sec=1200, launch=None):
    env = dict(os.environ, CI="1", NO_COLOR="1", PYTHONDONTWRITEBYTECODE="1",
               PYTHONIOENCODING="utf-8")
    options = ({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt"
               else {"start_new_session": True})
    with tempfile.TemporaryFile() as stdin, tempfile.TemporaryFile() as output:
        stdin.write(prompt.encode("utf-8"))
        stdin.seek(0)

        def spawn():
            return subprocess.Popen(args, cwd=cwd, stdin=stdin, stdout=output,
                                    stderr=subprocess.STDOUT, env=env, **options)

        if launch is None:
            proc = spawn()
        else:
            proc, stall_sec = launch(spawn)
            if proc is None:
                return None
        with proc:
            deadline = time.monotonic() + timeout
            last_output, size = time.monotonic(), 0
            status = "failed"
            try:
                while not stop.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        status = "timeout"
                        break
                    current = os.fstat(output.fileno()).st_size
                    if current != size:
                        last_output, size = time.monotonic(), current
                    elif time.monotonic() - last_output >= stall_sec:
                        status = "stalled"
                        break
                    try:
                        code = proc.wait(timeout=min(remaining, 0.25))
                        status = "done" if code == 0 else "failed"
                        break
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if proc.returncode is None:
                    if os.name == "nt":
                        kill_windows(proc)
                    else:
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    proc.wait()
            length = os.fstat(output.fileno()).st_size
            return status, None if status == "timeout" or stop.is_set() else proc.returncode, length


class DisplayOnly(Exception):
    pass


class AlreadyRunning(Exception):
    pass


class UnknownRoutine(Exception):
    pass


class Routines:
    def __init__(self, config_path, state_path, *, settings, create_room, room_status, wake_rooms,
                 save_run, kill_windows, error, log, stop=None, now=None, mask=None,
                 runner=run_claude, which=shutil.which, wake_pc=lambda: None, heavy=None):
        self.config_path = Path(config_path)
        self.state_path = Path(state_path)
        self.settings = settings
        self.create_room = create_room
        self.room_status = room_status
        self.wake_rooms = wake_rooms
        self.save_run = save_run
        self.kill_windows = kill_windows
        self.error = error
        self.log = log
        self.stop = stop if stop is not None else threading.Event()
        self.now = now or (lambda: datetime.now(KST))
        self.runner = runner
        self.which = which
        self.lock = threading.RLock()
        self.jobs = queue.Queue()
        self.recover = []
        self.read_only = False
        self.worker = None
        self.busy = threading.Event()
        self.heavy = heavy
        self.wake_pc = wake_pc
        self.state = None
        self.config_source = None
        self.config_cache = ([], {})

    def _now(self):
        value = self.now()
        return value.astimezone(KST) if value.tzinfo is not None else value.replace(tzinfo=KST)

    def _report(self, where, exc):
        # 예외에는 프롬프트·cwd·파일 경로가 섞일 수 있어 종류만 전달합니다.
        self.error("routines." + where, RuntimeError(type(exc).__name__))
        try:
            self.log("반복 예약 오류 (" + where + ")")
        except Exception as log_exc:
            self.error("routines.log", RuntimeError(type(log_exc).__name__))

    def _config(self):
        try:
            source = self.config_path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            self._report("config", exc)
            return None
        if source == self.config_source:
            return self.config_cache
        parsed = parse_config(source, self._report, self.error)
        self.config_source = source
        self.config_cache = parsed
        return self.config_cache

    @staticmethod
    def _pruned_state(state, now):
        cutoff = (now.date() - 30 * DAY).isoformat()
        result = dict(state)
        for group in ("runs", "manual"):
            dates = result[group] = dict(state[group])
            for day, records in state[group].items():
                if day >= cutoff or any(r["status"] in ACTIVE for r in records.values()):
                    continue
                del dates[day]
                if group == "runs":
                    # 날짜별 상세와 달리 자동 전달 방지 키에는 만료일이 없습니다.
                    processed = result.get("processed", {})
                    ids = sorted(set(processed.get(day, ())).union(records))
                    result["processed"] = {**processed, day: ids}
                for record in records.values():
                    if record["team"] == "jin":
                        continue
                    rid = record["id"]
                    if record["at"] >= result.get("archivedLast", {}).get(rid, {}).get("at", ""):
                        saved = {k: record[k] for k in RECORD_FIELDS if k in record}
                        result["archivedLast"] = {**result.get("archivedLast", {}), rid: saved}
        return result

    def _save_state(self, state, now):
        state = self._pruned_state(state, now)
        state["updatedAt"] = now.isoformat(timespec="seconds")
        atomic_json(self.state_path, state)
        self.state = state

    def _load_state(self, now, *, read_only=False):
        if self.state is not None and not self.read_only:
            return
        self.read_only = read_only
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.state = dict(schema=STATE_SCHEMA, runs={}, manual={})
            return
        # 읽을 수 없는 기록을 덮어쓰면 이미 넘긴 예약도 다시 넘기게 됩니다.
        if not isinstance(state, dict) or state.get("schema") != STATE_SCHEMA:
            raise ValueError("반복 예약 상태 형식 오류")
        if read_only:
            self.state = state
            return
        changed = False
        pending = []
        for group in ("runs", "manual"):
            for records in state[group].values():
                for record in records.values():
                    if (group == "runs" and record["team"] == "claude" and record["status"] == "pending"
                            and not record.get("startedAt") and record.get("runId")):
                        pending.append(record)
                        continue
                    orphan_claude = record["team"] == "claude" and record["status"] in ("pending", "running")
                    orphan_room = record["team"] == "pickle1" and record["status"] == "sent" and not record.get("roomId")
                    if orphan_claude or orphan_room:
                        self._set_status(record, "failed", now, "서버 재시작",
                                         finishedAt=now.isoformat(timespec="seconds"))
                        changed = True
        if changed:
            self._save_state(state, now)
        else:
            self.state = state

        self.recover = pending

    def _recover_pending(self, valid, now):
        # 조회로는 실행하지 않습니다. 소유자의 첫 tick에서만 대기열을 복원합니다.
        for record in self.recover.copy():
            day = record["date"]
            due = datetime.fromisoformat(day + "T" + record["time"]).replace(tzinfo=KST)
            if now < due:
                continue
            current = valid.get(record["id"])
            item = current[1] if current else None
            if self._expired(record, now):
                self._put(self._set_status(dict(record), "missed", now), now)
            elif (not item or not item["enabled"] or item["team"] != "claude"
                  or item["time"] != record["time"] or not matches(item["rule"], due.date())):
                self._put(self._set_status(dict(record), "skipped", now, "예약 변경"), now)
            else:
                self._dispatch(item, day, now, resume=record)
            self.recover.remove(record)

    @staticmethod
    def _set_status(record, status, now, reason="", **extra):
        record.update(status=status, statusLabel=LABELS[status], reason=reason,
                      updatedAt=now.isoformat(timespec="seconds"), **extra)
        return record

    def _put(self, record, now):
        group = "manual" if record["manual"] else "runs"
        day = record["date"]
        state = dict(self.state)
        dates = state[group] = dict(state[group])
        records = dates[day] = dict(dates.get(day, {}))
        rid = record["id"]
        if record["manual"] and rid in records and records[rid]["status"] not in ACTIVE:
            # 같은 날 수동 실행을 다시 해도 앞 결과를 보존합니다.
            previous = records.pop(rid)
            records[rid + ":" + uuid.uuid4().hex] = previous
        records[rid] = record
        self._save_state(state, now)
        return record

    def _records(self):
        return [record for group in ("runs", "manual") for records in self.state[group].values()
                for record in records.values()]

    def _poll_rooms(self, now):
        for record in self._records():
            if record["team"] != "pickle1" or record["status"] != "sent" or not record.get("roomId"):
                continue
            try:
                status = self.room_status(record["roomId"])
                if status in ("done", "stopped"):
                    self._put(self._set_status(dict(record), "done" if status == "done" else "failed", now,
                                               "" if status == "done" else "방 중단",
                                               finishedAt=now.isoformat(timespec="seconds")), now)
            except Exception as exc:
                self._report("room", exc)

    def _active(self, rid):
        return any(r["id"] == rid and r["status"] in ACTIVE for r in self._records())

    @staticmethod
    def _blocked(settings):
        if settings.get("allowLiveCli") is not True:
            return "실제 AI 실행 꺼짐"
        paused = settings.get("pausedTeams")
        if isinstance(paused, list) and "lead" in paused:
            return "일시정지"
        return ""

    def _claude_target(self, item):
        if not Path(item["cwd"]).is_dir():
            return None, "작업 폴더 없음"
        executable = self.which("claude")
        return executable, "" if executable else "클로드 CLI 없음"

    def _prompt(self, item):
        if not item["promptFile"]:
            return item["text"]
        root = self.config_path.parent.resolve() / "routine-prompts"
        target = (root / item["promptFile"]).resolve(strict=True)
        if target.parent != root:
            raise ValueError("프롬프트 경로 오류")
        return target.read_text(encoding="utf-8")

    def _dispatch(self, item, day, now, *, manual=False, status="pending", reason="", resume=None):
        stamp = now.isoformat(timespec="seconds")
        record = {key: item[key] for key in ("id", "title", "time", "team", "model")}
        record.update(date=day, manual=manual, at=stamp)
        if status != "pending":
            return self._put(self._set_status(record, status, now, reason), now)
        if resume:
            record = dict(resume)
        try:
            if item["team"] == "claude":
                reason = self._blocked(self.settings())
                if reason:
                    return self._put(self._set_status(record, "skipped", now, reason), now)
            try:
                prompt = self._prompt(item)
            except (OSError, ValueError, RuntimeError):
                return self._put(self._set_status(record, "skipped", now, "예약 변경" if resume else "프롬프트 파일 없음"), now)
            if item["team"] == "claude":
                run_id = "routine-%s-%s-%s" % (now.strftime("%Y%m%d-%H%M%S"), uuid.uuid4().hex[:12], item["id"][:27])
                digest = job_digest(item, prompt)
                if resume and resume.get("jobDigest") != digest:
                    return self._put(self._set_status(record, "skipped", now, "예약 변경"), now)
                claimed = resume or self._put(self._set_status(dict(record), "pending", now,
                                                               claimedAt=stamp, runId=run_id, jobDigest=digest), now)
                if self.worker is None:
                    worker = threading.Thread(target=self._work, name="jin-routine-claude", daemon=True)
                    worker.start()
                    self.worker = worker
                self.jobs.put((item, prompt, claimed))
                return claimed
            # 방을 만들기 전에 선점합니다. 중간에 재시작돼도 같은 날 다시 넘기지 않습니다.
            self._put(self._set_status(dict(record), "sent", now, claimedAt=stamp), now)
            room = self.create_room(("[반복] " + item["title"])[:60], prompt,
                                    [{"name": "작업", "agent": "pickle1"}], approval="each", origin="반복 예약")
            sent_at = self._now()
            sent = self._put(self._set_status(record, "sent", sent_at, startedAt=stamp,
                                             claimedAt=stamp, roomId=room["id"]), sent_at)
        except Exception as exc:
            self._report("dispatch", exc)
            finished = self._now()
            return self._put(self._set_status(record, "failed", finished, "넘기기 오류",
                                               finishedAt=finished.isoformat(timespec="seconds")), finished)
        try:
            self.wake_rooms()
        except Exception as exc:
            self._report("wake_rooms", exc)
        return sent

    def _work(self):
        while not self.stop.is_set():
            try:
                item, prompt, claimed = self.jobs.get(timeout=0.25)
            except queue.Empty:
                continue
            try:
                self.busy.set()
                self.wake_pc()
                self._run_job(item, prompt, claimed)
            except Exception as exc:
                self._report("worker", exc)
                with self.lock:
                    now = self._now()
                    try:
                        self._put(self._set_status(dict(claimed), "failed", now, "실행 오류",
                                                   finishedAt=now.isoformat(timespec="seconds")), now)
                    except Exception as save_exc:
                        self._report("state", save_exc)
            finally:
                self.busy.clear()
                self.jobs.task_done()
                self.wake_pc()

    @staticmethod
    def _expired(record, now):
        if record["manual"]:
            return False
        due = datetime.fromisoformat(record["date"] + "T" + record["time"]).replace(tzinfo=KST)
        return now - due > LATE

    def _confirm_start(self, item, record, reason):
        # 호출자는 설정 저장·toggle과 같은 잠금을 Popen 반환까지 잡습니다.
        config = self._config()
        if config is None and not record["manual"]:
            self.recover.append(record)
            return None
        current = config and config[1].get(item["id"])
        try:
            unchanged = (current and current[1] == item and
                         job_digest(item, self._prompt(item)) == record["jobDigest"])
        except (OSError, ValueError, RuntimeError):
            unchanged = False
        settings = self.settings()
        reason = (self._blocked(settings) or reason) if unchanged else "예약 변경"
        now = self._now()
        if reason:
            self._put(self._set_status(record, "skipped", now, reason), now)
            return None
        if self._expired(record, now):
            self._put(self._set_status(record, "missed", now), now)
            return None
        if self.stop.is_set():
            return None
        stall = settings.get("cliStallMin", 20)
        if type(stall) is not int or stall <= 0:
            stall = 20
        started = now.isoformat(timespec="seconds")
        self._put(self._set_status(dict(record), "running", now, startedAt=started), now)
        # 상태 파일 교체가 오래 걸린 경우에도 기한을 넘겨 시작하지 않습니다.
        if not record["manual"]:
            now = self._now()
            if self._expired(record, now):
                self._put(self._set_status(record, "missed", now), now)
                return None
        return started, stall

    def _run_job(self, item, prompt, claimed):
        if self.heavy is None:
            return self._execute_job(item, prompt, claimed)

        import heavy_queue

        def canceled():
            # 자리 대기 중에는 잠금을 놓고, 매 점검과 실제 시작 직전에 다시 확인합니다.
            with self.lock:
                if self.stop.is_set():
                    return True
                now = self._now()
                if self._expired(claimed, now):
                    self._put(self._set_status(dict(claimed), "missed", now), now)
                    return True
                reason = self._blocked(self.settings())
                config = self._config()
                if config and config[1].get(item["id"], (None, None))[1] != item:
                    reason = "예약 변경"
                if reason:
                    self._put(self._set_status(dict(claimed), "skipped", now, reason), now)
                    return True
                return False

        try:
            with self.heavy.slot(canceled):
                self._execute_job(item, prompt, claimed)
        except heavy_queue.Canceled:
            return
        except heavy_queue.WaitExpired:
            with self.lock:
                now = self._now()
                status = "missed" if self._expired(claimed, now) else "skipped"
                self._put(self._set_status(dict(claimed), status, now, "실행 자리 대기 시간 초과"), now)

    def _execute_job(self, item, prompt, claimed):
        record = dict(claimed)
        executable, reason = self._claude_target(item)
        args = claude_command(executable, item["model"], os.name == "nt") if executable else []
        started = None
        stall = 20

        def launch(spawn):
            nonlocal started, stall
            with self.lock:
                confirmed = self._confirm_start(item, record, reason)
                if not confirmed:
                    return None, None
                started, stall = confirmed
                return spawn(), stall * 60

        t0 = time.monotonic()
        try:
            options = dict(cwd=item["cwd"], prompt=prompt, timeout=item["timeoutMin"] * 60,
                           stop=self.stop, kill_windows=self.kill_windows)
            if self.runner is run_claude:
                result = self.runner(args, **options, launch=launch)
                if result is None:
                    return
                status, code, length = result
            else:
                # 시험 실행기는 별도 프로세스 없이 완료까지 모의합니다.
                with self.lock:
                    confirmed = self._confirm_start(item, record, reason)
                    if not confirmed:
                        return
                    started, stall = confirmed
                status, code, output = self.runner(args, **options, stall_sec=stall * 60)
                length = len(output) if isinstance(output, bytes) else output
            reason = "종료코드 %d" % code if status == "failed" and code is not None else ""
            if status == "stalled":
                status, code, reason = "failed", None, "멈춤 — %d분 동안 출력 없음" % stall
                self.log(reason)
            if status == "failed" and self.stop.is_set():
                reason = "서버 종료"
        except subprocess.TimeoutExpired as exc:
            status, code, length = "timeout", None, len(exc.output or b"")
        except Exception as exc:
            self._report("claude", exc)
            status, code, length, reason = "failed", None, 0, "실행 오류"
        duration = round((time.monotonic() - t0) * 1000)
        now = self._now()
        finished = now.isoformat(timespec="seconds")
        try:
            self.save_run(dict(id=record["runId"], kind="routine", routineId=item["id"],
                               title=item["title"], team=item["team"], model=item["model"],
                               status=status, reason=reason, ok=status == "done", exitCode=code, durationMs=duration, startedAt=started,
                               finishedAt=finished, timeoutMin=item["timeoutMin"], manual=record["manual"],
                               outputBytes=length))
        except Exception as exc:
            self._report("save_run", exc)
        with self.lock:
            self._put(self._set_status(record, status, now, reason, startedAt=started, finishedAt=finished,
                                       exitCode=code, durationMs=duration), now)

    def tick(self):
        with self.lock:
            now = self._now()
            self._load_state(now)
            self._poll_rooms(now)
            pruned = self._pruned_state(self.state, now)
            if pruned != self.state:
                self._save_state(pruned, now)
            config = self._config()
            if config is None:
                return
            _, valid = config
            self._recover_pending(valid, now)
            today = now.date()
            enabled = sorted(item["id"] for _, item in valid.values() if item["enabled"])
            # 마지막 확인 이후 절전·종료 중 지난 날짜만 복구합니다.
            last = self.state.get("checkedDate", today.isoformat())
            first = max(today - 30 * DAY, datetime.fromisoformat(last).date())
            previous = self.state.get("enabledIds", [])
            ordered = sorted(valid.values(), key=lambda pair: pair[1]["time"])
            for offset in range(max(1, (today - first).days), -1, -1):
                day = today - offset * DAY
                key = day.isoformat()
                for _, item in ordered:
                    if item["team"] == "jin" or not item["enabled"] or not matches(item["rule"], day):
                        continue
                    if (item["id"] in self.state["runs"].get(key, {})
                            or item["id"] in self.state.get("processed", {}).get(key, ())):
                        continue
                    due = datetime.fromisoformat(key + "T" + item["time"]).replace(tzinfo=KST)
                    age = now - due
                    if age < timedelta(0) or (offset and age > LATE and (day < first or item["id"] not in previous)):
                        continue
                    if age > LATE:
                        self._dispatch(item, key, now, status="missed")
                    elif item["team"] == "pickle1" and key in self.state.get("restoredRoomDays", ()):
                        self._dispatch(item, key, now, status="skipped", reason="복원한 방 전달 확인 필요")
                    elif self._active(item["id"]):
                        self._dispatch(item, key, now, status="skipped", reason="앞 실행 중")
                    else:
                        self._dispatch(item, key, now)
            if (enabled or previous) and (last != today.isoformat() or enabled != previous):
                self._save_state(dict(self.state, checkedDate=today.isoformat(), enabledIds=enabled), now)

    def run_forever(self):
        while not self.stop.is_set():
            try:
                self.tick()
            except Exception as exc:
                self._report("tick", exc)
            self.stop.wait(POLL_SEC)

    def wait_for_worker(self):
        worker = self.worker
        if worker is not None:
            worker.join(timeout=15)

    def toggle(self, rid, enabled):
        with self.lock:
            items, valid = self._config() or ([], {})
            if rid not in valid:
                raise UnknownRoutine
            index, item = valid[rid]
            enabled = not item["enabled"] if enabled is None else enabled
            items = list(items)
            items[index] = dict(items[index], enabled=enabled)
            atomic_json(self.config_path, dict(schema=CONFIG_SCHEMA, items=items))
            return enabled

    def run_now(self, rid):
        with self.lock:
            now = self._now()
            _, valid = self._config() or ([], {})
            if rid not in valid:
                raise UnknownRoutine
            _, item = valid[rid]
            if item["team"] == "jin":
                raise DisplayOnly
            self._load_state(now)
            self._poll_rooms(now)
            if self._active(rid):
                raise AlreadyRunning
            record = self._dispatch(item, now.date().isoformat(), now, manual=True)
            return {key: record[key] for key in RECORD_FIELDS if key in record}

    def view(self, *, read_only=False):
        with self.lock:
            now = self._now()
            _, valid = self._config() or ([], {})
            try:
                if read_only:
                    self.state = None  # 다른 허브가 기록을 갱신합니다.
                self._load_state(now, read_only=read_only)
            except Exception as exc:
                self._report("state", exc)
            if not read_only and self.state is not None:
                self._poll_rooms(now)
            items = [item for _, item in sorted(valid.values(), key=lambda pair: pair[1]["time"])]
            today = now.date().isoformat()
            scheduled = self.state["runs"].get(today, {}) if self.state is not None else {}
            today_items = []
            upcoming = []
            for item in items:
                if matches(item["rule"], now.date()):
                    record = dict(item, status="pending", statusLabel=LABELS["pending"], reason="", manual=False)
                    if item["team"] == "jin":
                        record.update(status="display", statusLabel=LABELS["display"])
                    else:
                        record.update(scheduled.get(item["id"], {}))
                    today_items.append({key: record[key] for key in TODAY_FIELDS})
            for offset in range(1, 8):
                day = now.date() + offset * DAY
                upcoming.append(dict(date=day.isoformat(), weekday=WEEKDAYS[day.weekday()],
                                     items=[{k: i[k] for k in ("id", "title", "time", "team")} for i in items
                                            if i["enabled"] and matches(i["rule"], day)]))
            records = self._records() if self.state else []
            recent = sorted((r for r in reversed(records) if r["team"] != "jin"),
                            key=lambda r: r["at"], reverse=True)
            return dict(ok=True, readOnly=read_only, now=now.isoformat(timespec="seconds"), pollSec=POLL_SEC,
                        items=display_items(items), lastById=last_results(self.state or {}, valid, recent),
                        today=dict(date=today, weekday=WEEKDAYS[now.weekday()], items=today_items),
                        upcoming=upcoming,
                        days=display_days(items, self.state["runs"] if self.state else {},
                                          now.date(), now.date()),
                        recent=[{k: r[k] for k in RECORD_FIELDS if k in r} for r in recent[:20]])
