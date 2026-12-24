"""홍보 원장 주간 점검 도우미(scripts/promo_ledger.py) 시험."""
import contextlib
import io
import json
import os
from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import promo_ledger as pl

HEADER = ("# 홍보 게시 기록\n\n"
          "| 날짜 | 현장·공정 | 채널 | 링크 | 비고 |\n|---|---|---|---|---|\n")


class ChannelAndStatusTests(unittest.TestCase):
    def test_channel_aliases(self):
        cases = {
            "네이버 블로그": "블로그", "블로그": "블로그",
            "네이버클립": "네이버클립", "네이버 클립": "네이버클립",
            "네이버지도": "네이버지도", "스마트플레이스": "네이버지도", "네이버": "네이버지도",
            "카카오지도": "카카오맵", "카카오맵": "카카오맵",
            "쓰레드": "스레드", "Threads": "스레드",
            "인스타그램": "인스타", "인스타": "인스타",
            "GPT 비즈니스 허브": "GPT", "지피티": "GPT",
            "메타 비즈니스 허브": "메타", "페이스북": "메타",
            "유튜브 쇼츠": "유튜브",
            "만물 홈페이지": "만물웹", "홈피": "만물웹", "웹": "만물웹",
        }
        for raw, want in cases.items():
            self.assertEqual(pl.canonical_channel(raw), want, raw)
        self.assertEqual(pl.canonical_channel("알 수 없음"), "")
        self.assertEqual(pl.canonical_channel(""), "")

    def test_row_status(self):
        self.assertEqual(pl.row_status("https://example.com/a", ""), "posted")
        self.assertEqual(pl.row_status("", "카톡 '올렸어' 기록"), "posted")
        self.assertEqual(pl.row_status("", "카톡봇 자동 기록(블로그 검색으로 확인)"), "posted")
        self.assertEqual(pl.row_status("https://example.com/a", "예약"), "pending")
        self.assertEqual(pl.row_status("", "실패"), "pending")
        self.assertEqual(pl.row_status("", "미게시"), "pending")
        self.assertEqual(pl.row_status("", ""), "check")
        self.assertEqual(pl.row_status("올림", ""), "check")

    def test_dates_and_weeks(self):
        self.assertEqual(pl.parse_date("2026-12-21"), date(2026, 12, 21))
        self.assertEqual(pl.parse_date("2026.12.21"), date(2026, 12, 21))
        self.assertEqual(pl.parse_date("2026/12/21"), date(2026, 12, 21))
        self.assertIsNone(pl.parse_date("2026-13-40"))
        self.assertIsNone(pl.parse_date(""))
        self.assertEqual(pl.parse_iso_week("2026-W52"), (date(2026, 12, 21), date(2026, 12, 27)))
        self.assertEqual(pl.parse_iso_week("2026W01"), (date(2025, 12, 29), date(2026, 1, 4)))
        self.assertIsNone(pl.parse_iso_week("2026-W60"))
        self.assertIsNone(pl.parse_iso_week("52주"))
        self.assertEqual(pl.week_bounds(date(2026, 12, 21)), (date(2026, 12, 21), date(2026, 12, 27)))
        self.assertEqual(pl.week_bounds(date(2026, 12, 27)), (date(2026, 12, 21), date(2026, 12, 27)))


class ReportTests(unittest.TestCase):
    def sample(self):
        rows = [
            "| 2026-12-15 | 하이츠린 욕실 방수(12/15) | 만물웹 | https://example.com/a | |",             # 6
            "| 2026-12-15 | 하이츠린 욕실 방수(12/15) | 네이버 블로그 | https://blog.naver.com/x/1 | |",  # 7
            "| 2026-12-16 | 하이츠린 욕실 방수(12/15) | 당근 | | 카톡 '올렸어' 기록 |",                  # 8
            "| 2026-12-17 | 하이츠린 욕실 방수(12/15) | 카카오맵 | | |",                                # 9
            "| 2026-12-18 | 파동 주택 배관(12/18) | 인스타 | https://instagram.com/p/1 | 예약 |",        # 10
            "| 2026-12-19 | 파동 주택 배관(12/18) | 쓰레드 | https://threads.net/p/1 | |",               # 11
            "| 2026-12-20 | 파동 주택 배관(12/18) | 네이버클립 | https://clip.naver.com/1 | |",          # 12
            "| 2026-12-08 | 지난주 현장 | 블로그 | https://blog.naver.com/y/1 | |",                      # 13
            "| 2026-12-16 | 파동 주택 배관(12/18) | 당근 | | |",                                        # 14
            "| 2026-12-16 | 파동 주택 배관 (12/18) | 당근 | https://danggeun.com/1 | |",                 # 15
            "| 2026-12-17 | 칸이모자람 | 블로그 |",                                                    # 16
            "| 2026-13-40 | 날짜틀림 | 블로그 | | |",                                                   # 17
            "| | 빈날짜 | 블로그 | | |",                                                               # 18
        ]
        return HEADER + "\n".join(rows) + "\n"

    def test_weekly_summary(self):
        report = pl.build_report(self.sample(), date(2026, 12, 14), date(2026, 12, 20))
        self.assertTrue(report["ok"])
        self.assertEqual(report["week"], "2026-W51")
        self.assertEqual((report["total"], report["posted"], report["pending"], report["check"], report["outside"]),
                         (9, 6, 1, 2, 1))
        self.assertEqual(report["channels"]["당근"], dict(posted=2, pending=0, check=1))
        self.assertEqual(report["channels"]["인스타"], dict(posted=0, pending=1, check=0))
        self.assertEqual(report["channels"]["카카오맵"], dict(posted=0, pending=0, check=1))
        self.assertEqual(report["channels"]["블로그"], dict(posted=1, pending=0, check=0))
        self.assertNotIn("유튜브", report["channels"])

    def test_sites_group_missing_channels(self):
        report = pl.build_report(self.sample(), date(2026, 12, 14), date(2026, 12, 20))
        self.assertEqual([s["title"] for s in report["sites"]],
                         ["파동 주택 배관(12/18)", "하이츠린 욕실 방수(12/15)"])
        first, second = report["sites"]
        self.assertEqual(first["date"], "2026-12-20")
        self.assertEqual(first["posted"], ["네이버클립", "당근", "스레드"])
        self.assertEqual(first["pending"], ["인스타"])
        self.assertEqual(first["check"], ["당근"])
        self.assertEqual(first["lines"], [9, 10, 11, 13, 14])
        self.assertEqual(second["posted"], ["당근", "만물웹", "블로그"])
        self.assertEqual(second["check"], ["카카오맵"])
        self.assertEqual(second["pending"], [])

    def test_issue_detection(self):
        report = pl.build_report(self.sample(), date(2026, 12, 14), date(2026, 12, 20))
        found = {(i["line"], i["kind"]) for i in report["issues"]}
        self.assertIn((8, "링크"), found)
        self.assertIn((13, "링크"), found)
        self.assertIn((14, "중복"), found)
        self.assertIn((15, "칸 수"), found)
        self.assertIn((16, "날짜"), found)
        self.assertIn((17, "날짜"), found)
        self.assertEqual(len(report["issues"]), 6)
        self.assertEqual(report["issuesTotal"], 6)

    def test_other_week_filters_dated_issues(self):
        # 2026-12-21 ~ 12-27 (W52)에는 12-16 중복·링크 문제는 빠지고 날짜 없는 깨진 줄만 남는다.
        text = HEADER + "\n".join([
            "| 2026-12-16 | 파동 주택 배관(12/18) | 당근 | | |",
            "| 2026-12-16 | 파동 주택 배관(12/18) | 당근 | | |",
            "| 2026-12-17 | 이상한 채널 | 뭐임 | https://example.com/z | |",
            "| 2026-12-22 | 새 현장 욕실(12/22) | 만물웹 | https://example.com/new | |",
            "| 날짜 없음 | 깨진 줄 | 블로그 | | |",
        ]) + "\n"
        report = pl.build_report(text, date(2026, 12, 21), date(2026, 12, 27))
        self.assertEqual(report["week"], "2026-W52")
        self.assertEqual((report["total"], report["posted"]), (1, 1))
        self.assertEqual([(i["line"], i["kind"]) for i in report["issues"]], [(9, "날짜")])
        self.assertEqual(report["issuesTotal"], 5)

    def test_missing_header_raises(self):
        with self.assertRaises(ValueError):
            pl.build_report("| 2026-12-15 | 현장 | 블로그 | https://a | |\n", date(2026, 12, 14), date(2026, 12, 20))
        with self.assertRaises(ValueError):
            pl.build_report(HEADER, date(2026, 12, 20), date(2026, 12, 14))

    def test_bom_crlf(self):
        text = "\ufeff" + self.sample().replace("\n", "\r\n")
        report = pl.build_report(text, date(2026, 12, 14), date(2026, 12, 20))
        self.assertEqual(report["total"], 9)
        self.assertEqual(report["sites"][0]["title"], "파동 주택 배관(12/18)")

    def test_text_output(self):
        report = pl.build_report(self.sample(), date(2026, 12, 14), date(2026, 12, 20))
        text = pl.format_text(report)
        self.assertIn("홍보 원장 주간 점검 — 2026-12-14 ~ 2026-12-20 · 2026-W51", text)
        self.assertIn("표 줄 9개: 게시 6 · 예정/보류 1 · 확인 필요 2", text)
        self.assertIn("현장 2곳", text)
        self.assertIn("하이츠린 욕실 방수(12/15) — 게시: 당근, 만물웹, 블로그 · 확인: 카카오맵", text)
        self.assertIn("확인할 줄 6개", text)
        self.assertIn("읽기만 했습니다", text)

    def test_empty_week(self):
        report = pl.build_report(HEADER, date(2026, 12, 21), date(2026, 12, 27))
        self.assertEqual((report["total"], report["sites"], report["issues"]), (0, [], []))
        self.assertIn("기록된 줄이 없습니다", pl.format_text(report))


class CliTests(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = pl.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_cli_json_and_strict(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "홍보_게시기록.md"
            path.write_text(HEADER + "\n".join([
                "| 2026-12-22 | 새 현장 욕실(12/22) | 만물웹 | https://example.com/new | |",
                "| 2026-12-23 | 새 현장 욕실(12/22) | 블로그 | | |",
            ]) + "\n", encoding="utf-8-sig")
            code, out, err = self.run_cli(["--file", str(path), "--today", "2026-12-21", "--json"])
            self.assertEqual(code, 0, err)
            report = json.loads(out)
            self.assertEqual((report["week"], report["start"], report["end"]), ("2026-W52", "2026-12-21", "2026-12-27"))
            self.assertEqual((report["total"], report["posted"], report["check"]), (2, 1, 1))
            self.assertEqual([i["kind"] for i in report["issues"]], ["링크"])
            code, out, _ = self.run_cli(["--file", str(path), "--week", "2026-W52", "--strict"])
            self.assertEqual(code, 1)
            self.assertIn("확인할 줄 1개", out)

    def test_cli_strict_clean_and_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.md"
            path.write_text(HEADER + "| 2026-12-22 | 현장 | 블로그 | https://example.com/a | |\n", encoding="utf-8")
            code, out, _ = self.run_cli(["--file", str(path), "--from", "2026-12-22", "--to", "2026-12-24", "--strict"])
            self.assertEqual(code, 0)
            self.assertIn("게시 1 · 예정/보류 0 · 확인 필요 0", out)
            code, out, _ = self.run_cli(["--file", str(path), "--from", "2026-12-24", "--json"])
            self.assertEqual(code, 0)
            self.assertEqual((json.loads(out)["start"], json.loads(out)["end"]), ("2026-12-24", "2026-12-30"))

    def test_default_journal_follows_the_manmul_folder_setting(self):
        # 회사 폴더로 옮긴 PC 에서도 현황판과 같은 원장을 읽습니다.
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, JIN_PROMO_JOURNAL="", JIN_MANMUL_DIR=tmp):
                self.assertEqual(pl.resolve_journal(), Path(tmp) / "사례 작성" / "홍보_게시기록.md")
            with patch.dict(os.environ, JIN_PROMO_JOURNAL=str(Path(tmp) / "a.md"), JIN_MANMUL_DIR=tmp):
                self.assertEqual(pl.resolve_journal(), Path(tmp) / "a.md")

    def test_cli_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "없음.md"
            self.assertEqual(self.run_cli(["--file", str(missing)])[0], 2)
            bad = Path(tmp) / "bad.md"
            bad.write_text("표 머리말 없음\n", encoding="utf-8")
            code, _, err = self.run_cli(["--file", str(bad)])
            self.assertEqual(code, 2)
            self.assertIn("머리말", err)
            good = Path(tmp) / "good.md"
            good.write_text(HEADER, encoding="utf-8")
            self.assertEqual(self.run_cli(["--file", str(good), "--week", "2026-W60"])[0], 2)
            self.assertEqual(self.run_cli(["--file", str(good), "--today", "2026-99-99"])[0], 2)
            self.assertEqual(self.run_cli(["--file", str(good), "--from", "2026-12-25", "--to", "2026-12-20"])[0], 2)


if __name__ == "__main__":
    unittest.main()
