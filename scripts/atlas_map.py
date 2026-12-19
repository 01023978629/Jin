"""PC 전용 Atlas 지도. 설치 프로세스와 허브가 같은 파일 잠금을 쓴다."""
from datetime import datetime, timezone
import errno
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time

if __package__:
    from . import error_log
    from .keeper import file_lock
else:
    import error_log
    from keeper import file_lock


def _missing_input(root):
    if not (root / ".atlas/model.json").is_file():
        return "코드 지도 모델이 없습니다."
    if not shutil.which("node"):
        return "Node.js를 찾을 수 없습니다."
    return ""


def status(root):
    folder = root / "data/atlas"
    info = dict(ready=False, builtAt="", head="", reason="", unplaced=0)
    try:
        saved = json.loads((folder / "status.json").read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            info.update({k: saved[k] for k in ("head", "reason", "builtAt")
                         if isinstance(saved.get(k), str)})
            count = saved.get("unplaced")
            if type(count) is int and count >= 0:
                info["unplaced"] = count
    except (OSError, ValueError):
        pass
    info["ready"] = bool(info["head"] and (folder / "atlas.html").is_file())
    info["reason"] = _missing_input(root) or info["reason"]
    if not info["ready"] and not info["reason"]:
        info["reason"] = "아직 만든 지도가 없습니다."
    return info


class _BuildError(Exception):
    """화면에 보여 줄 경로 없는 오류."""


def _stderr_tail(exc):
    data = getattr(exc, "stderr", None) or ""
    if isinstance(data, bytes):
        data = data.decode("utf-8", "replace")
    # 공백이 든 경로도 뒤쪽이 남지 않게 줄 단위로 가린다.
    lines = [re.sub(r"(?:[A-Za-z]:[\\/]|[\\/]).*", "(경로 가림)", line.strip())
             for line in data.splitlines() if line.strip()]
    return " | ".join(lines[-3:])[:80]


def _failure(stage, exc):
    retry = False
    if isinstance(exc, subprocess.CalledProcessError):
        detail = f"종료 코드 {exc.returncode}"
        retry = bool(re.search(r"EBUSY|EAGAIN|EPERM|ETXTBSY|resource temporarily unavailable",
                               str(exc.stderr), re.I))
    elif isinstance(exc, subprocess.TimeoutExpired):
        detail = "시간 초과"
    elif isinstance(exc, OSError):
        code = getattr(exc, "winerror", None) or exc.errno
        detail = f"{type(exc).__name__} {code}" if code else type(exc).__name__
        retry = (isinstance(exc, PermissionError) or exc.errno in (errno.EBUSY, errno.EAGAIN)
                 or getattr(exc, "winerror", None) in (32, 33))
    elif isinstance(exc, json.JSONDecodeError):
        detail = f"JSON {exc.lineno}행 {exc.colno}열"
    else:
        detail = "형식 오류"
    reason = f"{stage} 실패 ({detail})"
    error_log.record_swallowed_error("atlas_map.rebuild", f"{reason} {_stderr_tail(exc)}")
    return reason, retry


def _step(stage, action, *args, **kwargs):
    for attempt in range(2):
        try:
            return action(*args, **kwargs)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            reason, retry = _failure(stage, exc)
            if attempt or not retry:
                raise _BuildError(reason) from exc
            time.sleep(0.25)


def _prepare_model(root, config):
    model = json.loads((root / ".atlas/model.json").read_text(encoding="utf-8-sig"))
    if not isinstance(model, dict) or not isinstance(model.get("root"), dict):
        raise ValueError
    model.update(repo=str(root), publish=False, turns=False, editorUrl="")
    config.write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")


def _build(root, folder, work):
    missing = _missing_input(root)
    if missing:
        error_log.record_swallowed_error("atlas_map.rebuild", missing)
        raise _BuildError(missing)
    config = work / "model.json"
    _step("지도 모델 준비", _prepare_model, root, config)
    head = _step("Git HEAD 확인", subprocess.check_output, ["git", "rev-parse", "HEAD"],
                 cwd=root, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=10,
                 text=True, encoding="utf-8", errors="replace").strip()
    page = work / "atlas.html"
    # 원본이 .git/atlas/enabled 를 만들지 않도록 훅에서 호출할 때와 동일하게 설정.
    result = _step("Node.js 지도 생성", subprocess.run,
                   ["node", "vendor/atlas/build.mjs", str(config), "--no-source",
                    "--no-diffs", "--out", str(page)], cwd=root, check=True,
                   env=dict(os.environ, ATLAS_HOOK="1"), stdin=subprocess.DEVNULL,
                   capture_output=True, timeout=120)
    count = re.search(rb"\b(\d+) unplaced\b", result.stdout)
    if not count:
        raise _BuildError(_failure("Node.js 배치 결과 확인", ValueError())[0])
    _step("지도 파일 교체", page.replace, folder / "atlas.html")
    return dict(ready=True, builtAt=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                head=head, reason="", unplaced=int(count[1]))


def rebuild(root):
    folder = root / "data/atlas"
    info = status(root)
    stage = "지도 폴더 준비"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        stage = "지도 잠금"
        with file_lock(folder / "build.lock") as acquired:
            if not acquired:
                return dict(info, reason="이미 지도를 만들고 있습니다.")
            stage = "지도 임시 폴더 준비"
            with TemporaryDirectory(dir=folder) as tmp:
                work = Path(tmp)
                try:
                    info = _build(root, folder, work)
                except _BuildError as exc:
                    info["reason"] = str(exc)
                record = work / "status.json"
                _step("지도 상태 저장", record.write_text, json.dumps(info), encoding="utf-8")
                _step("지도 상태 파일 교체", record.replace, folder / "status.json")
                stage = "지도 임시 폴더 정리"
    except _BuildError as exc:
        info["reason"] = str(exc)
    except OSError as exc:
        info["reason"] = _failure(stage, exc)[0]
    return info
