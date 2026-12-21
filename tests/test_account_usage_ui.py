"""서버를 띄우지 않고 app.js의 사용량 요약과 상세를 가짜 응답으로 렌더링합니다."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest


NODE = shutil.which("node")
APP = (Path(__file__).resolve().parents[1] / "app.js").read_text(encoding="utf-8")
FUNCTIONS = "\n".join(re.findall(
    r"\n  (function (?:accountUsage\w+|bkAccountUsageSummary|bkRenderAccountUsage)\(.*?\n  \})\n", APP, re.S))


@unittest.skipUnless(NODE, "Node.js 필요")
class AccountUsageUiTest(unittest.TestCase):
    def render(self, **values):
        account = {"provider": "codex", "label": "코덱스1", "source": "log", "liveBusy": True,
                   "checkedAt": "2026-12-21T18:24:00+09:00", "usedPct": 11, "windows": [], **values}
        script = FUNCTIONS + """
        var host = {}, el = () => host, esc = String, claudeCredit = () => '';
        var BK = {accountUsage: {accounts: [%s]}};
        bkRenderAccountUsage();
        console.log(JSON.stringify([bkAccountUsageSummary(), host.innerHTML]));
        """ % json.dumps(account)
        return json.loads(subprocess.check_output([NODE, "-"], input=script, encoding="utf-8", timeout=10))

    def test_pending_log_is_marked_on_top_summary_card_and_detail(self):
        summary, detail = self.render(stale=True)
        self.assertIn("최고 코덱스1 11% · 기록 기준 · 확인 중", summary)
        for html in (summary, detail):
            self.assertIn("기록 기준 · 확인 중 · 12-21 18:24 · 오래됨", html)
        for html in self.render(source="live", liveBusy=False):
            self.assertIn("실시간", html)
            self.assertNotIn("기록 기준 · 확인 중", html)

    def test_unknown_limit_only_shows_previous_numbers_as_history(self):
        previous = {"kind": "secondary", "minutes": 10080, "usedPct": 11,
                    "observedAt": "2026-12-21T18:00:00+09:00", "resetsAt": "2026-12-27T12:34:00+09:00"}
        summary, detail = self.render(limitReached=True, limitWindowUnknown=True, usedPct=None, windows=[previous])
        for html in (summary, detail):
            self.assertIn("한도 닿음(창 모름)", html)
            self.assertIn("재시도 시각 미제공", html)
            self.assertNotIn("100%", html)
            self.assertNotIn("쉬어요", html)
        self.assertNotIn("12-27 12:34", summary)
        self.assertIn("한도 오류 전 마지막 기록", detail)
        self.assertIn("11%", detail)

    def test_retry_time_without_a_matching_window(self):
        for html in self.render(limitReached=True, limitWindowUnknown=True, usedPct=None,
                                limitResetsAt="2026-12-21T22:15:00+09:00"):
            self.assertIn("재시도 12-21 22:15", html)
            self.assertNotIn("한도 오류 전 마지막 기록", html)
