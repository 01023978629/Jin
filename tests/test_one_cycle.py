"""원싸이클 7단계 — 자료원 읽기·이름 맞추기·판정·판 만들기."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, one_cycle  # noqa: E402


def write_json(path: Path, payload) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def write_csv(path: Path, header, rows) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [",".join(header)] + [",".join(str(cell) for cell in row) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


FIELD_DATA = {
    "schedule": [
        {"date": "2026-11-23", "title": "보일러 밸브 수리", "project": "○○아파트",
         "report": {"text": "사진 5장 보고"}},
        {"date": "2026-11-25", "title": "방문 점검", "project": "△△빌라", "report": None},
    ],
    "projects": [
        {"name": "○○아파트", "stage": 3, "doneAt": "2026-11-23", "phases": ["보일러 밸브"],
         "customer": {"addr": "대전 ○○구 ○○동"}},
    ],
    "payLog": [
        {"d": "2026-11-25", "project": "○○아파트", "amt": 300000,
         "stmt": "작업내역서20261123_누수나라.xlsx", "memo": "📑 누수나라"},
    ],
    "quotes": [
        {"title": "견적", "date": "2026-11-20", "project": "△△빌라", "no": "제1",
         "stmt": {"doc": "견적서", "to": "", "file": "견적.xlsx"}},
    ],
    "asLog": [{"project": "△△빌라", "date": "2026-11-30", "memo": "AS 완료"}],
    "notes": [
        {"date": "2026-11-12", "project": "○○로9번길",
         "text": "[누수 접수] 보일러실 · ○○로9번길 · 누수나라"},
        {"date": "2026-11-13", "project": "출처없는현장", "text": "[누수 접수] 화장실"},
    ],
}


class AliasTests(unittest.TestCase):
    def test_resolve_exact_and_partial(self):
        alias_map = one_cycle.AliasMap({"○○로9번길": "○○동 주택", "○○아파트 208동": "○○아파트"})
        self.assertEqual(alias_map.resolve("○○로9번길"), "○○동 주택")
        self.assertEqual(alias_map.resolve("○○로9번길 3층"), "○○동 주택")
        self.assertEqual(alias_map.resolve("○○아파트 208동"), "○○아파트")
        self.assertEqual(alias_map.resolve("다른 현장  "), "다른 현장")
        self.assertEqual(alias_map.resolve(""), "")

    def test_matches_long_title(self):
        alias_map = one_cycle.AliasMap({"○○로9번길": "○○동 주택"})
        self.assertTrue(alias_map.matches("대전 ○○구 ○○동 주택 우수관 교체", "○○동 주택"))
        self.assertTrue(alias_map.matches("대전 ○○구 ○○로9번길 배관", "○○동 주택"))
        self.assertFalse(alias_map.matches("대전 유성구 다른 아파트", "○○동 주택"))

    def test_load_aliases_file_and_list_form(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "aliases.json"
            write_json(path, {"aliases": {"별칭가": "정식가"}})
            aliases, warnings = one_cycle.load_aliases(path)
            self.assertEqual(aliases, {"별칭가": "정식가"})
            self.assertEqual(warnings, [])
            write_json(path, {"aliases": [{"alias": "별칭나", "name": "정식나"}]})
            aliases, _ = one_cycle.load_aliases(path)
            self.assertEqual(aliases, {"별칭나": "정식나"})

    def test_load_aliases_bad_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "aliases.json"
            path.write_text("{깨진", encoding="utf-8")
            with self.assertRaises(ValueError):
                one_cycle.load_aliases(path)

    def test_builtin_example_file_parses(self):
        aliases, warnings = one_cycle.load_aliases(ROOT / "config" / "site_aliases.json")
        self.assertTrue(aliases)
        self.assertEqual(warnings, [])


class DateAndCsvTests(unittest.TestCase):
    def test_date_parsing_variants(self):
        for text, expected in (
            ("2026-11-23", "2026-11-23"),
            ("2026.11.23", "2026-11-23"),
            ("2026년 11월 23일", "2026-11-23"),
            ("2026/1/5", "2026-01-05"),
            ("20261123", "2026-11-23"),
            ("", None),
            ("없음", None),
        ):
            self.assertEqual(one_cycle._date_of(text), expected, text)

    def test_csv_column_resolution(self):
        columns = {"날짜": "날짜", "현장명": "현장명", "금액": "금액", "비고": "비고"}
        self.assertEqual(one_cycle.pick(columns, "date"), "날짜")
        self.assertEqual(one_cycle.pick(columns, "site"), "현장명")
        self.assertEqual(one_cycle.pick(columns, "amount"), "금액")
        self.assertEqual(one_cycle.pick(columns, "memo"), "비고")
        self.assertEqual(one_cycle.pick(columns, "partner"), "")

    def test_read_csv_handles_bom_and_cp949(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.csv"
            path.write_text("날짜,현장명\n2026-11-23,○○아파트\n", encoding="utf-8-sig")
            rows = one_cycle.read_csv_rows(path)
            self.assertEqual(rows[0]["현장명"], "○○아파트")
            self.assertEqual(one_cycle.read_csv_rows(Path(folder) / "없음.csv"), [])


class SourceLoaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-oc2-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_field_app_loader(self):
        path = write_json(self.base / "현장데이터.json", FIELD_DATA)
        events = one_cycle.load_field_app(path)
        kinds = {event.kind for event in events}
        self.assertTrue({"schedule", "report", "payment", "statement", "as", "source"} <= kinds)
        self.assertTrue(any(event.site_name == "○○아파트" for event in events))
        self.assertTrue(any(event.partner == "누수나라" for event in events))

    def test_field_app_accepts_folder_and_missing(self):
        folder = self.base / "app"
        write_json(folder / "현장데이터.json", FIELD_DATA)
        self.assertTrue(one_cycle.load_field_app(folder))
        self.assertEqual(one_cycle.load_field_app(self.base / "없음"), [])
        bad = self.base / "bad.json"
        bad.write_text("{깨진", encoding="utf-8")
        self.assertEqual(one_cycle.load_field_app(bad), [])

    def test_kakaobot_loader_reads_csvs(self):
        folder = self.base / "mm-kakaobot"
        write_json(folder / "state.json", {"sites": [{"name": "감시방 하나"}]})
        write_csv(folder / "일감출처.csv", ["날짜", "현장명", "출처"],
                  [["2026-11-20", "○○아파트", "누수나라"], ["2026-11-21", "△△빌라", "모름"]])
        write_csv(folder / "작업이력.csv", ["날짜", "현장명", "작업", "사진"],
                  [["2026-11-23", "○○아파트", "밸브 교체", "5"]])
        write_csv(folder / "수금이력.csv", ["날짜", "현장명", "금액", "비고"],
                  [["2026-11-25", "○○아파트", "300000", "누수나라 입금"]])
        write_json(folder / "codex_todo.json", {"items": [
            {"id": 1, "text": "네이버 블로그 글 넣기 — ○○아파트", "status": "done",
             "doneAt": "2026-11-26T10:00"},
        ], "nextId": 2})
        events = one_cycle.load_kakaobot(folder)
        kinds = {event.kind for event in events}
        self.assertTrue({"source", "schedule", "report", "payment", "promo"} <= kinds)
        unknown = [event for event in events if event.kind == "source" and not event.known]
        self.assertTrue(unknown)
        self.assertTrue(any(event.partner == "누수나라" for event in events))

    def test_kakaobot_missing_folder(self):
        self.assertEqual(one_cycle.load_kakaobot(self.base / "없음"), [])

    def test_manmool_loader_published_only(self):
        path = write_json(self.base / "leak-case-index.json", {"version": 1, "cases": [
            {"slug": "a-20261123", "title": "○○아파트 보일러 밸브", "published": True},
            {"slug": "b-20261124", "title": "△△빌라 방수", "published": False},
        ]})
        published = one_cycle.load_manmool(path)
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0].kind, "promo")
        every = one_cycle.load_manmool(path, published_only=False)
        self.assertEqual(len(every), 2)

    def test_manmool_accepts_folder(self):
        folder = self.base / "manmool"
        write_json(folder / "data" / "leak-case-index.json", {"cases": [
            {"slug": "x", "title": "사례", "published": True}]})
        self.assertEqual(len(one_cycle.load_manmool(folder)), 1)

    def test_case_folders_loader(self):
        folder = self.base / "사례 작성"
        case = folder / "2026-11-23_○○아파트_보일러노출밸브"
        case.mkdir(parents=True)
        (case / "1.jpg").write_bytes(b"x")
        (case / "2.jpg").write_bytes(b"x")
        (case / "견적서.xlsx").write_bytes(b"x")
        (folder / "이름없는폴더").mkdir()
        events = one_cycle.load_case_folders(folder)
        kinds = {event.kind for event in events}
        self.assertEqual(kinds, {"folder", "photo", "estimate"})
        self.assertEqual(len(one_cycle.load_case_folders(self.base / "없음")), 0)


class UnifyAndStageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-oc3-")
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def events(self):
        path = write_json(self.base / "현장데이터.json", FIELD_DATA)
        return one_cycle.load_field_app(path)

    def test_unify_merges_aliases(self):
        alias_map = one_cycle.AliasMap({"○○로9번길": "○○동 주택"})
        sites = one_cycle.unify(self.events(), alias_map)
        self.assertIn("○○동 주택", sites)
        self.assertIn("○○로9번길", sites["○○동 주택"]["aliases"])
        self.assertIn("○○아파트", sites)
        self.assertEqual(sites["○○아파트"]["partner"], "누수나라")

    def test_promo_title_merges_into_site(self):
        events = self.events()
        events.append(one_cycle.Event(
            "대전 ○○구 ○○아파트 보일러 밸브 교체", "promo", "2026-11-26",
            "대전 ○○구 ○○아파트 보일러 밸브 교체", data={"channel": "manmool"},
        ))
        sites = one_cycle.unify(events, one_cycle.AliasMap())
        self.assertNotIn("대전 ○○구 ○○아파트 보일러 밸브 교체", sites)
        self.assertTrue(any(event.kind == "promo" for event in sites["○○아파트"]["evidence"]))

    def test_compute_stages_partner_site_all_closed(self):
        site = one_cycle.unify(self.events(), one_cycle.AliasMap())["○○아파트"]
        judged = one_cycle.compute_stages({"evidence": site["evidence"], "partner": site["partner"]})
        self.assertNotIn("7_후기AS", judged["open_stages"])  # 협력사 일은 후기를 협력사를 거침
        self.assertIn("1_일감출처", judged["stages"])
        self.assertFalse(judged["stages"]["6_사례홍보"]["closed"])

    def test_unknown_source_and_missing_statement_open(self):
        sites = one_cycle.unify(self.events(), one_cycle.AliasMap())
        site = sites["△△빌라"]
        judged = one_cycle.compute_stages({"evidence": site["evidence"], "partner": None})
        self.assertIn("1_일감출처", judged["open_stages"])
        self.assertIn("3_작업보고", judged["open_stages"])
        self.assertIn("5_수금", judged["open_stages"])
        self.assertTrue(judged["stages"]["4_내역서"]["closed"])
        self.assertTrue(judged["stages"]["7_후기AS"]["closed"])  # AS 기록이 있음

        no_review = sites["출처없는현장"]
        direct = one_cycle.compute_stages({"evidence": no_review["evidence"], "partner": None})
        self.assertIn("직접 고객", direct["stages"]["7_후기AS"]["reason"])
        self.assertIn("1_일감출처", direct["open_stages"])

    def test_no_evidence_stage_reasons(self):
        judged = one_cycle.compute_stages({"evidence": [], "partner": None})
        self.assertEqual(len(judged["open_stages"]), 7)
        self.assertFalse(judged["complete"])
        self.assertEqual(judged["closed_count"], 0)
        reasons = {item["stage"]: item["reason"] for item in judged["blocked"]}
        self.assertEqual(reasons["1_일감출처"], "출처 기록 없음")
        self.assertEqual(reasons["6_사례홍보"], "사진 없음")

    def test_stage_owners_are_set(self):
        for key, _ in one_cycle.STAGES:
            self.assertIn(key, one_cycle.STAGE_OWNER)
        self.assertEqual(one_cycle.STAGE_OWNER["4_내역서"], "클로드")


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-oc4-")
        self.base = Path(self.tmp.name)
        self.conn = db.connect(self.base / "t.db")
        self.field = write_json(self.base / "현장데이터.json", FIELD_DATA)
        self.manmool = write_json(self.base / "leak-case-index.json", {"cases": [
            {"slug": "x-20261123", "title": "대전 ○○구 ○○아파트 보일러 밸브 교체", "published": True},
        ]})
        folders = self.base / "사례 작성"
        (folders / "2026-11-23_○○아파트_보일러노출밸브").mkdir(parents=True)
        (folders / "2026-11-23_○○아파트_보일러노출밸브" / "1.jpg").write_bytes(b"x")
        self.folders = folders

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def build(self, **kwargs):
        return one_cycle.build_board(
            self.conn,
            sources={"field_app": str(self.field), "manmool": str(self.manmool),
                     "case_folders": str(self.folders)},
            aliases={"○○로9번길": "○○동 주택"},
            **kwargs,
        )

    def test_board_builds_and_stores(self):
        board = self.build()
        self.assertGreaterEqual(board["count"], 3)
        self.assertTrue(db.list_one_cycle_sites(self.conn))
        self.assertEqual(set(board["by_stage"]), {key for key, _ in one_cycle.STAGES})
        self.assertIn("unknown_sources", board)
        self.assertEqual(board["warnings"], [])

    def test_board_lists_open_loops_by_stage(self):
        board = self.build()
        stages = [bucket["stage"] for bucket in board["open_loops"]]
        self.assertEqual(stages, sorted(stages, key=lambda key: [k for k, _ in one_cycle.STAGES].index(key)))
        first = board["open_loops"][0]
        self.assertIn("owner", first)
        self.assertGreaterEqual(first["count"], 1)

    def test_board_no_store_keeps_db_empty(self):
        board = self.build(store=False)
        self.assertFalse(board["stored"])
        self.assertEqual(db.list_one_cycle_sites(self.conn), [])

    def test_channel_matrix_marks_manmool(self):
        board = self.build()
        matrix = {row["name"]: row for row in board["channel_gap"]}
        self.assertTrue(matrix["○○아파트"]["cells"]["manmool"])
        self.assertIn("danggeun", matrix["○○아파트"]["gap"])

    def test_summary_from_db_matches(self):
        self.build()
        summary = one_cycle.summary_from_db(self.conn)
        self.assertEqual(summary["count"], len(db.list_one_cycle_sites(self.conn)))
        self.assertTrue(summary["by_stage"])
        self.assertEqual(len(one_cycle.summary_from_db(self.conn, only_open=True)["sites"]),
                         len(db.list_one_cycle_sites(self.conn, only_open=True)))

    def test_stage_totals_and_open_loops_helpers(self):
        sites = [
            {"name": "A", "stages": {"1_일감출처": {"closed": True}}, "open_stages": [], "blocked": []},
            {"name": "B", "stages": {"1_일감출처": {"closed": False}}, "open_stages": ["1_일감출처"],
             "blocked": [{"stage": "1_일감출처", "label": "일감출처", "reason": "출처 모름", "owner": "대표"}]},
        ]
        totals = one_cycle.stage_totals(sites)
        self.assertEqual(totals["1_일감출처"]["closed"], 1)
        self.assertEqual(totals["1_일감출처"]["open"], 1)
        loops = one_cycle.open_loops(sites)
        self.assertEqual(loops[0]["count"], 1)
        self.assertEqual(loops[0]["sites"][0]["name"], "B")

    def test_refresh_step_writes_json(self):
        result = one_cycle.refresh_step(
            {"out": str(self.base / "one_cycle.json"),
             "sources": {"field_app": str(self.field)}},
            {"db_path": str(self.base / "t.db"), "workdir": str(self.base)},
        )
        self.assertTrue(result["ok"])
        self.assertGreaterEqual(result["sites"], 1)
        self.assertTrue(Path(result["report"]).is_file())

    def test_load_events_warns_for_missing_paths(self):
        events, meta, warnings = one_cycle.load_events(
            {"kakaobot": {"path": str(self.base / "없음"), "enabled": True},
             "field_app": {"path": str(self.field), "enabled": True}},
            root=str(self.base),
        )
        self.assertTrue(events)
        self.assertEqual(len(warnings), 1)
        self.assertIn("누수나라", meta["partners"])

    def test_disabled_source_is_skipped(self):
        events, _, warnings = one_cycle.load_events(
            {"field_app": {"path": str(self.field), "enabled": False}}, root=str(self.base)
        )
        self.assertEqual(events, [])
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
