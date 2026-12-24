"""서버와 독립 진단이 함께 쓰는 회사 설치 판정 (읽기 전용)."""

import json
import os
from pathlib import Path


def company_file():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Jin" / "company.json"


def installed_file(root):
    """같은 PC의 개발용 사본에는 설치본의 설정을 적용하지 않습니다."""
    path = company_file()
    try:
        jin = json.loads(path.read_text("utf-8-sig"))["jin"].strip()
        # 빈 값은 지금 폴더로 풀려 아무 사본이나 설치본이 됩니다.
        # 윈도우 짧은 이름(RUNNER~1)이나 바로가기 폴더로 열어도 같은 곳이면 같은 설치본입니다.
        if jin and Path(jin).resolve() == Path(root).resolve():
            return path
    except (KeyError, ValueError, OSError, TypeError, AttributeError):
        pass
    return None


def briefing_disabled_by(root=None):
    """서버는 시작할 때 적용한 환경을, 독립 진단은 설치 경로까지 확인합니다."""
    if root is not None and installed_file(root) is not None:
        return "company"
    if not os.environ.get("JIN_BRIEFING_OFF"):
        return ""
    return "company" if os.environ.get("JIN_COMPANY_CONFIG") else "server"
