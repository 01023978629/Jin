"""고정된 gh 응답과 임시 요청 큐만 사용합니다."""
import contextlib
from datetime import datetime
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import install_candidates as tool

PASS = {"status": "COMPLETED", "conclusion": "SUCCESS"}
SECRET = "private-token"
LOCAL = r"Z:\example\private"


def pr(number, **changes):
    return dict({"number": number, "labels": [{"name": "설치후보"}],
                 "headRefOid": "a" * 40, "mergeable": "MERGEABLE",
                 "statusCheckRollup": [PASS, {"state": "SUCCESS"}]}, **changes)


class InstallCandidatesTest(unittest.TestCase):
    def setUp(self):
        stub = patch.object(tool.subprocess, "run")
        self.run = stub.start()
        self.addCleanup(stub.stop)

    def replies(self, *items):
        self.run.side_effect = [subprocess.CompletedProcess([], 0, json.dumps(x).encode(), b"")
                                for x in items]

    def test_sorted_pins_and_dry_run_only(self):
        self.replies([pr(12), pr(2, headRefOid="b" * 40)],
                     {"ok": True, "dryRun": True, "backup": LOCAL, "message": SECRET})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(tool.main(["--json"]), 0)
        doc = json.loads(out.getvalue())
        self.assertNotIn(SECRET, out.getvalue())
        self.assertNotIn("private", out.getvalue())
        expected = ["--pr", "2:" + "b"*40, "--pr", "12:" + "a"*40]
        self.assertEqual(doc["args"], expected)
        self.assertEqual(doc["dryRun"], "통과")
        listing, dry = [call.args[0] for call in self.run.call_args_list]
        self.assertIn("open", listing)
        self.assertIn(tool.JIN_REPO, listing)
        self.assertEqual(dry, (sys.executable, "scripts/install_prs.py", "--json",
                               "--backup-root", str(tool.ROOT.parent), *expected))

    def test_exclusion_reasons(self):
        self.replies([pr(1, labels=[]), pr(2, mergeable="CONFLICTING"),
                      pr(3, statusCheckRollup=[PASS, {"state": "FAILURE"}]),
                      pr(4, statusCheckRollup=[{"status": "IN_PROGRESS"}]),
                      pr(5, statusCheckRollup=[]), pr(6, mergeable="UNKNOWN"),
                      pr(7, headRefOid=LOCAL), pr(8, statusCheckRollup=[
                          {"status": "COMPLETED", "conclusion": "SKIPPED"}])])
        doc = tool.report()
        self.assertFalse(doc["args"])
        self.assertEqual([row["reasons"][0] for row in doc["skipped"]],
                         ["라벨 없음", "충돌", "CI 실패", "CI 대기", "CI 대기",
                          "충돌 확인 대기", "SHA 확인 필요", "CI 실패"])
        self.run.assert_called_once()

    def test_missing_label_guidance_only(self):
        self.replies([pr(3, labels=[])], [[]])
        self.assertIn("만들어", tool.report()["hint"])
        self.assertEqual(self.run.call_count, 2)
        self.assertEqual(self.run.call_args.args[0][:2], ("gh", "api"))
        self.assertNotIn("create", self.run.call_args.args[0])

    def test_unused_label_on_later_page(self):
        self.replies([], [[], [{"name": "설치후보"}]])
        self.assertFalse(tool.report()["hint"])

    def test_failures_do_not_leak_output(self):
        for responses in ([], [[pr(1)]]):
            with self.subTest(responses=responses):
                self.run.side_effect = [subprocess.CompletedProcess([], 0, json.dumps(x).encode())
                                        for x in responses] + [subprocess.CalledProcessError(
                                            1, [LOCAL], output=SECRET, stderr=SECRET)]
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    self.assertEqual(tool.main([]), 1)
                self.assertIn("실패", out.getvalue())
                self.assertNotIn(SECRET, out.getvalue())
                self.assertNotIn(LOCAL, out.getvalue())

    def test_no_install_switch(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            tool.main(["--apply"])
        self.run.assert_not_called()

    def test_notify_once_per_day_and_summary(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(tool, "datetime") as clock:
            base = Path(folder)
            queue = base / "bot" / "data" / "requests"
            queue.mkdir(parents=True)
            self.replies([pr(4)], {"ok": True, "dryRun": True})
            doc = tool.report()

            def send():
                return tool.notify(doc, base / "data", dirs=[base / "bot"])

            clock.now.return_value = datetime(2026, 1, 1, tzinfo=tool.KST)
            self.assertEqual(send(), "큐 등록")
            self.assertEqual(send(), "중복 생략")
            request, = queue.glob("*.json")
            body = json.loads(request.read_text(encoding="utf-8"))
            self.assertEqual(body["cmd"], "notify")
            self.assertEqual(body["args"], {"text": doc["summary"]})
            clock.now.return_value = datetime(2026, 1, 2, tzinfo=tool.KST)
            self.assertEqual(send(), "큐 등록")
            doc["summary"] += " 변경"
            self.assertEqual(send(), "큐 등록")
            self.assertEqual(len(list(queue.glob("*.json"))), 3)
