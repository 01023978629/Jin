"""로컬 설정 파일 — 하루 사용량 예산·상한, 가드 규칙, 감시 폴더, GitHub 저장소.

설정은 저장소의 ``config/`` 폴더에 JSON 으로 둡니다. **공개 저장소에 올라가는
파일이므로 고객 이름·전화번호·주소·저장소 비밀값을 넣지 마세요.** 개인용 값은
``config/*.local.json`` (gitignore 대상) 에 두고, 이 모듈이 그 파일을 덮어 읽습니다.

우선순위(낮음 → 높음)::

    코드 기본값 → config/<name>.json → config/<name>.local.json → 환경 변수

지원하는 파일::

- ``config/budget.json``      ``{"usage_budget_daily": 50, "max_usage_pct": 70}``
- ``config/guard_rules.json`` 사례 초안 개인정보·금지 문구 규칙
- ``config/watch_dirs.json``  폴더 감시 대상
- ``config/repos.json``       GitHub 저장소 감시 대상
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MAX_USAGE_PCT = 70.0
DEFAULT_USAGE_BUDGET = 50

BUDGET_FILE = "budget"
GUARD_FILE = "guard_rules"
WATCH_FILE = "watch_dirs"
REPOS_FILE = "repos"


def config_dir(root: str | os.PathLike[str] | None = None) -> Path:
    """설정 폴더. ``WOOCHEOL_CONFIG`` 환경 변수로 덮어쓸 수 있습니다."""
    override = os.environ.get("WOOCHEOL_CONFIG")
    if override:
        return Path(override).expanduser()
    return Path(root).expanduser() / "config" if root else REPO_ROOT / "config"


def read_json(
    name: str, default: Any = None, root: str | os.PathLike[str] | None = None
) -> Any:
    """``config/<name>.json`` 을 읽고, 있으면 ``.local.json`` 로 덮습니다.

    파일이 깨졌으면 예외를 내지 않고 ``default`` 를 돌려줍니다. 호출한 쪽이
    화면에 "설정을 읽지 못했습니다"를 표시할 수 있게 ``load_json`` 을 쓰세요.
    """
    value, _ = load_json(name, default, root)
    return value


def load_json(
    name: str, default: Any = None, root: str | os.PathLike[str] | None = None
) -> tuple[Any, list[str]]:
    """설정과 경고 목록을 함께 돌려줍니다."""
    folder = config_dir(root)
    value: Any = json.loads(json.dumps(default)) if default is not None else {}
    warnings: list[str] = []
    for suffix in (".json", ".local.json"):
        path = folder / f"{Path(name).stem}{suffix}"
        if not path.is_file():
            continue
        try:
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            warnings.append(f"{path.name} 을 읽지 못했습니다: {exc}")
            continue
        if not isinstance(loaded, Mapping) and not isinstance(loaded, list):
            warnings.append(f"{path.name} 의 최상위가 객체나 배열이 아닙니다")
            continue
        value = _deep_merge(value, loaded)
    return value, warnings


def _deep_merge(base: Any, extra: Any) -> Any:
    if isinstance(base, Mapping) and isinstance(extra, Mapping):
        merged = dict(base)
        for key, item in extra.items():
            merged[key] = _deep_merge(merged[key], item) if key in merged else item
        return merged
    if isinstance(base, list) and isinstance(extra, list):
        return list(extra)
    return extra


def write_json(
    name: str, payload: Mapping[str, Any], root: str | os.PathLike[str] | None = None
) -> Path:
    """설정을 원자적으로 씁니다 (임시 파일 → 교체)."""
    folder = config_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{Path(name).stem}.json"
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)
    return path


# ---------------------------------------------------------------- 예산


def load_budget(root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """하루 사용량 예산과 상한. 환경 변수가 설정 파일보다 우선합니다."""
    raw, warnings = load_json(BUDGET_FILE, None, root)
    if not isinstance(raw, Mapping):
        raw = {}
        warnings.append("budget.json 의 최상위가 객체가 아닙니다")
    budget = _positive_int(raw.get("usage_budget_daily"), DEFAULT_USAGE_BUDGET)
    max_pct = _positive_float(raw.get("max_usage_pct"), DEFAULT_MAX_USAGE_PCT, upper=100.0)

    env_budget = os.environ.get("WOOCHEOL_USAGE_BUDGET")
    if env_budget:
        budget = _positive_int(env_budget, budget)
    env_pct = os.environ.get("WOOCHEOL_MAX_USAGE_PCT")
    if env_pct:
        max_pct = _positive_float(env_pct, max_pct, upper=100.0)
    return {
        "usage_budget_daily": budget,
        "max_usage_pct": round(max_pct, 1),
        "source": "env" if (env_budget or env_pct) else ("file" if raw else "default"),
        "warnings": warnings,
    }


def save_budget(
    usage_budget_daily: Any = None,
    max_usage_pct: Any = None,
    root: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """대시보드에서 바꾼 예산·상한을 ``config/budget.json`` 에 저장합니다."""
    current = load_budget(root)
    budget = _strict_int(
        usage_budget_daily if usage_budget_daily is not None else current["usage_budget_daily"],
        "usage_budget_daily",
    )
    max_pct = _strict_float(
        max_usage_pct if max_usage_pct is not None else current["max_usage_pct"],
        "max_usage_pct",
    )
    if budget < 1:
        raise ValueError("usage_budget_daily 는 1 이상이어야 합니다")
    if not 1 <= max_pct <= 100:
        raise ValueError("max_usage_pct 는 1~100 사이여야 합니다")
    path = write_json(
        BUDGET_FILE,
        {"usage_budget_daily": int(budget), "max_usage_pct": round(float(max_pct), 1)},
        root,
    )
    return {
        "ok": True,
        "path": str(path),
        "usage_budget_daily": int(budget),
        "max_usage_pct": round(float(max_pct), 1),
    }


def _strict_int(value: Any, name: str) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{name} 는 정수여야 합니다: {value!r}") from None


def _strict_float(value: Any, name: str) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{name} 는 숫자여야 합니다: {value!r}") from None


def _positive_int(value: Any, fallback: int) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return fallback
    return number if number > 0 else fallback


def _positive_float(value: Any, fallback: float, *, upper: float) -> float:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return fallback
    if number <= 0:
        return fallback
    return min(number, upper)
