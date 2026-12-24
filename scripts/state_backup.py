#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Jin 런타임 상태 롤링 백업 · 복구 (계획 12차).

data/ 아래 핵심 상태 JSON 을 data/backups/YYYYMMDD-HHMM/ 로 원자적으로 복사하고
최근 7일만 남깁니다. 깨진 JSON 은 백업하지 않고 skipped 로 기록하며,
--restore 는 형식을 검사한 뒤 모든 파일을 검증하고 나서만 원래 위치로 되돌립니다.

    python3 scripts/state_backup.py                      # 지금 한 번 백업
    python3 scripts/state_backup.py --json               # 결과를 JSON 으로
    python3 scripts/state_backup.py --restore latest     # 최신 백업으로 복구
    python3 scripts/state_backup.py --restore 20261218-2200 --dry-run
    python3 scripts/state_backup.py --keep-days 7

원칙
  · data/backups/ 는 .gitignore 에 있고 server.py 정적 가드도 막습니다
    (백업에는 토큰 · 폴더 경로가 들어 있는 파일의 사본이 있습니다).
  · 복구는 모든 파일을 먼저 검증한 뒤 os.replace 로 하나씩 원자적으로 바꿉니다.
  · manifest.json 은 백업 정보라서 data/ 로 되돌리지 않습니다.
"""

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BACKUPS_DIR = DATA / "backups"
BACKUP_NAME_RE = re.compile(r"^\d{8}-\d{4}$")
DEFAULT_KEEP_DAYS = 7

# 백업 대상 상태 JSON 13종 (data/ 바로 아래)
STATE_FILES = (
    "rooms.json",
    "routine-state.local.json",
    "runtime-state.json",
    "command-queue.json",
    "watchdog.json",
    "watchdog-state.json",
    "briefing.json",
    "briefing-state.json",
    "rooms-kakao-notify.json",
    "pickle-drive.json",
    "droidpod.json",
    "droidpod-inbox.json",
    "telegram.json",
)


def _now_kst():
    return datetime.now(KST)


def _as_aware(dt):
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt


def _parse_backup_dt(name):
    if not BACKUP_NAME_RE.match(str(name or "")):
        return None
    try:
        return datetime.strptime(str(name), "%Y%m%d-%H%M").replace(tzinfo=KST)
    except ValueError:
        return None


def _read_valid_json_bytes(path):
    """파일을 한 번 읽어 JSON 으로 검증하고 그 바이트를 돌려줍니다."""
    data = Path(path).read_bytes()
    json.loads(data.decode("utf-8"))
    return data


def list_backups(backups_dir=None):
    """유효한 YYYYMMDD-HHMM 백업 폴더를 최신순으로 반환."""
    bdir = Path(backups_dir) if backups_dir is not None else BACKUPS_DIR
    if not bdir.is_dir():
        return []
    found = []
    for p in bdir.iterdir():
        if p.is_dir():
            dt = _parse_backup_dt(p.name)
            if dt is not None:
                found.append((dt, p))
    found.sort(key=lambda x: x[0], reverse=True)
    return [p for _, p in found]


def backup_due(data_dir, now=None):
    """폴더 이름은 분 단위라 가능하면 manifest의 초 단위 시각을 사용합니다."""
    ts = _as_aware(now) if now is not None else _now_kst()
    for path in list_backups(Path(data_dir) / "backups"):
        created = _parse_backup_dt(path.name)
        try:
            doc = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
            exact = _as_aware(datetime.fromisoformat(doc["createdAt"]))
            if exact.replace(second=0, microsecond=0) == created:
                created = exact
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            pass
        if created <= ts:
            return ts - created >= timedelta(days=1)
    return True


def prune_backups(backups_dir=None, keep_days=DEFAULT_KEEP_DAYS, now=None):
    """keep_days 를 넘긴 YYYYMMDD-HHMM 백업 폴더만 정리 (비정규 폴더는 건드리지 않음)."""
    bdir = Path(backups_dir) if backups_dir is not None else BACKUPS_DIR
    base_now = _as_aware(now) if now is not None else _now_kst()
    days = max(1, int(keep_days or DEFAULT_KEEP_DAYS))
    cutoff = base_now - timedelta(days=days)
    removed = []
    for p in list_backups(bdir):
        dt = _parse_backup_dt(p.name)
        if dt is not None and dt < cutoff:
            shutil.rmtree(p, ignore_errors=True)
            if not p.exists():
                removed.append(p.name)
    return removed


def run_backup(data_dir=None, keep_days=DEFAULT_KEEP_DAYS, now=None):
    """핵심 상태 JSON 을 data/backups/YYYYMMDD-HHMM/ 에 백업하고 오래된 백업을 정리."""
    data_dir = Path(data_dir) if data_dir is not None else DATA
    backups_dir = data_dir / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    ts = _as_aware(now) if now is not None else _now_kst()
    name = ts.strftime("%Y%m%d-%H%M")
    target = backups_dir / name
    tmp_dir = backups_dir / (".tmp-" + name)
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    backed, skipped = [], []
    try:
        for fname in STATE_FILES:
            src = data_dir / fname
            if not src.is_file():
                continue
            try:
                data = _read_valid_json_bytes(src)
            except OSError:
                skipped.append({"file": fname, "reason": "read_error"})
                continue
            except ValueError:
                skipped.append({"file": fname, "reason": "invalid_json"})
                continue
            (tmp_dir / fname).write_bytes(data)
            backed.append(fname)

        manifest = {
            "schema": "jin-backup/1",
            "createdAt": ts.isoformat(timespec="seconds"),
            "files": backed,
            "skipped": skipped,
        }
        (tmp_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        os.replace(tmp_dir, target)
    except OSError:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    removed = prune_backups(backups_dir, keep_days=keep_days, now=ts)
    return {"ok": True, "name": name, "files": backed, "skipped": skipped, "removed": removed}


ROUTINE_STATE = "routine-state.local.json"


def _routine_state(data):
    state = json.loads(data)
    if not isinstance(state, dict) or state.get("schema") != "jin-routine-state/1":
        raise ValueError("반복 예약 상태 형식 오류")
    for group in ("runs", "manual"):
        dates = state.setdefault(group, {})
        if not isinstance(dates, dict) or any(
                not isinstance(records, dict) or any(not isinstance(r, dict) for r in records.values())
                for records in dates.values()):
            raise ValueError("반복 예약 기록 형식 오류")
    return state


def _guard_claude_restore(dst, data):
    # 백업 시점 이후의 실행은 되돌릴 수 없습니다. 일반 재시작과 달리 대기는 자동 재개하지 않습니다.
    restored = _routine_state(data)
    try:
        current = _routine_state(dst.read_bytes())
    except (FileNotFoundError, ValueError):
        current = {}
    for group in ("runs", "manual"):
        for day, records in current.get(group, {}).items():
            for key, record in records.items():
                if record.get("team") != "claude" or not record.get("runId"):
                    continue
                if not record.get("startedAt") and record.get("status") not in ("running", "done"):
                    continue
                target = restored[group].setdefault(day, {})
                old = target.get(key)
                if old is None or (old.get("status") == "pending" and old.get("id") == record.get("id")
                                   and old.get("runId") == record["runId"]):
                    target[key] = record
        for records in restored[group].values():
            for record in records.values():
                if record.get("team") == "claude" and record.get("status") == "pending":
                    record.update(status="skipped", statusLabel="건너뜀", reason="복원 후 보류")
    return json.dumps(restored).encode("utf-8")


def _legacy_routine_guard(data_dir, rooms_data):
    # 구버전 방에는 예약 id가 없어 같은 날의 자동 재전달 여부를 확정할 수 없습니다.
    doc = json.loads(rooms_data)
    rooms = doc.get("rooms") if isinstance(doc, dict) else None
    if not isinstance(rooms, list):
        return None
    days = set()
    for room in rooms:
        if not isinstance(room, dict) or room.get("origin") != "반복 예약":
            continue
        try:
            created = _as_aware(datetime.fromisoformat(room["createdAt"])).astimezone(KST)
        except (KeyError, TypeError, ValueError):
            created = _now_kst()
        days.add(created.date().isoformat())
        days.add((created - timedelta(hours=2)).date().isoformat())
    if not days:
        return None
    dst = data_dir / ROUTINE_STATE
    state = (_routine_state(dst.read_bytes()) if dst.exists()
             else {"schema": "jin-routine-state/1", "runs": {}, "manual": {}})
    previous = state.get("restoredRoomDays", [])
    if not isinstance(previous, list) or not all(isinstance(day, str) for day in previous):
        raise ValueError("반복 예약 보류 날짜 형식 오류")
    state["restoredRoomDays"] = sorted(days.union(previous))
    return state


def restore_backup(target_name=None, data_dir=None, dry_run=False):
    """지정 백업(또는 최신 백업)을 검증 후 data/ 로 원자적 복구."""
    data_dir = Path(data_dir) if data_dir is not None else DATA
    backups_dir = data_dir / "backups"
    name = "" if target_name is None else str(target_name)
    if not name or name == "latest":
        candidates = list_backups(backups_dir)
        if not candidates:
            return {"ok": False, "error": "no_backups", "message": "복구할 백업이 없습니다"}
        src_dir = candidates[0]
    else:
        if _parse_backup_dt(name) is None:
            return {"ok": False, "error": "bad_name",
                    "message": "백업 이름 형식이 아닙니다 (YYYYMMDD-HHMM)"}
        src_dir = backups_dir / name
        if not src_dir.is_dir():
            return {"ok": False, "error": "not_found", "message": "해당 백업을 찾지 못했습니다"}

    to_restore = {}
    for fname in STATE_FILES:
        src = src_dir / fname
        if not src.is_file():
            continue
        try:
            to_restore[fname] = _read_valid_json_bytes(src)
        except (OSError, ValueError):
            return {"ok": False, "error": "corrupted_backup", "file": fname,
                    "message": "백업 파일이 손상되어 복구를 중단합니다: " + fname}

    if not to_restore:
        return {"ok": False, "error": "empty_backup", "message": "복구할 상태 파일이 없습니다"}
    result = {"ok": True, "from": src_dir.name}
    prepared = []
    try:
        dst = data_dir / ROUTINE_STATE
        if ROUTINE_STATE in to_restore:
            to_restore[ROUTINE_STATE] = _guard_claude_restore(dst, to_restore[ROUTINE_STATE])
        elif "rooms.json" in to_restore:
            guard = _legacy_routine_guard(data_dir, to_restore["rooms.json"])
            if guard:
                result["restoredRoomDays"] = guard["restoredRoomDays"]
                to_restore[ROUTINE_STATE] = json.dumps(guard).encode("utf-8")
        if ROUTINE_STATE in to_restore:
            result["routineStateAction"] = "update" if dst.exists() else "create"
        result["files"] = list(to_restore)
        if dry_run:
            return dict(result, dryRun=True)

        # 미리 보기와 같은 복구 계획을 모두 준비한 뒤에만 원본을 교체합니다.
        for name, data in to_restore.items():
            dst = data_dir / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".tmp")
            tmp.write_bytes(data)
            prepared.append((tmp, dst))
    except (OSError, ValueError):
        for tmp, _ in prepared:
            try:
                tmp.unlink()
            except OSError:
                pass
        return {"ok": False, "error": "write_failed", "message": "복구 파일을 준비하지 못했습니다"}
    originals = []
    for _, dst in prepared:
        if not dst.exists():
            originals.append((dst, False, None))
            continue
        try:
            originals.append((dst, True, dst.read_bytes()))
        except OSError:
            # 지금 내용을 못 읽으면 되돌릴 길이 없으므로 하나도 바꾸지 않습니다.
            for tmp, _ in prepared:
                try:
                    tmp.unlink()
                except OSError:
                    pass
            return {"ok": False, "error": "read_failed", "file": dst.name,
                    "message": "지금 파일을 읽지 못해 복구를 시작하지 않았습니다: " + dst.name}
    replaced, stuck = [], []
    try:
        for tmp, dst in prepared:
            os.replace(tmp, dst)
            replaced.append(dst)
    except OSError:
        for dst, existed, orig_bytes in reversed(originals):
            if dst not in replaced:
                continue
            try:
                if not existed:
                    if dst.exists():
                        dst.unlink()
                else:
                    dst.write_bytes(orig_bytes)
            except OSError:
                stuck.append(dst.name)
        for tmp, _ in prepared:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
        failed = next((dst.name for _, dst in prepared if dst not in replaced), "")
        message = "복구 파일을 교체하지 못했습니다" + (f": {failed}" if failed else "")
        if stuck:
            message += " · 되돌리지 못한 파일: " + ", ".join(stuck)
        return {"ok": False, "error": "replace_failed", "file": failed, "notRolledBack": stuck, "message": message}
    return result


def _print_human(result):
    if result.get("ok"):
        if result.get("dryRun"):
            print("복구 예정(미리 보기): %s · 파일 %d개 (%s)" % (
                result.get("from", ""), len(result.get("files") or []),
                ", ".join(result.get("files") or [])))
        elif "from" in result:
            print("상태 복구 완료: %s · 파일 %d개 (%s)" % (
                result.get("from", ""), len(result.get("files") or []),
                ", ".join(result.get("files") or [])))
        else:
            print("상태 백업 완료: %s · 파일 %d개 · 건너뜀 %d개 · 정리 %d개" % (
                result.get("name", ""), len(result.get("files") or []),
                len(result.get("skipped") or []), len(result.get("removed") or [])))
            for item in result.get("skipped") or []:
                print("  건너뜀: %s (%s)" % (item.get("file", ""), item.get("reason", "")))
        if result.get("routineStateAction"):
            action = "생성" if result["routineStateAction"] == "create" else "갱신"
            print("  %s %s" % (ROUTINE_STATE, action))
        if result.get("restoredRoomDays"):
            print("  반복 방 자동 전달 보류 날짜: " + ", ".join(result["restoredRoomDays"]))
    else:
        print("실패: %s" % (result.get("message") or result.get("error") or "알 수 없는 오류"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Jin 런타임 상태 롤링 백업 · 복구")
    ap.add_argument("--restore", nargs="?", const="latest", default=None,
                    metavar="YYYYMMDD-HHMM", help="지정 백업(또는 latest)으로 복구")
    ap.add_argument("--dry-run", action="store_true", help="복구할 파일만 확인하고 쓰지 않음")
    ap.add_argument("--keep-days", type=int, default=DEFAULT_KEEP_DAYS,
                    help="백업 보존 일수 (기본 7)")
    ap.add_argument("--json", action="store_true", help="결과를 JSON 으로 출력")
    args = ap.parse_args(argv)

    if args.restore is not None:
        result = restore_backup(args.restore, data_dir=DATA, dry_run=args.dry_run)
    else:
        result = run_backup(data_dir=DATA, keep_days=args.keep_days)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        _print_human(result)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
