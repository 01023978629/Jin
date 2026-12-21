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

    def test_order_during_connection_keeps_its_own_id_without_resubmitting(self):
        self.run_screen("""
        BK.state = 'checking';
        BK.loaded = false;
        S.teams = [{id: 'lead', name: '팀장', usage: 0}];
        render = bkLog = () => {};
        const result = pushOrder('같은 제목', 'lead');
        const task = allTasks(ANCHOR)[0].task;
        const id = S.queue[0].id;
        assert.equal(result.stored, '브라우저 임시 저장');
        assert.equal(task.orderId, id);
        BK.state = 'server';
        await poll([{...order('other', 'failed'), text: '같은 제목', kind: '지시'}]);
        assert.equal(task.status, '진행 중');
        await poll([], {[id]: 'done'});
        assert.equal(task.status, '완료');
        """)

    def test_order_request_includes_step_and_date(self):
        self.run_screen("""
        BK.loaded = false;
        render = () => {};
        S.teams = [{id: 'lead', name: '팀장', usage: 0}];
        let body;
        bkJson = async (path, opts) => {
          if (path === '/api/actions/command') body = JSON.parse(opts.body);
          return {ok: false};
        };
        pushOrder('새 지시', 'lead');
        assert.equal(body.stepDate, ANCHOR);
        assert.equal(body.step, allTasks(ANCHOR)[0].n);
        assert.equal(body.id, allTasks(ANCHOR)[0].task.orderId);
        """)

    def test_phone_fills_missing_older_orders_without_reloading_settings(self):
        self.run_screen("""
        BK.viewOnly = true;
        S.settings.limit = {threshold: 70};
        await poll([]);
        const reads = [];
        bkJson = async (path, opts) => {
          reads.push([path, (opts && opts.method) || 'GET']);
          if (path === '/api/queue') return {ok: true, items: [], truncated: 1, olderStatuses: {old: 'done'}};
          return {ok: true, runtime: {orders: [{...order('old', '진행 중'), step: 3, stepDate: ANCHOR}],
                                     settings: {limit: {threshold: 90}}}};
        };
        await bkLoadQueue();
        await bkLoadQueue();
        assert.deepEqual(reads, [['/api/queue', 'GET'], ['/api/runtime', 'GET'], ['/api/queue', 'GET']]);
        assert.equal(S.settings.limit.threshold, 70);
        assert.deepEqual(statuses(S.queue), {old: '완료'});
        assert.equal(allTasks(ANCHOR)[0].task.status, '완료');
        """)

    def test_legacy_labels_and_server_codes_agree(self):
        self.run_screen("""
        for (const [code, label] of [['queued', '대기'], ['running', '진행 중'], ['failed', '오류'],
                                     ['done', '완료'], ['canceled', '취소'], ['wait_timeout', '대기 시간 초과']]) {
          bkApplyRuntime({orders: [order('code', code), order('local', label), order('label', Q_STATUS[code].label)]});
          assert.deepEqual(statuses(S.queue), {code: label, local: label, label});
        }
        """)

    def test_open_phone_and_pc_follow_new_edited_and_older_orders_and_live_reload(self):
        self.run_screen("""
        bkLoadRoutines = () => {};
        for (const phone of [true, false]) {
          BK.viewOnly = phone;
          S.loops = {};
          S.queue = [];
          S.teams = [{id: 'lead', name: '팀장'}];
          const row = {...order('pc', 'queued'), kind: '지시', step: 2, stepDate: ANCHOR};
          const revision = {...order('batch', 'done'), source: 'revision'};
          await poll([row, revision, {...order('auto', 'running'), kind: '후속', source: 'decision'}]);
          assert.deepEqual(S.queue.map(q => q.id), ['pc', 'batch']);
          assert.equal(allTasks(ANCHOR)[0].n, 2);
          assert.equal(allTasks(ANCHOR)[0].task.status, '대기');
          await poll([{...row, status: 'running', text: '수정한 지시'}]);
          bkApplyRuntime({orders: [row]});
          assert.equal(S.queue[0].title, '수정한 지시');
          assert.deepEqual(teamCurrentTask('lead'), {n: 2, text: '수정한 지시'});
          bkUseLive({demoDate: ANCHOR, loops: {}, teams: S.teams, settings: {}, queue: []});
          await poll([], {pc: 'failed'});
          assert.equal(allTasks(ANCHOR).length, 1);
          assert.equal(allTasks(ANCHOR)[0].task.status, '오류');
          assert.match(nodes.queue.outerHTML, /수정한 지시/);
          assert.equal(teamCurrentTask('lead'), null);
        }
        """)

    def test_initial_read_keeps_only_local_edits_and_flushes_after_queue_refresh(self):
        self.run_screen("""
        const posts = [];
        let timer, reply;
        window.clearTimeout = () => {};
        window.setTimeout = fn => { timer = fn; return 1; };
        render = toast = () => {};
        BK.loaded = false;
        S.teams = [{id: 'lead'}];
        S.settings = {schedule: [{n: 1, start: '01:00', on: true}],
                      limit: {threshold: 70, autoSwitch: true}, pausedTeams: []};
        BK.initialSettings = structuredClone(S.settings);
        bkJson = () => new Promise(resolve => { reply = resolve; });
        const loading = bkLoadRuntime();
        S.settings.schedule[0].on = false;
        S.settings.limit.threshold = 85;
        S.settings.pausedTeams = ['lead'];
        persist();
        document.querySelector = () => null;
        setT3Rule('require_tests_pass', false);
        assert.equal(timer, undefined);
        reply({ok: true, runtime: {orders: [order('a', '진행 중')],
          settings: {schedule: [{n: 1, start: '02:00', on: true}],
                     limit: {threshold: 60, autoSwitch: false}, pausedTeams: []},
          loop_rules: {maxRounds: 4, require_tests_pass: true}}});
        await loading;
        await poll([order('a', 'done')]);
        bkJson = async (path, opts) => {
          posts.push([path, JSON.parse(opts.body)]);
          return {ok: false};
        };
        timer();
        assert.equal(posts.length, 1);
        const [path, payload] = posts[0];
        assert.equal(path, '/api/runtime');
        assert.equal(payload.orders[0].status, 'done');
        assert.deepEqual(payload.settings.schedule, [{n: 1, start: '02:00', on: false}]);
        assert.deepEqual(payload.settings.limit, {threshold: 85, autoSwitch: false});
        assert.deepEqual(payload.settings.pausedTeams, ['lead']);
        assert.deepEqual(payload.loop_rules, {require_tests_pass: false});
        assert.equal(BK.loopRules.maxRounds, 4);
        """)

    def test_user_decision_and_settings_survive_live_refresh_without_an_extra_post(self):
        self.run_screen("""
        const posts = [], timers = [];
        window.clearTimeout = () => {};
        window.setTimeout = fn => timers.push(fn);
        bkLoadRoutines = bkLoadLogs = bkLoadQueue = () => {};
        S.settings.limit = {threshold: 80, autoSwitch: false};
        BK.runtime = {settings: {limit: {threshold: 50}}};
        bkJson = async (path, opts) => {
          const data = JSON.parse(opts.body);
          posts.push([path, data]);
          return {ok: true, entry: data};
        };
        persist();
        bkDecide('a', 'hold', '결정');
        await Promise.resolve();
        bkUseLive({loops: {}, teams: [], settings: {limit: {}}, queue: [],
                   approvals: [{id: 'a', status: 'pending'}]});
        assert.equal(S.approvals[0].status, 'deferred');
        assert.equal(timers.length, 1);
        timers[0]();
        assert.deepEqual(posts.map(p => p[0]), ['/api/actions/decision', '/api/runtime']);
        assert.equal(posts[1][1].settings.limit.threshold, 80);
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
