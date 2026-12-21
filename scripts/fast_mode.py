"""⚡ 고속 모드 — 24시 자동 루프 반복 간격을 짧게 되풀이하는 설정.

기존 동작과 100% 하위 호환입니다.
  · 설정 파일이 없거나 깨져 있으면 enabled=False · 60초로 봅니다(일반 주기 그대로).
  · 켜져 있을 때만 LoopScheduler · run_cycle 이 sync_interval_min 대신 interval_sec 초로 다음 실행을 잡습니다.
  · 끄면 다음 실행부터 sync_interval_min(기본 30분) 주기로 돌아갑니다.

저장은 UTF-8 임시 파일에 다 쓴 뒤 바꿔치기(os.replace)라 쓰다 멈춰도 원본이 깨지지 않습니다.
HTTP 연결은 server.py 의 GET/POST /api/fast-mode 가 맡습니다.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
SCHEMA = "jin-fast-mode/1"
FILE_NAME = "fast-mode.json"

DEFAULT_INTERVAL_SEC = 60
MIN_INTERVAL_SEC = 30          # 안전 하한 — 이보다 짧으면 서버에 과도한 부하
MAX_INTERVAL_SEC = 3600        # 1시간
PRESETS_SEC = (60, 180, 300)   # 화면 간격 선택: 1분 · 3분 · 5분


def default_state():
    return {"schema": SCHEMA, "enabled": False, "interval_sec": DEFAULT_INTERVAL_SEC, "updatedAt": ""}


def validate_interval(value):
    """간격(초) 검증 — bool · 문자열 · 실수는 거르고 [MIN, MAX] 정수만 통과."""
    if type(value) is not int:
        raise ValueError("interval_sec 는 정수(초)여야 합니다")
    if value < MIN_INTERVAL_SEC:
        raise ValueError("고속 모드 간격은 최소 %d초 이상이어야 합니다" % MIN_INTERVAL_SEC)
    if value > MAX_INTERVAL_SEC:
        raise ValueError("고속 모드 간격은 최대 %d초까지입니다" % MAX_INTERVAL_SEC)
    return value


def normalize(raw):
    """저장본을 안전한 설정으로 — 잘못된 값은 기본값으로 돌립니다(읽기용)."""
    base = default_state()
    if not isinstance(raw, dict):
        return base
    if type(raw.get("enabled")) is bool:
        base["enabled"] = raw["enabled"]
    try:
        base["interval_sec"] = validate_interval(raw.get("interval_sec", DEFAULT_INTERVAL_SEC))
    except ValueError:
        base["interval_sec"] = DEFAULT_INTERVAL_SEC
    if isinstance(raw.get("updatedAt"), str):
        base["updatedAt"] = raw["updatedAt"][:40]
    return base


def read(path):
    """설정 파일 읽기 — 없거나 깨졌으면 기본값(enabled=False)."""
    try:
        with open(path, encoding="utf-8") as f:
            return normalize(json.load(f))
    except (OSError, ValueError, RecursionError):
        return default_state()


def write(path, state):
    """UTF-8 원자적 저장 — 임시 파일에 다 쓴 뒤 바꿔치기.

    저장 중 예외(json 직렬화 · 디스크 오류)가 나면 남은 .tmp 를 지우고 그대로 다시 던집니다.
    원본 파일은 그대로 남고, 임시 파일이 정적 경로로 노출될 일도 없습니다.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(normalize(state), f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def apply_update(current, payload, now=None):
    """POST 본문 검증 → (새 설정, 바뀐 것 목록). 잘못된 입력은 ValueError."""
    if not isinstance(payload, dict):
        raise ValueError("JSON 객체를 보내 주세요")
    if "enabled" not in payload and "interval_sec" not in payload:
        raise ValueError("enabled 또는 interval_sec 를 보내 주세요")
    out = normalize(current)
    changed = []
    if "enabled" in payload:
        if type(payload["enabled"]) is not bool:
            raise ValueError("enabled 는 true 또는 false 여야 합니다")
        if out["enabled"] != payload["enabled"]:
            changed.append("켬" if payload["enabled"] else "껐음")
        out["enabled"] = payload["enabled"]
    if "interval_sec" in payload:
        sec = validate_interval(payload["interval_sec"])
        if out["interval_sec"] != sec:
            changed.append("%s 간격" % interval_label(sec))
        out["interval_sec"] = sec
    now = now or datetime.now(KST)
    out["updatedAt"] = now.isoformat(timespec="seconds")
    return out, changed


def interval_label(sec):
    """사람이 읽는 간격 이름 — 60 → '1분', 180 → '3분', 45 → '45초'."""
    try:
        sec = int(sec)
    except (TypeError, ValueError):
        return "—"
    if sec > 0 and sec % 60 == 0:
        return "%d분" % (sec // 60)
    return "%d초" % sec


def normal_interval_sec(scheduler):
    """고속 모드가 꺼져 있을 때(일반 주기)의 루프 간격(초) — sync_interval_min 분."""
    try:
        minutes = int((scheduler or {}).get("sync_interval_min", 30))
    except (TypeError, ValueError, AttributeError):
        minutes = 30
    minutes = max(5, min(720, minutes))
    return minutes * 60


def effective_interval_sec(scheduler, config):
    """지금 적용되는 루프 다음 실행 간격(초). 고속 모드가 켜져 있을 때만 짧아집니다."""
    if isinstance(config, dict) and config.get("enabled") is True:
        try:
            return validate_interval(config.get("interval_sec"))
        except ValueError:
            pass
    return normal_interval_sec(scheduler)


def next_at(now, scheduler, config):
    """다음 루프 실행 시각 — 지금부터 '지금 적용되는 간격' 뒤."""
    return now + timedelta(seconds=effective_interval_sec(scheduler, config))
