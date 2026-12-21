"""서버를 띄우지 않고 app.js의 작업 지시 · 팀별 작업 큐에 응답을 순서대로 넣습니다."""
import shutil
import subprocess
import unittest
from pathlib import Path


NODE = shutil.which("node")
APP = (Path(__file__).resolve().parents[1] / "app.js").read_text(encoding="utf-8")
# 시작 직전까지 실제 화면 함수를 쓰고, DOM과 통신만 가짜로 바꿉니다.
SCREEN = """
const assert = require('node:assert/strict');
const nodes = {'queue': {}, 'work-queue': {}, 'nav-badge-team': {}, 'tab-badge-team': {}};
Object.assign(nodes, {sheet: {hidden: true}, 'sheet-panel': {classList: {toggle() {}, remove() {}}},
                     'sheet-body': {}, 'sheet-title': {}, 'sheet-kicker': {style: {}}, 'sheet-foot': {}});
const document = {getElementById: id => nodes[id], addEventListener() {},
                  body: {style: {}}, documentElement: {getAttribute() {}}};
const window = {addEventListener() {}, JIN_MODE: 'live',
                MOCK_STATE: {teams: [], queue: [], loops: {}, outputs: [], settings: {}},
                localStorage: {getItem() {}, setItem() {}}};
""" + APP.split("  /* ── 10. 시작")[0] + """
  BK.state = 'server';
  BK.loaded = true;
  BK.runsAt = Date.now();
  const order = (id, status) => ({id, text: '지시 ' + id, team: 'lead', status, at: '06:00'});
  const statuses = rows => Object.fromEntries(rows.map(row => [row.id, row.status]));
  async function poll(items, olderStatuses = {}) {
    bkJson = async path => {
      assert.equal(path, '/api/queue');
      return {ok: true, items, olderStatuses};
    };
    await bkLoadQueue();
  }
  (async function () {
"""


@unittest.skipUnless(NODE, "Node.js 필요")
class OrderStatusUiTest(unittest.TestCase):
    def run_screen(self, case):
        script = SCREEN + case + "\n  })().catch(e => { console.error(e); process.exitCode = 1; });\n})();"
        result = subprocess.run([NODE, "-"], input=script, encoding="utf-8", capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_pc_and_phone_refresh_visible_rows_and_badges_after_runtime(self):
        self.run_screen("""
        for (const phone of [false, true]) {
          BK.viewOnly = phone;
          BK.queue = {items: []};
          S.queue = [];
          bkApplyRuntime({orders: [order('a', '진행 중'), order('b', '진행 중')]});
          nodes.queue.outerHTML = queueCard();
          renderBadges();
          await poll([order('a', 'done'), order('b', 'failed')]);
          for (const html of [nodes['work-queue'].innerHTML, VIEWS.loop()]) {
            assert.match(html, />완료</);
            assert.match(html, />실패</);
          }
          const team = nodes.queue.outerHTML;
          assert.doesNotMatch(team, />진행 중</);
          assert.match(team, />완료</);
          assert.match(team, />오류</);
          assert.match(team, /2건 · 오류 1건/);
          assert.equal(nodes['nav-badge-team'].textContent, '1');
          assert.equal(nodes['tab-badge-team'].textContent, '1');
          assert.equal(teamDoneCount(ANCHOR, 'lead'), 1);
          assert.deepEqual(teamToday('lead').map(x => x.text), ['지시 a']);
          assert.deepEqual(statuses(bkRuntimePayload().orders), {a: 'done', b: 'failed'});
        }
        """)

    def test_queue_before_runtime_wins_over_browser_copy_and_stale_runtime(self):
        self.run_screen("""
        S.queue = [{id: 'a', origin: 'rep', status: '진행 중'}, {id: 'local', status: '대기'}];
        await poll([order('a', 'done'), order('b', 'failed')]);
        bkApplyRuntime({orders: [order('a', 'queued'), order('b', '진행 중')]});
        assert.deepEqual(statuses(S.queue), {a: '완료', b: '오류', local: '대기'});
        assert.deepEqual(statuses(bkRuntimePayload().orders), {a: 'done', b: 'failed'});
        assert.match(queueCard(), /3건 · 오류 1건/);
        """)

    def test_refresh_is_read_only_and_only_pc_can_post_the_actual_status(self):
        self.run_screen("""
        const timers = [], posts = [];
        window.clearTimeout = () => {};
        window.setTimeout = fn => timers.push(fn);
        render = () => { nodes.queue.outerHTML = queueCard(); };
        S.queue = [{id: 'a', origin: 'rep', status: '진행 중'}];
        bkJson = async () => ({ok: true, runtime: {orders: [order('a', 'done')]}});
        await bkLoadRuntime();
        assert.match(nodes.queue.outerHTML, />완료</);
        await poll([order('a', 'failed')]);
        assert.equal(timers.length, 0);
        bkJson = async (path, opts) => {
          posts.push([path, opts.method, JSON.parse(opts.body).orders[0].status]);
          return {ok: false};
        };
        bkPushNow();
        BK.viewOnly = true;
        bkPushNow();
        assert.deepEqual(posts, [['/api/runtime', 'POST', 'failed']]);
        """)

    def test_retry_waits_for_server_queue_instead_of_assuming_running(self):
        self.run_screen("""
        bkApplyRuntime({orders: [order('a', 'failed')]});
        let request, reply;
        toast = bkLoadLogs = bkLoadQueue = () => {};
        bkJson = (path, opts) => {
          request = [path, opts.method];
          return new Promise(resolve => { reply = resolve; });
        };
        retryQueue('a');
        assert.deepEqual(request, ['/api/actions/command/a/retry', 'POST']);
        assert.equal(S.queue[0].status, '오류');
        reply({ok: true, items: [order('a', 'queued')]});
        await Promise.resolve();
        assert.equal(S.queue[0].status, '대기');
        assert.equal(bkRuntimePayload().orders[0].status, 'queued');
        """)

    def test_queued_is_waiting_and_later_polls_replace_running_even_outside_first_40(self):
        self.run_screen("""
        bkApplyRuntime({orders: [order('a', 'queued')]});
        assert.match(queueCard(), />대기</);
        for (const [code, label] of [['running', '진행 중'], ['done', '완료'], ['queued', '대기'],
                                     ['canceled', '취소'], ['wait_timeout', '대기 시간 초과']]) {
          await poll([], {a: code});
          assert.ok(nodes.queue.outerHTML.includes('>' + label + '<'), code);
          assert.equal(bkRuntimePayload().orders[0].status, code);
        }
        """)

    def test_submitted_order_follows_queue_in_team_card_and_search_without_double_counting(self):
        self.run_screen("""
        BK.loaded = false;
        render = () => {};
        bkQueueCommand = () => {};
        const team = {id: 'lead', name: '팀장', who: '담당자', usage: 0};
        S.teams = [team];
        pushOrder('새 지시', 'lead');
        const id = S.queue[0].id;
        assert.equal(S.queue[0].status, '대기');
        assert.equal(teamCurrentTask('lead'), null);
        nodes['team-grid'] = {};
        await poll([order(id, 'running')]);
        assert.match(nodes['team-grid'].innerHTML, /새 지시/);
        openTaskSheet(ANCHOR, 1, 0);
        assert.match(sheetBody.innerHTML, />진행 중</);
        sheetBody.scrollTop = 50;
        for (const [code, label, count] of [['done', '완료', 1], ['failed', '오류', 0]]) {
          await poll([order(id, code)]);
          assert.ok(sheetBody.innerHTML.includes('>' + label + '<'));
          assert.equal(sheetBody.scrollTop, 50);
          assert.doesNotMatch(nodes['team-grid'].innerHTML, /새 지시/);
          assert.ok(paletteData().find(x => x.label === '새 지시').meta.endsWith(label));
          assert.equal(teamDoneCount(ANCHOR, 'lead'), count);
          assert.equal(teamToday('lead').length, count);
        }
        openTeamSheet('lead');
        await poll([order(id, 'running')]);
        assert.match(sheetBody.innerHTML, /새 지시/);
        await poll([order(id, 'failed')]);
        assert.doesNotMatch(sheetBody.innerHTML, /새 지시/);
        """)

    def test_old_step_copy_without_id_does_not_guess_by_title(self):
        self.run_screen("""
        const tasks = ensureLoop(ANCHOR).steps[0].tasks;
        tasks.push({t: '같은 지시', team: 'lead', status: '진행 중', added: true});
        tasks.push({t: '다른 기록', team: 'field', status: '진행 중'});
        bkApplyRuntime({orders: ['a', 'b'].map(id => ({...order(id, '진행 중'), text: '같은 지시'}))});
        await poll([order('a', 'done'), order('b', 'failed')]);
        assert.equal(tasks[0].status, '상태 미확인');
        assert.equal(tasks[1].status, '진행 중');
        assert.equal(teamCurrentTask('lead'), null);
        assert.deepEqual(statuses(S.queue), {a: '완료', b: '오류'});
        """)
