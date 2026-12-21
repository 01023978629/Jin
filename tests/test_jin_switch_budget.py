import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
import server
from scripts import ai_runner as runner

switch = runner.jin_switch
meter = runner.claude_meter


class SwitchTest(unittest.TestCase):
    ok = (0, "ok", "", 1)
    limit = (1, "", "ERROR: You've hit your usage limit. Try again", 1)

    def choose(self, outputs, first="codex", first_agent=None):
        self.resolved = []
        self.invoked = []
        self.paid = Mock(return_value=(0, "paid", "", 1))

        def lookup(name):
            self.resolved.append(name)
            return dict(name=name, ready=name in outputs, reason=name + " 로그인 필요")

        def invoke(agent):
            self.invoked.append(agent["name"])
            return outputs[agent["name"]]

        return switch.choose(first, lookup, invoke, self.paid, first_agent=first_agent)

    def test_unready_assignment_uses_first_ready_subscription(self):
        agent = dict(ready=False, reason="코덱스3 로그인 안 됨")
        choice = self.choose(dict(claude=self.ok, codex=self.ok), "codex3", agent)
        self.assertEqual(choice, ("claude", self.ok, [], {"codex3": agent["reason"]}))
        self.assertEqual(self.resolved, ["claude"])
        self.assertEqual(self.invoked, ["claude"])
        self.paid.assert_not_called()

    def test_all_unready_returns_original_reason_without_invoking_anyone(self):
        name, result, hits, skipped = self.choose({}, "codex2")
        self.assertEqual((name, result), ("codex2", (126, "", "codex2 로그인 필요", 0)))
        self.assertEqual(self.resolved, ["codex2", "claude", "codex", "codex3"])
        self.assertEqual(skipped, {a: a + " 로그인 필요" for a in self.resolved})
        self.assertEqual((hits, self.invoked), ([], []))
        self.paid.assert_not_called()

    def test_unready_and_exhausted_are_distinct_and_do_not_block_later_accounts(self):
        name, result, hits, skipped = self.choose(dict(claude=self.limit, codex2=self.ok), "codex3")
        self.assertEqual((name, result, hits), ("codex2", self.ok, ["claude"]))
        self.assertEqual(skipped, {"codex3": "codex3 로그인 필요", "codex": "codex 로그인 필요"})
        self.assertEqual(self.invoked, ["claude", "codex2"])
        self.paid.assert_not_called()

    def test_missing_primary_subscription_cannot_unlock_paid_route(self):
        for missing in ("claude", "codex"):
            with self.subTest(missing=missing):
                others = {a: self.limit for a in switch.SUBS if a != missing}
                name, result, hits, skipped = self.choose(others, missing)
                self.assertEqual((name, result), (missing, (126, "", skipped[missing], 0)))
                self.assertEqual(hits, list(others))
                self.assertEqual(self.invoked, hits)
                self.paid.assert_not_called()

    def test_both_primary_limits_still_allow_paid_route_after_skips(self):
        name, result, hits, skipped = self.choose(dict(claude=self.limit, codex=self.limit), "codex3")
        self.assertEqual((name, result, hits), ("claude-api", self.paid.return_value, ["claude", "codex"]))
        self.assertEqual(list(skipped), ["codex3", "codex2"])
        self.paid.assert_called_once_with()

    def test_last_limit_is_not_attributed_to_a_skipped_account(self):
        name, result, hits, skipped = self.choose(dict(codex=self.limit, codex2=self.limit))
        self.assertEqual((name, result, hits), ("codex2", self.limit, ["codex", "codex2"]))
        self.assertEqual(list(skipped), ["claude", "codex3"])
        self.paid.assert_not_called()

    def test_ordinary_error_on_replacement_stops_without_retrying(self):
        error = (1, "", "Network error", 1)
        choice = self.choose(dict(claude=error, codex=self.ok), "codex3")
        self.assertEqual(choice, ("claude", error, [], {"codex3": "codex3 로그인 필요"}))
        self.assertEqual(self.invoked, ["claude"])
        self.paid.assert_not_called()

    def test_exhaustion(self):
        c = self.limit
        a = (1,"You've hit your session limit · resets 5pm","",1)
        self.assertEqual(self.choose(dict(claude=a,codex=c,codex2=c))[0],"claude-api")
        self.assertEqual(self.choose(dict(claude=a,codex=c,codex2=(0,"ok","",1)))[0],"codex2")
        for err in ["Login required","Network error","429 too many requests","invalid API key"]:
            self.assertNotEqual(self.choose(dict(claude=(1,err,"",1),codex=c))[0],"claude-api")
        self.assertFalse(switch.exhausted((0,"You've hit your limit","","")))


class BudgetTest(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.base=Path(t.name)
        p=patch.object(meter,"BASE",self.base)
        p.start()
        self.addCleanup(p.stop)
        now=datetime.now(timezone.utc)
        self.grant=dict(credit=100,balance=100,checked=(now-timedelta(days=1)).isoformat(),expires=(now+timedelta(days=20)).isoformat())
        self.save()

    def save(self):
        (self.base/"grant.json").write_text(json.dumps(self.grant))

    def test_atomic(self):
        def attempt(_):
            try:
                return meter.reserve()
            except PermissionError:
                return None
        with ThreadPoolExecutor(8) as pool:
            ids=list(filter(None,pool.map(attempt,range(50))))
        self.assertEqual(len(ids),meter.CAP//meter.HOLD)
        self.assertTrue(meter.summary()["blocked"])
        self.assertLessEqual(meter.summary()["used"],100)
        meter.settle(ids[0],dict(input_tokens=1,output_tokens=1))
        self.assertTrue(meter.reserve())

    def test_unavailable(self):
        self.grant.update(balance=0)
        self.save()
        self.assertRaises(PermissionError,meter.reserve)
        self.grant.update(balance=101)
        self.save()
        self.assertRaises(ValueError,meter.reserve)
        (self.base/"grant.json").unlink()
        self.assertRaises(OSError,meter.reserve)

    def test_proxy(self):
        data=dict(model=meter.MODEL,max_tokens=90000,stream=True,messages=[],tools=[])
        self.assertEqual(json.loads(runner.jin_api_gate.payload(json.dumps(data)))["max_tokens"],8192)
        data.update(model="not-allowed")
        self.assertRaises(ValueError,runner.jin_api_gate.payload,json.dumps(data))


class QueueTest(unittest.TestCase):
    def test_revision(self):
        with tempfile.TemporaryDirectory() as temp, patch.multiple(server,QUEUE_FILE=Path(temp)/'q.json', RUNTIME_FILE=Path(temp)/'r.json'):
            rows=[dict(repo="Jin",text="one"),dict(repo="Jin",text="two")]
            batch=server.revise_commands(dict(mode="create",team="promo",loop=True,rows=rows))
            self.assertEqual([x["text"] for x in reversed(server.queue_doc()["items"])],["one","two"])
            edits=[dict(id=x["id"],original=x["text"],text=x["text"]+"!") for x in batch]
            server.revise_commands(dict(mode="edit",rows=edits[:1]))
            self.assertRaises(ValueError,server.revise_commands,dict(mode="edit",rows=edits[::-1]))
            self.assertEqual([x["text"] for x in server.queue_doc()["items"]],["two","one!"])
            self.assertRaises(ValueError,server.revise_commands,dict(mode="create",team="promo",loop=True,rows=rows*11))

