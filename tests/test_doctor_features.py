#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PC 진단(scripts/doctor.py)에 더한 세 항목 — 피클 드라이브 · 자동 감시 · 아침·저녁 브리핑 (계획 4차).

1) 꺼짐 · 켜짐 · 아직 기록 없음 · 오류를 각각 다른 상태(ok · warn)로 알려 줍니다.
2) 서버가 켜져 있으면 /api/health 가 들려준 상태를 그대로 씁니다 — 마지막 확인 · 마지막 점검 · 발송.
3) 서버가 꺼져 있으면 설정 · 상태 파일만 읽고, 드라이브 폴더(G:\\)는 만들지 않습니다.
4) 진단 줄에 드라이브 폴더 경로 · 이 PC 경로가 새지 않습니다.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import doctor  # noqa: E402

KST = timezone(timedelta(hours=9))
NOW = datetime(2026, 12, 18, 12, 30, tzinfo=KST)


def iso(minutes_ago=0):
    """진단이 보는 '몇 분 전' 시각 — 시간대가 붙은 ISO 글자."""
    return (NOW - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")


def clock_of(stamp):
    return stamp[11:16] if isinstance(stamp, str) else ""


class DoctorCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="jin-doctor-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.data = self.base / "data"
        self.data.mkdir()
        patcher = patch.object(doctor, "DATA", self.data)      # 진단이 보는 data 폴더만 바꿔 끼웁니다
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(doctor, "_minutes_since", self._minutes_since)   # '몇 분 전'을 고정
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def _minutes_since(stamp, now=None):
        try:
            dt = datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return int(max(0, (NOW - dt).total_seconds()) // 60)

    def save(self, name, doc):
        (self.data / name).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


class PickleDriveCheckTest(DoctorCase):
    def test_drive_missing_during_startup_is_warning(self):
        for seconds in (0, 599):
            row = doctor.check_pickle_drive({"uptimeSec": seconds, "pickleDrive": {
                "enabled": True, "ready": False, "folderError": "폴더 안 보임"}})
            self.assertEqual(row["status"], "warn")

    def test_no_settings_means_off(self):
        row = doctor.check_pickle_drive(None)
        self.assertEqual((row["id"], row["label"]), ("drive", "피클 드라이브"))
        self.assertEqual(row["status"], "warn")
        self.assertIn("꺼짐", row["detail"])
        self.assertTrue(row["hint"])

    def test_off_says_how_to_turn_it_on(self):
        self.save("pickle-drive.json", {"enabled": False, "folder": "G:\\내 드라이브\\Jin_피클"})
        row = doctor.check_pickle_drive(None)
        self.assertEqual(row["status"], "warn")
        self.assertIn("꺼짐", row["detail"])
        self.assertIn("켜", row["hint"])

    def test_on_without_server_checks_the_folder_read_only(self):
        folder = self.base / "내 드라이브" / "Jin_피클"
        folder.mkdir(parents=True)
        self.save("pickle-drive.json", {"enabled": True, "folder": str(folder), "pollSec": 30})
        row = doctor.check_pickle_drive(None)
        self.assertEqual(row["status"], "ok", row)
        self.assertIn("30초", row["detail"])
        self.assertEqual([p.name for p in folder.iterdir()], [])     # 요청 · 답 · _처리함 을 만들지 않습니다
        self.assertNotIn(str(folder), row["detail"])

    def test_on_with_missing_folder_is_warned_without_path(self):
        self.save("pickle-drive.json", {"enabled": True, "folder": str(self.base / "없는폴더")})
        row = doctor.check_pickle_drive(None)
        self.assertEqual(row["status"], "warn")
        self.assertIn("찾지 못함", row["detail"])
        self.assertNotIn(str(self.base), row["detail"] + row["hint"])

    def test_health_carries_last_check_and_error(self):
        at = iso(1)
        row = doctor.check_pickle_drive({"pickleDrive": {
            "enabled": True, "ready": True, "pollSec": 30, "lastAt": at, "lastError": "",
            "folder": "G:\\내 드라이브\\Jin_피클"}})
        self.assertEqual(row["status"], "ok", row)
        self.assertIn("마지막 확인 " + clock_of(at), row["detail"])
        self.assertNotIn("G:\\", row["detail"] + row["hint"])        # 폴더 경로는 싣지 않습니다

        row = doctor.check_pickle_drive({"pickleDrive": {
            "enabled": True, "ready": True, "lastAt": at,
            "lastError": "드라이브 폴더를 쓰지 못했습니다 (Permission denied)"}})
        self.assertEqual(row["status"], "warn")
        self.assertIn("마지막 확인 실패", row["detail"])
        self.assertIn("Permission denied", row["hint"])

        row = doctor.check_pickle_drive({"pickleDrive": {
            "enabled": True, "ready": False, "folderError": "G:\\내 드라이브\\Jin_피클 폴더를 찾지 못했습니다"}})
        self.assertEqual(row["status"], "warn")
        self.assertIn("쓸 수 없음", row["detail"])
        self.assertNotIn("G:\\", row["detail"] + row["hint"])        # 오류 글의 경로도 가립니다

    def test_health_off_wins_over_saved_settings(self):
        self.save("pickle-drive.json", {"enabled": True, "folder": "G:\\내 드라이브\\Jin_피클"})
        row = doctor.check_pickle_drive({"pickleDrive": {"enabled": False}})
        self.assertEqual(row["status"], "warn")
        self.assertIn("꺼짐", row["detail"])


class WatchdogCheckTest(DoctorCase):
    def test_no_record_yet(self):
        row = doctor.check_watchdog(None)
        self.assertEqual((row["id"], row["label"]), ("watchdog", "자동 감시"))
        self.assertEqual(row["status"], "warn")
        self.assertIn("점검 기록 없음", row["detail"])

    def test_off(self):
        self.save("watchdog.json", {"enabled": False})
        row = doctor.check_watchdog(None)
        self.assertEqual(row["status"], "warn")
        self.assertIn("꺼짐", row["detail"])

    def test_clean_state_file(self):
        self.save("watchdog-state.json", {"lastTickAt": iso(2), "issues": []})
        row = doctor.check_watchdog(None)
        self.assertEqual(row["status"], "ok", row)
        self.assertIn("이상 없음", row["detail"])
        self.assertIn(clock_of(iso(2)), row["detail"])

    def test_issues_are_counted(self):
        self.save("watchdog-state.json", {"lastTickAt": iso(1),
                                          "issues": [{"key": "room:r1", "kind": "room"},
                                                     {"key": "conn:pickle-drive", "kind": "connection"}]})
        row = doctor.check_watchdog(None)
        self.assertEqual(row["status"], "warn")
        self.assertIn("멈춘 작업방 1곳 · 연결 오류 1곳", row["detail"])
        self.assertIn("자동 감시에서 확인", row["hint"])

    def test_review_waits_warn_with_action_from_file_or_health(self):
        issues = [{"key": "room:r%d" % n, "kind": "room", "stepStatus": "review"} for n in (1, 2)]
        state = {"lastTickAt": iso(1), "issues": issues}
        self.save("watchdog-state.json", state)
        live = {"enabled": True, "count": 2, **state}
        for health in (None,
                       {"watchdog": {**live, "summary": "멈춘 작업방 2곳"}},
                       {"watchdog": {**live, "reviewCount": 2, "summary": "승인 대기 2곳"}}):
            with self.subTest(health=health):
                row = doctor.check_watchdog(health)
                self.assertEqual(row["status"], "warn")
                self.assertEqual(row["detail"], "켜짐 · 승인 대기 2곳 · 마지막 점검 12:29")
                self.assertIn("작업방에서 승인해 주세요", row["hint"])
                self.assertNotIn("멈춘", row["hint"])

    def test_mixed_waits_keep_both_counts_and_connection(self):
        self.save("watchdog-state.json", {"lastTickAt": iso(1), "issues": [
            {"key": "room:r1", "kind": "room", "stepStatus": "review"},
            {"key": "room:r2", "kind": "room", "stepStatus": "waiting"},
            {"key": "room:r3", "kind": "room", "stepStatus": "review"},
            {"key": "conn:pickle-drive", "kind": "connection"}]})
        row = doctor.check_watchdog(None)
        self.assertEqual(row["status"], "warn")
        self.assertIn("멈춘 작업방 1곳 · 승인 대기 2곳 · 연결 오류 1곳", row["detail"])
        self.assertIn("작업방에서 승인", row["hint"])
        self.assertIn("자동 감시", row["hint"])

    def test_stale_tick_is_warned(self):
        self.save("watchdog-state.json", {"lastTickAt": iso(60), "issues": []})
        row = doctor.check_watchdog(None)
        self.assertEqual(row["status"], "warn")
        self.assertIn("60분 전", row["detail"])

    def test_health_gives_summary(self):
        row = doctor.check_watchdog({"watchdog": {
            "enabled": True, "count": 1, "summary": "멈춘 작업방 1곳", "lastTickAt": iso(1)}})
        self.assertEqual(row["status"], "warn")
        self.assertIn("멈춘 작업방 1곳", row["detail"])
        self.assertIn("자동 감시에서 확인", row["hint"])
        row = doctor.check_watchdog({"watchdog": {"enabled": False}})
        self.assertIn("꺼짐", row["detail"])


class BackupCheckTest(DoctorCase):
    def make_backup(self, name, files=None):
        d = self.data / "backups" / name
        d.mkdir(parents=True, exist_ok=True)
        for fname, text in (files or {}).items():
            (d / fname).write_text(text, encoding="utf-8")
        return d

    def test_no_folder_is_warned(self):
        row = doctor.check_backup()
        self.assertEqual((row["id"], row["label"]), ("backup", "상태 백업"))
        self.assertEqual(row["status"], "warn")
        self.assertIn("백업 폴더 없음", row["detail"])
        self.assertTrue(row["hint"])

    def test_empty_or_manifest_only_backup_is_warned(self):
        self.make_backup("20261218-1230")
        row = doctor.check_backup()
        self.assertEqual(row["status"], "warn")
        self.assertIn("최근 백업 비어 있음", row["detail"])
        self.make_backup("20261218-1230", {"manifest.json": "{}"})
        row = doctor.check_backup()
        self.assertEqual(row["status"], "warn")
        self.assertIn("비어 있음", row["detail"])

    def test_recent_backup_with_three_kept_is_ok(self):
        self.make_backup("20261218-1030", {"rooms.json": "{}"})      # NOW 12:30 → 2시간 전
        self.make_backup("20261217-1030", {"rooms.json": "{}"})
        self.make_backup("20261216-1030", {"rooms.json": "{}"})
        row = doctor.check_backup()
        self.assertEqual(row["status"], "ok", row)
        self.assertIn("2시간 전", row["detail"])
        self.assertIn("보존 3건", row["detail"])
        self.assertIn("20261218-1030", row["detail"])
        self.assertEqual(row["hint"], "")

    def test_stale_backup_25_hours_is_warned(self):
        self.make_backup("20261217-1130", {"rooms.json": "{}"})      # NOW 12:30 → 25시간 전
        row = doctor.check_backup()
        self.assertEqual(row["status"], "warn")
        self.assertIn("25시간 전", row["detail"])
        self.assertIn("보존 1건", row["detail"])
        self.assertTrue(row["hint"])

    def test_minutes_and_nonstandard_folder_ignored(self):
        self.make_backup("20261218-1220", {"rooms.json": "{}"})      # 10분 전
        self.make_backup("manual-note", {"rooms.json": "{}"})        # 비정규 이름은 세지 않음
        self.make_backup("not-a-date", {"rooms.json": "{}"})
        row = doctor.check_backup()
        self.assertEqual(row["status"], "ok", row)
        self.assertIn("10분 전", row["detail"])
        self.assertIn("보존 1건", row["detail"])


class GithubLoginCheckTest(DoctorCase):
    def test_pc_without_git_credential_manager_keeps_plain_gh_login(self):
        # 윈도우에서만 갈리는 길이지만, 다른 곳에서도 같은 결과여야 합니다.
        import jin_local_github
        with patch.object(jin_local_github, "GCM", str(self.base / "없는 프로그램.exe")), \
                patch.object(jin_local_github, "github_env", side_effect=AssertionError("부르면 안 됩니다")), \
                patch.object(doctor.shutil, "which", return_value="gh"), \
                patch.object(doctor, "_run", return_value=(0, "gh version 2.0", "")) as run:
            self.assertFalse(jin_local_github.available())
            row = doctor.check_gh()
        self.assertEqual((row["status"], row["detail"]), ("ok", "gh version 2.0 · 로그인 확인됨"))
        self.assertEqual(run.call_args.args[0][1:3], ["auth", "status"])


class BriefingCheckTest(DoctorCase):
    HEALTH = {"briefing": {"enabled": True, "sendKakao": True,
                           "times": {"morning": "06:17", "evening": "18:00"},
                           "sentToday": {"morning": iso(380), "evening": ""},
                           "lastTickAt": iso(1), "lastSentAt": iso(380)}}

    def setUp(self):
        super().setUp()
        root = patch.object(doctor, "ROOT", self.base)
        root.start()
        self.addCleanup(root.stop)
        env = patch.dict(os.environ, LOCALAPPDATA=str(self.base), JIN_BRIEFING_OFF="", JIN_COMPANY_CONFIG="")
        env.start()
        self.addCleanup(env.stop)

    def test_server_off_reason_overrides_local_settings(self):
        for code, detail in (("company", "회사 설정(루틴 제거)"), ("server", "서버 설정")):
            for enabled in (True, False):
                with self.subTest(code=code, enabled=enabled):
                    row = doctor.check_briefing({"briefingDisabledBy": code, "briefing": {"enabled": enabled}})
                    self.assertEqual((row["status"], row["detail"], row["hint"]), ("ok", "꺼짐 · " + detail, ""))

    @patch.dict(os.environ, JIN_BRIEFING_OFF="1", JIN_COMPANY_CONFIG="company.json")
    def test_server_without_override_keeps_warnings(self):
        for reason in ("", "unknown"):
            for enabled in (True, False):
                with self.subTest(reason=reason, enabled=enabled):
                    row = doctor.check_briefing({"briefingDisabledBy": reason, "briefing": {"enabled": enabled}})
                    self.assertEqual(row["status"], "warn")

    def test_standalone_recognizes_only_the_installed_copy(self):
        config = self.base / "Jin" / "company.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"jin": str(self.base)}), encoding="utf-8-sig")
        # 서버가 없어도 기본 설정(enabled=True)보다 설치 시 적용할 중지 설정이 우선입니다.
        row = doctor.check_briefing(None)
        self.assertEqual((row["status"], row["detail"]), ("ok", "꺼짐 · 회사 설정(루틴 제거)"))
        self.assertEqual(os.environ["JIN_BRIEFING_OFF"], "")
        self.assertEqual(os.environ["JIN_COMPANY_CONFIG"], "")
        self.save("briefing.json", {"enabled": False})
        self.assertEqual(doctor.check_briefing({"briefing": {"enabled": False}}), row)
        with patch.object(doctor, "ROOT", self.base / "dev"):
            self.assertEqual(doctor.check_briefing(None)["status"], "warn")
        config.write_text("{", encoding="utf-8")
        self.assertEqual(doctor.check_briefing(None)["status"], "warn")

    def test_installed_copy_opened_through_another_name_is_the_same(self):
        # 윈도우 임시 폴더의 짧은 이름(RUNNER~1)처럼 이름만 다른 같은 폴더 — 리눅스에서는 링크로 확인합니다.
        real, link = self.base / "real", self.base / "link"
        real.mkdir()
        try:
            link.symlink_to(real, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("링크를 만들 수 없는 PC")
        config = self.base / "Jin" / "company.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"jin": str(real)}), encoding="utf-8")
        for root in (real, link):
            with self.subTest(root=root.name):
                self.assertEqual(doctor.company_config.installed_file(root), config)
        self.assertIsNone(doctor.company_config.installed_file(self.base / "dev"))
        for value in ("", "  ", None, 1):                # 빈 값이 지금 폴더로 풀리면 안 됩니다
            with self.subTest(jin=value):
                config.write_text(json.dumps({"jin": value}), encoding="utf-8")
                self.assertIsNone(doctor.company_config.installed_file(Path.cwd()))

    def test_health_shows_slots_and_last_send(self):
        row = doctor.check_briefing(self.HEALTH)
        self.assertEqual((row["id"], row["label"]), ("briefing", "아침·저녁 브리핑"))
        self.assertEqual(row["status"], "ok", row)
        self.assertIn("아침 06:17 보냄", row["detail"])
        self.assertIn("저녁 18:00 대기", row["detail"])
        self.assertIn("점검 " + clock_of(iso(1)), row["detail"])

    def test_preview_only_kakao(self):
        health = json.loads(json.dumps(self.HEALTH))
        health["briefing"]["sendKakao"] = False
        row = doctor.check_briefing(health)
        self.assertIn("카톡은 미리보기만", row["detail"])

    def test_queued_today_shows_kakaobot_waiting(self):
        health = json.loads(json.dumps(self.HEALTH))
        health["briefing"]["sentToday"] = {"morning": "", "evening": ""}
        health["briefing"]["queuedToday"] = {"morning": "", "evening": iso(5)}
        row = doctor.check_briefing(health)
        self.assertIn("아침 06:17 대기", row["detail"])
        self.assertIn("저녁 18:00 카톡봇 대기", row["detail"])
        self.assertNotIn("저녁 18:00 보냄", row["detail"])

    def test_step_off_shows_from_off_list_or_stepoff_dict(self):
        for key, value in (("off", ["morning"]), ("stepOff", {"morning": True, "evening": False})):
            health = json.loads(json.dumps(self.HEALTH))
            health["briefing"][key] = value
            row = doctor.check_briefing(health)
            self.assertEqual(row["status"], "ok", row)
            self.assertIn("아침 06:17 단계 꺼짐", row["detail"])
            self.assertIn("저녁 18:00 대기", row["detail"])

    def test_off_comes_before_queued_and_sent(self):
        """단계 꺼짐 → 카톡봇 대기 → 보냄 → 대기 순으로 판정합니다."""
        health = {"briefing": {
            "enabled": True, "sendKakao": True,
            "times": {"morning": "06:17", "evening": "18:00"},
            "sentToday": {"morning": iso(300), "evening": ""},
            "queuedToday": {"morning": iso(5), "evening": iso(4)},
            "off": ["morning"],
            "lastTickAt": iso(1)}}
        row = doctor.check_briefing(health)
        self.assertIn("아침 06:17 단계 꺼짐", row["detail"])
        self.assertIn("저녁 18:00 카톡봇 대기", row["detail"])
        self.assertNotIn("아침 06:17 보냄", row["detail"])

    def test_off(self):
        for config in ("", "company.json"):
            with self.subTest(config=config), patch.dict(os.environ, JIN_BRIEFING_OFF="", JIN_COMPANY_CONFIG=config):
                row = doctor.check_briefing({"briefing": {"enabled": False}})
                self.assertEqual(row["status"], "warn")
                self.assertEqual(row["detail"], "꺼짐")
                self.assertIn("켜면", row["hint"])

    @patch.dict(os.environ, JIN_BRIEFING_OFF="1", JIN_COMPANY_CONFIG="company.json")
    def test_company_off_is_ok_from_health_or_file(self):
        self.save("briefing.json", {"enabled": False})
        for health in ({"briefing": {"enabled": False}}, None):
            with self.subTest(health=health):
                row = doctor.check_briefing(health)
                self.assertEqual(row["status"], "ok")
                self.assertEqual(row["detail"], "꺼짐 · 회사 설정(루틴 제거)")
                self.assertEqual(row["hint"], "")

    @patch.dict(os.environ, JIN_BRIEFING_OFF="1", JIN_COMPANY_CONFIG="")
    def test_explicit_server_off_does_not_claim_company_mode(self):
        row = doctor.check_briefing({"briefing": {"enabled": False}})
        self.assertEqual(row["status"], "ok")
        self.assertIn("서버 설정", row["detail"])
        self.assertNotIn("회사", row["detail"])

    @patch.dict(os.environ, JIN_BRIEFING_OFF="1", JIN_COMPANY_CONFIG="company.json")
    def test_off_setting_does_not_hide_enabled_briefing_problems(self):
        self.save("briefing.json", {"enabled": False})
        for tick in ("", iso(40)):
            with self.subTest(tick=tick):
                row = doctor.check_briefing({"briefing": {"enabled": True, "lastTickAt": tick}})
                self.assertEqual(row["status"], "warn")
                self.assertIn("켜짐", row["detail"])

    def test_no_tick_yet(self):
        row = doctor.check_briefing(None)
        self.assertEqual(row["status"], "warn")
        self.assertIn("점검 기록 없음", row["detail"])

    def test_stale_tick_is_warned(self):
        health = json.loads(json.dumps(self.HEALTH))
        health["briefing"]["lastTickAt"] = iso(40)
        row = doctor.check_briefing(health)
        self.assertEqual(row["status"], "warn")
        self.assertIn("40분 전", row["detail"])

    def test_state_file_when_server_is_off(self):
        self.save("briefing-state.json", {"lastTickAt": iso(3), "lastSentAt": iso(300)})
        row = doctor.check_briefing(None)
        self.assertEqual(row["status"], "ok", row)
        self.assertIn("점검 " + clock_of(iso(3)), row["detail"])
        self.save("briefing.json", {"enabled": False})
        row = doctor.check_briefing(None)
        self.assertIn("꺼짐", row["detail"])


class DoctorOutputTest(unittest.TestCase):
    """실제 스크립트 출력에 세 항목이 들어가고, 응답에 폴더 경로가 새지 않는지."""

    def test_new_rows_are_in_the_json(self):
        env = dict(os.environ)
        env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "doctor.py"), "--json", "--port", "9"],
                              cwd=str(ROOT), env=env, capture_output=True, timeout=180)
        self.assertIn(done.returncode, (0, 2), done.stderr.decode("utf-8", "replace")[-400:])
        doc = json.loads(done.stdout.decode("utf-8"))
        rows = {c["id"]: c for c in doc["checks"]}
        for cid in ("drive", "watchdog", "briefing", "backup", "memory", "disk"):
            self.assertIn(cid, rows, list(rows))
            self.assertIn(rows[cid]["status"], ("ok", "warn", "skip"))
        self.assertNotIn("G:\\내 드라이브", done.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
