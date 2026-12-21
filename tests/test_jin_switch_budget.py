import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
import server
from scripts import ai_runner as runner

switch = runner.jin_switch
meter = runner.claude_meter


class SwitchTest(unittest.TestCase):
    def choose(self, outputs):
        def lookup(name):
            return dict(name=name, ready=name in outputs, reason="로그인 필요")
        return switch.choose("codex",lookup, lambda a: outputs[a["name"]],lambda: (0,"paid","",1))

    def test_exhaustion(self):
        c = (1,"","ERROR: You've hit your usage limit. Try again",1)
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

