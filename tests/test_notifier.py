"""알림 허브 — 수집·중복 억제·쿨다운·읽음/확인·로컬 로그/웹훅."""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import approval_queue, db, notifier  # noqa: E402

NOW = datetime(2026, 12, 11, 9, 0, tzinfo=datetime.now().astimezone().tzinfo)


def write(path: Path, payload) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


class HubTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-alerts-")
        self.base = Path(self.tmp.name)
        self.conn = db.connect(self.base / "loop_runs.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def sources(self, *, overdue=True, ci=True, warranty=True, approvals=True, relay=False):
        if overdue:
            write(
                self.base / "data" / "reconcile.json",
                {"overdue": [{"site": "예시현장A", "partner": "누수나라", "receivable": 300000, "days_open": 50}],
                 "totals": {"receivable": 300000}},
            )
        if ci:
            write(
                self.base / "data" / "github_report.json",
                {"failed_runs": [{"repo": "owner/repo", "id": 1, "workflow": "tests", "branch": "main",
                                  "conclusion": "failure", "url": "https://example.com/run/1"}]},
            )
        if warranty:
            write(
                self.base / "data" / "warranty.json",
                {"sites": [
                    {"name": "예시현장B", "overall_status": "due_d7", "nearest_days_left": 5,
                     "trades": ["배관"], "free_check": {"status": "planned"}},
                    {"name": "예시현장C", "overall_status": "due_d30", "nearest_days_left": 20,
                     "trades": ["방수"], "free_check": {"status": "due", "due": "2026-12-20"}},
                ]},
            )
        if approvals:
            item = approval_queue.request(self.conn, kind="publish", title="오래된 승인", subject="old-approval")
            old = (NOW - timedelta(hours=30)).isoformat(timespec="seconds")
            self.conn.execute("UPDATE approval_queue SET created_at = ? WHERE id = ?", (old, item["id"]))
            self.conn.commit()
        if relay:
            relay_id = db.start_relay_run(self.conn, cycle_key="2026-12-11", workers=["codex1", "codex2"])
            db.finish_relay_run(
                self.conn, relay_id, "failed", error="한도",
                detail={"providers": {"codex1": {"cooling": True}, "codex2": {"cooling": True}}},
            )

    def test_collect_from_files_and_db(self):
        self.sources()
        report = notifier.collect(self.conn, root=self.base, now=NOW)
        kinds = {item["kind"] for item in report["items"]}
        self.assertIn("receivable", kinds)
        self.assertIn("ci", kinds)
        self.assertIn("warranty", kinds)
        self.assertIn("approval", kinds)
        self.assertGreaterEqual(report["counts"]["unread"], 4)
        self.assertTrue(all(item["key"] for item in report["items"]))

    def test_no_duplicate_on_second_collect(self):
        self.sources(ci=False, warranty=False, approvals=False)
        first = notifier.collect_and_save(self.conn, root=self.base, now=NOW, notify=False)
        second = notifier.collect_and_save(self.conn, root=self.base, now=NOW, notify=False)
        self.assertEqual(len(first["new"]), 1)
        self.assertEqual(len(second["new"]), 0)
        self.assertEqual(second["counts"]["unread"], 1)
        stored = notifier.load(self.base)
        self.assertEqual(len(stored["items"]), 1)
        self.assertEqual(stored["items"][0]["count"], 2)

    def test_ack_suppresses_until_cooldown_then_reopens(self):
        self.sources(ci=False, warranty=False, approvals=False)
        notifier.collect_and_save(self.conn, root=self.base, now=NOW, notify=False)
        result = notifier.ack(root=self.base, all_open=True, now=NOW)
        self.assertEqual(result["changed"], 1)
        again = notifier.collect_and_save(self.conn, root=self.base, now=NOW + timedelta(hours=2), notify=False)
        self.assertEqual(again["counts"]["unread"], 0)
        self.assertEqual(len(again["new"]), 0)
        later = notifier.collect_and_save(self.conn, root=self.base, now=NOW + timedelta(hours=30), notify=False)
        self.assertEqual(later["counts"]["unread"], 1)
        self.assertEqual(len(later["reopened"]), 1)

    def test_read_mode_has_no_cooldown(self):
        self.sources(ci=False, warranty=False, approvals=False)
        notifier.collect_and_save(self.conn, root=self.base, now=NOW, notify=False)
        notifier.ack(root=self.base, all_open=True, mode="read", now=NOW)
        again = notifier.collect_and_save(self.conn, root=self.base, now=NOW + timedelta(minutes=5), notify=False)
        self.assertEqual(again["counts"]["unread"], 1)

    def test_condition_gone_resolves(self):
        self.sources(ci=False, warranty=False, approvals=False)
        notifier.collect_and_save(self.conn, root=self.base, now=NOW, notify=False)
        (self.base / "data" / "reconcile.json").unlink()
        report = notifier.collect_and_save(self.conn, root=self.base, now=NOW, notify=False)
        self.assertEqual(report["counts"]["unread"], 0)
        self.assertEqual(report["counts"]["resolved"], 1)

    def test_relay_all_cooling_and_failures(self):
        self.sources(overdue=False, ci=False, warranty=False, approvals=False, relay=True)
        report = notifier.collect(self.conn, root=self.base, now=NOW)
        titles = [item["title"] for item in report["items"]]
        self.assertTrue(any("쿨다운" in title for title in titles), titles)
        self.assertTrue(any("연속 실패" in title for title in titles), titles)
        self.assertEqual(report["by_kind"]["relay"], 2)

    def test_local_log_when_no_webhook(self):
        self.sources(ci=False, warranty=False, approvals=False)
        report = notifier.collect_and_save(self.conn, root=self.base, now=NOW, notify=True)
        self.assertEqual(report["delivered"]["mode"], "log")
        log = self.base / "data" / "alerts.log"
        self.assertTrue(log.is_file())
        self.assertIn("[critical][receivable]", log.read_text(encoding="utf-8"))

    def test_broken_webhook_falls_back_to_error_not_crash(self):
        config = {**notifier.DEFAULT_CONFIG, "webhook_url": "https://127.0.0.1:9/hook", "webhook_timeout_s": 1}
        result = notifier.send(
            {"new": [{"severity": "critical", "kind": "warranty", "title": "t", "message": "m"}],
             "reopened": [], "counts": {}, "at": "2026-12-11T09:00:00+09:00"},
            config,
            self.base,
        )
        self.assertEqual(result["mode"], "webhook")
        self.assertEqual(result["sent"], 0)
        self.assertIn("error", result)

    def test_invalid_webhook_config_warns(self):
        write(self.base / "config" / "alerts.local.json", {"webhook_url": "ftp://example.com/hook"})
        config, warnings = notifier.load_config(self.base)
        self.assertEqual(config["webhook_url"], "")
        self.assertTrue(warnings)

    def test_summary_shape(self):
        self.sources(ci=False, warranty=False, approvals=False)
        notifier.collect_and_save(self.conn, root=self.base, now=NOW, notify=False)
        summary = notifier.summary(self.base)
        self.assertEqual(summary["counts"]["unread"], 1)
        self.assertEqual(len(summary["open"]), 1)
        self.assertIn("kinds", summary)
        self.assertEqual(summary["by_kind"]["receivable"], 1)

    def test_collect_step(self):
        self.sources(ci=False, warranty=False, approvals=False)
        result = notifier.collect_step({}, {"workdir": str(self.base), "db_path": str(self.base / "loop_runs.db")})
        self.assertTrue(result["ok"])
        self.assertEqual(result["open"], 1)
        self.assertTrue((self.base / "data" / "alerts.json").is_file())

    def test_ack_rejects_bad_mode(self):
        with self.assertRaises(notifier.NotifierError):
            notifier.ack(root=self.base, mode="done")


if __name__ == "__main__":
    unittest.main()
