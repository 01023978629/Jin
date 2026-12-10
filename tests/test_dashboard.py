"""대시보드 HTTP API 테스트 — 표준 라이브러리 클라이언트로 실제 서버를 부릅니다."""

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
for path in (str(ROOT), str(FIXTURES)):
    if path not in sys.path:
        sys.path.insert(0, path)

from dashboard.server import create_server  # noqa: E402
from sample_files import build_exif, estimate_rows, jpeg_bytes, make_xlsx  # noqa: E402
from woocheol import db  # noqa: E402


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="woocheol-dash-")
        cls.db_path = Path(cls.tmp.name) / "loop_runs.db"
        cls.launched = []

        conn = db.connect(cls.db_path)
        cls.run_id = db.start_run(
            conn, kind="pipeline", mode="pipeline",
            detail={"pipeline": "demo", "pipeline_title": "데모 파이프라인", "max_usage_pct": 70},
        )
        db.begin_step(conn, cls.run_id, "one", name="첫 단계", idx=1, kind="command")
        db.finish_step(conn, cls.run_id, "one", "completed", exit_code=0, output="ok", duration_s=1.2)
        db.begin_step(conn, cls.run_id, "two", name="둘째 단계", idx=2, kind="agent", provider="claude")
        db.finish_step(conn, cls.run_id, "two", "completed", duration_s=2.0)
        db.finish_run(conn, cls.run_id, "completed", exit_code=0, duration_s=3.5, verdict="APPROVED")
        db.add_findings(
            conn, cls.run_id,
            [{"id": "F1", "severity": "high", "path": "a.py", "evidence": "근거", "fix": "고침"}],
        )
        db.upsert_site(conn, site_key="s1", name="테스트 현장", address="대전")
        db.upsert_case(conn, case_key="c1", title="욕실 방수", site_key="s1", work_type="방수")
        cls.alert_id = db.add_alert(conn, "error", "테스트 알림", message="내용", severity="critical")
        cls.stale_id = db.start_run(conn, kind="verify", mode="verify")
        conn.execute("UPDATE runs SET started_epoch = started_epoch - 7200 WHERE id = ?", (cls.stale_id,))
        conn.commit()
        conn.close()

        def launcher(path: Path, db_path: Path) -> int:
            cls.launched.append((path.name, str(db_path)))
            return 4242

        cls.server = create_server(
            db_path=cls.db_path, host="127.0.0.1", port=0, launcher=launcher
        )
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def request(self, path, method="GET", payload=None, raw=False):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            response = urllib.request.urlopen(request, timeout=10)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            return exc.code, dict(exc.headers), body if raw else json.loads(body)
        body = response.read().decode("utf-8", "replace")
        return response.status, dict(response.headers), body if raw else json.loads(body)

    def test_index_serves_korean_dashboard(self):
        status, headers, body = self.request("/", raw=True)
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        for label in ("Jin 운영 대시보드", "파이프라인", "현장", "사례", "알림", "사용량"):
            self.assertIn(label, body)

    def test_health_and_summary(self):
        status, _, payload = self.request("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])

        status, _, summary = self.request("/api/summary")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(summary["stats"]["total"], 2)
        self.assertEqual(summary["counts"]["sites"], 1)
        self.assertEqual(summary["counts"]["cases"], 1)
        self.assertIn("usage", summary)
        self.assertEqual(summary["usage"]["max_usage_pct"], 70)
        self.assertGreaterEqual(len(summary["pipelines"]), 3)
        self.assertTrue(any(run["id"] == self.run_id for run in summary["runs"]))

    def test_runs_and_detail(self):
        status, _, payload = self.request("/api/runs?limit=5")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["runs"]), 2)

        status, _, detail = self.request(f"/api/runs/{self.run_id}")
        self.assertEqual(status, 200)
        self.assertEqual(detail["run"]["status"], "completed")
        self.assertEqual([step["step_id"] for step in detail["steps"]], ["one", "two"])
        self.assertEqual(detail["steps"][1]["provider"], "claude")
        self.assertEqual(detail["findings"][0]["finding_id"], "F1")

        status, _, error = self.request("/api/runs/9999")
        self.assertEqual(status, 404)
        self.assertFalse(error["ok"])

    def test_findings_sites_cases(self):
        status, _, payload = self.request("/api/findings?severity=high")
        self.assertEqual(status, 200)
        self.assertTrue(payload["findings"])
        self.assertEqual(payload["findings"][0]["path"], "a.py")

        status, _, payload = self.request("/api/sites")
        self.assertEqual(payload["sites"][0]["site_key"], "s1")
        status, _, payload = self.request("/api/cases")
        self.assertEqual(payload["cases"][0]["title"], "욕실 방수")

    def test_pipelines_listing(self):
        status, _, payload = self.request("/api/pipelines")
        self.assertEqual(status, 200)
        names = {item["name"] for item in payload["pipelines"]}
        self.assertTrue({"code-review-and-fix", "site-qa-check", "case-publish-prep"} <= names)
        for item in payload["pipelines"]:
            self.assertNotIn("error", item)
            self.assertEqual(item["max_usage_pct"], 70)

    def test_trigger_pipeline_accepts_known_file(self):
        status, _, payload = self.request("/api/run", method="POST", payload={"pipeline": "site-qa-check.json"})
        self.assertEqual(status, 202, payload)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["pid"], 4242)
        self.assertEqual(self.launched[-1][0], "site-qa-check.json")

    def test_trigger_pipeline_rejects_unknown_or_escaping_file(self):
        before = len(self.launched)
        for name in ("../secret.json", "nope.json", "run_loop.py", ""):
            with self.subTest(name=name):
                status, _, payload = self.request("/api/run", method="POST", payload={"pipeline": name})
                self.assertEqual(status, 400)
                self.assertFalse(payload["ok"])
        self.assertEqual(len(self.launched), before)

    def test_stale_cleanup(self):
        status, _, payload = self.request("/api/stale", method="POST", payload={"minutes": 60})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(payload["closed"], 1)
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(db.get_run(conn, self.stale_id)["status"], "abandoned")
        finally:
            conn.close()

    def test_alerts_and_ack(self):
        status, _, payload = self.request("/api/alerts")
        self.assertEqual(status, 200)
        self.assertTrue(any(alert["id"] == self.alert_id for alert in payload["alerts"]))

        status, _, result = self.request(f"/api/alerts/{self.alert_id}/ack", method="POST", payload={})
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])

        status, _, payload = self.request("/api/alerts?status=all")
        acked = [alert for alert in payload["alerts"] if alert["id"] == self.alert_id][0]
        self.assertEqual(acked["status"], "ack")
        self.assertTrue(acked["acked_at"])

    def test_report_json_and_markdown(self):
        status, headers, payload = self.request(f"/api/report?run_id={self.run_id}")
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        self.assertEqual(payload["run"]["id"], self.run_id)

        status, headers, body = self.request(f"/api/report?run_id={self.run_id}&format=md", raw=True)
        self.assertEqual(status, 200)
        self.assertIn("text/markdown", headers["Content-Type"])
        self.assertIn("실행 보고서", body)
        self.assertIn("첫 단계", body)

    def test_invalid_json_body(self):
        request = urllib.request.Request(
            self.base + "/api/run",
            data=b"{not json",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(caught.exception.code, 400)
        caught.exception.close()

    def test_unknown_api_path(self):
        status, _, payload = self.request("/api/nope")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])


if __name__ == "__main__":
    unittest.main()


PHONE = "010" + "-" + "1234" + "-" + "5678"


class DashboardPhase2Tests(unittest.TestCase):
    """현장·사례 등록, 초안 생성, 로그 뷰어, 워처·GitHub, 백업·예산 설정."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="woocheol-dash2-")
        base = Path(cls.tmp.name)
        cls.db_path = base / "data" / "loop_runs.db"
        cls.config_root = base / "config"
        cls.config_root.mkdir()
        (cls.config_root / "budget.json").write_text(
            json.dumps({"usage_budget_daily": 50, "max_usage_pct": 70}), encoding="utf-8"
        )
        (cls.config_root / "repos.json").write_text(json.dumps({"repos": []}), encoding="utf-8")
        (cls.config_root / "guard_rules.json").write_text(
            json.dumps({"forbidden_phrases": ["1인 직접 시공"]}, ensure_ascii=False), encoding="utf-8"
        )

        cls.work_root = base / "work"
        (cls.work_root / "config").mkdir(parents=True)
        (cls.work_root / "현장사진").mkdir()
        (cls.work_root / "config" / "watch_dirs.json").write_text(
            json.dumps(
                {"interval_sec": 5, "watch": [
                    {"key": "photos", "path": "현장사진", "pattern": "*.jpg", "action": "alert"}
                ]},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        conn = db.connect(cls.db_path)
        db.upsert_site(conn, site_key="s1", name="테스트 현장", address="대전")
        db.upsert_case(conn, case_key="c1", title="욕실 방수", site_key="s1", work_type="방수", photo_count=4)
        db.upsert_case(
            conn, case_key="c2", title="배관 교체", site_key="s1", work_type="배관",
            notes=f"연락처 {PHONE} 로 문의",
        )
        cls.run_id = db.start_run(conn, kind="pipeline", mode="pipeline")
        cls.log_dir = base / "data" / "pipeline_logs" / "0001-demo"
        cls.log_dir.mkdir(parents=True)
        (cls.log_dir / "20261210-140000-check.log").write_text(
            "$ python check.py\n# exit=0\n\n검사 통과", encoding="utf-8"
        )
        db.set_run_artifacts(conn, cls.run_id, cls.log_dir)
        db.begin_step(conn, cls.run_id, "check", name="검사", idx=1, kind="command")
        db.finish_step(conn, cls.run_id, "check", "completed", exit_code=0, output="검사 통과", duration_s=0.4)
        db.finish_run(conn, cls.run_id, "completed", exit_code=0, duration_s=1.0)
        conn.close()

        cls.server = create_server(
            db_path=cls.db_path, host="127.0.0.1", port=0,
            launcher=lambda path, db: 999, config_root=cls.config_root, work_root=cls.work_root,
        )
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def request(self, path, method="GET", payload=None, raw=False):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            response = urllib.request.urlopen(request, timeout=15)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            return exc.code, dict(exc.headers), body if raw else json.loads(body)
        body = response.read().decode("utf-8", "replace")
        return response.status, dict(response.headers), body if raw else json.loads(body)

    def test_index_has_phase2_tabs(self):
        status, _, body = self.request("/", raw=True)
        self.assertEqual(status, 200)
        for label in ("현장·사례", "파이프라인 로그", "GitHub·워처", "설정·백업", "초안 만들기", "지금 백업"):
            self.assertIn(label, body)

    def test_config_endpoint(self):
        status, _, payload = self.request("/api/config")
        self.assertEqual(status, 200)
        self.assertEqual(payload["budget"]["usage_budget_daily"], 50)
        self.assertEqual(payload["budget"]["max_usage_pct"], 70)
        self.assertIn("1인 직접 시공", payload["guard"]["forbidden_phrases"])
        self.assertEqual(payload["repos"]["repos"], [])
        self.assertEqual(len(payload["channels"]), 4)
        danggeun = [item for item in payload["channels"] if item["key"] == "danggeun"][0]
        self.assertEqual(danggeun["title_limit"], 30)
        self.assertEqual(payload["watch"]["entries"][0]["key"], "photos")

    def test_create_site_and_case(self):
        status, _, payload = self.request(
            "/api/sites", method="POST",
            payload={"site_key": "s2", "name": "새 현장", "address": "대전 유성구"},
        )
        self.assertEqual(status, 201, payload)
        self.assertEqual(payload["site"]["site_key"], "s2")

        status, _, payload = self.request(
            "/api/cases", method="POST",
            payload={"case_key": "c3", "title": "줄눈 재시공", "site_key": "s2", "photo_count": 3},
        )
        self.assertEqual(status, 201, payload)
        self.assertEqual(payload["case"]["title"], "줄눈 재시공")

        status, _, payload = self.request("/api/cases")
        self.assertIn("c3", [item["case_key"] for item in payload["cases"]])

    def test_create_case_validates(self):
        status, _, payload = self.request(
            "/api/cases", method="POST", payload={"case_key": "c9", "title": "제목", "site_key": "nope"}
        )
        self.assertEqual(status, 400)
        self.assertIn("없는 현장", payload["error"])

        status, _, payload = self.request(
            "/api/cases", method="POST", payload={"case_key": "c9", "title": ""}
        )
        self.assertEqual(status, 400)

        status, _, payload = self.request("/api/sites", method="POST", payload={"name": ""})
        self.assertEqual(status, 400)

    def test_draft_for_all_channels(self):
        status, _, payload = self.request("/api/draft", method="POST", payload={"case_key": "c1"})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["safe"])
        self.assertEqual(len(payload["drafts"]), 4)
        danggeun = [item for item in payload["drafts"] if item["channel"] == "danggeun"][0]
        self.assertLessEqual(danggeun["lengths"]["title"], 30)
        self.assertTrue(payload["saved"])

    def test_draft_blocks_personal_data(self):
        status, _, payload = self.request(
            "/api/draft", method="POST", payload={"case_key": "c2", "channels": ["naver_blog"]}
        )
        self.assertEqual(status, 200, payload)
        self.assertFalse(payload["safe"])
        self.assertEqual(payload["drafts"][0]["status"], "blocked")
        self.assertNotIn(PHONE, payload["drafts"][0]["body"])

    def test_draft_unknown_case(self):
        status, _, payload = self.request("/api/draft", method="POST", payload={"case_key": "zzz"})
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])
        status, _, payload = self.request("/api/draft", method="POST", payload={})
        self.assertEqual(status, 400)

    def test_run_logs_endpoint(self):
        status, _, payload = self.request(f"/api/runs/{self.run_id}/logs")
        self.assertEqual(status, 200)
        self.assertEqual(payload["steps"][0]["step_id"], "check")
        self.assertIn("검사 통과", payload["steps"][0]["output"])
        self.assertEqual(payload["files"][0]["name"], "20261210-140000-check.log")
        self.assertIn("검사 통과", payload["files"][0]["content"])

        status, _, payload = self.request("/api/runs/9999/logs")
        self.assertEqual(status, 404)

    def test_watch_once_endpoint(self):
        (self.work_root / "현장사진" / "before1.jpg").write_text("x", encoding="utf-8")
        status, _, payload = self.request("/api/watch-once", method="POST", payload={})
        self.assertEqual(status, 200, payload)
        self.assertGreaterEqual(payload["counts"]["new"], 1)

        status, _, payload = self.request("/api/watch-once", method="POST", payload={})
        self.assertEqual(payload["counts"]["total"], 0)

    def test_watch_once_dry_run(self):
        (self.work_root / "현장사진" / "after1.jpg").write_text("y", encoding="utf-8")
        status, _, payload = self.request("/api/watch-once", method="POST", payload={"dry_run": True})
        self.assertEqual(status, 200)
        self.assertTrue(payload["dry_run"])
        self.assertGreaterEqual(payload["counts"]["new"], 1)
        # 미리보기는 상태를 남기지 않습니다.
        status, _, again = self.request("/api/watch-once", method="POST", payload={"dry_run": True})
        self.assertEqual(again["counts"], payload["counts"])

    def test_github_check_without_repos(self):
        status, _, payload = self.request("/api/github-check", method="POST", payload={})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["ok"])
        self.assertIn("repos.json", payload["note"])

    def test_backup_endpoint_and_listing(self):
        status, _, payload = self.request("/api/backup", method="POST", payload={"keep": 5})
        self.assertEqual(status, 201, payload)
        self.assertTrue(Path(payload["path"]).is_file())
        status, _, listing = self.request("/api/backups")
        self.assertEqual(status, 200)
        self.assertIn(payload["name"], [item["name"] for item in listing["backups"]])
        self.assertGreater(listing["total_bytes"], 0)

    def test_budget_update(self):
        status, _, payload = self.request(
            "/api/config/budget", method="POST",
            payload={"usage_budget_daily": 30, "max_usage_pct": 60},
        )
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["usage_budget_daily"], 30)
        status, _, config = self.request("/api/config")
        self.assertEqual(config["budget"]["usage_budget_daily"], 30)
        self.assertEqual(config["budget"]["max_usage_pct"], 60)
        status, _, summary = self.request("/api/summary")
        self.assertEqual(summary["usage"]["budget"], 30)
        self.assertEqual(summary["usage"]["max_usage_pct"], 60)

        status, _, payload = self.request("/api/config/budget", method="POST", payload={"max_usage_pct": 500})
        self.assertEqual(status, 400)

        # 다른 테스트에 영향이 없게 원래 값으로 되돌립니다.
        self.request("/api/config/budget", method="POST", payload={"usage_budget_daily": 50, "max_usage_pct": 70})


class DashboardPhase3Tests(unittest.TestCase):
    """사진 EXIF·GPS 정리와 공사내역서 가져오기 API."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="woocheol-dash3-")
        base = Path(cls.tmp.name)
        cls.db_path = base / "data" / "loop_runs.db"
        cls.config_root = base / "config"
        cls.config_root.mkdir()
        (cls.config_root / "budget.json").write_text(
            json.dumps({"usage_budget_daily": 50, "max_usage_pct": 70}), encoding="utf-8"
        )
        cls.work_root = base / "work"
        cls.photos = cls.work_root / "사진"
        cls.photos.mkdir(parents=True)
        (cls.photos / "a.jpg").write_bytes(jpeg_bytes(build_exif()))
        (cls.photos / "b.jpg").write_bytes(jpeg_bytes())
        cls.sheets = cls.work_root / "내역서"
        cls.sheets.mkdir()
        (cls.sheets / "견적서.xlsx").write_bytes(make_xlsx(estimate_rows()))
        (cls.work_root / "메모.txt").write_text("메모", encoding="utf-8")

        cls.server = create_server(
            db_path=cls.db_path, host="127.0.0.1", port=0,
            launcher=lambda path, db: 777, config_root=cls.config_root, work_root=cls.work_root,
        )
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.tmp.cleanup()

    def request(self, path, method="GET", payload=None, raw=False):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            response = urllib.request.urlopen(request, timeout=15)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            return exc.code, dict(exc.headers), body if raw else json.loads(body)
        body = response.read().decode("utf-8", "replace")
        return response.status, dict(response.headers), body if raw else json.loads(body)

    def db_counts(self):
        conn = db.connect(self.db_path)
        try:
            return db.counts(conn)
        finally:
            conn.close()

    def test_index_has_phase3_tab(self):
        status, _, body = self.request("/", raw=True)
        self.assertEqual(status, 200)
        for label in ("사진·내역서", "사진 EXIF", "공사내역서", "사진 정리", "내역서 읽기", "APPn 전부"):
            with self.subTest(label=label):
                self.assertIn(label, body)

    def test_sanitize_dry_run(self):
        before = self.db_counts()["runs"]
        status, _, payload = self.request(
            "/api/sanitize-photos", method="POST", payload={"folder": "사진", "dry_run": True}
        )
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["counts"]["scanned"], 2)
        self.assertEqual(payload["counts"]["gps"], 1)
        self.assertEqual(payload["counts"]["sanitized"], 0)
        self.assertEqual(payload["folder"], "사진")
        self.assertFalse((self.work_root / "사진_clean").exists())
        self.assertEqual(self.db_counts()["runs"], before + 1)

    def test_sanitize_creates_clean_copy(self):
        status, _, payload = self.request(
            "/api/sanitize-photos", method="POST",
            payload={"folder": "사진", "out_dir": "정리본"},
        )
        self.assertEqual(status, 200, payload)
        self.assertFalse(payload["dry_run"])
        self.assertEqual(payload["out_dir"], "정리본")
        cleaned = (self.work_root / "정리본" / "a.jpg").read_bytes()
        self.assertNotIn(b"Exif", cleaned)
        self.assertIn(b"Exif", (self.photos / "a.jpg").read_bytes())
        self.assertEqual(payload["counts"]["sanitized"], 1)

        conn = db.connect(self.db_path)
        try:
            run = db.recent_runs(conn, limit=1, kind="sanitize")[0]
            self.assertEqual(run["status"], "completed")
            self.assertEqual(run["detail"]["gps"], 1)
            alerts = db.list_alerts(conn)
            self.assertTrue(any("GPS" in alert["title"] for alert in alerts))
        finally:
            conn.close()

    def test_sanitize_rejects_paths_outside_work_root(self):
        for folder in ("../밖", "C:/Windows", "사진/../../밖"):
            with self.subTest(folder=folder):
                status, _, payload = self.request(
                    "/api/sanitize-photos", method="POST", payload={"folder": folder}
                )
                self.assertEqual(status, 400, payload)
                self.assertFalse(payload["ok"])
        status, _, payload = self.request("/api/sanitize-photos", method="POST", payload={})
        self.assertEqual(status, 400)

    def test_sanitize_requires_confirm_for_inplace(self):
        status, _, payload = self.request(
            "/api/sanitize-photos", method="POST", payload={"folder": "사진", "inplace": True}
        )
        self.assertEqual(status, 400)
        self.assertIn("confirm_inplace", payload["error"])
        self.assertIn(b"Exif", (self.photos / "a.jpg").read_bytes())

    def test_sanitize_rejects_out_dir_equal_to_source(self):
        status, _, payload = self.request(
            "/api/sanitize-photos", method="POST",
            payload={"folder": "사진", "out_dir": "사진"},
        )
        self.assertEqual(status, 400)

    def test_sanitize_missing_folder(self):
        status, _, payload = self.request(
            "/api/sanitize-photos", method="POST", payload={"folder": "없는폴더"}
        )
        self.assertEqual(status, 400)
        self.assertIn("폴더가 없습니다", payload["error"])

    def test_parse_estimate_preview_by_default(self):
        before = self.db_counts()
        status, _, payload = self.request(
            "/api/parse-estimate", method="POST", payload={"path": "내역서/견적서.xlsx"}
        )
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["import"]["dry_run"])
        self.assertEqual(payload["estimate"]["site_name"], "둔산동 101동 욕실")
        self.assertEqual(payload["estimate"]["total"], 660000)
        self.assertEqual(payload["path"], "견적서.xlsx")
        self.assertEqual(self.db_counts()["sites"], before["sites"])
        self.assertEqual(self.db_counts()["cases"], before["cases"])

    def test_parse_estimate_imports(self):
        status, _, payload = self.request(
            "/api/parse-estimate", method="POST",
            payload={"path": "내역서/견적서.xlsx", "dry_run": False},
        )
        self.assertEqual(status, 200, payload)
        self.assertFalse(payload["import"]["dry_run"])
        self.assertTrue(payload["import"]["site"]["created"])
        self.assertTrue(payload["import"]["case"]["created"])
        self.assertEqual(self.db_counts()["sites"], 1)
        self.assertEqual(self.db_counts()["cases"], 1)

        status, _, sites = self.request("/api/sites")
        self.assertEqual(sites["sites"][0]["name"], "둔산동 101동 욕실")
        status, _, cases = self.request("/api/cases")
        self.assertEqual(cases["cases"][0]["work_date"], "2026-12-05")

        # 같은 파일을 다시 가져오면 갱신입니다 (중복 생성 없음).
        status, _, again = self.request(
            "/api/parse-estimate", method="POST",
            payload={"path": "내역서/견적서.xlsx", "dry_run": False},
        )
        self.assertFalse(again["import"]["site"]["created"])
        self.assertEqual(self.db_counts()["sites"], 1)

    def test_parse_estimate_rejects_bad_paths(self):
        for path in ("../밖.xlsx", "메모.txt", "내역서/없음.xlsx"):
            with self.subTest(path=path):
                status, _, payload = self.request(
                    "/api/parse-estimate", method="POST", payload={"path": path, "dry_run": True}
                )
                self.assertEqual(status, 400, payload)
        status, _, payload = self.request("/api/parse-estimate", method="POST", payload={})
        self.assertEqual(status, 400)

    def test_parse_estimate_unknown_sheet(self):
        status, _, payload = self.request(
            "/api/parse-estimate", method="POST",
            payload={"path": "내역서/견적서.xlsx", "sheet": "없는시트"},
        )
        self.assertEqual(status, 400)
        self.assertIn("시트", payload["error"])
