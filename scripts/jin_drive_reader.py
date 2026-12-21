"""Optional local read-only recovery for Pickle answers delayed in DriveFS."""
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

FOLDER = "1rrQ6oK8cNjhNcPM3sIl0ONYrY34fj6l3"
LIMIT = 20480

def fetch(args):
    local = Path(os.environ["LOCALAPPDATA"])
    exe = local / "Programs/JinDrive/rclone.exe"
    config = local / "JinDrive/rclone.conf"
    import configparser
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read(config, encoding="utf-8")
    account = cfg["JinAnswers"]
    if (account.get("type") != "drive" or account.get("scope") != "drive.readonly"
            or account.get("root_folder_id") != FOLDER or not account.get("token")):
        raise PermissionError("Read-only Google Drive authorization required")
    cmd = [str(exe), "--config", str(config), "--drive-root-folder-id", FOLDER,
           "--drive-skip-shortcuts", "--drive-skip-gdocs", "--retries", "1",
           "--low-level-retries", "1", "--contimeout", "5s", "--timeout", "10s", *args]
    return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, check=True, timeout=18,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout

def poll(drive, waiting, limit=4):
    expected = {base + ".answer.md": item for base, item in waiting.items()
                if re.fullmatch(r"r[0-9]+-[1-9](?:-r[1-9][0-9]*)?", base)
                and item.get("driveSentAt") and item.get("agent") == "pickle1"}
    if not expected:
        return 0
    args = ["lsjson", "JinAnswers:", "--files-only", "--max-depth", "1", "--hash-type", "MD5"]
    for name in expected:
        args.extend(["--include", "/" + name])
    records = json.loads(fetch(args))
    count = 0
    for name, item in expected.items():
        hits = [row for row in records if row.get("Path") == name]
        if len(hits) != 1 or not 0 < hits[0]["Size"] <= LIMIT:
            continue
        row = hits[0]
        if datetime.fromisoformat(row["ModTime"].replace("Z", "+00:00")) < datetime.fromisoformat(item["driveSentAt"]):
            continue
        raw = fetch(["cat", "JinAnswers:" + name, "--count", str(LIMIT + 1)])
        if len(raw) != row["Size"] or hashlib.md5(raw).hexdigest() != row.get("Hashes", {}).get("md5"):
            continue
        if not raw.decode("utf-8-sig").strip() or not drive.settings()["enabled"]:
            continue
        path = drive.rooms.inbox / (Path(item["requestFile"]).name.replace(".request.md", ".answer.md"))
        if not path.exists() and drive.rooms.queue_drive_answer(item, raw):
            count += 1
            drive._note("피클 답변 자동 수신 · Google Drive 읽기 전용", name)
            if count >= limit:
                break
    return count
