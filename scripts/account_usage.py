"""Read local account usage for the Jin dashboard.

코덱스 계정은 두 곳에서 읽습니다.
- 실시간: `codex app-server` 의 account/rateLimits/read — 코덱스 앱이 보여 주는 그 값입니다(한도는 쓰지 않습니다).
  5분마다 한 번만 묻고, 화면의 [새로 확인]은 바로 묻습니다.
- 기록: ~/.codex*/sessions 의 rollout 기록 — auth.json 갱신 이후의 수치와 '한도에 닿음' 오류입니다.
둘 가운데 더 늦게 본 값을 쓰고, 어느 쪽 값인지(source)와 본 때(checkedAt)를 함께 돌려줍니다.
"""

import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
ACCOUNTS = {"codex": ".codex", "codex2": ".codex-2", "codex3": ".codex-3"}
LOG_DAYS = 14                 # rollout 날짜 폴더를 며칠 거슬러 볼지
LOG_FILES = 60                # 그 가운데 최근에 쓴 파일 몇 개를 읽을지
LIVE_TTL = 300                # 실시간 값을 다시 묻는 간격(초)
LIVE_TIMEOUT = 40             # 계정 하나를 묻는 데 기다리는 시간(초) — app-server 가 뜨는 데 10~20초
STALE_HOURS = 6               # 이보다 오래된 기록은 화면에 '오래됨'
NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
LIMIT_RE = re.compile(r"try again at (?:([a-z]{3})[a-z]* (\d{1,2})(?:st|nd|rd|th)?,? (\d{4}),? )?"
                      r"(\d{1,2}):(\d{2}) ?([ap]m)\b", re.IGNORECASE)
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun",
                                      "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}


def limit_reset_at(message, stamp=None):
    """날짜 없는 'try again at 8:53 PM'은 조회일이 아니라 오류가 발생한 한국 시각 기준입니다."""
    m = LIMIT_RE.search(message or "")
    if not m or not 1 <= int(m.group(4)) <= 12:
        return None
    hour = int(m.group(4)) % 12 + (12 if m.group(6).upper() == "PM" else 0)
    try:
        minute = int(m.group(5))
        if m.group(1):
            month = MONTHS[m.group(1).lower()]
            return datetime(int(m.group(3)), month, int(m.group(2)), hour, minute, tzinfo=KST)
        if stamp is not None:
            local = stamp.astimezone(KST).replace(second=0, microsecond=0)
            reset = local.replace(hour=hour, minute=minute)
            return reset if reset >= local else reset + timedelta(days=1)
    except (KeyError, ValueError, OverflowError):
        return None
    return None


def _limit_hit(event):
    """rollout 한 줄이 '한도에 닿음' 오류(usage_limit_exceeded)면 그 메시지, 아니면 None."""
    payload = event.get("payload")
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if isinstance(error, dict) and error.get("codex_error_info") == "usage_limit_exceeded":
        return str(error.get("message") or "")
    if payload.get("codex_error_info") == "usage_limit_exceeded":
        return str(payload.get("message") or "")
    return None


def _auth_mtime(home):
    """rollout에는 계정 ID가 없습니다. 로그인 파일은 내용 없이 변경 시각만 봅니다."""
    try:
        return (home / "auth.json").stat().st_mtime_ns
    except OSError:
        return None                                    # 로그아웃·교체 중에는 이전 기록을 숨깁니다


def _log_usage(home, now, auth_mtime):
    """창별 마지막 수치와, 어느 창인지 확인할 수 없는 한도 오류를 구분합니다."""
    if auth_mtime is None:
        return [], None
    cutoff = auth_mtime / 1_000_000_000
    root = home / "sessions"
    paths = []
    hit = None                                         # 가장 최근의 '한도에 닿음' (본 때, 풀리는 때)
    for offset in range(LOG_DAYS):
        day = (now - timedelta(days=offset)).strftime("%Y/%m/%d")
        for path in (root / day).glob("rollout-*.jsonl"):
            try:
                paths.append((path.stat().st_mtime, path))
            except OSError:
                continue
    latest = {}
    for _, path in sorted(paths, reverse=True)[:LOG_FILES]:
        try:
            with path.open(encoding="utf-8") as fp:
                for line in fp:
                    if '"rate_limits"' not in line and "usage_limit_exceeded" not in line:
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    try:
                        stamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
                    except (KeyError, ValueError, TypeError, AttributeError):
                        continue
                    if stamp.tzinfo is None:
                        stamp = stamp.replace(tzinfo=timezone.utc)
                    # 로그인 전부터 쓰던 파일에 새 줄이 추가될 수 있어 각 이벤트를 비교합니다.
                    if stamp.timestamp() < cutoff:
                        continue
                    message = _limit_hit(event)
                    if message is not None:
                        if hit is None or stamp > hit[0]:
                            hit = (stamp, limit_reset_at(message, stamp))
                        continue
                    payload = event.get("payload")
                    limits = payload.get("rate_limits") if isinstance(payload, dict) else None
                    if not isinstance(limits, dict) or (limits.get("limit_id") or "codex") != "codex":
                        continue
                    for name in ("primary", "secondary"):
                        window = limits.get(name)
                        if not isinstance(window, dict):
                            continue
                        pct, reset = window.get("used_percent"), window.get("resets_at")
                        if type(pct) not in (int, float) or not 0 <= pct <= 100:
                            continue
                        if name not in latest or stamp > latest[name][0]:
                            minutes = window.get("window_minutes")
                            latest[name] = (stamp, pct, reset, minutes)
        except OSError:
            continue
    windows = []
    for name, (stamp, pct, reset, minutes) in latest.items():
        if type(reset) in (float, int):
            try:
                reset_at = datetime.fromtimestamp(reset, KST)
            except (ValueError, OverflowError, OSError):
                reset_at = None
        else:
            reset_at = None
        windows.append({
            "kind": name,
            "minutes": minutes if type(minutes) is int and minutes > 0 else None,
            "usedPct": pct,
            "expired": reset_at is not None and reset_at <= now,
            "resetsAt": reset_at.isoformat(timespec="seconds") if reset_at else None,
            "observedAt": stamp.astimezone(KST).isoformat(timespec="seconds"),
            "source": "log",
        })
    unknown = None
    if hit is not None and all(row[0] < hit[0] for row in latest.values()):
        unknown = _apply_limit_hit(windows, hit, now)
    return sorted(windows, key=lambda window: (window["minutes"] or 0, window["kind"])), unknown


def rate_windows(home, now):
    """확인된 창만 반환합니다. 창을 모르는 오류는 account_usage에서 따로 표시합니다."""
    return _log_usage(home, now, _auth_mtime(home))[0]


def _apply_limit_hit(windows, hit, now):
    """오류 문구는 분까지만 나옵니다. 정확히 한 창과 일치할 때만 그 창을 갱신합니다."""
    stamp, reset_at = hit
    if reset_at is None:
        return hit
    matches = [w for w in windows if w["resetsAt"] and
               datetime.fromisoformat(w["resetsAt"]).replace(second=0) == reset_at]
    if len(matches) != 1:
        return hit if reset_at > now else None
    # 문구에서 빠진 초는 rate_limits에 남아 있습니다.
    if not matches[0]["expired"]:
        matches[0].update({"usedPct": 100, "limitReached": True,
                           "observedAt": stamp.astimezone(KST).isoformat(timespec="seconds")})


# ── 실시간(코덱스 app-server) ─────────────────────────────────────────────────
class LiveError(Exception):
    pass


def live_windows(result, now):
    """account/rateLimits/read 의 답 → 화면 창 목록. 계정 번호 같은 것은 넣지 않습니다."""
    if not isinstance(result, dict):
        raise LiveError("답의 꼴이 다릅니다")
    snap = (result.get("rateLimitsByLimitId") or {}).get("codex") or result.get("rateLimits")
    if not isinstance(snap, dict):
        raise LiveError("한도 값이 없습니다")
    observed = now.astimezone(KST).isoformat(timespec="seconds")
    reached = bool(snap.get("rateLimitReachedType")) or result.get("ordinaryUsageAllowed") is False
    windows = []
    for name in ("primary", "secondary"):
        window = snap.get(name)
        if not isinstance(window, dict):
            continue
        pct, minutes, reset = window.get("usedPercent"), window.get("windowDurationMins"), window.get("resetsAt")
        if type(pct) not in (int, float) or not 0 <= pct <= 100:
            continue
        reset_at = None
        if type(reset) in (int, float):
            try:
                reset_at = datetime.fromtimestamp(reset, KST)
            except (ValueError, OverflowError, OSError):
                reset_at = None
        entry = {"kind": name, "minutes": minutes if type(minutes) is int and minutes > 0 else None,
                 "usedPct": pct, "expired": reset_at is not None and reset_at <= now,
                 "resetsAt": reset_at.isoformat(timespec="seconds") if reset_at else None,
                 "observedAt": observed, "source": "live"}
        if reached and pct >= 100:
            entry["limitReached"] = True
        windows.append(entry)
    plan = snap.get("planType")
    return {"windows": sorted(windows, key=lambda w: (w["minutes"] or 0, w["kind"])), "limitReached": reached,
            "plan": plan if isinstance(plan, str) else None}


def _stop(proc):
    if proc.poll() is not None:
        return
    try:
        proc.stdin.close()                             # app-server 는 입력이 닫히면 스스로 끝납니다
        proc.wait(timeout=3)
        return
    except Exception:                                  # noqa: BLE001 — 아래에서 자식까지 끝냅니다
        pass
    if os.name == "nt":                                # codex.cmd → node → codex.exe 까지
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL, capture_output=True, timeout=10, **NO_WINDOW)
        except Exception:                              # noqa: BLE001
            pass
    try:
        proc.kill()
        proc.wait(timeout=3)
    except Exception:                                  # noqa: BLE001
        pass


def read_live_limits(home, now, timeout=LIVE_TIMEOUT, exe=None):
    """`codex app-server` 에 이 계정(CODEX_HOME)의 한도를 묻습니다 — 코덱스 앱과 같은 값, 한도는 쓰지 않습니다."""
    exe = exe or shutil.which("codex")
    if not exe:
        raise LiveError("codex CLI 를 찾지 못했습니다")
    if not (home / "auth.json").is_file():            # 로그인 파일은 있는지만 봅니다
        raise LiveError("이 계정은 로그인돼 있지 않습니다")
    env = dict(os.environ, CODEX_HOME=str(home), CODEX_SQLITE_HOME=str(home))
    proc = subprocess.Popen([exe, "app-server"], cwd=str(home), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, env=env, **NO_WINDOW)
    lines = queue.Queue()

    def pump():
        try:
            for raw in proc.stdout:
                lines.put(raw)
        except (OSError, ValueError):
            pass
        lines.put(None)

    def send(doc):
        proc.stdin.write((json.dumps(doc) + "\n").encode("utf-8"))
        proc.stdin.flush()

    def answer(want, deadline):
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise LiveError("%d초 안에 답이 없었습니다" % timeout)
            try:
                raw = lines.get(timeout=left)
            except queue.Empty:
                continue
            if raw is None:
                raise LiveError("codex app-server 가 끝났습니다")
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if isinstance(msg, dict) and msg.get("id") == want:
                if "error" in msg:
                    # 서버의 오류 원문에 로그인 정보가 들어 있을 수 있습니다.
                    raise LiveError("codex app-server 에서 한도를 확인하지 못했습니다")
                return msg.get("result")

    threading.Thread(target=pump, daemon=True, name="jin-usage-pump").start()
    deadline = time.monotonic() + timeout
    try:
        send({"id": 1, "method": "initialize",
              "params": {"clientInfo": {"name": "jin_usage", "title": "Jin", "version": "1"}}})
        answer(1, deadline)
        send({"method": "initialized"})
        send({"id": 2, "method": "account/rateLimits/read", "params": {"excludeResetCreditDetails": True}})
        result = answer(2, deadline)
    except OSError:
        raise LiveError("codex app-server 와 이야기하지 못했습니다") from None
    finally:
        _stop(proc)
    return live_windows(result, now)


class LiveCodexUsage:
    """계정별 실시간 한도를 LIVE_TTL 동안 기억하고, 오래되면 뒤에서 새로 묻습니다(화면은 기다리지 않음)."""

    def __init__(self, reader=read_live_limits, ttl=LIVE_TTL, clock=time.monotonic):
        self.reader, self.ttl, self.clock = reader, ttl, clock
        self.lock = threading.Lock()
        self.data = {}                                 # 계정 → 마지막으로 받은 값
        self.errors = {}                               # 계정 → 마지막 실패 글
        self.tried = {}                                # 계정 → 마지막으로 물은 때(clock)
        self.running = {}                              # 계정 → 묻는 중인 스레드
        self.logins = {}                               # 계정 → 홈과 로그인 파일 변경 시각

    def _check_login(self, provider, home):
        login = (home, _auth_mtime(home))
        if self.logins.get(provider) == login:
            return True
        self.logins[provider] = login
        self.data.pop(provider, None)
        self.errors.pop(provider, None)
        self.tried.pop(provider, None)
        self.running.pop(provider, None)
        return False

    def _refresh(self, provider, home):
        try:
            got = self.reader(home, datetime.now(KST))
            error = ""
        except LiveError as e:
            got, error = None, str(e)
        except Exception as e:                         # noqa: BLE001 — 화면에는 짧게만
            got, error = None, type(e).__name__
        with self.lock:
            if self.running.get(provider) is not threading.current_thread() or not self._check_login(provider, home):
                return                                 # 로그인 전에 시작한 조회의 뒤늦은 응답
            if got is not None:
                self.data[provider] = got
                self.errors.pop(provider, None)
            else:
                self.errors[provider] = error
            self.running.pop(provider, None)

    def lookup(self, homes, force=False, wait=0.0):
        """homes = [(계정, 폴더)…]. 오래됐거나 force 면 새로 묻고, wait 초까지 기다립니다."""
        with self.lock:
            now = self.clock()
            for provider, home in homes:
                self._check_login(provider, home)
                due = force or provider not in self.tried or now - self.tried[provider] >= self.ttl
                if due and provider not in self.running:
                    worker = threading.Thread(target=self._refresh, args=(provider, home), daemon=True,
                                              name="jin-usage-" + provider)
                    self.running[provider] = worker
                    self.tried[provider] = now
                    worker.start()
            waiting = [self.running[p] for p, _ in homes if p in self.running]
        if wait > 0:
            deadline = time.monotonic() + wait
            for worker in waiting:
                worker.join(max(0.0, deadline - time.monotonic()))
        with self.lock:
            for provider, home in homes:
                self._check_login(provider, home)
            return {p: {"live": self.data.get(p), "error": self.errors.get(p, ""), "busy": p in self.running}
                    for p, _ in homes}


def claude_limit_windows(profile, now):
    try:
        record = json.loads((profile / "caches" / "claudeAgent.json").read_text(encoding="utf-8-sig"))
        if record["driver"] != "claudeAgent" or record["instanceId"] != "claudeAgent":
            return []
        usage = record["usageLimits"]
        if usage.get("unavailable"):
            return []
        observed = datetime.fromisoformat(usage["checkedAt"].replace("Z", "+00:00"))
        raw_windows = usage["windows"]
        if observed.tzinfo is None or not isinstance(raw_windows, list):
            return []
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return []

    elapsed_minutes = (now - observed).total_seconds() / 60
    windows = []
    for window in raw_windows:
        if not isinstance(window, dict) or window.get("kind") not in ("session", "weekly"):
            continue
        pct, minutes = window.get("usedPercent"), window.get("windowDurationMins")
        if type(pct) not in (int, float) or not 0 <= pct <= 100 or type(minutes) is not int or minutes <= 0:
            continue
        reset = window.get("resetsAt")
        try:
            reset_at = datetime.fromisoformat(reset.replace("Z", "+00:00")) if reset is not None else None
        except (AttributeError, ValueError, TypeError):
            continue
        if reset_at is not None and reset_at.tzinfo is None:
            continue

        kind = "primary" if window["kind"] == "session" else "secondary"
        entry = {
            "kind": kind,
            "minutes": minutes,
            "usedPct": pct,
            "expired": reset_at <= now if reset_at is not None else elapsed_minutes >= minutes,
            "resetsAt": reset_at.astimezone(KST).isoformat(timespec="seconds") if reset_at else None,
            "observedAt": observed.astimezone(KST).isoformat(timespec="seconds"),
        }
        if kind == "secondary" and window.get("id") != "seven_day":
            label = window.get("label")
            if isinstance(label, str) and label:
                entry["label"] = label.replace("Weekly", "주간", 1)
        windows.append(entry)
    return sorted(windows, key=lambda window: (window["minutes"], bool(window.get("label"))))


def claude_usage(t3_config, now=None):
    entry = {"provider": "claudeAgent", "label": "클로드", "windows": [], "usedPct": None, "lastUsage": None}
    home = Path.home() / ".claude"
    t3_home = os.environ.get("T3CODE_HOME")
    try:
        config = json.loads(t3_config.read_text(encoding="utf-8-sig"))
        t3_home = config["env"]["T3CODE_HOME"] or t3_home
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        pass
    try:
        if not t3_home:
            raise ValueError("T3CODE_HOME is unavailable")
        profile = Path(t3_home).expanduser()
        settings = json.loads((profile / "userdata" / "settings.json").read_text(encoding="utf-8-sig"))
        provider = settings["providerInstances"]["claudeAgent"]
        if provider.get("enabled") is True and provider.get("driver") == "claudeAgent":
            entry["windows"] = claude_limit_windows(profile, now or datetime.now(KST))
            entry["usedPct"] = max((window["usedPct"] for window in entry["windows"] if not window["expired"]),
                                   default=None)
        configured_home = provider.get("config", {}).get("homePath")
        if configured_home:
            home = Path(os.path.expandvars(configured_home)).expanduser()
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        pass
    candidates = []
    for path in (home / "projects").glob("*/*.jsonl"):
        try:
            info = path.stat()
            candidates.append((info.st_mtime, info.st_size, path))
        except OSError:
            continue
    latest = None
    for modified, size, path in sorted(candidates, reverse=True)[:12]:
        if latest is not None and modified < latest.timestamp():
            break
        try:
            with path.open("rb") as stream:
                start = max(0, size - 8 * 1024 * 1024)
                stream.seek(start)
                if start:
                    stream.readline()
                lines = stream.read(8 * 1024 * 1024).splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            if b'"usage"' not in line or b'"assistant"' not in line:
                continue
            try:
                event = json.loads(line)
                if event.get("type") != "assistant":
                    continue
                message = event["message"]
                if message.get("model") == "<synthetic>":
                    continue
                usage = message["usage"]
                if not any(key in usage for key in ("input_tokens", "output_tokens")):
                    continue
                observed = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
                if observed.tzinfo is None:
                    continue
                tokens = {key: usage.get(key, 0) for key in ("input_tokens", "output_tokens",
                                                            "cache_creation_input_tokens", "cache_read_input_tokens")}
                if not all(type(value) is int and value >= 0 for value in tokens.values()):
                    continue
            except (ValueError, AttributeError, TypeError, KeyError):
                continue
            if latest is None or observed > latest:
                latest = observed
                entry["lastUsage"] = {**tokens, "observedAt": observed.astimezone(KST).isoformat(timespec="seconds")}
            break
    return entry


def _newest(windows):
    return max((window["observedAt"] for window in windows if window.get("observedAt")), default=None)


def _stale(observed, now):
    try:
        return now - datetime.fromisoformat(observed) > timedelta(hours=STALE_HOURS)
    except (TypeError, ValueError):
        return False


def account_usage(t3_config, now=None, live=None, refresh=False):
    """live = LiveCodexUsage(실시간 값을 함께 볼 때). refresh 면 실시간 값을 바로 새로 묻고 기다립니다."""
    now = now or datetime.now(KST)
    homes = [(provider, Path.home() / folder) for provider, folder in ACCOUNTS.items()]
    logins = {provider: _auth_mtime(home) for provider, home in homes}
    snapshot = live.lookup(homes, force=refresh, wait=LIVE_TIMEOUT + 5 if refresh else 0) if live else {}
    accounts = []
    for number, (provider, home) in enumerate(homes, start=1):
        try:
            windows, unknown = _log_usage(home, now, logins[provider])
        except OSError:
            windows, unknown = [], None
        state = snapshot.get(provider) or {}
        if logins[provider] != _auth_mtime(home):
            windows, unknown, state = [], None, {}       # 조회 도중 계정이 바뀌었습니다
        source = "log" if windows or unknown else "none"
        checked = unknown[0].astimezone(KST).isoformat(timespec="seconds") if unknown else _newest(windows)
        reached = bool(unknown) or any(w.get("limitReached") and not w["expired"] for w in windows)
        got = state.get("live")
        live_checked = _newest(got["windows"]) if got else None
        if live_checked and live_checked >= (checked or ""):
            source, checked, unknown = "live", live_checked, None
            windows = [dict(window) for window in got["windows"]]
            reached = got["limitReached"]
            # 캐시가 유효한 5분 사이에도 한도 창은 초기화될 수 있습니다.
            for window in windows:
                if window["resetsAt"] and datetime.fromisoformat(window["resetsAt"]) <= now:
                    window["expired"] = True
                    window.pop("limitReached", None)
            if any(w.get("limitReached") for w in got["windows"]):
                reached = any(w.get("limitReached") for w in windows)
        active = [window["usedPct"] for window in windows if not window["expired"]]
        entry = {"provider": provider, "label": "코덱스%d" % number, "windows": windows,
                 "usedPct": None if unknown else max(active, default=None), "source": source, "checkedAt": checked,
                 "stale": bool(checked) and _stale(checked, now), "limitReached": bool(reached)}
        if unknown:
            entry["limitWindowUnknown"] = True
            entry["limitResetsAt"] = unknown[1].isoformat(timespec="seconds") if unknown[1] else None
        if live is not None:
            entry["liveError"] = state.get("error", "") if source != "live" else ""
            entry["liveBusy"] = bool(state.get("busy"))
        accounts.append(entry)
    claude = claude_usage(t3_config, now)
    checked = _newest(claude["windows"])
    claude.update({"source": "t3" if claude["windows"] else "none", "checkedAt": checked,
                   "stale": bool(checked) and _stale(checked, now), "limitReached": False})
    accounts.append(claude)
    return {"ok": True, "accounts": accounts, "checkedAt": now.astimezone(KST).isoformat(timespec="seconds"),
            "liveTtlSec": LIVE_TTL if live is not None else None}
