"""PC 전용 Atlas 지도. 설치 프로세스와 허브가 같은 파일 잠금을 쓴다."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

if __package__:
    from .keeper import file_lock
else:
    from keeper import file_lock


def status(root):
    folder = root / "data/atlas"
    info = dict(ready=False, builtAt="", head="", reason="")
    try:
        saved = json.loads((folder / "status.json").read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            info.update({k: saved[k] for k in info if isinstance(saved.get(k), str)})
    except (OSError, ValueError):
        pass
    info["ready"] = bool(info["head"] and (folder / "atlas.html").is_file())
    if not (root / ".atlas/model.json").is_file():
        info["reason"] = "코드 지도 모델이 없습니다."
    elif not shutil.which("node"):
        info["reason"] = "Node.js를 찾을 수 없습니다."
    elif not info["ready"] and not info["reason"]:
        info["reason"] = "아직 만든 지도가 없습니다."
    return info


def _build(root, folder, work):
    model = json.loads((root / ".atlas/model.json").read_text(encoding="utf-8-sig"))
    if not isinstance(model, dict) or not isinstance(model.get("root"), dict):
        raise ValueError
    model.update(repo=str(root), publish=False, turns=False, editorUrl="")
    config = work / "model.json"
    config.write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root,
                                   stderr=subprocess.PIPE, timeout=10, text=True).strip()
    page = work / "atlas.html"
    # 원본이 .git/atlas/enabled 를 만들지 않도록 훅에서 호출할 때와 동일하게 설정.
    subprocess.run(["node", "vendor/atlas/build.mjs", str(config), "--no-source",
                    "--no-diffs", "--out", str(page)], cwd=root, check=True,
                   env=dict(os.environ, ATLAS_HOOK="1"), capture_output=True, timeout=120)
    page.replace(folder / "atlas.html")
    return dict(ready=True, builtAt=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                head=head, reason="")


def rebuild(root):
    folder = root / "data/atlas"
    info = status(root)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with file_lock(folder / "build.lock") as acquired:
            if not acquired:
                return dict(info, reason="이미 지도를 만들고 있습니다.")
            if not (root / ".atlas/model.json").is_file() or not shutil.which("node"):
                return info
            with TemporaryDirectory(dir=folder) as tmp:
                work = Path(tmp)
                try:
                    info = _build(root, folder, work)
                except ValueError:
                    info["reason"] = "지도 모델 형식을 확인해 주세요."
                except subprocess.TimeoutExpired:
                    info["reason"] = "지도 생성 시간이 초과됐습니다."
                except (OSError, subprocess.CalledProcessError):
                    info["reason"] = "지도 생성에 실패했습니다. Git과 모델을 확인해 주세요."
                record = work / "status.json"
                record.write_text(json.dumps(info), encoding="utf-8")
                record.replace(folder / "status.json")
    except OSError:
        info["reason"] = "지도를 저장할 수 없습니다."
    return info
