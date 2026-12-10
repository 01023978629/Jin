"""일일 리포트 — 24시간 창·섹션·Markdown·저장."""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from woocheol import (  # noqa: E402
    approval_queue,
    daily_digest,
    db,
    publish_queue,
    work_queue,
)


class DigestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="woocheol-digest-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.conn = db.connect(self.root / "loop_runs.db")
        self.addCleanup(self.conn.close)

    def finish_task(self, kind, title, ok=True):
        task = work_queue.add(self.conn, kind=kind, title=title, subject=f"{kind}-{title}")
        claimed = work_queue.claim(self.conn, worker="codex1")
        if claimed:
            if ok:
                db.finish_task(self.conn, claimed["id"], result={"output": "요약: 끝냄"})
            else:
                conn = self.conn
                conn.execute(
                    "UPDATE work_queue SET status='failed', error=?, finished_at=?, updated_at=? WHERE id=?",
                    ("모델 오류", db.now_iso(), db.now_iso(), claimed["id"]),
                )
                conn.commit()
        return task

    def relay_run(self, status="completed", tasks_done=2, tasks_failed=1):
        relay_id = db.start_relay_run(self.conn, cycle_key="2026-12-11", workers=["codex1", "codex2"])
        db.finish_relay_run(self.conn, relay_id, status, detail={"tasks_done": tasks_done})
        self.conn.execute(
            "UPDATE relay_runs SET tasks_done=?, tasks_failed=? WHERE id=?",
            (tasks_done, tasks_failed, relay_id),
        )
        self.conn.commit()
        return relay_id

    def site(self, name="예시현장A", partner="누수나라", stage="5_수금"):
        db.upsert_one_cycle_site(
            self.conn,
            site_key=name,
            name=name,
            partner=partner,
            work_date="2026-11-20",
            open_stages=[stage],
            stages={stage: {"closed": False}},
            blocked=[{"stage": stage, "label": "수금", "reason": "입금 기록 없음", "owner": "대표"}],
        )


class BuildTests(DigestBase):
    def test_empty_database_still_makes_digest(self):
        digest = daily_digest.build(self.conn, work_root=self.root)
        self.assertEqual(digest["relay"]["runs"], 0)
        self.assertEqual(digest["tasks"]["counts"]["done"], 0)
        self.assertEqual(digest["approvals"]["pending"], 0)
        self.assertEqual(digest["loops"], [])
        self.assertTrue(digest["headline"])
        self.assertEqual(digest["counts"]["danggeun_remaining"], 5)

    def test_counts_relay_and_tasks(self):
        self.relay_run()
        self.finish_task("case_draft", "사례 초안")
        self.finish_task("dev_test", "시험", ok=False)
        digest = daily_digest.build(self.conn, work_root=self.root)
        self.assertEqual(digest["relay"]["runs"], 1)
        self.assertEqual(digest["relay"]["tasks_done"], 2)
        self.assertEqual(digest["tasks"]["counts"]["done"], 1)
        self.assertEqual(digest["tasks"]["counts"]["failed"], 1)
        self.assertEqual(digest["tasks"]["failed"][0]["error"], "모델 오류")

    def test_old_runs_fall_outside_window(self):
        relay_id = db.start_relay_run(self.conn, workers=["codex1"])
        old = (datetime.now().astimezone() - timedelta(hours=48)).timestamp()
        self.conn.execute("UPDATE relay_runs SET started_epoch=? WHERE id=?", (old, relay_id))
        self.conn.commit()
        digest = daily_digest.build(self.conn, work_root=self.root)
        self.assertEqual(digest["relay"]["runs"], 0)

    def test_approvals_and_loops(self):
        self.site()
        approval_queue.request(self.conn, kind="publish", title="네이버 글", subject="p1", risk="high")
        digest = daily_digest.build(self.conn, work_root=self.root)
        self.assertEqual(digest["approvals"]["pending"], 1)
        self.assertEqual(digest["approvals"]["high_risk"], 1)
        self.assertEqual(digest["approvals"]["items"][0]["title"], "네이버 글")
        self.assertTrue(digest["loops"])
        self.assertEqual(digest["loops"][0]["owner"], "대표")
        self.assertEqual(digest["counts"]["blocked_loops"], 1)

    def test_publish_danggeun_remaining(self):
        for index in range(3):
            publish_queue.enqueue(self.conn, channel="danggeun", title=f"글{index}", case_key=f"c{index}")
        digest = daily_digest.build(self.conn, work_root=self.root)
        self.assertEqual(digest["publish"]["danggeun"]["used"], 3)
        self.assertEqual(digest["publish"]["danggeun"]["remaining"], 2)
        self.assertEqual(digest["counts"]["danggeun_remaining"], 2)

    def test_money_from_saved_reconcile(self):
        data = self.root / "data"
        data.mkdir(exist_ok=True)
        (data / "reconcile.json").write_text(
            json.dumps(
                {
                    "month": "2026-11",
                    "at": "2026-12-11T01:00:00+09:00",
                    "totals": {"billed": 660000, "paid": 300000, "receivable": 360000},
                    "overdue": [
                        {"site": "예시현장A", "partner": "누수나라", "receivable": 360000, "days_open": 51}
                    ],
                    "missing": [{"site": "예시현장B", "partner": "집담", "paid": 0}],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        digest = daily_digest.build(self.conn, work_root=self.root)
        self.assertEqual(digest["money"]["source"], "reconcile")
        self.assertEqual(digest["money"]["receivable"], 360000)
        self.assertEqual(len(digest["money"]["overdue"]), 1)
        self.assertEqual(len(digest["money"]["missing"]), 1)
        self.assertEqual(digest["counts"]["receivable"], 360000)
        self.assertEqual(digest["counts"]["overdue"], 1)

    def test_money_falls_back_to_one_cycle(self):
        self.site()
        digest = daily_digest.build(self.conn, work_root=self.root)
        self.assertEqual(digest["money"]["source"], "one_cycle")
        self.assertIn("예시현장A", digest["money"]["unpaid_sites"])

    def test_billing_file_is_used_when_no_reconcile(self):
        data = self.root / "data"
        data.mkdir(exist_ok=True)
        (data / "billing.json").write_text(
            json.dumps(
                {"missing": [{"partner": "누수나라", "month": "2026-11", "reason": "내역서 없음"}],
                 "unpaid": [{"site": "예시현장A", "reason": "입금 없음"}]},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        digest = daily_digest.build(self.conn, work_root=self.root)
        self.assertEqual(digest["money"]["source"], "billing")
        self.assertEqual(len(digest["money"]["billing_missing"]), 1)

    def test_alerts_included(self):
        db.add_alert(self.conn, kind="error", title="오류 하나", message="m", severity="warning", source="relay")
        digest = daily_digest.build(self.conn, work_root=self.root)
        self.assertEqual(digest["counts"]["alerts"], 1)
        self.assertEqual(digest["alerts"][0]["title"], "오류 하나")


class MarkdownTests(DigestBase):
    def test_markdown_has_all_sections(self):
        self.relay_run()
        self.finish_task("case_draft", "사례 초안")
        self.site()
        approval_queue.request(self.conn, kind="billing", title="정산서 발송", subject="b1")
        publish_queue.enqueue(self.conn, channel="danggeun", title="글", case_key="c1")
        digest = daily_digest.build(self.conn, work_root=self.root)
        text = daily_digest.render_markdown(digest)
        self.assertIn("# 일일 리포트", text)
        for heading in ("## 1. 릴레이", "## 2. 일감", "## 3. 승인 대기", "## 4. 원싸이클 막힌 현장",
                        "## 5. 미수금", "## 6. 게시·당근", "## 7. 알림"):
            self.assertIn(heading, text)
        self.assertIn("사례 초안", text)
        self.assertIn("정산서 발송", text)
        self.assertIn("예시현장A", text)

    def test_markdown_when_empty(self):
        digest = daily_digest.build(self.conn, work_root=self.root)
        text = daily_digest.render_markdown(digest)
        self.assertIn("돈 릴레이가 없습니다", text)
        self.assertIn("열린 알림 없음", text)


class SaveTests(DigestBase):
    def test_save_writes_md_and_json(self):
        result = daily_digest.save(self.conn, work_root=self.root)
        md = Path(result["md"])
        js = Path(result["json"])
        self.assertTrue(md.is_file())
        self.assertTrue(js.is_file())
        self.assertIn("# 일일 리포트", md.read_text(encoding="utf-8"))
        payload = json.loads(js.read_text(encoding="utf-8"))
        self.assertEqual(payload["day"], result["day"])
        self.assertTrue(payload["headline"])
        self.assertEqual(result["digest"]["day"], result["day"])

    def test_save_into_custom_dir(self):
        result = daily_digest.save(self.conn, work_root=self.root, out_dir=self.root / "reports")
        self.assertTrue(Path(result["md"]).is_file())
        self.assertIn("reports", Path(result["md"]).as_posix())

    def test_load_reads_saved(self):
        result = daily_digest.save(self.conn, work_root=self.root, day="2026-12-11")
        loaded = daily_digest.load("2026-12-11", work_root=self.root)
        self.assertEqual(loaded["day"], result["day"])
        self.assertIsNone(daily_digest.load("2020-01-01", work_root=self.root))

    def test_digest_step(self):
        self.relay_run()
        given = {"db_path": str(self.root / "loop_runs.db"), "workdir": str(self.root)}
        result = daily_digest.digest_step({}, given)
        self.assertTrue(result["ok"])
        self.assertTrue(Path(result["report"]).is_file())
        self.assertIn("headline", result)


if __name__ == "__main__":
    unittest.main()
