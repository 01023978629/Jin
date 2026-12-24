"""만물 현황판과 진단이 함께 쓰는 PC별 폴더 설정."""
import json
import os
from pathlib import Path

import company_config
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


def normalize(value):
    if not isinstance(value, str) or "\x00" in value:
        return ""
    text = value.strip()
    while len(text) >= 2 and text[0] == text[-1] and text[0] in ('"', "'"):
        text = text[1:-1].strip()
    return text


def _configured(path, key="manmulFolder"):
    try:
        return normalize(read_settings(path).get(key))
    except (OSError, ValueError, RecursionError):
        pass
    return ""


def folder(data, bot=None):
    # 지정한 곳이 사라져도 다른 폴더의 원장을 대신 표시하지 않는다.
    value = normalize(os.environ.get("JIN_MANMUL_DIR", "")) or _configured(data / LOCAL)
    if not value:
        # 폴더 기본값은 PC에서 공유한다. 회사 모드 활성화는 server.py에서 설치 경로로 제한한다.
        value = _configured(Path(os.environ.get("JIN_COMPANY_CONFIG") or company_config.company_file()), "root")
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
