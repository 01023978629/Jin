"""Read local account usage for the Jin dashboard."""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
ACCOUNTS = {"codex": ".codex", "codex2": ".codex-2", "codex3": ".codex-3"}


def rate_windows(home, now):
    root = home / "sessions"
    paths = []
    for offset in range(8):
        day = (now - timedelta(days=offset)).strftime("%Y/%m/%d")
        for path in (root / day).glob("rollout-*.jsonl"):
            try:
                paths.append((path.stat().st_mtime, path))
            except OSError:
                continue
    latest = {}
    for _, path in sorted(paths, reverse=True)[:36]:
        try:
            with path.open(encoding="utf-8") as fp:
                for line in fp:
                    if '"rate_limits"' not in line:
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    payload = event.get("payload")
                    limits = payload.get("rate_limits") if isinstance(payload, dict) else None
                    if not isinstance(limits, dict):
                        continue
                    try:
                        stamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
                    except (KeyError, ValueError, TypeError, AttributeError):
                        continue
                    if stamp.tzinfo is None:
                        stamp = stamp.replace(tzinfo=timezone.utc)
                    for name in ("primary", "secondary"):
                        window = limits.get(name)
                        if not isinstance(window, dict):
                            continue
                        pct, reset = window.get("used_percent"), window.get("resets_at")
                        if type(pct) not in (int, float) or not 0 <= pct <= 100:
                            continue
                        key = (limits.get("limit_id") or "codex", name)
                        if key not in latest or stamp > latest[key][0]:
                            minutes = window.get("window_minutes")
                            latest[key] = (stamp, pct, reset, minutes)
        except OSError:
            continue
    windows = []
    for (_, name), (stamp, pct, reset, minutes) in latest.items():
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
        })
    return sorted(windows, key=lambda window: (window["minutes"] or 0, window["kind"]))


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


def account_usage(t3_config, now=None):
    now = now or datetime.now(KST)
    accounts = []
    for number, (provider, folder) in enumerate(ACCOUNTS.items(), start=1):
        try:
            windows = rate_windows(Path.home() / folder, now)
        except OSError:
            windows = []
        active = [window["usedPct"] for window in windows if not window["expired"]]
        accounts.append({"provider": provider, "label": "코덱스%d" % number, "windows": windows,
                         "usedPct": max(active, default=None)})
    accounts.append(claude_usage(t3_config, now))
    return {"ok": True, "accounts": accounts, "checkedAt": now.astimezone(KST).isoformat(timespec="seconds")}
