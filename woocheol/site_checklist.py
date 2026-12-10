"""공정별 현장 체크리스트 — 필수 작업과 사진 컷(전/중/후), 누락 경고.

공정마다 "이건 꼭 하고, 이 사진은 꼭 남긴다"를 정해 두고, 현장별로 체크합니다.
사진 장수를 받으면 **단계별 컷이 모자란 곳**을 경고합니다.

- 기본 체크리스트: 방수·배관·미장·도배·장판·타일·단열·수전 (없는 공정은 공통 항목)
- 저장: ``data/checklists.json`` (현장|공정 키)
- API: `GET /api/checklists?site=…&trade=…` · `POST /api/checklists`

    from woocheol import site_checklist
    board = site_checklist.get("예시현장A", "욕실 방수")
    site_checklist.update("예시현장A", "욕실 방수", kind="shot", item_id="after_all",
                          done=True, photos={"before": 2, "during": 3, "after": 1})

개인정보: 현장 이름·공정·체크 상태만 저장합니다.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from woocheol import db

STAGES = ("before", "during", "after")
STAGE_LABELS = {"before": "전", "during": "중", "after": "후"}

COMMON_TASKS = [
    {"id": "scope", "label": "작업 범위·일정 고객과 확인"},
    {"id": "protect", "label": "바닥·가구 보양"},
    {"id": "cleanup", "label": "작업 후 청소·폐기물 정리"},
    {"id": "handover", "label": "고객에게 사용법·보증 안내"},
]

DEFAULT_CHECKLISTS: dict[str, dict[str, Any]] = {
    "방수": {
        "tasks": [
            {"id": "dry", "label": "바닥 청소·건조 확인"},
            {"id": "crack", "label": "균열·모서리 보수"},
            {"id": "primer", "label": "프라이머 도포"},
            {"id": "coat1", "label": "우레탄 1차 도포"},
            {"id": "coat2", "label": "우레탄 2차 도포"},
            {"id": "flood", "label": "담수시험 24시간"},
            {"id": "drain", "label": "배수 상태 확인"},
        ],
        "shots": [
            {"id": "before_all", "label": "작업 전 전체", "stage": "before"},
            {"id": "before_drain", "label": "작업 전 배수구", "stage": "before"},
            {"id": "during_primer", "label": "프라이머 도포", "stage": "during"},
            {"id": "during_coat", "label": "우레탄 도포", "stage": "during"},
            {"id": "after_all", "label": "작업 후 전체", "stage": "after"},
            {"id": "after_flood", "label": "담수시험", "stage": "after"},
        ],
    },
    "배관": {
        "tasks": [
            {"id": "pressure_before", "label": "작업 전 수압 확인"},
            {"id": "material", "label": "자재 규격 확인"},
            {"id": "replace", "label": "배관 교체·용접"},
            {"id": "pressure_after", "label": "작업 후 수압 테스트"},
            {"id": "finish", "label": "마감·누수 확인"},
        ],
        "shots": [
            {"id": "before_all", "label": "작업 전 배관", "stage": "before"},
            {"id": "before_valve", "label": "밸브·계량기", "stage": "before"},
            {"id": "during_weld", "label": "교체 작업", "stage": "during"},
            {"id": "after_all", "label": "마감 후", "stage": "after"},
        ],
    },
    "미장": {
        "tasks": [
            {"id": "base", "label": "바탕 정리·균열 보수"},
            {"id": "bead", "label": "모서리 비드 설치"},
            {"id": "coat1", "label": "1차 미장"},
            {"id": "coat2", "label": "2차 미장·마감"},
        ],
        "shots": [
            {"id": "before_all", "label": "작업 전 벽", "stage": "before"},
            {"id": "during_all", "label": "미장 작업", "stage": "during"},
            {"id": "after_all", "label": "마감 후", "stage": "after"},
        ],
    },
    "도배": {
        "tasks": [
            {"id": "strip", "label": "기존 벽지 제거"},
            {"id": "primer", "label": "벽지 제거 후 바탕 처리"},
            {"id": "paper", "label": "도배·이음 확인"},
        ],
        "shots": [
            {"id": "before_all", "label": "작업 전", "stage": "before"},
            {"id": "during_all", "label": "도배 중", "stage": "during"},
            {"id": "after_all", "label": "작업 후", "stage": "after"},
        ],
    },
    "장판": {
        "tasks": [
            {"id": "level", "label": "바닥 수평·이물 제거"},
            {"id": "underlay", "label": "단열재·완충재"},
            {"id": "lay", "label": "장판 시공·몰딩"},
        ],
        "shots": [
            {"id": "before_all", "label": "작업 전 바닥", "stage": "before"},
            {"id": "during_all", "label": "시공 중", "stage": "during"},
            {"id": "after_all", "label": "시공 후", "stage": "after"},
        ],
    },
    "타일": {
        "tasks": [
            {"id": "base", "label": "바탕면 정리·방수 확인"},
            {"id": "layout", "label": "줄눈 배치 확인"},
            {"id": "set", "label": "타일 부착·줄눈"},
            {"id": "grout", "label": "줄눈 마감·청소"},
        ],
        "shots": [
            {"id": "before_all", "label": "작업 전", "stage": "before"},
            {"id": "during_all", "label": "타일 작업", "stage": "during"},
            {"id": "after_all", "label": "마감 후", "stage": "after"},
        ],
    },
    "단열": {
        "tasks": [
            {"id": "measure", "label": "단열재 두께·면적 확인"},
            {"id": "install", "label": "단열재 시공·틈막이"},
            {"id": "finish", "label": "마감재 복원"},
        ],
        "shots": [
            {"id": "before_all", "label": "작업 전", "stage": "before"},
            {"id": "during_all", "label": "단열재 시공", "stage": "during"},
            {"id": "after_all", "label": "마감 후", "stage": "after"},
        ],
    },
    "수전": {
        "tasks": [
            {"id": "valve", "label": "물 잠금·잔수 확인"},
            {"id": "remove", "label": "기존 수전 해체"},
            {"id": "install", "label": "새 수전 설치·테스트"},
        ],
        "shots": [
            {"id": "before_all", "label": "교체 전", "stage": "before"},
            {"id": "during_all", "label": "설치 중", "stage": "during"},
            {"id": "after_all", "label": "설치 후", "stage": "after"},
        ],
    },
}

ALIASES = {
    "욕실방수": "방수",
    "옥상방수": "방수",
    "우레탄": "방수",
    "누수": "방수",
    "급수": "배관",
    "급배수": "배관",
    "배관교체": "배관",
    "수도": "배관",
    "벽지": "도배",
    "바닥": "장판",
    "수전교체": "수전",
}

DEFAULT_FILE = "data/checklists.json"


class ChecklistError(ValueError):
    """공정이나 항목 이름이 잘못됐을 때."""


def _now() -> str:
    return db.now_iso()


def normalize_trade(text: Any) -> str:
    value = re.sub(r"\s+", "", str(text or ""))
    if not value:
        return ""
    for alias, canonical in ALIASES.items():
        if alias in value:
            return canonical
    return value


def definitions(trade: Any) -> dict[str, Any]:
    """공정 하나의 기본 체크리스트 (없으면 공통)."""
    key = normalize_trade(trade)
    base = next((value for name, value in DEFAULT_CHECKLISTS.items() if name and name in key), None)
    if base is None:
        return {
            "trade": key or "공통",
            "known": False,
            "tasks": [dict(item) for item in COMMON_TASKS],
            "shots": [
                {"id": "before_all", "label": "작업 전", "stage": "before"},
                {"id": "during_all", "label": "작업 중", "stage": "during"},
                {"id": "after_all", "label": "작업 후", "stage": "after"},
            ],
        }
    name = next(name for name, value in DEFAULT_CHECKLISTS.items() if value is base)
    return {
        "trade": name,
        "known": True,
        "tasks": [dict(item) for item in base["tasks"]],
        "shots": [dict(item) for item in base["shots"]],
    }


def path_for(root: str | os.PathLike[str] | None = None) -> Path:
    base = Path(root) if root else Path.cwd()
    return base / DEFAULT_FILE


def load(root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    target = path_for(root)
    if not target.is_file():
        return {"items": {}, "updated_at": None}
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"items": {}, "updated_at": None}
    items = data.get("items") if isinstance(data, Mapping) else {}
    return {"items": dict(items) if isinstance(items, Mapping) else {}, "updated_at": data.get("updated_at")}


def save(data: Mapping[str, Any], root: str | os.PathLike[str] | None = None) -> Path:
    target = path_for(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"updated_at": _now(), "items": dict(data.get("items") or {})}
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, target)
    return target


def _key(site: str, trade: str) -> str:
    return f"{str(site or '').strip()}|{normalize_trade(trade)}"


def get(
    site: str,
    trade: str,
    *,
    root: str | os.PathLike[str] | None = None,
    state: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """현장·공정 체크리스트 (저장된 체크 상태를 합쳐서)."""
    definition = definitions(trade)
    data = dict(state) if state is not None else load(root)
    saved = (data.get("items") or {}).get(_key(site, trade)) or {}
    saved_tasks = saved.get("tasks") if isinstance(saved.get("tasks"), Mapping) else {}
    saved_shots = saved.get("shots") if isinstance(saved.get("shots"), Mapping) else {}
    tasks = [
        {**item, "done": bool((saved_tasks.get(item["id"]) or {}).get("done")),
         "at": (saved_tasks.get(item["id"]) or {}).get("at")}
        for item in definition["tasks"]
    ]
    shots = [
        {**item, "stage_label": STAGE_LABELS.get(item["stage"], item["stage"]),
         "done": bool((saved_shots.get(item["id"]) or {}).get("done")),
         "at": (saved_shots.get(item["id"]) or {}).get("at")}
        for item in definition["shots"]
    ]
    counts = saved.get("photos") if isinstance(saved.get("photos"), Mapping) else {}
    board = {
        "ok": True,
        "site": site,
        "trade": definition["trade"],
        "known": definition["known"],
        "tasks": tasks,
        "shots": shots,
        "photos": {stage: int(counts.get(stage) or 0) for stage in STAGES},
        "progress": {
            "tasks_done": sum(1 for item in tasks if item["done"]),
            "tasks_total": len(tasks),
            "shots_done": sum(1 for item in shots if item["done"]),
            "shots_total": len(shots),
        },
        "updated_at": saved.get("updated_at"),
    }
    board["warnings"] = warnings(board)
    return board


def update(
    site: str,
    trade: str,
    *,
    kind: str,
    item_id: str,
    done: bool = True,
    photos: Mapping[str, Any] | None = None,
    root: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """체크 하나를 켜거나 끕니다. ``photos`` 를 주면 사진 장수도 함께 저장합니다."""
    if kind not in ("task", "shot"):
        raise ChecklistError("kind 는 'task' 또는 'shot' 이어야 합니다")
    definition = definitions(trade)
    valid = {item["id"] for item in definition["tasks"]} if kind == "task" else {
        item["id"] for item in definition["shots"]
    }
    if str(item_id) not in valid:
        raise ChecklistError(f"알 수 없는 항목입니다: {item_id!r}")
    data = load(root)
    key = _key(site, trade)
    saved = dict((data.get("items") or {}).get(key) or {})
    bucket = dict(saved.get(kind + "s") or {})
    bucket[str(item_id)] = {"done": bool(done), "at": _now() if done else None}
    saved[kind + "s"] = bucket
    if photos is not None:
        saved["photos"] = {
            stage: max(0, int(photos.get(stage) or 0)) for stage in STAGES
        }
    saved["site"] = site
    saved["trade"] = definition["trade"]
    saved["updated_at"] = _now()
    data["items"][key] = saved
    save(data, root)
    return get(site, trade, root=root, state=data)


def set_photos(
    site: str,
    trade: str,
    photos: Mapping[str, Any],
    *,
    root: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """사진 장수만 저장합니다 (체크 항목은 그대로)."""
    data = load(root)
    key = _key(site, trade)
    saved = dict((data.get("items") or {}).get(key) or {})
    saved["photos"] = {stage: max(0, int(photos.get(stage) or 0)) for stage in STAGES}
    saved["site"] = site
    saved["trade"] = definitions(trade)["trade"]
    saved["updated_at"] = _now()
    data["items"][key] = saved
    save(data, root)
    return get(site, trade, root=root, state=data)


def warnings(board: Mapping[str, Any]) -> list[dict[str, Any]]:
    """누락된 필수 작업·사진 컷 경고."""
    issues: list[dict[str, Any]] = []
    for item in board.get("tasks") or []:
        if not item.get("done"):
            issues.append({"code": "task_missing", "severity": "warn", "item": item["id"],
                           "message": f"필수 작업 미완료: {item['label']}"})
    photos = board.get("photos") or {}
    shots = board.get("shots") or []
    for stage in STAGES:
        required = [item for item in shots if item.get("stage") == stage]
        if not required:
            continue
        count = int(photos.get(stage) or 0)
        if count < len(required):
            issues.append(
                {
                    "code": "photo_missing",
                    "severity": "warn",
                    "stage": stage,
                    "message": f"{STAGE_LABELS[stage]} 사진 {len(required)}컷 중 {count}컷만 있습니다",
                }
            )
    for item in shots:
        if not item.get("done"):
            issues.append({"code": "shot_unchecked", "severity": "info", "item": item["id"],
                           "message": f"사진 컷 확인 전: {item['label']}"})
    return issues


def summary(root: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """저장된 체크리스트 전체 — 대시보드 목록."""
    data = load(root)
    items = []
    for key, saved in (data.get("items") or {}).items():
        if not isinstance(saved, Mapping):
            continue
        site, _, trade = str(key).partition("|")
        board = get(site, trade, root=root, state=data)
        items.append(
            {
                "site": site,
                "trade": board["trade"],
                "progress": board["progress"],
                "photos": board["photos"],
                "warnings": len([issue for issue in board["warnings"] if issue["severity"] == "warn"]),
                "updated_at": board.get("updated_at"),
            }
        )
    items.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    return {"ok": True, "items": items, "count": len(items), "definitions": list(DEFAULT_CHECKLISTS), "file": str(path_for(root))}
