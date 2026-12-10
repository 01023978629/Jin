"""모듈 온/오프 · 경량화 프로필 — 쓰지 않는 기능은 꺼 두고 무겁게 돌리지 않습니다.

대표님 요구("일단 헤비하게 만들고 필요 없는 기능은 삭제하자")를 그대로 반영합니다.
기능을 지우지 않고 **프로필 하나로 껐다 켤 수 있게** 두었습니다.

- 프리셋: ``minimal`` · ``field_ops`` · ``marketing`` · ``full`` (``config/profiles.json``)
- 개별 토글: ``config/features.local.json`` (gitignore 대상, PC 마다 다름)
- 파이프라인: 꺼진 기능에 속한 단계는 **안전하게 건너뜁니다**(``run_pipeline.py``)
- 대시보드: 꺼진 기능의 탭을 숨기고 [모듈 설정] 카드에서 프로필·토글을 바꿉니다.

우선순위(낮음 → 높음)::

    코드 기본 프리셋 → config/profiles.json → config/features.local.json

``features.local.json`` 예::

    {"profile": "field_ops", "features": {"marketing": false, "warranty": true}}

    from woocheol import profile_manager
    info = profile_manager.resolve()
    info["tabs"]["publish"]            # False → 대시보드 게시 탭 숨김
    info["steps_disabled"]             # ['invoice_reconcile', 'billing', ...]
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from woocheol import settings

PROFILES_FILE = "profiles"
LOCAL_FILE = "features.local"
DEFAULT_PROFILE = "full"
RESERVED_FEATURE_KEYS = ("", "all", "none")

#: 기능 목록 — 대시보드 탭과 파이프라인 단계를 한 곳에서 묶습니다.
FEATURES: tuple[dict[str, Any], ...] = (
    {
        "key": "field_ops",
        "label": "현장·원싸이클",
        "tabs": ["cases", "cycle"],
        "steps": ["kakaobot_sync", "one_cycle"],
        "description": "현장·사례·7단계 판정, 카톡봇 할 일 동기화",
    },
    {
        "key": "photos",
        "label": "사진·내역서",
        "tabs": ["photos"],
        "steps": [],
        "description": "사진 EXIF·GPS 정리, 공사내역서 가져오기",
    },
    {
        "key": "github",
        "label": "GitHub·워처",
        "tabs": ["watch"],
        "steps": [],
        "description": "PR·CI 감시, 폴더 감시",
    },
    {
        "key": "automation",
        "label": "24시간 릴레이",
        "tabs": ["relay"],
        "steps": [],
        "description": "클로드·코덱스 3AI 릴레이",
    },
    {
        "key": "accounting",
        "label": "정산·수금",
        "tabs": ["report"],
        "steps": ["invoice_reconcile", "billing"],
        "description": "내역서-수금 대사, 협력사 정산서, 미수금",
    },
    {
        "key": "reports",
        "label": "일일 리포트",
        "tabs": [],
        "steps": ["daily_digest"],
        "description": "하루 한 장 운영 리포트",
    },
    {
        "key": "warranty",
        "label": "AS·보증",
        "tabs": ["warranty"],
        "steps": ["warranty_scan"],
        "description": "공정별 보증기간, 무상점검, 후기 후보",
    },
    {
        "key": "marketing",
        "label": "게시·마케팅",
        "tabs": ["publish"],
        "steps": [],
        "description": "채널별 게시 큐와 승인 기반 발행 패키지",
    },
    {
        "key": "alerts",
        "label": "알림 허브",
        "tabs": [],
        "steps": ["alerts_collect"],
        "description": "미수금·CI·릴레이·보증·승인 대기 알림",
    },
    {
        "key": "business",
        "label": "경영·검색",
        "tabs": ["business"],
        "steps": [],
        "description": "공정 단가·빠른 견적·마진, 현장 체크리스트, 고객 안내문, 통합 검색, 월간 리포트",
    },
    {
        "key": "logs",
        "label": "파이프라인 로그",
        "tabs": ["logs"],
        "steps": [],
        "description": "실행 기록과 단계별 로그 보기",
    },
)

#: 탭 id → 보여 주는 이름 (숨김 안내에 씁니다)
TAB_LABELS: dict[str, str] = {
    "home": "운영 홈",
    "cases": "현장·사례",
    "photos": "사진·내역서",
    "logs": "파이프라인 로그",
    "watch": "GitHub·워처",
    "relay": "24시간 릴레이",
    "cycle": "원싸이클",
    "approval": "승인 큐",
    "publish": "게시·개발",
    "report": "정산·리포트",
    "warranty": "AS·보증",
    "business": "경영·검색",
    "settings": "설정·백업",
}

#: 기본 프리셋 — config/profiles.json 이 없거나 항목이 빠져도 이 값으로 돕니다.
DEFAULT_PROFILES: dict[str, dict[str, bool]] = {
    "minimal": {
        "field_ops": True,
        "photos": False,
        "github": False,
        "automation": False,
        "accounting": False,
        "reports": False,
        "warranty": False,
        "marketing": False,
        "alerts": False,
        "business": False,
        "logs": True,
    },
    "field_ops": {
        "field_ops": True,
        "photos": True,
        "github": False,
        "automation": True,
        "accounting": False,
        "reports": False,
        "warranty": True,
        "marketing": False,
        "alerts": True,
        "business": True,
        "logs": True,
    },
    "marketing": {
        "field_ops": True,
        "photos": True,
        "github": False,
        "automation": True,
        "accounting": False,
        "reports": True,
        "warranty": False,
        "marketing": True,
        "alerts": True,
        "business": True,
        "logs": True,
    },
    "full": {feature["key"]: True for feature in FEATURES},
}

FEATURE_KEYS: tuple[str, ...] = tuple(feature["key"] for feature in FEATURES)
FEATURE_BY_KEY: dict[str, dict[str, Any]] = {feature["key"]: dict(feature) for feature in FEATURES}


class ProfileError(ValueError):
    """프로필·기능 이름이 잘못됐을 때."""


# ---------------------------------------------------------------- 읽기


def feature_catalog() -> list[dict[str, Any]]:
    """기능 목록 사본 (대시보드·문서가 같은 목록을 씁니다)."""
    return [
        {
            "key": item["key"],
            "label": item["label"],
            "tabs": list(item["tabs"]),
            "steps": list(item["steps"]),
            "description": item["description"],
        }
        for item in FEATURES
    ]


def _merge_presets(raw: Any, warnings: list[str]) -> tuple[str, dict[str, dict[str, bool]]]:
    default_profile = DEFAULT_PROFILE
    presets: dict[str, dict[str, bool]] = {
        name: dict(values) for name, values in DEFAULT_PROFILES.items()
    }
    if not isinstance(raw, Mapping):
        if raw not in (None, {}):
            warnings.append("profiles.json 의 최상위가 객체가 아닙니다")
        return default_profile, presets
    chosen = str(raw.get("default_profile") or default_profile).strip()
    if chosen in presets:
        default_profile = chosen
    elif chosen:
        warnings.append(f"profiles.json 의 default_profile 을 알 수 없습니다: {chosen}")
    profiles = raw.get("profiles")
    if isinstance(profiles, Mapping):
        for name, values in profiles.items():
            if not isinstance(values, Mapping):
                warnings.append(f"profiles.json 의 {name} 프리셋이 객체가 아닙니다")
                continue
            preset = dict(DEFAULT_PROFILES.get(str(name)) or {key: True for key in FEATURE_KEYS})
            for key, value in values.items():
                if str(key) not in FEATURE_BY_KEY:
                    warnings.append(f"profiles.json 의 알 수 없는 기능: {key}")
                    continue
                preset[str(key)] = bool(value)
            presets[str(name)] = preset
    else:
        warnings.append("profiles.json 에 profiles 객체가 없습니다")
    for name, preset in presets.items():
        for key in FEATURE_KEYS:
            preset.setdefault(key, False)
    return default_profile, presets


def load_presets(root: str | os.PathLike[str] | None = None) -> tuple[dict[str, Any], list[str]]:
    """``config/profiles.json`` — 프리셋과 기본 프로필."""
    raw, warnings = settings.load_json(PROFILES_FILE, None, root)
    default_profile, presets = _merge_presets(raw or {}, warnings)
    return {
        "default_profile": default_profile,
        "profiles": presets,
        "names": list(presets),
    }, warnings


def load_local(root: str | os.PathLike[str] | None = None) -> tuple[dict[str, Any], list[str]]:
    """``config/features.local.json`` — 이 PC 의 프로필·개별 토글."""
    path = settings.config_dir(root) / f"{LOCAL_FILE}.json"
    if not path.is_file():
        return {}, []
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return {}, [f"features.local.json 을 읽지 못했습니다: {exc}"]
    if not isinstance(raw, Mapping):
        return {}, ["features.local.json 의 최상위가 객체가 아닙니다"]
    return dict(raw), []


def resolve(
    root: str | os.PathLike[str] | None = None,
    *,
    profile: str | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """지금 이 PC 에서 켜진 기능·탭·꺼진 파이프라인 단계.

    ``profile``·``overrides`` 를 주면 파일보다 우선합니다 (대시보드 미리보기용).
    """
    presets, warnings = load_presets(root)
    local, local_warnings = load_local(root)
    warnings.extend(local_warnings)

    chosen = str(profile or local.get("profile") or presets["default_profile"]).strip()
    if chosen not in presets["profiles"]:
        warnings.append(f"알 수 없는 프로필입니다: {chosen} — {presets['default_profile']} 로 대신합니다")
        chosen = presets["default_profile"]
    effective = dict(presets["profiles"][chosen])

    extra: dict[str, bool] = {}
    raw_overrides = local.get("features")
    if isinstance(raw_overrides, Mapping):
        for key, value in raw_overrides.items():
            if str(key) not in FEATURE_BY_KEY:
                warnings.append(f"features.local.json 의 알 수 없는 기능: {key}")
                continue
            extra[str(key)] = bool(value)
    if isinstance(overrides, Mapping):
        for key, value in overrides.items():
            if str(key) not in FEATURE_BY_KEY:
                warnings.append(f"전달된 알 수 없는 기능: {key}")
                continue
            extra[str(key)] = bool(value)
    effective.update(extra)

    features = [
        {
            "key": item["key"],
            "label": item["label"],
            "tabs": list(item["tabs"]),
            "steps": list(item["steps"]),
            "description": item["description"],
            "enabled": bool(effective.get(item["key"], False)),
            "source": "override" if item["key"] in extra else "preset",
        }
        for item in FEATURES
    ]
    enabled = [item["key"] for item in features if item["enabled"]]
    disabled = [item["key"] for item in features if not item["enabled"]]

    tabs: dict[str, bool] = {}
    for tab in TAB_LABELS:
        owners = [item for item in features if tab in item["tabs"]]
        tabs[tab] = True if not owners else any(item["enabled"] for item in owners)

    steps_disabled = sorted(
        {step for item in features if not item["enabled"] for step in item["steps"]}
    )
    optional_steps = sorted({step for item in FEATURES for step in item["steps"]})
    return {
        "profile": chosen,
        "default_profile": presets["default_profile"],
        "available_profiles": presets["names"],
        "profile_label": PROFILE_LABELS.get(chosen, chosen),
        "presets": {name: dict(values) for name, values in presets["profiles"].items()},
        "features": features,
        "enabled": enabled,
        "disabled": disabled,
        "tabs": tabs,
        "tab_labels": dict(TAB_LABELS),
        "hidden_tabs": [tab for tab, visible in tabs.items() if not visible],
        "steps_disabled": steps_disabled,
        "optional_steps": optional_steps,
        "overrides": extra,
        "warnings": warnings,
        "source": "override" if extra else ("local" if local else "default"),
    }


PROFILE_LABELS: dict[str, str] = {
    "minimal": "최소 (현장 기록만)",
    "field_ops": "현장 운영 (사진·AS 포함)",
    "marketing": "마케팅 (게시·리포트 포함)",
    "full": "전체 기능",
}


def step_disabled(step_id: str, info: Mapping[str, Any] | None = None) -> bool:
    """그 파이프라인 단계가 꺼진 기능에 속하는지."""
    data = info or resolve()
    return str(step_id) in set(data.get("steps_disabled") or [])


def steps_to_skip(
    step_ids: Iterable[str], info: Mapping[str, Any] | None = None
) -> list[str]:
    """주어진 단계 중 꺼진 것만 골라 돌려줍니다 (파이프라인 실행기가 씁니다)."""
    data = info or resolve()
    disabled = set(data.get("steps_disabled") or [])
    return [str(step) for step in step_ids if str(step) in disabled]


# ---------------------------------------------------------------- 쓰기


def _write_local(payload: Mapping[str, Any], root: str | os.PathLike[str] | None = None) -> Path:
    folder = settings.config_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{LOCAL_FILE}.json"
    clean = {
        "profile": str(payload.get("profile") or DEFAULT_PROFILE),
        "features": {
            str(key): bool(value)
            for key, value in (payload.get("features") or {}).items()
            if str(key) in FEATURE_BY_KEY
        },
        "_note": "이 PC 전용 모듈 설정입니다(공개 저장소에 올리지 않음). 기능 키는 profiles.json 과 같습니다.",
    }
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)
    return path


def _check_profile(name: str, presets: Mapping[str, Any]) -> str:
    value = str(name or "").strip()
    if value not in presets["profiles"]:
        raise ProfileError(
            f"알 수 없는 프로필: {name!r} (가능: {', '.join(presets['names'])})"
        )
    return value


def _check_feature(key: str) -> str:
    value = str(key or "").strip()
    if value not in FEATURE_BY_KEY:
        raise ProfileError(
            f"알 수 없는 기능: {key!r} (가능: {', '.join(FEATURE_KEYS)})"
        )
    return value


def set_profile(
    name: str,
    root: str | os.PathLike[str] | None = None,
    *,
    keep_overrides: bool = False,
) -> dict[str, Any]:
    """프로필을 바꿔 ``config/features.local.json`` 에 저장합니다."""
    presets, _ = load_presets(root)
    chosen = _check_profile(name, presets)
    local, _ = load_local(root)
    features = dict(local.get("features") or {}) if keep_overrides else {}
    path = _write_local({"profile": chosen, "features": features}, root)
    return {"ok": True, "profile": chosen, "path": str(path), **resolve(root)}


def set_feature(
    key: str,
    enabled: bool,
    root: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """개별 기능을 켜거나 꺼서 저장합니다 (지금 프로필은 그대로)."""
    feature = _check_feature(key)
    local, _ = load_local(root)
    current = resolve(root)
    features = dict(local.get("features") or {})
    features[feature] = bool(enabled)
    path = _write_local({"profile": current["profile"], "features": features}, root)
    return {"ok": True, "features": features, "path": str(path), **resolve(root)}


def apply(
    root: str | os.PathLike[str] | None = None,
    *,
    profile: str | None = None,
    features: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """대시보드 한 번 요청으로 프로필·개별 토글을 함께 저장합니다."""
    presets, _ = load_presets(root)
    local, _ = load_local(root)
    chosen = _check_profile(profile, presets) if profile else str(
        local.get("profile") or presets["default_profile"]
    )
    merged: dict[str, bool] = {}
    if profile is None:
        merged.update({str(k): bool(v) for k, v in (local.get("features") or {}).items()})
    for key, value in (features or {}).items():
        merged[_check_feature(str(key))] = bool(value)
    path = _write_local({"profile": chosen, "features": merged}, root)
    return {"ok": True, "path": str(path), **resolve(root)}


def reset(root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """개별 토글을 지우고 기본 프로필로 돌립니다."""
    presets, _ = load_presets(root)
    path = _write_local({"profile": presets["default_profile"], "features": {}}, root)
    return {"ok": True, "path": str(path), **resolve(root)}


def summary(root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """대시보드 [모듈 설정] 카드용 요약."""
    info = resolve(root)
    return {
        "ok": True,
        **info,
        "catalog": feature_catalog(),
    }


def describe_steps(
    step_ids: Sequence[str], info: Mapping[str, Any] | None = None
) -> list[dict[str, Any]]:
    """단계별 켜짐/꺼짐 — 파이프라인 dry-run 표시용."""
    data = info or resolve()
    disabled = set(data.get("steps_disabled") or [])
    return [
        {"step": str(step), "enabled": str(step) not in disabled}
        for step in step_ids
    ]
