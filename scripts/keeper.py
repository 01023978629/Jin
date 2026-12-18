"""One local Jin health check per scheduled invocation. Never stop a listener."""
import argparse
from contextlib import contextmanager
import errno
import os
from datetime import datetime, timezone
import http.client
import json
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

HOST = "127.0.0.1"
MAX_LOG = 1024 * 1024


@contextmanager
def file_lock(path):
    """Lock byte zero, matching FileStream.Lock(0, 1) on Windows."""
    path.parent.mkdir(exist_ok=True)
    with path.open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            yield False
        else:
            yield True  # Closing the handle releases the lock.


@contextmanager
def hub_lock(data, port):
    if os.name != "nt":
        with file_lock(data / f"hub-{port}.lock") as acquired:
            yield acquired
        return

    # Keep the named object alive across Windows sessions until the hub exits.
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    create.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    ctypes.set_last_error(0)
    handle = create(None, False, rf"Global\JinHub-{port}")
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        yield error != 183  # ERROR_ALREADY_EXISTS
    finally:
        kernel.CloseHandle(handle)


def stop_snapshot(data):
    try:
        raw = (data / "keeper-hold.local.json").read_bytes()
        doc = json.loads(raw)
        if isinstance(doc, dict) and doc.get("reason") == "stop":
            return raw
    except (OSError, ValueError, RecursionError):
        pass
    return None


def clear_previous_stop(data, previous):
    if previous is None:
        return
    # A concurrent keeper probe may be waiting for this very server. It
    # times out after five seconds. Never wait on a restart or a new hold.
    deadline = time.monotonic() + 6
    while stop_snapshot(data) == previous:
        with file_lock(data / "keeper.lock") as acquired:
            if acquired:
                if stop_snapshot(data) == previous:
                    (data / "keeper-hold.local.json").unlink()
                    log_result(data / "keeper.log", "cleared-stop-hold")
                return
        if time.monotonic() >= deadline:
            return
        time.sleep(0.1)


def probe(port, timeout=5):
    # Socket timeouts apply to each read. Also bound the whole exchange in
    # case a listener sends a few bytes at a time without finishing.
    result = []

    def request():
        result.append(_probe(port, timeout))

    worker = threading.Thread(target=request, daemon=True)
    worker.start()
    worker.join(timeout)
    return result[0] if result else "occupied"


def _probe(port, timeout):
    # Only an explicit refusal BEFORE connecting permits a launch. Never follow
    # redirects or use a proxy, even if the environment has one configured.
    conn = http.client.HTTPConnection(HOST, port, timeout=timeout)
    try:
        try:
            conn.connect()
        except ConnectionRefusedError:
            return "empty"
        conn.request("GET", "/api/health")
        response = conn.getresponse()
        if response.status == 200:
            doc = json.loads(response.read(1024 * 1024))
            if (isinstance(doc, dict) and doc.get("ok") is True
                    and doc.get("server") == "jin-local-backend" and doc.get("port") == port):
                return "healthy"
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        pass
    finally:
        conn.close()
    return "occupied"


def launch(root, port):
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return subprocess.Popen(
        [str(pythonw), "-X", "utf8", "-B", str(root / "server.py"),
         "--host", HOST, "--port", str(port), "--quiet"],
        cwd=root, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_ready(child, port):
    deadline = time.monotonic() + 60
    while child.poll() is None:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        if probe(port, min(5, left)) == "healthy":
            return True
        time.sleep(max(0, min(1, deadline - time.monotonic())))
    return False


def hold_status(path, now):
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or doc.get("reason") != "restart":
            return "held"
        # PowerShell's round-trip UTC format has seven fractional digits.
        # Python 3.10 accepts only three or six and needs an explicit offset.
        match = re.fullmatch(
            r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,7}))?(?:Z|\+00:00)",
            doc.get("at", ""))
        if not match:
            return "held"
        fraction = (match[2] or "").ljust(6, "0")[:6]
        at = datetime.fromisoformat(f"{match[1]}.{fraction}+00:00")
        return "stale-restart-hold" if now - at.timestamp() >= 900 else "held"
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        return "held"


def check(root, port, dry_run=False, details=None):
    if dry_run:
        return _check(root, port, dry_run, details)
    with file_lock(root / "data" / "keeper.lock") as acquired:
        if not acquired:
            return "busy"
        return _check(root, port, dry_run, details)


def _check(root, port, dry_run, details):
    data = root / "data"
    hold = data / "keeper-hold.local.json"
    state = data / "keeper-state.local.json"
    status = probe(port)
    if status == "healthy":
        if not dry_run:
            state.unlink(missing_ok=True)
        return "healthy"
    if status != "empty":
        return status
    now = time.time()
    reason = hold_status(hold, now)
    if reason == "held":
        return "held"
    if reason and details is not None:
        details["reason"] = reason
    attempts = json.loads(state.read_text(encoding="utf-8")) if state.exists() else []
    if not isinstance(attempts, list) or not all(isinstance(t, (int, float)) for t in attempts):
        raise ValueError("Invalid attempt history")
    recent = [t for t in attempts if t > now - 3600]
    if len(recent) >= 3:
        return "limited"
    if dry_run:
        return "would-start"

    # Reserve the attempt before spawning so crashes and missing executables count.
    data.mkdir(exist_ok=True)
    tmp = data / ".keeper-state.tmp"
    tmp.write_text(json.dumps(recent + [now]), encoding="utf-8")
    tmp.replace(state)
    if hold_status(hold, now) == "held":
        return "held"
    if wait_ready(launch(root, port), port):
        state.unlink(missing_ok=True)
        return "started"
    return "start-failed"


def log_result(path, line):
    path.parent.mkdir(exist_ok=True)
    with path.open("a+b") as stream:
        stream.write((datetime.now(timezone.utc).isoformat() + " " + line + "\n").encode("utf-8"))
        if stream.tell() > MAX_LOG:
            stream.seek(-MAX_LOG // 2, 2)
            stream.readline()
            tail = stream.read()
            stream.seek(0)
            stream.truncate()
            stream.write(tail)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("invalid port")
    root = args.root.resolve()
    result = dict(port=args.port, dryRun=args.dry_run)
    try:
        action = check(root, args.port, args.dry_run, result)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        action = "error-" + type(exc).__name__
    result["action"] = action
    line = json.dumps(result)
    if not args.dry_run:
        log_result(root / "data" / "keeper.log", line)
    if sys.stdout is not None:
        print(line if args.json else "JinKeeper %d %s" % (args.port, action))
    return int(action == "start-failed" or action.startswith("error-"))


if __name__ == "__main__":
    sys.exit(main())
