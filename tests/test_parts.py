#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""단계 부품(parts/) — 모르면 모른다고 하고, 덜 된 것을 됐다고 하지 않는지. 자료는 모두 지어낸 것입니다."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

PARTS = Path(__file__).resolve().parent.parent / "parts"
sys.path[:0] = [str(PARTS), str(PARTS / "look"), str(PARTS.parent / "scripts")]

from care import due, next_look, today, workday  # noqa: E402
from chain import chain, said  # noqa: E402
from inside import Inside  # noqa: E402
from keep_code import git, keep  # noqa: E402
from pick import pick  # noqa: E402
from raise_text import raised  # noqa: E402
from stages import STAGES, where  # noqa: E402
from trial import advice, facts  # noqa: E402


class Stages(unittest.TestCase):
    def test_goes_on_only_when_all_done(self):
        self.assertEqual((where({})["stage"], len(where({})["left"])), (1, 3))
        one = dict(code_kept=1, backup_restored=1, site_faults_fixed=1)
        self.assertEqual(where(one)["left"], ["현장웹에서 자료를 잃는 오류 고치기: 1 / 2"])
        one["site_faults_fixed"] = 2
        later = {key: 99 for needs in list(STAGES.values())[1:] for key in needs}
        self.assertEqual([where(f)["stage"] for f in (one, later, {**one, **later})], [2, 1, 5])

    def test_trial_numbers(self):
        self.assertEqual(facts({"count": 30, "of": 32}, {"count": 6, "of": 30}, 6)["used_as_is"], 80)
        self.assertIsNone(facts({"count": 0, "of": 0}, {"count": 0, "of": 0}, 0)["used_as_is"])
        rows = [(0, 0, 0), (1, 2, 0), (2, 10, 0), (7, 10, 0), (9, 10, 0), (9, 10, 3)]
        lines = advice([{"name": "가", "first_look": {"count": c, "of": o},
                         "corrected": {"count": f, "of": o}} for c, o, f in rows])
        for line, word in zip(lines, ("쉬게", "더 맡겨", "바꿔", "지침", "그대로", "지침")):
            self.assertIn(word, line)


@unittest.skipUnless(shutil.which("git"), "git 이 없으면 보관을 해 볼 수 없습니다")
class KeepCode(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.repo = self.home / "코드 폴더"
        self.repo.mkdir()
        git("init", "-q", "-b", "main", cwd=self.repo)
        for number in range(2):
            (self.repo / "a.txt").write_text(str(number))
            git("add", "-A", cwd=self.repo)
            git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x", cwd=self.repo)

    def test_comes_back_and_keeps_fourteen(self):
        shelf, start = self.home / "보관", datetime(2026, 1, 1)
        (self.repo / "b.txt").write_text("x")
        got = keep(self.repo, shelf, start)
        self.assertEqual(got["not_committed"], 1)
        git("clone", "-q", str(shelf / got["file"]), str(self.home / "again"))
        self.assertEqual((self.home / "again" / "a.txt").read_text(), "1")
        (shelf / "코드 폴더-memo.bundle").write_text("x")
        for day in range(1, 16):
            keep(self.repo, shelf, start + timedelta(days=day))
        self.assertEqual(len(list(shelf.glob("*.bundle"))), 14 + 1)
        self.assertTrue((shelf / "코드 폴더-memo.bundle").exists())

    def test_bad_folder_leaves_nothing(self):
        with self.assertRaises(RuntimeError):
            keep(self.home, self.home / "s")
        self.assertEqual(list((self.home / "s").glob("*")), [])


class Chain(unittest.TestCase):
    def test_says_how_much(self):
        self.assertEqual([said(3, 5), said(0, 5), said(None, 5), said(1, 0), said(6, 5)],
                         ["5가지 중 3가지만 됨", "아직", "모름", "하는 중", "모두 됨"])
        # 음수 · 참/거짓은 수로 치지 않고 모른다고 말합니다
        self.assertEqual([said(-1, 5), said(1, -5), said(True, 5), said(5, True)], ["모름"] * 4)
        got = chain({"문의": (1, 1), "견적": (1, 1), "공정": (3, 5)})
        self.assertEqual((got["line"], got["missing"]), ("지금 공정: 5가지 중 3가지만 됨", []))
        got = chain({"문의": (1, 1), "견적": (1, 1), "공정": (5, 5), "내역서": (0, 1), "수금": (2, 5)})
        self.assertEqual(got["missing"], ["내역서"])
        self.assertEqual(chain({})["missing"], [])


class Search(unittest.TestCase):
    def test_two_letters_and_rights(self):
        find = Inside()
        self.addCleanup(find.db.close)
        find.put("가.txt", "거실 화장실 누수로 타일을 철거하고 방수를 다시 함")
        find.put("나.txt", "주방 싱크대 교체. 욕실 줄눈은 회색")
        find.put("다.txt", "3층 누수 아님")

        def names(words, allowed=lambda path: True):
            return {path for path, _ in find.find(words, allowed)}

        self.assertEqual(names("누수"), {"가.txt", "다.txt"})
        self.assertEqual(names("욕실 줄눈"), {"나.txt"})
        self.assertEqual(names("화장품"), set())
        self.assertEqual(names("!!"), set())
        self.assertEqual(names("누수", lambda path: path != "가.txt"), {"다.txt"})
        find.put("가.txt", "바뀐 글")
        find.drop("다.txt")
        self.assertEqual(names("누수"), set())


class Care(unittest.TestCase):
    def test_looks_again_then_stops(self):
        day = date(2026, 12, 25)
        self.assertEqual(workday(date(2026, 12, 26)), date(2026, 12, 28))
        self.assertEqual(next_look("답 없는 견적", day, 0), date(2026, 12, 28))
        items = [dict(id=1, kind="답 없는 견적", since=date(2026, 12, 21), told=0),
                 dict(id=2, kind="안 들어온 돈", since=date(2026, 12, 24), told=0),
                 dict(id=3, kind="고친 AS", since=date(2026, 10, 1), told=1)]
        self.assertEqual([one["id"] for one in today(items, day, lambda item: True)], [1, 3])
        self.assertIn("접을까요", today(items, day, lambda item: True)[1]["line"])
        items[2]["told"] = 2
        self.assertEqual([one["id"] for one in today(items, day, lambda item: True)], [1])
        self.assertEqual(today(items, day, lambda item: False), [])
        self.assertIn("직접", today(items, day, lambda item: None)[0]["line"])

    def test_unknown_kind_and_bad_count_skip_without_crashing(self):
        day = date(2026, 12, 25)
        self.assertIsNone(next_look("모르는 일", day, 0))
        self.assertEqual([next_look("답 없는 견적", day, told) for told in (-1, 3, True)], [None] * 3)
        self.assertEqual(due("모르는 일", day, day), "")
        self.assertEqual(today([dict(id=1, kind="모르는 일", since=day, told=0)], day, lambda item: True), [])


class Pick(unittest.TestCase):
    def test_needs_records(self):
        def row(level, count, of):
            return {"level": level, "first_look": {"count": count, "of": of}}

        self.assertEqual(pick([])[0], "")
        self.assertEqual(pick([row("quick", 9, 9)])[0], "")
        self.assertEqual(pick([row("quick", 9, 10), row("careful", 10, 10)])[0], "quick")
        self.assertEqual(pick([row("quick", 10, 10)], risky=True)[0], "careful")
        self.assertEqual(pick([row("quick", 9, 10)], returned=1)[0], "normal")
        self.assertEqual(pick([], risky=True, returned=5)[0], "best")


class Look(unittest.TestCase):
    def test_text_grows_once(self):
        css = raised("a{font-size:10.5px}b{font-size: 15px}c{font-size:40px}")
        self.assertIn("a{font-size:13.5px}b{font-size: 17px}c{font-size:40px}", css)
        self.assertEqual(raised(css), css)

    def test_new_look_uses_no_tiny_text(self):
        import re
        for name in ("look.css", "styles.css"):
            css = (PARTS.parent / name).read_text(encoding="utf-8")
            self.assertEqual([s for s in re.findall(r"font-size:\s*([\d.]+)px", css) if float(s) < 13], [])
            self.assertEqual(css.count("{"), css.count("}"))

    @unittest.skipUnless(shutil.which("node"), "node 가 없으면 줄자를 그려 볼 수 없습니다")
    def test_tape_says_what_is_missing(self):
        steps = [{"name": "공정", "done": 5, "of": 5}, {"name": "내역서", "done": 0, "of": 1},
                 {"name": "<b>수금", "done": 2, "of": 5}, {"name": "AS", "done": None, "of": None}]
        code = (PARTS.parent / "look.js").read_text(encoding="utf-8")
        code += f"\nprocess.stdout.write(jinTape({json.dumps(steps)}));"
        code += "\nprocess.stdout.write(jinTape([{name:'공정',done:null,of:null},{name:'수금',done:5,of:null}]));"
        out = subprocess.run(["node", "-"], input=code, capture_output=True, text=True,
                             encoding="utf-8", check=True).stdout
        self.assertIn("공정 됨, 내역서 빠짐, &#60;b&#62;수금 하는 중, AS 아직", out)
        self.assertIn('class="gap">내역서', out)
        self.assertIn("공정 모름, 수금 하는 중", out)
        self.assertNotIn('class="gap">공정', out)
        self.assertNotIn("<b>", out)

    @unittest.skipUnless(shutil.which("node"), "node 가 없으면 줄자를 그려 볼 수 없습니다")
    def test_tape_survives_broken_steps(self):
        code = (PARTS.parent / "look.js").read_text(encoding="utf-8")
        code += "\nprocess.stdout.write(jinTape(null) + '|' + jinTape([]) + '|' + jinTape([null, 3]));"
        code += "\nprocess.stdout.write('|' + jinTape([{name:'수금', done:50, of:-3}]));"
        code += "\nprocess.stdout.write('|' + jinTape([{name:null, done:'가', of:'나'}, {name:'공정', done:-2, of:5}]));"
        out = subprocess.run(["node", "-"], input=code, capture_output=True, text=True,
                             encoding="utf-8", check=True).stdout
        self.assertNotIn("undefined", out)
        self.assertNotIn("NaN", out)
        self.assertIn('style="--at:50.0%"', out)          # 음수 of 여도 막대가 뒤로 가지 않습니다
        self.assertIn('style="--at:0.0%"', out)           # 음수 done 은 0 으로 봅니다
        self.assertIn("수금 하는 중", out)

    def test_look_keeps_dark_fixes(self):
        css = (PARTS.parent / "look.css").read_text(encoding="utf-8")
        self.assertIn("env(safe-area-inset-right)", css)   # 휴대폰 아래 메뉴 오른쪽 여백
        for selector in ("env(safe-area-inset-left)", ".pv-tab.active", ".dot.rep",
                         ":root[data-theme=dark] .nowline", ":root[data-theme] :is(.btn-primary,.btn-dark):hover",
                         ".j-btn.go:hover"):
            self.assertIn(selector, css)


@unittest.skipUnless(shutil.which("node"), "node 가 없으면 화면 코드를 돌려 볼 수 없습니다")
class Troubles(unittest.TestCase):
    """늘 떠 있던 띠를 접었으므로, 볼 일이 생겼을 때는 꼭 떠야 합니다."""

    def found(self, setup):
        app = (PARTS.parent / "app.js").read_text(encoding="utf-8")
        start = app.index("function bkTroubles()")
        code = app[start:app.index("function bkRenderSched()", start)]
        code += f"""
var sched = {{enabled: true}}, MODE = 'live', META = {{generatedAt: new Date().toISOString()}};
var ui = {{tab: 'loop'}}, BK = {{state: 'server', doctor: {{summary: {{warn: 2}}}}, accountUsage: {{accounts: [{{label: '클로드', full: false}}]}}}};
function bkSchedDoc() {{ return sched; }}
function accountUsageAtLimit(a) {{ return a.full; }}
{setup}
process.stdout.write(JSON.stringify(bkTroubles()));"""
        out = subprocess.run(["node", "-"], input=code, capture_output=True, text=True,
                             encoding="utf-8", check=True).stdout
        return json.loads(out)

    def test_quiet_when_all_is_well(self):
        self.assertEqual(self.found(""), [])
        self.assertEqual(self.found("BK = {state: 'checking'};"), [])
        old = "META.generatedAt = '2026-01-01T00:00+09:00'; ui.tab = 'manmul';"
        self.assertEqual(self.found(old), [])                    # 만물 현황은 PC 자료를 바로 읽습니다
        self.assertEqual(self.found("BK.doctor = null; BK.accountUsage = null; sched = null;"), [])

    def test_speaks_when_something_is_wrong(self):
        cases = {"BK = {state: 'static'};": "연결되지 않아", "sched.enabled = false;": "꺼져",
                 "META.generatedAt = new Date(Date.now() - 12.5 * 864e5).toISOString();": "12일 전",
                 "BK.doctorFailed = true;": "읽지 못했어요", "BK.doctor.summary = {fail: 3};": "3가지",
                 "BK.accountUsage.accounts[0].full = true;": "클로드 한도",
                 "BK.accountUsage.accounts = [null, {label: '클로드', full: true}];": "클로드 한도"}
        for setup, word in cases.items():
            self.assertEqual(len(self.found(setup)), 1, setup)
            self.assertIn(word, self.found(setup)[0])


if __name__ == "__main__":
    unittest.main()
