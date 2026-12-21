"""만물 현황판과 진단이 함께 쓰는 PC별 폴더 설정."""
import json
import os
from pathlib import Path

import kakaobot_status

LOCAL = "paths.local.json"


def desktop():
    if os.name == "nt":
        import ctypes
        # CSIDL_DESKTOPDIRECTORY: OneDrive 등으로 옮긴 실제 바탕화면.
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:
            return Path(buf.value)
    return Path.home() / "Desktop"


def read_settings(path):
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    if not isinstance(doc, dict):
        raise ValueError("invalid settings")
    return doc


def _configured(path, key="manmulFolder"):
    try:
        value = read_settings(path).get(key)
        if isinstance(value, str) and "\x00" not in value:
            return value.strip()
    except (OSError, ValueError, RecursionError):
        pass
    return ""


def folder(data, bot=None):
    # 지정한 곳이 사라져도 다른 폴더의 원장을 대신 표시하지 않는다.
    value = os.environ.get("JIN_MANMUL_DIR", "").strip() or _configured(data / LOCAL)
    if not value:
        # 폴더 기본값은 PC에서 공유한다. 회사 모드 활성화는 server.py에서 설치 경로로 제한한다.
        company = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Jin" / "company.json"
        value = _configured(Path(os.environ.get("JIN_COMPANY_CONFIG") or company), "root")
    if not value:
        bot = bot if bot is not None else kakaobot_status.find_bot_dir()
        if bot:
            value = _configured(bot / "config.json")
    return Path(value) if value else desktop() / "만물"


def diagnosis(data, local=False):
    path = folder(data)
    try:
        exists = path.is_dir()
    except (OSError, ValueError):
        exists = False
    if not local:
        return exists, "설정됨" if exists else "없음"
    try:
        field = exists and (path / "_현장.json").is_file()
    except (OSError, ValueError):
        field = False
    return exists, f"{path} · 폴더 {'있음' if exists else '없음'} · _현장.json {'있음' if field else '없음'}"
