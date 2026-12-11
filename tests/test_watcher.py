"""폴더 감시 테스트 — 새/변경/사라짐 감지, 동기화·파이프라인 반응, 상태 기록."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import db, watcher  # noqa: E402


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-watch-")
        self.addCleanup(self.tmp.cleanup)
        # 감시기는 경로를 resolve() 해서 적는다. Windows 임시 폴더는 짧은 이름(RUNNER~1)이라 테스트도 풀어 쓴 경로로 비교한다.
        self.root = Path(self.tmp.name).resolve() / "work"
        self.photos = self.root / "현장사진"
        self.photos.mkdir(parents=True)
        self.db_path = Path(self.tmp.name) / "loop_runs.db"
        self.conn = db.connect(self.db_path)
        self.addCleanup(self.conn.close)
        self.config_path = Path(self.tmp.name) / "watch_dirs.json"
        self.write_config(
            [
                {"key": "photos", "path": "현장사진", "pattern": ["*.jpg"], "action": "alert"},
                {"key": "data", "path": "현장데이터.json", "action": "sync_cases"},
            ]
        )

    def write_config(self, entries, **extra):
        payload = {"interval_sec": 5, "hash_max_bytes": 1024 * 1024, "watch": entries}
        payload.update(extra)
        self.config_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def run_once(self, **kwargs):
        return watcher.run_once(
            self.conn, config_path=self.config_path, root=self.root, db_path=self.db_path, **kwargs
        )

    def make_photo(self, name="before1.jpg", text="a"):
        path = self.photos / name
        path.write_text(text, encoding="utf-8")
        return path

    def alerts(self):
        return db.list_alerts(self.conn, limit=50, status=None)

    # ------------------------------------------------------------ 감지

    def test_new_file_creates_alert_and_state(self):
        self.make_photo()
        summary = self.run_once()
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["counts"]["new"], 1)
        self.assertEqual(summary["changes"][0]["kind"], "new")
        self.assertTrue(any("새 파일" in alert["title"] for alert in self.alerts()))
        state = db.watcher_rows(self.conn, "photos")
        self.assertIn(str(self.photos / "before1.jpg"), state)

        # 같은 상태로 다시 돌면 아무 일도 없습니다.
        again = self.run_once()
        self.assertEqual(again["counts"]["total"], 0)
        self.assertGreaterEqual(again["run_id"], summary["run_id"])

    def test_changed_and_removed_are_detected(self):
        path = self.make_photo()
        self.run_once()
        time.sleep(0.01)
        path.write_text("changed-and-longer", encoding="utf-8")
        os.utime(path, (time.time() + 5, time.time() + 5))
        changed = self.run_once()
        self.assertEqual(changed["counts"]["changed"], 1)
        self.assertTrue(any("파일 변경" in alert["title"] for alert in self.alerts()))

        path.unlink()
        removed = self.run_once()
        self.assertEqual(removed["counts"]["removed"], 1)
        self.assertTrue(any("파일 사라짐" in alert["title"] for alert in self.alerts()))
        self.assertEqual(db.watcher_rows(self.conn, "photos"), {})

    def test_same_content_only_mtime_changed_has_note(self):
        path = self.make_photo(text="same")
        self.run_once()
        stat = path.stat()
        os.utime(path, (stat.st_atime, stat.st_mtime + 10))
        summary = self.run_once()
        self.assertEqual(summary["counts"]["changed"], 1)
        self.assertIn("수정시각만", summary["changes"][0]["note"])

    def test_dry_run_keeps_state(self):
        self.make_photo()
        first = self.run_once(dry_run=True)
        self.assertEqual(first["counts"]["new"], 1)
        self.assertEqual(db.watcher_rows(self.conn, "photos"), {})
        second = self.run_once(dry_run=True)
        self.assertEqual(second["counts"]["new"], 1)

    def test_missing_folder_is_skipped(self):
        self.write_config([{"key": "none", "path": "없는폴더", "action": "alert"}])
        summary = self.run_once()
        self.assertEqual(summary["counts"]["total"], 0)
        self.assertEqual(len(summary["missing"]), 1)

    def test_ignored_temp_files_are_skipped(self):
        (self.photos / "~$draft.jpg").write_text("x", encoding="utf-8")
        self.write_config(
            [{"key": "photos", "path": "현장사진", "pattern": "*.jpg", "action": "alert"}],
            ignore=["~$*"],
        )
        self.assertEqual(self.run_once()["counts"]["total"], 0)

    # ------------------------------------------------------------ 반응

    def test_sync_cases_action_runs_script_runner(self):
        data_file = self.root / "현장데이터.json"
        data_file.write_text(json.dumps({"sites": [], "cases": []}), encoding="utf-8")
        calls = []

        def runner(argv):
            calls.append(list(argv))
            return 0, '{"ok": true, "sites": 0}', ""

        summary = self.run_once(sync_runner=runner)
        self.assertEqual(summary["counts"]["new"], 1)
        self.assertEqual(len(calls), 1)
        self.assertIn("sync_cases.py", calls[0][1].replace("\\", "/"))
        self.assertIn("import", calls[0])
        self.assertTrue(
            any("현장 데이터 동기화 완료" in alert["title"] for alert in self.alerts())
        )

    def test_case_prep_action_spawns_pipeline(self):
        self.write_config(
            [{"key": "sheets", "path": "작업내역서", "pattern": "*.pdf", "action": "case_prep"}]
        )
        sheets = self.root / "작업내역서"
        sheets.mkdir()
        (sheets / "11월 내역서.pdf").write_text("pdf", encoding="utf-8")
        spawned = []

        def spawner(name, db_path):
            spawned.append((name, str(db_path)))
            return 777

        summary = self.run_once(pipeline_spawner=spawner)
        self.assertEqual(spawned, [("case-publish-prep.json", str(self.db_path))])
        self.assertEqual(summary["results"][0]["pid"], 777)
        self.assertTrue(any("사례 게시 준비 검사 시작" in alert["title"] for alert in self.alerts()))

    def test_run_is_recorded_with_counts(self):
        self.make_photo()
        summary = self.run_once()
        run = db.get_run(self.conn, summary["run_id"])
        self.assertEqual(run["kind"], "sync")
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["detail"]["new"], 1)


class WatcherConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-watchcfg-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_default_config_has_three_entries(self):
        config, warnings = watcher.load_config(None, self.root)
        self.assertEqual(warnings, [])
        keys = [entry.key for entry in config["watch"]]
        self.assertEqual(keys, ["photos", "sheets", "data"])

    def test_unknown_action_falls_back_to_alert(self):
        path = self.root / "w.json"
        path.write_text(
            json.dumps({"watch": [{"path": "x", "action": "explode"}]}, ensure_ascii=False),
            encoding="utf-8",
        )
        config, warnings = watcher.load_config(path, self.root)
        self.assertEqual(config["watch"][0].action, "alert")
        self.assertTrue(any("알 수 없는 action" in item for item in warnings))

    def test_relative_paths_resolve_under_root(self):
        path = self.root / "w.json"
        path.write_text(
            json.dumps({"watch": [{"path": "현장사진", "action": "alert"}]}, ensure_ascii=False),
            encoding="utf-8",
        )
        config, _ = watcher.load_config(path, self.root)
        self.assertEqual(config["watch"][0].path, (self.root / "현장사진").resolve())


if __name__ == "__main__":
    unittest.main()
