/* ==========================================================================
   만물인테리어 24시 AI 운영 허브 — UI-First v5
   app.js · 일별 루프(Daily Loop) × AI 팀 체계(Team System) · AI 운영만 봅니다

   구조
   1. 상태 로드/저장 (data/mock-state.js → localStorage)
   2. 공통 유틸 (날짜 · 포맷 · 아이콘 · 토스트 · 클립보드)
   3. 계산 (단계 상태 · 팀별 처리 · 승인 대기 · 주간 흐름)
   4. 탭별 렌더 (일별 루프 / AI 팀 체계 / 팀 결과·승인함 / 루프 규칙·설정)
   5. 시트 (태스크 상세 · 팀원 상세 · 승인 · PR · 실행 상세)
   6. 동작 (실행 · 재시도 · 승인 · 배정 · 설정)
   ========================================================================== */

(function () {
  'use strict';

  var TABS = ['loop', 'team', 'outputs', 'rooms', 'settings', 'manmul', 'office'];
  var STORAGE_BASE = 'manmul-jin.v5';          /* v5 초기 통합 키 — 모드가 섞여 저장되던 자리 */
  var MODE_KEY = 'manmul-jin.mode';
  var MODE = window.JIN_MODE === 'live' ? 'live' : 'demo';
  /* 저장은 모드별로 완전히 분리: manmul-jin.v5.live / manmul-jin.v5.demo
     데모에서 만진 체크·승인이 LIVE 저장을 덮거나, LIVE 값이 데모를 지우지 않습니다.
     (boot.js 가 window.JIN_STORAGE_KEY 를 정해 두면 그것을 먼저 씁니다) */
  var STORAGE_KEY = window.JIN_STORAGE_KEY || (STORAGE_BASE + '.' + MODE);
  var META = window.JIN_META || {};
  var BOOT = window.JIN_BOOT || { error: '' };
  var DEMO = JSON.parse(JSON.stringify(window.MOCK_STATE || {}));
  var BASE_SIG = baseSig(DEMO);                /* 지금 화면이 바탕으로 삼은 데이터 파일의 도장 */
  upgradeTeams(DEMO);
  var ANCHOR = DEMO.demoDate || '2026-12-12';
  var DOW = ['일', '월', '화', '수', '목', '금', '토'];
  var DOW_FULL = ['일요일', '월요일', '화요일', '수요일', '목요일', '금요일', '토요일'];

  var TAB_META = {
    manmul: { title: '만물 업무 현황', eyebrow: '현장 · 계약 · 홍보 · AI 운영' },
    loop: { title: '일별 루프', eyebrow: '하루 24시간 · 5단계 순환' },
    team: { title: 'AI 팀 체계', eyebrow: '대표 결정 → 총괄 팀장 → 실무 팀' },
    outputs: { title: '팀 결과 · 승인함', eyebrow: '팀이 만들어 낸 결과와 대표님 결정' },
    rooms: { title: '작업방 · 칸반', eyebrow: '에이전트 단계 · 단계마다 승인 · 수신함(파일 · MCP)' },
    office: { title: 'AI 비서실', eyebrow: '총괄 브리핑 · A~F팀 할 일 · 협업 담당자 분담' },
    settings: { title: '루프 규칙 · 설정', eyebrow: '시간표 · 한도 · 연결 · 권한' }
  };

  var STATUS_TONE = { '완료': 'done', '진행 중': 'live', '대기': 'idle', '승인 필요': 'wait', '오류': 'error', '꺼짐': 'off', '보류': 'hold' };
  var OUT_LABEL = { pending: '승인 대기', working: '진행 중', done: '완료', held: '보류' };
  var OUT_TONE = { pending: 'wait', working: 'live', done: 'done', held: 'hold' };
  var TYPE_META = {
    pr: { icon: 'branch', label: '깃허브 PR' },
    file: { icon: 'doc', label: '자료 정리' }
  };
  var TYPE_FALLBACK = { icon: 'doc', label: '결과' };
  function typeMeta(type) { return TYPE_META[type] || TYPE_FALLBACK; }

  /* v5.5 — 실행 유형 · 대상 저장소 · 실행 모드 */
  var ORDER_KINDS = [
    { id: 'auto', label: '자동', hint: '문장을 읽고 알맞은 실행기를 고릅니다' },
    { id: 'coding', label: '💻 코딩·테스트', hint: '선택한 저장소에서 CLI 실행 또는 git · 문법 · 테스트를 실제로 돌립니다' },
    { id: 'sync', label: '🔄 동기화', hint: '원천 수집 → data/live-state.json 생성을 실제로 돌립니다' },
    { id: 'doctor', label: '🩺 PC 진단', hint: '이 PC의 Python · Git · CLI · 저장소 · 포트를 점검합니다' }
  ];
  var ORDER_REPOS = ['Jin', 'manmool', 'hyeonjang'];
  var KIND_LABEL = { auto: '자동', coding: '💻 코딩·테스트', sync: '🔄 동기화',
    doctor: '🩺 PC 진단', cli: 'CLI 점검', 'dry-run': '일반 지시', error: '오류' };
  var RUN_MODE_LABEL = { 'live-cli': 'live-cli', 'local-check': 'local-check',
    'dry-run': 'dry-run', 'live-sync': '동기화', 'sync-fallback': '동기화 폴백', 'cli-check': 'CLI 점검',
    't3-loop': 'T3 루프', error: '오류' };

  /* v5.6 — T3 라운드 검증 루프 · 라이트/다크 모드 */
  var THEME_KEY = 'manmul-jin.theme';
  var LOOP_RULE_KEYS = ['require_tests_pass', 'require_zero_issues', 'stop_on_no_progress', 'ask_before_commit_pr'];
  var LOOP_RULES_DEFAULT = { require_tests_pass: true, require_zero_issues: true,
    stop_on_no_progress: true, ask_before_commit_pr: true, maxRounds: 3 };
  var LOOP_RULE_META = [
    { key: 'require_tests_pass', label: '테스트가 성공해야 통과', desc: 'py_compile · unittest 를 실제로 돌려 통과한 라운드만 통과로 봅니다' },
    { key: 'require_zero_issues', label: '고칠 점이 0건이어야 통과', desc: '문법 · JSON · JS · 테스트 실패를 모아 0건일 때만 통과' },
    { key: 'stop_on_no_progress', label: '고칠 점이 줄지 않으면 멈추기', desc: '지난 라운드보다 줄지 않으면 반복하지 않고 안전하게 멈춥니다' },
    { key: 'ask_before_commit_pr', label: '커밋과 PR은 나에게 먼저 묻기', desc: '통과해도 자동으로 올리지 않고 승인 대기로 넘깁니다' }
  ];
  var LOOP_STATUS_LABEL = { passed: '통과', pending_approval: '통과 · 승인 대기',
    stopped_no_progress: '안전 중단 · 진전 없음', stopped_max_rounds: '중단 · 최대 라운드',
    stopped_canceled: '중단 · 취소', stopped_no_repo: '중단 · 저장소 없음', stopped: '중단', running: '진행 중' };

  var ui = {
    tab: 'loop',
    date: ANCHOR,
    teamFilter: 'all',
    outFilter: 'all',
    resetArmed: false,
    palette: 0,      /* 커맨드 팔레트 선택 인덱스 */
    paletteQuery: '',
    orderKind: 'auto',   /* 24시 AI 지시 실행 유형 */
    orderRepo: 'Jin',    /* 코딩 대상 저장소 */
    aiKind: 'auto',      /* 지시 모달 실행 유형 */
    aiRepo: 'Jin',
    theme: 'light',      /* v5.6 라이트 / 다크 */
    loop: { enabled: true, rounds: 3 },   /* v5.6 T3 라운드 루프 */
    loopRound: 0         /* 실행 상세에서 보고 있는 라운드 */
  };

  var S = loadState();

  /* v5.6 — 저장된 테마와 T3 루프 선택을 먼저 되살립니다 */
  ui.theme = readTheme();
  if (S.settings && S.settings.loop) {
    ui.loop.enabled = S.settings.loop.enabled !== false;
    var savedRounds = Number(S.settings.loop.rounds);
    ui.loop.rounds = Math.max(1, Math.min(5, isNaN(savedRounds) ? 3 : savedRounds));
  }

  /* ── 1. 상태 ─────────────────────────────────────────────────────── */
  function readSaved(key) {
    try {
      var raw = window.localStorage.getItem(key);
      if (!raw) return null;
      var saved = JSON.parse(raw);
      /* v6 — AI 운영만 남기면서 저장 형식이 바뀌어 예전(v5) 저장값은 버립니다 */
      if (!saved || saved.v !== 6 || !saved.state) return null;
      return saved;
    } catch (e) { return null; }
  }

  /* 원본 도장을 계산한 뒤 화면 사본만 보완합니다. 이전 LIVE와 브라우저 저장본 모두 적용합니다. */
  function upgradeTeams(state) {
    var defaults = window.JIN_TEAM_DEFAULTS;
    if (!defaults || !Array.isArray(state.teams)) return;
    var teams = state.teams;
    var publish = teams.find(function (t) { return t.id === 'publish'; });
    ['review', 'meta'].forEach(function (id) {
      if (teams.some(function (t) { return t.id === id; })) return;
      var team = defaults.find(function (t) { return t.id === id; });
      if (team) teams.splice(publish ? teams.indexOf(publish) : teams.length, 0, JSON.parse(JSON.stringify(team)));
    });
    var oldShift = {
      lead: '한도 70%에서 코덱스1·2 사이를 오가며 남은 일을 인계받습니다',
      promo: '70%에서 총괄(클로드)로 교대 · 매일 00:00 리셋',
      field: '70%에서 총괄(클로드)로 교대 · 매일 00:00 리셋'
    };
    teams.forEach(function (team) {
      if (oldShift[team.id] && team.shift === oldShift[team.id]) {
        team.shift = defaults.find(function (t) { return t.id === team.id; }).shift;
      }
    });
    var current = defaults.find(function (t) { return t.id === 'publish'; });
    if (publish && (!publish.who || publish.who === '피클')) {
      publish.who = current.who;
      if (!publish.desc || publish.desc === '하루 실행 기록을 모아 마감 점검을 하고 다음 날 예약을 챙깁니다. 바깥으로 게시하거나 보내는 일은 하지 않습니다.') {
        publish.desc = current.desc;
      }
    }
    (state.queue || []).forEach(function (item) {
      if (item.team === 'publish' && item.status === '대기' && item.who === '피클') item.who = current.who;
    });
  }

  function loadState() {
    var base = JSON.parse(JSON.stringify(DEMO));
    try {
      var saved = readSaved(STORAGE_KEY);
      /* 예전 통합 키(manmul-jin.v5)에 남은 같은 모드 저장값은 한 번만 옮겨 옵니다.
         다른 모드 값이면 건드리지 않습니다 (그 모드로 열 때 옮겨집니다). */
      if (!saved) {
        var legacy = readSaved(STORAGE_BASE);
        if (legacy && legacy.mode === MODE) saved = legacy;
      }
      if (!saved) return base;
      /* 저장값은 같은 모드일 때만 씁니다 (LIVE 저장값이 데모 화면을 덮지 않도록) */
      if (saved.mode && saved.mode !== MODE) return base;
      if (!saved.state.loops || !saved.state.teams) return base;
      var st = saved.state;
      /* LIVE 파일이 저장해 둔 것과 달라졌으면(서버가 그사이 새로 모았을 때) 새 파일을 씁니다.
         전에는 저장본이 늘 먼저라, 머리글의 동기화 시각만 새것이고 본문은 예전 데이터로 남았습니다.
         대표님이 이 화면에서 바꿔 둔 것(시간표 · 알림 · 일시정지 · 내린 지시)은 이어 붙입니다. */
      if (MODE === 'live' && saved.base !== BASE_SIG) st = carryOwn(st, base);
      upgradeTeams(st);
      delete st.routines;
      if (base.routines) st.routines = base.routines;
      if (saved.ui) {
        if (TABS.indexOf(saved.ui.tab) >= 0) ui.tab = saved.ui.tab;
        if (st.loops[saved.ui.date]) ui.date = saved.ui.date;
      }
      return st;
    } catch (e) { return base; }
  }

  /* 데이터 파일의 도장 — 길이와 간단한 해시. 저장본이 어느 파일을 바탕으로 했는지 가려냅니다
     (generatedAt 은 분 단위라 같은 분에 두 번 만든 파일을 구분하지 못합니다). */
  function baseSig(obj) {
    var s = '';
    try { s = JSON.stringify(obj) || ''; } catch (e) { s = ''; }
    var h = 5381;
    for (var i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) | 0;
    return s.length + '.' + (h >>> 0).toString(36);
  }

  /* LIVE 를 새 파일로 바꿀 때 이어 붙이는 것 — 대표님이 이 화면에서 직접 바꾼 값과 내린 지시.
     새 파일에는 기본값만 들어 있어, 그냥 덮으면 시간표 · 알림 · 일시정지가 처음으로 돌아가고 내린 지시가 사라집니다.
     루프 · 팀 · 결과물은 새 파일 것을 그대로 씁니다. (서버가 붙어 있으면 서버에 남은 값이 이 위에 한 번 더 덮입니다) */
  function carryOwn(prev, next) {
    if (!prev || !next) return next;
    var ps = prev.settings || {};
    var ns = next.settings || (next.settings = {});
    if (typeof ps.weekStrip === 'boolean') ns.weekStrip = ps.weekStrip;
    if (ps.notify) ns.notify = { start: !!ps.notify.start, approve: !!ps.notify.approve };
    if (ps.loop) ns.loop = { enabled: ps.loop.enabled !== false, rounds: ps.loop.rounds };
    if (ps.loopRules) ns.loopRules = JSON.parse(JSON.stringify(ps.loopRules));
    (ps.schedule || []).forEach(function (row) {
      var t = (ns.schedule || []).filter(function (x) { return x.n === row.n; })[0];
      if (!t || !row) return;
      if (row.start) t.start = row.start;
      if (typeof row.on === 'boolean') t.on = row.on;
    });
    (ps.autonomy || []).forEach(function (row) {
      var t = (ns.autonomy || []).filter(function (x) { return x.id === row.id; })[0];
      if (t && row.mode) t.mode = row.mode;
    });
    if (ps.limit && ns.limit) {
      if (typeof ps.limit.threshold === 'number') ns.limit.threshold = ps.limit.threshold;
      if (typeof ps.limit.autoSwitch === 'boolean') ns.limit.autoSwitch = ps.limit.autoSwitch;
    }
    if (Array.isArray(ps.pausedTeams)) {
      var known = (next.teams || []).map(function (x) { return x.id; });
      ns.pausedTeams = ps.pausedTeams.filter(function (x) { return known.indexOf(x) >= 0; });
    }
    var have = {};
    (next.queue || []).forEach(function (q) { if (q) have[q.id] = 1; });
    var mine = (prev.queue || []).filter(function (q) { return q && q.origin === 'rep' && !have[q.id]; });
    next.queue = mine.concat(next.queue || []);
    var seen = {};
    next.shifts = (prev.shifts || []).concat(next.shifts || []).filter(function (s) {
      if (!s) return false;
      var k = s.at + '|' + s.text;
      if (seen[k]) return false;
      seen[k] = 1;
      return true;
    }).slice(0, 14);
    return next;
  }

  function persist() {
    try {
      var state = Object.assign({}, S);
      delete state.routines;
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify({
        v: 6,
        mode: MODE,
        base: BASE_SIG,
        state: state,
        ui: { tab: ui.tab, date: ui.date }
      }));
    } catch (e) { /* 시크릿 모드·file:// 제한이면 저장은 건너뜀 */ }
    /* 서버(server.py)가 붙어 있으면 같은 상태를 data/runtime-state.json 에도 남깁니다.
       없으면 그냥 localStorage 에만 남습니다 (정적 미리보기). */
    bkPushRuntime();
  }

  /* ── 2. 유틸 ─────────────────────────────────────────────────────── */
  function el(id) { return document.getElementById(id); }

  /* ── v5.6 테마 (라이트 / 다크) ───────────────────────────────────── */
  function readTheme() {
    try {
      var saved = window.localStorage.getItem(THEME_KEY);
      if (saved === 'dark' || saved === 'light') return saved;
    } catch (e) { /* 저장 막힌 환경 */ }
    var attr = document.documentElement.getAttribute('data-theme');
    return attr === 'dark' ? 'dark' : 'light';
  }

  function applyTheme(t, opts) {
    var next = t === 'dark' ? 'dark' : 'light';
    ui.theme = next;
    document.documentElement.setAttribute('data-theme', next);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', next === 'dark' ? '#0a111c' : '#eef1f6');
    var btn = el('theme-btn');
    if (btn) {
      btn.setAttribute('aria-pressed', next === 'dark' ? 'true' : 'false');
      btn.setAttribute('aria-label', next === 'dark' ? '라이트 모드로 바꾸기' : '다크 모드로 바꾸기');
      btn.title = next === 'dark' ? '지금 다크 모드 — 누르면 라이트' : '지금 라이트 모드 — 누르면 다크';
    }
    var lab = el('theme-label');
    if (lab) lab.textContent = next === 'dark' ? '라이트' : '다크';
    if (!(opts && opts.keep)) {
      try { window.localStorage.setItem(THEME_KEY, next); } catch (e) { /* 제한 환경 */ }
    }
    return next;
  }

  function toggleTheme() {
    var next = ui.theme === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    /* 서버가 붙어 있으면 /api/runtime 에도 남겨 다른 브라우저에서도 같은 모드로 뜨게 합니다
       (휴대폰 보기에서는 서버에 쓰지 않고 그 휴대폰에만 남깁니다) */
    if (viewOnly()) {
      toast(next === 'dark' ? '다크 모드로 바꿨어요 — 이 휴대폰에만 저장됩니다' : '라이트 모드로 바꿨어요 — 이 휴대폰에만 저장됩니다');
      return;
    }
    if (BK.state === 'server' && BK.loaded) {
      bkJson('/api/runtime', { method: 'POST', body: JSON.stringify({ ui: { theme: next } }) })
        .catch(function () { /* 저장은 다음 변화에서 다시 시도 */ });
    }
    toast(next === 'dark' ? '다크 모드로 바꿨어요 — 이 브라우저와 서버에 저장됩니다'
      : '라이트 모드로 바꿨어요 — 이 브라우저와 서버에 저장됩니다');
  }

  /* ── v5.6 T3 라운드 루프 도우미 ──────────────────────────────── */
  function loopRules() {
    var base = (BK.state === 'server' && BK.loopRules) ? BK.loopRules : (S.settings.loopRules || {});
    var out = {};
    LOOP_RULE_KEYS.forEach(function (k) {
      out[k] = base[k] === undefined ? LOOP_RULES_DEFAULT[k] : !!base[k];
    });
    var n = Number(base.maxRounds || (ui.loop && ui.loop.rounds) || 3);
    out.maxRounds = Math.max(1, Math.min(5, isNaN(n) ? 3 : n));
    return out;
  }

  function loopSavedText() {
    if (BK.state === 'server') {
      return '<span class="t3-saved ok" id="t3-saved">' + icon('check') +
        '<span>✓ 서버 저장됨 · data/runtime-state.json</span></span>';
    }
    return '<span class="t3-saved local" id="t3-saved">' + icon('cloud') +
      '<span>브라우저 임시 저장 · server.py 를 켜면 서버에 남습니다</span></span>';
  }

  function setLoopSaved(kind, text) {
    var box = el('t3-saved');
    if (!box) return;
    box.className = 't3-saved ' + (kind === true ? 'ok' : kind === 'local' ? 'local' : 'local');
    box.innerHTML = icon(kind === true ? 'check' : 'cloud') + '<span>' + esc(text) + '</span>';
  }

  /* 규칙 하나를 바꾸면 바로 저장하고, 저장된 곳을 화면에 표시합니다. */
  function saveLoopRules(patch, okMsg) {
    var merged = loopRules();
    Object.keys(patch || {}).forEach(function (k) { merged[k] = patch[k]; });
    if (!S.settings.loopRules) S.settings.loopRules = {};
    S.settings.loopRules = merged;
    if (patch && patch.maxRounds) ui.loop.rounds = merged.maxRounds;
    if (BK.state === 'server' && BK.loaded) {
      setLoopSaved('local', '서버에 저장하는 중…');
      bkJson('/api/runtime', { method: 'POST', body: JSON.stringify({ loop_rules: merged }) }).then(function (doc) {
        if (doc && doc.ok) {
          BK.loopRules = (doc.runtime && doc.runtime.loop_rules) || merged;
          setLoopSaved(true, '✓ 서버 저장됨 · data/runtime-state.json');
          if (okMsg) toast(okMsg);
        } else {
          setLoopSaved('local', '서버에 저장하지 못했습니다 — 잠시 뒤 다시 눌러 주세요');
        }
      }).catch(function () {
        setLoopSaved('local', '서버에 연결하지 못했습니다 — 브라우저에만 남았습니다');
      });
    } else {
      persist();
      setLoopSaved('local', '브라우저 임시 저장 · server.py 를 켜면 서버에 남습니다');
      if (okMsg) toast(okMsg + ' · 브라우저 임시 저장');
    }
  }

  function loopHintText() {
    if (!ui.loop.enabled) return '한 번만 만들고 검토합니다 (라운드 루프 끔)';
    return '만들기 → 검토하기 → 판정 · 통과할 때까지 최대 ' + ui.loop.rounds + '라운드';
  }

  function syncLoopDom(scope) {
    var p = scope === 'ai' ? 'ai' : 'order';
    var row = el(p + '-loop');
    if (row) row.classList.toggle('is-off', !ui.loop.enabled);
    var sw = el(p + '-loop-switch');
    if (sw) sw.setAttribute('aria-checked', ui.loop.enabled ? 'true' : 'false');
    var hint = el(p + '-loop-hint');
    if (hint) hint.textContent = loopHintText();
    var num = el(p + '-rounds');
    if (num) num.textContent = String(ui.loop.rounds);
    var minus = el(p + '-rounds-minus');
    if (minus) minus.disabled = ui.loop.rounds <= 1;
    var plus = el(p + '-rounds-plus');
    if (plus) plus.disabled = ui.loop.rounds >= 5;
  }

  function rememberLoopChoice() {
    S.settings.loop = { enabled: !!ui.loop.enabled, rounds: ui.loop.rounds };
    persist();
  }

  function setLoopEnabled(on, scope) {
    ui.loop.enabled = !!on;
    syncLoopDom(scope);
    rememberLoopChoice();
    toast(ui.loop.enabled
      ? 'T3 라운드 루프 켬 — 최대 ' + ui.loop.rounds + '라운드 돌립니다'
      : 'T3 라운드 루프 끔 — 한 번만 만들고 검토합니다');
  }

  function bumpLoopRounds(delta) {
    var n = Math.max(1, Math.min(5, (Number(ui.loop.rounds) || 3) + Number(delta || 0)));
    if (n === ui.loop.rounds) return;
    ui.loop.rounds = n;
    ['order', 'ai'].forEach(syncLoopDom);
    var t3 = el('t3-rounds');
    if (t3) t3.textContent = String(n);
    rememberLoopChoice();
    saveLoopRules({ maxRounds: n }, '최대 라운드를 ' + n + '라운드로 바꿨어요');
  }

  function setT3Rule(key, on) {
    if (LOOP_RULE_KEYS.indexOf(key) < 0) return;
    var rules = loopRules();
    rules[key] = !!on;
    var label = (LOOP_RULE_META.filter(function (m) { return m.key === key; })[0] || {}).label || key;
    /* 누른 즉시 화면에 반영 (서버 응답을 기다리지 않음) */
    var btn = document.querySelector('.t3-rule[data-key="' + key + '"]');
    if (btn) {
      btn.setAttribute('aria-checked', on ? 'true' : 'false');
      var tag = btn.querySelector('.t3-tag');
      if (tag) tag.textContent = on ? '켜짐' : '꺼짐';
    }
    saveLoopRules(rules, label + ' — ' + (on ? '켜짐' : '꺼짐'));
  }

  function t3RuleRows() {
    var lr = loopRules();
    return LOOP_RULE_META.map(function (m) {
      var on = !!lr[m.key];
      return '<button type="button" class="t3-rule" role="checkbox" aria-checked="' + (on ? 'true' : 'false') +
        '" data-act="t3-rule" data-key="' + esc(m.key) + '">' +
        '<span class="t3-box">' + icon('check') + '</span>' +
        '<span class="t3-body"><b>' + esc(m.label) + '</b><small>' + esc(m.desc) + '</small></span>' +
        '<span class="t3-tag">' + (on ? '켜짐' : '꺼짐') + '</span></button>';
    }).join('');
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function icon(name, cls) {
    return '<svg class="' + (cls || '') + '" aria-hidden="true" focusable="false"><use href="#i-' + name + '"/></svg>';
  }

  function won(n) { return (Number(n) || 0).toLocaleString('ko-KR') + '원'; }

  function parseDate(s) {
    var p = String(s).split('-');
    return new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
  }
  function iso(d) {
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function addDays(s, n) {
    var d = parseDate(s);
    d.setDate(d.getDate() + n);
    return iso(d);
  }
  /* 받침에 맞는 조사 — josa('코덱스1', '을', '를') → '코덱스1을'. 한글 · 숫자로 끝나지 않으면 '을(를)' 꼴로 둡니다. */
  function josa(word, withFinal, withoutFinal) {
    word = String(word == null ? '' : word);
    var last = word.trim().slice(-1);
    var code = last.charCodeAt(0);
    var fin;
    if (code >= 0xAC00 && code <= 0xD7A3) fin = (code - 0xAC00) % 28 !== 0;
    else if (/[0-9]/.test(last)) fin = '013678'.indexOf(last) >= 0;
    else return word + ' ' + withFinal + '(' + withoutFinal + ')';
    return word + (fin ? withFinal : withoutFinal);
  }
  function mdLabel(s) {
    var d = parseDate(s);
    return (d.getMonth() + 1) + '/' + d.getDate();
  }
  /* LIVE 자료의 '오늘'(ANCHOR)이 진짜 오늘과 다르면 머리글에 알립니다 — 동기화를 안 한 날에 어제 날짜가 오늘처럼 보이지 않게. */
  function staleDayNote() {
    var real = iso(new Date());
    if (ui.date !== ANCHOR || ANCHOR === real || !(META && META.generatedAt)) return '';
    return ' 자료 (오늘은 ' + mdLabel(real) + ' ' + dayLabel(real) + ' · 동기화 전)';
  }
  function dayLabel(s) { return DOW[parseDate(s).getDay()]; }
  function fullLabel(s) {
    var d = parseDate(s);
    return d.getFullYear() + '년 ' + (d.getMonth() + 1) + '월 ' + d.getDate() + '일 ' + DOW_FULL[d.getDay()];
  }
  function toMin(hhmm) {
    var p = String(hhmm || '00:00').split(':');
    return (Number(p[0]) || 0) * 60 + (Number(p[1]) || 0);
  }
  function clockLabel(min) {
    var m = ((Number(min) % 1440) + 1440) % 1440;
    return String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0');
  }
  function timeAdd(hhmm, min) { return clockLabel(toMin(hhmm) + (Number(min) || 0)); }
  function nowMin() {
    var d = new Date();
    return d.getHours() * 60 + d.getMinutes();
  }
  function nowHM() {
    var d = new Date();
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }
  function durationText(m) {
    var v = Math.max(0, Math.round(m));
    var h = Math.floor(v / 60), mm = v % 60;
    if (!h) return mm + '분';
    return h + '시간' + (mm ? ' ' + mm + '분' : '');
  }
  function remainText(from, to) {
    var m = to - from;
    if (m < 0) m += 1440;
    return durationText(m);
  }

  /* 자율 권한 매트릭스 — 되돌리기 힘든 일은 ask(승인) 기본 */
  var AUTONOMY_BY_KIND = { '깃허브': 'merge', '머지': 'merge' };
  function autonomyOf(id) {
    var hit = ((S.settings && S.settings.autonomy) || []).filter(function (x) { return x.id === id; })[0];
    return hit ? hit.mode : 'ask';
  }
  function kindAuto(kind) {
    var id = AUTONOMY_BY_KIND[kind];
    return id ? autonomyOf(id) === 'auto' : false;
  }
  function autoCount() {
    return (S.approvals || []).filter(function (a) { return a.status === 'pending' && kindAuto(a.kind); }).length;
  }

  var toastStack = el('toasts');
  function toast(msg, kind, onTap) {
    if (!toastStack) return;
    var t = document.createElement('div');
    t.className = 'toast';
    t.innerHTML = icon(kind === 'alert' ? 'alert' : 'check') + '<span>' + esc(msg) + '</span>';
    if (typeof onTap === 'function') {
      t.classList.add('toast-act');
      t.setAttribute('role', 'button');
      t.setAttribute('tabindex', '0');
      t.addEventListener('click', function () { t.remove(); onTap(); });
      t.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); t.click(); } });
    }
    toastStack.appendChild(t);
    window.setTimeout(function () {
      t.classList.add('out');
      window.setTimeout(function () { t.remove(); }, 220);
    }, 2600);
  }

  function copyText(text) {
    return new Promise(function (resolve) {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () { resolve(true); }).catch(function () { resolve(fallback()); });
      } else resolve(fallback());
      function fallback() {
        try {
          var ta = document.createElement('textarea');
          ta.value = text;
          ta.setAttribute('readonly', '');
          ta.style.cssText = 'position:fixed;top:0;left:0;opacity:0';
          document.body.appendChild(ta);
          ta.select();
          var ok = document.execCommand('copy');
          ta.remove();
          return ok;
        } catch (e) { return false; }
      }
    });
  }

  /* ── 3. 계산 ─────────────────────────────────────────────────────── */
  function teamById(id) {
    return (S.teams || []).filter(function (t) { return t.id === id; })[0] || { id: '', name: '', short: '', who: '', usage: 0, history: [] };
  }
  function outputById(id) {
    return (S.outputs || []).filter(function (o) { return o.id === id; })[0];
  }
  function approvalById(id) {
    return (S.approvals || []).filter(function (a) { return a.id === id; })[0];
  }
  function scheduleOf(n) {
    return (S.settings.schedule || []).filter(function (s) { return s.n === n; })[0];
  }
  function stepMeta(n) {
    return (DEMO.loopSteps || []).filter(function (s) { return s.n === n; })[0] || { n: n, title: n + '단계', short: n + '단계', desc: '', owner: 'lead', icon: 'loop' };
  }
  function stepRange(n) {
    var sc = scheduleOf(n);
    var start = sc ? sc.start : '00:00';
    var list = (S.settings.schedule || []).slice().sort(function (a, b) { return toMin(a.start) - toMin(b.start); });
    var idx = -1;
    list.forEach(function (x, i) { if (x.n === n) idx = i; });
    var end = (idx >= 0 && list[idx + 1]) ? list[idx + 1].start : '24:00';
    return { start: start, end: end };
  }
  function stepDuration(n) {
    var r = stepRange(n);
    var end = toMin(r.end) || 1440;
    return Math.max(30, end - toMin(r.start));
  }
  function ensureLoop(dateKey) {
    if (!S.loops) S.loops = {};
    if (!S.loops[dateKey]) {
      S.loops[dateKey] = { steps: [1, 2, 3, 4, 5].map(function () { return { tasks: [] }; }) };
    }
    var loop = S.loops[dateKey];
    if (!loop.steps || loop.steps.length < 5) {
      loop.steps = [1, 2, 3, 4, 5].map(function (i) { return loop.steps[i - 1] || { tasks: [] }; });
    }
    loop.steps.forEach(function (st) { if (!st.tasks) st.tasks = []; });
    return loop;
  }
  function allTasks(dateKey) {
    var out = [];
    ensureLoop(dateKey).steps.forEach(function (st, idx) {
      st.tasks.forEach(function (t, i) { out.push({ n: idx + 1, i: i, task: t }); });
    });
    return out;
  }
  function approvalsFor(dateKey, n) {
    return (S.approvals || []).filter(function (a) {
      return a.date === dateKey && a.step === n && a.status === 'pending';
    });
  }
  function stepStatus(dateKey, n) {
    var sc = scheduleOf(n);
    if (sc && sc.on === false) return '꺼짐';
    var tasks = ensureLoop(dateKey).steps[n - 1].tasks;
    if (tasks.some(function (t) { return t.status === '오류'; })) return '오류';
    if (approvalsFor(dateKey, n).length) return '승인 필요';
    if (tasks.some(function (t) { return t.status === '진행 중'; })) return '진행 중';
    if (tasks.length && tasks.every(function (t) { return t.status === '완료'; })) return '완료';
    return '대기';
  }
  function currentStepN() {
    var mins = nowMin();
    var best = null;
    (S.settings.schedule || []).forEach(function (sc) {
      if (!sc.on) return;
      if (toMin(sc.start) <= mins) {
        if (!best || toMin(sc.start) > toMin(scheduleOf(best).start)) best = sc.n;
      }
    });
    if (best === null) {
      var on = (S.settings.schedule || []).filter(function (s) { return s.on; })
        .sort(function (a, b) { return toMin(a.start) - toMin(b.start); });
      best = on.length ? on[0].n : null;
    }
    return best;
  }
  function stepIsCurrent(dateKey, n) {
    return dateKey === ANCHOR && currentStepN() === n;
  }
  function teamDoneCount(dateKey, teamId) {
    var n = 0;
    allTasks(dateKey).forEach(function (x) { if (x.task.team === teamId && x.task.status === '완료') n++; });
    if (dateKey === ANCHOR) {
      n += (S.queue || []).filter(function (q) { return q.team === teamId && q.status === '완료'; }).length;
    }
    return n;
  }
  function doneSteps(dateKey) {
    var n = 0;
    [1, 2, 3, 4, 5].forEach(function (i) { if (stepStatus(dateKey, i) === '완료') n++; });
    return n;
  }
  function pendingApprovals(dateKey) {
    return (S.approvals || []).filter(function (a) { return a.date === dateKey && a.status === 'pending'; });
  }
  function teamLimitPct() { return (S.settings.limit && S.settings.limit.threshold) || 70; }
  /* 설정의 '한도에 닿으면 다음 모델로 교대' 스위치 — 꺼 두면 서버도 한도를 보지 않고 요청한 팀에 그대로 맡깁니다. */
  function limitAuto() { return !(S.settings.limit && S.settings.limit.autoSwitch === false); }
  function limitRuleText() {
    return limitAuto() ? teamLimitPct() + '%에서 다음 모델로 교대' : '한도 교대 꺼짐 · ' + teamLimitPct() + '%를 넘어도 그대로 맡음';
  }

  function teamStateLabel(state) {
    return state === 'working' ? '가동' : state === 'limit' ? '한도 대기' : '대기';
  }
  /* 화면에서 일시정지한 팀 — 서버는 이 팀을 건너뛰고 새 지시를 다음 팀에 맡깁니다. */
  function pausedTeams() {
    var v = S.settings && S.settings.pausedTeams;
    return Array.isArray(v) ? v : [];
  }
  function teamPaused(id) { return pausedTeams().indexOf(id) >= 0; }
  function teamLabel(t) { return teamPaused(t.id) ? '일시정지' : teamStateLabel(t.state); }
  function teamTone(t) {
    if (teamPaused(t.id)) return 'wait';
    return t.state === 'working' ? 'live' : t.state === 'limit' ? 'wait' : 'idle';
  }

  function teamCurrentTask(teamId) {
    var cur = currentStepN() || 1;
    var found = null;
    var curTasks = ensureLoop(ANCHOR).steps[cur - 1].tasks;
    curTasks.forEach(function (t) {
      if (found) return;
      if (t.team === teamId && (t.status === '진행 중' || t.status === '대기')) found = { n: cur, text: t.t };
    });
    if (found) return found;
    ensureLoop(ANCHOR).steps.forEach(function (st, i) {
      st.tasks.forEach(function (t) {
        if (found) return;
        if (t.team === teamId && t.status === '진행 중') found = { n: i + 1, text: t.t };
      });
    });
    return found;
  }

  function weekStartOf(dateKey) {
    var d = parseDate(dateKey);
    var day = d.getDay();
    var diff = (day === 0 ? -6 : 1 - day);
    return addDays(dateKey, diff);
  }
  function weekDays(dateKey) {
    var start = weekStartOf(dateKey);
    return [0, 1, 2, 3, 4, 5, 6].map(function (i) { return addDays(start, i); });
  }
  function dayTone(dateKey) {
    var tasks = allTasks(dateKey);
    if (!tasks.length) return 'future';
    if (tasks.some(function (x) { return x.task.status === '오류'; })) return 'error';
    if (doneSteps(dateKey) === 5) return 'done';
    if (dateKey === ANCHOR) return 'live';
    if (dateKey < ANCHOR) return 'partial';
    return 'future';
  }

  /* 태스크 상세 — 입력/산출물 요약 (데이터에 없으면 키워드로 구성) */
  var GUESS = [
    { k: /PR|CI|깃허브|머지/, input: '깃허브 저장소 · 열린 PR', output: '검사 결과 요약 · PR 상태' },
    { k: /동기화|수집/, input: '깃허브 PR · 커밋 · 병합 기록', output: 'data/live-state.json' },
    { k: /진단|PC/, input: '이 PC의 Python · Git · CLI · 포트', output: 'PC 진단 결과' },
    { k: /코딩|테스트|커밋/, input: '선택한 저장소 · 작업 지시', output: '바뀐 파일 · 테스트 결과' },
    { k: /사용량|한도/, input: 'AI 계정 사용량', output: '남은 한도 · 교대 시점' },
    { k: /승인|검수/, input: '팀 결과 · 승인함', output: '대표님 결정 기록' },
    { k: /루프|다음 날|마감/, input: '오늘 처리 내역 · 예약 목록', output: '내일 루프 준비' }
  ];
  function guess(text, key) {
    for (var i = 0; i < GUESS.length; i++) {
      if (GUESS[i].k.test(text)) return GUESS[i][key];
    }
    return key === 'input' ? '팀 작업 큐 · 오늘 루프 상태' : '결과 요약 · 승인함 기록';
  }
  function taskDetail(dateKey, n, i) {
    var task = ensureLoop(dateKey).steps[n - 1].tasks[i];
    if (!task) return null;
    var meta = stepMeta(n);
    var range = stepRange(n);
    var at = timeAdd(range.start, i * 25);
    var team = teamById(task.team);
    var ap = task.approval ? approvalById(task.approval) : null;
    return {
      task: task, n: n, i: i, meta: meta, range: range, at: at, team: team, approval: ap,
      input: task.input || guess(task.t, 'input'),
      output: task.output || guess(task.t, 'output')
    };
  }

  /* ── 4-A. 일별 루프 ──────────────────────────────────────────────── */
  function viewLoop() {
    var dateKey = ui.date;
    var loop = ensureLoop(dateKey);
    var isToday = dateKey === ANCHOR;

    return '' +
      '<div class="loop stack">' +
        heroCard(dateKey) +
        dateCard() +
        (isToday ? briefingCard() : '') +
        '<div class="steps" role="list">' + [1, 2, 3, 4, 5].map(function (n) {
          return stepCard(dateKey, n, isToday);
        }).join('') + '</div>' +
        '<p class="loop-foot">' + icon('shield') + '<span>팀이 만든 결과는 <b>팀 결과 · 승인함</b>에 모입니다. 머지와 커밋·PR은 대표님 승인 후에 실행됩니다.</span></p>' +
      '</div>';
  }

  function heroCard(dateKey) {
    var isToday = dateKey === ANCHOR;
    var done = doneSteps(dateKey);
    var pending = pendingApprovals(dateKey).length;
    var working = S.teams.filter(function (t) { return t.state === 'working'; }).length;
    var cur = isToday ? currentStepN() : null;
    var curMeta = cur ? stepMeta(cur) : null;
    var curRange = cur ? stepRange(cur) : null;
    var nextN = cur ? (cur === 5 ? 1 : cur + 1) : 1;
    var nextRange = stepRange(nextN);

    var kicker, title, timeLine;
    if (isToday && curMeta) {
      kicker = '<i class="hero-dot"></i>지금 도는 루프 · <b>' + cur + '단계</b>';
      title = '<em>' + cur + '</em>' + esc(curMeta.title);
      var to = toMin(curRange.end) || 1440;
      var nowv = nowMin();
      timeLine = '<b>' + esc(curRange.start) + '</b> 시작 · 다음 <b>' + nextN + '단계 ' + esc(nextRange.start) + '</b> · 남은 <b>' + durationText(Math.max(0, to - nowv)) + '</b>';
      if (pending) timeLine += ' <span class="hero-time-wait">승인 ' + pending + '건 대기</span>';
    } else if (isToday) {
      kicker = '<i class="hero-dot off"></i>오늘 루프';
      title = '<em>' + done + '/5</em>단계 완료';
      timeLine = '켜진 단계가 없습니다. 설정에서 단계를 켜면 다시 돌아갑니다.';
    } else if (dateKey < ANCHOR) {
      kicker = '<i class="hero-dot past"></i>지난 루프 · ' + esc(mdLabel(dateKey)) + ' ' + dayLabel(dateKey);
      title = '<em>' + done + '/5</em>단계 마감';
      var errs = allTasks(dateKey).filter(function (x) { return x.task.status === '오류'; }).length;
      var pastNote = loopNote(dateKey) || (allTasks(dateKey).length ? '' : '이 날은 남은 기록이 없습니다');
      timeLine = esc(pastNote) + (errs ? ' · <span class="hero-time-wait">오류 ' + errs + '건</span>' : '');
    } else {
      kicker = '<i class="hero-dot future"></i>예정 루프 · ' + esc(mdLabel(dateKey)) + ' ' + dayLabel(dateKey);
      title = '<em>' + allTasks(dateKey).length + '개</em>태스크 예약';
      var nextNote = loopNote(dateKey) || (allTasks(dateKey).length ? '' : '아직 잡힌 일이 없습니다');
      timeLine = (nextNote ? esc(nextNote) + ' · ' : '') + '첫 단계 <b>' + esc(stepRange(1).start) + '</b> 시작';
    }

    var segs = [1, 2, 3, 4, 5].map(function (n) {
      var st = stepStatus(dateKey, n);
      var tone = STATUS_TONE[st] || 'idle';
      var r = stepRange(n);
      return '' +
        '<div class="seg ' + tone + (cur === n ? ' now' : '') + '" style="flex:' + stepDuration(n) + ' 1 0" ' +
          'data-act="step-scroll" data-n="' + n + '" title="' + esc(n + '단계 ' + stepMeta(n).title + ' ' + r.start + '~' + r.end + ' · ' + st) + '">' +
          '<span class="seg-n">' + n + '</span>' +
          '<em class="seg-name">' + esc(stepMeta(n).short || stepMeta(n).title) + '</em>' +
        '</div>';
    }).join('');

    var nowPct = Math.min(100, Math.max(0, nowMin() / 1440 * 100));

    var lights = S.teams.map(function (t) {
      return '<span class="hero-light ' + esc(t.state) + '"><i></i>' + esc(t.who) + '</span>';
    }).join('');

    var tasksAll = allTasks(dateKey);
    var tasksDone = tasksAll.filter(function (x) { return x.task.status === '완료'; }).length;

    var legend = [1, 2, 3, 4, 5].map(function (n) {
      var st = stepStatus(dateKey, n);
      return '<span class="lg"><i class="dot ' + (STATUS_TONE[st] || 'idle') + '"></i>' + n + '단계 <em>' + esc(st) + '</em></span>';
    }).join('');

    return '' +
      '<section class="hero" aria-label="지금 도는 루프">' +
        '<div class="hero-grid">' +
          '<div class="hero-main">' +
            '<p class="hero-kicker">' + kicker + '</p>' +
            '<h2>' + title + '</h2>' +
            '<p class="hero-time">' + timeLine + '</p>' +
          '</div>' +
          '<div class="hero-side">' +
            '<button class="hero-approve' + (pending ? ' has' : '') + '" data-act="go" data-tab="outputs" data-filter="pending">' +
              '<span>대표님 승인 대기</span>' +
              '<b>' + pending + '<em>건</em></b>' +
              '<small>' + (pending ? '눌러서 승인함 열기' : '대기 중인 결정이 없어요') + '</small>' +
            '</button>' +
            '<div class="hero-teams">' +
              '<p class="hero-teams-top">AI 팀 <b>' + working + '/' + S.teams.length + '</b> 가동</p>' +
              '<div class="hero-lights">' + lights + '</div>' +
            '</div>' +
          '</div>' +
        '</div>' +
        '<div class="loopbar" role="img" aria-label="24시간 5단계 루프 진행률">' +
          segs + (isToday ? '<i class="nowline" style="left:' + nowPct.toFixed(2) + '%"></i>' : '') +
        '</div>' +
        '<div class="hero-foot">' +
          '<span class="hero-done">태스크 <b>' + tasksDone + '/' + tasksAll.length + '</b> · 단계 <b>' + done + '/5</b></span>' +
          '<div class="loop-legend">' + legend + '</div>' +
        '</div>' +
      '</section>';
  }

  function loopNote(dateKey) {
    var loop = S.loops && S.loops[dateKey];
    return (loop && loop.note) || '';
  }

  function dateCard() {
    return '<div class="week card">' + dateBar() + weekStrip() + '</div>';
  }

  function dateBar() {
    var prev = addDays(ANCHOR, -1);
    var next = addDays(ANCHOR, 1);
    function btn(d, label, arrow) {
      var on = ui.date === d;
      return '' +
        '<button class="date-btn' + (on ? ' active' : '') + '" ' +
          'data-act="date" data-date="' + esc(d) + '" role="tab" aria-selected="' + on + '">' +
          (arrow === 'prev' ? icon('chevron', 'flip') : '') +
          '<span class="date-txt"><span>' + esc(label) + '</span><b>' + mdLabel(d) + ' ' + dayLabel(d) + '</b></span>' +
          (arrow === 'next' ? icon('chevron') : '') +
        '</button>';
    }
    return '' +
      '<div class="datebar" role="tablist" aria-label="날짜 선택">' +
        btn(prev, '어제', 'prev') +
        btn(ANCHOR, '오늘', '') +
        btn(next, '내일', 'next') +
      '</div>';
  }

  function weekStrip() {
    if (S.settings.weekStrip === false) return '';
    var days = weekDays(ui.date);
    var errorDays = days.filter(function (d) { return dayTone(d) === 'error'; }).length;
    var doneDays = days.filter(function (d) { return dayTone(d) === 'done'; }).length;

    var cells = days.map(function (d) {
      var tone = dayTone(d);
      var isToday = d === ANCHOR;
      var active = d === ui.date;
      var tag = isToday ? '오늘' : (d < ANCHOR ? doneSteps(d) + '/5' : '예정');
      return '' +
        '<button class="wd ' + tone + (isToday ? ' today' : '') + (active ? ' active' : '') + '" ' +
          'data-act="date" data-date="' + esc(d) + '" aria-pressed="' + active + '" ' +
          'aria-label="' + esc(mdLabel(d) + ' ' + DOW_FULL[parseDate(d).getDay()] + ' 루프') + '">' +
          '<span class="wd-dow">' + DOW[parseDate(d).getDay()] + '</span>' +
          '<b class="wd-date">' + parseDate(d).getDate() + '</b>' +
          '<i class="wd-dot"></i>' +
          '<em class="wd-tag">' + tag + '</em>' +
        '</button>';
    }).join('');

    return '' +
      '<div class="week-block">' +
        '<div class="week-head">' +
          '<h2>' + icon('cal') + '주간 루프</h2>' +
          '<span class="sub">' + mdLabel(days[0]) + '~' + mdLabel(days[6]) + ' · 완료 ' + doneDays + '일' +
            (errorDays ? '·<b class="warn">오류 ' + errorDays + '일</b>' : '') + '</span>' +
        '</div>' +
        '<div class="week-grid">' + cells + '</div>' +
        '<div class="week-legend">' +
          '<span><i class="lg-dot done"></i>완료</span>' +
          '<span><i class="lg-dot live"></i>진행 중</span>' +
          '<span><i class="lg-dot partial"></i>일부</span>' +
          '<span><i class="lg-dot error"></i>오류</span>' +
          '<span><i class="lg-dot future"></i>예정</span>' +
        '</div>' +
      '</div>';
  }

  var ROUTINE_TEAMS = { claude: '클로드', pickle1: '피클1', jin: 'Jin' };
  var ROUTINE_DAYS = { mon: '월', tue: '화', wed: '수', thu: '목', fri: '금', sat: '토', sun: '일' };

  function routineData() {
    return (BK.state === 'server' ? BK.routines : S.routines) || {};
  }

  function routineStatus(item, dateKey, now) {
    var today = now.slice(0, 10);
    if (item.team === 'jin') return item.enabled ? ['display', '표시만'] : ['disabled', '꺼짐'];
    if (dateKey <= today && item.hasRecord) {
      return [item.status, item.statusLabel + (item.reason ? ' · ' + item.reason : '')];
    }
    if (dateKey < today) return ['', '기록 없음'];
    if (!item.enabled) return ['disabled', '꺼짐'];
    if (dateKey > today || item.time > now.slice(11, 16)) return ['scheduled', '예약'];
    return ['pending', '대기'];
  }

  function routineStepRows(dateKey, range) {
    var data = routineData();
    var day = (data.days || []).find(function (row) { return row.date === dateKey; });
    if (!day) return '';
    var now = data.now || new Date(Date.now() + 9 * 60 * 60 * 1000).toISOString();
    var rows = day.items.filter(function (item) {
      var minute = toMin(item.time);
      return minute >= toMin(range.start) && minute < toMin(range.end);
    }).map(function (item) {
      var status = routineStatus(item, dateKey, now);
      return '<li class="routine-row' + (item.enabled ? '' : ' off') + '" data-routine-id="' + esc(item.id) +
        '" data-routine-status="' + esc(status[0]) + '"><strong>' + esc(item.title) +
        '</strong><span>' + esc(ROUTINE_TEAMS[item.team]) + ' · ' + esc(item.time) +
        '</span><span class="routine-status">' + esc(status[1]) + '</span></li>';
    }).join('');
    return rows ? '<ul class="routine-list" aria-label="반복 예약">' + rows + '</ul>' : '';
  }

  function stepCard(dateKey, n, isToday) {
    var meta = stepMeta(n);
    var st = stepStatus(dateKey, n);
    var tone = STATUS_TONE[st] || 'idle';
    var range = stepRange(n);
    var sc = scheduleOf(n);
    var tasks = ensureLoop(dateKey).steps[n - 1].tasks;
    var team = teamById(meta.owner);
    var cur = stepIsCurrent(dateKey, n);

    var rows = tasks.length ? tasks.map(function (t, i) {
      var tm = teamById(t.team);
      var tTone = STATUS_TONE[t.status] || 'idle';
      return '' +
        '<li>' +
          '<button class="task" data-act="task-open" data-date="' + esc(dateKey) + '" data-n="' + n + '" data-i="' + i + '" ' +
            'aria-label="' + esc(t.t + ' 상세') + '">' +
            '<i class="dot ' + esc(t.team) + '"></i>' +
            '<span class="task-t">' + esc(t.t) + '</span>' +
            '<span class="task-team">' + esc(tm.short || tm.name) + '</span>' +
            '<span class="task-state ' + tTone + '">' + esc(t.status) + '</span>' +
            icon('chevron', 'task-chev') +
          '</button>' +
        '</li>';
    }).join('') : '<li class="task-empty">아직 태스크가 없습니다</li>';

    var actions = '';
    var live = stepLive(n);
    if (sc && sc.on === false) {
      actions = '<span class="step-hint">' + icon('pause') + '설정에서 꺼진 단계입니다</span>';
    } else if (live) {
      /* LIVE — 표시만 바꾸는 버튼 대신, 오늘 날짜에서 그 단계의 진짜 동작 하나를 겁니다 */
      var doneHint = st === '완료' ? '<span class="step-hint done">' + icon('check') + '완료된 단계입니다</span>' : '';
      if (isToday) {
        actions = doneHint + stepLiveButton(n, 'btn-sm ' + (st === '완료' ? 'btn-ghost' : 'btn-primary'));
      } else {
        actions = doneHint || '<span class="step-hint">' + icon('clock') +
          (dateKey < ANCHOR ? '지난 날짜의 기록입니다' : '아직 오지 않은 날짜입니다') + '</span>';
      }
    } else if (st === '오류') {
      actions = '<button class="btn btn-warn btn-sm" data-act="step-retry" data-n="' + n + '">' + icon('refresh') + '재시도</button>' +
        '<button class="btn btn-ghost btn-sm" data-act="step-run" data-n="' + n + '">' + icon('play') + '지금 실행</button>';
    } else if (st === '승인 필요') {
      actions = '<button class="btn btn-primary btn-sm" data-act="step-approve" data-n="' + n + '">' + icon('approve') + '승인</button>' +
        '<button class="btn btn-ghost btn-sm" data-act="step-run" data-n="' + n + '">' + icon('play') + '지금 실행</button>';
    } else if (st === '진행 중') {
      actions = '<button class="btn btn-dark btn-sm" data-act="step-finish" data-n="' + n + '">' + icon('check') + '마치기</button>';
    } else if (st === '완료') {
      actions = '<span class="step-hint done">' + icon('check') + '완료된 단계입니다</span>';
    } else if (st === '꺼짐') {
      actions = '<span class="step-hint">' + icon('pause') + '꺼짐</span>';
    } else {
      actions = '<button class="btn btn-primary btn-sm" data-act="step-run" data-n="' + n + '">' + icon('play') + '지금 실행</button>';
    }

    return '' +
      '<article class="step' + (cur ? ' current' : '') + '" data-status="' + esc(st) + '" role="listitem" id="step-' + n + '">' +
        '<div class="step-head">' +
          '<span class="step-n ' + tone + '">' + n + '</span>' +
          '<div class="step-title">' +
            '<p class="step-time">' + esc(range.start) + '~' + esc(range.end) + (cur ? ' · <b>지금</b>' : '') + '</p>' +
            '<h3>' + esc(meta.title) + '</h3>' +
          '</div>' +
          '<span class="team-badge ' + esc(meta.owner) + '">' + icon('users') + esc(team.short || team.name) + '</span>' +
          '<span class="badge status ' + tone + '"><i class="badge-dot"></i>' + esc(st) + '</span>' +
        '</div>' +
        '<p class="step-desc">' + esc(meta.desc) + ' · 태스크 ' + tasks.length + '개</p>' +
        '<ul class="tasks">' + rows + '</ul>' +
        routineStepRows(dateKey, range) +
        '<div class="step-actions">' + actions + '</div>' +
      '</article>';
  }

  /* ── 4-B. AI 팀 체계 ─────────────────────────────────────────────── */
  function viewTeam() {
    return '' +
      '<div class="stack">' +
        orgCard() +
        shiftTimeline() +
        handoffFeed() +
        '<div class="team-grid">' + S.teams.map(teamCard).join('') + '</div>' +
        orderCard() +
        bkQueueCard(8, false, 'server-queue') +
        queueCard() +
      '</div>';
  }

  /* ── 24시 교대 타임라인 ─────────────────────────────────────────── */
  function shiftPct(hhmm) { return Math.max(0, Math.min(100, toMin(hhmm) / 1440 * 100)); }

  function shiftTimeline() {
    var plan = S.shiftPlan || { lanes: [], limitMarks: [] };
    var nowPct = nowMin() / 1440 * 100;
    var lanes = S.teams.map(function (t) {
      return (plan.lanes || []).find(function (lane) { return lane.team === t.id; }) || { team: t.id, blocks: [] };
    }).map(function (lane) {
      var team = teamById(lane.team);
      var blocks = (lane.blocks || []).map(function (b) {
        var left = shiftPct(b.start), right = shiftPct(b.end);
        var w = Math.max(1.5, right - left);
        return '<span class="shift-block ' + esc(b.tone || 'live') + (w < 7 ? ' tight' : '') + '" style="left:' + left.toFixed(2) + '%;width:' + w.toFixed(2) + '%" ' +
          'title="' + esc(b.start + '~' + b.end + ' ' + b.label) + '"><em>' + esc(b.label) + '</em><small>' + esc(b.start) + '</small></span>';
      }).join('');
      if (!blocks) {
        blocks = '<span class="shift-unscheduled">고정 시간 없음 · 요청 시' + (lane.team === 'review' ? ' 검토' : '') + '</span>';
      }
      return '<div class="shift-lane">' +
        '<button class="shift-who" data-act="team-open" data-id="' + esc(lane.team) + '">' +
          '<i class="dot ' + esc(lane.team) + '"></i><b>' + esc(team.who || team.name) + '</b><small>' + esc(team.short || '') + '</small>' +
        '</button>' +
        '<div class="shift-track">' + blocks +
          '<i class="shift-now" style="left:' + nowPct.toFixed(2) + '%"></i>' +
        '</div>' +
      '</div>';
    }).join('');

    var pins = (S.handoffs || []).map(function (h) {
      var at = h.at === '지금' ? nowHM() : ((/^(\d{2}:\d{2})/.exec(String(h.at)) || [])[1]);
      if (!at) return '';
      var pct = shiftPct(at);
      return '<button class="shift-pin ' + esc(kindTone(h.kind)) + '" style="left:' + pct.toFixed(2) + '%" ' +
        'data-x="' + pct.toFixed(3) + '" data-row="0" ' +
        'data-act="handoff-open" data-id="' + esc(h.id) + '" title="' + esc(at + ' · ' + h.kind + ' · ' + h.title) + '" ' +
        'aria-label="' + esc(at + ' ' + h.title) + '"><i></i></button>';
    }).join('');

    var marks = (plan.limitMarks || []).map(function (m) {
      return '<span class="shift-mark">' + icon('shift') + '<b>' + esc(m.at) + '</b> ' + esc(m.text) + '</span>';
    }).join('');

    var waiting = (S.handoffs || []).filter(function (h) { return h.status === 'wait'; }).length;

    return '' +
      '<section class="card shift-card" aria-label="24시간 AI 팀 교대 타임라인">' +
        '<div class="card-head"><h2>' + icon('shift') + '24시 교대 타임라인</h2>' +
          '<span class="sub">지금 <b>' + nowHM() + '</b> · ' + (limitAuto() ? teamLimitPct() + '%에서 바통' : '한도 교대 꺼짐') +
            ' · 교대 기록 ' + (S.shifts || []).length + '건</span></div>' +
        '<div class="shift-axis"><span></span><div class="shift-axis-track">' +
          ['00', '06', '12', '18', '24'].map(function (h) { return '<em>' + h + '시</em>'; }).join('') +
        '</div></div>' +
        '<div class="shift-lanes">' + lanes + '</div>' +
        '<div class="shift-axis pins-axis"><span>인계</span><div class="shift-pin-track">' + pins + '</div></div>' +
        '<div class="shift-foot">' +
          '<div class="shift-legend">' +
            '<span><i class="shift-sw live"></i>가동</span>' +
            '<span><i class="shift-sw night"></i>야간</span>' +
            '<span><i class="shift-sw limit"></i>한도 교대</span>' +
            (marks ? '<span class="shift-marks">' + marks + '</span>' : '') +
          '</div>' +
          '<span class="shift-pin-hint">' + icon('pin') + '인계 핀을 누르면 그 기록이 열립니다</span>' +
          '<button class="btn btn-sm" data-act="go" data-tab="outputs" data-filter="pending">' + icon('approve') + '핸드오프 대기 ' + waiting + '건</button>' +
        '</div>' +
      '</section>';
  }

  function kindTone(kind) {
    return kind === '승인 요청' ? 'wait' : kind === '한도 교대' ? 'limit' : kind === '검수 요청' ? 'review' : kind === '인계' ? 'live' : 'done';
  }

  /* ── 실시간 협업 핸드오프 피드 ───────────────────────────────────── */
  function handoffFeed() {
    var list = S.handoffs || [];
    var rows = list.slice(0, 5).map(function (h) {
      var from = h.from === 'rep' ? '대표님' : (teamById(h.from).who || teamById(h.from).name);
      var to = h.to === 'rep' ? '대표님' : (teamById(h.to).who || teamById(h.to).name);
      return '' +
        '<li><button class="ho-row" data-act="handoff-open" data-id="' + esc(h.id) + '">' +
          '<span class="ho-time">' + esc(h.at) + '</span>' +
          '<span class="ho-who"><i class="dot ' + esc(h.from) + '"></i>' + esc(from) + '</span>' +
          '<svg class="ho-arrow" aria-hidden="true"><use href="#i-arrow"/></svg>' +
          '<span class="ho-who to"><i class="dot ' + esc(h.to) + '"></i>' + esc(to) + '</span>' +
          '<span class="ho-kind ' + kindTone(h.kind) + '">' + esc(h.kind) + '</span>' +
          '<span class="ho-title">' + esc(h.title) + '</span>' +
          '<span class="ho-state ' + (h.status === 'wait' ? 'wait' : 'done') + '">' + (h.status === 'wait' ? '대기' : '완료') + '</span>' +
        '</button></li>';
    }).join('');

    var waiting = list.filter(function (h) { return h.status === 'wait'; }).length;

    return '' +
      '<section class="card handoff-card" aria-label="실시간 협업 핸드오프 피드">' +
        '<div class="card-head"><h2>' + icon('users') + '실시간 핸드오프 피드</h2>' +
          '<span class="sub"><i class="live-dot"></i>팀 사이에서 바통 넘어간 기록 · <b>' + waiting + '건 대기</b></span></div>' +
        '<ul class="handoff-list">' + rows + '</ul>' +
        '<p class="handoff-note">' + icon('shield') + '<span>인계는 기록만 남기고, 머지 · 커밋 · PR처럼 <b>되돌리기 힘든 일</b>은 대표님 승인 뒤에 실행됩니다.</span></p>' +
      '</section>';
  }


  function orgCard() {
    var pending = pendingApprovals(ANCHOR).length;
    var lead = teamById('lead');
    var members = S.teams.filter(function (t) { return t.id !== 'lead'; });

    function node(t, cls, role) {
      return '' +
        '<button class="org-node ' + cls + '" data-act="team-open" data-id="' + esc(t.id) + '">' +
          '<span class="org-role">' + esc(role) + '</span>' +
          '<strong>' + esc(t.who) + '</strong>' +
          '<small>' + esc(t.area) + '</small>' +
          '<span class="org-state ' + esc(t.state) + '">' + esc(teamLabel(t)) + ' · ' + esc(usageText(t)) + '</span>' +
        '</button>';
    }

    return '' +
      '<section class="card org-card">' +
        '<div class="card-head"><h2>' + icon('users') + 'AI 조직도</h2><span class="sub">눌러서 팀원 상세 · 지금 하는 일</span></div>' +
        '<div class="org">' +
          '<div class="org-row">' +
            '<button class="org-node rep" data-act="team-open" data-id="rep">' +
              '<span class="org-role">총괄 결정</span>' +
              '<strong>' + esc(S.profile.name) + ' 대표</strong>' +
              '<small>승인 대기 ' + pending + '건 · 되돌리기 힘든 일만 결정</small>' +
              '<span class="org-state rep-state">대표</span>' +
            '</button>' +
          '</div>' +
          '<div class="org-link"><i></i><span>지시 · 승인</span></div>' +
          '<div class="org-row">' + node(lead, 'lead', lead.name || '총괄 팀장') + '</div>' +
          '<div class="org-branches">' + members.map(function () { return '<i></i>'; }).join('') + '</div>' +
          '<div class="org-row members">' +
            members.map(function (t) { return node(t, esc(t.id), t.name); }).join('') +
          '</div>' +
        '</div>' +
      '</section>';
  }

  function usagePctOf(t) {
    if (typeof t.count === 'number' && t.target) return Math.round(t.count / t.target * 100);
    return Number(t.usage) || 0;
  }
  function averageTeamUsage(teams) {
    var active = teams.filter(function (t) { return t.id !== 'meta' && t.target !== 0; });
    return active.length ? Math.round(active.reduce(function (n, t) { return n + usagePctOf(t); }, 0) / active.length) : 0;
  }
  function usageText(t) {
    if (t.id === 'meta') return '요청 시';
    if (typeof t.count === 'number' && t.target) return '오늘 ' + t.count + ' / ' + t.target + (t.unit || '건');
    return (Number(t.usage) || 0) + '%';
  }
  function meter(w) {
    if (w.id === 'meta') return '<p class="meter-note">' + esc(w.shift) + '</p>';
    var limit = teamLimitPct();
    var pct = usagePctOf(w);
    var real = (typeof w.count === 'number' && w.target);
    return '' +
      '<div class="meter-line">' +
        '<div class="meter-top"><span>' + (real ? '오늘 처리' : '오늘 한도') + '</span><b>' + esc(usageText(w)) + '</b></div>' +
        '<div class="meter"><i class="' + (pct >= limit ? 'hot' : '') + '" style="width:' + Math.max(2, Math.min(100, pct)) + '%"></i>' +
          '<span class="meter-mark" style="left:' + limit + '%" title="교대 기준 ' + limit + '%"></span></div>' +
        '<p class="meter-note">' + (real ? '일일 목표 ' + w.target + (w.unit || '건') + ' · ' : '') +
          esc(limitRuleText()) + ' · ' + esc((S.settings.limit && S.settings.limit.reset) || '매일 00:00') + ' 리셋</p>' +
      '</div>';
  }

  function teamCard(t) {
    var task = teamCurrentTask(t.id);
    return '' +
      '<article class="team-card ' + esc(t.state) + '" data-act="team-open" data-id="' + esc(t.id) + '" tabindex="0" role="button" aria-label="' + esc(t.name + ' 상세') + '">' +
        '<div class="team-head">' +
          '<span class="light ' + esc(t.state) + '"></span>' +
          '<div><strong>' + esc(t.name) + '</strong><small>' + esc(t.who) + ' · ' + esc(teamLabel(t)) + '</small></div>' +
          '<span class="badge status ' + teamTone(t) + '">' + esc(teamLabel(t)) + '</span>' +
        '</div>' +
        '<p class="team-area">' + esc(t.area) + '</p>' +
        meter(t) +
        '<p class="team-doing">' + icon('loop') + '<span>' + (task ? '<b>' + task.n + '단계</b> ' + esc(task.text) : esc(t.note)) + '</span></p>' +
        (t.id === 'meta' ? '<div class="team-actions"><button class="btn btn-sm" data-act="go" data-tab="rooms">작업방에서 선택</button></div>' :
        '<div class="team-actions">' +
          '<button class="btn btn-sm btn-ghost" data-act="team-filter" data-id="' + esc(t.id) + '">' + icon('list') + '작업 큐</button>' +
          '<button class="btn btn-sm" data-act="order-for" data-id="' + esc(t.id) + '">' + icon('bolt') + '지시</button>' +
        '</div>') +
        '<span class="team-more">상세 보기' + icon('chevron') + '</span>' +
      '</article>';
  }

  var QUICK_ORDERS = ['Jin 테스트 돌려줘', '열린 PR 점검', 'PC 진단', '지금 동기화'];

  function orderKindChips(prefix, current) {
    return ORDER_KINDS.map(function (k) {
      var on = current === k.id;
      return '<button type="button" class="kind-chip' + (on ? ' on' : '') + '" data-act="' + prefix + '-kind" data-kind="' + k.id + '" aria-pressed="' + on + '">' + esc(k.label) + '</button>';
    }).join('');
  }

  function repoOptions(current) {
    return ORDER_REPOS.map(function (r) {
      return '<option value="' + r + '"' + (current === r ? ' selected' : '') + '>' + r + '</option>';
    }).join('');
  }

  /* T3 라운드 루프 줄 — 지시 창과 AI 지시 모달이 같은 것을 씀 */
  function loopRowHtml(scope) {
    var p = scope === 'ai' ? 'ai' : 'order';
    return '<div class="order-loop' + (ui.loop.enabled ? '' : ' is-off') + '" id="' + p + '-loop">' +
      '<button class="switch" id="' + p + '-loop-switch" role="switch" aria-checked="' + (ui.loop.enabled ? 'true' : 'false') +
        '" aria-label="T3 라운드 루프" data-act="loop-toggle" data-scope="' + p + '"></button>' +
      '<span class="ol-body"><strong>' + icon('loop') + 'T3 라운드 루프</strong>' +
        '<small id="' + p + '-loop-hint">' + esc(loopHintText()) + '</small></span>' +
      '<span class="stepper" role="group" aria-label="최대 라운드">' +
        '<button type="button" id="' + p + '-rounds-minus" data-act="loop-rounds" data-delta="-1" aria-label="라운드 줄이기"' +
          (ui.loop.rounds <= 1 ? ' disabled' : '') + '>−</button>' +
        '<b id="' + p + '-rounds">' + ui.loop.rounds + '</b>' +
        '<button type="button" id="' + p + '-rounds-plus" data-act="loop-rounds" data-delta="1" aria-label="라운드 늘리기"' +
          (ui.loop.rounds >= 5 ? ' disabled' : '') + '>+</button>' +
      '</span>' +
    '</div>';
  }

  function orderCard() {
    var opts = [['auto', '총괄 팀장 자동 배분']].concat(automaticTeams().map(function (t) { return [t.id, t.name]; }))
      .map(function (p) { return '<option value="' + esc(p[0]) + '">' + esc(p[1]) + '</option>'; }).join('');
    var chips = QUICK_ORDERS.map(function (q) {
      return '<button type="button" class="quick" data-act="order-chip" data-text="' + esc(q) + '">' + icon('plus') + esc(q) + '</button>';
    }).join('');
    var kindHint = (ORDER_KINDS.filter(function (k) { return k.id === ui.orderKind; })[0] || ORDER_KINDS[0]).hint;
    return '' +
      '<section class="card order-card" id="order-card">' +
        '<div class="card-head"><h2>' + icon('bolt') + '24시 AI에 작업 지시</h2><span class="sub">실행 유형을 고르면 엔진이 실제로 일합니다</span></div>' +
        '<form class="order-form" id="order-form" autocomplete="off">' +
          '<input class="input order-input" id="order-input" maxlength="300" placeholder="예: Jin 테스트 돌리고 실패한 곳 알려 줘" aria-label="팀 작업 지시" />' +
          '<select class="order-select" id="order-select" aria-label="담당 팀">' + opts + '</select>' +
          '<button class="btn btn-primary order-add" type="submit">' + icon('plus') + '지시 보내기</button>' +
        '</form>' +
        '<div class="order-kinds" id="order-kinds" role="group" aria-label="실행 유형">' +
          orderKindChips('order', ui.orderKind) +
          '<label class="order-repo-wrap' + (ui.orderKind === 'coding' ? '' : ' is-off') + '" id="order-repo-wrap"><span class="sr-only">코딩 대상 저장소</span>' +
            '<select class="order-select order-repo" id="order-repo" aria-label="코딩 대상 저장소">' + repoOptions(ui.orderRepo) + '</select></label>' +
        '</div>' +
        loopRowHtml('order') +
        '<p class="order-mode-hint" id="order-mode-hint">' + icon('bolt') + '<span>' + esc(kindHint) + '</span></p>' +
        '<div class="order-chips">' + chips + '</div>' +
        '<p class="order-hint">빠른 지시를 누르면 입력창에 채워집니다 · 한도 대기 중인 팀에 배정하면 재개 후 실행됩니다</p>' +
        '<p class="order-store ' + (BK.state === 'server' ? 'ok' : 'local') + '" id="order-store">' +
          (BK.state === 'server'
            ? icon('check') + '<span>서버 저장됨 · data/runtime-state.json</span>'
            : icon('cloud') + '<span>브라우저 임시 저장 · 정적 미리보기 (server.py를 켜면 서버에 남습니다)</span>') +
        '</p>' +
      '</section>';
  }

  function queueCard() {
    var filters = [['all', '전체']].concat(S.teams.map(function (t) { return [t.id, t.short]; })).map(function (p) {
      var count = p[0] === 'all' ? S.queue.length : S.queue.filter(function (q) { return q.team === p[0]; }).length;
      return '<button class="filter' + (ui.teamFilter === p[0] ? ' active' : '') + '" data-act="team-filter" data-id="' + p[0] + '">' +
        esc(p[1]) + '<em>' + count + '</em></button>';
    }).join('');

    var list = S.queue.filter(function (q) { return ui.teamFilter === 'all' || q.team === ui.teamFilter; });
    var rows = list.length ? list.map(function (q) {
      var srv = bkStatusOf(q.id);
      var stTxt = srv || q.status;
      var tone = stTxt === '진행 중' ? 'live' : stTxt === '완료' ? 'done' : stTxt === '오류' ? 'error' : 'idle';
      return '' +
        '<div class="queue-row' + (stTxt === '오류' ? ' is-error' : '') + '">' +
          '<i class="dot ' + esc(q.team) + '"></i>' +
          '<div class="q-body">' +
            '<p class="q-title">' + esc(q.title) + '</p>' +
            '<p class="q-sub">' + esc(q.who) + ' · ' + esc(q.kind) +
              (q.run_kind && q.run_kind !== 'auto' ? ' · ' + esc(KIND_LABEL[q.run_kind] || q.run_kind) : '') +
              (q.repo && q.run_kind === 'coding' ? ' · ' + esc(q.repo) : '') +
              (q.waited && q.waited !== '—' ? ' · ' + esc(q.waited) : '') + '</p>' +
            (q.error ? '<p class="q-error">' + icon('alert') + esc(q.error) + '</p>' : '') +
          '</div>' +
          '<span class="task-state ' + tone + '">' + esc(stTxt) + '</span>' +
          (stTxt === '오류' ? '<button class="btn btn-sm btn-warn q-retry" data-act="queue-retry" data-id="' + esc(q.id) + '">' + icon('refresh') + '재시도</button>' : '') +
        '</div>';
    }).join('') : '<div class="empty-state">' + icon('list') + '<b>이 팀의 작업 큐가 비어 있어요</b><small>지시를 내리면 여기에 쌓입니다.</small></div>';

    var shifts = (S.shifts || []).slice(0, 6).map(function (s) {
      return '<li><span class="shift-at">' + esc(s.at) + '</span><span class="shift-text">' + esc(s.text) + '</span></li>';
    }).join('');

    return '' +
      '<section class="card queue-card" id="queue">' +
        '<div class="card-head"><h2>' + icon('list') + '팀별 작업 큐</h2><span class="sub">' + S.queue.length + '건 · 오류 ' +
          S.queue.filter(function (q) { return q.status === '오류'; }).length + '건</span></div>' +
        '<div class="filters">' + filters + '</div>' +
        '<div class="queue">' + rows + '</div>' +
        '<div class="shift-box">' +
          '<h3>' + icon('shift') + '교대 로그</h3>' +
          '<ul class="shifts">' + (shifts || '<li class="empty-line">교대 기록이 없습니다.</li>') + '</ul>' +
        '</div>' +
      '</section>';
  }

  /* ── 4-C. 팀 결과 · 승인함 ───────────────────────────────────────── */
  function viewOutputs() {
    var counts = {
      all: S.outputs.length,
      pending: S.outputs.filter(function (o) { return o.status === 'pending'; }).length,
      working: S.outputs.filter(function (o) { return o.status === 'working'; }).length,
      done: S.outputs.filter(function (o) { return o.status === 'done'; }).length
    };
    if (!counts.hasOwnProperty(ui.outFilter)) ui.outFilter = 'all';
    var filters = [['all', '전체'], ['pending', '승인 대기'], ['working', '진행 중'], ['done', '완료']].map(function (p) {
      return '<button class="filter' + (ui.outFilter === p[0] ? ' active' : '') + '" data-act="out-filter" data-id="' + p[0] + '">' +
        p[1] + '<em>' + counts[p[0]] + '</em></button>';
    }).join('');

    var list = S.outputs.filter(function (o) {
      var f = ui.outFilter;
      if (f === 'all') return true;
      return o.status === f;
    });

    var pending = counts.pending;
    var done = counts.done;

    return '' +
      '<div class="stack">' +
        '<div class="summary-row">' +
          '<div class="sum-card' + (pending ? ' wait' : '') + '"><span>' + icon('approve') + '승인 대기</span><b>' + pending + ' 건</b><em>되돌리기 힘든 일만 모았습니다</em></div>' +
          '<div class="sum-card"><span>' + icon('check') + '완료 결과</span><b>' + done + ' 건</b><em>팀이 끝까지 처리</em></div>' +
          '<div class="sum-card"><span>' + icon('branch') + '진행 중</span><b>' + counts.working + ' 건</b><em>깃허브에서 검토 · 병합</em></div>' +
        '</div>' +
        (pending ? bulkBar(pending) : '') +
        bkQueueCard(3, true, 'out-queue') +
        bkRunsCard() +
        '<div class="filters">' + filters + '</div>' +
        (list.length
          ? '<div class="out-grid">' + list.map(outputCard).join('') + '</div>'
          : '<div class="card empty-state">' + icon('inbox') + '<b>이 조건에 맞는 결과가 없어요</b><small>다른 필터를 눌러 보세요. 승인 대기 ' + pending + '건이 남아 있습니다.</small><button class="btn btn-sm" data-act="out-filter" data-id="all">전체 보기</button></div>') +
        '<p class="loop-foot">' + icon('shield') + '<span>승인은 기록을 남기고, 보류한 건은 <b>다시 올리기</b>로 되돌릴 수 있습니다.</span></p>' +
      '</div>';
  }

  function bulkBar(pending) {
    return '' +
      '<div class="bulk-bar">' +
        '<div class="bulk-text"><b>승인 대기 ' + pending + '건</b><small>한 번에 확인하고 실행할 수 있어요</small></div>' +
        '<button class="btn btn-primary" data-act="bulk-open">' + icon('approve') + '전체 확인</button>' +
      '</div>';
  }

  function outputCard(o) {
    var team = teamById(o.team);
    var meta = typeMeta(o.type);
    var tone = OUT_TONE[o.status] || 'idle';
    var body = '';

    if (o.type === 'pr') {
      var pr = o.pr || {};
      var checks = pr.checks || [];
      var okN = checks.filter(function (x) { return x.ok === true; }).length;
      var badN = checks.filter(function (x) { return x.ok === false; }).length;
      var ciChip = '';
      if (checks.length) {
        ciChip = badN
          ? '<span class="ci-bad">' + icon('alert') + '검사 실패 ' + badN + '</span>'
          : (okN === checks.length
            ? '<span class="ci-ok">' + icon('check') + '검사 ' + okN + '/' + checks.length + '</span>'
            : '<span class="ci-wait">' + icon('clock') + '검사 도는 중 ' + okN + '/' + checks.length + '</span>');
      }
      body = '' +
        '<div class="pr-metrics">' +
          '<span><b>' + (Number(pr.files) || 0) + '</b>변경 파일</span>' +
          '<span><b class="up">+' + (Number(pr.add) || 0) + '</b>추가</span>' +
          '<span><b class="down">−' + (Number(pr.del) || 0) + '</b>삭제</span>' +
          ciChip +
        '</div>' +
        (pr.scope ? '<p class="pr-scope"><b>영향 범위</b> ' + esc(pr.scope) + '</p>' : '') +
        (checks.length ? '<ul class="ci-list">' + checks.map(function (ck) {
          return '<li class="' + (ck.ok === true ? 'ok' : ck.ok === false ? 'bad' : 'wait') + '">' +
            icon(ck.ok === true ? 'check' : ck.ok === false ? 'alert' : 'clock') + esc(ck.name) + '</li>';
        }).join('') + '</ul>' : '') +
        (o.url ? '<p class="pr-url">' + icon('branch') + '<span>' + esc(o.url) + '</span></p>' : '') +
        '<button class="pv-cta" data-act="pr-open" data-id="' + esc(o.id) + '">' + icon('eye') + 'PR 상세<' + '/button>';
    } else {
      body = '' +
        '<div class="slot-list">' + (o.slots || []).map(function (s) {
          return '<span class="slot">' + icon('clock') + esc(s) + '</span>';
        }).join('') + '</div>' +
        '<p class="out-note">' + esc(o.note || '승인하면 실행 큐로 넘어갑니다. 되돌리기 힘든 일은 이 화면에서만 결정합니다.') + '</p>';
    }

    var editable = o.type === 'pr';
    var actions = '';
    if (o.status === 'pending') {
      actions = '<button class="btn btn-primary btn-sm" data-act="out-approve" data-id="' + esc(o.id) + '">' + icon('approve') + '승인 기록</button>' +
        (editable ? '<button class="btn btn-sm btn-warn" data-act="out-edit" data-id="' + esc(o.id) + '">' + icon('edit') + '수정</button>' : '') +
        '<button class="btn btn-sm" data-act="out-hold" data-id="' + esc(o.id) + '">보류</button>';
    } else if (o.status === 'held') {
      actions = '<button class="btn btn-sm" data-act="out-restore" data-id="' + esc(o.id) + '">' + icon('refresh') + '다시 올리기</button>' +
        '<button class="btn btn-sm" data-act="out-copy" data-id="' + esc(o.id) + '">' + icon('copy') + '복사</button>';
    } else if (o.status === 'done') {
      actions = '<button class="btn btn-sm" data-act="out-copy" data-id="' + esc(o.id) + '">' + icon('copy') + '복사</button>' +
        '<span class="step-hint done">' + icon('check') + '완료</span>';
    } else {
      actions = '<button class="btn btn-sm" data-act="out-copy" data-id="' + esc(o.id) + '">' + icon('copy') + '복사</button>' +
        '<span class="step-hint">' + icon('clock') + (o.type === 'pr' ? '깃허브에서 검토 · 병합' : '팀이 작업 중') + '</span>';
    }

    var apObj = o.approvalId ? approvalById(o.approvalId) : null;
    var autoNow = apObj ? kindAuto(apObj.kind) : false;

    return '' +
      '<article class="out-card ' + esc(tone) + '">' +
        '<div class="out-head">' +
          '<span class="out-type ' + esc(o.type) + '">' + icon(meta.icon) + esc(meta.label) + '</span>' +
          '<span class="team-badge ' + esc(o.team) + '">' + esc(team.short || team.name) + '</span>' +
          '<span class="badge status ' + tone + '"><i class="badge-dot"></i>' + esc(OUT_LABEL[o.status]) + '</span>' +
          (autoNow ? '<span class="auto-chip" title="자율 권한: 자동 실행">' + icon('bolt') + '자동 실행</span>' : '') +
        '</div>' +
        '<h3 class="out-title">' + esc(o.title) + '</h3>' +
        '<p class="out-sub">' + esc(o.sub) + '</p>' +
        body +
        '<div class="out-foot">' +
          '<span class="out-at">' + icon('clock') + esc(o.at) + ' · ' + o.step + '단계</span>' +
          '<div class="out-actions">' + actions + '</div>' +
        '</div>' +
      '</article>';
  }

  /* ── 4-D. 루프 규칙 · 설정 ───────────────────────────────────────── */
  /* 휴대폰에서 Jin 화면 보기 — 이 PC 화면에서만 켜고 끕니다. 휴대폰(보기 전용)에는 이 카드를 그리지 않습니다. */
  function manmulFolderCard() {
    if (viewOnly() || BK.state !== 'server' || !BK.health) return '';
    return '<section class="card"><div class="card-head"><h2>만물 폴더</h2></div>' +
      '<div class="field"><input class="input" id="manmul-folder" aria-label="만물 폴더" value="' +
      esc(BK.manmulDraft == null ? BK.health.manmulFolder || '' : BK.manmulDraft) + '">' +
      '<button class="btn btn-sm" data-act="manmul-save">저장</button></div>' +
      '<p class="order-hint">사례 작성 폴더가 들어 있는 폴더의 전체 경로를 입력하세요.</p></section>';
  }

  function saveManmulFolder() {
    var input = el('manmul-folder');
    if (!input || viewOnly() || BK.manmulSaving) return;
    BK.manmulSaving = true;
    bkJson('/api/manmul-folder', { method: 'POST', body: JSON.stringify({ manmulFolder: input.value }) })
      .then(function (doc) {
        if (!doc.ok) { toast(doc.message || '저장하지 못했어요', 'alert'); return; }
        BK.health.manmulFolder = doc.manmulFolder;
        BK.manmulDraft = null;
        BK.doctor = null;
        MM.doc = null;
        MM.at = 0;
        render();
        toast(doc.envOverride ? '저장했어요. JIN_MANMUL_DIR 설정이 우선 적용됩니다.' : '만물 폴더를 저장했어요', 'check');
      }).catch(function () { toast('저장 결과를 확인하지 못했어요', 'alert'); })
      .finally(function () { BK.manmulSaving = false; });
  }

  function phoneViewCard() {
    if (viewOnly()) return '';
    var pv = (BK.health && BK.health.phoneView) || null;
    var on = !!(pv && pv.on);
    var fixed = !!(pv && pv.fixed);
    var off = BK.state !== 'server' || !pv || fixed || BK.phoneBusy;
    var body = '';
    if (BK.state !== 'server') {
      body = '<p class="order-hint">server.py 를 켜면 쓸 수 있어요.</p>';
    } else if (pv && pv.error) {
      body = '<p class="pv-warn">' + icon('alert') + '<span>' + esc(pv.error) + '</span></p>';
    } else if (on) {
      var list = (pv.addresses || []).slice(0, 3);
      body = list.length
        ? '<div class="pv-box"><span class="pv-cap">휴대폰 인터넷 주소창에 넣을 주소</span>' +
            list.map(function (a, i) {
              return '<div class="pv-line"><code class="pv-url">' + esc(a) + '</code>' +
                '<button class="btn btn-sm btn-ghost" data-act="phone-view-copy" data-url="' + esc(a) + '">' + icon('copy') + '복사</button>' +
                (list.length > 1 ? '<em>' + (i === 0 ? '먼저 이 주소' : '안 열리면 이 주소') + '</em>' : '') + '</div>';
            }).join('') + '</div>'
        : '<p class="pv-warn">' + icon('alert') + '<span>이 PC 의 와이파이 주소를 찾지 못했어요. 와이파이(또는 랜선)가 연결됐는지 확인해 주세요. 포트는 ' +
            esc(String(pv.port || '')) + ' 입니다.</span></p>';
      body += '<p class="order-hint">휴대폰을 이 PC 와 <b>같은 와이파이</b>에 연결한 뒤 여세요. 처음 켤 때 윈도우가 방화벽에서 허용할지 물으면 <b>허용</b>을 눌러야 휴대폰에서 열립니다. ' +
        '공유기가 PC 주소를 바꾸면 주소 숫자가 달라질 수 있어요 — 안 열리면 여기서 주소를 다시 확인해 주세요.' +
        (fixed ? ' 서버를 와이파이에 열어 시작해서(--host) 여기서는 끌 수 없어요. 끄려면 서버를 평소처럼(start_jin.bat) 다시 켜세요.' : '') + '</p>';
    }
    return '<section class="card pv-card" id="phone-view-card">' +
      '<div class="card-head"><h2>' + icon('phone') + '휴대폰에서 Jin 화면 보기</h2><span class="sub">' + (on ? '켜짐 · 보기 전용' : '꺼짐') + '</span></div>' +
      '<div class="rule-row"><span class="rule-ico">' + icon('eye') + '</span>' +
        '<span class="set-body"><strong>같은 와이파이의 휴대폰에서 보기</strong><small>켜면 같은 와이파이에 연결된 휴대폰에서 이 화면을 볼 수 있어요. ' +
          '휴대폰에서는 <b>보기만</b> 되고, 지시 · 승인 · 설정 · 작업방 쓰기처럼 바꾸는 일은 이 PC 화면에서만 됩니다. ' +
          '같은 와이파이의 다른 기기도 주소를 알면 볼 수 있으니, 카페처럼 여럿이 쓰는 와이파이에서는 꺼 두세요.</small></span>' +
        '<button class="switch" role="switch" aria-label="휴대폰에서 Jin 화면 보기" aria-checked="' + on + '"' +
          (off ? ' disabled' : '') + ' data-act="phone-view-toggle"></button></div>' +
      body +
    '</section>';
  }

  function bkPhoneViewToggle() {
    if (BK.state !== 'server' || viewOnly() || BK.phoneBusy || !BK.health) return;
    var pv = BK.health.phoneView || {};
    if (pv.fixed) return;
    var enable = !pv.on;
    if (enable && !window.confirm('휴대폰에서 Jin 화면 보기를 켤까요?\n\n같은 와이파이에 연결된 기기가 주소를 알면 Jin 화면을 볼 수 있어요(보기 전용). 카페처럼 여럿이 쓰는 와이파이에서는 켜지 마세요.')) return;
    BK.phoneBusy = true;
    render();
    bkJson('/api/phone-view', { method: 'POST', body: JSON.stringify({ on: enable }), timeout: 8000 }).then(function (doc) {
      if (typeof doc.on === 'boolean') {
        BK.health.phoneView = { on: doc.on, fixed: !!doc.fixed, port: doc.port || 0,
          addresses: Array.isArray(doc.addresses) ? doc.addresses : [], error: doc.ok ? '' : (doc.message || '') };
      }
      if (!doc.ok) { toast(doc.message || '휴대폰 보기 설정을 바꾸지 못했어요', 'alert'); return; }
      toast(doc.on ? '휴대폰 보기를 켰어요 — 아래 주소를 휴대폰 주소창에 넣어 주세요' : '휴대폰 보기를 껐어요');
    }).catch(function () {
      toast('휴대폰 보기 설정을 바꾸지 못했어요', 'alert');
    }).then(function () {
      BK.phoneBusy = false;
      render();
    });
  }

  /* 피클1 몫 작업방 요청 · 답을 구글 드라이브 폴더로 주고받기 (scripts/rooms_drive.py) */
  function driveState() { return (BK.health && BK.health.pickleDrive) || null; }

  function driveStatusText(d) {
    if (!d) return BK.state === 'server' ? '상태를 읽지 못했어요' : 'server.py 를 켜면 쓸 수 있어요';
    if (d.enabled !== true) return '꺼짐';
    var bits = [(d.retrySec || d.pollSec || 30) + '초마다 확인'];
    if (d.folderStatus) bits.push(d.folderStatus);
    else if (d.ready === true) bits.push('폴더 확인됨');
    if (d.last && d.last.archivePending) bits.push('답 보관 대기 ' + d.last.archivePending + '건');
    if (d.lastError) bits.push(d.lastError);
    else if (d.lastOkAt) bits.push('마지막 확인 ' + String(d.lastOkAt).slice(11, 16));
    return bits.join(' · ');
  }

  function pickleDriveCard() {
    if (viewOnly()) return '';
    var d = driveState() || {};
    var on = d.enabled === true;
    var ready = d.ready === true;
    var busy = BK.driveBusy === true;
    var off = BK.state !== 'server' || busy;
    var folder = d.folder || 'G:\\내 드라이브\\Jin_피클';
    var poll = Number(d.pollSec) || 30;
    var times = [[30, '30초'], [60, '1분'], [120, '2분'], [300, '5분'], [600, '10분']];
    if (!times.some(function (p) { return p[0] === poll; })) times.push([poll, poll + '초']);
    var pollOpts = times.map(function (p) {
      return '<option value="' + p[0] + '"' + (poll === p[0] ? ' selected' : '') + '>' + p[1] + '</option>';
    }).join('');
    var last = d.last || {};
    var body = '';
    if (BK.state !== 'server') {
      body = '<p class="order-hint">server.py 를 켜면 드라이브 폴더를 오갈 수 있어요.</p>';
    } else {
      body = '<div class="field"><input class="input" id="drive-folder" type="text" value="' + esc(folder) + '" aria-label="드라이브 폴더" placeholder="G:\\내 드라이브\\Jin_피클" />' +
        '<button class="btn btn-sm" data-act="drive-folder-save"' + (busy ? ' disabled' : '') + '>' + icon('check') + '저장</button></div>';
      if (!ready) {
        body += '<p class="pv-warn">' + icon('alert') + '<span>' + esc(d.folderError || '드라이브 폴더를 찾지 못했습니다. Drive for desktop 이 켜져 있는지, 폴더 이름이 맞는지 확인해 주세요.') + '</span></p>';
      } else if (d.lastError) {
        body += '<p class="pv-warn">' + icon('alert') + '<span>' + esc(d.lastError) + '</span></p>';
      }
      body += '<div class="rule-row"><span class="set-body"><strong>확인 주기</strong><small>기본 30초 — 짧을수록 답이 빨리 작업방에 들어갑니다</small></span>' +
        '<select class="sb-select" data-act="drive-poll" aria-label="확인 주기"' + (off ? ' disabled' : '') + '>' + pollOpts + '</select></div>';
      body += '<p class="order-hint">마지막 확인 <b>' + esc(last.at ? String(last.at).slice(11, 16) : '—') + '</b>' +
        (last.at ? ' · 요청 ' + (last.copied || 0) + '건 보냄 · 답 ' + (last.answers || 0) + '건 받음' : '') + '</p>';
    }
    return '<section class="card" id="pickle-drive-card">' +
      '<div class="card-head"><h2>' + icon('cloud') + '피클 드라이브</h2><span class="sub">' + esc(driveStatusText(d)) + '</span></div>' +
      '<div class="rule-row"><span class="rule-ico">' + icon('cloud') + '</span>' +
        '<span class="set-body"><strong>피클1 요청 · 답을 구글 드라이브로</strong><small>피클1 몫으로 답을 기다리는 단계의 요청 글만 드라이브 폴더로 복사하고, 답 폴더에 같은 이름(rN-k.answer.md)으로 올라온 답을 수신함으로 넘깁니다. 복사본의 전화번호 · 계좌번호 · 동·호수는 가립니다. 다른 방(클로드 · 코덱스 · 뮤즈 · 다츠 · 피클2~4)은 보내지 않고, 20KB를 넘는 답은 앞부분과 안내를 표시하고 원본은 _처리함에 보관합니다.</small></span>' +
        '<button class="switch" role="switch" aria-label="피클1 요청 · 답을 구글 드라이브로" aria-checked="' + on + '"' +
          (off ? ' disabled' : '') + ' data-act="drive-toggle"></button></div>' +
      body +
    '</section>';
  }

  function bkDrivePost(body, okText) {
    if (BK.state !== 'server' || viewOnly()) return;
    BK.driveBusy = true;
    render();
    bkJson('/api/pickle-drive', { method: 'POST', body: JSON.stringify(body), timeout: 15000 }).then(function (doc) {
      if (doc.status) BK.health.pickleDrive = doc.status;
      if (!doc.ok) { toast(doc.message || '피클 드라이브 설정을 바꾸지 못했어요', 'alert'); return; }
      toast(okText);
    }).catch(function () {
      toast('피클 드라이브 설정을 바꾸지 못했어요 — 서버 연결을 확인해 주세요', 'alert');
    }).then(function () {
      BK.driveBusy = false;
      render();
    });
  }

  function bkDriveToggle() {
    if (BK.state !== 'server' || viewOnly() || BK.driveBusy) return;
    var d = driveState() || {};
    var enable = d.enabled !== true;
    if (enable && !window.confirm('피클1 몫 요청을 구글 드라이브 폴더로 보낼까요?\n\n요청 글의 전화번호 · 계좌번호 · 동·호수는 가려서 복사하고, 답 폴더에 rN-k.answer.md 로 올린 답만 작업방에 넣습니다.')) return;
    bkDrivePost({ enabled: enable }, enable ? '피클 드라이브를 켰어요' : '피클 드라이브를 껐어요');
  }

  function bkDriveSaveFolder() {
    var input = el('drive-folder');
    if (!input || BK.state !== 'server' || viewOnly() || BK.driveBusy) return;
    var value = String(input.value || '').trim();
    if (!value) { toast('드라이브 폴더 경로를 적어 주세요', 'alert'); return; }
    bkDrivePost({ folder: value }, '드라이브 폴더를 저장했어요');
  }

  /* 멈춘 작업방 · 연결 오류 자동 감시 (scripts/watchdog.py) */
  function watchdogState() { return (BK.health && BK.health.watchdog) || null; }

  function watchdogStatusText(w) {
    if (!w) return BK.state === 'server' ? '상태를 읽지 못했어요' : '서버를 켜면 쓸 수 있어요';
    if (w.enabled !== true) return '꺼짐';
    var bits = [w.summary || '이상 없음'];
    var at = String(w.lastTickAt || '').slice(11, 16);
    if (at) bits.push('마지막 점검 ' + at);
    return bits.join(' · ');
  }

  function watchdogCard() {
    if (viewOnly()) return '';
    var w = watchdogState() || {};
    var on = w.enabled === true;
    var busy = BK.watchdogBusy === true;
    var more = BK.watchdogMore === true;
    var off = BK.state !== 'server' || busy;
    var stale = Number(w.staleMin) || 30;
    var pickleStale = Number(w.pickleStaleMin) || 180;
    var streak = Number(w.alertStreak) || 3;
    var cool = Number(w.cooldownMin) || 60;
    var cap = w.maxPerHour == null ? 3 : Number(w.maxPerHour);
    var quietOn = w.quietOn === true;
    var quietDefault = w.quietDefault || { start: '23:00', end: '07:00' };
    var quietStart = String(w.quietStart || quietDefault.start);
    var quietEnd = String(w.quietEnd || quietDefault.end);
    var queuedCount = Number(w.queuedCount) || 0;
    var staleTimes = [[15, '15분'], [30, '30분'], [60, '1시간'], [120, '2시간'], [360, '6시간']];
    var pickleTimes = [30, 60, 120, 180, 360, 720, 1440].map(function (n) { return [n, n + '분']; });
    var streakOptions = [];
    for (var n = 1; n <= 10; n += 1) streakOptions.push([n, n + '회']);
    var coolTimes = [[30, '30분'], [60, '1시간'], [180, '3시간'], [360, '6시간'], [720, '12시간']];
    var capTimes = [[0, '제한 없음'], [1, '한 시간 1건'], [2, '한 시간 2건'], [3, '한 시간 3건'],
                    [5, '한 시간 5건'], [10, '한 시간 10건']];
    if (!staleTimes.some(function (p) { return p[0] === stale; })) staleTimes.push([stale, stale + '분']);
    if (!pickleTimes.some(function (p) { return p[0] === pickleStale; })) pickleTimes.push([pickleStale, pickleStale + '분']);
    if (!coolTimes.some(function (p) { return p[0] === cool; })) coolTimes.push([cool, cool + '분']);
    if (!capTimes.some(function (p) { return p[0] === cap; })) capTimes.push([cap, '한 시간 ' + cap + '건']);
    var opts = function (list, now) {
      return list.map(function (p) {
        return '<option value="' + p[0] + '"' + (now === p[0] ? ' selected' : '') + '>' + p[1] + '</option>';
      }).join('');
    };
    var hourOpts = function (now) {
      var out = [];
      var picked = false;
      for (var h = 0; h < 24; h += 1) {
        var v = (h < 10 ? '0' : '') + h + ':00';
        if (now === v) picked = true;
        out.push('<option value="' + v + '"' + (now === v ? ' selected' : '') + '>' + v + '</option>');
      }
      if (!picked && now) {                  // 정각이 아닌 값(API · 설정 파일에서 온 06:30)도 그대로 보여 줍니다
        out.push('<option value="' + now + '" selected>' + now + '</option>');
      }
      return out.join('');
    };
    var issues = Array.isArray(w.issues) ? w.issues : [];
    var list = issues.map(function (i) {
      var meta = i.kind === 'room' ? (i.step ? i.step + '단계' + (i.stepName ? ' ' + i.stepName : '') : '작업방') : '연결';
      return '<li class="wd-item" data-kind="' + esc(i.kind || '') + '">' +
        '<span class="wd-what"><b>' + esc(i.label || '') + '</b><em>' + esc(meta) + '</em></span>' +
        '<span class="wd-why">' + esc(i.detail || '') + '</span></li>';
    }).join('');
    var body = '';
    if (BK.state !== 'server') {
      body = '<p class="order-hint">server.py 를 켜면 자동 감시가 60초마다 돌아갑니다.</p>';
    } else {
      body = '<p class="order-hint">마지막 점검 <b>' + esc(String(w.lastTickAt || '').slice(11, 16) || '—') + '</b>' +
        (w.lastOkAt ? ' · 마지막으로 깨끗했던 때 ' + esc(String(w.lastOkAt).slice(11, 16)) : '') + '</p>' +
        (list ? '<ul class="wd-list">' + list + '</ul>'
              : '<p class="wd-clear">' + icon('check') + '<span>' +
                (on ? '지금은 멈춘 작업방도, 연결 오류도 없습니다' : '감시가 꺼져 있어 찾지 않습니다') + '</span></p>') +
        (w.quietNow === true
          ? '<p class="order-hint">지금은 밤 쉬는 시간입니다 — 알림을 모아 두었다가 끝나면 한 장으로 보냅니다' +
            (Number(w.quietHeld) ? ' (모아 둔 알림 ' + Number(w.quietHeld) + '건)' : '') + '.</p>'
          : '') +
        (queuedCount
          ? '<p class="order-hint">카톡봇이 꺼져 있어 아직 가지 않은 알림 <b>' + queuedCount + '건</b> — 카톡봇을 켜면 함께 갑니다.</p>'
          : '') +
        '<p class="order-hint wd-sum">현재 기준 — 멈춤 <b>' + stale + '분</b> · 피클 답 대기 <b>' + pickleStale +
          '분</b> · 첫 알림 <b>연속 ' + streak + '회</b> · 같은 문제 다시 알림 <b>' + cool + '분</b> · 한 시간 <b>' +
          (cap ? cap + '건' : '제한 없음') + '</b> · 밤 <b>' +
          (quietOn ? esc(quietStart + '~' + quietEnd) + ' 조용히' : '조용히 안 함') + '</b></p>' +
        '<div class="wd-actions">' +
          '<button class="btn btn-sm btn-ghost" data-act="watchdog-tick"' + (off ? ' disabled' : '') + '>' +
            icon('refresh') + '지금 한 번 점검</button>' +
          '<button class="btn btn-sm btn-ghost" data-act="watchdog-more" aria-expanded="' + more +
            '" aria-controls="wd-details">' + (more ? '세부 설정 접기' : '세부 설정 펼치기') + '</button>' +
        '</div>' +
        '<div id="wd-details" class="wd-details"' + (more ? '' : ' hidden') + '>' +
          '<div class="rule-row"><span class="set-body"><strong>멈춤으로 볼 기준</strong>' +
            '<small>그 외 답 대기와 모든 대표 승인 대기에 적용합니다</small></span>' +
            '<select class="sb-select" data-act="watchdog-stale" aria-label="멈춤 기준 시간"' +
              (off || !on ? ' disabled' : '') + '>' + opts(staleTimes, stale) + '</select></div>' +
          '<div class="rule-row"><span class="set-body"><strong>피클 작업방 멈춤 기준</strong>' +
            '<small>피클1~4 답 대기에 적용합니다</small></span>' +
            '<select class="sb-select" data-act="watchdog-pickle-stale" aria-label="피클 작업방 멈춤 기준"' +
              (off || !on ? ' disabled' : '') + '>' + opts(pickleTimes, pickleStale) + '</select></div>' +
          '<div class="rule-row"><span class="set-body"><strong>연속 N회 보일 때 알림</strong>' +
            '<small>같은 문제가 연속으로 보이면 첫 알림을 보냅니다</small></span>' +
            '<select class="sb-select" data-act="watchdog-alert-streak" aria-label="첫 알림 연속 감지 횟수"' +
              (off || !on ? ' disabled' : '') + '>' + opts(streakOptions, streak) + '</select></div>' +
          '<div class="rule-row"><span class="set-body"><strong>같은 문제 다시 알리기</strong>' +
            '<small>문제가 그대로면 이 간격으로 한 번씩만 알립니다 (잠깐 풀렸다 다시 생긴 문제도 이 간격을 지킵니다)</small></span>' +
            '<select class="sb-select" data-act="watchdog-cooldown" aria-label="쿨다운"' +
              (off || !on ? ' disabled' : '') + '>' + opts(coolTimes, cool) + '</select></div>' +
          '<div class="rule-row"><span class="set-body"><strong>한 시간에 알리는 양</strong>' +
            '<small>넘은 알림은 버리지 않고 다음 시간으로 미룹니다</small></span>' +
            '<select class="sb-select" data-act="watchdog-max" aria-label="한 시간 알림 상한"' +
              (off || !on ? ' disabled' : '') + '>' + opts(capTimes, cap) + '</select></div>' +
          '<div class="rule-row"><span class="set-body"><strong>밤에는 조용히</strong>' +
            '<small>이 시간에는 알리지 않고 모아 두었다가, 끝나면 한 장으로 요약해 보냅니다</small></span>' +
            '<button class="switch" role="switch" aria-label="밤에는 조용히" aria-checked="' +
              quietOn + '"' + (off || !on ? ' disabled' : '') + ' data-act="watchdog-quiet"></button></div>' +
          (quietOn
            ? '<div class="rule-row"><span class="set-body"><strong>조용한 시간</strong>' +
              '<small>한국 시간 — 자정을 넘어도 됩니다</small></span><span class="wd-quiet">' +
              '<select class="sb-select" data-act="watchdog-quiet-start" aria-label="조용한 시간 시작"' +
                (off || !on ? ' disabled' : '') + '>' + hourOpts(quietStart) + '</select>' +
              '<span>~</span>' +
              '<select class="sb-select" data-act="watchdog-quiet-end" aria-label="조용한 시간 끝"' +
                (off || !on ? ' disabled' : '') + '>' + hourOpts(quietEnd) + '</select></span></div>'
            : '') +
          '<div class="rule-row"><span class="set-body"><strong>카톡봇이 꺼져 있어도 알림</strong>' +
            '<small>기본은 꺼짐 — PC 를 끄면 카톡봇도 함께 꺼지는 것이 정상이라 오탐을 줄입니다</small></span>' +
            '<button class="switch" role="switch" aria-label="카톡봇이 꺼져 있어도 알림" aria-checked="' +
              (w.watchKakaobotOff === true) + '"' + (off || !on ? ' disabled' : '') + ' data-act="watchdog-kakao-off"></button></div>' +
        '</div>';
    }
    return '<section class="card" id="watchdog-card">' +
      '<div class="card-head"><h2>' + icon('shield') + '자동 감시</h2><span class="sub">' +
        esc(watchdogStatusText(watchdogState())) + '</span></div>' +
      '<div class="rule-row"><span class="rule-ico">' + icon('alert') + '</span>' +
        '<span class="set-body"><strong>멈춘 작업방 · 연결 오류 감시</strong>' +
          '<small>일시 정지가 아닌 작업방이 기준 시간 넘게 그대로이거나, 켜 둔 연결(피클 드라이브 · 휴대폰 공기계 · 텔레그램 · 카톡봇)에 오류가 나면 카톡 나와의 채팅으로 한 번 알립니다. 방 제목 · 동·호수 · 전화번호는 알림에 싣지 않습니다.</small></span>' +
        '<button class="switch" role="switch" aria-label="멈춘 작업방 · 연결 오류 감시" aria-checked="' + on + '"' +
          (off ? ' disabled' : '') + ' data-act="watchdog-toggle"></button></div>' +
      body +
      '</section>';
  }

  function bkWatchdogBadge() {
    var badge = el('watchdog-badge');
    if (!badge) return;
    var w = watchdogState();
    if (BK.state !== 'server' || !w || w.enabled !== true) { badge.hidden = true; return; }
    badge.hidden = false;
    var n = Number(w.count) || 0;
    badge.setAttribute('data-state', n ? 'warn' : 'ok');
    var txt = el('watchdog-text');
    if (txt) txt.textContent = n ? '감시 ' + n + '건' : '감시 정상';
    var at = String(w.lastTickAt || '').slice(11, 16);
    badge.title = (n ? (w.summary || '') : '멈춘 작업방 · 연결 오류 없음') + (at ? ' · 마지막 점검 ' + at : '');
    badge.setAttribute('aria-label', '자동 감시: ' + (n ? n + '건 — ' + (w.summary || '') : '이상 없음'));
  }

  function bkLoadWatchdog() {
    if (BK.state !== 'server') return Promise.resolve();
    BK.watchdogAt = Date.now();
    return bkJson('/api/watchdog').then(function (doc) {
      if (doc && doc.ok && doc.watchdog) {
        BK.health = BK.health || {};
        BK.health.watchdog = doc.watchdog;
        bkWatchdogBadge();
      }
    }).catch(function () {});
  }

  function bkWatchdogPost(body, okText) {
    if (BK.state !== 'server' || viewOnly()) return;
    BK.watchdogBusy = true;
    render();
    bkJson('/api/watchdog', { method: 'POST', body: JSON.stringify(body), timeout: 15000 }).then(function (doc) {
      if (doc && doc.watchdog) {
        BK.health = BK.health || {};
        BK.health.watchdog = doc.watchdog;
      }
      if (!doc || !doc.ok) { toast((doc && doc.message) || '자동 감시 설정을 바꾸지 못했어요', 'alert'); return; }
      if (doc.tick) {
        var n = Number(doc.tick.notified) || 0;
        toast(n ? '점검했어요 — 카톡 알림 ' + n + '건' : '점검했어요 — ' + (doc.watchdog ? doc.watchdog.summary : '이상 없음'));
      } else {
        toast(okText);
      }
    }).catch(function () {
      toast('자동 감시 설정을 바꾸지 못했어요 — 서버 연결을 확인해 주세요', 'alert');
    }).then(function () {
      BK.watchdogBusy = false;
      bkWatchdogBadge();
      render();
    });
  }

  function bkWatchdogToggle() {
    if (BK.state !== 'server' || viewOnly() || BK.watchdogBusy) return;
    var w = watchdogState() || {};
    bkWatchdogPost({ enabled: w.enabled !== true }, w.enabled !== true ? '자동 감시를 켰어요' : '자동 감시를 껐어요');
  }

  function bkWatchdogKakaoOff() {
    if (BK.state !== 'server' || viewOnly() || BK.watchdogBusy) return;
    var w = watchdogState() || {};
    bkWatchdogPost({ watchKakaobotOff: w.watchKakaobotOff !== true },
      w.watchKakaobotOff === true ? '카톡봇 꺼짐 알림을 껐어요' : '카톡봇이 꺼져 있으면 알리도록 했어요');
  }

  function bkWatchdogTick() {
    if (BK.state !== 'server' || viewOnly() || BK.watchdogBusy) return;
    bkWatchdogPost({ tick: true }, '점검했어요');
  }

  function bkWatchdogQuiet() {
    if (BK.state !== 'server' || viewOnly() || BK.watchdogBusy) return;
    var w = watchdogState() || {};
    if (w.quietOn === true) {
      bkWatchdogPost({ quietStart: '', quietEnd: '' }, '밤 쉬는 시간을 껐어요');
      return;
    }
    var d = w.quietDefault || {};
    bkWatchdogPost({ quietStart: d.start || '23:00', quietEnd: d.end || '07:00' }, '밤 쉬는 시간을 켰어요');
  }

  /* 자동 감시 카드의 세부 설정(기준 · 쿨다운 · 상한 · 조용한 시간 · 카톡봇 꺼짐) 접기/펼치기 */
  function bkWatchdogMore() {
    BK.watchdogMore = BK.watchdogMore !== true;
    render();
  }

  /* 아침·저녁 자동 브리핑 (scripts/daily_briefing.py) */
  function briefingState() { return (BK.health && BK.health.briefing) || null; }

  function briefingStatusText(b) {
    if (!b) return BK.state === 'server' ? '상태를 읽지 못했어요' : '서버를 켜면 쓸 수 있어요';
    if (b.enabled !== true) return '꺼짐';
    var times = b.times || {};
    var bits = [];
    ['morning', 'evening'].forEach(function (slot) {
      var name = slot === 'morning' ? '아침' : '저녁';
      bits.push(name + ' ' + (times[slot] || '—') + ' ' + briefingSlotWord(b, slot));
    });
    if (b.sendKakao !== true) bits.push('카톡은 미리보기만');
    return bits.join(' · ');
  }

  /* 오늘 그 슬롯이 어떻게 되었는지 — 단계 꺼짐 · 카톡봇 꺼짐을 '보냄' 과 구분합니다. */
  function briefingSlotWord(b, slot) {
    var today = (b && b.sentToday) || {};
    var queued = (b && b.queuedToday) || {};
    var off = ((b && b.stepOff) || {})[slot] === true;
    if (today[slot]) return '보냄';
    if (queued[slot]) return '카톡봇 꺼짐';
    if (off) return '단계 꺼짐';
    return '대기';
  }

  function briefingBlock(b, slot, label, at, readOnly) {
    var latest = (b.latest || {})[slot] || null;
    var today = b.sentToday || {};
    var queued = b.queuedToday || {};
    var sentAt = String(today[slot] || '');
    var queuedAt = String(queued[slot] || '');
    var stepOff = ((b.stepOff || {})[slot] === true);
    var tag;
    if (sentAt) tag = '<span class="bf-tag on">오늘 카톡 보냄 ' + esc(sentAt.slice(11, 16)) + '</span>';
    else if (queuedAt) tag = '<span class="bf-tag queued">카톡봇 꺼짐 — 켜지면 감</span>';
    else if (stepOff) tag = '<span class="bf-tag off">단계 꺼짐 — 자동 발송 안 함</span>';
    else tag = '<span class="bf-tag">오늘 아직</span>';
    return '<div class="bf-block" data-slot="' + esc(slot) + '">' +
      '<div class="bf-head"><b>' + esc(label) + '</b><em>' + esc(at) + '</em>' +
        tag + '</div>' +
      (latest && latest.text
        ? '<pre class="bf-text">' + esc(latest.text) + '</pre>'
        : '<p class="order-hint">아직 만든 브리핑이 없습니다' +
          (readOnly ? '.' : ' — 아래 [지금 브리핑 만들기] 로 미리 볼 수 있습니다.') + '</p>') +
      '</div>';
  }

  /* 브리핑 카드 — PC 화면에서는 만들기 · 보내기 · 켜기까지, 휴대폰 보기(보기 전용)에서는
     최근 아침 · 저녁 브리핑과 오늘 발송 상태만 읽습니다(POST /api/briefing 이 막히는 화면이라
     바꾸는 버튼은 그리지 않습니다). */
  function briefingCard() {
    var b = briefingState() || {};
    var on = b.enabled === true;
    var busy = BK.briefingBusy === true;
    var readOnly = viewOnly();
    var off = BK.state !== 'server' || readOnly || busy;
    var times = b.times || {};
    var body;
    var switchRow = '';
    if (BK.state !== 'server') {
      body = '<p class="order-hint">server.py 를 켜면 아침 점검 · 저녁 검수 시각에 맞춰 브리핑이 만들어집니다.</p>';
    } else if (readOnly) {
      body = briefingBlock(b, 'morning', '아침 브리핑', times.morning || '—', true) +
        briefingBlock(b, 'evening', '저녁 브리핑', times.evening || '—', true) +
        '<p class="order-hint">휴대폰에서는 <b>보기만</b> 됩니다 — [지금 브리핑 만들기] · [카톡으로 받기] · 켜고 끄기는 PC의 Jin 화면에서 해 주세요.</p>';
    } else {
      body = briefingBlock(b, 'morning', '아침 브리핑', times.morning || '—') +
        briefingBlock(b, 'evening', '저녁 브리핑', times.evening || '—') +
        '<p class="order-hint">시각은 5단계 시간표의 <b>2단계 아침 점검 · 4단계 저녁 검수·승인</b> 시작 시각을 그대로 따릅니다. 그 단계를 시간표에서 끄면 이 브리핑도 자동으로 가지 않습니다. 같은 날 같은 브리핑은 한 번만 보내고, [지금 브리핑 만들기] 는 미리보기만 만듭니다.</p>' +
        '<div class="bf-foot">' +
          '<button class="btn btn-sm btn-ghost" data-act="briefing-make"' + (off ? ' disabled' : '') + '>' +
            icon('refresh') + '지금 브리핑 만들기</button>' +
          '<button class="btn btn-sm btn-ghost" data-act="briefing-send"' + (off || b.sendKakao !== true ? ' disabled' : '') + '>' +
            icon('bell') + '카톡으로 받기</button>' +
        '</div>';
      switchRow = '<div class="rule-row"><span class="rule-ico">' + icon('clock') + '</span>' +
        '<span class="set-body"><strong>아침 · 저녁 자동 브리핑</strong>' +
          '<small>열린 PR 과 검사 결과, 답 · 승인을 기다리는 작업방, 자동 감시 이상, 오늘 머지 건수를 짧게 모아 카톡 나와의 채팅으로 아침 · 저녁 한 번씩 남깁니다. 방 제목 · 동·호수 · 전화번호는 넣지 않습니다.</small></span>' +
        '<button class="switch" role="switch" aria-label="아침 · 저녁 자동 브리핑" aria-checked="' + on + '"' +
          (off ? ' disabled' : '') + ' data-act="briefing-toggle"></button></div>';
      switchRow += '<div class="rule-row"><span class="rule-ico">' + icon('refresh') + '</span>' +
        '<span class="set-body"><strong>브리핑 전 동기화</strong>' +
          '<small>LIVE 자료가 ' + esc(String(b.syncBeforeMin || 60)) + '분보다 오래되면 브리핑을 만들기 전에 한 번 갱신합니다.</small></span>' +
        '<button class="switch" role="switch" aria-label="브리핑 전 동기화" aria-checked="' + (b.syncBefore !== false) + '"' +
          (off ? ' disabled' : '') + ' data-act="briefing-sync-toggle"></button></div>';
    }
    return '<section class="card" id="briefing-card">' +
      '<div class="card-head"><h2>' + icon('sun') + '아침 · 저녁 브리핑</h2><span class="sub">' +
        esc(briefingStatusText(briefingState())) + '</span></div>' +
      switchRow +
      body +
      '</section>';
  }

  function bkLoadBriefing() {
    if (BK.state !== 'server') return Promise.resolve();
    BK.briefingAt = Date.now();
    return bkJson('/api/briefing').then(function (doc) {
      if (doc && doc.ok && doc.briefing) {
        BK.health = BK.health || {};
        BK.health.briefing = doc.briefing;
        render();
      }
    }).catch(function () {});
  }

  function bkBriefingPost(body, okText) {
    if (BK.state !== 'server' || viewOnly()) return;
    BK.briefingBusy = true;
    render();
    var timeout = 20000 + (body.build ? ((briefingState() || {}).syncTimeoutSec || 120) * 1000 : 0);
    bkJson('/api/briefing', { method: 'POST', body: JSON.stringify(body), timeout: timeout }).then(function (doc) {
      if (doc && doc.briefing) {
        BK.health = BK.health || {};
        BK.health.briefing = doc.briefing;
      }
      if (!doc || !doc.ok) { toast((doc && doc.message) || '브리핑을 만들지 못했어요', 'alert'); return; }
      if (doc.built) {
        var send = doc.built.send || null;
        var when = doc.built.time ? ' (' + doc.built.time + ')' : '';
        if (send && send.sentAt) toast('브리핑을 카톡으로 보냈어요' + when);
        else if (send) toast('브리핑은 만들었지만 카톡은 보내지 못했어요 — 카톡봇 폴더를 확인해 주세요', 'alert');
        else toast('브리핑을 만들었어요' + when + ' — 카톡은 시각이 되면 자동으로 갑니다');
        bkLog('briefing', (doc.built.title || '브리핑') + ' 미리보기', String(doc.built.text || '').split('\n')[0]);
      } else {
        toast(okText);
      }
    }).catch(function () {
      toast('브리핑을 만들지 못했어요 — 서버 연결을 확인해 주세요', 'alert');
    }).then(function () {
      BK.briefingBusy = false;
      render();
    });
  }

  function bkBriefingToggle() {
    if (BK.state !== 'server' || viewOnly() || BK.briefingBusy) return;
    var b = briefingState() || {};
    bkBriefingPost({ enabled: b.enabled !== true },
      b.enabled !== true ? '아침 · 저녁 브리핑을 켰어요' : '아침 · 저녁 브리핑을 껐어요');
  }

  function bkBriefingMake() {
    if (BK.state !== 'server' || viewOnly() || BK.briefingBusy) return;
    bkBriefingPost({ build: true, slot: 'auto' }, '브리핑을 만들었어요');
  }

  function bkBriefingSend() {
    if (BK.state !== 'server' || viewOnly() || BK.briefingBusy) return;
    if (!window.confirm('지금 브리핑을 카톡 나와의 채팅으로 보낼까요?\n\n오늘 그 슬롯은 다시 보내지 않습니다.')) return;
    bkBriefingPost({ build: true, slot: 'auto', send: true }, '브리핑을 카톡으로 보냈어요');
  }

  function museReviewCard() {
    if (BK.state !== 'server') return '';
    var doc = BK.museReview;
    if (!doc) return '<section class="card" id="muse-review">뮤즈 코드 검토 · 확인 중</section>';
    var cfg = doc.museReview;
    var disabled = viewOnly() || BK.museSaving ? ' disabled' : '';
    var login = doc.login;
    var account = ((BK.health.ai || {}).accounts || []).find(function (a) { return a.id === 'muse'; });
    if (login === '미확인' && account) login = account.ready ? '로그인됨' : account.reason;
    return '<section class="card" id="muse-review">' +
      '<div class="card-head"><h2>' + icon('shield') + '뮤즈 코드 검토</h2>' +
      '<span class="sub">' + esc(doc.status) + '</span></div>' +
      '<div class="rule-row"><span class="set-body"><strong>7일 뒤 꺼짐 (남은 ' + doc.daysLeft + '일)</strong>' +
      '<small>Jin PR · CI 통과 후 읽기 전용 · ' + esc(login) + '</small></span>' +
      '<button class="switch" role="switch" aria-label="뮤즈 코드 검토" aria-checked="' + cfg.enabled +
      '" data-act="muse-toggle"' + disabled + '></button></div>' +
      '<label class="rule-row"><span class="set-body"><strong>오늘 ' + doc.today + ' / ' + cfg.dailyMax +
      '회</strong><small>' + (viewOnly() ? '보기 전용 · 원문은 PC에서 확인' : '유료 · 실제 AI 실행 허용 필요') +
      '</small></span><select class="sb-select" aria-label="뮤즈 하루 상한" data-act="muse-max"' + disabled + '>' +
      [1, 2, 3, 4, 5].map(function (n) {
        return '<option value="' + n + '"' + (cfg.dailyMax === n ? ' selected' : '') + '>하루 ' + n + '회</option>';
      }).join('') + '</select></label>' +
      doc.pending.map(function (j) { return '<p class="order-hint">#' + j.number + ' · ' + esc(j.status) + '</p>'; }).join('') +
      (doc.recent.map(function (j) {
        var label = '#' + j.number + ' · ' + esc(j.sha.slice(0, 12)) +
          (j.count == null ? ' · 원문 확인' : j.count === 0 ? ' · 지적 없음' : ' · 지적 ' + j.count + '건');
        return j.text ? '<details><summary>' + label + '</summary><pre>' + esc(j.text) + '</pre></details>' :
          '<p class="order-hint">' + label + '</p>';
      }).join('') || '<p class="order-hint">아직 검토 결과가 없습니다.</p>') + '</section>';
  }

  function loadMuseReview(patch) {
    if (BK.museSaving || (patch && viewOnly())) return;
    BK.museAt = Date.now();
    var seq = BK.museSeq = (BK.museSeq || 0) + 1;
    BK.museSaving = !!patch;
    bkJson('/api/muse-review' + (patch ? '/settings' : ''),
      patch ? { method: 'POST', body: JSON.stringify(patch) } : {}).then(function (doc) {
      if (!doc.ok) throw new Error();
      if (seq !== BK.museSeq) return;
      BK.museSaving = false;
      delete doc.__status;
      var changed = JSON.stringify(doc) !== JSON.stringify(BK.museReview);
      BK.museReview = doc;
      if ((changed || patch) && el('muse-review')) el('muse-review').outerHTML = museReviewCard();
    }).catch(function () {
      if (seq !== BK.museSeq) return;
      BK.museSaving = false;
      if (patch) toast('뮤즈 검토 설정을 저장하지 못했어요', 'alert');
      if (el('muse-review')) el('muse-review').outerHTML = museReviewCard();
    });
  }

  function agentSettingsRows() {
    var ai = (BK.health && BK.health.ai) || {};
    var assignments = ai.agentAccounts;
    var roster = (BK.sched && BK.sched.teams) || S.teams;
    var disabled = BK.state !== 'server' || BK.agentSettingsBusy ? ' disabled' : '';
    var accounts = ai.accounts && ai.accounts.length ? ai.accounts : [
      { id: 'claude', label: '클로드' }, { id: 'codex', label: '코덱스1' },
      { id: 'codex2', label: '코덱스2' }, { id: 'codex3', label: '코덱스3' },
      { id: 'muse', label: '뮤즈' },
      { id: 'dots1', label: '다츠1' }, { id: 'dots2', label: '다츠2' }, { id: 'dots3', label: '다츠3' },
      { id: 'pickle1', label: '피클1' }, { id: 'pickle2', label: '피클2' },
      { id: 'pickle3', label: '피클3' }, { id: 'pickle4', label: '피클4' },
      { id: 'none', label: '부르지 않음' }
    ];
    var teamIds = assignments ? Object.keys(assignments) : roster.map(function (t) { return t.id; });
    var rows = teamIds.map(function (id) {
      var team = roster.filter(function (t) { return t.id === id; })[0] || teamById(id);
      var name = team.name || id;
      var selected = assignments
        ? accounts.filter(function (a) { return a.id === assignments[id]; })[0]
        : accounts.filter(function (a) { return a.label === team.who; })[0];
      selected = selected || accounts[accounts.length - 1];
      var options = accounts.filter(function (a) { return a.id !== 'muse' || id === 'meta'; }).map(function (a) {
        return '<option value="' + esc(a.id) + '"' + (a === selected ? ' selected' : '') + '>' + esc(a.label) + '</option>';
      }).join('');
      return '<div class="rule-row"><span class="set-body"><strong>' + esc(name) +
        (team.who ? ' · ' + esc(team.who) : '') + '</strong>' +
        (selected.reason ? '<small>' + esc(selected.reason) + '</small>' : '') +
        '</span><select class="sb-select" data-act="agent-account" data-team="' + esc(id) +
        '" aria-label="' + esc(name) + ' AI 계정"' + disabled + '>' + options + '</select></div>';
    }).join('');
    var timeout = ai.cliTimeoutSec || 600;
    var times = [60, 300, 600, 1200, 1800, 3600];
    var timeOptions = times.map(function (sec) {
      return '<option value="' + sec + '"' + (timeout === sec ? ' selected' : '') + '>' + sec / 60 + '분</option>';
    }).join('');
    if (times.indexOf(timeout) < 0) {
      timeOptions += '<option value="' + esc(timeout) + '" selected>' + esc(timeout) + '초</option>';
    }
    var limits = [
      ['heavyMax', '동시 실행 수', 2, 1, 1440],
      ['heavyMinFreePct', '최소 물리 여유 (%)', 12, 0, 100],
      ['heavyMaxCommitPct', '최대 커밋 사용 (%)', 90, 0, 100],
      ['heavyWaitMin', '최대 대기 시간 (분)', 30, 1, 1440]
    ].map(function (row) {
      var value = ai[row[0]] == null ? row[2] : ai[row[0]];
      return '<label class="rule-row"><span class="set-body"><strong>' + row[1] + '</strong></span>' +
        '<input class="sb-select" type="number" required data-act="heavy-setting" data-key="' + row[0] +
        '" min="' + row[3] + '" max="' + row[4] + '" value="' + esc(value) + '"' + disabled + '></label>';
    }).join('');
    rows += '<label class="rule-row"><span class="set-body"><strong>뮤즈 모델</strong><small>작업방 · 코드 검토 · 비우면 뮤즈 기본값</small></span>' +
      '<input class="sb-select" data-act="muse-model" maxlength="128" placeholder="기본값" value="' + esc(ai.museModel || '') + '"' + disabled + '></label>';
    return rows + limits + '<label class="rule-row"><span class="set-body"><strong>CLI 제한 시간</strong></span>' +
      '<select class="sb-select" data-act="cli-timeout" aria-label="CLI 제한 시간"' + disabled + '>' + timeOptions + '</select></label>';
  }

  function routineRuleLabel(rule) {
    if (rule === 'daily') return '매일';
    if (rule.weekdays) {
      return '매주 ' + Object.keys(ROUTINE_DAYS).filter(function (day) {
        return rule.weekdays.indexOf(day) >= 0;
      }).map(function (day) { return ROUTINE_DAYS[day]; }).join('·');
    }
    var nth = rule.monthlyNth;
    return '매달 ' + ['', '첫째', '둘째', '셋째', '넷째', '다섯째'][nth.nth] +
      ' ' + ROUTINE_DAYS[nth.weekday] + '요일';
  }

  function routineCard() {
    var data = routineData();
    var phone = viewOnly();
    var offline = BK.state !== 'server';
    var disabled = phone || offline || data.readOnly || BK.routinesBusy ? ' disabled aria-disabled="true"' : '';
    var rows = (data.items || []).map(function (item) {
      var displayOnly = item.team === 'jin';
      var last = (data.lastById || {})[item.id] || (data.recent || []).find(function (record) { return record.id === item.id; });
      var stamp = last && (last.at || last.updatedAt);
      var result = displayOnly ? '표시만' : last ? (stamp ? mdLabel(stamp.slice(0, 10)) + ' ' + stamp.slice(11, 16) + ' · ' : '') +
        last.statusLabel + (last.reason ? ' · ' + last.reason : '') : '아직 실행 기록 없음';
      var id = esc(item.id);
      return '<li class="routine-row"><div class="routine-info"><strong>' + esc(item.title) + '</strong>' +
        '<small>' + esc(routineRuleLabel(item.rule)) + ' · ' + esc(item.time) + ' · ' +
        esc(ROUTINE_TEAMS[item.team]) + (item.promptFile ? ' · ' + esc(item.promptFile) : '') + '</small>' +
        '<small class="routine-result">' + esc(result) + '</small></div>' +
        '<div class="routine-controls"><button type="button" class="switch" role="switch" aria-checked="' + item.enabled +
        '" aria-label="' + esc(item.title + ' 반복 예약') + '" data-act="routine-toggle" data-id="' + id + '"' + disabled + '></button>' +
        '<button type="button" class="btn btn-sm btn-ghost" data-act="routine-run" data-id="' + id + '"' +
        (displayOnly ? ' disabled aria-disabled="true"' : disabled) + '>지금 실행</button></div></li>';
    }).join('');
    var hint = phone ? '휴대폰 보기에서는 바꿀 수 없어요 — PC의 Jin 화면에서 해 주세요' :
      data.readOnly ? '큐를 맡은 허브에서만 변경하거나 실행할 수 있어요' :
      offline && rows ? 'PC 서버에 연결되면 켜기/끄기 · 지금 실행을 할 수 있어요' : '';
    return '<section class="card routine-card"><div class="card-head"><h2>' + icon('clock') + '반복 예약</h2>' +
      '<span class="sub">매일 · 요일 · 매달 N번째 요일 정한 시각에 담당에게 넘김</span></div>' +
      (rows ? '<ul class="routine-list">' + rows + '</ul>' : '<p class="order-hint">반복 예약이 없습니다</p>') +
      (hint ? '<p class="order-hint">' + hint + '</p>' : '') + '</section>';
  }

  function atlasCard() {
    var info = BK.atlas || {};
    var local = BK.state === 'server' && !viewOnly();
    var note = viewOnly() ? 'PC에서만 볼 수 있어요.' : !local ? 'PC 서버에 연결해 주세요.' :
      BK.atlasBusy ? '지도를 만들고 있어요…' : info.reason || '';
    return '<section class="card" id="atlas-card" aria-live="polite">' +
      '<div class="card-head"><h2>' + icon('branch') + '코드 지도</h2><span class="sub">PC 전용</span></div>' +
      '<div class="rule-row"><span class="set-body"><strong>이번 설치에서 어떤 기능이 바뀌었나요?</strong>' +
      '<small>지도 아래에서 커밋을 선택하면 바뀐 파일이 있는 상자가 표시됩니다.</small>' +
      (local && info.ready ? '<small>만든 시각 ' + esc(new Date(info.builtAt).toLocaleString('ko-KR')) +
        ' · 기준 커밋 <code>' + esc(info.head.slice(0, 8)) + '</code></small>' : '') +
      (note ? '<small>' + esc(note) + '</small>' : '') + '</span></div>' +
      (local ? '<div class="pv-line">' + (info.ready ?
        '<a class="btn btn-primary" href="/atlas/" target="_blank" rel="noopener noreferrer">' + icon('eye') + '지도 열기</a>' :
        '<button class="btn btn-primary" disabled>지도 열기</button>') +
        '<button class="btn btn-ghost" data-act="atlas-rebuild"' + (BK.atlasBusy ? ' disabled' : '') + '>' +
        icon('refresh') + '지도 새로 만들기</button></div>' : '') + '</section>';
  }

  function loadAtlas(build) {
    if (BK.state !== 'server' || viewOnly() || BK.atlasBusy || !el('atlas-card')) return;
    function paint() {
      if (el('atlas-card')) el('atlas-card').outerHTML = atlasCard();
    }
    if (build) { BK.atlasBusy = true; paint(); }
    var request = build ? bkJson('/api/atlas/rebuild', { method: 'POST', timeout: 135000 }) :
      bkJson('/api/atlas/status');
    BK.atlasRequest = request;
    request.catch(function () { return { reason: '지도 상태를 확인하지 못했어요.' }; }).then(function (doc) {
      if (request !== BK.atlasRequest) return;
      BK.atlasBusy = false;
      BK.atlas = doc.message ? { reason: doc.message } : doc;
      paint();
    });
  }

  function viewSettings() {
    var st = S.settings;
    var limit = st.limit.threshold;

    var scheduleRows = (st.schedule || []).map(function (sc) {
      var m = stepMeta(sc.n);
      var range = stepRange(sc.n);
      return '' +
        '<div class="sch-row' + (sc.on ? '' : ' off') + '">' +
          '<span class="sch-n">' + sc.n + '</span>' +
          '<div class="sch-body"><strong>' + esc(m.title) + '</strong><small>' + esc(m.desc) + '</small></div>' +
          '<label class="time-wrap"><span class="sr-only">' + sc.n + '단계 시작 시각</span>' +
            '<input type="text" class="time-input" id="sch-time-' + sc.n + '" data-act="sched-time" data-n="' + sc.n + '" value="' + esc(sc.start) + '" maxlength="5" inputmode="numeric" placeholder="00:00" aria-label="' + sc.n + '단계 시작 시각" />' +
            '<em>~ ' + esc(range.end) + '</em>' +
          '</label>' +
          '<button class="switch" role="switch" aria-checked="' + (sc.on ? 'true' : 'false') + '" aria-label="' + esc(m.title) + ' 자동 실행" data-act="sched-step-toggle" data-n="' + sc.n + '"></button>' +
        '</div>';
    }).join('');

    /* 연결 상태는 동기화가 확인해 온 값을 보여 주기만 합니다.
       전에는 스위치였지만 눌러도 이 화면의 표시만 바뀌고 실제 연결은 그대로여서, 상태 표시로 바꿨습니다. */
    function connRow(c) {
      var key = c.state === 'off' ? 'off' : c.state === 'check' ? 'check' : c.state === 'limit' ? 'limit' : 'on';
      var label = key === 'off' ? '꺼짐' : key === 'check' ? '확인 필요' : key === 'limit' ? '한도' : '연결됨';
      return '' +
        '<div class="set-row">' +
          '<span class="set-body"><strong>' + esc(c.name) + '</strong><small>' + esc(c.detail) + '</small></span>' +
          '<span class="state-tag ' + key + '">' + label + '</span>' +
        '</div>';
    }
    var connections = st.connections || [];
    var groupNames = [];
    connections.forEach(function (c) {
      var g = c.group || '자료';
      if (groupNames.indexOf(g) < 0) groupNames.push(g);
    });
    var groups = groupNames.map(function (g) {
      var rows = connections.filter(function (c) { return (c.group || '자료') === g; }).map(connRow).join('');
      return '<p class="set-group-title">' + esc(g) + '</p>' + rows;
    }).join('') || '<p class="order-hint">연결된 곳이 없습니다.</p>';

    var autonomy = st.autonomy || [];
    var autoN = autonomy.filter(function (a) { return a.mode === 'auto'; }).length;
    var autoRows = autonomy.map(function (a) {
      return '' +
        '<div class="auto-row" data-mode="' + esc(a.mode) + '">' +
          '<span class="set-body"><strong>' + esc(a.label) + '</strong><small>' + esc(a.desc) + '</small></span>' +
          '<div class="seg-ctl" role="group" aria-label="' + esc(a.label) + ' 자율 권한">' +
            '<button class="seg-btn' + (a.mode === 'auto' ? ' on auto' : '') + '" data-act="autonomy-set" data-id="' + esc(a.id) + '" data-mode="auto" aria-pressed="' + (a.mode === 'auto') + '">자동</button>' +
            '<button class="seg-btn' + (a.mode === 'ask' ? ' on ask' : '') + '" data-act="autonomy-set" data-id="' + esc(a.id) + '" data-mode="ask" aria-pressed="' + (a.mode === 'ask') + '">승인</button>' +
          '</div>' +
        '</div>';
    }).join('');

    var budget = st.budget || null;
    var budgetPct = budget && budget.limit ? Math.round(budget.used / budget.limit * 100) : 0;
    var budgetCap = (budget && budget.caption) || '오늘 공용 한도';
    var avgUse = averageTeamUsage(S.teams);
    var gauge = budget
      ? '<div class="meter-top"><span>' + esc(budgetCap) + '</span><b>' + budget.used + (budget.limit ? ' / ' + budget.limit : '') + ' 호출</b></div>' +
        '<div class="meter"><i style="width:' + (budget.limit ? budgetPct : 100) + '%;' + (budget.limit ? '' : 'opacity:.45') + '"></i></div>' +
        (budget.note ? '<p class="meter-note">' + esc(budget.note) + '</p>' : '')
      : '<div class="meter-top"><span>팀 평균 사용률</span><b>' + avgUse + '%</b></div>' +
        '<div class="meter"><i style="width:' + Math.min(100, avgUse) + '%"></i></div>' +
        '<p class="meter-note">계정별 실제 사용량은 아래 계정 사용량 카드에서 봅니다.</p>';
    var todayTeam = S.teams.map(function (t) {
      return '<div class="limit-cell"><span>' + esc(t.who) + '</span><b>' + esc(usageText(t)) + '</b></div>';
    }).join('');

    var modeSrc = ((META.sources) || []).map(function (s) {
      return '<li><b>' + esc(s.label) + '</b><span>' + esc(s.detail) + '</span>' + (s.at ? '<em>' + esc(s.at) + '</em>' : '') + '</li>';
    }).join('');

    return '' +
      '<div class="settings">' +
        '<div class="col">' +
          museReviewCard() +
          atlasCard() +
          '<section class="card mode-card">' +
            '<div class="card-head"><h2>' + icon('link') + '데이터 모드</h2><span class="sub">' +
              (MODE === 'live' ? 'LIVE · 동기화 ' + esc(META.generatedLabel || '—') : 'DEMO') + '</span></div>' +
            '<div class="mode-switch" role="group" aria-label="데이터 모드">' +
              '<button class="mode-btn' + (MODE === 'live' ? ' on' : '') + '" data-act="mode-set" data-mode="live" aria-pressed="' + (MODE === 'live') + '">' +
                icon('bolt') + '<b>LIVE 데이터</b><small>data/live-state.json</small></button>' +
              '<button class="mode-btn' + (MODE === 'demo' ? ' on' : '') + '" data-act="mode-set" data-mode="demo" aria-pressed="' + (MODE === 'demo') + '">' +
                icon('doc') + '<b>데모 데이터</b><small>data/mock-state.js</small></button>' +
            '</div>' +
            (MODE === 'live'
              ? '<ul class="mode-src">' + modeSrc + '</ul>' +
                '<p class="mode-note">' + icon('clock') + '마지막 동기화 <b>' + esc(META.generatedLabel || '—') + '</b>' +
                  ((META.collector && META.collector.collectedAt) ? ' · 원천 수집 ' + esc(String(META.collector.collectedAt).slice(11, 16)) : '') + '</p>' +
                '<button class="btn btn-sm" data-act="live-refresh">' + icon('refresh') + '지금 새로고침</button>'
              : '<p class="mode-note">' + icon('alert') + '데모 데이터로 보고 있습니다.' +
                (BOOT.error ? ' (LIVE 불러오기 실패: ' + esc(BOOT.error) + ')' : '') + '</p>' +
                '<button class="btn btn-sm" data-act="mode-set" data-mode="live">' + icon('bolt') + 'LIVE 데이터로 전환</button>') +
            '<p class="order-hint">LIVE는 저장소의 <b>data/live-state.json</b> 하나만 읽습니다. 동·호수·고객 이름·금액은 이 파일에 넣지 않습니다.</p>' +
          '</section>' +
          '<section class="card doctor-card" id="doctor-card">' +
            '<div class="card-head"><h2>' + icon('shield') + 'PC 환경 진단</h2><span class="sub">Doctor · 이 PC 가 24시간 돌 수 있는지</span></div>' +
            '<div id="doctor-body"></div>' +
            '<div class="doc-acts">' +
              '<button class="btn btn-sm" data-act="doctor-run">' + icon('shield') + '내 PC 연결 점검 (Doctor)</button>' +
              '<span class="sc-hint">절대 경로 · 계정은 내보내지 않습니다</span>' +
            '</div>' +
          '</section>' +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('clock') + '5단계 일별 루프 시간표</h2><span class="sub">' +
              st.schedule.filter(function (s) { return s.on; }).length + ' / 5 켜짐</span></div>' +
            '<div class="sch-list">' + scheduleRows + '</div>' +
            '<p class="order-hint">시작 시각을 바꾸면 루프 바와 현재 단계가 바로 따라갑니다. 끈 단계는 루프에서 건너뜁니다.' +
              (BK.state === 'server' ? ' PC 서버의 24시 자동 루프도 이 시간표로 단계를 셉니다.' : ' 서버가 없어 이 브라우저에만 남습니다.') + '</p>' +
          '</section>' +
          routineCard() +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('link') + '연결 상태</h2><span class="sub">' +
              st.connections.filter(function (c) { return c.state !== 'off'; }).length + '개 연결</span></div>' +
            groups +
            (MODE === 'live'
              ? '<p class="order-hint">연결 상태는 동기화할 때 다시 확인합니다 · 마지막 확인 <b>' + esc(META.generatedLabel || '—') + '</b></p>' +
                '<button class="btn btn-sm" data-act="sync-now">' + icon('refresh') + '지금 다시 확인</button>'
              : '<p class="order-hint">데모 데이터의 예시입니다.</p>') +
          '</section>' +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('bell') + '화면 · 알림</h2><span class="sub">이 브라우저에만 저장</span></div>' +
            '<div class="rule-row">' +
              '<span class="rule-ico">' + icon('cal') + '</span>' +
              '<span class="set-body"><strong>주간 루프 스트립 표시</strong><small>일별 루프 상단에 월~일 7일 상태를 보여 줍니다</small></span>' +
              '<button class="switch" role="switch" aria-checked="' + (st.weekStrip ? 'true' : 'false') + '" aria-label="주간 루프 스트립" data-act="week-toggle"></button>' +
            '</div>' +
            '<div class="rule-row">' +
              '<span class="rule-ico">' + icon('bell') + '</span>' +
              '<span class="set-body"><strong>루프 시작 알림</strong><small>지금 단계가 바뀌면 열어 둔 이 화면에 알려 줍니다</small></span>' +
              '<button class="switch" role="switch" aria-checked="' + (st.notify && st.notify.start ? 'true' : 'false') + '" aria-label="루프 시작 알림" data-act="notify-toggle" data-id="start"></button>' +
            '</div>' +
            '<div class="rule-row">' +
              '<span class="rule-ico">' + icon('approve') + '</span>' +
              '<span class="set-body"><strong>승인 요청 알림</strong><small>승인할 일이 새로 들어오면 열어 둔 이 화면에 알려 줍니다</small></span>' +
              '<button class="switch" role="switch" aria-checked="' + (st.notify && st.notify.approve ? 'true' : 'false') + '" aria-label="승인 요청 알림" data-act="notify-toggle" data-id="approve"></button>' +
            '</div>' +
            '<p class="order-hint">알림은 Jin 화면을 열어 둔 동안 그 화면에만 뜹니다.</p>' +
            '<p class="order-hint">키보드 · <b>ESC</b> 시트 닫기 · <b>1~4</b> 화면 이동</p>' +
          '</section>' +
        '</div>' +
        '<div class="col">' +
          '<section class="card t3-card" id="t3-card">' +
            '<div class="card-head"><h2>' + icon('loop') + 'T3 라운드 루프 · 중단 조건</h2><span class="sub">최대 <b id="t3-max">' +
              loopRules().maxRounds + '</b>라운드</span></div>' +
            '<p class="t3-lede">코딩 지시는 <b>1 · 만들기 → 2 · 검토하기 → 판정</b> 순서로 돌고, 통과하지 못하면 고칠 점을 들고 1번으로 돌아갑니다.</p>' +
            '<div class="t3-rules" id="t3-rules">' + t3RuleRows() + '</div>' +
            '<div class="rule-row" style="margin-top:12px">' +
              '<span class="rule-ico">' + icon('refresh') + '</span>' +
              '<span class="set-body"><strong>최대 라운드</strong><small>다 돌면 멈추고 결과를 알려 줍니다 (1~5)</small></span>' +
              '<span class="stepper" role="group" aria-label="최대 라운드">' +
                '<button type="button" data-act="t3-rounds" data-delta="-1" aria-label="최대 라운드 줄이기"' +
                  (loopRules().maxRounds <= 1 ? ' disabled' : '') + '>−</button>' +
                '<b id="t3-rounds">' + loopRules().maxRounds + '</b>' +
                '<button type="button" data-act="t3-rounds" data-delta="1" aria-label="최대 라운드 늘리기"' +
                  (loopRules().maxRounds >= 5 ? ' disabled' : '') + '>+</button>' +
              '</span>' +
            '</div>' +
            '<p class="order-hint">테스트 0건 · 고칠 점 0건이면 1라운드에 통과합니다. 통과해도 커밋·PR은 이 엔진이 하지 않습니다.</p>' +
            loopSavedText() +
            '<div class="t3-foot"><span class="sc-hint">' + icon('shield') + '바꾸면 바로 <b>/api/runtime</b> 에 저장되고 실행부터 적용됩니다</span>' +
              '<button class="btn btn-sm btn-ghost" data-act="t3-open-order">' + icon('bolt') + 'T3 루프로 지시하기</button></div>' +
            '<div class="rule-row"><span class="rule-ico">' + icon('shield') + '</span>' +
              '<span class="set-body"><strong>실제 AI 실행 허용</strong><small>켜야 코딩 지시의 만들기 단계가 팀에 배정된 AI 계정(클로드 · 코덱스1·2·3)의 CLI 를 실제로 부릅니다. 다츠1~3 · 피클1~4 는 CLI 없이 앱에서 답을 받아 옵니다(자동 실행 아님). 꺼져 있으면 로컬 점검만 하고 구독 사용량을 쓰지 않습니다. ' +
                'AI 는 돌고 있는 폴더가 아니라 따로 꺼낸 작업 폴더(jin-ai/… 브랜치)에서 고치고, 바뀐 게 있으면 그 폴더를 남겨 둡니다. ' +
                '자동 실행을 켠 작업방의 클로드 · 코덱스 · 뮤즈 단계도 이 스위치가 켜져 있을 때만 실행합니다.</small></span>' +
              '<button class="switch" role="switch" aria-label="실제 AI 실행 허용" aria-checked="' + (!!(BK.health && BK.health.ai && BK.health.ai.allowLiveCli)) + '"' +
                (BK.state !== 'server' ? ' disabled' : '') + ' data-act="live-ai-toggle"></button></div>' +
            agentSettingsRows() +
          '</section>' +
          manmulFolderCard() +
          phoneViewCard() +
          pickleDriveCard() +
          watchdogCard() +
          '<section class="card auto-card">' +
            '<div class="card-head"><h2>' + icon('bolt') + '자율 권한 매트릭스</h2><span class="sub">자동 <b>' + autoN + '</b> · 승인 <b>' + (autonomy.length - autoN) + '</b></span></div>' +
            '<p class="auto-lead">AI 팀이 어디까지 스스로 하고, 어디서 대표님을 부를지 정합니다. <b>되돌리기 힘든 일</b>은 승인을 권장합니다.</p>' +
            '<div class="auto-list">' + autoRows + '</div>' +
            '<p class="order-hint">바꾼 권한은 승인함의 <b>자동 실행</b> 표시에 바로 반영됩니다.</p>' +
          '</section>' +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('bolt') + '한도 교대 규칙</h2><span class="sub">' +
              (limitAuto() ? limit + '% 기준' : '꺼짐 · 기준 ' + limit + '%') + '</span></div>' +
            '<div class="limit-row">' +
              '<div class="limit-gauge">' + gauge + '</div>' +
              '<label class="limit-input"><span>교대 기준</span><input class="input num-input" type="number" min="40" max="95" step="5" id="limit-threshold" value="' + limit + '" data-act="limit-threshold" /><em>%</em></label>' +
            '</div>' +
            '<div class="rule-row">' +
              '<span class="rule-ico">' + icon('shift') + '</span>' +
              '<span class="set-body"><strong>한도에 닿으면 다음 모델로 교대</strong><small>' +
                (limitAuto()
                  ? '클로드 → 코덱스1 → 코덱스2 → 코덱스3 → 피클 · 레몬 순서로 넘깁니다'
                  : '꺼 둬서 한도를 넘어도 지시한 팀이 그대로 맡습니다 · 일시정지한 팀은 그대로 비켜 갑니다') +
                (st.limit.reset ? ' · ' + esc(st.limit.reset) + ' 리셋' : '') + '</small></span>' +
              '<button class="switch" role="switch" aria-checked="' + (limitAuto() ? 'true' : 'false') + '" aria-label="한도 교대 규칙" data-act="limit-toggle"></button>' +
            '</div>' +
            '<p class="order-hint">' + (BK.state === 'server'
              ? '기준과 스위치는 PC 서버에 저장되고, 서버가 새 지시를 맡길 팀을 고를 때 그대로 따릅니다.'
              : '서버가 없어 이 브라우저에만 남습니다.') + '</p>' +
            '<div class="limit-grid">' + todayTeam + '</div>' +
          '</section>' +
          '<section class="card sched-card" id="sched-card">' +
            '<div class="card-head"><h2>' + icon('loop') + '24시 자동 루프</h2><span class="sub">스케줄러 · 큐 워커</span></div>' +
            '<div id="sched-card-body"></div>' +
          '</section>' +
          '<section class="card">' +
            '<div class="save-bar">' +
              '<span class="hint">' + (viewOnly()
                ? '휴대폰에서는 화면 · 알림 설정만 바꿀 수 있고, 이 휴대폰에만 남습니다.'
                : BK.state === 'server'
                  ? '바꾼 설정은 바로 저장됩니다 · 시간표 · 권한 · 한도 교대 · 팀 일시정지는 PC 서버에도 남습니다.'
                  : '서버가 없어 바꾼 설정은 이 브라우저에만 남습니다.') + '</span>' +
              '<span class="save-actions">' +
                '<button class="btn btn-ghost btn-sm" data-act="reset-demo">' + icon('refresh') + (ui.resetArmed ? '한 번 더 누르면 되돌립니다' : (MODE === 'live' ? 'LIVE 값으로 되돌리기' : '데모 초기화')) + '</button>' +
                '<button class="btn btn-primary btn-sm" data-act="save-settings">' + icon('check') + '저장</button>' +
              '</span>' +
            '</div>' +
          '</section>' +
        '</div>' +
      '</div>';
  }

  /* ── 5. 렌더 ─────────────────────────────────────────────────────── */
  /* 만물 현황판은 Jin 서버에서만 읽습니다. 브라우저 저장소에는 넣지 않습니다. */
  var MM = { doc: null, at: 0, busy: false, error: false, channel: '', page: 0 };

  function refreshManmul(force) {
    if (BK.state !== 'server' || MM.busy || (!force && Date.now() - MM.at < 60000)) return;
    MM.busy = true;
    if (force || !BK.routines) bkLoadRoutines();
    if (force) render();
    bkJson('/api/manmul').then(function (doc) {
      if (!doc.ok || !doc.sources) throw new Error();
      MM.doc = doc;
      MM.error = false;
    }).catch(function () {
      MM.error = true;
      MM.doc = null;
    }).then(function () {
      MM.at = Date.now();
      MM.busy = false;
      if (ui.tab === 'manmul') render();
    });
  }

  function mmFailures(routines) {
    return (routines.items || []).map(function (item) {
      var last = (routines.lastById || {})[item.id];
      return last && ['failed', 'missed', 'timeout'].indexOf(last.status) >= 0
        ? { item: item, last: last } : null;
    }).filter(Boolean);
  }

  function retryManmul(id) {
    if (viewOnly() || BK.state !== 'server' || BK.routinesBusy || !MM.doc || !MM.doc.local) return;
    var data = routineData();
    var row = mmFailures(data).find(function (r) { return r.item.id === id; });
    if (!row || data.readOnly || !row.item.enabled) return;
    if (!window.confirm(row.item.title + '\n지금 한 번 실행할까요? 이미 처리된 설치·게시·발송이 없는지 먼저 확인하세요.')) return;
    bkRoutineAction(id, 'run-now', undefined, { at: row.last.at, status: row.last.status });
  }

  function mmRoutines() {
    if (!BK.routines) return '<p>예약 기록을 확인하고 있습니다.</p>';
    var data = routineData();
    var failures = mmFailures(data);
    var today = (data.today || {}).items || [];
    return '<p>오늘 예약 ' + today.length + '건 · 작업별 마지막 결과 기준</p>' +
      (failures.map(function (r) {
        var can = !viewOnly() && MM.doc.local && !data.readOnly && r.item.enabled;
        return '<div class="mm-row"><div><b>' + esc(r.item.title) + '</b><small>' +
          esc(r.last.date) + ' · ' + esc(r.last.statusLabel || r.last.status) + '</small></div>' +
          (can ? '<button class="btn btn-sm" data-act="manmul-retry" data-id="' + esc(r.item.id) + '"' +
            (BK.routinesBusy ? ' disabled' : '') + '>재실행</button>' :
            '<small>' + (r.item.enabled ? 'PC에서 확인' : '예약 꺼짐') + '</small>') + '</div>';
      }).join('') || '<p>최근 실패·누락·시간 초과가 없습니다.</p>') +
      '<button class="btn btn-sm btn-ghost" data-tab="loop">예약 전체 보기 ↗</button>';
  }

  function mmPromo(p) {
    var channels = Object.keys(p.channels);
    var list = p.items.filter(function (item) { return !MM.channel || item.linked.indexOf(MM.channel) < 0; });
    var pages = Math.max(1, Math.ceil(list.length / 6));
    MM.page = Math.min(pages - 1, Math.max(0, MM.page));
    var start = MM.page * 6;
    function metricDraft(label, value) {
      return '<div><small>' + label + '</small><strong>' + value + '</strong></div>';
    }
    var drafts = MM.doc.manuscripts;
    return (drafts ? '<div class="mm-numbers">' + metricDraft('현장 폴더', drafts.folders) +
      metricDraft('코덱스 초안', drafts.drafts) + metricDraft('블로그 원고', drafts.blog) +
      metricDraft('문서 미확인', drafts.noText) + '</div><small>최근 30일 · 현장 날짜별 폴더 기준 · 원고 수와 게시 기록은 별도 집계</small>' : '') +
      '<p>최근 30일 · 현장·공정 표기 ' + p.count + '종 · 채널별 링크가 있는 항목 수</p>' +
      '<div class="mm-channels">' + channels.map(function (ch) {
        return '<button data-mm-filter="' + esc(ch) + '" aria-pressed="' + (MM.channel === ch) + '">' +
          esc(ch) + '<b>' + p.channels[ch] + '</b></button>';
      }).join('') + '</div><p>' + (MM.channel ? esc(MM.channel) + ' 링크 미확인 ' + list.length + '건 · 다시 누르면 전체' :
        '채널을 누르면 해당 링크가 없는 기록만 표시합니다.') + '</p>' +
      list.slice(start, start + 6).map(function (item) {
        return '<div class="mm-row"><b>' + esc(item.date.slice(5)) + ' · ' + esc(item.kind) +
          (item.line ? '<small>원장 ' + item.line + '행</small>' : '<small>기록 ' + item.number + '</small>') + '</b><div>' +
          esc(item.linked.join(' · ') || '기록 링크 없음') +
          (item.check.length ? '<small class="mm-warn">확인 필요 · ' + esc(item.check.join(' · ')) + '</small>' : '') +
          '</div></div>';
      }).join('') +
      '<div class="mm-pager"><button data-mm-page="-1"' + (!start ? ' disabled' : '') + '>이전</button>' +
      (MM.page + 1) + ' / ' + pages + '<button data-mm-page="1"' + (MM.page + 1 >= pages ? ' disabled' : '') +
      '>다음</button></div><small>홍보_게시기록.md의 동일 표기를 묶습니다. 링크 누락만으로 미게시를 확정할 수 없습니다.</small>';
  }

  document.addEventListener('click', function (event) {
    var t = event.target.closest('[data-mm-filter], [data-mm-page]');
    if (!t || !MM.doc || ui.tab !== 'manmul') return;
    var channel = t.getAttribute('data-mm-filter');
    if (channel) { MM.channel = MM.channel === channel ? '' : channel; MM.page = 0; }
    else MM.page += Number(t.getAttribute('data-mm-page'));
    var box = el('mm-promo');
    box.innerHTML = mmPromo(MM.doc.sources.promo.value);
    var next = box.querySelector(channel ? '[data-mm-filter="' + channel + '"]' : '.mm-pager button:not(:disabled)');
    if (next) next.focus({ preventScroll: true });
  });

  function viewManmul() {
    if (BK.state !== 'server') return '<section class="mm-panel">만물 현황은 PC의 Jin 서버에 연결하면 표시됩니다.</section>';
    var doc = MM.doc;
    var refresh = '<button class="btn btn-sm" data-act="manmul-refresh"' + (MM.busy ? ' disabled' : '') +
      '>' + (MM.busy ? '확인 중…' : '다시 점검') + '</button>';
    if (!doc) return '<section class="mm-panel" role="status">' + (MM.error ? '집계 연결을 확인하세요. ' + refresh : '업무 기록을 읽고 있습니다…') + '</section>';
    var src = doc.sources;
    function block(key, draw) {
      var s = src[key];
      if (!s || s.error) return '<p class="mm-warn">' + esc(s && s.error || '연결 확인 필요') + '</p>';
      return draw(s.value, s.stale) + '<small' + (s.stale ? ' class="mm-warn"' : '') + '>' +
        (s.stale ? '48시간 경과 · ' : '') + esc(s.at.slice(0, 16).replace('T', ' ')) + ' 기준</small>';
    }
    function panel(title, body, wide) {
      return '<section class="mm-panel' + (wide ? ' mm-wide' : '') + '"><h2>' + title + '</h2>' + body + '</section>';
    }
    function metric(label, value) {
      return '<div><small>' + label + '</small><strong>' + (value == null ? '—' : value) + '</strong></div>';
    }
    var bot = doc.bot;
    var field = src.field.value;
    var failures = BK.routines ? mmFailures(BK.routines).length : null;
    return '<div class="mm-board"><section class="mm-overview mm-wide"><div class="mm-heading"><b>' +
      esc(doc.at.slice(0, 16).replace('T', ' · ')) + ' KST · ' + (doc.local ? 'PC' : '조회 전용') + '</b>' + refresh +
      '</div><div class="mm-numbers">' + metric('오늘 장부 작업', field && !src.field.stale ? field.today : null) +
      metric('최근 7일 완료', field && !src.field.stale ? field.week : null) +
      metric('봇 읽기 오류', bot ? bot.errors : null) + metric('재검토 예약', failures) +
      '</div></section>' +
      panel('카톡봇 연결', bot ? '<b class="' + (bot.guide ? 'mm-warn' : '') + '">' + esc(bot.label) +
        (bot.reason ? ' · ' + esc(bot.reason) : '') + '</b><p>대화방 ' + bot.total + '곳 · 발송 보류 ' + bot.held +
        '건</p><p>' + esc(bot.guide || '읽기 오류가 감지되지 않았습니다.') + '</p><small>복구 후 상단에서 다시 점검하세요.</small>' :
        '<p>상태 파일 확인 필요</p>') +
      panel('실패·누락 관리', mmRoutines()) +
      panel('현장 장부와 일정', block('field', function (v) {
        return '<p>오늘 완료 ' + v.done + ' / ' + v.today + '건 · 최근 7일 완료 중 사진 등록 ' + v.photos + '건</p>';
      }) + block('projects', function (v, stale) {
        if (stale) return '<p class="mm-warn">현장 앱 일정 갱신 필요</p>';
        return '<div class="mm-week">' + v.schedule.map(function (n, i) {
          var date = new Date(Date.parse(doc.at.slice(0, 10)) + i * 86400000);
          return metric(i ? (date.getUTCMonth() + 1) + '/' + date.getUTCDate() : '오늘', n);
        }).join('') + '</div>';
      })) +
      panel('문의와 견적', block('projects', function (v, stale) {
        return '<p>이번 달 현장 앱 등록 문의 · ' + (v.leads == null ? '접수 정보 미연결' : stale ? '갱신 필요' : v.leads + '건') + '</p>';
      }) + block('quotes', function (n) { return '<p>견적 문서 누적 <b>' + n + '건</b></p>'; })) +
      panel('계약과 미수금', block('contracts', function (v) {
        return '<p>자사 확정 ' + v.confirmed + '건 · 제안 ' + v.proposed + '건</p><p>잔액 있음 ' + v.outstanding +
          '건 · 기한 경과 ' + v.overdue + '건</p><p>' +
          (v.balance != null && doc.local ? '확인된 잔액 <b>' + v.balance.toLocaleString('ko-KR') + '원</b>' : '금액은 PC에서 확인') +
          '</p><small>확정 계약 중 금액·수금 미확인 ' + v.unknown + '건 제외</small>';
      })) +
      panel('AI 직원별 작업', block('agents', function (agents) {
        return '<small>작업방 전체 · 완료 / 배정 · 진행 방의 미완료 · 완료 시간 중앙값</small>' +
          (agents.map(function (a) { return '<div class="mm-row"><b>' + esc(a.name) + '</b><span>' +
            a.done + ' / ' + a.total + ' · 미완료 ' + a.open + ' · ' + (a.minutes == null ? '—' : a.minutes + '분') + '</span></div>'; }).join('') ||
            '<p>작업 기록 없음</p>');
      }) + '<button class="btn btn-sm btn-ghost" data-tab="rooms">작업방 열기 ↗</button>') +
      panel('홍보 채널별 현황', block('promo', function (p) { return '<div id="mm-promo">' + mmPromo(p) + '</div>'; }), true) +
      '</div>';
  }


  /* ── AI 비서실 (#office) — scripts/ai_office.py · /api/ai-office* ── */
  var OF_STATUSES = ['가동', '대기', '점검', '보류', '중지'];
  var OF_TEAM_META = {
    lead: { color: '#FACC15', ink: '#FDE047', label: '총괄' },
    A: { color: '#60A5FA', ink: '#93C5FD', label: 'A' },
    B: { color: '#34D399', ink: '#6EE7B7', label: 'B' },
    C: { color: '#A78BFA', ink: '#C4B5FD', label: 'C' },
    D: { color: '#FB923C', ink: '#FDBA74', label: 'D' },
    E: { color: '#F472B6', ink: '#F9A8D4', label: 'E' },
    F: { color: '#9CA3AF', ink: '#D1D5DB', label: 'F' }
  };
  /* 구역(서브탭)별 쪽 나눔 — 2쪽 이상인 구역은 화면 하단 고정 넘김 바(이전 · 1 / N · 다음)로 넘겨 봅니다. */
  var OF_SUBTABS = [
    { id: 'office', label: 'AI 오피스', pages: ['대표 진행률·팀 한눈에', '지금 돌아가는 일·승인 대기', '오피스 평면도·일시키기'] },
    { id: 'board', label: '팀별 보드 A~F', pages: ['A · B팀', 'C · D팀', 'E · F팀'] },
    { id: 'studio', label: '협업 스튜디오·로그·피클 답장', pages: ['협업 작업', '피클 피드백·답장·로그'] }
  ];
  var OF_STUDIO_STATUS = { todo: '할 일', doing: '진행 중', review: '검토 중', done: '완료' };
  var OF_REPLY_WHO = {
    ari: { name: '아리', handle: '@sagwa16' },
    lemon: { name: '레몬', handle: '@pikeul251' },
    pickle3: { name: '피클3', handle: '@pikeul314' }
  };
  var OF_REPLY_CHIPS = ['그대로 진행해 줘', '리뷰 반영 부탁해', '잠깐 보류', '다른 과제 배정'];
  var OF_REPLY_STATUS = { draft: '초안', saved: '저장됨', sent: '보냄' };
  /* 비서실 팀 → Jin 실행 팀(명령 큐) 기본 짝 */
  var OF_JIN_TEAM = { lead: 'lead', A: 'field', B: 'publish', C: 'field', D: 'publish', E: 'meta', F: 'promo' };
  var OF_STORE = 'jin-office-';

  function ofReadStore(key, fallback) {
    try { var v = window.sessionStorage.getItem(OF_STORE + key); return v == null ? fallback : v; } catch (e) { return fallback; }
  }
  function ofWriteStore(key, val) {
    try { window.sessionStorage.setItem(OF_STORE + key, String(val)); } catch (e) {}
  }

  var OF = {
    doc: null, at: 0, busy: false, saving: false, error: false,
    filter: '', editTeam: '', editTodo: '', editBrief: false,
    subtab: ofReadStore('subtab', 'office'),
    page: {
      office: Number(ofReadStore('page_office', 0)) || 0,
      board: Number(ofReadStore('page_board', 0)) || 0,
      studio: Number(ofReadStore('page_studio', 0)) || 0
    },
    seat: ofReadStore('seat', 'lead'),
    orderSeat: '', orderJin: '', orderText: '', orderBusy: false,
    replyWho: ofReadStore('reply_who', ''), replyMsg: '', replyContext: ''
  };
  (function () {
    var ok = OF_SUBTABS.some(function (s) { return s.id === OF.subtab; });
    if (!ok) OF.subtab = 'office';
    var def = OF_SUBTABS.filter(function (s) { return s.id === OF.subtab; })[0];
    OF.page[OF.subtab] = Math.max(0, Math.min(def.pages.length - 1, OF.page[OF.subtab] || 0));
    if (!OF_REPLY_WHO[OF.replyWho]) OF.replyWho = '';
  })();

  function officeReadOnly() { return viewOnly() || BK.state !== 'server'; }

  function officeEditing() {
    return !!(OF.editTeam || OF.editTodo || OF.editBrief || OF.orderText || (OF.replyMsg && OF.replyMsg.length));
  }

  /* 입력 칸에 커서가 있을 때 30초 자동 새로고침이 치던 글을 지우지 않게 */
  function officeTyping() {
    var a = document.activeElement;
    if (!a || !a.closest || !a.closest('#ofc-view')) return false;
    var tag = String(a.tagName || '').toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select';
  }

  function refreshOffice(force) {
    if (BK.state !== 'server' || OF.busy || (!force && Date.now() - OF.at < 30000)) return;
    OF.busy = true;
    if (force) render();
    bkJson('/api/ai-office').then(function (doc) {
      if (!doc || !doc.ok || !doc.teams) throw new Error('office');
      OF.doc = doc;
      OF.error = false;
    }).catch(function () {
      OF.error = true;
    }).then(function () {
      OF.at = Date.now();
      OF.busy = false;
      if (ui.tab === 'office' && !officeEditing() && !officeTyping()) render();
    });
  }

  function officePost(path, body, okMsg) {
    if (officeReadOnly()) {
      if (viewOnly()) viewStop();
      else toast('PC의 Jin 서버에서만 비서실을 바꿀 수 있어요', 'alert');
      return Promise.resolve(null);
    }
    if (OF.saving) return Promise.resolve(null);      /* 연타 · 더블 클릭 중복 제출 방지 */
    OF.saving = true;
    return bkJson(path, { method: 'POST', body: JSON.stringify(body) }).then(function (doc) {
      if (!doc || !doc.ok) {
        toast((doc && doc.message) || '비서실에 저장하지 못했어요', 'alert');
        return null;
      }
      OF.doc = doc;
      OF.error = false;
      OF.at = Date.now();
      if (okMsg) toast(okMsg);
      return doc;
    }).catch(function () {
      toast('Jin 서버에 닿지 못했어요', 'alert');
      return null;
    }).then(function (doc) {
      OF.saving = false;
      return doc;
    });
  }

  function officeTokens(v) {
    return String(v == null ? '' : v).split(/[·,\/&]/).map(function (s) { return s.trim(); }).filter(Boolean);
  }

  function officeMatches(assignee, target) {
    if (!target) return true;
    return officeTokens(assignee).indexOf(target) >= 0;
  }

  function officeTeamKeys(doc) {
    return (doc && doc.teamOrder && doc.teamOrder.length) ? doc.teamOrder : ['lead', 'A', 'B', 'C', 'D', 'E', 'F'];
  }

  function officeKeyLabel(key) {
    return key === 'lead' ? '총괄' : key + '팀';
  }

  function officeStatusTone(status) {
    var s = String(status || '');
    if (s.indexOf('가동') >= 0 || s.indexOf('진행') >= 0) return 'live';
    if (s.indexOf('대기') >= 0) return 'wait';
    if (s.indexOf('점검') >= 0 || s.indexOf('보류') >= 0) return 'hold';
    if (s.indexOf('중지') >= 0 || s.indexOf('오류') >= 0) return 'error';
    return 'idle';
  }

  function officeDateLabel(value) {
    var s = String(value || '');
    if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
    var d = parseDate(s);
    return s + ' (' + DOW[d.getDay()] + ')';
  }

  function officeShortOwner(name) {
    return String(name == null ? '미지정' : name).split('(')[0].trim() || '미지정';
  }

  function officeTrunc(s, n) {
    s = String(s == null ? '' : s);
    return s.length > n ? s.slice(0, n - 1) + '…' : s;
  }

  function officeWhen(value) {
    var s = String(value || '');
    if (s.length < 16) return s;
    return parseInt(s.slice(5, 7), 10) + '/' + s.slice(8, 10) + ' ' + s.slice(11, 16);
  }

  function officeAssigneeList(doc) {
    doc = doc || {};
    var list = (doc.assignees || []).slice();
    function add(v) {
      officeTokens(v).forEach(function (x) { if (list.indexOf(x) < 0) list.push(x); });
    }
    officeTeamKeys(doc).forEach(function (k) {
      var team = (doc.teams && doc.teams[k]) || {};
      add(team.assignee);
      (team.todos || []).forEach(function (todo) { add(todo.assignee); });
    });
    ((doc.briefing && doc.briefing.todos) || []).forEach(function (todo) { add(todo.assignee); });
    (doc.studioTasks || []).forEach(function (t) { add(t.owner); });
    return list;
  }

  /* 담당자별로 맡은 할 일 — 브리핑 할 일 + 팀별 할 일을 한 줄씩 모읍니다. */
  function officeRowsByAssignee(doc, who) {
    var rows = [];
    if (!doc) return rows;
    ((doc.briefing && doc.briefing.todos) || []).forEach(function (todo) {
      if (officeMatches(todo.assignee, who)) rows.push({ key: 'brief', label: '총괄 브리핑', todo: todo, brief: true });
    });
    officeTeamKeys(doc).forEach(function (key) {
      var team = doc.teams[key];
      if (!team) return;
      (team.todos || []).forEach(function (todo) {
        if (officeMatches(todo.assignee, who)) rows.push({ key: key, label: officeKeyLabel(key), todo: todo });
      });
    });
    return rows;
  }

  function officeFindTodo(teamKey, todoId) {
    var team = OF.doc && OF.doc.teams && OF.doc.teams[teamKey];
    if (!team) return null;
    var list = team.todos || [];
    for (var i = 0; i < list.length; i++) if (list[i].id === todoId) return list[i];
    return null;
  }

  function officeAssigneeSelect(current, attrs) {
    var list = officeAssigneeList(OF.doc || {});       /* 기본 담당자 + 팀·할 일에 쓰인 담당자까지 */
    if (current && list.indexOf(current) < 0) list.push(current);
    if (!list.length) list = ['미지정'];
    return '<select class="input ofc-select" ' + (attrs || '') + '>' + list.map(function (a) {
      return '<option value="' + esc(a) + '"' + (a === (current || '미지정') ? ' selected' : '') + '>' + esc(a) + '</option>';
    }).join('') + '</select>';
  }

  function officeChip(text, cls) {
    if (!text) return '';
    return '<span class="ofc-chip' + (cls ? ' ' + cls : '') + '">' + esc(text) + '</span>';
  }

  function officeFieldValue(form, name) {
    var x = form.querySelector('[name="' + name + '"]');
    return x ? x.value : '';
  }

  /* ── 진행률 · 승인 대기 · 팀 한 줄 (화면에서 실시간 재계산) ── */
  function officeBoardTodos(doc) {
    var rows = [];
    if (!doc) return rows;
    ((doc.briefing && doc.briefing.todos) || []).forEach(function (todo) {
      rows.push({ key: 'brief', team: '총괄 브리핑', todo: todo });
    });
    officeTeamKeys(doc).forEach(function (k) {
      var team = doc.teams && doc.teams[k];
      if (!team) return;
      (team.todos || []).forEach(function (todo) {
        rows.push({ key: k, team: team.name || officeKeyLabel(k), todo: todo });
      });
    });
    return rows;
  }

  function officeTeamProgress(doc, key) {
    if (!doc) return { done: 0, total: 0, pct: 0 };
    var list;
    if (key === 'lead') list = officeBoardTodos(doc).map(function (r) { return r.todo; });
    else list = ((doc.teams && doc.teams[key] && doc.teams[key].todos) || []);
    var total = list.length, done = 0;
    list.forEach(function (t) { if (t && t.done) done += 1; });
    return { done: done, total: total, pct: total ? Math.round(done / total * 100) : 0 };
  }

  /* 보드 완료 + 협업 스튜디오 가중(done 1 · review 0.75 · doing 0.5 · todo 0) */
  function officeProgress(doc) {
    var rows = officeBoardTodos(doc);
    var boardTotal = rows.length;
    var boardDone = rows.filter(function (r) { return !!(r.todo && r.todo.done); }).length;
    var st = { done: 0, review: 0, doing: 0, todo: 0 };
    var tasks = (doc && doc.studioTasks) || [];
    tasks.forEach(function (t) {
      var k = t && OF_STUDIO_STATUS[t.status] ? t.status : 'todo';
      st[k] += 1;
    });
    var studioTotal = tasks.length;
    var studioW = st.done + st.review * 0.75 + st.doing * 0.5;
    var total = boardTotal + studioTotal;
    var doneW = boardDone + studioW;
    var teams = {};
    officeTeamKeys(doc).forEach(function (k) { teams[k] = officeTeamProgress(doc, k); });
    var approvals = [];
    rows.forEach(function (r) {
      if (!r.todo || r.todo.done) return;
      if (!officeMatches(r.todo.assignee, '대표님')) return;
      var field = (r.key === 'brief' || r.key === 'B' || r.key === 'D' || r.key === 'E' || r.key === 'F') ? 'ops' : 'dev';
      approvals.push({ tag: r.team, text: r.todo.text, field: field });
    });
    tasks.forEach(function (t) {
      if (!t || t.status === 'done') return;
      if (!officeMatches(t.owner, '대표님')) return;
      approvals.push({ tag: '협업 스튜디오', text: t.title, field: 'collab' });
    });
    return {
      pct: total ? Math.round(doneW / total * 100) : 0,
      total: total,
      done: boardDone + st.done,
      active: st.review + st.doing,
      wait: (boardTotal - boardDone) + st.todo,
      board: { done: boardDone, total: boardTotal, pct: boardTotal ? Math.round(boardDone / boardTotal * 100) : 0 },
      studio: {
        done: st.done, review: st.review, doing: st.doing, todo: st.todo,
        total: studioTotal, weighted: studioW,
        pct: studioTotal ? Math.round(studioW / studioTotal * 100) : 0
      },
      teams: teams,
      approvals: approvals,
      approvalCount: approvals.length
    };
  }

  function officeTeamLine(doc, key) {
    var team = (doc && doc.teams && doc.teams[key]) || {};
    var memo = String(team.memo || '');
    var first = memo.split(/\.\s|\.\n|。/)[0] || memo;
    return officeTrunc(first.replace(/\s+/g, ' ').trim(), 88);
  }

  /* ⚡ 고속 모드(PR #90) — 같은 화면에 고속 모드 상태가 있으면 표시하고, 없으면 조용히 숨깁니다 */
  function officeFastMode() {
    try {
      if (typeof BK !== 'undefined' && BK.fastMode && typeof BK.fastMode === 'object') return BK.fastMode;
      if (typeof bkFastMode === 'function') {
        var f = bkFastMode();
        if (f && typeof f === 'object') return f;
      }
    } catch (e) {}
    return null;
  }

  function officeFastChip() {
    var f = officeFastMode();
    if (!f) return '';
    if (f.enabled) {
      return '<button type="button" class="ofc-chip ofc-fast on" data-act="go" data-tab="loop" title="고속 모드 설정 열기">⚡ 고속 모드 ON · ' +
        esc(f.effective_interval_label || f.interval_label || '1분') + '마다 반복</button>';
    }
    return '<button type="button" class="ofc-chip ofc-fast" data-act="go" data-tab="loop" title="고속 모드 설정 열기">⚡ 고속 모드 OFF · ' +
      esc(f.loop_interval_label || '30분') + ' 주기</button>';
  }

  /* ── 구역 · 쪽 넘김 ── */
  function officeSubtabDef(id) {
    for (var i = 0; i < OF_SUBTABS.length; i++) if (OF_SUBTABS[i].id === id) return OF_SUBTABS[i];
    return OF_SUBTABS[0];
  }

  function officeSubnav() {
    var btns = OF_SUBTABS.map(function (s) {
      var on = OF.subtab === s.id;
      return '<button type="button" role="tab" class="ofc-subtab' + (on ? ' active' : '') + '" data-ofc="subtab" data-subtab="' + s.id +
        '" aria-selected="' + (on ? 'true' : 'false') + '">' + esc(s.label) + '<small>' + s.pages.length + '쪽</small></button>';
    }).join('');
    return '<div class="ofc-subnav" role="tablist" aria-label="AI 비서실 구역">' + btns + '</div>';
  }

  function officePagesHTML(subtabId, pagesHtml) {
    var def = officeSubtabDef(subtabId);
    var idx = OF.page[subtabId] || 0;
    var panelHidden = OF.subtab !== subtabId ? ' hidden' : '';
    return '<div class="ofc-panel" data-ofc-panel="' + subtabId + '"' + panelHidden + '>' + pagesHtml.map(function (html, i) {
      return '<section class="ofc-page" data-ofc-page="' + subtabId + '-' + i + '" data-label="' + esc(def.pages[i] || '') + '"' +
        (i === idx ? '' : ' hidden') + '>' + html + '</section>';
    }).join('') + '</div>';
  }

  function officePager() {
    var def = officeSubtabDef(OF.subtab);
    var n = def.pages.length;
    if (n <= 1) return '';
    var idx = Math.max(0, Math.min(n - 1, OF.page[OF.subtab] || 0));
    var dots = def.pages.map(function (_, i) { return '<i' + (i === idx ? ' class="on"' : '') + '></i>'; }).join('');
    return '<div class="ofc-pager" id="ofc-pager" role="navigation" aria-label="AI 비서실 페이지 넘김">' +
      '<div class="ofc-pager-in">' +
      '<button type="button" class="ofc-pager-btn" data-ofc="page-prev"' + (idx <= 0 ? ' disabled' : '') + ' aria-label="이전 페이지">◀ 이전</button>' +
      '<span class="ofc-pager-mid"><b id="ofc-pager-label" aria-live="polite">' + (idx + 1) + ' / ' + n + ' · ' + esc(def.pages[idx]) + '</b>' +
      '<span class="ofc-pager-dots" aria-hidden="true">' + dots + '</span></span>' +
      '<button type="button" class="ofc-pager-btn" data-ofc="page-next"' + (idx >= n - 1 ? ' disabled' : '') + ' aria-label="다음 페이지">다음 ▶</button>' +
      '</div></div>';
  }

  function officeSetSubtab(id) {
    var ok = OF_SUBTABS.some(function (s) { return s.id === id; });
    if (!ok) return;
    OF.subtab = id;
    ofWriteStore('subtab', id);
    OF.editTeam = ''; OF.editTodo = ''; OF.editBrief = false;
    OF.orderSeat = ''; OF.orderText = ''; OF.orderJin = '';
    render();
    try { window.scrollTo(0, 0); } catch (e) {}
  }

  function officeGoPage(delta) {
    var def = officeSubtabDef(OF.subtab);
    var cur = OF.page[OF.subtab] || 0;
    var next = Math.max(0, Math.min(def.pages.length - 1, cur + (delta || 0)));
    if (next === cur) return;
    OF.page[OF.subtab] = next;
    ofWriteStore('page_' + OF.subtab, next);
    OF.editTeam = ''; OF.editTodo = ''; OF.editBrief = false; OF.orderSeat = '';
    render();
    try { window.scrollTo(0, 0); } catch (e) {}
  }

  /* ── 카드들: 브리핑 · 담당자 분담 · 팀 · 할 일 ── */
  function officeBriefCard(doc) {
    var b = doc.briefing || {};
    var stats = doc.stats || { teams: 0, todos: 0, done: 0, open: 0 };
    var actions = '<div class="ofc-brief-acts">' +
      (OF.editBrief ? '' :
        '<button type="button" class="btn btn-sm btn-ghost" data-ofc="brief-edit"' + (officeReadOnly() ? ' disabled' : '') + '>' + icon('edit') + '브리핑 수정</button>') +
      '<button type="button" class="btn btn-sm btn-ghost" data-ofc="refresh"' + (OF.busy ? ' disabled' : '') + '>' + icon('refresh') + (OF.busy ? '확인 중…' : '새로 읽기') + '</button>' +
      '</div>';
    var head = '<div class="card-head ofc-brief-head"><div class="ofc-brief-title">' +
      '<p class="ofc-kicker">' + icon('brief') + '총괄 실장 브리핑 · ' + esc(officeDateLabel(b.date || doc.date)) + '</p>' +
      '<h2>' + esc(b.title || '총괄 브리핑') + '</h2></div>' + actions + '</div>';
    var edit = '';
    if (OF.editBrief) {
      edit = '<form class="ofc-edit ofc-brief-edit" data-ofc-form="brief">' +
        '<label class="ofc-field"><span>제목</span><input class="input" name="title" value="' + esc(b.title || '') + '" required maxlength="120"></label>' +
        '<label class="ofc-field"><span>요약</span><textarea class="input" name="summary" rows="3" required maxlength="2000">' + esc(b.summary || '') + '</textarea></label>' +
        '<label class="ofc-field"><span>핵심 항목 <em>한 줄에 하나씩</em></span><textarea class="input" name="points" rows="5" maxlength="3000">' + esc((b.points || []).join('\n')) + '</textarea></label>' +
        '<div class="ofc-edit-row"><label class="ofc-field"><span>날짜</span><input class="input" type="date" name="date" value="' + esc(b.date || doc.date || '') + '"></label></div>' +
        '<div class="ofc-edit-acts"><button type="button" class="btn btn-sm btn-ghost" data-ofc="brief-cancel">취소</button>' +
        '<button type="submit" class="btn btn-sm btn-primary">' + icon('check') + '브리핑 저장</button></div>' +
        '<p class="ofc-hint">할 일은 카드 아래 목록에서 체크하고, 내용·담당자는 팀 카드에서 고칠 수 있어요.</p></form>';
    }
    var points = (b.points || []).length
      ? '<ul class="ofc-points">' + b.points.map(function (p) { return '<li>' + esc(p) + '</li>'; }).join('') + '</ul>'
      : '';
    var briefTodos = (b.todos || []).length
      ? '<div class="ofc-brief-todos"><div class="ofc-subhead"><b>오늘 총괄 할 일</b><span>' +
        (b.todos.filter(function (x) { return x.done; }).length) + ' / ' + b.todos.length + ' 완료</span></div><ul class="ofc-todos ofc-todos-brief">' +
        b.todos.map(function (todo, idx) {
          return '<li class="ofc-todo' + (todo.done ? ' done' : '') + '">' +
            '<label class="ofc-check"><input type="checkbox" data-ofc-check="brief-todo" data-idx="' + idx + '"' + (todo.done ? ' checked' : '') + (officeReadOnly() ? ' disabled' : '') + ' aria-label="완료 표시">' +
            '<span class="ofc-box">' + icon('check') + '</span></label>' +
            '<div class="ofc-todo-body"><span class="ofc-todo-text">' + esc(todo.text) + '</span>' +
            '<span class="ofc-todo-meta">' + officeChip(todo.assignee ? '담당 ' + todo.assignee : '', 'ofc-chip-who') +
            (todo.channel ? officeChip(todo.channel, 'ofc-chip-ch') : '') + '</span></div></li>';
        }).join('') + '</ul></div>'
      : '';
    return '<section class="card ofc-brief" id="ofc-brief">' + head +
      '<div class="ofc-stats"><span>팀 <b>' + stats.teams + '</b></span><span>할 일 <b>' + stats.todos + '</b></span>' +
      '<span>완료 <b>' + stats.done + '</b></span><span>남음 <b>' + stats.open + '</b></span></div>' +
      (edit || ('<p class="ofc-summary">' + esc(b.summary || '') + '</p>' + points)) + briefTodos + '</section>';
  }

  function officeAssignFilter(doc) {
    var who = OF.filter;
    var list = officeAssigneeList(doc);
    return '<div class="filters ofc-filters" role="group" aria-label="담당자별 필터">' +
      '<button type="button" class="filter' + (!who ? ' active' : '') + '" data-ofc="filter" data-assignee="" aria-pressed="' + (!who) + '">전체</button>' +
      list.map(function (a) {
        var mine = officeRowsByAssignee(doc, a);
        var open = mine.filter(function (r) { return !r.todo.done; }).length;
        return '<button type="button" class="filter' + (who === a ? ' active' : '') + '" data-ofc="filter" data-assignee="' + esc(a) + '" aria-pressed="' + (who === a) + '">' +
          esc(a) + (mine.length ? '<em>' + open + '/' + mine.length + '</em>' : '') + '</button>';
      }).join('') + '</div>';
  }

  function officeAssignCard(doc) {
    var who = OF.filter;
    var list = officeAssigneeList(doc);
    var chips = officeAssignFilter(doc);
    var body = '';
    if (!who) {
      body = '<div class="ofc-assign-grid">' + list.map(function (a) {
        var mine = officeRowsByAssignee(doc, a);
        if (!mine.length) return '';
        var open = mine.filter(function (r) { return !r.todo.done; }).length;
        var teams = [];
        mine.forEach(function (r) { if (teams.indexOf(r.label) < 0) teams.push(r.label); });
        return '<div class="ofc-assign-tile">' +
          '<button type="button" class="ofc-assign-pick" data-ofc="filter" data-assignee="' + esc(a) + '">' +
          '<b>' + esc(a) + '</b><em>남은 ' + open + '건 · 전체 ' + mine.length + '건</em>' + icon('arrow') + '</button>' +
          '<div class="ofc-assign-teams">' + teams.map(function (t) { return officeChip(t, 'ofc-chip-team'); }).join('') + '</div>' +
          '<ul class="ofc-assign-list">' + mine.slice(0, 3).map(function (r) {
            return '<li' + (r.todo.done ? ' class="done"' : '') + '><i>' + esc(r.label) + '</i>' + esc(r.todo.text) + '</li>';
          }).join('') + (mine.length > 3 ? '<li class="ofc-more">외 ' + (mine.length - 3) + '건</li>' : '') + '</ul></div>';
      }).join('') + '</div>';
    } else {
      var mineWho = officeRowsByAssignee(doc, who);
      var openWho = mineWho.filter(function (r) { return !r.todo.done; }).length;
      var teamsWho = [];
      mineWho.forEach(function (r) { if (teamsWho.indexOf(r.label) < 0) teamsWho.push(r.label); });
      body = '<p class="ofc-filter-note"><b>' + esc(who) + '</b> 님이 맡은 할 일 <b>' + mineWho.length + '</b>건 · 남은 <b>' + openWho +
        '</b>건 · ' + (teamsWho.length ? esc(teamsWho.join(' · ')) : '아직 맡은 일이 없어요') +
        ' <button type="button" class="ofc-link" data-ofc="filter" data-assignee="">전체 보기</button></p>';
    }
    return '<section class="card ofc-assign" id="ofc-assign"><div class="card-head"><h2>' + icon('users') + '협업 담당자별 분담</h2>' +
      '<span class="sub">누가 어떤 대화에서 무슨 일을 맡는지 한눈에</span></div>' + chips + body + '</section>';
  }

  function officeTodoRow(teamKey, todo) {
    var editing = OF.editTodo === teamKey + ':' + todo.id;
    if (editing) {
      return '<li class="ofc-todo ofc-todo-edit" data-id="' + esc(todo.id) + '">' +
        '<form class="ofc-edit" data-ofc-form="todo" data-team="' + esc(teamKey) + '" data-id="' + esc(todo.id) + '">' +
        '<label class="ofc-field"><span>할 일</span><input class="input" name="text" value="' + esc(todo.text) + '" required maxlength="300"></label>' +
        '<div class="ofc-edit-row"><label class="ofc-field"><span>담당자</span>' + officeAssigneeSelect(todo.assignee, 'name="assignee"') + '</label>' +
        '<label class="ofc-field"><span>분담 대화 / 루프</span><input class="input" name="channel" value="' + esc(todo.channel || '') + '" maxlength="120" placeholder="선택"></label></div>' +
        '<div class="ofc-edit-acts"><button type="button" class="btn btn-sm btn-ghost" data-ofc="todo-cancel">취소</button>' +
        '<button type="submit" class="btn btn-sm btn-primary">' + icon('check') + '저장</button></div></form></li>';
    }
    return '<li class="ofc-todo' + (todo.done ? ' done' : '') + '" data-id="' + esc(todo.id) + '">' +
      '<label class="ofc-check"><input type="checkbox" data-ofc-check="todo" data-team="' + esc(teamKey) + '" data-id="' + esc(todo.id) + '"' +
      (todo.done ? ' checked' : '') + (officeReadOnly() ? ' disabled' : '') + ' aria-label="완료 표시">' +
      '<span class="ofc-box">' + icon('check') + '</span></label>' +
      '<div class="ofc-todo-body"><span class="ofc-todo-text">' + esc(todo.text) + '</span>' +
      '<span class="ofc-todo-meta">' + officeChip(todo.assignee ? '담당 ' + todo.assignee : '', 'ofc-chip-who') +
      (todo.channel ? officeChip(todo.channel, 'ofc-chip-ch') : '') + '</span></div>' +
      '<span class="ofc-todo-acts">' +
      '<button type="button" class="icon-btn" data-ofc="todo-edit" data-team="' + esc(teamKey) + '" data-id="' + esc(todo.id) + '" aria-label="할 일 수정" title="수정"' + (officeReadOnly() ? ' disabled' : '') + '>' + icon('edit') + '</button>' +
      '<button type="button" class="icon-btn" data-ofc="todo-delete" data-team="' + esc(teamKey) + '" data-id="' + esc(todo.id) + '" aria-label="할 일 삭제" title="삭제"' + (officeReadOnly() ? ' disabled' : '') + '>' + icon('x') + '</button>' +
      '</span></li>';
  }

  function officeTeamEditForm(doc, key) {
    var team = (doc.teams && doc.teams[key]) || {};
    var statuses = OF_STATUSES.slice();
    if (team.status && statuses.indexOf(team.status) < 0) statuses.unshift(team.status);
    return '<form class="ofc-edit" data-ofc-form="team" data-team="' + esc(key) + '">' +
      '<label class="ofc-field"><span>팀 이름</span><input class="input" name="name" value="' + esc(team.name || '') + '" required maxlength="80"></label>' +
      '<div class="ofc-edit-row"><label class="ofc-field"><span>역할</span><input class="input" name="role" value="' + esc(team.role || '') + '" required maxlength="80"></label>' +
      '<label class="ofc-field"><span>상태</span><select class="input ofc-select" name="status">' + statuses.map(function (s) { return '<option value="' + esc(s) + '"' + (s === team.status ? ' selected' : '') + '>' + esc(s) + '</option>'; }).join('') + '</select></label></div>' +
      '<div class="ofc-edit-row"><label class="ofc-field"><span>협업 담당자 <em>여러 명은 · 로 구분</em></span><input class="input" name="assignee" list="ofc-assignee-list" value="' + esc(team.assignee || '') + '" required maxlength="120"></label>' +
      '<label class="ofc-field"><span>분담 대화 / 루프</span><input class="input" name="channel" value="' + esc(team.channel || '') + '" maxlength="120"></label></div>' +
      '<label class="ofc-field"><span>메모</span><textarea class="input" name="memo" rows="2" maxlength="1000">' + esc(team.memo || '') + '</textarea></label>' +
      '<div class="ofc-edit-acts"><button type="button" class="btn btn-sm btn-ghost" data-ofc="team-cancel">취소</button>' +
      '<button type="submit" class="btn btn-sm btn-primary">' + icon('check') + '팀 정보 저장</button></div></form>';
  }

  function officeTeamCard(doc, key) {
    var team = doc.teams[key];
    if (!team) return '';
    var all = team.todos || [];
    var matched = all.filter(function (todo) { return officeMatches(todo.assignee, OF.filter); });
    var teamHit = officeMatches(team.assignee, OF.filter);
    if (OF.filter && !teamHit && !matched.length) return '';
    var editing = OF.editTeam === key;
    var doneN = all.filter(function (todo) { return todo.done; }).length;
    var lead = key === 'lead';
    var head = '<div class="ofc-team-head">' +
      '<span class="ofc-key' + (lead ? ' lead' : '') + '">' + esc(lead ? '총괄' : key) + '</span>' +
      '<div class="ofc-team-name"><h3>' + esc(team.name) + '</h3><p>' + esc(team.role) + '</p></div>' +
      '<span class="badge status ' + officeStatusTone(team.status) + '"><i class="badge-dot"></i>' + esc(team.status) + '</span></div>';
    var meta = '<div class="ofc-team-meta">' +
      officeChip('담당 ' + (team.assignee || '미지정'), 'ofc-chip-who') +
      officeChip('대화 ' + (team.channel || '미지정'), 'ofc-chip-ch') +
      '<span class="ofc-chip ofc-chip-count">할 일 <b>' + (all.length - doneN) + '</b> / ' + all.length + ' 남음</span></div>';
    var memo = '<p class="ofc-memo' + (team.memo ? '' : ' ofc-memo-empty') + '">' + esc(team.memo || '메모가 없어요. [팀 정보 · 담당 수정]으로 적어 보세요.') + '</p>';
    var editForm = editing ? officeTeamEditForm(doc, key) : '';
    var todoNote = '';
    if (OF.filter && !matched.length) {
      todoNote = '<p class="ofc-empty">' + esc(OF.filter) + ' 님이 맡은 할 일은 이 팀에 없어요.' + (teamHit ? ' 팀 담당에는 포함돼 있어요.' : '') + '</p>';
    } else if (!all.length) {
      todoNote = '<p class="ofc-empty">아직 할 일이 없어요. 아래에서 새 할 일을 더해 보세요.</p>';
    }
    var list = matched.map(function (todo) { return officeTodoRow(key, todo); }).join('');
    var addForm = officeReadOnly() ? '' :
      '<form class="ofc-add" data-ofc-form="add" data-team="' + esc(key) + '">' +
      '<input class="input ofc-add-text" name="text" placeholder="' + esc(officeKeyLabel(key)) + ' 새 할 일을 적어 주세요" maxlength="300" required>' +
      '<div class="ofc-add-row"><label class="ofc-field ofc-field-inline"><span>담당</span>' + officeAssigneeSelect(OF.filter || '피클', 'name="assignee"') + '</label>' +
      '<label class="ofc-field ofc-field-inline ofc-field-grow"><span>대화</span><input class="input" name="channel" maxlength="120" placeholder="분담 대화/루프 (선택)"></label>' +
      '<button type="submit" class="btn btn-sm btn-primary ofc-add-btn">' + icon('plus') + '추가</button></div></form>';
    return '<article class="card ofc-team' + (lead ? ' ofc-team-lead' : '') + '" data-ofc-team="' + esc(key) + '">' +
      head + meta + (editForm || memo) +
      '<div class="ofc-team-acts">' + (editing ? '' :
        '<button type="button" class="btn btn-sm btn-ghost" data-ofc="team-edit" data-team="' + esc(key) + '"' + (officeReadOnly() ? ' disabled' : '') + '>' + icon('edit') + '팀 정보 · 담당 수정</button>') +
      '<span class="ofc-team-note">' + (OF.filter ? esc(OF.filter) + ' 담당 ' + matched.length + '건' : '남은 할 일 ' + (all.length - doneN) + '건') + '</span></div>' +
      todoNote + (list ? '<ul class="ofc-todos">' + list + '</ul>' : '') + addForm + '</article>';
  }

  /* ── AI 오피스 1쪽: 대표 진행률 · 팀 한눈에 ── */
  function officeOverviewPage(doc) {
    var s = officeProgress(doc);
    var updated = String(doc.updatedAt || '').slice(0, 16).replace('T', ' ');
    var teamsHtml = officeTeamKeys(doc).map(function (k) {
      var t = doc.teams[k];
      if (!t) return '';
      var meta = OF_TEAM_META[k] || OF_TEAM_META.A;
      var pr = s.teams[k] || { done: 0, total: 0, pct: 0 };
      var isLead = k === 'lead';
      return '<button type="button" class="ofc-ovteam' + (isLead ? ' lead' : '') + '" data-ofc="seat" data-seat="' + k + '">' +
        '<span class="ofc-avatar" style="background:' + meta.color + '">' + esc(meta.label) + '</span>' +
        '<span class="ofc-ovteam-main"><span class="ofc-ovteam-top"><b>' + esc(t.name || officeKeyLabel(k)) + '</b>' +
        '<span class="ofc-ovteam-pct">' + pr.pct + '%<small>' + pr.done + '/' + pr.total + '</small></span></span>' +
        '<span class="ofc-bar"><i style="width:' + pr.pct + '%"></i></span>' +
        '<span class="ofc-ovteam-line">' + esc(isLead ? (t.role || 'AI 팀 총괄') : (officeTeamLine(doc, k) || t.role || '')) + '</span></span></button>';
    }).join('');
    var wText = (Math.round(s.studio.weighted * 10) / 10) + '/' + s.studio.total;
    return '<section class="card ofc-ov" id="ofc-overview">' +
      '<div class="card-head"><div><h2>' + icon('brief') + '대표 한눈에 보는 현황</h2><p class="ofc-sub">최종 내용 · 진행률</p></div>' +
      '<div class="ofc-head-right">' + officeFastChip() +
      '<button type="button" class="btn btn-sm btn-ghost" data-ofc="refresh"' + (OF.busy ? ' disabled' : '') + '>' + icon('refresh') + (OF.busy ? '확인 중…' : '새로 읽기') + '</button></div></div>' +
      '<div class="ofc-hero">' +
        '<div class="ofc-hero-top"><span class="ofc-pct" id="ofc-pct">' + s.pct + '%</span><span class="ofc-pct-label">전체 진행률</span>' +
        '<span class="ofc-hero-stamp">' + (updated ? '저장 ' + esc(updated) + ' · ' : '') + (viewOnly() ? '보기 전용' : 'PC 저장') + '</span></div>' +
        '<div class="ofc-bar ofc-bar-lg" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + s.pct + '" aria-label="전체 진행률"><i style="width:' + s.pct + '%"></i></div>' +
        '<div class="ofc-counts">' +
          '<span class="ofc-pill ok">완료 <b>' + s.done + '</b></span>' +
          '<span class="ofc-pill wait">검토/진행 <b>' + s.active + '</b></span>' +
          '<span class="ofc-pill">대기 <b>' + s.wait + '</b></span>' +
        '</div>' +
        '<p class="ofc-break">보드(총괄 브리핑 + A~F) ' + s.board.done + '/' + s.board.total + ' (' + s.board.pct + '%) · 협업 스튜디오 ' + wText + ' (' + s.studio.pct + '%) · 전체 ' + s.total + '건<br>' +
        '대표님 확인·승인 대기 <b>' + s.approvalCount + '건</b> · 가중치 완료 1 · 검토 0.75 · 진행 0.5</p>' +
      '</div>' +
      '<div class="ofc-label">A~F팀별 진행률 · 최신 한 줄</div>' +
      '<p class="ofc-tip">팀을 누르면 3쪽 오피스 평면도에서 그 팀 상세와 바로 일시키기가 열려요.</p>' +
      '<div class="ofc-ovteams">' + teamsHtml + '</div>' +
      '</section>' + officeBriefCard(doc);
  }

  /* ── AI 오피스 2쪽: 지금 돌아가는 일 · 승인 대기 ── */
  function officeFeedbackCardsHtml(doc) {
    var fb = doc.pickleFeedback || [];
    if (!fb.length) return '<div class="ofc-empty">최신 피클 피드백이 아직 없어요.</div>';
    return fb.map(function (f) {
      return '<button type="button" class="ofc-fb" data-ofc="reply-pick" data-who="' + esc(f.who) + '">' +
        '<span class="ofc-fb-top"><span class="ofc-fb-name"><i class="ofc-dot ' + esc(f.who) + '"></i>' + esc(f.name || f.who) + ' <small>' + esc(f.handle || '') + '</small></span>' +
        (f.inProgress ? '<span class="ofc-fb-badge">진행 중</span>' : '') +
        '<span class="ofc-fb-when">' + esc(officeWhen(f.at)) + '</span></span>' +
        '<span class="ofc-fb-title">' + esc(f.title || '최신 회신') + '</span>' +
        (f.summary ? '<span class="ofc-fb-sum">' + esc(f.summary) + '</span>' : '') +
        '<span class="ofc-fb-go">답장하기 ›</span></button>';
    }).join('');
  }

  function officeFlowPage(doc) {
    var s = officeProgress(doc);
    var b = doc.briefing || {};
    var st = s.studio;
    var tasks = doc.studioTasks || [];
    var logs = doc.studioLogs || [];
    var pendByField = { dev: 0, collab: 0, ops: 0 };
    s.approvals.forEach(function (p) { pendByField[p.field] = (pendByField[p.field] || 0) + 1; });
    var briefLines = (b.points || []).map(function (p) { return '<li>' + esc(p) + '</li>'; }).join('') ||
      '<li class="ofc-muted">핵심 항목이 없어요.</li>';
    var collabTasks = tasks.map(function (t) {
      var cls = t.status === 'done' ? 'ok' : (t.status === 'review' || t.status === 'doing') ? 'wait' : '';
      return '<div class="ofc-ovtask"><span class="ofc-pill ' + cls + '">' + esc(OF_STUDIO_STATUS[t.status] || '할 일') + '</span>' +
        '<span class="ofc-ovtask-t">' + esc(t.title) + '<small> · ' + esc(officeShortOwner(t.owner)) + '</small></span></div>';
    }).join('') || '<div class="ofc-empty">등록된 협업 작업이 없어요.</div>';
    var lastLog = logs[0];
    var opsDefs = [['B', '홍보'], ['D', '정산'], ['E', '전략·숨고'], ['F', '자동화']];
    var opsLines = opsDefs.map(function (d) {
      var k = d[0];
      return '<li><b>' + d[1] + '</b> ' + esc(officeTeamLine(doc, k) || ((doc.teams[k] || {}).role || '')) + '</li>';
    }).join('');
    var approvalsHtml = s.approvals.length ? s.approvals.map(function (p) {
      return '<div class="ofc-approval"><span class="ofc-pill wait">' + esc(p.tag) + '</span><span>' + esc(p.text) + '</span></div>';
    }).join('') : '<div class="ofc-empty">지금은 대표님 확인 대기 건이 없어요.</div>';
    return '<div class="ofc-flow-wrap">' +
      '<section class="card ofc-flow" id="ofc-overview-flow">' +
        '<div class="card-head"><div><h2>' + icon('brief') + '지금 돌아가는 일</h2><p class="ofc-sub">최종 내용 · 피클 협업 · 홍보·현장·정산</p></div></div>' +
        '<div class="ofc-fields">' +
          '<div class="ofc-field-box"><div class="ofc-field-head"><span class="ofc-field-title">총괄 최종 내용</span><span class="ofc-pill">' + esc(b.title || '총괄 브리핑') + '</span></div><ul class="ofc-list">' + briefLines + '</ul></div>' +
          '<div class="ofc-field-box"><div class="ofc-field-head"><span class="ofc-field-title">피클 협업 (아리 · 레몬 · 피클3)</span><span class="ofc-pill ' + (st.review + st.doing > 0 ? 'wait' : '') + '">완료 ' + st.done + ' · 검토 ' + st.review + ' · 진행 ' + st.doing + ' · 대기 ' + st.todo + '</span></div>' +
            '<div class="ofc-ovtasks">' + collabTasks + '</div>' +
            '<div class="ofc-label sm">최신 피드백 · 회신</div><div class="ofc-fb-list">' + officeFeedbackCardsHtml(doc) + '</div>' +
            (lastLog ? '<p class="ofc-ovnote">최신 로그 · ' + esc(officeShortOwner(lastLog.from)) + ' (' + esc(lastLog.date) + '): ' + esc(officeTrunc(lastLog.text, 120)) + '</p>' : '') +
            (pendByField.collab ? '<ul class="ofc-list"><li class="wait">대표님 확인 대기 ' + pendByField.collab + '건</li></ul>' : '') +
          '</div>' +
          '<div class="ofc-field-box"><div class="ofc-field-head"><span class="ofc-field-title">홍보 · 현장 · 정산 · 행정</span><span class="ofc-pill ' + (pendByField.ops ? 'wait' : '') + '">대표 확인 대기 ' + pendByField.ops + '건</span></div><ul class="ofc-list">' + opsLines + '</ul></div>' +
        '</div>' +
      '</section>' +
      officeAssignCard(doc) +
      '<section class="card ofc-approvals-card" id="ofc-approvals"><div class="card-head"><h2>' + icon('approve') + '대표님 확인 · 승인 대기 <span class="ofc-cnt">' + s.approvals.length + '건</span></h2></div><div class="ofc-approvals">' + approvalsHtml + '</div></section>' +
      '</div>';
  }

  /* ── AI 오피스 3쪽: 오피스 평면도 · 선택한 팀 상세 · 일시키기 ── */
  function officeBotSvg(color, isLead) {
    return '<svg class="ofc-bot" viewBox="0 0 68 58" aria-hidden="true">' +
      '<rect x="4" y="42" width="60" height="12" rx="4" fill="#B6895B"/>' +
      '<rect x="7" y="44" width="54" height="4" rx="2" fill="#D2A679"/>' +
      '<rect x="38" y="18" width="24" height="18" rx="3" fill="#1F2937" stroke="#9CA3AF" stroke-width="1.5"/>' +
      '<rect x="41" y="21" width="18" height="3" rx="1" fill="#60A5FA"/>' +
      '<rect x="41" y="26" width="14" height="2" rx="1" fill="#9CA3AF"/>' +
      '<rect x="41" y="30" width="16" height="2" rx="1" fill="#34D399"/>' +
      '<rect x="47" y="36" width="6" height="6" fill="#6B7280"/>' +
      '<rect x="11" y="12" width="24" height="28" rx="12" fill="' + color + '"/>' +
      '<circle cx="19" cy="21" r="2" fill="#111214"/><circle cx="27" cy="21" r="2" fill="#111214"/>' +
      '<path d="M19 26 Q23 29 27 26" stroke="#111214" stroke-width="1.6" fill="none" stroke-linecap="round"/>' +
      (isLead ? '<path d="M16 11 L19 5 L23 9 L27 5 L30 11 Z" fill="#F59E0B"/>' : '') +
      '</svg>';
  }

  function officeJinTeams() {
    try {
      if (typeof S !== 'undefined' && S && Array.isArray(S.teams)) return S.teams;
    } catch (e) {}
    return [];
  }

  function officeJinTeamFor(key) {
    var want = OF_JIN_TEAM[key] || 'lead';
    var list = officeJinTeams();
    for (var i = 0; i < list.length; i++) if (list[i] && list[i].id === want) return list[i];
    if (list.length) return list[0];
    return { id: want, name: officeKeyLabel(key) + ' 담당', who: '' };
  }

  function officeJinTeamById(id) {
    var list = officeJinTeams();
    for (var i = 0; i < list.length; i++) if (list[i] && list[i].id === id) return list[i];
    return null;
  }

  function officeOrderForm(doc, key) {
    var list = officeJinTeams();
    var pick = officeJinTeamFor(key);
    if (!OF.orderJin) OF.orderJin = pick.id;
    var opts = list.length ? list.map(function (jt) {
      var sel = jt.id === OF.orderJin || (!officeJinTeamById(OF.orderJin) && jt.id === pick.id);
      return '<option value="' + esc(jt.id) + '"' + (sel ? ' selected' : '') + '>' +
        esc((jt.name || jt.id) + (jt.who ? ' · ' + jt.who : '')) + '</option>';
    }).join('') : '<option value="' + esc(pick.id) + '">' + esc(pick.name || pick.id) + '</option>';
    var t = doc.teams[key] || {};
    var ph = (key === 'lead' ? '총괄' : (t.name || key + '팀')) + '에 시킬 일을 한 줄로 적어 주세요';
    return '<form class="ofc-order" data-ofc-form="order" data-team="' + esc(key) + '">' +
      '<div class="ofc-label sm">선택한 팀 일시키기 · Jin 작업 큐에 들어갑니다</div>' +
      '<label class="ofc-field"><span>지시 받을 Jin 팀</span><select class="input ofc-select" name="jinTeam">' + opts + '</select></label>' +
      '<label class="ofc-field"><span>지시 내용</span><textarea class="input" name="text" rows="2" maxlength="300" data-ofc-input="order-text" placeholder="' + esc(ph) + '">' + esc(OF.orderText) + '</textarea></label>' +
      '<div class="ofc-edit-acts"><button type="button" class="btn btn-sm btn-ghost" data-ofc="order-cancel">취소</button>' +
      '<button type="submit" class="btn btn-sm btn-primary">' + icon('send') + '지시 보내기</button></div>' +
      '<p class="ofc-hint">보내면 /api/actions/command 로 작업 큐에 들어가고, 협업 스튜디오 로그에도 남습니다.</p>' +
      '</form>';
  }

  function officeSeatDetail(doc) {
    var k = OF.seat;
    if (!doc.teams[k]) k = 'lead';
    var t = doc.teams[k];
    var meta = OF_TEAM_META[k] || OF_TEAM_META.A;
    var pr = officeTeamProgress(doc, k);
    var editing = OF.editTeam === k;
    var todos = k === 'lead' ? [] : (t.todos || []);
    var todoOpen = todos.filter(function (x) { return !x.done; });
    var todosHtml = '';
    if (k !== 'lead') {
      todosHtml = '<div class="ofc-label">이 팀 할 일 (' + todoOpen.length + '건 남음 · ' + todos.length + '건)</div>' +
        (todos.length ? '<ul class="ofc-todos">' + todos.map(function (todo) { return officeTodoRow(k, todo); }).join('') + '</ul>'
                      : '<p class="ofc-empty">아직 할 일이 없어요. 팀별 보드에서 새 할 일을 더해 보세요.</p>');
    }
    var boardIdx = ({ A: 0, B: 0, C: 1, D: 1, E: 2, F: 2 })[k];
    var jump = (k !== 'lead') ? '<button type="button" class="btn btn-sm btn-ghost" data-ofc="seat-jump" data-team="' + esc(k) + '" data-page="' + boardIdx + '">팀별 보드에서 할 일 관리</button>' : '';
    return '<section class="card ofc-seat-detail" id="ofc-seat-detail">' +
      '<div class="ofc-detail-head">' +
        '<div class="ofc-detail-left"><span class="ofc-avatar" style="background:' + meta.color + '">' + esc(meta.label) + '</span>' +
          '<div><h2 id="ofc-seat-name">' + esc(t.name) + '</h2><p class="ofc-sub">' + esc(t.role) + '</p></div></div>' +
        '<span class="badge status ' + officeStatusTone(t.status) + '"><i class="badge-dot"></i>' + esc(t.status) + '</span>' +
      '</div>' +
      '<div class="ofc-label">진행률 ' + pr.pct + '% (' + pr.done + '/' + pr.total + ' 완료)</div>' +
      '<div class="ofc-bar card-prog"><i style="width:' + pr.pct + '%"></i></div>' +
      '<div class="ofc-team-meta">' + officeChip('담당 ' + (t.assignee || '미지정'), 'ofc-chip-who') + officeChip('대화 ' + (t.channel || '미지정'), 'ofc-chip-ch') + '</div>' +
      (editing ? officeTeamEditForm(doc, k) : '<div class="ofc-memo-box">' + esc(t.memo || '메모가 없어요.') + '</div>') +
      '<div class="ofc-detail-acts">' +
        '<button type="button" class="btn btn-primary ofc-order-btn" data-ofc="order-toggle" data-team="' + k + '">' + icon('bolt') + '선택한 팀 일시키기</button>' +
        (editing ? '' : '<button type="button" class="btn btn-sm btn-ghost" data-ofc="team-edit" data-team="' + k + '"' + (officeReadOnly() ? ' disabled' : '') + '>' + icon('edit') + '팀 정보 수정</button>') +
        jump +
        '<button type="button" class="btn btn-sm btn-ghost" data-act="go" data-tab="rooms">' + icon('comment') + '작업방 보기</button>' +
      '</div>' +
      (OF.orderSeat === k ? officeOrderForm(doc, k) : '') +
      todosHtml +
      '</section>';
  }

  function officeMapPage(doc) {
    var s = officeProgress(doc);
    var lead = doc.teams.lead || {};
    var seats = officeTeamKeys(doc).filter(function (k) { return k !== 'lead'; }).map(function (k) {
      var t = doc.teams[k] || {};
      var meta = OF_TEAM_META[k] || OF_TEAM_META.A;
      var pr = s.teams[k] || { done: 0, total: 0, pct: 0 };
      var sel = OF.seat === k;
      return '<button type="button" class="ofc-seat' + (sel ? ' selected' : '') + '" data-ofc="seat" data-seat="' + k + '" aria-pressed="' + (sel ? 'true' : 'false') + '">' +
        officeBotSvg(meta.color, false) +
        '<span class="ofc-seat-plate">' +
          '<span class="ofc-seat-name">' + esc(t.name || officeKeyLabel(k)) + '</span>' +
          '<span class="ofc-seat-sub">담당 · ' + esc(officeShortOwner(t.assignee)) + '</span>' +
          '<span class="ofc-bar sm"><i style="width:' + pr.pct + '%"></i></span>' +
          '<span class="ofc-seat-pct">' + pr.pct + '% (' + pr.done + '/' + pr.total + ')</span>' +
          '<span class="ofc-seat-line">' + esc(officeTeamLine(doc, k) || t.role || '') + '</span>' +
          '<span class="ofc-seat-status ' + (t.status === '가동' ? 'on' : '') + '">● ' + esc(t.status || '') + '</span>' +
        '</span>' +
      '</button>';
    }).join('');
    var leadSel = OF.seat === 'lead';
    return '<div class="ofc-map-wrap">' +
      '<section class="ofc-map" id="ofc-map" aria-label="AI 팀 오피스 평면도">' +
        '<div class="ofc-map-head"><span class="ofc-map-sign">AI 팀 오피스 · 전체 ' + s.pct + '% (보드 ' + s.board.done + '/' + s.board.total + ')</span>' +
        '<span class="ofc-map-note">자리를 누르면 상세와 일시키기가 열려요</span></div>' +
        '<button type="button" class="ofc-lead' + (leadSel ? ' selected' : '') + '" data-ofc="seat" data-seat="lead" aria-pressed="' + (leadSel ? 'true' : 'false') + '">' +
          officeBotSvg(OF_TEAM_META.lead.color, true) +
          '<span class="ofc-lead-body">' +
            '<span class="ofc-lead-top"><b>' + esc(lead.name || '총괄') + '</b><small>' + esc(lead.role || '') + '</small>' +
            '<span class="ofc-seat-status ' + (lead.status === '가동' ? 'on' : '') + '">● ' + esc(lead.status || '') + '</span></span>' +
            '<span class="ofc-lead-meta">주담당 · ' + esc(lead.assignee || '피클') + ' · 전체 진행률 ' + s.pct + '% · 대표 확인 대기 ' + s.approvalCount + '건</span>' +
            '<span class="ofc-bar"><i style="width:' + s.pct + '%"></i></span>' +
            '<span class="ofc-lead-line">' + esc(officeTeamLine(doc, 'lead')) + '</span>' +
          '</span>' +
        '</button>' +
        '<div class="ofc-seat-grid">' + seats + '</div>' +
        '<p class="ofc-tip">업무 내용과 담당이 바뀌면 선택한 팀 상세의 [팀 정보 수정]에서 바로 고칠 수 있어요.</p>' +
      '</section>' +
      officeSeatDetail(doc) +
      '</div>';
  }

  /* ── 팀별 보드 A~F (3쪽: A·B / C·D / E·F) ── */
  function officeBoardPage(doc, keys) {
    var cards = keys.map(function (k) { return officeTeamCard(doc, k); }).join('');
    if (!cards) {
      return '<div class="card ofc-empty"><p>' + esc(OF.filter) + ' 님이 맡은 할 일이 이 쪽에는 없어요.</p></div>';
    }
    return '<div class="ofc-grid ofc-grid-board">' + cards + '</div>';
  }

  /* ── 협업 스튜디오 1쪽: 협업 작업 보드 ── */
  function officeStudioTasksPage(doc) {
    var tasks = doc.studioTasks || [];
    var s = officeProgress(doc).studio;
    var owners = officeAssigneeList(doc);
    var ownerOpts = function (cur) {
      var list = owners.slice();
      if (cur && list.indexOf(cur) < 0) list.push(cur);
      return list.map(function (a) {
        return '<option value="' + esc(a) + '"' + (a === (cur || '미지정') ? ' selected' : '') + '>' + esc(a) + '</option>';
      }).join('');
    };
    var rows = tasks.length ? tasks.map(function (t) {
      var statusOpts = Object.keys(OF_STUDIO_STATUS).map(function (v) {
        return '<option value="' + v + '"' + (t.status === v ? ' selected' : '') + '>' + OF_STUDIO_STATUS[v] + '</option>';
      }).join('');
      var prioBadge = t.priority === 'high' ? '<span class="ofc-pill warn">높음</span>' : '<span class="ofc-pill">보통</span>';
      return '<div class="ofc-strow" data-st-id="' + esc(t.id) + '">' +
        '<div class="ofc-strow-head"><b class="ofc-strow-title">' + esc(t.title) + '</b>' + prioBadge + '</div>' +
        (t.note ? '<p class="ofc-strow-note">' + esc(t.note) + '</p>' : '') +
        (t.due ? '<p class="ofc-strow-due">' + icon('cal') + '마감 ' + esc(officeDateLabel(t.due)) + '</p>' : '') +
        '<div class="ofc-strow-bottom">' +
          '<label class="ofc-field ofc-field-inline"><span>상태</span><select class="input ofc-select" data-ofc-studio="status" data-id="' + esc(t.id) + '" aria-label="작업 상태">' + statusOpts + '</select></label>' +
          '<label class="ofc-field ofc-field-inline"><span>담당</span><select class="input ofc-select" data-ofc-studio="owner" data-id="' + esc(t.id) + '" aria-label="작업 담당">' + ownerOpts(t.owner) + '</select></label>' +
          '<button type="button" class="icon-btn" data-ofc="studio-del" data-id="' + esc(t.id) + '" aria-label="협업 작업 지우기" title="지우기"' + (officeReadOnly() ? ' disabled' : '') + '>' + icon('x') + '</button>' +
        '</div></div>';
    }).join('') : '<p class="ofc-empty">등록된 협업 작업이 없어요. 아래에서 새 작업을 더해 보세요.</p>';
    var addForm = officeReadOnly() ? '' :
      '<form class="ofc-edit ofc-studio-add" data-ofc-form="studio-task">' +
        '<div class="ofc-label sm">새 협업 작업 추가</div>' +
        '<label class="ofc-field"><span>제목</span><input class="input" name="title" required maxlength="200" placeholder="새 협업 작업 제목..."></label>' +
        '<div class="ofc-edit-row">' +
          '<label class="ofc-field"><span>담당</span><select class="input ofc-select" name="owner">' + ownerOpts('아리(@sagwa16)') + '</select></label>' +
          '<label class="ofc-field"><span>우선순위</span><select class="input ofc-select" name="priority"><option value="normal">보통</option><option value="high">높음</option></select></label>' +
          '<label class="ofc-field"><span>마감</span><input class="input" type="date" name="due"></label>' +
        '</div>' +
        '<label class="ofc-field"><span>진행 메모 <em>선택</em></span><input class="input" name="note" maxlength="500" placeholder="진행 메모 또는 목표..."></label>' +
        '<div class="ofc-edit-acts"><button type="submit" class="btn btn-sm btn-primary">' + icon('plus') + '추가</button></div>' +
      '</form>';
    return '<section class="card ofc-studio-card" id="ofc-studio-tasks">' +
      '<div class="card-head"><div><h2>' + icon('list') + '협업 작업 보드</h2><p class="ofc-sub">' + tasks.length + '건 · 완료 ' + s.done +
      ' · 검토 ' + s.review + ' · 진행 ' + s.doing + ' · 대기 ' + s.todo + ' · 진행률 ' + s.pct + '%</p></div>' +
      '<div class="ofc-counts"><span class="ofc-pill ok">완료 ' + s.done + '</span><span class="ofc-pill wait">검토/진행 ' + (s.review + s.doing) + '</span><span class="ofc-pill">대기 ' + s.todo + '</span></div></div>' +
      '<div class="ofc-stlist">' + rows + '</div>' + addForm + '</section>';
  }

  function officeFeedbackContext(doc, who) {
    var list = (doc && doc.pickleFeedback) || [];
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].who === who) {
        var f = list[i];
        return officeTrunc(String(f.title || '') + (f.summary ? ' — ' + f.summary : ''), 300);
      }
    }
    return '';
  }

  function officeReplyComposer() {
    var who = OF.replyWho || '';
    var whoBtns = Object.keys(OF_REPLY_WHO).map(function (id) {
      var info = OF_REPLY_WHO[id];
      var on = who === id;
      return '<button type="button" class="ofc-rp-who' + (on ? ' on' : '') + '" data-ofc="reply-who" data-who="' + id + '" aria-pressed="' + (on ? 'true' : 'false') + '">' +
        '<i class="ofc-dot ' + id + '"></i>' + esc(info.name) + ' <small>' + esc(info.handle) + '</small></button>';
    }).join('');
    var chips = OF_REPLY_CHIPS.map(function (c) {
      var on = OF.replyMsg === c;
      return '<button type="button" class="ofc-rp-chip' + (on ? ' on' : '') + '" data-ofc="reply-chip" data-text="' + esc(c) + '" aria-pressed="' + (on ? 'true' : 'false') + '">' + esc(c) + '</button>';
    }).join('');
    var ctx = OF.replyContext ? '<p class="ofc-rp-context">' + icon('comment') + '<span>' + esc(OF.replyContext) + '</span></p>' : '';
    var statusText = OF.replyMsg
      ? ((who ? (OF_REPLY_WHO[who].name + ' · ') : '대상 미선택 · ') + '초안 ' + OF.replyMsg.length + '자')
      : (who ? (OF_REPLY_WHO[who].name + ' 선택됨 · 빠른 답장을 고르거나 직접 적어 주세요') : '대상 피클을 고르고 답장을 쓰면 Jin 에 저장돼요');
    return '<form class="ofc-rp" data-ofc-form="reply">' +
      '<div class="ofc-rp-whos" role="group" aria-label="답장 대상">' + whoBtns + '</div>' +
      '<div class="ofc-rp-chips" role="group" aria-label="빠른 답장">' + chips + '</div>' +
      ctx +
      '<textarea class="input ofc-rp-msg" name="message" rows="3" maxlength="1000" data-ofc-input="reply-msg" placeholder="피클에게 보낼 답장을 적어 주세요...">' + esc(OF.replyMsg) + '</textarea>' +
      '<div class="ofc-rp-foot"><span class="ofc-rp-status" id="ofc-reply-status" aria-live="polite">' + esc(statusText) + '</span>' +
      '<button type="submit" class="btn btn-sm btn-primary">' + icon('send') + '답장 저장</button></div>' +
      '</form>';
  }

  /* ── 협업 스튜디오 2쪽: 피클 피드백 · 답장 · 로그 ── */
  function officeFeedbackPage(doc) {
    var fb = doc.pickleFeedback || [];
    var fbHtml = fb.length ? fb.map(function (f) {
      var on = OF.replyWho === f.who;
      return '<article class="ofc-pf-card' + (on ? ' on' : '') + '" data-pf-who="' + esc(f.who) + '">' +
        '<div class="ofc-pf-top"><i class="ofc-dot ' + esc(f.who) + '"></i><span class="ofc-pf-name">' + esc(f.name || f.who) + '</span>' +
        '<span class="ofc-pf-handle">' + esc(f.handle || '') + '</span>' +
        (f.inProgress ? '<span class="ofc-fb-badge">진행 중 대화</span>' : '') +
        '<span class="ofc-pf-when">' + esc(officeWhen(f.at)) + '</span></div>' +
        '<div class="ofc-pf-title">' + esc(f.title || '최신 회신') + '</div>' +
        (f.summary ? '<div class="ofc-pf-sum">' + esc(f.summary) + '</div>' : '') +
        '<div class="ofc-pf-acts"><button type="button" class="btn btn-sm btn-ghost ofc-rp-pick" data-ofc="reply-pick" data-who="' + esc(f.who) + '">' + icon('comment') + '답장하기</button></div>' +
      '</article>';
    }).join('') : '<p class="ofc-empty">최신 피클 피드백이 아직 없어요.</p>';

    var replies = doc.pickleReplies || [];
    var repliesHtml = replies.length ? replies.map(function (r) {
      var info = OF_REPLY_WHO[r.who] || { name: r.name || r.who, handle: r.handle || '' };
      var status = OF_REPLY_STATUS[r.status] || '저장됨';
      return '<article class="ofc-reply" data-reply-id="' + esc(r.id) + '">' +
        '<div class="ofc-reply-top"><span class="ofc-reply-who"><i class="ofc-dot ' + esc(r.who) + '"></i>' + esc(r.name || info.name) + ' <small>' + esc(r.handle || info.handle) + '</small></span>' +
        '<span class="ofc-pill ' + (r.status === 'sent' ? 'ok' : '') + '">' + esc(status) + '</span>' +
        '<span class="ofc-reply-when">' + esc(officeWhen(r.createdAt)) + '</span></div>' +
        (r.context ? '<p class="ofc-reply-ctx">' + esc(officeTrunc(r.context, 140)) + '</p>' : '') +
        '<p class="ofc-reply-msg">' + esc(r.message) + '</p>' +
        '<div class="ofc-reply-acts">' +
          (r.status !== 'sent' ? '<button type="button" class="btn btn-sm btn-ghost" data-ofc="reply-status" data-id="' + esc(r.id) + '" data-status="sent"' + (officeReadOnly() ? ' disabled' : '') + '>' + icon('check') + '보냄 표시</button>' : '') +
          '<button type="button" class="icon-btn" data-ofc="reply-del" data-id="' + esc(r.id) + '" aria-label="답장 지우기" title="지우기"' + (officeReadOnly() ? ' disabled' : '') + '>' + icon('x') + '</button>' +
        '</div></article>';
    }).join('') : '<p class="ofc-empty">아직 저장한 피클 답장이 없어요.</p>';

    var logs = doc.studioLogs || [];
    var logRows = logs.length ? logs.map(function (l) {
      return '<div class="ofc-logrow"><div class="ofc-logrow-top"><b>' + esc(l.from) + '</b><span>' + esc(l.date) + '</span>' +
        '<button type="button" class="icon-btn" data-ofc="log-del" data-id="' + esc(l.id) + '" aria-label="로그 지우기" title="지우기"' + (officeReadOnly() ? ' disabled' : '') + '>' + icon('x') + '</button></div>' +
        '<p>' + esc(l.text) + '</p></div>';
    }).join('') : '<p class="ofc-empty">협업 로그가 아직 없어요.</p>';
    var logForm = officeReadOnly() ? '' :
      '<form class="ofc-add ofc-log-add" data-ofc-form="studio-log">' +
        '<div class="ofc-edit-row"><label class="ofc-field"><span>기록한 사람</span><select class="input ofc-select" name="from">' +
          officeAssigneeList(doc).map(function (a) { return '<option value="' + esc(a) + '"' + (a === '피클' ? ' selected' : '') + '>' + esc(a) + '</option>'; }).join('') +
        '</select></label>' +
        '<label class="ofc-field ofc-field-grow"><span>로그 내용</span><input class="input" name="text" required maxlength="500" placeholder="새 협업 로그 또는 결정 내용..."></label></div>' +
        '<div class="ofc-edit-acts"><button type="submit" class="btn btn-sm btn-primary">' + icon('plus') + '기록</button></div>' +
      '</form>';
    return '<div class="ofc-studio-page2">' +
      '<section class="card ofc-pf" id="ofc-feedback">' +
        '<div class="card-head"><div><h2>' + icon('comment') + '피클 최신 피드백</h2><p class="ofc-sub">아리 · 레몬 · 피클3 회신 — 답장하기를 누르면 아래 답장 칸에 연결돼요</p></div></div>' +
        '<div class="ofc-pf-list">' + fbHtml + '</div>' +
      '</section>' +
      '<section class="card ofc-rp-card" id="ofc-reply">' +
        '<div class="card-head"><div><h2>' + icon('send') + '피클에게 바로 답장</h2><p class="ofc-sub">저장하면 data/ai_office.json 의 pickleReplies 에 Jin 이 기록해요</p></div></div>' +
        officeReplyComposer() +
        '<div class="ofc-label sm">저장한 답장 · ' + replies.length + '건</div>' +
        '<div class="ofc-reply-list">' + repliesHtml + '</div>' +
      '</section>' +
      '<section class="card ofc-log" id="ofc-studio-logs">' +
        '<div class="card-head"><div><h2>' + icon('list') + '협업 대화 로그</h2><p class="ofc-sub">최신 ' + logs.length + '건</p></div></div>' +
        '<div class="ofc-loglist">' + logRows + '</div>' + logForm +
      '</section>' +
      '</div>';
  }

  function viewOffice() {
    if (BK.state !== 'server') {
      return '<div class="ofc-view"><section class="card ofc-gate"><h2>' + icon('brief') + 'AI 비서실</h2>' +
        '<p>AI 비서실은 PC의 Jin 서버(server.py)에 연결하면 열립니다. 총괄 브리핑과 A~F팀 할 일, 협업 담당자 분담이 여기에 모입니다.</p>' +
        '<p class="ofc-hint">서버를 켜면 data/ai_office.json 에 이 PC의 비서실 기록이 저장되고, 휴대폰 보기에서는 보기만 됩니다.</p></section></div>';
    }
    var doc = OF.doc;
    if (!doc) {
      return '<div class="ofc-view"><section class="card ofc-gate" role="status"><p>' +
        (OF.error ? '비서실을 읽지 못했어요. 잠시 뒤 다시 확인해 주세요.' : 'AI 비서실을 읽고 있습니다…') +
        ' <button type="button" class="btn btn-sm btn-ghost" data-ofc="refresh"' + (OF.busy ? ' disabled' : '') + '>' + icon('refresh') + '새로 읽기</button></p></section></div>';
    }
    var options = officeAssigneeList(doc).map(function (a) { return '<option value="' + esc(a) + '"></option>'; }).join('');
    var updated = String(doc.updatedAt || '').slice(0, 16).replace('T', ' ');
    var officePanel = officePagesHTML('office', [officeOverviewPage(doc), officeFlowPage(doc), officeMapPage(doc)]);
    var boardPanel = officePagesHTML('board', [
      officeBoardPage(doc, ['A', 'B']),
      officeBoardPage(doc, ['C', 'D']),
      officeBoardPage(doc, ['E', 'F'])
    ]);
    var studioPanel = officePagesHTML('studio', [officeStudioTasksPage(doc), officeFeedbackPage(doc)]);
    return '<div class="ofc-view" id="ofc-view">' +
      '<datalist id="ofc-assignee-list">' + options + '</datalist>' +
      officeSubnav() +
      '<div class="ofc-topline"><span class="ofc-stamp">' + (updated ? '저장 ' + esc(updated) + ' · ' : '') + (viewOnly() ? '보기 전용' : 'PC 저장') + '</span>' +
      '<span class="ofc-stamp" id="ofc-progress-line">진행률 <b>' + officeProgress(doc).pct + '%</b> · 대표 승인 대기 <b>' + officeProgress(doc).approvalCount + '건</b></span></div>' +
      '<div class="ofc-board-filter"' + (OF.subtab === 'board' ? '' : ' hidden') + '>' + officeAssignFilter(doc) +
      '<p class="ofc-tip">담당자를 고르면 세 쪽 모두 그 담당자의 할 일만 보여요.</p></div>' +
      '<div class="ofc-panels">' + officePanel + boardPanel + studioPanel + '</div>' +
      (OF.error ? '<p class="ofc-err">최신 상태를 다시 읽지 못했어요 — 위 내용은 마지막으로 읽은 상태예요.</p>' : '') +
      officePager() +
      '</div>';
  }

  document.addEventListener('click', function (e) {
    if (ui.tab !== 'office') return;
    var t = e.target.closest && e.target.closest('[data-ofc]');
    if (!t) return;
    var act = t.getAttribute('data-ofc');
    if (act === 'refresh') { refreshOffice(true); return; }
    if (act === 'subtab') { officeSetSubtab(t.getAttribute('data-subtab')); return; }
    if (act === 'page-prev') { officeGoPage(-1); return; }
    if (act === 'page-next') { officeGoPage(1); return; }
    if (act === 'seat') {
      var seatKey = t.getAttribute('data-seat') || 'lead';
      if (OF.seat === seatKey && OF.subtab === 'office' && (OF.page.office || 0) === 2) { render(); return; }
      OF.seat = seatKey;
      ofWriteStore('seat', seatKey);
      OF.editTeam = ''; OF.editBrief = false; OF.orderSeat = ''; OF.orderText = ''; OF.orderJin = '';
      if (OF.subtab !== 'office' || (OF.page.office || 0) !== 2) {
        OF.subtab = 'office'; ofWriteStore('subtab', 'office');
        OF.page.office = 2; ofWriteStore('page_office', 2);
      }
      render();
      return;
    }
    if (act === 'seat-jump') {
      var jumpTeam = t.getAttribute('data-team');
      OF.seat = jumpTeam || OF.seat;
      ofWriteStore('seat', OF.seat);
      OF.subtab = 'board'; ofWriteStore('subtab', 'board');
      OF.page.board = Number(t.getAttribute('data-page')) || 0; ofWriteStore('page_board', OF.page.board);
      OF.editTeam = ''; OF.editTodo = ''; OF.editBrief = false; OF.orderSeat = '';
      render();
      try { window.scrollTo(0, 0); } catch (err) {}
      return;
    }
    if (act === 'reply-who') {
      var rw = t.getAttribute('data-who');
      OF.replyWho = OF.replyWho === rw ? '' : rw;
      OF.replyContext = OF.replyWho ? officeFeedbackContext(OF.doc, OF.replyWho) : '';
      ofWriteStore('reply_who', OF.replyWho);
      render();
      return;
    }
    if (act === 'reply-chip') {
      OF.replyMsg = t.getAttribute('data-text') || '';
      render();
      var chipTa = document.querySelector('[data-ofc-input="reply-msg"]');
      if (chipTa) { try { chipTa.focus(); } catch (err) {} }
      return;
    }
    if (act === 'reply-pick') {
      var pickWho = t.getAttribute('data-who');
      if (OF_REPLY_WHO[pickWho]) {
        OF.replyWho = pickWho;
        OF.replyContext = officeFeedbackContext(OF.doc, pickWho);
        ofWriteStore('reply_who', pickWho);
      }
      var fromFlow = !!(t.closest && t.closest('#ofc-overview-flow'));
      if (fromFlow) {
        OF.subtab = 'studio'; ofWriteStore('subtab', 'studio');
        OF.page.studio = 1; ofWriteStore('page_studio', 1);
        OF.editTeam = ''; OF.editTodo = ''; OF.editBrief = false; OF.orderSeat = '';
      }
      render();
      var ta = document.querySelector('[data-ofc-input="reply-msg"]');
      if (ta) {
        try { ta.focus({ preventScroll: true }); } catch (err) { try { ta.focus(); } catch (err2) {} }
        try { ta.scrollIntoView({ block: 'center' }); } catch (err3) {}
      }
      return;
    }
    if (act === 'filter') {
      var who = t.getAttribute('data-assignee') || '';
      OF.filter = OF.filter === who ? '' : who;
      render();
      return;
    }
    if (officeReadOnly()) {
      toast(viewOnly() ? '휴대폰 보기에서는 볼 수만 있어요' : 'PC의 Jin 서버에서만 바꿀 수 있어요', 'alert');
      return;
    }
    if (act === 'brief-edit') { OF.editBrief = true; OF.editTeam = ''; OF.editTodo = ''; OF.orderSeat = ''; render(); return; }
    if (act === 'brief-cancel') { OF.editBrief = false; render(); return; }
    if (act === 'team-edit') {
      var key = t.getAttribute('data-team');
      OF.editTeam = OF.editTeam === key ? '' : key;
      OF.editTodo = '';
      OF.editBrief = false;
      render();
      var nameInput = document.querySelector('[data-ofc-form="team"] input[name="name"]');
      if (nameInput) nameInput.focus();
      return;
    }
    if (act === 'team-cancel') { OF.editTeam = ''; render(); return; }
    if (act === 'todo-edit') {
      OF.editTodo = t.getAttribute('data-team') + ':' + t.getAttribute('data-id');
      OF.editTeam = '';
      OF.editBrief = false;
      render();
      return;
    }
    if (act === 'todo-cancel') { OF.editTodo = ''; render(); return; }
    if (act === 'todo-delete') {
      var teamKey = t.getAttribute('data-team');
      var todoId = t.getAttribute('data-id');
      var found = officeFindTodo(teamKey, todoId);
      if (!found) return;
      if (!window.confirm('이 할 일을 지울까요?\n' + found.text)) return;
      officePost('/api/ai-office/todo', { team: teamKey, action: 'delete', id: todoId }, '할 일을 지웠어요').then(function (doc) {
        if (doc) render();
      });
      return;
    }
    if (act === 'order-toggle') {
      var orderKey = t.getAttribute('data-team') || OF.seat;
      OF.orderSeat = OF.orderSeat === orderKey ? '' : orderKey;
      OF.orderJin = ''; OF.orderText = '';
      OF.editTeam = ''; OF.editBrief = false;
      render();
      var orderTa = document.querySelector('[data-ofc-input="order-text"]');
      if (orderTa) { try { orderTa.focus(); } catch (err) {} }
      return;
    }
    if (act === 'order-cancel') { OF.orderSeat = ''; OF.orderText = ''; OF.orderJin = ''; render(); return; }
    if (act === 'reply-del') {
      var rid = t.getAttribute('data-id');
      if (!window.confirm('이 답장 기록을 지울까요?')) return;
      officePost('/api/ai-office/reply', { action: 'delete', id: rid }, '답장을 지웠어요').then(function (doc) {
        if (doc) render();
      });
      return;
    }
    if (act === 'reply-status') {
      officePost('/api/ai-office/reply', { action: 'update', id: t.getAttribute('data-id'), status: t.getAttribute('data-status') || 'sent' }, '보냄으로 표시했어요').then(function (doc) {
        if (doc) render();
      });
      return;
    }
    if (act === 'studio-del') {
      var sid = t.getAttribute('data-id');
      var stTask = ((OF.doc && OF.doc.studioTasks) || []).filter(function (x) { return x.id === sid; })[0];
      if (stTask && !window.confirm('이 협업 작업을 지울까요?\n' + stTask.title)) return;
      officePost('/api/ai-office/studio', { kind: 'task', action: 'delete', id: sid }, '협업 작업을 지웠어요').then(function (doc) {
        if (doc) render();
      });
      return;
    }
    if (act === 'log-del') {
      if (!window.confirm('이 협업 로그를 지울까요?')) return;
      officePost('/api/ai-office/studio', { kind: 'log', action: 'delete', id: t.getAttribute('data-id') }, '로그를 지웠어요').then(function (doc) {
        if (doc) render();
      });
      return;
    }
  });

  document.addEventListener('submit', function (e) {
    var f = e.target && e.target.closest && e.target.closest('[data-ofc-form]');
    if (!f || ui.tab !== 'office' || !OF.doc) return;
    e.preventDefault();
    if (officeReadOnly()) {
      toast(viewOnly() ? '휴대폰 보기에서는 볼 수만 있어요' : 'PC의 Jin 서버에서만 바꿀 수 있어요', 'alert');
      return;
    }
    var kind = f.getAttribute('data-ofc-form');
    if (kind === 'add') {
      var team = f.getAttribute('data-team');
      var text = officeFieldValue(f, 'text').trim();
      if (!text) { toast('새 할 일 내용을 적어 주세요', 'alert'); return; }
      officePost('/api/ai-office/todo', {
        team: team, action: 'add', text: text,
        assignee: officeFieldValue(f, 'assignee') || '미지정',
        channel: officeFieldValue(f, 'channel').trim()
      }, officeKeyLabel(team) + ' 할 일을 추가했어요').then(function (doc) {
        if (doc) render();
      });
      return;
    }
    if (kind === 'team') {
      var tKey = f.getAttribute('data-team');
      var payload = {
        team: tKey,
        name: officeFieldValue(f, 'name').trim(),
        role: officeFieldValue(f, 'role').trim(),
        status: officeFieldValue(f, 'status').trim(),
        assignee: officeFieldValue(f, 'assignee').trim(),
        channel: officeFieldValue(f, 'channel').trim(),
        memo: officeFieldValue(f, 'memo').trim()
      };
      if (!payload.name || !payload.role || !payload.status || !payload.assignee) {
        toast('팀 이름 · 역할 · 상태 · 담당자를 모두 채워 주세요', 'alert');
        return;
      }
      officePost('/api/ai-office/team', payload, officeKeyLabel(tKey) + ' 팀 정보를 저장했어요').then(function (doc) {
        if (doc) { OF.editTeam = ''; render(); }
      });
      return;
    }
    if (kind === 'todo') {
      var eTeam = f.getAttribute('data-team');
      var eId = f.getAttribute('data-id');
      var eText = officeFieldValue(f, 'text').trim();
      if (!eText) { toast('할 일 내용을 적어 주세요', 'alert'); return; }
      officePost('/api/ai-office/todo', {
        team: eTeam, action: 'update', id: eId, text: eText,
        assignee: officeFieldValue(f, 'assignee') || '미지정',
        channel: officeFieldValue(f, 'channel').trim()
      }, '할 일을 저장했어요').then(function (doc) {
        if (doc) { OF.editTodo = ''; render(); }
      });
      return;
    }
    if (kind === 'brief') {
      var title = officeFieldValue(f, 'title').trim();
      var summary = officeFieldValue(f, 'summary').trim();
      var date = officeFieldValue(f, 'date').trim();
      if (!title || !summary) { toast('브리핑 제목과 요약을 적어 주세요', 'alert'); return; }
      var points = officeFieldValue(f, 'points').split(/\r?\n/).map(function (s) { return s.trim(); }).filter(Boolean);
      officePost('/api/ai-office/briefing', { title: title, summary: summary, points: points, date: date || undefined },
        '총괄 브리핑을 저장했어요').then(function (doc) {
        if (doc) { OF.editBrief = false; render(); }
      });
      return;
    }
    if (kind === 'studio-task') {
      var stTitle = officeFieldValue(f, 'title').trim();
      if (!stTitle) { toast('협업 작업 제목을 적어 주세요', 'alert'); return; }
      officePost('/api/ai-office/studio', {
        kind: 'task', action: 'add', title: stTitle,
        owner: officeFieldValue(f, 'owner') || '미지정',
        priority: officeFieldValue(f, 'priority') || 'normal',
        due: officeFieldValue(f, 'due') || '',
        note: officeFieldValue(f, 'note').trim()
      }, '협업 작업을 추가했어요').then(function (doc) {
        if (doc) render();
      });
      return;
    }
    if (kind === 'studio-log') {
      var lgText = officeFieldValue(f, 'text').trim();
      if (!lgText) { toast('로그 내용을 적어 주세요', 'alert'); return; }
      officePost('/api/ai-office/studio', {
        kind: 'log', action: 'add',
        from: officeFieldValue(f, 'from') || '피클',
        text: lgText
      }, '협업 로그를 기록했어요').then(function (doc) {
        if (doc) render();
      });
      return;
    }
    if (kind === 'reply') {
      if (!OF.replyWho) { toast('답장할 피클을 먼저 골라 주세요', 'alert'); return; }
      var msg = (officeFieldValue(f, 'message') || OF.replyMsg || '').trim();
      if (!msg) { toast('보낼 답장을 적어 주세요', 'alert'); return; }
      officePost('/api/ai-office/reply', {
        action: 'add', who: OF.replyWho, message: msg,
        context: OF.replyContext || '', status: 'saved'
      }, (OF_REPLY_WHO[OF.replyWho] || {}).name + '에게 보낼 답장을 저장했어요').then(function (doc) {
        if (doc) { OF.replyMsg = ''; OF.replyContext = ''; render(); }
      });
      return;
    }
    if (kind === 'order') {
      var oTeam = f.getAttribute('data-team') || OF.seat;
      var oText = (officeFieldValue(f, 'text') || OF.orderText || '').trim();
      if (!oText) { toast('지시할 내용을 적어 주세요', 'alert'); return; }
      if (OF.orderBusy) return;
      var jtId = officeFieldValue(f, 'jinTeam');
      var jt = officeJinTeamById(jtId) || { id: jtId || officeJinTeamFor(oTeam).id, name: jtId || officeKeyLabel(oTeam) + ' 담당', who: '' };
      OF.orderBusy = true;
      bkJson('/api/actions/command', {
        method: 'POST',
        body: JSON.stringify({
          id: 'ofc' + Date.now(), text: oText, team: jt.id, who: jt.who || '', source: 'office',
          kind: 'auto', repo: 'Jin', loop: { enabled: false, maxRounds: 1 }
        })
      }).then(function (doc) {
        OF.orderBusy = false;
        if (!doc || !doc.ok) { toast((doc && doc.message) || '지시를 보내지 못했어요', 'alert'); return; }
        toast((jt.name || jt.id) + '에 지시를 보냈어요 · 작업 큐에 추가');
        OF.orderSeat = ''; OF.orderText = ''; OF.orderJin = '';
        officePost('/api/ai-office/studio', {
          kind: 'log', action: 'add', from: '피클',
          text: '일시키기 · ' + (jt.name || jt.id) + ' · ' + oText
        }).then(function () {
          if (ui.tab === 'office') render();
        });
        window.setTimeout(function () {
          try { if (typeof bkLoadQueue === 'function') bkLoadQueue(); } catch (err) {}
        }, 400);
      }, function () {
        OF.orderBusy = false;
        toast('Jin 서버에 닿지 못했어요', 'alert');
      });
    }
  });

  document.addEventListener('change', function (e) {
    var t = e.target;
    if (!t || !t.getAttribute || ui.tab !== 'office' || !OF.doc) return;
    var stField = t.getAttribute('data-ofc-studio');
    if (stField === 'status' || stField === 'owner') {
      if (officeReadOnly()) {
        if (viewOnly()) viewStop();
        if (ui.tab === 'office') render();
        return;
      }
      var patch = { kind: 'task', action: 'update', id: t.getAttribute('data-id') };
      patch[stField] = t.value;
      officePost('/api/ai-office/studio', patch, '협업 작업을 저장했어요').then(function (doc) {
        if (ui.tab === 'office') render();
      });
      return;
    }
    var kind = t.getAttribute('data-ofc-check');
    if (kind !== 'todo' && kind !== 'brief-todo') return;
    if (officeReadOnly()) {
      if (viewOnly()) viewStop();
      if (ui.tab === 'office') render();             /* 잠금 상태에서 바뀐 체크 표시를 되돌립니다 */
      return;
    }
    if (kind === 'todo') {
      var team = t.getAttribute('data-team');
      var id = t.getAttribute('data-id');
      officePost('/api/ai-office/todo', { team: team, action: 'toggle', id: id, done: !!t.checked },
        t.checked ? '완료로 표시했어요' : '다시 할 일로 돌렸어요').then(function (doc) {
        if (ui.tab === 'office') render();
      });
      return;
    }
    if (kind === 'brief-todo') {
      var idx = Number(t.getAttribute('data-idx'));
      var todos = (OF.doc.briefing.todos || []).map(function (todo) {
        return { id: todo.id, text: todo.text, done: todo.done, assignee: todo.assignee, channel: todo.channel };
      });
      if (!todos[idx]) return;
      todos[idx].done = !!t.checked;
      officePost('/api/ai-office/briefing', { todos: todos },
        t.checked ? '총괄 할 일을 완료로 표시했어요' : '다시 할 일로 돌렸어요').then(function (doc) {
        if (ui.tab === 'office') render();
      });
    }
  });

  document.addEventListener('input', function (e) {
    var t = e.target;
    if (!t || !t.getAttribute || ui.tab !== 'office') return;
    var key = t.getAttribute('data-ofc-input');
    if (key === 'reply-msg') {
      OF.replyMsg = t.value;
      var st = document.getElementById('ofc-reply-status');
      if (st) {
        st.textContent = OF.replyWho
          ? ((OF_REPLY_WHO[OF.replyWho] || {}).name + ' · 초안 ' + t.value.length + '자')
          : ('대상 미선택 · 초안 ' + t.value.length + '자');
      }
      return;
    }
    if (key === 'order-text') { OF.orderText = t.value; return; }
  });

  var VIEWS = { manmul: viewManmul, loop: viewLoop, team: viewTeam, outputs: viewOutputs, rooms: viewRooms, office: viewOffice, settings: viewSettings };

  function render() {
    var tab = TABS.indexOf(ui.tab) >= 0 ? ui.tab : 'loop';
    ui.tab = tab;
    document.body.classList.toggle('mm-active', tab === 'manmul');

    document.querySelectorAll('[data-tab]').forEach(function (b) {
      var on = b.getAttribute('data-tab') === tab;
      b.classList.toggle('active', on);
      if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });

    el('page-title').textContent = TAB_META[tab].title;
    el('eyebrow').textContent = tab === 'loop'
      ? mdLabel(ui.date) + ' ' + dayLabel(ui.date) + staleDayNote() + ' · ' + TAB_META.loop.eyebrow
      : tab === 'team' ? '대표 결정 → 총괄 팀장 → 실무 ' + S.teams.filter(function (t) { return t.id !== 'lead'; }).length + '팀'
      : TAB_META[tab].eyebrow;

    var working = S.teams.filter(function (t) { return t.state === 'working'; }).length;
    var live = el('live-pill');
    live.classList.toggle('is-paused', working === 0);
    live.innerHTML = '<i></i>' + (working === S.teams.length ? 'AI ' + S.teams.length + '팀 가동' : working + '/' + S.teams.length + ' 팀 가동');

    var budget = S.settings.budget;
    var cap = el('side-usage-cap');
    if (budget) {
      var usagePct = budget.limit ? Math.round(budget.used / budget.limit * 100) : 0;
      if (cap) cap.textContent = budget.caption || '오늘 한도';
      el('side-usage-text').textContent = budget.limit ? (budget.used + ' / ' + budget.limit) : (budget.used + '건');
      el('side-usage-bar').style.width = (budget.limit ? usagePct : 100) + '%';
      el('side-usage-bar').style.opacity = budget.limit ? '1' : '.45';
    } else {
      /* 공용 호출 한도 대신 팀 평균 사용률을 보여 줍니다 */
      var avg = averageTeamUsage(S.teams);
      if (cap) cap.textContent = '팀 평균 사용률';
      el('side-usage-text').textContent = avg + '%';
      el('side-usage-bar').style.width = Math.min(100, avg) + '%';
      el('side-usage-bar').style.opacity = '1';
    }

    var pill = el('demo-pill');
    if (pill) {
      if (MODE === 'live') {
        pill.className = 'pill pill-live';
        pill.innerHTML = '<i></i>LIVE · ' + esc(META.generatedLabel || '동기화');
        pill.title = 'LIVE 데이터 · ' + (META.generatedAt || '') + ' · data/live-state.json';
      } else {
        pill.className = 'pill pill-muted';
        pill.textContent = 'DEMO';
        pill.title = '데모 데이터 · ' + (BOOT.error ? ('LIVE 불러오기 실패: ' + BOOT.error) : '설정에서 데모를 골랐습니다');
      }
    }
    var sideSrc = el('side-source');
    if (sideSrc) {
      sideSrc.textContent = MODE === 'live'
        ? 'LIVE · 동기화 ' + (META.generatedLabel || '—')
        : '데모 데이터 · ' + ANCHOR;
    }

    var badges = {
      loop: pendingApprovals(ui.date).length,
      team: S.queue.filter(function (q) { return q.status === '진행 중' || q.status === '오류'; }).length,
      outputs: S.outputs.filter(function (o) { return o.status === 'pending'; }).length,
      settings: 0
    };
    Object.keys(badges).forEach(function (k) {
      var b = el('nav-badge-' + k);
      if (b) b.textContent = badges[k] ? String(badges[k]) : '';
      var tb = el('tab-badge-' + k);
      if (tb) tb.textContent = badges[k] ? String(badges[k]) : '';
    });

    var fabBadge = el('fab-badge');
    if (fabBadge) fabBadge.textContent = badges.outputs ? String(badges.outputs) : '';

    el('view').innerHTML = VIEWS[tab]();
    document.body.classList.toggle('office-pager-on', !!document.getElementById('ofc-pager'));
    afterRender(tab);
    bkRenderSched();
    bkRenderQueue();
    bkRenderRuns();
    bkRenderDoctor();
  }

  /* 렌더 뒤 실제 폭을 재서 손보는 일들 */
  function afterRender(tab) {
    if (tab === 'manmul') refreshManmul(false);
    if (tab === 'office') refreshOffice(false);
    if (tab === 'settings') loadAtlas(false);
    if (tab === 'team') layoutShiftPins();
    if (tab === 'rooms') roomsAfterRender();
  }

  /* 인계 핀이 같은 시각(또는 겹치는 x)에 놓이면 줄을 바꿔 아래로 엇갈려 놓습니다.
     앞·뒤 핀이 서로를 가리지 않아 각각 누를 수 있습니다. */
  function layoutShiftPins() {
    var track = document.querySelector('.shift-pin-track');
    if (!track) return;
    var pins = Array.prototype.slice.call(track.querySelectorAll('.shift-pin'));
    if (!pins.length) return;
    var width = track.clientWidth || 0;
    if (!width) return;
    var PIN = 20;      /* 핀 18px + 틈 2px */
    var STEP = 20;     /* 줄 사이 간격(px) — 핀 지름 18 + 2 */
    var rows = [];     /* 줄마다 마지막으로 놓은 x(px) */
    var deepest = 0;
    pins.forEach(function (pin) {
      var pct = parseFloat(pin.getAttribute('data-x'));
      if (isNaN(pct)) pct = parseFloat(pin.style.left) || 0;
      var x = Math.min(width, Math.max(0, pct / 100 * width));
      var row = 0;
      while (row < 8 && rows[row] != null && Math.abs(x - rows[row]) < PIN) row++;
      rows[row] = x;
      if (row > deepest) deepest = row;
      pin.style.setProperty('--pin-row', String(row));
      pin.style.top = (-8 + row * STEP) + 'px';
      pin.setAttribute('data-row', String(row));
    });
    track.style.height = Math.max(15, 15 + deepest * STEP) + 'px';
  }

  function go(tab, opts) {
    if (TABS.indexOf(tab) < 0) return;
    var changed = ui.tab !== tab;
    ui.tab = tab;
    if (opts && opts.filter) {
      if (tab === 'outputs') ui.outFilter = opts.filter;
      if (tab === 'team') ui.teamFilter = opts.filter;
    }
    persist();
    render();
    if (changed) {
      window.scrollTo(0, 0);
      try { window.history.replaceState(null, '', '#' + tab); } catch (e) {}
    }
  }

  /* ── 6. 시트 ─────────────────────────────────────────────────────── */
  var sheet = el('sheet');
  var sheetPanel = el('sheet-panel');
  var sheetTitle = el('sheet-title');
  var sheetKicker = el('sheet-kicker');
  var sheetBody = el('sheet-body');
  var sheetFoot = el('sheet-foot');
  var palette = el('cmdk');
  var paletteInput = el('cmdk-input');
  var paletteList = el('cmdk-list');

  function openSheet(title, bodyHtml, footHtml, opts) {
    var o = opts || {};
    sheetTitle.textContent = title;
    sheetKicker.textContent = o.kicker || '';
    sheetKicker.style.display = o.kicker ? '' : 'none';
    sheetPanel.classList.toggle('wide', !!o.wide);
    sheetBody.innerHTML = bodyHtml;
    sheetFoot.innerHTML = footHtml || '';
    sheet.hidden = false;
    document.body.style.overflow = 'hidden';
    sheetBody.scrollTop = 0;
  }
  function closeSheet() {
    sheet.hidden = true;
    sheetBody.innerHTML = '';
    sheetFoot.innerHTML = '';
    sheetPanel.classList.remove('wide');
    document.body.style.overflow = '';
  }

  function openTaskSheet(dateKey, n, i) {
    var d = taskDetail(dateKey, n, i);
    if (!d) return;
    var tone = STATUS_TONE[d.task.status] || 'idle';
    var ap = d.approval;
    var meta = d.meta;

    var body = '' +
      '<div class="ts-top">' +
        '<span class="badge status ' + tone + '"><i class="badge-dot"></i>' + esc(d.task.status) + '</span>' +
        '<span class="team-badge ' + esc(d.task.team) + '">' + esc(d.team.short || d.team.name) + '</span>' +
        '<span class="ts-step">' + n + '단계 · ' + esc(meta.title) + '</span>' +
      '</div>' +
      '<h3 class="ts-title">' + esc(d.task.t) + '</h3>' +
      '<div class="ts-meta">' +
        '<div><span>담당</span><b>' + esc(d.team.name) + ' · ' + esc(d.team.who) + '</b></div>' +
        '<div><span>실행 시각</span><b>' + mdLabel(dateKey) + ' ' + esc(d.at) + '</b></div>' +
        '<div><span>단계 시간</span><b>' + esc(d.range.start) + '~' + esc(d.range.end) + ' · ' + durationText(stepDuration(n)) + '</b></div>' +
      '</div>' +
      '<div class="ts-block"><p class="ts-label">' + icon('doc') + '입력</p><p class="ts-text">' + esc(d.input) + '</p></div>' +
      '<div class="ts-block"><p class="ts-label">' + icon('check') + '산출물</p><p class="ts-text">' + esc(d.output) + '</p></div>' +
      (ap
        ? '<div class="ts-approval">' +
            '<div class="ts-ap-top"><span class="chip amber">' + esc(ap.kind) + '</span><span class="approval-wait">' + esc(ap.wait) + '</span></div>' +
            '<b>' + esc(ap.title) + '</b>' +
            '<small>' + esc(ap.detail) + '</small>' +
            '<button class="btn btn-sm btn-primary" data-act="go-close" data-tab="outputs" data-filter="pending">승인함에서 보기' + icon('chevron') + '</button>' +
          '</div>'
        : stepLive(n)
          ? '<div class="ts-approval none"><b>기록을 요약한 줄</b><small>깃허브 · PC 기록에서 모은 요약이라 이 줄만 따로 다시 돌릴 수는 없습니다.' +
              (dateKey === ANCHOR ? ' 아래 버튼으로 이 단계의 일을 바로 할 수 있어요.' : '') + '</small></div>'
          : '<div class="ts-approval none"><b>승인 없이 실행되는 태스크</b><small>대표님 결정이 필요한 지점이 아닙니다. 결과만 승인함에 쌓입니다.</small></div>') +
      '';

    /* LIVE 에서는 '다시 실행' 이 표시만 바꾸던 자리 — 그 단계의 진짜 동작으로 바꿉니다 (오늘 날짜에서만) */
    var foot = '' +
      '<button class="btn" data-act="sheet-close">닫기</button>' +
      (stepLive(n)
        ? (dateKey === ANCHOR ? stepLiveButton(n, 'btn-primary') : '')
        : '<button class="btn btn-primary" data-act="task-rerun" data-date="' + esc(dateKey) + '" data-n="' + n + '" data-i="' + i + '">' +
            icon('refresh') + (d.task.status === '완료' ? '다시 실행' : '재실행') + '</button>');

    openSheet('태스크 상세', body, foot, { kicker: fullLabel(dateKey) + ' · ' + n + '단계' });
  }

  function openTeamSheet(id) {
    if (id === 'rep') { openRepSheet(); return; }
    var t = teamById(id);
    if (!t.id) return;
    var task = teamCurrentTask(t.id);
    var today = teamToday(t.id);
    var limit = teamLimitPct();
    var hist = t.history || [];

    var body = '' +
      '<div class="ts-top">' +
        '<span class="badge status ' + teamTone(t) + '"><i class="badge-dot"></i>' + esc(teamLabel(t)) + '</span>' +
        '<span class="ts-step">' + esc(t.area) + '</span>' +
      '</div>' +
      '<h3 class="ts-title">' + esc(t.name) + ' · ' + esc(t.who) + '</h3>' +
      '<p class="ts-lead">' + esc(t.desc) + '</p>' +
      '<div class="ts-block"><p class="ts-label">' + icon('loop') + '지금 하는 일</p>' +
        '<p class="ts-text">' + (task ? '<b>' + task.n + '단계</b> ' + esc(task.text) : esc(t.note)) + '</p></div>' +
      '' +
      (t.id === 'meta' ? '<p class="ts-text">' + esc(t.shift) + '</p>' :
      '<div class="ts-block"><p class="ts-label">' + icon('list') + '오늘 처리 내역 <em>' + today.length + '건</em></p>' +
        (today.length
          ? '<ul class="ts-today">' + today.map(function (x) {
              return '<li><span class="ts-at">' + esc(x.at) + '</span><span class="ts-t">' + esc(x.text) + '</span><span class="ts-kind">' + esc(x.kind) + '</span></li>';
            }).join('') + '</ul>'
          : '<div class="empty-state sm">' + icon('list') + '<b>오늘 처리한 일이 아직 없어요</b><small>3단계가 시작되면 여기에 쌓입니다.</small></div>') +
      '</div>' +
      '<div class="ts-block"><p class="ts-label">' + icon('bolt') + '처리 추이 <em>' + esc(usageText(t)) + '</em></p>' +
        '<div class="spark">' + hist.map(function (v) {
          var u = t.unit || '%';
          var h = t.target ? Math.min(100, Math.round(v / t.target * 100)) : Math.min(100, v);
          return '<span class="spark-col"><em>' + v + '</em><i class="spark-bar' + (v >= limit ? ' hot' : '') + '" style="height:' + Math.max(8, h) + '%" title="' + v + u + '"></i></span>';
        }).join('') + '</div>' +
        '<div class="spark-labs">' + ['월', '화', '수', '목', '금', '토', '일'].map(function (d) { return '<span>' + d + '</span>'; }).join('') + '</div>' +
        '<p class="meter-note">교대 기준 ' + limit + '%' + (limitAuto() ? '' : ' · 한도 교대 꺼짐') + ' · ' +
          esc((S.settings.limit && S.settings.limit.reset) || '매일 00:00') + ' 리셋</p>' +
      '</div>' +
      '<div class="ts-block"><p class="ts-label">' + icon('shift') + '교대 규칙</p><p class="ts-text">' + esc(t.shift || '') + '</p>' +
        '<p class="ts-sub">가동 시작 ' + esc(t.since || '—') + ' · 오늘 처리 ' + teamDoneCount(ANCHOR, t.id) + '건</p></div>');

    var foot = '' +
      '<button class="btn" data-act="sheet-close">닫기</button>' +
      '<button class="btn btn-ghost" data-act="team-jump" data-id="' + esc(t.id) + '">' + icon('bolt') + '이 팀에 지시</button>' +
      '<button class="btn ' + (teamPaused(t.id) ? 'btn-primary' : 'btn-warn') + '" data-act="team-state" data-id="' + esc(t.id) + '" ' +
        'title="' + esc(teamPaused(t.id) ? '다시 맡기면 새 지시를 이 팀도 받습니다' : '일시정지하면 새 지시는 다음 팀이 맡습니다 · 이미 도는 일은 그대로 끝납니다') + '">' +
        icon(teamPaused(t.id) ? 'play' : 'pause') + (teamPaused(t.id) ? '다시 맡기기' : '일시정지') + '</button>';

    if (t.id === 'meta') foot = '<button class="btn btn-primary" data-act="go-close" data-tab="rooms">작업방에서 선택</button>';
    openSheet(t.name + ' 상세', body, foot, { kicker: 'AI 팀 체계 · ' + t.who });
  }

  function teamToday(id) {
    var out = [];
    allTasks(ANCHOR).forEach(function (x) {
      if (x.task.team === id && x.task.status === '완료') {
        out.push({ at: timeAdd(stepRange(x.n).start, x.i * 22), text: x.task.t, kind: x.n + '단계' });
      }
    });
    (S.queue || []).forEach(function (q) {
      if (q.team === id && q.status === '완료') out.push({ at: q.at || '—', text: q.title, kind: '큐' });
    });
    return out.slice(0, 6);
  }

  function openRepSheet() {
    var pending = pendingApprovals(ANCHOR);
    var body = '' +
      '<div class="ts-top"><span class="badge status wait"><i class="badge-dot"></i>대표</span><span class="ts-step">되돌리기 힘든 일만 결정</span></div>' +
      '<h3 class="ts-title">' + esc(S.profile.name) + ' 대표</h3>' +
      '<p class="ts-lead">' + esc(S.profile.business) + ' · ' + esc(S.profile.area) + '. 전화·결제·발송·머지처럼 되돌리기 힘든 일만 여기서 결정합니다.</p>' +
      '<div class="ts-block"><p class="ts-label">' + icon('approve') + '지금 결정할 일 <em>' + pending.length + '건</em></p>' +
        (pending.length
          ? '<ul class="ts-today">' + pending.map(function (a) {
              return '<li><span class="ts-at">' + esc(a.kind) + '</span><span class="ts-t">' + esc(a.title) + '</span><span class="ts-kind">' + esc(a.wait) + '</span></li>';
            }).join('') + '</ul>'
          : '<div class="empty-state sm">' + icon('check') + '<b>결정할 일이 없어요</b><small>루프가 알아서 돌고 있습니다.</small></div>') +
      '</div>' +
      '<div class="ts-block"><p class="ts-label">' + icon('users') + '팀 가동 상태</p>' +
        '<div class="rep-teams">' + S.teams.map(function (t) {
          return '<button class="rep-team" data-act="team-open" data-id="' + esc(t.id) + '"><i class="dot ' + (teamPaused(t.id) ? 'wait' : t.state === 'working' ? 'done' : t.state === 'limit' ? 'wait' : 'idle') + '"></i><b>' + esc(t.who) + '</b><small>' + esc(teamLabel(t)) + ' · ' + esc(usageText(t)) + '</small></button>';
        }).join('') + '</div></div>';

    openSheet('대표 결정', body,
      '<button class="btn" data-act="sheet-close">닫기</button>' +
      '<button class="btn btn-primary" data-act="go-close" data-tab="outputs" data-filter="pending">' + icon('approve') + '승인함 열기</button>',
      { kicker: 'AI 팀 체계 · 총괄 결정' });
  }

  /* 전/후 드래그 비교 슬라이더 */
  function openPrSheet(outId) {
    var o = outputById(outId);
    if (!o) return;
    var pr = o.pr || {};
    var files = pr.fileList || [];
    var checks = pr.checks || [];
    var okN = checks.filter(function (c) { return c.ok === true; }).length;
    var badN = checks.filter(function (c) { return c.ok === false; }).length;
    var ciTone = !checks.length ? 'idle' : badN ? 'error' : okN === checks.length ? 'done' : 'live';
    var ciText = !checks.length ? '검사 정보 없음' : badN ? '검사 실패 ' + badN + '건' : okN === checks.length ? '검사 ' + okN + '/' + checks.length + ' 통과' : '검사 도는 중 ' + okN + '/' + checks.length;
    var ghUrl = /^https:\/\/github\.com\//.test(String(o.url || '')) ? String(o.url) : '';
    var body = '' +
      '<div class="ts-top"><span class="badge status ' + ciTone + '">' +
        '<i class="badge-dot"></i>' + esc(ciText) + '</span>' +
        '<span class="ts-step">' + esc(pr.base || 'main') + (pr.head ? ' ← ' + esc(pr.head) : '') + '</span></div>' +
      '<h3 class="ts-title">' + esc(o.title) + '</h3>' +
      (pr.scope ? '<p class="ts-lead">' + esc(pr.scope) + '</p>' : '') +
      '<div class="pr-metrics">' +
        '<span><b>' + (Number(pr.files) || 0) + '</b>변경 파일</span>' +
        '<span><b class="up">+' + (Number(pr.add) || 0) + '</b>추가</span>' +
        '<span><b class="down">−' + (Number(pr.del) || 0) + '</b>삭제</span>' +
      '</div>' +
      (files.length ? '<div class="ts-block"><p class="ts-label">' + icon('doc') + '변경 파일</p><ul class="file-list">' +
        files.map(function (f) { return '<li>' + icon('doc') + '<code>' + esc(f) + '</code></li>'; }).join('') +
      '</ul></div>' : '') +
      (checks.length ? '<div class="ts-block"><p class="ts-label">' + icon('check') + '검사</p><ul class="ci-list">' +
        checks.map(function (ck) {
          return '<li class="' + (ck.ok === true ? 'ok' : ck.ok === false ? 'bad' : 'wait') + '">' +
            icon(ck.ok === true ? 'check' : ck.ok === false ? 'alert' : 'clock') + esc(ck.name) + '</li>';
        }).join('') +
      '</ul></div>' : '') +
      (o.url ? '<p class="pr-url">' + icon('branch') + '<span>' + esc(o.url) + '</span></p>' : '') +
      '<p class="ts-sub">' + esc(o.mergeNote || (o.status === 'pending' ? '승인하면 머지 큐로 넘어갑니다.' : '검토와 병합은 깃허브에서 합니다.')) + '</p>';

    var foot = '<button class="btn" data-act="sheet-close">닫기</button>';
    if (o.status === 'pending') {
      foot += '<button class="btn btn-primary" data-act="out-approve" data-id="' + esc(o.id) + '">' + icon('approve') + '머지 승인</button>';
    } else if (ghUrl) {
      foot += '<a class="btn btn-primary" href="' + esc(ghUrl) + '" target="_blank" rel="noopener noreferrer">' + icon('branch') + '깃허브에서 열기</a>';
    }
    openSheet('PR 상세', body, foot, { kicker: '팀 결과 · 깃허브 PR' });
  }

  function openBulkSheet() {
    var pending = pendingApprovals(ANCHOR);
    if (!pending.length) { toast('승인 대기 건이 없어요'); return; }
    var rows = pending.map(function (a) {
      return '' +
        '<label class="bulk-row">' +
          '<input type="checkbox" data-bulk-id="' + esc(a.id) + '" checked />' +
          '<span class="bulk-check">' + icon('check') + '</span>' +
          '<span class="bulk-body">' +
            '<span class="bulk-title">' + esc(a.title) + '</span>' +
            '<span class="bulk-sub">' + esc(a.kind) + ' · ' + esc(a.wait) + ' · 대표 결정</span>' +
          '</span>' +
          '<span class="chip">' + a.step + '단계</span>' +
        '</label>';
    }).join('');

    openSheet('승인 대기 전체', rows,
      '<button class="btn" data-act="sheet-close">닫기</button>' +
      '<button class="btn btn-primary" data-act="bulk-approve">' + icon('approve') + '선택한 건 승인</button>',
      { kicker: '되돌리기 힘든 일만 모았습니다' });
  }

  function openApprovalSheet(n) {
    var list = approvalsFor(ui.date, n);
    if (!list.length) { toast('이 단계에 승인 대기 건이 없어요'); return; }
    var body = list.map(function (a) {
      return '' +
        '<div class="approval">' +
          '<div class="approval-top"><span class="chip amber">' + esc(a.kind) + '</span><span class="approval-wait">' + esc(a.wait) + '</span></div>' +
          '<strong class="approval-title">' + esc(a.title) + '</strong>' +
          '<p class="approval-detail">' + esc(a.detail) + '</p>' +
          '<div class="approval-actions">' +
            '<button class="btn btn-primary btn-sm" data-act="approve" data-id="' + esc(a.id) + '">' + icon('check') + '승인 기록</button>' +
            '<button class="btn btn-sm" data-act="defer" data-id="' + esc(a.id) + '">보류</button>' +
          '</div>' +
        '</div>';
    }).join('');
    openSheet(n + '단계 승인', body, '<button class="btn" data-act="sheet-close">닫기</button>', { kicker: mdLabel(ui.date) + ' · ' + stepMeta(n).title });
  }

  /* ── 7. 동작 ─────────────────────────────────────────────────────── */
  /* LIVE 에서 단계 버튼이 하는 일.
     LIVE 태스크는 깃허브 · PC 기록을 요약한 줄이라, 데모처럼 표시만 '진행 중' 으로 바꾸면 아무 일도 일어나지 않습니다.
     그래서 단계마다 이미 있는 진짜 동작 하나에 잇습니다.
     view: true 는 보기 · 이동뿐이라 휴대폰 보기(보기 전용)에서도 됩니다. 나머지는 PC 에서만 됩니다. */
  var STEP_LIVE = {
    1: { label: '지금 동기화', icon: 'refresh', view: false },
    2: { label: 'PC 진단 보기', icon: 'shield', view: true },
    3: { label: '지시 내리기', icon: 'bolt', view: false },
    4: { label: '결과 검수하기', icon: 'approve', view: true },
    5: { label: '루프 1회 돌리기', icon: 'loop', view: false }
  };
  function stepLive(n) { return MODE === 'live' ? (STEP_LIVE[n] || null) : null; }
  function stepLiveButton(n, cls) {
    var a = STEP_LIVE[n];
    return '<button class="btn ' + cls + '" data-act="' + (a.view ? 'step-view' : 'step-run') + '" data-n="' + n + '">' +
      icon(a.icon) + a.label + '</button>';
  }

  function stepLiveRun(n) {
    if (!sheet.hidden) closeSheet();
    if (n === 1) {
      /* 동기화가 이미 돌고 있으면 bkSync 는 조용히 돌아옵니다 — 눌렀는데 아무 반응이 없는 것처럼 보이지 않게 알려 줍니다 */
      if (BK.busy) { toast('동기화가 이미 돌고 있어요 — 끝나면 화면이 바뀝니다'); return; }
      bkSync();
      return;
    }
    if (n === 2) { bkDoctorOpen(); return; }
    if (n === 3) {
      go('team');
      window.setTimeout(function () {
        var card = el('order-card');
        if (card) card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        var inp = el('order-input');
        if (inp) inp.focus();
      }, 180);
      toast('낮 작업으로 시킬 일을 적어 주세요 · 보내면 작업 큐에 쌓여요');
      return;
    }
    if (n === 4) {
      var pend = S.outputs.filter(function (o) { return o.status === 'pending'; }).length;
      var work = S.outputs.filter(function (o) { return o.status === 'working'; }).length;
      go('outputs', { filter: pend ? 'pending' : work ? 'working' : 'all' });
      toast(pend ? '승인을 기다리는 결과 ' + pend + '건이에요'
        : work ? '검토를 기다리는 결과 ' + work + '건이에요 · 병합은 깃허브에서 합니다'
        : '지금 검수를 기다리는 결과가 없어요');
      return;
    }
    if (n === 5) { bkSchedRun(); return; }
  }

  function runStep(n) {
    if (stepLive(n)) { stepLiveRun(n); return; }
    var loop = ensureLoop(ui.date);
    var tasks = loop.steps[n - 1].tasks;
    var started = 0;
    tasks.forEach(function (t) { if (t.status === '대기') { t.status = '진행 중'; started++; } });
    pushShift((started ? '실행' : '확인') + ' · ' + n + '단계 ' + stepMeta(n).title + ' — ' + (started || tasks.length) + '개 태스크');
    persist();
    render();
    toast(started ? n + '단계를 실행했어요 · ' + started + '개 태스크 진행 중' : n + '단계에 대기 중인 태스크가 없어요');
  }

  function finishStep(n) {
    var loop = ensureLoop(ui.date);
    var tasks = loop.steps[n - 1].tasks;
    var done = 0;
    tasks.forEach(function (t) { if (t.status === '진행 중') { t.status = '완료'; done++; } });
    pushShift('완료 · ' + n + '단계 ' + stepMeta(n).title + ' — ' + done + '개 태스크');
    persist();
    render();
    toast(done ? n + '단계를 마쳤어요 · ' + done + '개 태스크 완료' : '진행 중인 태스크가 없어요 — 먼저 지금 실행을 눌러 주세요', done ? '' : 'alert');
  }

  function retryStep(n) {
    var loop = ensureLoop(ui.date);
    var tasks = loop.steps[n - 1].tasks;
    var fixed = 0;
    tasks.forEach(function (t) { if (t.status === '오류') { t.status = '진행 중'; fixed++; } });
    pushShift('재시도 · ' + n + '단계 ' + stepMeta(n).title + (fixed ? ' — ' + fixed + '건 다시 실행' : ''));
    persist();
    render();
    toast(fixed ? n + '단계 오류 ' + fixed + '건을 다시 돌렸어요' : '다시 돌릴 오류가 없어요');
  }

  function pushShift(text) {
    if (!S.shifts) S.shifts = [];
    S.shifts.unshift({ at: nowHM(), text: text });
    S.shifts = S.shifts.slice(0, 14);
  }

  function automaticTeams() {
    return S.teams.filter(function (t) { return t.id !== 'meta'; });
  }

  function pickTeam(pref) {
    if (pref && pref !== 'auto') {
      var named = teamById(pref);
      if (named && named.id && named.id !== 'meta') return named;
    }
    var live = automaticTeams().filter(function (t) { return t.state !== 'limit' && t.id !== 'lead' && !teamPaused(t.id); });
    if (!live.length) live = automaticTeams();
    live.sort(function (a, b) { return a.usage - b.usage; });
    return live[0] || teamById('lead');
  }

  /* 실행 유형에 맞는 기본 담당 팀 — 대표님이 팀을 직접 고르면 그 선택을 존중합니다. */
  function autoTeamFor(kind) {
    if (kind === 'coding' || kind === 'sync' || kind === 'doctor') return 'field';
    return 'auto';
  }

  /* 24시 AI 지시 한 건을 화면 상태 · 큐 · 서버에 같이 넣습니다. */
  function pushOrder(text, teamPref, runKind, repo) {
    text = (text || '').trim();
    if (!text) return null;
    var kindId = runKind || 'auto';
    var loopCfg = { enabled: !!ui.loop.enabled, maxRounds: ui.loop.rounds };
    var pool = (!teamPref || teamPref === 'auto') ? autoTeamFor(kindId) : teamPref;
    var team = pickTeam(pool);
    var limited = limitAuto() && team.usage >= teamLimitPct();
    var orderId = 'q' + Date.now();
    var repoId = repo || 'Jin';
    S.queue.unshift({
      id: orderId,
      title: text,
      team: team.id,
      who: team.who,
      kind: '지시',
      run_kind: kindId,
      repo: repoId,
      loop: loopCfg,
      status: limited ? '대기' : '진행 중',
      waited: '방금',
      at: nowHM(),
      origin: 'rep'
    });
    var n = currentStepN() || 1;
    ensureLoop(ANCHOR).steps[n - 1].tasks.push({ t: text, team: team.id, status: limited ? '대기' : '진행 중', added: true });
    var bud = S.settings.budget;
    if (bud) bud.used = bud.limit ? Math.min(bud.limit, bud.used + 1) : bud.used + 1;
    pushShift('배정 · ' + team.who + ' ← "' + text + '" (' + n + '단계 루프에 추가)');
    if (!S.handoffs) S.handoffs = [];
    S.handoffs.unshift({
      id: 'h' + Date.now(),
      at: nowHM(),
      from: 'rep',
      to: team.id,
      kind: '지시',
      title: text,
      detail: '대표님이 ' + team.name + '(' + team.who + ')에게 직접 지시했습니다. ' + n + '단계 루프와 작업 큐에 들어갔습니다.',
      status: 'done'
    });
    S.handoffs = S.handoffs.slice(0, 12);
    persist();
    render();
    var stored = bkQueueCommand(orderId, text, team, kindId, repoId, loopCfg);
    return { team: team, n: n, limited: limited, stored: stored, kind: kindId };
  }

  function orderToast(r) {
    if (!r) return;
    var kindBit = r.kind && r.kind !== 'auto' ? (KIND_LABEL[r.kind] || r.kind) + ' · ' : '';
    toast(kindBit + r.team.name + '에 지시했어요 · ' + r.n + '단계 루프와 작업 큐에 추가' +
      (r.limited ? (BK.state === 'server' ? ' (한도에 닿음 — 서버가 여유 있는 팀에 넘겨요)' : ' (한도 대기 — 재개 후 실행)') : '') +
      ' · ' + r.stored, r.limited ? 'alert' : '');
  }

  function addOrder() {
    if (viewStop()) return;
    var input = el('order-input');
    var sel = el('order-select');
    if (!input) return;
    var text = (input.value || '').trim();
    if (!text) {
      toast('지시할 내용을 먼저 적어 주세요', 'alert');
      input.focus();
      return;
    }
    var repoEl = el('order-repo');
    if (repoEl) ui.orderRepo = repoEl.value || ui.orderRepo;
    var r = pushOrder(text, sel ? sel.value : 'auto', ui.orderKind, ui.orderRepo);
    if (!r) return;
    orderToast(r);
    /* 방금 넣은 지시가 실시간 큐에 바로 뜨게 */
    window.setTimeout(bkLoadQueue, 500);
    var again = el('order-input');
    if (again) again.focus();
  }

  /* 실행 유형 칩 — 화면을 다시 그리지 않고 상태만 바꿉니다 (입력 중인 글 보존). */
  function setOrderKind(kind) {
    ui.orderKind = kind || 'auto';
    var box = el('order-kinds');
    if (box) {
      box.querySelectorAll('.kind-chip').forEach(function (b) {
        var on = b.getAttribute('data-kind') === ui.orderKind;
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    }
    var wrap = el('order-repo-wrap');
    if (wrap) wrap.classList.toggle('is-off', ui.orderKind !== 'coding');
    var hint = el('order-mode-hint');
    if (hint) {
      var k = ORDER_KINDS.filter(function (x) { return x.id === ui.orderKind; })[0] || ORDER_KINDS[0];
      hint.innerHTML = icon('bolt') + '<span>' + esc(k.hint) + '</span>';
    }
  }

  function setAiKind(kind) {
    ui.aiKind = kind || 'auto';
    var box = el('ai-kinds');
    if (box) {
      box.querySelectorAll('.kind-chip').forEach(function (b) {
        var on = b.getAttribute('data-kind') === ui.aiKind;
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    }
    var wrap = el('ai-repo-wrap');
    if (wrap) wrap.classList.toggle('is-off', ui.aiKind !== 'coding');
    var hint = el('ai-mode-hint');
    if (hint) {
      var k = ORDER_KINDS.filter(function (x) { return x.id === ui.aiKind; })[0] || ORDER_KINDS[0];
      hint.innerHTML = icon('bolt') + '<span>' + esc(k.hint) + '</span>';
    }
    var lab = el('ai-kind-label');
    if (lab) {
      var kk = ORDER_KINDS.filter(function (x) { return x.id === ui.aiKind; })[0] || ORDER_KINDS[0];
      lab.textContent = kk.label;
    }
  }

  /* 24시 AI 지시 모달 — 모바일 빠른 지시(＋)와 팀 화면에서 엽니다. */
  function openAiOrderSheet() {
    var opts = [['auto', '총괄 팀장 자동 배분']].concat(automaticTeams().map(function (t) { return [t.id, t.name]; }))
      .map(function (p) { return '<option value="' + esc(p[0]) + '">' + esc(p[1]) + '</option>'; }).join('');
    var body = '' +
      '<div class="ai-order">' +
        '<div class="ai-order-top">' + icon('bolt') + '<b>24시 AI에 지시</b>' +
          '<small>실행 유형을 고르면 서버가 실제로 일하고, 상세는 결과·승인함에 남습니다</small></div>' +
        '<label class="sheet-label" for="ai-input"><span>지시 내용</span><b>한 줄이면 충분합니다</b></label>' +
        '<textarea class="sheet-area ai-order-area" id="ai-input" maxlength="300" spellcheck="false" placeholder="예: Jin 테스트 돌리고 실패한 곳 알려 줘"></textarea>' +
        '<p class="sheet-label"><span>실행 유형</span><b id="ai-kind-label">' + esc((ORDER_KINDS.filter(function (k) { return k.id === ui.aiKind; })[0] || ORDER_KINDS[0]).label) + '</b></p>' +
        '<div class="order-kinds" id="ai-kinds" role="group" aria-label="실행 유형">' + orderKindChips('ai', ui.aiKind) + '</div>' +
        '<div class="ai-order-grid">' +
          '<label class="sc-field"><span>담당</span><select class="order-select" id="ai-team" aria-label="담당 팀">' + opts + '</select></label>' +
          '<label class="sc-field' + (ui.aiKind === 'coding' ? '' : ' is-off') + '" id="ai-repo-wrap"><span>코딩 대상</span>' +
            '<select class="order-select" id="ai-repo" aria-label="코딩 대상 저장소">' + repoOptions(ui.aiRepo) + '</select></label>' +
        '</div>' +
        loopRowHtml('ai') +
        '<p class="order-mode-hint" id="ai-mode-hint">' + icon('bolt') + '<span>' +
          esc((ORDER_KINDS.filter(function (k) { return k.id === ui.aiKind; })[0] || ORDER_KINDS[0]).hint) + '</span></p>' +
      '</div>';
    var foot = '<button class="btn" data-act="sheet-close">닫기</button>' +
      '<button class="btn btn-primary" data-act="ai-order-send">' + icon('bolt') + '지시 보내기</button>';
    openSheet('24시 AI 지시', body, foot, { kicker: 'v5.5 · 실제 실행 엔진', wide: true });
    var inp = el('ai-input');
    if (inp) window.setTimeout(function () { inp.focus(); }, 120);
  }

  function submitAiOrder() {
    if (viewStop()) return;
    var inp = el('ai-input');
    var text = inp ? (inp.value || '').trim() : '';
    if (!text) {
      toast('지시할 내용을 먼저 적어 주세요', 'alert');
      if (inp) inp.focus();
      return;
    }
    var teamSel = el('ai-team');
    var repoEl = el('ai-repo');
    if (repoEl) ui.aiRepo = repoEl.value || ui.aiRepo;
    closeSheet();
    var r = pushOrder(text, teamSel ? teamSel.value : 'auto', ui.aiKind, ui.aiRepo);
    orderToast(r);
    window.setTimeout(bkLoadQueue, 500);
  }

  function approveCore(id) {
    var a = approvalById(id);
    if (!a) return { ok: false, reason: 'none', title: '' };
    if (a.status !== 'pending') return { ok: false, reason: 'done', title: a.title };
    var out = a.outputId ? outputById(a.outputId) : null;

    a.status = 'done';
    a.doneAt = nowHM();
    if (out) { out.status = 'done'; out.doneAt = nowHM(); }
    pushShift('대표 승인 기록 · ' + a.title);
    return { ok: true, title: a.title };
  }

  function approve(id) {
    var r = approveCore(id);
    persist();
    closeSheet();
    render();
    if (r.ok) {
      bkDecide(id, 'approve', r.title);
      toast(r.title + ' — 승인 기록을 남겼어요');
    } else toast('이미 처리된 승인입니다', 'alert');
  }

  function defer(id) {
    var a = approvalById(id);
    if (!a) return;
    a.status = 'deferred';
    var out = a.outputId ? outputById(a.outputId) : null;
    if (out) out.status = 'held';
    pushShift('대표 보류 · ' + a.title);
    persist();
    closeSheet();
    render();
    toast(a.title + ' — 보류로 내렸어요 · ' + bkDecide(id, 'hold', a.title));
  }

  function outHold(outId) {
    var o = outputById(outId);
    if (!o) return;
    if (o.approvalId) {
      var a = approvalById(o.approvalId);
      if (a) a.status = 'deferred';
    }
    o.status = 'held';
    pushShift('대표 보류 · ' + o.title);
    persist();
    render();
    toast(o.title + ' — 보류로 내렸어요 · ' + bkDecide(o.approvalId || o.id, 'hold', o.title));
  }

  function outRestore(outId) {
    var o = outputById(outId);
    if (!o) return;
    if (o.approvalId) {
      var a = approvalById(o.approvalId);
      if (a) a.status = 'pending';
    }
    o.status = 'pending';
    pushShift('대표 다시 올림 · ' + o.title);
    persist(); render();
    toast(o.title + ' — 승인 대기로 다시 올렸어요 · ' + bkDecide(o.approvalId || o.id, 'restore', o.title));
  }

  function outputCopyText(o) {
    if (o.type === 'pr') return (o.url || '') + '\n' + o.title;
    return o.title + '\n' + (o.sub || '');
  }

  function copyOutput(outId) {
    var o = outputById(outId);
    if (!o) return;
    var text = outputCopyText(o);
    copyText(text).then(function (ok) {
      if (ok) { toast(o.title + ' 내용을 복사했어요'); return; }
      openSheet('복사할 내용',
        '<div class="sheet-label"><span>아래 내용을 직접 선택해 복사해 주세요</span></div>' +
        '<textarea class="sheet-area" readonly>' + esc(text) + '</textarea>',
        '<button class="btn" data-act="sheet-close">닫기</button>');
    });
  }

  function retryQueue(id) {
    var q = S.queue.filter(function (x) { return x.id === id; })[0];
    if (!q || q.status !== '오류') return;
    q.status = '진행 중';
    q.error = '';
    pushShift('재시도 · ' + q.who + ' — ' + q.title);
    persist();
    render();
    toast('재시도를 큐에 넣었어요 · ' + q.who + ' · ' + bkDecide(id, 'retry', q.title));
  }

  /* 커맨드 팔레트 · 퀵 액션 · 핸드오프 */
  var PAL = { items: [], idx: 0 };

  function openHandoffSheet(id) {
    var h = (S.handoffs || []).filter(function (x) { return x.id === id; })[0];
    if (!h) return;
    var from = h.from === 'rep' ? '대표님' : (teamById(h.from).who || teamById(h.from).name || h.from);
    var to = h.to === 'rep' ? '대표님' : (teamById(h.to).who || teamById(h.to).name || h.to);
    var body = '' +
      '<div class="ts-top">' +
        '<span class="ho-kind ' + kindTone(h.kind) + '">' + esc(h.kind) + '</span>' +
        '<span class="ts-step">' + esc(h.at) + ' · ' + (h.status === 'wait' ? '대기 중' : '완료') + '</span>' +
      '</div>' +
      '<h3 class="ts-title">' + esc(h.title) + '</h3>' +
      '<div class="ho-flow">' +
        '<span class="ho-flow-who"><i class="dot ' + esc(h.from) + '"></i><b>' + esc(from) + '</b><small>보낸 쪽</small></span>' +
        icon('arrow', 'ho-flow-arrow') +
        '<span class="ho-flow-who"><i class="dot ' + esc(h.to) + '"></i><b>' + esc(to) + '</b><small>받는 쪽</small></span>' +
      '</div>' +
      '<p class="ts-lead">' + esc(h.detail) + '</p>' +
      '<div class="ts-block"><p class="ts-label">' + icon('shift') + '인계 정보</p>' +
        '<div class="ts-meta">' +
          '<div><span>시각</span><b>' + esc(h.at === '지금' ? nowHM() : h.at) + '</b></div>' +
          '<div><span>종류</span><b>' + esc(h.kind) + '</b></div>' +
          '<div><span>상태</span><b>' + (h.status === 'wait' ? '대표님 결정 대기' : '처리 완료') + '</b></div>' +
        '</div>' +
      '</div>' +
      (h.outputId && outputById(h.outputId) ? (function (o) {
        var attr = o.type === 'pr'
          ? ' data-act="pr-open" data-id="' + esc(o.id) + '"'
          : ' data-act="go-close" data-tab="outputs" data-filter="all"';
        return '<button class="pv-cta"' + attr + '>' + icon('inbox') + '연결된 결과 · ' + esc(o.title) + '</button>';
      })(outputById(h.outputId)) : '');

    var foot = '<button class="btn" data-act="sheet-close">닫기</button>';
    if (h.status === 'wait') foot += '<button class="btn btn-primary" data-act="go-close" data-tab="outputs" data-filter="pending">' + icon('approve') + '승인함에서 결정</button>';

    openSheet('핸드오프 상세', body, foot, { kicker: 'AI 팀 · ' + from + ' → ' + to });
  }

  function setAutonomy(id, mode) {
    var row = ((S.settings.autonomy) || []).filter(function (x) { return x.id === id; })[0];
    if (!row) return;
    var hard = id === 'merge';
    row.mode = mode === 'auto' ? 'auto' : 'ask';
    var y = window.scrollY;
    persist();
    render();
    window.scrollTo(0, y);
    if (row.mode === 'auto') {
      toast(hard
        ? row.label + ' — 자동 실행으로 바꿨어요. 다음부터 승인 없이 실행되고 로그만 남습니다'
        : row.label + ' — 자동 실행으로 바꿨어요', hard ? 'alert' : '');
    } else {
      toast(row.label + ' — 대표님 승인 뒤에 실행합니다');
    }
  }

  function paletteData() {
    var items = [];
    var tabIcon = { loop: 'loop', team: 'users', outputs: 'inbox', settings: 'gear' };
    TABS.forEach(function (t) {
      items.push({ kind: '화면', icon: tabIcon[t], label: TAB_META[t].title, meta: TAB_META[t].eyebrow, keys: t + ' ' + TAB_META[t].title, run: function () { go(t); } });
    });
    allTasks(ui.date).forEach(function (x) {
      var tm = teamById(x.task.team);
      items.push({
        kind: '태스크', icon: 'list', label: x.task.t, meta: x.n + '단계 · ' + (tm.who || tm.name) + ' · ' + x.task.status,
        keys: mdLabel(ui.date) + ' ' + x.n + '단계 ' + tm.name + ' ' + x.task.t,
        run: function () { openTaskSheet(ui.date, x.n, x.i); }
      });
    });
    (S.teams || []).forEach(function (t) {
      items.push({
        kind: '팀원', icon: 'users', label: t.who + ' · ' + t.name, meta: t.area + ' · ' + teamLabel(t) + ' · ' + usageText(t),
        keys: t.who + ' ' + t.name + ' ' + t.area,
        run: function () { openTeamSheet(t.id); }
      });
    });
    (S.outputs || []).forEach(function (o) {
      if (o.type !== 'pr') return;
      var num = o.prNumber || (/pull\/(\d+)/.exec(o.url || '') || [])[1] || '';
      items.push({
        kind: 'PR', icon: 'branch', label: 'PR #' + num + ' · ' + o.title, meta: o.sub,
        keys: 'pr ' + num + ' ' + o.url + ' ' + o.title,
        run: function () { openPrSheet(o.id); }
      });
    });
    (S.approvals || []).forEach(function (a) {
      if (a.status !== 'pending') return;
      items.push({
        kind: '승인', icon: 'approve', label: a.title, meta: a.kind + ' · ' + a.wait,
        keys: '승인 ' + a.kind + ' ' + a.title,
        run: function () { go('outputs', { filter: 'pending' }); }
      });
    });
    return items;
  }

  function paletteFilter(q) {
    var norm = String(q || '').toLowerCase().replace(/\s+/g, ' ').trim();
    var list = PAL.items.map(function (it, i) { return { it: it, i: i }; });
    if (norm) {
      var scored = [];
      list.forEach(function (row) {
        var label = row.it.label.toLowerCase();
        var hay = (row.it.meta + ' ' + row.it.keys).toLowerCase();
        var at = label.indexOf(norm);
        if (at < 0 && hay.indexOf(norm) < 0) return;
        var score = at >= 0 ? at : 100 + hay.indexOf(norm);
        scored.push({ it: row.it, score: score, order: row.i });
      });
      scored.sort(function (a, b) { return a.score - b.score || a.order - b.order; });
      return scored.map(function (x) { return x.it; });
    }
    return PAL.items.slice(0, 9);
  }

  function paletteRender() {
    var list = paletteFilter(ui.paletteQuery);
    if (PAL.idx >= list.length) PAL.idx = 0;
    var html = list.length ? list.map(function (it, i) {
      return '' +
        '<button class="cmdk-item' + (i === PAL.idx ? ' on' : '') + '" role="option" aria-selected="' + (i === PAL.idx) + '" ' +
          'data-act="palette-go" data-idx="' + i + '">' +
          '<span class="cmdk-ico"><svg><use href="#i-' + esc(it.icon) + '"/></svg></span>' +
          '<span class="cmdk-text"><b>' + esc(it.label) + '</b><small>' + esc(it.meta) + '</small></span>' +
          '<span class="cmdk-kind">' + esc(it.kind) + '</span>' +
        '</button>';
    }).join('') : '<div class="cmdk-empty">' + icon('search') + '<b>찾는 것이 없어요</b><small>태스크 · 팀원 이름 · PR 번호로 다시 쳐 보세요.</small></div>';
    PAL.list = list;
    paletteList.innerHTML = html;
    var active = paletteList.querySelector('.cmdk-item.on');
    if (active && active.scrollIntoView) active.scrollIntoView({ block: 'nearest' });
  }

  function paletteOpen() {
    PAL.items = paletteData();
    PAL.idx = 0;
    ui.paletteQuery = '';
    paletteInput.value = '';
    palette.hidden = false;
    document.body.style.overflow = 'hidden';
    paletteRender();
    window.setTimeout(function () { paletteInput.focus(); }, 30);
  }
  function paletteClose() {
    palette.hidden = true;
    document.body.style.overflow = sheet && !sheet.hidden ? 'hidden' : '';
  }
  function paletteGo(i) {
    var list = PAL.list || [];
    var it = list[i];
    if (!it) return;
    paletteClose();
    it.run();
  }

  function fabSet(open) {
    var fabEl = el('fab');
    if (!fabEl) return;
    fabEl.classList.toggle('open', !!open);
    fabEl.setAttribute('data-open', open ? '1' : '0');
    var main = fabEl.querySelector('.fab-main');
    if (main) {
      main.setAttribute('aria-expanded', open ? 'true' : 'false');
      main.setAttribute('aria-label', open ? '퀵 액션 닫기' : '퀵 액션 열기');
    }
  }

  function saveSettings() {
    persist();
    render();
    /* 설정은 바꿀 때마다 저장됩니다 — 이 버튼은 한 번 더 확실히 남길 뿐이라 어디에 남았는지를 알려 줍니다. */
    toast(BK.state === 'server' ? '설정을 저장했어요 · 서버에 기록됐어요' : '설정을 저장했어요 · 서버가 없어 이 브라우저에만 남아요');
  }

  function refreshLive() {
    if (!window.fetch) { toast('이 브라우저에서는 새로고침을 지원하지 않아요', 'alert'); return; }
    toast('LIVE 데이터를 다시 읽는 중…');
    fetch('data/live-state.json?t=' + Date.now(), { cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (state) {
        if (!state || !state.loops || !state.teams) throw new Error('LIVE 상태 형식이 아닙니다');
        var prev = S;
        DEMO = JSON.parse(JSON.stringify(state));
        BASE_SIG = baseSig(DEMO);
        upgradeTeams(DEMO);
        ANCHOR = DEMO.demoDate || ANCHOR;
        META = state.live || {};
        window.JIN_META = META;
        S = carryOwn(prev, JSON.parse(JSON.stringify(DEMO)));   /* 다시 읽어도 바꿔 둔 설정 · 내린 지시는 그대로 */
        ui.date = ANCHOR;
        ui.teamFilter = 'all';
        ui.outFilter = 'all';
        persist();
        render();
        toast('LIVE · ' + (META.generatedLabel || '새 데이터') + ' 로 맞췄어요');
      })
      .catch(function (err) { toast('새로고침 실패 — ' + (err && err.message ? err.message : err), 'alert'); });
  }

  function setMode(mode) {
    if (mode !== 'live' && mode !== 'demo') return;
    try { window.localStorage.setItem(MODE_KEY, mode); } catch (e) { /* 저장 막힌 환경 */ }
    toast(mode === 'live' ? 'LIVE 데이터로 전환합니다' : '데모 데이터로 전환합니다');
    window.setTimeout(function () { window.location.reload(); }, 160);
  }

  /* ── 8. 이벤트 ───────────────────────────────────────────────────── */
  /* ── 휴대폰 보기(보기 전용) ───────────────────────────────────────
     같은 와이파이의 휴대폰으로 연 화면은 보기만 됩니다. 서버가 바꾸는 요청(POST)을 전부 거절하므로,
     화면에서도 '바꾸는 버튼' 을 미리 막고 이유를 알려 줍니다. 아래 목록에 있는 것(보기 · 이동 · 복사)만 통과합니다. */
  var VIEW_MSG = '휴대폰에서는 보기만 돼요 — 바꾸는 일은 PC의 Jin 화면에서 해 주세요';
  var VIEW_PC_MSG = 'PC의 Jin 화면에서만 볼 수 있어요';
  var VIEW_ACTS = {
    'manmul-refresh': 1,
    'sheet-close': 1, 'log-open': 1, 'log-close': 1, 'theme-toggle': 1, 'run-round': 1, 'run-open': 1,
    'palette-open': 1, 'palette-close': 1, 'palette-go': 1, 'tab-open': 1, 'go': 1, 'go-close': 1, 'date': 1,
    'step-scroll': 1, 'step-view': 1, 'step-approve': 1, 'task-open': 1, 'team-open': 1, 'team-filter': 1, 'out-filter': 1,
    'out-copy': 1, 'out-edit': 1, 'pr-open': 1, 'bulk-open': 1, 'handoff-open': 1, 'doctor-run': 1,
    'fab-toggle': 1, 'fab-approve': 1,
    'week-toggle': 1, 'notify-toggle': 1      /* 이 휴대폰 화면의 표시 · 알림만 바꿉니다 (테마처럼 서버에는 아무것도 보내지 않음) */
  };
  var VIEW_RACTS = { 'mode': 1, 'pane': 1, 'sheet-close': 1, 'room-open': 1, 'card-open': 1, 'copy-open': 1 };
  var VIEW_PC_ONLY = { 'account-usage-open': 1, 'account-usage-refresh': 1, 'tg-open': 1 };

  function viewOnly() { return BK.state === 'server' && BK.viewOnly === true; }
  /* 보기 전용이면 알려 주고 true — 바꾸는 함수 맨 앞에서 씁니다. */
  function viewStop(pcOnly) {
    if (!viewOnly()) return false;
    toast(pcOnly ? VIEW_PC_MSG : VIEW_MSG, 'alert');
    return true;
  }

  document.addEventListener('click', function (e) {
    if (!viewOnly()) return;
    var t = e.target.closest && e.target.closest('[data-act], [data-ract]');
    if (!t) return;
    var act = t.getAttribute('data-act');
    var ract = t.getAttribute('data-ract');
    if ((act && VIEW_ACTS[act]) || (!act && ract && VIEW_RACTS[ract])) return;
    e.preventDefault();
    e.stopPropagation();
    viewStop(!!VIEW_PC_ONLY[act || ract]);
  }, true);

  document.addEventListener('submit', function (e) {
    if (!viewOnly()) return;
    e.preventDefault();
    e.stopPropagation();
    viewStop();
  }, true);

  document.addEventListener('change', function (e) {
    if (!viewOnly()) return;
    var t = e.target;
    if (!t || !t.getAttribute) return;
    var rc = t.getAttribute('data-rchange');
    if (!t.getAttribute('data-act') && !rc) return;
    if (rc === 'external') return;                      /* 칸반 '외부 일만 보기' 는 보기 필터 */
    e.stopPropagation();
    viewStop();
    render();                                           /* 바꾼 칸을 원래 값으로 되돌립니다 */
  }, true);

  document.addEventListener('dragstart', function (e) {
    if (!viewOnly()) return;
    if (!(e.target.closest && e.target.closest('.kb-card'))) return;
    e.preventDefault();
    e.stopPropagation();
    viewStop();
  }, true);

  document.addEventListener('click', function (e) {
    var nav = e.target.closest('[data-tab]');
    if (nav && !nav.hasAttribute('data-act') && !nav.closest('.sheet')) { go(nav.getAttribute('data-tab')); return; }

    if (e.target === sheet) { closeSheet(); return; }
    if (e.target === el('log-backdrop')) { bkCloseLog(); return; }

    var t = e.target.closest('[data-act]');
    if (!t) return;
    var act = t.getAttribute('data-act');

    switch (act) {
      case 'sheet-close': closeSheet(); break;
      case 'sync-now': bkSync(); break;
      case 'routine-toggle': bkRoutineAction(t.getAttribute('data-id'), 'toggle', t.getAttribute('aria-checked') !== 'true'); break;
      case 'manmul-refresh': refreshManmul(true); break;
      case 'manmul-retry': retryManmul(t.getAttribute('data-id')); break;
      case 'routine-run': bkRoutineAction(t.getAttribute('data-id'), 'run-now'); break;
      case 'log-open': bkOpenLog(); break;
      case 'log-close': bkCloseLog(); break;
      case 'q-cancel': bkQueueAction(t.getAttribute('data-id'), 'cancel'); break;
      case 'q-pause': bkQueueAction(t.getAttribute('data-id'), 'pause'); break;
      case 'q-resume': bkQueueAction(t.getAttribute('data-id'), 'resume'); break;
      case 'theme-toggle': toggleTheme(); break;
      case 'loop-toggle': setLoopEnabled(t.getAttribute('aria-checked') !== 'true', t.getAttribute('data-scope')); break;
      case 'loop-rounds': bumpLoopRounds(Number(t.getAttribute('data-delta'))); break;
      case 't3-rounds': bumpLoopRounds(Number(t.getAttribute('data-delta'))); break;
      case 't3-rule': setT3Rule(t.getAttribute('data-key'), t.getAttribute('aria-checked') !== 'true'); break;
      case 'run-round': selectRunRound(Number(t.getAttribute('data-n'))); break;
      case 't3-open-order': {
        closeSheet();
        go('team');
        window.setTimeout(function () {
          var card = el('order-card');
          if (card) card.scrollIntoView({ behavior: 'smooth', block: 'center' });
          var inp = el('order-input');
          if (inp) inp.focus();
        }, 180);
        toast('T3 라운드 루프로 지시할 내용을 적어 주세요 · 최대 ' + ui.loop.rounds + '라운드');
        break;
      }
      case 'q-retry': bkQueueAction(t.getAttribute('data-id'), 'retry'); break;
      case 'run-open': openRunSheet(t.getAttribute('data-run'), t.getAttribute('data-id')); break;
      case 'run-retry': runRetry(t.getAttribute('data-id')); break;
      case 'order-kind': setOrderKind(t.getAttribute('data-kind')); break;
      case 'ai-kind': setAiKind(t.getAttribute('data-kind')); break;
      case 'ai-order-send': submitAiOrder(); break;
      case 'sched-toggle': bkSchedToggle(); break;
      case 'sched-run': bkSchedRun(); break;
      case 'sched-stage': {
        var sd = bkSchedDoc() || {};
        bkSchedPost({ auto_stage_check: !sd.auto_stage_check }, !sd.auto_stage_check ? '사이클마다 단계 점검을 켰어요' : '단계 점검을 껐어요');
        break;
      }
      case 'doctor-run': bkDoctorOpen(); break;
      case 'account-usage-open': openAccountUsage(); break;
      case 'account-usage-refresh': bkLoadAccountUsage(true); break;
      case 'atlas-rebuild': loadAtlas(true); break;
      case 'manmul-save': saveManmulFolder(); break;
      case 'phone-view-toggle': bkPhoneViewToggle(); break;
      case 'drive-toggle': bkDriveToggle(); break;
      case 'drive-folder-save': bkDriveSaveFolder(); break;
      case 'watchdog-toggle': bkWatchdogToggle(); break;
      case 'watchdog-kakao-off': bkWatchdogKakaoOff(); break;
      case 'watchdog-quiet': bkWatchdogQuiet(); break;
      case 'watchdog-more': bkWatchdogMore(); break;
      case 'watchdog-tick': bkWatchdogTick(); break;
      case 'briefing-toggle': bkBriefingToggle(); break;
      case 'briefing-sync-toggle':
        if (!BK.briefingBusy) bkBriefingPost({ syncBefore: (briefingState() || {}).syncBefore === false },
          '브리핑 전 동기화 설정을 바꿨어요');
        break;
      case 'briefing-make': bkBriefingMake(); break;
      case 'briefing-send': bkBriefingSend(); break;
      case 'phone-view-copy': {
        var pvUrl = t.getAttribute('data-url') || '';
        copyText(pvUrl).then(function (ok) {
          toast(ok ? '주소를 복사했어요 — 휴대폰으로 보내서 여세요' : '복사하지 못했어요 — 주소를 직접 적어 주세요', ok ? '' : 'alert');
        });
        break;
      }

      case 'mode-set': setMode(t.getAttribute('data-mode')); break;
      case 'live-refresh': refreshLive(); break;
      case 'palette-open': paletteOpen(); break;
      case 'palette-close': paletteClose(); break;
      case 'palette-go': paletteGo(Number(t.getAttribute('data-idx'))); break;

      case 'tab-open': go(t.getAttribute('data-tab')); break;

      case 'fab-toggle': fabSet(!el('fab').classList.contains('open')); break;
      case 'fab-order': {
        fabSet(false);
        openAiOrderSheet();
        break;
      }
      case 'fab-approve': fabSet(false); go('outputs', { filter: 'pending' }); break;

      case 'handoff-open': openHandoffSheet(t.getAttribute('data-id')); break;
      case 'autonomy-set': setAutonomy(t.getAttribute('data-id'), t.getAttribute('data-mode')); break;

      case 'go': go(t.getAttribute('data-tab'), { filter: t.getAttribute('data-filter') || '' }); break;
      case 'go-close':
        closeSheet();
        go(t.getAttribute('data-tab'), { filter: t.getAttribute('data-filter') || '' });
        break;

      case 'date': {
        var d = t.getAttribute('data-date');
        if (!/^\d{4}-\d{2}-\d{2}$/.test(d || '')) break;
        /* 기록이 없는 날(주간 스트립 밖의 내일 · 어제)도 엽니다 — 전에는 '아직 없어요' 만 뜨고 열리지 않았습니다 */
        ensureLoop(d);
        ui.date = d;
        persist(); render();
        window.scrollTo(0, 0);
        toast(mdLabel(d) + ' ' + dayLabel(d) + '요일 루프를 열었어요' +
          (allTasks(d).length ? '' : (d > ANCHOR ? ' · 아직 잡힌 일이 없어요' : ' · 남은 기록이 없어요')));
        break;
      }

      case 'step-scroll': {
        var target = el('step-' + t.getAttribute('data-n'));
        if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        break;
      }

      case 'step-run': runStep(Number(t.getAttribute('data-n'))); break;
      case 'step-view': {
        /* 보기 · 이동뿐인 단계 동작 — 휴대폰 보기에서도 통과하므로 view 로 표시된 것만 합니다 */
        var vn = Number(t.getAttribute('data-n'));
        var va = stepLive(vn);
        if (va && va.view) stepLiveRun(vn);
        break;
      }
      case 'step-finish': finishStep(Number(t.getAttribute('data-n'))); break;
      case 'step-retry': retryStep(Number(t.getAttribute('data-n'))); break;
      case 'step-approve': openApprovalSheet(Number(t.getAttribute('data-n'))); break;

      case 'task-open': openTaskSheet(t.getAttribute('data-date'), Number(t.getAttribute('data-n')), Number(t.getAttribute('data-i'))); break;

      case 'task-rerun': {
        var dateKey = t.getAttribute('data-date');
        var n = Number(t.getAttribute('data-n'));
        var i = Number(t.getAttribute('data-i'));
        var loop = ensureLoop(dateKey);
        var task = loop.steps[n - 1].tasks[i];
        if (!task) break;
        task.status = '진행 중';
        pushShift('재실행 · ' + n + '단계 · ' + task.t);
        persist(); render(); closeSheet();
        toast('태스크를 다시 돌렸어요 · ' + teamById(task.team).who);
        break;
      }

      case 'team-open': openTeamSheet(t.getAttribute('data-id')); break;

      case 'team-state': {
        var tid = t.getAttribute('data-id');
        var team = teamById(tid);
        if (!team.id) break;
        var paused = pausedTeams().slice();
        var wasPaused = paused.indexOf(tid) >= 0;
        if (!wasPaused && paused.length + 1 >= automaticTeams().length) {
          toast('적어도 한 팀은 지시를 맡아야 해서 일시정지할 수 없어요', 'alert');
          break;
        }
        S.settings.pausedTeams = wasPaused
          ? paused.filter(function (x) { return x !== tid; })
          : paused.concat([tid]);
        pushShift((wasPaused ? '다시 맡기기' : '일시정지') + ' · ' + team.who);
        persist(); render(); openTeamSheet(tid);
        toast(wasPaused
          ? team.who + '에게 다시 새 지시를 맡겨요'
          : team.who + ' 일시정지 · 새 지시는 다음 팀이 맡고, 이미 도는 일은 그대로 끝나요');
        break;
      }

      case 'team-jump': {
        var jid = t.getAttribute('data-id');
        closeSheet();
        go('team');
        var sel2 = el('order-select');
        if (sel2) sel2.value = jid;
        var inp2 = el('order-input');
        if (inp2) window.setTimeout(function () { inp2.focus(); }, 200);
        toast(teamById(jid).name + '에 지시할 내용을 적어 주세요');
        break;
      }

      case 'team-filter':
        ui.teamFilter = t.getAttribute('data-id');
        persist(); render();
        var qc = el('queue');
        if (qc) qc.scrollIntoView({ behavior: 'smooth', block: 'start' });
        break;

      case 'out-filter':
        ui.outFilter = t.getAttribute('data-id');
        persist(); render();
        break;

      case 'order-chip': {
        var oi = el('order-input');
        if (oi) {
          oi.value = t.getAttribute('data-text') || '';
          oi.focus();
          oi.setSelectionRange(oi.value.length, oi.value.length);
        }
        break;
      }

      case 'order-for': {
        var tid2 = t.getAttribute('data-id');
        var sel3 = el('order-select');
        if (sel3) sel3.value = tid2;
        var inp3 = el('order-input');
        var card = el('order-card');
        if (card) card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        if (inp3) window.setTimeout(function () { inp3.focus(); }, 160);
        toast(teamById(tid2).name + '에 지시할 내용을 적어 주세요');
        break;
      }

      case 'queue-retry': retryQueue(t.getAttribute('data-id')); break;

      case 'out-approve': {
        var o = outputById(t.getAttribute('data-id'));
        if (!o) break;
        if (o.approvalId && approvalById(o.approvalId)) approve(o.approvalId);
        else { o.status = 'done'; pushShift('대표 승인 기록 · ' + o.title); persist(); closeSheet(); render(); bkDecide(o.id, 'approve', o.title); toast(o.title + ' — 승인 기록을 남겼어요'); }
        break;
      }

      case 'out-hold': outHold(t.getAttribute('data-id')); break;
      case 'out-restore': outRestore(t.getAttribute('data-id')); break;
      case 'out-copy': copyOutput(t.getAttribute('data-id')); break;

      case 'out-edit': {
        var oo = outputById(t.getAttribute('data-id'));
        if (!oo) break;
        if (oo.type === 'pr') openPrSheet(oo.id);
        else toast('이 결과는 고칠 내용이 없어요');
        break;
      }

      case 'pr-open': openPrSheet(t.getAttribute('data-id')); break;

      case 'bulk-open': openBulkSheet(); break;
      case 'bulk-approve': {
        var boxes = Array.prototype.slice.call(document.querySelectorAll('[data-bulk-id]:checked'));
        if (!boxes.length) { toast('승인할 건을 선택해 주세요', 'alert'); break; }
        var ok = 0, skip = 0;
        boxes.forEach(function (b) {
          var bid = b.getAttribute('data-bulk-id');
          var r = approveCore(bid);
          if (r.ok) { ok++; bkDecide(bid, 'approve', r.title); }
          else skip++;
        });
        persist(); closeSheet(); render();
        toast(ok + '건을 승인했어요' + (skip ? ' · ' + skip + '건은 이미 처리됨' : '') + ' · ' + (BK.state === 'server' ? '서버 기록됨' : '브라우저 임시 저장'), skip ? 'alert' : '');
        break;
      }

      case 'approve': approve(t.getAttribute('data-id')); break;
      case 'defer': defer(t.getAttribute('data-id')); break;

      case 'sched-step-toggle': {
        var sc3 = scheduleOf(Number(t.getAttribute('data-n')));
        if (!sc3) break;
        sc3.on = !sc3.on;
        persist(); render();
        toast(stepMeta(sc3.n).title + ' ' + (sc3.on ? '자동 실행 켜짐' : '꺼짐'));
        break;
      }

      case 'muse-toggle':
        if (BK.museReview && (BK.museReview.museReview.enabled ||
            window.confirm('7일간 Jin PR 제목·본문·변경 내용을 유료 뮤즈에 보내 검토할까요?'))) {
          loadMuseReview({ enabled: !BK.museReview.museReview.enabled });
        }
        break;
      case 'live-ai-toggle': {
        if (BK.state !== 'server' || !BK.health || !BK.health.ai) break;
        var enable = !BK.health.ai.allowLiveCli;
        if (enable && !window.confirm('실제 AI 실행을 허용할까요? 코딩 지시와 대상 저장소의 작업 맥락, 그리고 자동 실행을 켠 작업방의 요청이 claude · codex CLI 로 전달되고 구독 사용량을 씁니다.')) break;
        bkJson('/api/live-agents', { method: 'POST', body: JSON.stringify({ allowLiveCli: enable }) }).then(function (doc) {
          if (!doc.ok) throw new Error(doc.message || 'save');
          BK.health.ai.allowLiveCli = doc.allowLiveCli === true;
          if (RM.auto) RM.auto.allowed = doc.allowLiveCli === true;
          render();
          toast(doc.allowLiveCli ? '실제 AI 실행을 허용했어요' : '실제 AI 실행을 껐어요');
        }).catch(function () { toast('실제 AI 실행 설정을 저장하지 못했어요', 'alert'); });
        break;
      }

      case 'limit-toggle':
        S.settings.limit.autoSwitch = !limitAuto();
        persist(); render();
        toast(S.settings.limit.autoSwitch
          ? '한도 교대를 켰어요 · ' + teamLimitPct() + '%에 닿으면 다음 팀에 넘겨요'
          : '한도 교대를 껐어요 · 한도를 넘어도 지시한 팀이 그대로 맡아요');
        break;

      case 'week-toggle':
        S.settings.weekStrip = !S.settings.weekStrip;
        persist(); render();
        toast('주간 루프 스트립 ' + (S.settings.weekStrip ? '표시' : '숨김'));
        break;

      case 'notify-toggle': {
        var nid = t.getAttribute('data-id');
        if (!S.settings.notify) S.settings.notify = { start: true, approve: true };
        S.settings.notify[nid] = !S.settings.notify[nid];
        persist(); render();
        toast((nid === 'start' ? '루프 시작 알림' : '승인 요청 알림') + ' ' + (S.settings.notify[nid] ? '켜짐' : '꺼짐'));
        break;
      }

      case 'save-settings': saveSettings(); break;

      case 'reset-demo': {
        if (!ui.resetArmed) {
          ui.resetArmed = true;
          render();
          toast(MODE === 'live' ? '한 번 더 누르면 마지막 LIVE 값으로 돌아갑니다' : '한 번 더 누르면 데모 데이터로 돌아갑니다');
          window.setTimeout(function () {
            ui.resetArmed = false;
            if (ui.tab === 'settings') render();
          }, 4000);
          break;
        }
        try { window.localStorage.removeItem(STORAGE_KEY); } catch (err) {}
        S = JSON.parse(JSON.stringify(DEMO));
        ui.resetArmed = false;
        ui.date = ANCHOR;
        ui.teamFilter = 'all';
        ui.outFilter = 'all';
        persist(); render();
        toast(MODE === 'live' ? '마지막 LIVE 값으로 되돌렸어요' : '데모 데이터로 초기화했어요');
        break;
      }
    }
  });

  document.addEventListener('submit', function (e) {
    if (e.target && e.target.id === 'order-form') {
      e.preventDefault();
      addOrder();
    }
  });

  document.addEventListener('input', function (e) {
    var id = e.target && e.target.id;
    if (id === 'manmul-folder') BK.manmulDraft = e.target.value;
    if (id === 'cmdk-input') {
      ui.paletteQuery = e.target.value;
      PAL.idx = 0;
      paletteRender();
    }
  });

  document.addEventListener('change', function (e) {
    var t = e.target;
    if (!t || !t.getAttribute) return;
    var act = t.getAttribute('data-act');

    if (act === 'drive-poll') {
      var dp = Number(t.value);
      if (!dp) return;
      bkDrivePost({ pollSec: dp }, '확인 주기를 ' + (dp < 60 ? dp + '초' : (dp / 60) + '분') + '으로 바꿨어요');
      return;
    }

    var wdNumberFields = { 'watchdog-stale': 'staleMin', 'watchdog-cooldown': 'cooldownMin',
                           'watchdog-pickle-stale': 'pickleStaleMin', 'watchdog-alert-streak': 'alertStreak' };
    if (Object.prototype.hasOwnProperty.call(wdNumberFields, act)) {
      var wdN = Number(t.value);
      if (!wdN) return;
      var wdBody = {};
      wdBody[wdNumberFields[act]] = wdN;
      bkWatchdogPost(wdBody, '자동 감시 설정을 바꿨어요');
      return;
    }

    if (act === 'watchdog-max' || act === 'watchdog-quiet-start' || act === 'watchdog-quiet-end') {
      var wdSet = {};
      if (act === 'watchdog-max') {
        var cap = Number(t.value);
        if (isNaN(cap) || cap < 0) return;
        wdSet.maxPerHour = cap;
      } else if (act === 'watchdog-quiet-start') {
        wdSet.quietStart = String(t.value || '');
      } else {
        wdSet.quietEnd = String(t.value || '');
      }
      bkWatchdogPost(wdSet, '자동 감시 설정을 바꿨어요');
      return;
    }

    if (act === 'sched-interval') {
      var iv = Number(t.value);
      if (!iv) return;
      bkSchedPost({ sync_interval_min: iv }, '동기화 주기를 ' + iv + '분으로 바꿨어요');
      return;
    }

    if (act === 'muse-max') {
      loadMuseReview({ dailyMax: Number(t.value) });
      return;
    }
    if (act === 'muse-model' || act === 'agent-account' || act === 'cli-timeout' || act === 'heavy-setting') {
      var patch = {};
      if (act === 'agent-account') {
        patch.agentAccounts = Object.create(null);
        patch.agentAccounts[t.getAttribute('data-team')] = t.value;
      } else if (act === 'muse-model') {
        patch.museModel = t.value.trim();
      } else if (act === 'heavy-setting') {
        if (!t.reportValidity()) return;
        patch[t.getAttribute('data-key')] = Number(t.value);
      } else {
        patch.cliTimeoutSec = Number(t.value);
      }
      bkAgentSettingsPost(patch);
      return;
    }

    if (act === 'sched-time') {
      var n2 = Number(t.getAttribute('data-n'));
      var sc = scheduleOf(n2);
      if (!sc) return;
      var m = String(t.value || '').trim().match(/^(\d{1,2}):(\d{2})$/);
      if (!m || Number(m[1]) > 24 || Number(m[2]) > 59) {
        toast('시각을 24시간 형식(HH:MM)으로 적어 주세요', 'alert');
        t.value = sc.start;
        return;
      }
      var hh = String(Number(m[1]) % 24).padStart(2, '0');
      if (sc.start === hh + ':' + m[2]) { t.value = sc.start; return; }      /* 그대로면 저장 · 알림 없이 둡니다 */
      sc.start = hh + ':' + m[2];
      persist(); render();
      toast(n2 + '단계 시작을 ' + sc.start + '로 바꿨어요');
      return;
    }

    if (act === 'limit-threshold') {
      var v = Number(t.value);
      if (!v || v < 40 || v > 95) { toast('교대 기준은 40~95% 사이로 정해 주세요', 'alert'); return; }
      S.settings.limit.threshold = v;
      persist(); render();
      toast('교대 기준을 ' + v + '%로 바꿨어요');
    }
  });

  document.addEventListener('keydown', function (e) {
    var k = String(e.key || '').toLowerCase();
    if ((e.metaKey || e.ctrlKey) && k === 'k') {
      e.preventDefault();
      if (palette.hidden) paletteOpen(); else paletteClose();
      return;
    }
    if (!palette.hidden) {
      if (e.key === 'Escape') { e.preventDefault(); paletteClose(); return; }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        var total = (PAL.list || []).length;
        if (total) {
          PAL.idx = (PAL.idx + (e.key === 'ArrowDown' ? 1 : total - 1)) % total;
          paletteRender();
        }
        return;
      }
      if (e.key === 'Enter') { e.preventDefault(); paletteGo(PAL.idx); return; }
    }
    if (e.key === 'Escape' && BK.open) { bkCloseLog(); return; }
    if (e.key === 'Escape' && !sheet.hidden) { closeSheet(); return; }
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && e.target && e.target.id === 'ai-input') {
      e.preventDefault();
      submitAiOrder();
      return;
    }
    var tag = (e.target && e.target.tagName) || '';
    if (/INPUT|TEXTAREA|SELECT/.test(tag)) return;
    if (e.key >= '1' && e.key <= '6') {
      var tab = TABS[Number(e.key) - 1];
      if (tab) go(tab);
    }
  });

  /* 화면 폭이 바뀌면 인계 핀을 다시 겹침 없이 배치합니다 */
  var pinResizeTimer = 0;
  window.addEventListener('resize', function () {
    window.clearTimeout(pinResizeTimer);
    pinResizeTimer = window.setTimeout(function () {
      if (ui.tab === 'team') layoutShiftPins();
    }, 120);
  });

  /* ── 9. 백엔드 연결 · 실행 로그 ──────────────────────────────────── */
  /* server.py 가 붙어 있으면 진짜 API 로 저장·동기화하고,
     GitHub Pages 처럼 백엔드가 없는 곳에서는 조용히 localStorage 로 내려갑니다. */
  var BK = {
    state: 'checking',      /* checking | server | static */
    health: null,
    logs: [],               /* 서버가 준 로그 (최신 먼저) */
    local: [],              /* 서버가 없을 때 이 브라우저에만 남기는 기록 */
    runtime: null,
    busy: false,
    open: false,
    savedAt: '',
    loaded: false,          /* 서버 상태를 한 번이라도 읽었는지 — 읽기 전에는 서버에 덮어쓰지 않음 */
    pushTimer: 0,
    queue: { items: [], stats: {}, at: '', worker: null },
    runs: [],               /* GET /api/runs — 최근 AI 실행 기록 */
    runsAt: 0,
    watchToastAt: '',       /* 연결 PR 변화 토스트를 이미 띄운 동기화 시각(at) — 같은 동기화로 두 번 띄우지 않습니다 */
    sched: null,            /* GET /api/scheduler 결과 (설정 · 지금 단계 · 팀 사용률) */
    loopRules: null,        /* v5.6 GET/POST /api/runtime 의 loop_rules */
    accountUsage: null,     /* GET /api/account-usage · 요약과 상세에 같은 기록 사용 */
    accountUsageRequest: null,
    accountUsageAt: 0,
    doctor: null,           /* GET /api/doctor 결과 */
    doctorAt: 0,
    routines: null,
    routinesAt: 0,
    routinesVersion: 0,
    routinesBusy: false,
    routinesPending: false,
    pollTimer: 0,
    pollBusy: false,
    schedBusy: false,
    agentSettingsBusy: false,
    viewOnly: false,        /* 휴대폰 보기(보기 전용) — /api/health 의 viewOnly */
    phoneBusy: false,
    watchdogBusy: false,
    watchdogMore: false,    /* 자동 감시 세부 설정 펼침 — 기본은 접힘 */
    watchdogAt: 0,
    briefingBusy: false,
    briefingAt: 0,
    liveAt: '',             /* /api/queue 가 알려 준 LIVE 파일 도장 — 바뀌면 화면이 새 데이터를 다시 읽습니다 */
    livePending: false,
    liveBusy: false,
    liveFails: 0
  };
  var BK_TIMEOUT = 4500;

  function bkJson(path, opts) {
    if (!window.fetch) return Promise.reject(new Error('fetch 를 지원하지 않는 브라우저입니다'));
    /* 보기 전용(휴대폰 보기)에서는 바꾸는 요청을 보내지 않습니다 — 서버도 거절하지만 여기서 먼저 멈춥니다. */
    if (BK.viewOnly && opts && opts.method && opts.method !== 'GET') {
      return Promise.resolve({ ok: false, error: 'view_only', message: VIEW_MSG, __status: 0 });
    }
    var ctrl = (typeof window.AbortController === 'function') ? new window.AbortController() : null;
    var wait = (opts && opts.timeout) || BK_TIMEOUT;
    var timer = window.setTimeout(function () { if (ctrl) ctrl.abort(); }, wait);
    var o = opts || {};
    o.method = o.method || 'GET';
    o.cache = 'no-store';
    o.headers = { 'Content-Type': 'application/json' };
    if (ctrl) o.signal = ctrl.signal;
    return fetch(path, o).then(function (r) {
      window.clearTimeout(timer);
      return r.text().then(function (txt) {
        var doc = null;
        try { doc = txt ? JSON.parse(txt) : null; } catch (e) { doc = null; }
        if (doc && typeof doc.ok !== 'undefined') { doc.__status = r.status; return doc; }
        throw new Error('HTTP ' + r.status);
      });
    }, function (err) { window.clearTimeout(timer); throw err; });
  }

  function bkAgentSettingsPost(patch) {
    if (BK.state !== 'server' || BK.agentSettingsBusy) return;
    BK.agentSettingsBusy = true;
    document.querySelectorAll('[data-act="agent-account"], [data-act="cli-timeout"], [data-act="heavy-setting"]').forEach(function (select) {
      select.disabled = true;
    });
    bkJson('/api/agent-settings', { method: 'POST', body: JSON.stringify(patch) }).then(function (doc) {
      if (!doc.ok) throw new Error('save');
      BK.health = BK.health || {};
      var ai = BK.health.ai = BK.health.ai || {};
      ['heavyMax', 'heavyMinFreePct', 'heavyMaxCommitPct', 'heavyWaitMin'].forEach(function (key) {
        ai[key] = doc[key];
      });
      ai.cliTimeoutSec = doc.cliTimeoutSec;
      ai.museModel = doc.museModel;
      ai.agentAccounts = doc.agentAccounts;
      ai.accounts = doc.accounts;
      toast('AI 계정 설정을 저장했어요');
    }).catch(function () {
      toast('AI 계정 설정을 저장하지 못했어요', 'alert');
    }).then(function () {
      BK.agentSettingsBusy = false;
      render();
    });
  }

  function bkLog(kind, message, detail) {
    BK.local.unshift({ at: nowHM(), kind: kind, message: message, detail: detail || '', ok: kind !== 'error' });
    BK.local = BK.local.slice(0, 40);
    bkUpdateBadges();
    if (BK.open) bkRenderLog();
  }

  function bkLines() { return BK.state === 'server' ? BK.logs : BK.local; }

  function bkSetState(state, note) {
    BK.state = state;
    if ((ui.tab === 'manmul' || ui.tab === 'office') && state !== 'server') render();
    var badge = el('conn-badge');
    if (badge) {
      badge.setAttribute('data-state', state);
      badge.title = note || (state === 'server'
        ? '로컬 백엔드(server.py) 연결됨 · 서버 저장 · 실시간 실행 로그'
        : state === 'static'
          ? '정적 미리보기 — server.py 가 없어 브라우저(localStorage)에만 저장합니다'
          : '백엔드 연결을 확인하는 중입니다');
      var view = state === 'server' && BK.viewOnly;
      var label = view ? '보기 전용' : state === 'server' ? '서버 연결됨' : state === 'static' ? '정적 미리보기' : '연결 확인 중';
      var txt = el('conn-text');
      if (txt) txt.textContent = label;
      badge.setAttribute('aria-label', '백엔드 상태: ' + label);
      badge.setAttribute('data-view', view ? '1' : '0');
    }
    bkWatchdogBadge();
    document.body.setAttribute('data-backend', state);
    document.body.setAttribute('data-view', state === 'server' && BK.viewOnly ? '1' : '0');
    bkUpdateBadges();
    bkRenderSched();
    bkRenderQueue();
    bkRenderRuns();
    bkRenderDoctor();
    if (BK.open) bkRenderLog();
  }

  function bkProbe() {
    /* server.py 가 index.html 을 내보낼 때 넣어 주는 표시(meta).
       정적 호스팅에는 이 표시가 없어서, /api/health 를 부르지 않고 바로 정적 모드로 갑니다
       (없는 주소를 부르면 콘솔에 404 가 남기 때문). */
    var hint = document.querySelector('meta[name="jin-backend"]');
    if (!hint) {
      bkSetState('static', '정적 미리보기 — server.py 가 없어 브라우저에만 저장합니다');
      bkLog('static', '정적 모드로 시작했어요', 'python3 server.py --port 8765 로 열면 서버 저장 · 실시간 실행 로그가 켜집니다');
      return;
    }
    bkSetState('checking');
    bkJson('/api/health').then(function (doc) {
      if (!doc || !doc.ok || doc.mode !== 'local-backend') throw new Error('백엔드 아님');
      BK.health = doc;
      BK.viewOnly = doc.viewOnly === true;
      bkSetState('server', BK.viewOnly
        ? '휴대폰 보기 — 보기 전용입니다. 바꾸는 일은 PC의 Jin 화면에서 해 주세요'
        : '로컬 백엔드 연결됨 · 포트 ' + doc.port + ' · Python ' + doc.python);
      bkLog('server', '백엔드 연결됨 · 포트 ' + doc.port, '마지막 동기화 ' + ((doc.live && doc.live.generatedLabel) || '—'));
      if (BK.viewOnly) toast('보기 전용으로 열었어요 — 바꾸는 일은 PC의 Jin 화면에서 해 주세요');
      if (ui.tab === 'settings') {
        if (el('atlas-card')) el('atlas-card').outerHTML = atlasCard();
        loadAtlas(false);
      }
      loadMuseReview();
      bkLoadLogs();
      bkLoadRuntime();
      bkLoadQueue();
      bkLoadRuns();
      bkLoadAccountUsage();
      bkLoadRoutines();
      bkPollStart();
      bkLoadDoctor();
      render();
    }).catch(function () {
      BK.health = null;
      BK.viewOnly = false;
      bkSetState('static', '정적 미리보기 — server.py 가 없어 브라우저에만 저장합니다');
      bkLog('static', '정적 모드로 시작했어요', 'python3 server.py --port 8765 로 열면 서버 저장 · 실시간 실행 로그가 켜집니다');
    });
  }

  function bkLoadLogs() {
    if (BK.state !== 'server') return Promise.resolve();
    return bkJson('/api/logs?limit=40').then(function (doc) {
      if (doc && doc.ok && Array.isArray(doc.logs)) {
        BK.logs = doc.logs;
        bkUpdateBadges();
        if (BK.open) bkRenderLog();
      }
    }).catch(function () { /* 로그는 없어도 화면은 돕니다 */ });
  }

  function bkLoadRuntime() {
    if (BK.state !== 'server') { BK.loaded = true; return Promise.resolve(); }
    return bkJson('/api/runtime').then(function (doc) {
      BK.loaded = true;
      if (!doc || !doc.ok || !doc.runtime) return;
      BK.runtime = doc.runtime;
      BK.savedAt = doc.runtime.savedAt || '';
      var changed = bkApplyRuntime(doc.runtime);
      bkUpdateBadges();
      if (changed) { persist(); render(); } else if (BK.open) bkRenderLog();
    }).catch(function () { BK.loaded = true; });
  }

  /* 서버에 두는 것 = 대표님이 만든 지시 · 설정 · 체크. 전부 작게 줄여 보냅니다. */
  function bkRuntimePayload() {
    var orders = S.queue.filter(function (q) { return q.origin === 'rep'; }).slice(0, 60).map(function (q) {
      return { id: q.id, text: q.title, team: q.team, who: q.who, status: q.status, at: q.at,
               run_kind: q.run_kind || '', repo: q.repo || '',
               loop: q.loop || { enabled: !!ui.loop.enabled, maxRounds: ui.loop.rounds } };
    });
    var st = S.settings || {};
    return {
      orders: orders,
      settings: {
        autonomy: st.autonomy || [],
        limit: st.limit || {},
        schedule: st.schedule || [],
        pausedTeams: pausedTeams()
      },
      ui: { tab: ui.tab, date: ui.date }
    };
  }

  function bkPushRuntime() {
    /* 서버 상태를 읽기 전(BK.loaded=false)에는 보내지 않습니다 —
       막 새로고침한 화면이 빈 지시 목록으로 서버 기록을 덮어쓰지 않도록. */
    if (BK.state !== 'server' || !BK.loaded || BK.viewOnly) return;    /* 휴대폰 보기는 서버에 쓰지 않습니다 */
    window.clearTimeout(BK.pushTimer);
    BK.pushTimer = window.setTimeout(bkPushNow, 450);
  }

  function bkPushNow() {
    if (BK.state !== 'server' || BK.viewOnly) return;
    window.clearTimeout(BK.pushTimer);
    bkJson('/api/runtime', { method: 'POST', body: JSON.stringify(bkRuntimePayload()) }).then(function (doc) {
      if (doc && doc.ok) {
        BK.savedAt = doc.savedAt || BK.savedAt;
        BK.runtime = doc.runtime || BK.runtime;
        bkUpdateBadges();
        bkLoadQueue();      /* 바꾼 시간표 · 일시정지가 서버의 '지금 단계' 에 바로 보이도록 */
      }
    }).catch(function () { /* 조용히 — 다음 상태 변화에서 다시 시도합니다 */ });
  }

  /* 새로고침·다른 브라우저에서도 서버에 남은 상태를 되살립니다. */
  function bkApplyRuntime(rt) {
    if (!rt) return false;
    var changed = false;
    var i, k;

    var s = rt.settings || {};
    if (Array.isArray(s.autonomy)) {
      s.autonomy.forEach(function (row) {
        var t = (S.settings.autonomy || []).filter(function (x) { return x.id === row.id; })[0];
        if (t && row.mode && t.mode !== row.mode) { t.mode = row.mode; changed = true; }
      });
    }
    if (s.limit && typeof s.limit.threshold === 'number' && S.settings.limit && S.settings.limit.threshold !== s.limit.threshold) {
      S.settings.limit.threshold = s.limit.threshold;
      changed = true;
    }
    /* 교대 스위치도 서버에 남은 값을 따릅니다 — 전에는 기준(%)만 되살아나고 스위치는 브라우저마다 따로였습니다 */
    if (s.limit && typeof s.limit.autoSwitch === 'boolean' && S.settings.limit && S.settings.limit.autoSwitch !== s.limit.autoSwitch) {
      S.settings.limit.autoSwitch = s.limit.autoSwitch;
      changed = true;
    }
    if (Array.isArray(s.schedule)) {
      s.schedule.forEach(function (row) {
        var t = ((S.settings.schedule) || []).filter(function (x) { return x.n === row.n; })[0];
        if (t && row.start && t.start !== row.start) { t.start = row.start; changed = true; }
        if (t && typeof row.on === 'boolean' && t.on !== row.on) { t.on = row.on; changed = true; }
      });
    }
    if (Array.isArray(s.pausedTeams)) {
      var known = (S.teams || []).map(function (x) { return x.id; });
      var pt = s.pausedTeams.filter(function (x) { return known.indexOf(x) >= 0; });
      if (pt.join(',') !== pausedTeams().join(',')) { S.settings.pausedTeams = pt; changed = true; }
    }

    (rt.orders || []).forEach(function (o) {
      if (!o || !o.id) return;
      var dup = S.queue.some(function (q) { return q.id === o.id; });
      if (dup) return;
      S.queue.unshift({
        id: o.id,
        title: o.text || '',
        team: o.team || 'lead',
        who: o.who || '',
        kind: '지시',
        status: o.status === 'queued' ? '진행 중' : (o.status || '진행 중'),
        waited: '서버',
        at: o.at || nowHM(),
        added: true,
        origin: 'rep',
        run_kind: o.run_kind || '',
        repo: o.repo || ''
      });
      changed = true;
    });

    /* 결정은 상태가 아직 그대로일 때만 되살립니다 (이미 처리한 건은 건드리지 않음) */
    (rt.decisions || []).slice(0, 40).reverse().forEach(function (d) {
      if (!d || !d.targetId) return;
      var a = approvalById(d.targetId);
      var o = a && a.outputId ? outputById(a.outputId) : outputById(d.targetId);
      if (d.action === 'approve' && a && a.status === 'pending') { approveCore(d.targetId); changed = true; }
      else if (d.action === 'hold') {
        if (a && a.status === 'pending') { a.status = 'deferred'; changed = true; }
        if (o && o.status === 'pending') { o.status = 'held'; changed = true; }
      } else if (d.action === 'restore') {
        if (a && a.status === 'deferred') { a.status = 'pending'; changed = true; }
        if (o && o.status === 'held') { o.status = 'pending'; changed = true; }
      }
    });

    if (rt.ui && rt.ui.date && S.loops[rt.ui.date] && !S.loops[ui.date]) ui.date = rt.ui.date;

    /* v5.6 — T3 중단 조건은 서버 값을 먼저 따릅니다 */
    if (rt.loop_rules && typeof rt.loop_rules === 'object') {
      var lr = {};
      LOOP_RULE_KEYS.forEach(function (k) {
        lr[k] = rt.loop_rules[k] === undefined ? LOOP_RULES_DEFAULT[k] : !!rt.loop_rules[k];
      });
      var mr = Number(rt.loop_rules.maxRounds) || 3;
      lr.maxRounds = Math.max(1, Math.min(5, mr));
      var prev = JSON.stringify(BK.loopRules || {});
      BK.loopRules = lr;
      if (prev !== JSON.stringify(lr)) changed = true;
      if (ui.loop.rounds !== lr.maxRounds) { ui.loop.rounds = lr.maxRounds; changed = true; }
      S.settings.loopRules = lr;
    }
    /* 서버에 저장된 모드를 이 브라우저에 저장된 값이 없을 때만 씁니다 */
    if (rt.ui && (rt.ui.theme === 'dark' || rt.ui.theme === 'light')) {
      var hasLocal = false;
      try { hasLocal = !!window.localStorage.getItem(THEME_KEY); } catch (e) { hasLocal = true; }
      if (!hasLocal && rt.ui.theme !== ui.theme) {
        applyTheme(rt.ui.theme, { keep: true });
        changed = true;
      }
    }
    return changed;
  }

  function bkQueueCommand(id, text, team, runKind, repo, loopCfg) {
    var kindId = runKind || 'auto';
    var repoId = repo || 'Jin';
    var loop = loopCfg || { enabled: !!ui.loop.enabled, maxRounds: ui.loop.rounds };
    if (BK.state !== 'server') {
      bkLog('command', '지시 · ' + text, (team.name || '') + ' · ' + (KIND_LABEL[kindId] || kindId) +
        (loop.enabled ? ' · T3 루프 ' + loop.maxRounds + '라운드' : '') + ' · 브라우저 임시 저장');
      return '브라우저 임시 저장';
    }
    bkJson('/api/actions/command', {
      method: 'POST',
      body: JSON.stringify({ id: id, text: text, team: team.id, who: team.who, source: 'team-order',
                             kind: kindId, repo: repoId, loop: loop })
    }).then(function (doc) {
      if (doc && doc.ok) {
        BK.savedAt = (doc.item && doc.item.at) || BK.savedAt;
        bkUpdateBadges();
        bkLoadLogs();
        window.setTimeout(bkLoadRuns, 900);
      }
    }).catch(function () { bkLog('error', '지시를 서버에 저장하지 못했어요', text); });
    return '서버 저장됨';
  }

  function bkDecide(targetId, action, title, kind) {
    if (!targetId) return '';
    if (BK.state !== 'server') {
      bkLog('decision', '결정 · ' + (action === 'approve' ? '승인' : action === 'hold' ? '보류' : action === 'retry' ? '재시도' : '다시 올림') + ' · ' + (title || targetId), '브라우저 임시 저장');
      return '브라우저 임시 저장';
    }
    bkJson('/api/actions/decision', {
      method: 'POST',
      body: JSON.stringify({ targetId: targetId, action: action, title: title || '', kind: kind || '', source: 'approval' })
    }).then(function (doc) {
      if (doc && doc.ok) { BK.savedAt = (doc.entry && doc.entry.at) || BK.savedAt; bkUpdateBadges(); bkLoadLogs(); }
    }).catch(function () { bkLog('error', '결정을 서버에 기록하지 못했어요', title || targetId); });
    return '서버 기록됨';
  }

  /* ── 24시 엔진 : 작업 큐 · 자동 루프 · PC 진단 ─────────────────── */
  var Q_STATUS = {
    wait_timeout: { label: '대기 시간 초과', tone: 'idle' },
    queued: { label: '대기 중', tone: 'idle' },
    running: { label: '실행 중', tone: 'live' },
    done: { label: '완료', tone: 'done' },
    failed: { label: '실패', tone: 'error' },
    canceled: { label: '취소', tone: 'idle' }
  };

  function bkQueueItems() { return (BK.queue && BK.queue.items) || []; }
  function bkQueueStats() { return (BK.queue && BK.queue.stats) || {}; }
  function bkQueueById(id) {
    var hit = bkQueueItems().filter(function (i) { return i && i.id === id; })[0];
    return hit || null;
  }
  /* 대표님이 보낸 지시(S.queue)의 상태를 서버 큐의 실제 상태로 맞춥니다 */
  function bkStatusOf(id) {
    var it = bkQueueById(id);
    if (!it) return '';
    return ({ wait_timeout: '대기 시간 초과', queued: '대기', running: '진행 중', done: '완료', failed: '오류', canceled: '취소' })[it.status] || '';
  }

  function bkQueueRow(it) {
    var s = Q_STATUS[it.status] || { label: it.status || '—', tone: 'idle' };
    var sub = [];
    if (it.heavyWait) sub.push(it.heavyWait);
    if (it.executor_who) sub.push(it.executor_who);
    if (it.handoff && it.handoff.from && it.handoff.from !== it.handoff.to) {
      sub.push((it.handoff.paused ? '일시정지 교대 ' : '한도 교대 ') + it.handoff.fromWho + '→' + it.handoff.toWho);
    }
    if (it.handoff && it.handoff.switchOff) sub.push('한도 넘김 · 교대 꺼짐');
    if (it.run_kind && it.run_kind !== 'auto') sub.push(KIND_LABEL[it.run_kind] || it.run_kind);
    if (it.repo && it.run_kind === 'coding') sub.push(it.repo);
    if (it.loop && it.loop.enabled) {
      var lbs = LOOP_STATUS_LABEL[it.loop.status] || (it.status === 'running' ? '진행 중' : '');
      sub.push('T3 ' + (it.loop.roundsRun || 0) + '/' + (it.loop.maxRounds || 3) + (lbs ? ' · ' + lbs : ''));
    }
    if (it.paused) sub.push('일시정지');
    if (it.mode) sub.push(it.mode);
    if (it.duration_ms) sub.push((it.duration_ms / 1000).toFixed(1) + 's');
    if (it.retried) sub.push('재실행 ' + it.retried + '회');
    var acts = '';
    if (it.run_id) {
      acts += '<button class="btn btn-sm btn-ghost sq-act" data-act="run-open" data-run="' + esc(it.run_id) + '" data-id="' + esc(it.id) + '" title="AI 실행 상세 · 터미널 출력 · diff">' + icon('eye') + '상세·결과</button>';
    }
    if (it.status === 'queued') {
      acts += '<button class="btn btn-sm btn-ghost sq-act" data-act="q-cancel" data-id="' + esc(it.id) + '" title="대기 중인 작업을 취소">' + icon('x') + '취소</button>';
    } else if (it.status === 'running') {
      if (it.loop && it.loop.enabled) {
        acts += '<button class="btn btn-sm btn-ghost sq-act" data-act="' +
          (it.paused ? 'q-resume' : 'q-pause') + '" data-id="' + esc(it.id) + '" title="' +
          (it.paused ? '멈춘 라운드 루프를 다시 폅니다' : '지금 단계까지만 마치고 다음 단계 앞에서 멈춥니다') + '">' +
          icon(it.paused ? 'play' : 'pause') + (it.paused ? '재개' : '일시정지') + '</button>';
      }
      acts += '<button class="btn btn-sm btn-ghost sq-act" data-act="q-cancel" data-id="' + esc(it.id) + '" title="지금 단계까지만 마치고 멈춤">' + icon('x') + '취소 요청</button>';
    } else {
      acts += '<button class="btn btn-sm btn-ghost sq-act" data-act="q-retry" data-id="' + esc(it.id) + '" title="이 작업을 다시 실행">' + icon('refresh') + '재실행</button>';
    }
    var when = bkClock(it.finished_at || it.started_at || it.at);
    return '<div class="sq-row is-' + esc(it.status || '') + '">' +
      '<span class="task-state ' + s.tone + '">' + esc(s.label) + '</span>' +
      '<div class="sq-body">' +
        '<p class="sq-title">' + esc(it.text || '(지시 없음)') + '</p>' +
        '<p class="sq-sub">' + esc(sub.join(' · ')) + '</p>' +
        (it.result_summary ? '<p class="sq-res">' + esc(it.result_summary) + '</p>' : '') +
      '</div>' +
      '<span class="sq-at">' + esc(when) + '</span>' +
      acts +
    '</div>';
  }

  function bkQueueInner(opts) {
    opts = opts || {};
    var limit = opts.limit || 8;
    var st = bkQueueStats();
    var items = bkQueueItems().slice(0, limit);
    var head = '<div class="card-head"><h2>' + icon('bolt') + '24시 큐 워커' +
      ((st.active || 0) ? '<em class="sq-live"><i></i>' + st.active + ' 진행</em>' : '') + '</h2>' +
      '<span class="sub">' + (BK.state === 'server'
        ? ('대기 ' + (st.queued || 0) + ' · 실행 ' + (st.running || 0) + ' · 완료 ' + (st.done || 0) + ((st.failed || 0) ? ' · 실패 ' + st.failed : ''))
        : '서버를 켜면 이곳이 실시간 큐가 됩니다') + '</span></div>';

    if (BK.state !== 'server') {
      return head + '<p class="sq-static">' + icon('cloud') +
        '<span>server.py 를 켜면 방금 보낸 지시가 <b>대기 → 실행 → 완료</b>로 바뀌는 모습과 취소 · 재실행 버튼이 여기에 나옵니다.</span></p>';
    }
    if (!items.length) {
      return head + '<div class="sq-empty">' + icon('list') + '<b>큐가 비어 있어요</b>' +
        '<small>팀에 지시하거나 위의 빠른 지시를 누르면 워커가 순서대로 집어 갑니다.</small></div>';
    }
    var more = '';
    if (opts.more && bkQueueItems().length > limit) {
      more = '<button class="sq-more" data-act="go" data-tab="team">전체 ' + bkQueueItems().length + '건 보기' + icon('arrow') + '</button>';
    }
    return head + '<div class="sq-list">' + items.map(bkQueueRow).join('') + '</div>' + more;
  }

  function bkQueueCard(limit, more, id) {
    return '<section class="card sq-card" id="' + esc(id || 'server-queue') + '">' +
      bkQueueInner({ limit: limit || 8, more: !!more }) + '</section>';
  }

  function bkLogQueueInner() {
    if (BK.state !== 'server') return '';
    var items = bkQueueItems().slice(0, 4);
    if (!items.length) return '';
    var st = bkQueueStats();
    return '<p class="lq-title">' + icon('bolt') + '<b>작업 큐</b><span>' +
      (st.active || 0) + ' 진행 · ' + (st.total || 0) + '건</span></p>' +
      '<div class="lq-list">' + items.map(bkQueueRow).join('') + '</div>';
  }

  function bkRenderQueue() {
    var team = el('server-queue');
    if (team) team.innerHTML = bkQueueInner({ limit: 8 });
    var out = el('out-queue');
    if (out) out.innerHTML = bkQueueInner({ limit: 3, more: true });
    var lg = el('log-queue');
    if (lg) lg.innerHTML = bkLogQueueInner();
  }

  function bkLoadQueue() {
    if (BK.state !== 'server' || BK.pollBusy) return Promise.resolve();
    BK.pollBusy = true;
    return bkJson('/api/queue', { timeout: 5000 }).then(function (doc) {
      BK.pollBusy = false;
      if (!doc || !doc.ok) return;
      BK.queue = { items: doc.items || [], stats: doc.stats || {}, at: doc.at || '', worker: doc.worker || null };
      if (doc.scheduler) BK.sched = doc.scheduler;
      bkRenderQueue();
      bkRenderSched();
      bkLiveCatchUp(doc.liveAt);
      if (Date.now() - (BK.runsAt || 0) > 5000) bkLoadRuns();
    }).catch(function () { BK.pollBusy = false; });
  }

  function bkRenderRoutines() {
    if (!BK.routinesPending || !sheet.hidden || bkTyping()) return;
    BK.routinesPending = false;
    if (ui.tab === 'loop' || ui.tab === 'settings' || ui.tab === 'manmul') render();
  }

  function bkLoadRoutines(afterAction) {
    if (BK.state !== 'server' || (BK.routinesBusy && !afterAction)) return Promise.resolve();
    var version = ++BK.routinesVersion;
    BK.routinesAt = Date.now();
    return bkJson('/api/routines').then(function (doc) {
      if (!doc.ok || version !== BK.routinesVersion) return;
      var old = BK.routines;
      var changed = !old || old.readOnly !== doc.readOnly || JSON.stringify([old.items, old.days, old.recent]) !==
        JSON.stringify([doc.items, doc.days, doc.recent]);
      if (!changed && ui.tab === 'loop') changed = old.now.slice(0, 16) !== doc.now.slice(0, 16);
      BK.routines = doc;
      if (changed) BK.routinesPending = true;
      if (!BK.routinesBusy) bkRenderRoutines();
    }).catch(function () { /* 다음 폴링에서 다시 읽습니다. */ });
  }

  function bkRoutineAction(id, action, enabled, retry) {
    if (viewOnly() || BK.state !== 'server' || BK.routinesBusy) return;
    BK.routinesBusy = true;
    ++BK.routinesVersion;  /* 변경 전 시작한 조회 결과는 적용하지 않습니다. */
    document.querySelectorAll('.routine-controls button').forEach(function (button) {
      button.disabled = true;
      button.setAttribute('aria-disabled', 'true');
    });
    var toggle = action === 'toggle';
    var failure = toggle ? '반복 예약을 바꾸지 못했어요' : '반복 예약을 실행하지 못했어요';
    bkJson('/api/routines/' + encodeURIComponent(id) + '/' + action, {
      method: 'POST', body: JSON.stringify(toggle ? { enabled: enabled } : retry ? { retry: retry } : {})
    }).then(function (doc) {
      if (!doc.ok) {
        toast(doc.message || failure, 'alert');
        if (retry) return bkLoadRoutines(true);
        return;
      }
      toast(toggle ? (enabled ? '반복 예약을 켰어요' : '반복 예약을 껐어요') :
        '지금 실행했어요' + (doc.record && doc.record.statusLabel ? ' · ' + doc.record.statusLabel : ''));
      return bkLoadRoutines(true);
    }).catch(function () {
      toast(failure, 'alert');
    }).then(function () {
      BK.routinesBusy = false;
      if (!viewOnly() && BK.state === 'server' && !routineData().readOnly) {
        document.querySelectorAll('.routine-controls button').forEach(function (button) {
          button.disabled = false;
          button.removeAttribute('aria-disabled');
        });
      }
      bkRenderRoutines();
      if (retry && ui.tab === 'manmul') render();
    });
  }

  function bkPollStart() {
    if (BK.pollTimer) return;
    BK.pollTimer = window.setInterval(function () {
      if (BK.state !== 'server' || document.hidden) return;
      if (ui.tab === 'manmul') refreshManmul(false);
      if (ui.tab === 'office') refreshOffice(false);
      bkLoadQueue();
      bkRenderRoutines();
      if (ui.tab === 'settings' && Date.now() - BK.museAt >= 30000) loadMuseReview();
      if (Date.now() - BK.routinesAt >= 30000) bkLoadRoutines();
      if (Date.now() - BK.accountUsageAt >= 30000) bkLoadAccountUsage();
      if (Date.now() - BK.watchdogAt >= 30000) bkLoadWatchdog();
      if (Date.now() - BK.briefingAt >= 60000) bkLoadBriefing();
    }, 2500);
  }

  /* ── 자동 루프 바 ── */
  function bkSchedDoc() { return (BK.sched && BK.sched.scheduler) || null; }
  function bkSchedStage() { return (BK.sched && BK.sched.stage) || {}; }

  function accountUsageLabel(account) {
    if (account.provider === 'muse') return account.status;
    if (account.limitReached) return '한도 도달' + (account.usedPct != null ? ' ' + account.usedPct + '%' : '');
    if (account.usedPct != null) return (account.provider === 'claudeAgent' ? '사용 ' : '') + account.usedPct + '%';
    if (account.windows.length) return '새 기록 대기';
    return account.provider === 'claudeAgent' ? '구독 한도 확인 불가' : '최근 기록 없음';
  }

  function accountUsageAtLimit(account) {
    return account.usedPct === 100 || !!account.limitReached;
  }

  /* 값이 어디서 왔는지 · 언제 본 값인지 — 실시간(코덱스 app-server) · 기록(rollout · T3) */
  function accountUsageSource(account) {
    var at = account.checkedAt ? accountUsageTime(account.checkedAt) : '';
    if (account.source === 'live') return '실시간 ' + at;
    if (account.source === 'log' || account.source === 't3') {
      return '기록 ' + at + (account.stale ? ' · 오래됨' : '');
    }
    return account.liveBusy ? '확인 중' : '';
  }

  function bkAccountUsageSummary() {
    var doc = BK.accountUsage;
    if (!doc) {
      return '<div class="sb-usage-top"><span>AI 계정 사용률</span></div>' +
        '<div class="sb-teams"><span class="sb-team">' +
        (BK.viewOnly ? 'PC의 Jin 화면에서만 보여요'
          : BK.accountUsageRequest || !BK.accountUsageAt ? '계정 기록 확인 중' : '계정 기록 확인 불가') +
        '</span>' + (BK.viewOnly ? '' : '<span class="sb-team"><em>클로드</em><b>구독 한도 확인 불가</b></span>') + '</div>';
    }
    var top = doc.accounts.reduce(function (highest, account) {
      return account.usedPct != null && (!highest || account.usedPct > highest.usedPct) ? account : highest;
    }, null);
    var summary = top ? '최고 ' + top.label + ' ' + accountUsageLabel(top) : '최근 한도 기록 없음';
    var chips = doc.accounts.map(function (account) {
      var isClaude = account.provider === 'claudeAgent';
      var resets = account.windows.map(function (window) {
        var usage = isClaude && !window.expired
          ? ' <b>사용 ' + esc(window.usedPct + '%') + '</b> · 잔여 ' + esc(accountUsageRemaining(window)) : '';
        return '<div class="sb-reset"><span>' + esc(accountUsageWindowLabel(window).replace(/ 한도$/, '')) +
          usage + '</span><span>' + (window.resetsAt ? esc(accountUsageTime(window.resetsAt)) : '시각 미제공') +
          (window.resetsAt && window.expired ? ' 경과' : '') + '</span></div>';
      }).join('');
      var label = account.label + (isClaude ? ' · Duet 공유' : '');
      if (account.provider === 'muse') resets = '<div class="sb-reset">유료 · 작업방 · 코드 검토</div>';
      var source = accountUsageSource(account);
      return '<div class="sb-team' + (accountUsageAtLimit(account) ? ' hot' : '') + '">' +
        '<div class="sb-account"><em>' + esc(label) + '</em><b>' + esc(accountUsageLabel(account)) + '</b></div>' +
        (resets || '<div class="sb-reset">초기화 기록 없음</div>') +
        (source ? '<div class="sb-reset sb-src' + (account.stale ? ' stale' : '') + '"><span>' + esc(source) +
          '</span></div>' : '') + '</div>';
    }).join('');
    return '<div class="sb-usage-top"><span>AI 계정 사용률 · 초기화 시각</span><b>' + esc(summary) + '</b></div>' +
      (top ? '<div class="meter sb-meter"><i class="' + (accountUsageAtLimit(top) ? 'hot' : '') +
        '" style="width:' + Math.max(0, Math.min(100, top.usedPct)) + '%"></i>' +
        '</div>' : '') +
      '<div class="sb-teams">' + chips + '</div>';
  }

  function bkDoctorBadge() {
    if (BK.state !== 'server') return '';
    if (!BK.doctor) return '';
    var s = BK.doctor.summary || {};
    if (s.fail) return ' · 실패 ' + s.fail;
    if (s.warn) return ' · 확인 ' + s.warn;
    return ' · 정상';
  }

  function bkRenderSched() {
    var host = el('sched-bar');
    if (!host) return;
    host.setAttribute('data-state', BK.state);

    if (BK.state !== 'server') {
      host.innerHTML = '<div class="sb-lead">' + icon('loop') +
        '<div class="sb-text"><b>24시 자동 루프</b><small>' +
          (BK.state === 'checking' ? '백엔드 연결을 확인하는 중입니다' : 'server.py 를 켜면 30분마다 동기화 · 단계 점검 · PC 진단이 켜집니다') +
        '</small></div></div>' +
        '<div class="sb-acts"><button class="btn btn-sm btn-ghost" data-act="doctor-run">' + icon('shield') + 'PC 진단</button></div>';
      bkRenderSchedCard();
      return;
    }

    var s = bkSchedDoc() || {};
    var stage = bkSchedStage();
    var nextTxt = s.nextAt ? String(s.nextAt).slice(11, 16) : '—';
    var stageTxt = stage && stage.n ? (stage.n + '단계 ' + (stage.title || '')) : (stage && stage.allOff ? '켜진 단계 없음' : '단계 확인 중');
    var iv = s.sync_interval_min || 30;

    host.innerHTML =
      '<div class="sb-lead">' +
        '<button class="switch" role="switch" aria-checked="' + (s.enabled ? 'true' : 'false') + '" aria-label="24시 자동 루프" data-act="sched-toggle"></button>' +
        '<div class="sb-text"><b>24시 자동 루프 <em class="sb-state ' + (s.enabled ? 'on' : 'off') + '">' + (s.enabled ? 'ON' : 'OFF') + '</em></b>' +
          '<small>' + (s.enabled
            ? ('다음 ' + nextTxt + ' · ' + iv + '분마다 동기화')
            : ('자동 사이클 멈춤 · 지금 1회는 됩니다')) +
            ' · ' + esc(stageTxt) + (stage && stage.nextAt ? ' (다음 ' + esc(stage.nextAt) + ')' : '') +
          '</small></div>' +
      '</div>' +
      '<div class="sb-acts">' +
        '<label class="sb-int"><span class="sr-only">동기화 주기</span>' +
          '<select class="sb-select" data-act="sched-interval" aria-label="동기화 주기">' +
            [15, 30, 60, 120].map(function (m) { return '<option value="' + m + '"' + (iv === m ? ' selected' : '') + '>' + m + '분</option>'; }).join('') +
          '</select></label>' +
        '<button class="btn btn-sm btn-ghost" data-act="sched-run">' + icon('play') + '지금 1회</button>' +
        '<button class="btn btn-sm btn-ghost" data-act="account-usage-open">' + icon('bolt') + '계정 사용량</button>' +
        '<button class="btn btn-sm btn-ghost" data-act="doctor-run">' + icon('shield') + 'PC 진단<em class="sb-doc">' + bkDoctorBadge() + '</em></button>' +
      '</div>' +
      '<div class="sb-usage">' + bkAccountUsageSummary() + '</div>';
    bkRenderSchedCard();
  }

  function bkRenderSchedCard() {
    var host = el('sched-card-body');
    if (!host) return;
    if (BK.state !== 'server') {
      host.innerHTML = '<p class="sq-static">' + icon('cloud') + '<span>server.py 를 켜면 이 카드에서 켜고 끄고, 주기와 다음 실행 · 계정 사용률을 함께 봅니다.</span></p>';
      return;
    }
    var s = bkSchedDoc() || {};
    var stage = bkSchedStage() || {};
    host.innerHTML =
      '<div class="rule-row">' +
        '<span class="rule-ico">' + icon('loop') + '</span>' +
        '<span class="set-body"><strong>24시 자동 루프</strong><small>' +
          (s.enabled ? ('켜짐 · 다음 ' + esc(String(s.nextAt || '').slice(11, 16) || '—') + ' · ' + (s.sync_interval_min || 30) + '분 주기') : '꺼짐 · 지금 1회는 수동으로 돌릴 수 있습니다') +
        '</small></span>' +
        '<button class="switch" role="switch" aria-checked="' + (s.enabled ? 'true' : 'false') + '" aria-label="24시 자동 루프" data-act="sched-toggle"></button>' +
      '</div>' +
      '<div class="sc-grid">' +
        '<label class="sc-field"><span>동기화 주기</span><select class="sb-select" data-act="sched-interval" aria-label="동기화 주기">' +
          [15, 30, 60, 120].map(function (m) { return '<option value="' + m + '"' + ((s.sync_interval_min || 30) === m ? ' selected' : '') + '>' + m + '분</option>'; }).join('') +
        '</select></label>' +
        '<div class="sc-field"><span>지금 단계</span><b>' + esc(stage.n ? stage.n + '단계 ' + (stage.title || '') : (stage.allOff ? '켜진 단계 없음' : '—')) + '</b></div>' +
        '<div class="sc-field"><span>다음 실행</span><b>' + esc(String(s.nextAt || '').slice(11, 16) || '—') + '</b></div>' +
        '<div class="sc-field"><span>사이클</span><b>' + (s.cycles || 0) + '회' + (s.lastCycleAt ? ' · 최근 ' + esc(String(s.lastCycleAt).slice(11, 16)) : '') + '</b></div>' +
      '</div>' +
      '<div class="sc-teams">' + bkAccountUsageSummary() + '</div>' +
      '<div class="rule-row">' +
        '<span class="rule-ico">' + icon('clock') + '</span>' +
        '<span class="set-body"><strong>사이클마다 단계 점검</strong><small>지금 몇 단계인지 · 다음 단계 시각을 실행 로그에 남깁니다</small></span>' +
        '<button class="switch" role="switch" aria-checked="' + (s.auto_stage_check ? 'true' : 'false') + '" aria-label="사이클마다 단계 점검" data-act="sched-stage"></button>' +
      '</div>' +
      '<div class="sc-acts">' +
        '<button class="btn btn-sm" data-act="sched-run">' + icon('play') + '지금 1회 사이클</button>' +
        '<span class="sc-hint">' + icon('shield') + '읽기 · 점검만 합니다. 머지 · 커밋 · PR은 승인 뒤에만.</span>' +
      '</div>';
  }

  function accountUsageTime(value) {
    return value ? String(value).slice(5, 16).replace('T', ' ') : '—';
  }

  function accountUsageWindowLabel(window) {
    if (window.label) return window.label;
    var minutes = window.minutes;
    var label = window.kind === 'secondary' ? '추가 한도' : '기본 한도';
    if (minutes > 0) {
      if (minutes % 1440 === 0) label = (minutes / 1440) + '일 한도';
      else if (minutes % 60 === 0) label = (minutes / 60) + '시간 한도';
      else label = minutes + '분 한도';
    }
    return label;
  }

  function accountUsageRemaining(window) {
    return (Math.round((100 - window.usedPct) * 100) / 100) + '%';
  }

  function accountUsageWindow(window, sharedWithDuet) {
    var pct = window.usedPct + '%';
    var remaining = '';
    if (window.expired) {
      pct = window.resetsAt ? '초기화 후 새 기록 없음' : '새 기록 대기';
    } else if (sharedWithDuet) {
      pct = '사용 ' + pct;
      remaining = '잔여 ' + accountUsageRemaining(window) + ' · ';
    }
    return '<li><span>' + esc(accountUsageWindowLabel(window)) + '</span><b>' + esc(pct) + '</b><small>' +
      esc(remaining) + (window.resetsAt ? '초기화 ' + esc(accountUsageTime(window.resetsAt)) : '초기화 시각 미제공') +
      ' · 기록 ' + esc(accountUsageTime(window.observedAt)) + '</small></li>';
  }

  function openAccountUsage() {
    var footer = '<button class="btn" data-act="account-usage-refresh">새로 확인</button>' +
      '<button class="btn btn-primary" data-act="sheet-close">닫기</button>';
    openSheet('AI 계정 사용량', '<div id="account-usage-results" aria-live="polite"></div>', footer, { wide: true });
    bkRenderAccountUsage();
    if (!BK.accountUsage || Date.now() - BK.accountUsageAt >= 30000) bkLoadAccountUsage();
  }

  function bkLoadAccountUsage(refresh) {
    if (BK.state !== 'server' || BK.accountUsageRequest) return;
    if (BK.viewOnly) { BK.accountUsageAt = Date.now(); return; }       /* 계정 사용량은 PC 화면에서만 */
    /* refresh: 코덱스 계정마다 실시간 한도를 바로 다시 묻습니다(계정당 10~40초) */
    BK.accountUsageRequest = bkJson('/api/account-usage' + (refresh ? '?refresh=1' : ''),
      { timeout: refresh ? 60000 : 15000 }).then(function (doc) {
      BK.accountUsage = doc.ok && Array.isArray(doc.accounts) ? doc : null;
    }).catch(function () {
      BK.accountUsage = null;
    }).finally(function () {
      BK.accountUsageRequest = null;
      BK.accountUsageAt = Date.now();
      bkRenderSched();
      bkRenderAccountUsage();
    });
    bkRenderAccountUsage();
  }

  function bkRenderAccountUsage() {
    var host = el('account-usage-results');
    if (!host) return;
    var doc = BK.accountUsage;
    if (!doc) {
      host.innerHTML = '<p class="run-loading">' + (BK.accountUsageRequest || !BK.accountUsageAt
        ? '계정 기록을 읽는 중입니다…'
        : '계정 사용량을 읽지 못했습니다. 새로 확인을 눌러 주세요.') + '</p>';
      return;
    }
    var cards = doc.accounts.map(function (account) {
      var isClaude = account.provider === 'claudeAgent';
      var value = account.usedPct;
      var aboveLimit = accountUsageAtLimit(account);
      var usage = account.lastUsage;
      var detail = '';
      if (isClaude) {
        detail = '<p class="meter-note">확인 가능한 로컬 토큰 기록이 없습니다.</p>';
        if (usage) {
          var tokenLabels = { input_tokens: '입력', output_tokens: '출력',
            cache_read_input_tokens: '캐시 읽기', cache_creation_input_tokens: '캐시 생성' };
          detail = '<p class="meter-note">최근 응답 토큰 · ' + esc(accountUsageTime(usage.observedAt)) + '</p><ul>' +
            Object.keys(tokenLabels).map(function (key) {
              return '<li><span>' + tokenLabels[key] + '</span><b>' +
                esc(Number(usage[key]).toLocaleString('ko-KR')) + '</b></li>';
            }).join('') + '</ul>';
        }
      }
      var label = account.label + (isClaude ? ' · Duet 공유' : '');
      var where = account.source === 'live' ? '코덱스 계정에서 실시간 확인 · ' + accountUsageTime(account.checkedAt)
        : account.source === 'log' ? '코덱스 실행 기록 기준 · 마지막 기록 ' + accountUsageTime(account.checkedAt) +
          (account.stale ? ' (오래됨)' : '')
        : account.source === 't3' ? 'T3 기록 기준 · ' + accountUsageTime(account.checkedAt) +
          (account.stale ? ' (오래됨)' : '')
        : '';
      if (account.limitReached) where = '한도에 닿았어요 — 초기화 때까지 이 계정은 쉬어요' + (where ? ' · ' + where : '');
      detail = (where ? '<p class="meter-note' + (account.stale ? ' stale' : '') + '">' + esc(where) + '</p>' : '') +
        (account.liveError ? '<p class="meter-note">실시간 확인 못 함: ' + esc(account.liveError) + '</p>' : '') + detail;
      return '<article class="account-usage-card"><header><strong>' + esc(label) + '</strong>' +
        '<b class="' + (aboveLimit ? 'hot' : '') + '">' + esc(accountUsageLabel(account)) + '</b></header>' +
        (value == null ? '' : '<div class="meter"><i class="' + (aboveLimit ? 'hot' : '') + '" style="width:' +
          Math.max(0, Math.min(100, value)) + '%"></i></div>') +
        '<ul>' + (account.windows.length ? account.windows.map(function (window) {
          return accountUsageWindow(window, isClaude);
        }).join('') :
          account.provider === 'muse' ? '<li>작업방 또는 별도로 켠 코드 검토에서 실행합니다.</li>' : '<li>계정 사용량 기록이 없습니다.</li>') + '</ul>' + detail + '</article>';
    }).join('');
    host.innerHTML = '<p class="meter-note">한국시간 ' + esc(accountUsageTime(doc.checkedAt)) + ' 확인' +
      (doc.liveTtlSec ? ' · 코덱스는 ' + Math.round(doc.liveTtlSec / 60) + '분마다 실시간으로 묻고, [새로 확인]은 바로 물어요' : '') +
      (BK.accountUsageRequest ? ' · 다시 묻는 중…' : '') +
      '</p><div class="account-usage-grid">' + cards + '</div>';
  }

  function bkSchedPost(patch, okMsg) {
    if (BK.state !== 'server') {
      toast('server.py 를 켜면 24시 자동 루프를 쓸 수 있어요', 'alert');
      return;
    }
    bkJson('/api/scheduler', { method: 'POST', body: JSON.stringify(patch || {}) }).then(function (doc) {
      if (doc && doc.ok) {
        BK.sched = doc;
        bkRenderSched();
        bkRenderQueue();
        if (okMsg) toast(okMsg);
      } else {
        toast((doc && doc.message) || '스케줄러를 바꾸지 못했어요', 'alert');
      }
    }).catch(function () { toast('스케줄러를 바꾸지 못했어요 — 서버 연결을 확인해 주세요', 'alert'); });
  }

  function bkSchedToggle() {
    var s = bkSchedDoc() || {};
    bkSchedPost({ enabled: !s.enabled }, !s.enabled
      ? '24시 자동 루프를 켰어요 — 다음 사이클부터 동기화 + 단계 점검이 돕니다'
      : '24시 자동 루프를 껐어요 · 지금 1회는 그대로 됩니다');
  }

  function bkSchedRun() {
    if (BK.state !== 'server') {
      toast('server.py 를 켜면 사이클을 돌릴 수 있어요', 'alert');
      return;
    }
    toast('24시 루프 한 사이클을 시작했어요 — 동기화 + 단계 점검');
    bkJson('/api/scheduler', { method: 'POST', body: JSON.stringify({ run_now: true }) }).then(function (doc) {
      if (doc && doc.ok) {
        BK.sched = doc;
        bkRenderSched();
        window.setTimeout(bkLoadQueue, 1500);
        window.setTimeout(bkLoadLogs, 1500);
      } else {
        toast((doc && doc.message) || '지금 1회를 시작하지 못했어요', 'alert');
      }
    }).catch(function () { toast('지금 1회를 시작하지 못했어요 — 서버 연결을 확인해 주세요', 'alert'); });
  }

  /* ── PC 진단 ── */
  function bkLoadDoctor(force) {
    if (BK.state !== 'server') return Promise.resolve(null);
    if (!force && BK.doctor && (Date.now() - (BK.doctorAt || 0)) < 20000) return Promise.resolve(BK.doctor);
    bkRenderDoctor();
    return bkJson('/api/doctor', { timeout: 30000 }).then(function (doc) {
      if (doc && doc.checks) {
        BK.doctor = doc;
        BK.doctorAt = Date.now();
        bkRenderDoctor();
        bkRenderSched();
      }
      return doc;
    }).catch(function () { bkRenderDoctor(); return null; });
  }

  function bkDoctorRow(c) {
    var st = c.status === 'ok' ? 'ok' : c.status === 'warn' ? 'warn' : c.status === 'skip' ? 'skip' : 'fail';
    var mark = st === 'ok' ? icon('check') : st === 'warn' ? icon('alert') : st === 'skip' ? icon('clock') : icon('x');
    var tag = { ok: '정상', warn: '확인', skip: '건너뜀', fail: '실패' }[st];
    return '<div class="doc-row ' + st + '">' +
      '<span class="doc-mark">' + mark + '</span>' +
      '<span class="doc-body"><strong>' + esc(c.label) + '</strong><small>' + esc(c.detail || '') +
        (c.hint ? '<em class="doc-hint">' + esc(c.hint) + '</em>' : '') + '</small></span>' +
      '<span class="doc-tag">' + tag + '</span></div>';
  }

  function bkRenderDoctor() {
    var host = el('doctor-body');
    if (!host) return;
    if (BK.state !== 'server') {
      host.innerHTML = '<p class="sq-static">' + icon('cloud') +
        '<span>server.py 를 켜면 이 PC 의 Python · Git · gh · Claude/Codex CLI · 저장소 쓰기 · 포트를 한 번에 점검합니다.</span></p>';
      return;
    }
    var doc = BK.doctor;
    if (!doc) {
      host.innerHTML = '<p class="sq-static">' + icon('clock') + '<span>점검 결과를 불러오는 중입니다…</span></p>';
      return;
    }
    var s = doc.summary || {};
    host.innerHTML =
      '<div class="doc-sum">' +
        '<span class="doc-chip ok">정상 <b>' + (s.ok || 0) + '</b></span>' +
        '<span class="doc-chip warn">확인 <b>' + (s.warn || 0) + '</b></span>' +
        '<span class="doc-chip fail">실패 <b>' + (s.fail || 0) + '</b></span>' +
        '<span class="doc-at">' + esc(bkClock(doc.at) || '') + ' · 포트 ' + esc(String(doc.port || '')) + '</span>' +
      '</div>' +
      '<div class="doc-list">' + (doc.checks || []).map(bkDoctorRow).join('') + '</div>' +
      '<p class="order-hint">빠진 도구는 <b>확인</b>으로 두고 계속 돕니다 — CLI 가 없으면 내장 로컬 점검(dry-run)으로 대신합니다.</p>';
  }

  function bkDoctorOpen() {
    if (BK.state !== 'server') {
      toast('server.py 를 켜면 PC 진단을 쓸 수 있어요', 'alert');
      return;
    }
    if (ui.tab !== 'settings') go('settings');
    bkLoadDoctor(true).then(function () {
      var card = el('doctor-card');
      if (card) card.scrollIntoView({ behavior: 'smooth', block: 'center' });
      var d = BK.doctor;
      if (d && d.summary) {
        toast('PC 진단 · 정상 ' + (d.summary.ok || 0) + ' · 확인 ' + (d.summary.warn || 0) + ' · 실패 ' + (d.summary.fail || 0));
      }
    });
  }

  function bkQueueAction(id, verb) {
    if (BK.state !== 'server') {
      toast('server.py 를 켜면 큐를 취소 · 재실행할 수 있어요', 'alert');
      return;
    }
    if (!id) return;
    bkJson('/api/actions/command/' + encodeURIComponent(id) + '/' + verb, { method: 'POST', body: '{}' }).then(function (doc) {
      if (doc && doc.ok) {
        if (verb === 'cancel') {
          toast(doc.mode === 'cancel_requested'
            ? '취소 요청을 남겼어요 — 하던 단계까지만 마치고 멈춥니다'
            : '대기 중인 작업을 취소했어요 (실행하지 않음)');
        } else if (verb === 'pause') {
          toast('일시정지 — 지금 단계를 마치면 다음 단계 앞에서 멈춥니다');
        } else if (verb === 'resume') {
          toast('루프를 다시 폈습니다');
        } else {
          toast('재실행 대기열에 넣었어요 — 곧 워커가 집어 갑니다');
        }
        if (doc.items) BK.queue = { items: doc.items, stats: doc.stats || {}, at: '', worker: BK.queue.worker };
        bkRenderQueue();
        bkLoadQueue();
        bkLoadLogs();
      } else {
        toast((doc && doc.message) || '지금은 할 수 없어요', 'alert');
      }
    }).catch(function () { toast('서버에 연결하지 못했어요', 'alert'); });
  }

  /* ── AI 실행 기록 · 상세 (v5.5) ─────────────────────────────── */
  var RUN_SHEET = { doc: null, qid: '', round: 0 };

  function runModeBadge(mode) {
    var m = String(mode || '');
    var cls = m.replace(/[^a-z0-9-]/g, '') || 'dry-run';
    var label = RUN_MODE_LABEL[m] || m || '—';
    return '<span class="mode-badge mode-' + cls + '">' + esc(label) + '</span>';
  }

  // 실행 기록 · 큐에 붙는 T3 요약 배지
  function t3Badge(src) {
    var lp = src.loop || {};
    var status = src.loopStatus || lp.status || '';
    var rounds = src.loopRounds || lp.roundsRun || 0;
    var max = src.loopMax || lp.maxRounds || 0;
    var label = LOOP_STATUS_LABEL[status] || (status || '라운드');
    return '<span class="t3-badge ' + t3ToneOf(status) + '" title="T3 라운드 루프 · ' + esc(label) + '">' +
      icon('loop') + 'T3' + (rounds ? ' ' + rounds + '/' + (max || '?') : '') + '</span>';
  }

  function bkRunRow(r) {
    var ok = !!r.ok;
    return '<div class="run-row">' +
      runModeBadge(r.mode) +
      (r.loopEnabled ? t3Badge(r) : '') +
      '<div class="run-row-body">' +
        '<p class="run-row-title">' + esc(r.summary || '(요약 없음)') + '</p>' +
        '<p class="run-row-sub">' + esc(KIND_LABEL[r.kind] || r.kind || '실행') + ' · ' + esc(r.repo || 'Jin') +
          ' · ' + esc(bkClock(r.startedAt) || '') + ' · ' + ((Number(r.durationMs) || 0) / 1000).toFixed(1) + 's' +
          (r.executorWho ? ' · ' + esc(r.executorWho) : '') + '</p>' +
      '</div>' +
      '<span class="task-state ' + (ok ? 'done' : 'error') + '">' + (ok ? '완료' : '확인') + '</span>' +
      '<button class="btn btn-sm btn-ghost sq-act" data-act="run-open" data-run="' + esc(r.id) + '" data-id="' + esc(r.queueId || '') + '" title="실행 상세 보기">' + icon('eye') + '상세</button>' +
    '</div>';
  }

  function bkRunsCard() {
    return '<section class="card runs-card" id="runs-card">' +
      '<div class="card-head"><h2>' + icon('bolt') + 'AI 실행 기록</h2>' +
      '<span class="sub">' + (BK.state === 'server' ? '최근 실행 · 상세에서 출력 · diff' : '서버를 켜면 실행 상세가 이곳에 쌓입니다') + '</span></div>' +
      '<div id="runs-body"></div>' +
    '</section>';
  }

  function bkRenderRuns() {
    var host = el('runs-body');
    if (!host) return;
    if (BK.state !== 'server') {
      host.innerHTML = '<p class="sq-static">' + icon('cloud') +
        '<span>server.py 를 켜면 <b>코딩·테스트</b> · <b>동기화</b> · <b>PC 진단</b> 실행이 실제 결과와 함께 이곳에 쌓이고,<br>모드 · 터미널 출력 · git diff · 재실행을 상세에서 바로 봅니다.</span></p>';
      return;
    }
    var list = BK.runs || [];
    if (!list.length) {
      host.innerHTML = '<div class="sq-empty">' + icon('list') + '<b>아직 실행 기록이 없어요</b>' +
        '<small>팀에 <b>코딩·테스트</b> · <b>동기화</b> · <b>PC 진단</b>으로 지시하면 여기에 결과가 쌓입니다.</small></div>';
      return;
    }
    host.innerHTML = '<div class="run-list">' + list.slice(0, 8).map(bkRunRow).join('') + '</div>';
  }

  function bkLoadRuns() {
    if (BK.state !== 'server') return Promise.resolve([]);
    return bkJson('/api/runs?limit=8', { timeout: 6000 }).then(function (doc) {
      if (doc && doc.ok && Array.isArray(doc.runs)) {
        BK.runs = doc.runs;
        BK.runsAt = Date.now();
        bkRenderRuns();
      }
      return BK.runs;
    }).catch(function () { return BK.runs; });
  }

  /* ── v5.6 T3 라운드 루프 상세 ───────────────────────────────── */
  function t3ToneOf(status) {
    if (status === 'passed') return 'pass';
    if (status === 'pending_approval') return 'wait';
    if (status === 'running') return 'run';
    if (status && status.indexOf('stopped') === 0) return 'stop';
    return 'wait';
  }

  function t3RoundTabs(lp) {
    var rounds = lp.rounds || [];
    var max = Math.max(1, Math.min(5, Number(lp.maxRounds) || 1));
    var sel = Math.min(Math.max(0, Number(ui.loopRound) || 0), max - 1);
    var out = '';
    for (var i = 0; i < max; i++) {
      var r = rounds[i];
      var tone = 'wait';
      var label = '대기';
      if (r) {
        tone = r.verdict === 'passed' ? 'pass' : r.verdict === 'retry' ? 'retry' : 'stop';
        label = r.verdictLabel || '';
      }
      out += '<button type="button" class="t3-round ' + tone + (i === sel ? ' on' : '') + '" role="tab" aria-selected="' +
        (i === sel ? 'true' : 'false') + '" data-act="run-round" data-n="' + i + '">' +
        '<i class="rdot"></i>라운드 ' + (i + 1) + ' <em>' + esc(label) + '</em></button>';
    }
    return out;
  }

  function t3RoundBody(lp, idx) {
    var rounds = lp.rounds || [];
    var r = rounds[idx];
    if (!r) {
      return '<p class="t3-empty">라운드 ' + (idx + 1) + ' — 아직 돌지 않았습니다. 앞 라운드가 통과하지 못하면 고칠 점을 들고 이어서 돕니다.</p>';
    }
    var make = r.make || {};
    var rev = r.review || {};
    var issues = rev.issues || [];
    var checks = rev.checks || [];
    var okN = checks.filter(function (c) { return c.ok; }).length;
    var testsPct = rev.tests_total ? Math.round((rev.tests_passed || 0) / rev.tests_total * 100) : (rev.tests_ok ? 100 : 0);
    var makeTone = make.mode === 'live-cli' ? 'done' : '';
    var revTone = rev.issues_found ? 'bad' : 'done';
    var vTone = r.verdict === 'passed' ? 'done' : r.verdict === 'retry' ? 'now' : 'bad';
    var firstIssue = issues[0];
    var html = '' +
      '<div class="t3-steps">' +
        '<article class="t3-step ' + makeTone + '">' +
          '<div class="t3-step-top"><span class="t3-num">1</span><b>만들기</b>' +
            '<span class="t3-who">' + esc(make.mode === 'live-cli' ? (make.cli || 'claude') : 'local-check') + '</span></div>' +
          '<div class="t3-kv">' +
            '<span class="' + (make.mode === 'live-cli' ? 'ok' : '') + '">' + esc(make.mode || 'local-check') + '</span>' +
            '<span>변경 ' + ((make.changed || []).length) + '개</span>' +
            '<span>' + ((Number(make.durationMs) || 0) / 1000).toFixed(1) + 's</span>' +
          '</div>' +
          '<p>' + esc(make.summary || '점검 대상을 준비했습니다') + '</p>' +
        '</article>' +
        '<article class="t3-step ' + revTone + '">' +
          '<div class="t3-step-top"><span class="t3-num">2</span><b>검토하기</b>' +
            '<span class="t3-who">py_compile · unittest</span></div>' +
          '<div class="t3-kv">' +
            '<span class="' + (rev.issues_found ? 'bad' : 'ok') + '">고칠 점 ' + (rev.issues_found || 0) + '</span>' +
            '<span class="' + (rev.tests_ok ? 'ok' : 'bad') + '">테스트 ' + (rev.tests_passed || 0) + '/' + (rev.tests_total || 0) + '</span>' +
            '<span>검사 ' + okN + '/' + checks.length + '</span>' +
          '</div>' +
          '<div class="t3-tests"><span class="meter"><i class="' + (testsPct >= 100 ? '' : 'hot') + '" style="width:' + Math.max(2, testsPct) + '%"></i></span>' +
            '<em>' + testsPct + '%</em></div>' +
          '<p>' + esc(firstIssue ? (firstIssue.kind + ' · ' + firstIssue.title) : '고칠 점이 없습니다') + '</p>' +
        '</article>' +
        '<article class="t3-step ' + vTone + '">' +
          '<div class="t3-step-top"><span class="t3-num">3</span><b>판정</b>' +
            '<span class="t3-who">' + esc(r.verdictLabel || '판정') + '</span></div>' +
          '<div class="t3-kv">' +
            '<span class="' + (r.verdict === 'passed' ? 'ok' : r.verdict === 'retry' ? 'warn' : 'bad') + '">' +
              esc(r.verdict === 'passed' ? '통과' : r.verdict === 'retry' ? '1번으로 되돌림' : '중단') + '</span>' +
            (r.reason ? '<span>' + esc(r.reason === 'no_progress' ? '진전 없음' : r.reason === 'max_rounds' ? '최대 라운드' : r.reason === 'cancel' ? '취소' : r.reason) + '</span>' : '') +
            '<span>' + ((Number(r.durationMs) || 0) / 1000).toFixed(1) + 's</span>' +
          '</div>' +
          '<p>' + esc(r.verdict === 'passed' ? '테스트 통과 · 고칠 점 0건' : (r.problems || []).join(' · ') || '—') + '</p>' +
        '</article>' +
      '</div>' +
      '<div class="t3-verdict ' + (r.verdict === 'passed' ? 'pass' : r.verdict === 'retry' ? 'retry' : 'stop') + '">' +
        icon(r.verdict === 'passed' ? 'check' : r.verdict === 'retry' ? 'refresh' : 'alert') +
        '<span>' + esc(r.verdict === 'passed'
          ? ('라운드 ' + (idx + 1) + ' 통과 — 테스트 ' + (rev.tests_passed || 0) + '/' + (rev.tests_total || 0) + ', 고칠 점 ' + (rev.issues_found || 0) + '건')
          : r.verdict === 'retry'
            ? ('라운드 ' + (idx + 1) + ' — 고칠 점 ' + (rev.issues_found || 0) + '건을 들고 1번(만들기)으로 돌아갑니다')
            : ('라운드 ' + (idx + 1) + ' 중단 — ' + ((r.problems || []).join(' · ') || '멈췄습니다'))) + '</span>' +
      '</div>' +
      (issues.length
        ? '<ul class="t3-issues">' + issues.slice(0, 6).map(function (it) {
            return '<li><b>' + esc(it.kind || '점검') + '</b><span>' + esc((it.title || '') + (it.detail ? ' — ' + it.detail : '')) + '</span></li>';
          }).join('') + '</ul>'
        : '');
    return html;
  }

  function selectRunRound(n) {
    var d = RUN_SHEET.doc;
    if (!d) return;
    var lp = d.loop || {};
    var max = Math.max(1, Math.min(5, Number(lp.maxRounds) || 1));
    var idx = Math.max(0, Math.min(max - 1, Number(n) || 0));
    ui.loopRound = idx;
    var body = el('t3-round-body');
    if (body) body.innerHTML = t3RoundBody(lp, idx);
    var tabs = document.querySelectorAll('.t3-round');
    Array.prototype.forEach.call(tabs, function (b) {
      var on = Number(b.getAttribute('data-n')) === idx;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
  }

  function t3RulesLine(lp) {
    var rules = lp.rules || {};
    return '<div class="t3-rules-line" aria-label="루프 규칙">' +
      [['require_tests_pass', '테스트 통과'], ['require_zero_issues', '고칠 점 0'],
       ['stop_on_no_progress', '진전 없으면 멈춤'], ['ask_before_commit_pr', '커밋·PR 승인']]
        .map(function (p) {
          return '<span class="' + (rules[p[0]] ? 'on' : '') + '">' + (rules[p[0]] ? '✓ ' : '· ') + p[1] + '</span>';
        }).join('') + '</div>';
  }

  function t3Section(run) {
    var lp = run.loop || {};
    var rounds = lp.rounds || [];
    if (!rounds.length && !lp.enabled) {
      return run.kind === 'coding'
        ? '<p class="t3-empty">' + icon('loop') + ' 이 실행은 T3 라운드 루프 없이 한 번만 검토했습니다.</p>'
        : '';
    }
    var tone = t3ToneOf(lp.status);
    var label = lp.statusLabel || LOOP_STATUS_LABEL[lp.status] || '라운드 루프';
    var last = rounds[rounds.length - 1] || {};
    var lastRev = last.review || {};
    var approval = lp.approval || null;
    return '<div class="t3-wrap" id="t3-wrap">' +
      '<div class="t3-head">' +
        '<span class="t3-status ' + tone + '">' + icon(lp.enabled ? 'loop' : 'doc') + esc(label) + '</span>' +
        '<span class="t3-meta">라운드 <b>' + rounds.length + '</b>/' + (lp.maxRounds || 1) +
          ' · 고칠 점 <b>' + (lastRev.issues_found || 0) + '</b>' +
          ' · 테스트 <b>' + (lastRev.tests_passed || 0) + '/' + (lastRev.tests_total || 0) + '</b></span>' +
        (lp.enabled ? '' : '<span class="t3-meta">루프 끔</span>') +
      '</div>' +
      '<div class="t3-rounds" role="tablist" aria-label="라운드">' + t3RoundTabs(lp) + '</div>' +
      '<div id="t3-round-body">' + t3RoundBody(lp, Math.min(Number(ui.loopRound) || 0, rounds.length - 1)) + '</div>' +
      t3RulesLine(lp) +
      (approval && approval.required
        ? '<div class="t3-approval">' + icon('shield') + '<span><b>' + esc(approval.label || '커밋 · PR 승인 대기') +
          '</b> — ' + esc(approval.note || '커밋과 PR은 대표님 승인 뒤에만 진행합니다') + '</span></div>'
        : (approval && approval.state === 'not_requested'
          ? '<div class="t3-approval" style="background:var(--surface-2);color:var(--ink-3)">' + icon('shield') +
            '<span>' + esc(approval.note || '') + '</span></div>' : '')) +
    '</div>';
  }

  function runWorktreeRow(worktree) {
    if (!worktree) return '';
    if (worktree.used) {
      return '<div style="grid-column:1 / -1"><span>작업 폴더</span><b>' + esc(worktree.branch) +
        (worktree.kept ? ' · 변경 ' + esc(worktree.changed) + '개 · 남겨 둠' : ' · 변경 없음 · 지움') +
        '</b>' + (worktree.kept ? '<span>' + esc(worktree.label) + '</span>' : '') + '</div>';
    }
    if (worktree.used === false && worktree.ok === false) {
      return '<div style="grid-column:1 / -1"><span>작업 폴더</span><b style="color:var(--amber)">못 만듦 · ' +
        esc(worktree.reason) + '</b></div>';
    }
    return '';
  }

  function renderRunSheet(run, qid) {
    var checks = run.checks || [];
    var okN = checks.filter(function (c) { return c.ok; }).length;
    var body = '' +
      '<div class="run-top">' +
        runModeBadge(run.mode) +
        '<span class="run-kind">' + esc(KIND_LABEL[run.kind] || run.kind || '실행') + '</span>' +
        '<span class="run-repo">' + icon('branch') + esc(run.repo || 'Jin') + '</span>' +
        '<span class="badge status ' + (run.ok ? 'done' : 'error') + '"><i class="badge-dot"></i>' + (run.ok ? '성공' : '확인 필요') + '</span>' +
        '<span class="run-at">' + icon('clock') + esc(bkClock(run.startedAt) || '—') + ' · ' +
          ((Number(run.durationMs) || 0) / 1000).toFixed(1) + 's · 종료 ' + esc(String(run.exitCode == null ? '—' : run.exitCode)) + '</span>' +
      '</div>' +
      '<p class="run-sum">' + esc(run.summary || '') + '</p>' +
      '<div id="run-loop-box">' + t3Section(run) + '</div>' +
      '<div class="run-meta">' +
        '<div><span>담당</span><b>' + esc(run.executorWho || '—') + '</b></div>' +
        '<div><span>실행 유형</span><b>' + esc(KIND_LABEL[run.kind] || run.kind || '—') + '</b></div>' +
        '<div><span>큐 작업</span><b>' + esc(qid || run.queueId || '—') + '</b></div>' +
        '<div><span>실행 ID</span><b class="run-id">' + esc(run.id || '—') + '</b></div>' +
        runWorktreeRow(run.worktree) +
      '</div>' +
      '<p class="run-label">' + icon('bolt') + '프롬프트</p>' +
      '<pre class="run-pre run-prompt">' + esc(run.prompt || '(없음)') + '</pre>' +
      (run.stdout ? '<p class="run-label">' + icon('list') + '터미널 출력</p><pre class="run-pre run-term">' + esc(run.stdout) + '</pre>' : '') +
      (run.stderr ? '<p class="run-label">' + icon('alert') + '표준 오류</p><pre class="run-pre run-err">' + esc(run.stderr) + '</pre>' : '') +
      ((run.kind === 'coding' || run.diffStat || run.gitStatus)
        ? '<p class="run-label">' + icon('branch') + 'git diff · status</p><pre class="run-pre run-diff">' +
          esc('diff --stat\n' + (run.diffStat || '변경 없음 (clean)') + '\n\nstatus --short\n' +
              (run.gitStatus || '변경 없음 (clean)')) + '</pre>'
        : '') +
      (checks.length
        ? '<p class="run-label">' + icon('shield') + '점검 항목 <em>' + okN + '/' + checks.length + '</em></p>' +
          '<ul class="run-checks">' + checks.map(function (c) {
            return '<li class="' + (c.ok ? 'ok' : 'bad') + '"><i></i><b>' + esc(c.name) + '</b><span>' + esc(c.detail || '') + '</span></li>';
          }).join('') + '</ul>'
        : '');
    var foot = '<button class="btn" data-act="sheet-close">닫기</button>' +
      (qid ? '<button class="btn btn-primary" data-act="run-retry" data-id="' + esc(qid) + '">' + icon('refresh') + '재실행</button>' : '');
    openSheet('AI 실행 상세', body, foot,
      { kicker: 'AI 실행 · ' + (KIND_LABEL[run.kind] || run.kind || '') + ' · ' + (RUN_MODE_LABEL[run.mode] || run.mode || ''), wide: true });
  }

  function openRunSheet(runId, queueId) {
    if (!runId) {
      toast('이 작업에는 실행 기록이 아직 없어요', 'alert');
      return;
    }
    if (BK.state !== 'server') {
      openSheet('AI 실행 상세',
        '<p class="run-loading">' + icon('cloud') + '<span>정적 미리보기에서는 실행 상세를 서버에서 읽습니다.<br><b>python3 server.py</b> 로 열면 모드 · 터미널 출력 · diff 가 여기에 나타납니다.</span></p>',
        '<button class="btn" data-act="sheet-close">닫기</button>', { kicker: 'v5.5 · 실행 상세' });
      return;
    }
    RUN_SHEET = { doc: null, qid: '', round: 0 };
    ui.loopRound = 0;
    openSheet('AI 실행 상세',
      '<p class="run-loading">' + icon('clock') + '<span>실행 기록을 불러오는 중입니다…</span></p>',
      '<button class="btn" data-act="sheet-close">닫기</button>',
      { kicker: 'AI 실행 · ' + runId, wide: true });
    bkJson('/api/runs/' + encodeURIComponent(runId), { timeout: 8000 }).then(function (doc) {
      if (!doc || !doc.ok || !doc.run) {
        toast((doc && doc.message) || '실행 기록을 찾지 못했어요', 'alert');
        return;
      }
      RUN_SHEET.doc = doc.run;
      renderRunSheet(doc.run, queueId || doc.run.queueId || '');
    }).catch(function () { toast('실행 기록을 불러오지 못했어요 — 서버 연결을 확인해 주세요', 'alert'); });
  }

  function runRetry(qid) {
    if (!qid) {
      toast('이 실행에는 연결된 큐 작업이 없어요', 'alert');
      return;
    }
    if (BK.state !== 'server') {
      toast('server.py 를 켜면 재실행할 수 있어요', 'alert');
      return;
    }
    bkJson('/api/actions/command/' + encodeURIComponent(qid) + '/retry', { method: 'POST', body: '{}' }).then(function (doc) {
      if (doc && doc.ok) {
        toast('재실행 대기열에 넣었어요 — 곧 워커가 집어 갑니다');
        closeSheet();
        bkLoadQueue();
        bkLoadLogs();
        window.setTimeout(bkLoadRuns, 1200);
      } else {
        toast((doc && doc.message) || '지금은 다시 실행할 수 없어요', 'alert');
      }
    }).catch(function () { toast('서버에 연결하지 못했어요', 'alert'); });
  }

  /* ── 실행 로그 드로어 ── */
  function bkUpdateBadges() {
    var n = bkLines().length;
    var c = el('log-count');
    if (c) c.textContent = n ? String(n) : '';

    var store = el('order-store');
    if (store) {
      store.className = 'order-store ' + (BK.state === 'server' ? 'ok' : 'local');
      store.innerHTML = BK.state === 'server'
        ? icon('check') + '<span>서버 저장됨 · data/runtime-state.json <b>' + esc(bkClock(BK.savedAt) || '—') + '</b></span>'
        : icon('cloud') + '<span>브라우저 임시 저장 · 정적 미리보기 (server.py를 켜면 서버에 남습니다)</span>';
    }
    var foot = el('log-foot');
    if (foot) {
      foot.innerHTML = BK.state === 'server'
        ? '<span class="log-foot-ok">' + icon('check') + '서버 저장됨</span><span class="log-meta">data/runtime-state.json · ' + esc(bkClock(BK.savedAt) || '—') + '</span>'
        : '<span class="log-foot-ok local">' + icon('cloud') + '브라우저 임시 저장</span><span class="log-meta">localStorage · server.py를 켜면 서버에 남습니다</span>';
    }
    var sb = el('sync-btn');
    if (sb) sb.setAttribute('title', BK.state === 'server'
      ? '서버에서 원천 수집 + LIVE 상태 생성을 실제로 돌립니다 (POST /api/sync)'
      : 'server.py 가 없어 파일만 다시 읽습니다 (정적 미리보기)');
  }

  function bkClock(v) {
    var s = String(v || '');
    return s.length >= 16 ? s.slice(11, 16) : '';
  }

  var BK_KIND = { sync: '동기화', command: '지시', decision: '결정', runtime: '저장', server: '서버',
    error: '오류', static: '정적', shift: '교대', loop: '루프', settings: '설정', drive: '드라이브' };

  function bkRenderLog() {
    var list = el('log-list');
    if (!list) return;
    var status = el('log-status');
    var h = BK.health || {};
    if (status) {
      status.innerHTML = BK.state === 'server'
        ? '<span class="log-chip ok">' + icon('link') + '서버 연결됨</span>' +
          '<span class="log-meta">' + esc(h.host || 'local') + ':' + esc(String(h.port || '')) + ' · Python ' + esc(h.python || '') + '</span>' +
          '<span class="log-meta">마지막 동기화 <b>' + esc((h.live && h.live.generatedLabel) || '—') + '</b></span>' +
          (h.syncing ? '<span class="log-chip wait">동기화 중…</span>' : '')
        : '<span class="log-chip wait">' + icon('cloud') + '정적 미리보기</span>' +
          '<span class="log-meta">server.py 없이 이 브라우저에만 기록합니다</span>';
    }
    var rows = bkLines();
    list.innerHTML = rows.length ? rows.map(function (e) {
      var at = String(e.at || '');
      at = at.indexOf('T') > 0 ? at.slice(11, 16) : at;
      return '<div class="log-row' + (e.ok === false ? ' is-error' : '') + '">' +
        '<span class="log-at">' + esc(at) + '</span>' +
        '<span class="log-kind ' + esc(e.kind) + '">' + esc(BK_KIND[e.kind] || e.kind) + '</span>' +
        '<span class="log-msg"><b>' + esc(e.message) + '</b>' + (e.detail ? '<small>' + esc(e.detail) + '</small>' : '') + '</span>' +
        (e.ms ? '<span class="log-ms">' + esc((e.ms / 1000).toFixed(1)) + 's</span>' : '') +
      '</div>';
    }).join('')
      : '<div class="log-empty">' + icon('list') + '<b>아직 기록이 없어요</b><small>' +
        (BK.state === 'server' ? '위의 지금 동기화를 눌러 보세요.' : 'server.py 를 켜면 서버가 실행한 일이 여기에 시간순으로 쌓입니다.') +
        '</small></div>';
    bkUpdateBadges();
  }

  function bkOpenLog() {
    var d = el('log-drawer');
    var b = el('log-backdrop');
    if (!d) return;
    d.hidden = false;
    if (b) b.hidden = false;
    BK.open = true;
    document.body.classList.add('log-open');
    bkRenderLog();
    if (BK.state === 'server') bkLoadLogs();
    var btn = el('log-close');
    if (btn) btn.focus();
  }

  function bkCloseLog() {
    var d = el('log-drawer');
    var b = el('log-backdrop');
    if (!d) return;
    d.hidden = true;
    if (b) b.hidden = true;
    BK.open = false;
    document.body.classList.remove('log-open');
    var btn = el('log-btn');
    if (btn) btn.focus();
  }

  /* ── 지금 동기화 ── */
  /* watchSummary 토스트 판단 — 같은 동기화 시각(at)에는 한 번만 띄웁니다. */
  function watchToastFor(doc, seenAt) {
    var ws = (doc && doc.watchSummary) || {};
    var changes = ws.count || 0;
    var syncAt = (doc && ((doc.lastSync && doc.lastSync.at) || doc.at)) || '';
    var fresh = changes > 0 && !(syncAt && syncAt === seenAt);
    return { changes: changes, fresh: fresh, roomId: ws.roomId || '', syncAt: syncAt };
  }

  function bkReloadLive() {
    return fetch('data/live-state.json?t=' + Date.now(), { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(function (state) {
      if (!state || !state.loops || !state.teams || !state.settings) throw new Error('LIVE 상태 형식이 아닙니다');
      bkUseLive(state);
      return state;
    });
  }

  /* 읽어 온 LIVE 파일을 화면의 바탕으로 삼습니다.
     대표님이 바꿔 둔 설정 · 내린 지시는 이어 붙이고(carryOwn), '오늘' 을 보고 있었으면 새 파일의 오늘로 따라갑니다. */
  function bkUseLive(state) {
    var keepDate = ui.date;
    var wasToday = ui.date === ANCHOR;
    var prev = S;
    DEMO = JSON.parse(JSON.stringify(state));
    BASE_SIG = baseSig(DEMO);
    upgradeTeams(DEMO);
    ANCHOR = DEMO.demoDate || ANCHOR;
    META = state.live || {};
    window.JIN_META = META;
    S = carryOwn(prev, JSON.parse(JSON.stringify(DEMO)));
    ui.date = (!wasToday && S.loops[keepDate]) ? keepDate : ANCHOR;
    bkLoadRoutines();
  }

  /* 글을 쓰는 중인지 — 쓰는 중에 화면을 갈아엎으면 적던 글이 사라지므로 새 데이터 반영을 잠깐 미룹니다. */
  function bkTyping() {
    var oi = el('order-input');
    if (oi && oi.value) return true;
    if (rmTyping()) return true;
    var a = document.activeElement;
    if (!a || !a.tagName || !/INPUT|TEXTAREA|SELECT/.test(a.tagName)) return false;
    return a.type !== 'checkbox' && a.type !== 'radio';
  }

  /* 서버가 LIVE 파일을 새로 만들면(24시 자동 루프 · 루프 1회 · 큐의 동기화 지시) 열려 있는 화면도 따라갑니다.
     전에는 [동기화] 를 직접 눌러야만 새 데이터가 보였습니다.
     2.5초마다 오는 /api/queue 응답의 liveAt(파일 도장)이 바뀌면 파일을 다시 읽고, 내용이 정말 다를 때만 화면을 바꿉니다.
     시트가 열려 있거나 글을 쓰는 중이면 미뤘다가 다음 폴링에서 다시 봅니다. */
  function bkLiveCatchUp(stamp) {
    if (MODE !== 'live' || !stamp) return;
    if (!BK.liveAt) { BK.liveAt = stamp; return; }
    if (stamp !== BK.liveAt) { BK.liveAt = stamp; BK.livePending = true; }
    if (!BK.livePending || BK.busy || BK.liveBusy) return;      /* 수동 동기화 중이면 그쪽이 읽습니다 */
    if (!sheet.hidden || bkTyping()) return;
    BK.liveBusy = true;
    fetch('data/live-state.json?t=' + Date.now(), { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(function (state) {
      BK.liveBusy = false;
      BK.liveFails = 0;
      if (!state || !state.loops || !state.teams || !state.settings) { BK.livePending = false; return; }
      if (baseSig(state) === BASE_SIG) { BK.livePending = false; return; }   /* 이미 보고 있는 데이터 */
      if (BK.busy || !sheet.hidden || bkTyping()) return;                    /* 읽는 사이 쓰기 시작했으면 다음에 */
      BK.livePending = false;
      bkUseLive(state);
      if (BK.runtime) bkApplyRuntime(BK.runtime);
      persist();
      render();
      bkLog('sync', '서버가 새로 모은 데이터로 화면을 맞췄어요', META.generatedLabel || '');
      toast('새로 모은 데이터로 화면을 맞췄어요 · ' + (META.generatedLabel || ''));
    }).catch(function () {
      /* 파일을 못 읽으면 다음 폴링에서 다시 보되, 세 번 연달아 안 되면 다음에 파일이 바뀔 때까지 쉽니다 */
      BK.liveBusy = false;
      BK.liveFails += 1;
      if (BK.liveFails >= 3) { BK.liveFails = 0; BK.livePending = false; }
    });
  }

  function bkSync() {
    if (BK.busy) return;
    BK.busy = true;
    var btns = [];
    ['sync-btn', 'log-sync'].forEach(function (id) { var b = el(id); if (b) { btns.push(b); b.classList.add('is-loading'); b.setAttribute('aria-busy', 'true'); } });
    function done() {
      BK.busy = false;
      btns.forEach(function (b) { b.classList.remove('is-loading'); b.removeAttribute('aria-busy'); });
    }

    if (BK.state !== 'server' && MODE !== 'live') {
      /* 데모 데이터를 보는 중에는 LIVE 파일로 화면을 갈아 끼우지 않습니다 */
      done();
      toast('데모 데이터를 보고 있어요 — 동기화는 LIVE 데이터로 바꾼 뒤에 눌러 주세요', 'alert');
      return;
    }
    if (BK.state !== 'server') {
      bkLog('static', '정적 미리보기 — 파일만 다시 읽어요', 'data/live-state.json');
      toast('정적 미리보기 — 서버가 없어 파일만 다시 읽었어요', 'alert');
      window.setTimeout(function () {
        bkReloadLive().then(function () { persist(); done(); render(); bkLog('static', '파일 다시 읽기 완료 · ' + (META.generatedLabel || '')); })
          .catch(function (err) { done(); toast('새로고침 실패 — ' + ((err && err.message) || err), 'alert'); });
      }, 180);
      return;
    }

    bkPushNow();
    bkLog('sync', 'POST /api/sync — 원천 수집 + LIVE 생성');
    toast('서버에서 동기화를 시작했어요 — 원천 수집 중…');
    var t0 = Date.now();
    var settled = false;

    function settle(doc) {
      if (settled) return;
      settled = true;
      var sec = ((Date.now() - t0) / 1000).toFixed(1);
      /* 데모 데이터를 보는 중이면 서버의 LIVE 파일만 새로 만들고 화면은 그대로 둡니다 —
         전에는 표시는 DEMO 인 채 내용만 LIVE 로 바뀌어, 무엇을 보고 있는지 알 수 없었습니다. */
      var live = MODE === 'live';
      (live ? bkReloadLive() : Promise.resolve()).then(function () {
        if (live) {
          if (BK.runtime) bkApplyRuntime(BK.runtime);
          persist();        /* 새 LIVE 를 브라우저 저장값에도 남겨, 페이지를 다시 열어도 예전 값이 덮지 않게 */
        }
        done();
        render();
        bkLoadLogs();
        if (doc && doc.ok && !doc.fallback) {
          bkLog('sync', '동기화 완료 · ' + ((doc.live && doc.live.generatedLabel) || '') + ' (' + sec + '초)');
          var wt = watchToastFor(doc, BK.watchToastAt);
          if (wt.fresh) BK.watchToastAt = wt.syncAt || BK.watchToastAt;
          if (wt.fresh && wt.roomId) {
            toast('연결 PR 변화 ' + wt.changes + '건 — 눌러서 작업방 보기', '', (function (roomId) {
              return function () { rmOpenRoom(roomId); };
            })(wt.roomId));
          } else {
            toast(wt.fresh ? '연결 PR 변화 ' + wt.changes + '건' : live ? '최신 데이터로 동기화했어요 · ' + ((doc.live && doc.live.generatedLabel) || '')
              : '동기화했어요 · 지금은 데모 데이터를 보고 있어 화면은 그대로예요');
          }
        } else if (doc) {
          bkLog('sync', doc.ok ? '동기화 건너뜀 · 안전 폴백' : '동기화 실패 · 안전 폴백', doc.message || '');
          toast((doc.message || '동기화하지 못했어요') + ' — 기존 데이터를 그대로 뒀어요', 'alert');
        } else {
          bkLog('error', '동기화 결과를 받지 못했어요', '실행 로그를 확인해 주세요');
          toast('동기화 결과를 받지 못했어요 — 실행 로그를 확인해 주세요', 'alert');
        }
        if (BK.open) bkRenderLog();
      }).catch(function (err) {
        done();
        bkLog('error', '동기화 뒤 데이터를 읽지 못했어요', String((err && err.message) || err));
      });
    }

    /* 원천 수집이 길면(드라이브 다운로드 등) 5초 안에 답이 오지 않습니다.
       그때는 요청을 기다리지 않고 /api/health 의 syncing 상태를 지켜보며 결과를 받습니다. */
    bkJson('/api/sync', { method: 'POST', body: '{}', timeout: 5000 }).then(function (doc) {
      settle(doc);
    }).catch(function () {
      bkLog('sync', '서버가 동기화 중 — 결과를 기다립니다', '원천 수집이 길어질 수 있어요');
      var until = Date.now() + 300000;
      (function watch() {
        window.setTimeout(function () {
          bkJson('/api/health').then(function (h) {
            BK.health = h;
            if (h && h.syncing && Date.now() < until) return watch();
            var last = (h && h.lastSync) || null;
            settle(last ? { watchSummary: last.watchSummary, ok: !!last.ok, fallback: !!last.fallback, message: last.message,
                            at: last.at || '', lastSync: last, live: { generatedLabel: last.label } } : null);
          }).catch(function () {
            if (Date.now() < until) return watch();
            settle(null);
          });
        }, 1800);
      })();
    });
  }

  /* ── 9b. 작업방(Agents Room) · 칸반 ─────────────────────────────────
     기존 루프 · 팀 · 승인함은 그대로 두고 붙는 화면입니다. 저장은 server.py 의 /api/rooms · /api/cards
     (scripts/rooms.py) 가 맡고, 이 화면은 보여 주고 누른 것을 보내기만 합니다. */
  var RM = { loaded: false, loading: false, err: '', agents: [], defaultSteps: [], rooms: [], cards: [],
    pending: 0, waiting: 0, sel: '', detail: null, mode: 'rooms', pane: 'chat', external: false, q: '',
    timer: 0, armStop: 0, auto: null };
  var RM_COLS = [
    { id: 'todo', label: '할 일', icon: 'list' },
    { id: 'doing', label: '진행 중', icon: 'play' },
    { id: 'review', label: '검토', icon: 'approve' },
    { id: 'done', label: '완료', icon: 'check' }
  ];
  var RM_PRI = { low: '낮음', normal: '보통', high: '높음', urgent: '긴급' };
  var RM_TONE = { '응답 대기': 'live', '승인 대기': 'wait', '완료': 'done', '일시 정지': 'hold', '중단': 'off',
    '대기': 'idle', '진행 중': 'live' };
  var RM_VIA = { file: '파일', mcp: 'MCP', manual: '화면 등록', api: 'API', telegram: '텔레그램', auto: '자동 실행' };

  function rmAgent(id) {
    for (var i = 0; i < RM.agents.length; i++) if (RM.agents[i].id === id) return RM.agents[i];
    return { id: id, name: id, short: '?', where: '' };
  }
  function rmTime(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso || '');
    return m ? (Number(m[2]) + '/' + Number(m[3]) + ' ' + m[4] + ':' + m[5]) : '';
  }
  function rmChip(label) {
    return '<span class="rm-chip rm-' + (RM_TONE[label] || 'idle') + '">' + esc(label) + '</span>';
  }
  function rmAvatar(agentId, size) {
    var a = rmAgent(agentId);
    return '<span class="rm-ava rm-ava-' + esc(String(agentId).replace(/\d+$/, '')) + (size ? ' rm-ava-' + size : '') +
      '" title="' + esc(a.name) + '">' + esc(a.short) + '</span>';
  }
  function rmClip(text, n) {
    text = String(text || '');
    return text.length > n ? text.slice(0, n) + '\n… (전체는 결과물 탭)' : text;
  }

  /* 작업방에 붙은 PR · 검사 배지 (서버가 LIVE 와 맞춰 준 linkedPrs).
     매칭되는 LIVE PR 이 없으면 PR 번호만, 저장소를 모르면(PR #12 만 적힌 경우) 링크 없이 보여 줍니다. */
  var RM_CI_TONE = { pending: 'rm-live', merged: 'rm-done', pass: 'rm-done', fail: 'rm-off', run: 'rm-live', none: 'rm-none' };
  function rmPrUrl(p) {
    if (typeof p.repo !== 'string' || !/^[A-Za-z0-9](?:-?[A-Za-z0-9]){0,38}\/[A-Za-z0-9_.-]{1,100}$/.test(p.repo) ||
        /^\.{1,2}$/.test(p.repo.split('/')[1])) return '';
    if (typeof p.number !== 'string' && typeof p.number !== 'number') return '';
    if (!/^[1-9][0-9]*$/.test(p.number) || !Number.isSafeInteger(Number(p.number))) return '';
    var url = 'https://github.com/' + p.repo + '/pull/' + p.number;
    return p.url === url ? url : '';
  }
  function rmPrTag(p) {
    if (!p || !p.number) return '';
    var labels = { pass: '통과', fail: '실패', pending: '대기 중', merged: '병합됨' };
    if (labels[p.ciState]) {
      p = Object.assign({}, p, { ci: p.ciState, ciLabel: labels[p.ciState] });
    }
    var ciText = p.ci && p.ci !== 'none' && p.ciLabel ? ' ' + esc(p.ciLabel) : '';
    var title = 'PR #' + p.number + (p.repo ? ' · ' + p.repo : ' · 저장소 미상') + (p.ciLabel ? ' · ' + p.ciLabel : '') +
      (p.state === 'merged' ? ' · 머지됨' : p.draft ? ' · 초안' : '');
    var cls = 'rm-chip rm-pr ' + (RM_CI_TONE[p.ci || ''] || '');
    var inner = icon('branch') + '<b>#' + esc(p.number) + '</b>' + ciText;
    var url = rmPrUrl(p);
    if (url) {
      return '<a class="' + cls + '" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer" title="' + esc(title) + '">' + inner + '</a>';
    }
    return '<span class="' + cls + '" title="' + esc(title) + '">' + inner + '</span>';
  }
  function rmPrTags(prs) {
    /* linkedPrs 는 오래된 것 → 최신 차례 — 최신 PR 네 개를 앞에 보여 줍니다 */
    var list = (prs || []).filter(function (p) { return p && p.number; }).slice(-4).reverse();
    return list.length ? '<div class="rm-prs">' + list.map(rmPrTag).join('') + '</div>' : '';
  }

  function rmPrEditor(prs) {
    function stamp(label, value) {
      if (!value || isNaN(Date.parse(value))) return '';
      return '<small>' + label + ' ' + esc(new Date(value).toLocaleString('ko-KR')) + '</small>';
    }
    var limit = 12; // scripts/rooms.py MAX_LINKED_PRS
    var count = (prs || []).length;
    var hint = '';
    if (count >= limit - 2) {
      hint = 'PR ' + count + '/' + limit + '개 ';
      if (count < limit) hint += '연결됨 · ' + (limit - count) + '자리 남음';
      else if (prs.every(function (p) { return p && p.manual; })) {
        hint += '가득 참 — 새로 연결하려면 직접 연결한 PR을 먼저 해제해 주세요';
      } else hint += '가득 참 — 새로 연결하면 가장 오래된 자동 연결이 교체됩니다';
    }
    return '<div class="rm-pr-editor"><div><input id="rm-pr-input" aria-label="PR 번호 또는 URL" placeholder="Jin PR 번호 또는 GitHub PR URL">' +
      '<button class="btn btn-sm" data-ract="link_pr">연결</button></div>' +
      (hint ? '<small role="status">' + hint + '</small>' : '') +
      (prs || []).slice().reverse().map(function (p) {
        return '<div>' + esc(p.repo || '저장소 미상') +
          '<span class="rm-pr-src' + (p.manual ? ' is-manual' : '') + '">' + (p.manual ? '직접 연결' : '자동') + '</span>' +
          rmPrTag(p) +
          stamp('병합', p.mergedAt) + stamp('확인', p.observedAt) +
          '<button class="btn btn-sm btn-ghost" data-ract="unlink_pr" data-repo="' + esc(p.repo || '') +
          '" data-number="' + esc(p.number) + '" aria-label="PR #' + esc(p.number) + ' 연결 해제">해제</button></div>';
      }).join('') + '</div>';
  }

  function rmFetch(full) {
    if (BK.state !== 'server' || RM.loading) return Promise.resolve();
    RM.loading = true;
    return bkJson('/api/rooms', { timeout: 8000 }).then(function (doc) {
      if (!doc.ok) throw new Error(doc.message || 'rooms');
      RM.loaded = true; RM.err = '';
      RM.agents = doc.agents || []; RM.defaultSteps = doc.defaultSteps || [];
      RM.rooms = doc.rooms || []; RM.cards = doc.cards || [];
      RM.pending = doc.pendingApprovals || 0; RM.waiting = doc.waiting || 0;
      RM.auto = doc.auto || null;
      if (!RM.sel && RM.rooms.length) RM.sel = RM.rooms[0].id;
      if (RM.sel && full !== false) {
        return bkJson('/api/rooms/' + encodeURIComponent(RM.sel), { timeout: 8000 }).then(function (d) {
          RM.detail = d.ok ? d.room : null;
          if (!d.ok) RM.sel = '';
        });
      }
    }).catch(function (e) {
      RM.err = '작업방을 불러오지 못했어요 (' + (e && e.message ? e.message : '연결') + ')';
    }).then(function () {
      RM.loading = false;
      rmBadge();
    });
  }

  function rmBadge() {
    ['nav-badge-rooms', 'tab-badge-rooms'].forEach(function (id) {
      var b = el(id);
      if (b) b.textContent = RM.pending ? String(RM.pending) : '';
    });
  }

  function rmTyping() {
    var a = document.activeElement;
    var box = el('rm-composer');
    var pr = el('rm-pr-input');
    /* PR 입력칸은 지금 포커스가 있을 때만 보류합니다 — 값이 남아 있어도 폴링이 멈추지 않게 */
    return !!((box && box.value) || (pr && pr === a) || (a && a.closest && a.closest('.rm-view') && /INPUT|TEXTAREA|SELECT/.test(a.tagName)));
  }

  function rmRefresh(force) {
    return rmFetch().then(function () {
      if (ui.tab === 'rooms' && (force || (sheet.hidden && !rmTyping()))) render();
    });
  }

  function rmPost(path, body, okMsg) {
    if (BK.state !== 'server') { toast('PC 의 Jin 서버에서만 바꿀 수 있어요', 'alert'); return Promise.resolve(null); }
    return bkJson(path, { method: 'POST', body: JSON.stringify(body || {}),
      timeout: body && body.attachments && body.attachments.length ? 330000 : 8000 }).then(function (doc) {
      if (!doc.ok) { toast(doc.message || '처리하지 못했어요', 'alert'); return null; }
      if (doc.room) { RM.sel = doc.room.id; RM.detail = doc.room; }
      if (okMsg) toast(okMsg);
      return rmRefresh(true).then(function () { return doc; });
    }).catch(function () { toast('Jin 서버에 닿지 못했어요', 'alert'); return null; });
  }

  function rmStartPolling() {
    if (RM.timer) return;
    RM.timer = window.setInterval(function () {
      if (ui.tab !== 'rooms' || BK.state !== 'server' || document.hidden) return;
      rmRefresh(false);
    }, 6000);
  }

  function roomsAfterRender() {
    if (BK.state === 'server') {
      rmStartPolling();
      if (!RM.loaded && !RM.loading) rmRefresh(true);
    }
    var q = el('rm-search');
    if (q && RM.q && document.activeElement !== q && RM.focusSearch) {
      q.focus(); q.setSelectionRange(q.value.length, q.value.length); RM.focusSearch = false;
    }
  }

  function viewRooms() {
    var head = '<div class="rm-top">' +
      '<div class="rm-seg" role="tablist">' +
      '<button class="' + (RM.mode === 'rooms' ? 'on' : '') + '" data-ract="mode" data-v="rooms">' + icon('comment') + '작업방</button>' +
      '<button class="' + (RM.mode === 'kanban' ? 'on' : '') + '" data-ract="mode" data-v="kanban">' + icon('list') + '칸반 보드</button>' +
      '</div><div class="rm-top-act">' +
      (RM.mode === 'kanban' ? '<button class="btn btn-sm btn-ghost" data-ract="card-new">' + icon('plus') + '새 카드</button>' : '') +
      '<button class="btn btn-sm btn-ghost" data-ract="tg-open">' + icon('phone') + '텔레그램</button>' +
      '<button class="btn btn-sm btn-ghost" data-ract="dp-open">' + icon('mobile') + '휴대폰 공기계</button>' +
      '<button class="btn btn-sm btn-primary" data-ract="room-new">' + icon('plus') + '새 작업방</button></div></div>';
    if (BK.state !== 'server') {
      return '<div class="rm-view">' + head + '<div class="card empty-state">' + icon('shield') +
        '<b>작업방은 이 PC 의 Jin 서버에서 열려요</b><span>start_jin.bat 으로 켠 화면(127.0.0.1:8765)에서 쓸 수 있어요. ' +
        '요청 · 답 글은 이 PC 의 data/rooms.json · data/rooms-inbox 에만 남고 깃허브에 올라가지 않아요.</span></div></div>';
    }
    if (!RM.loaded) {
      return '<div class="rm-view">' + head + '<div class="card empty-state">' + esc(RM.err || '작업방을 불러오는 중…') + '</div></div>';
    }
    return '<div class="rm-view">' + head + (RM.err ? '<div class="rm-err">' + esc(RM.err) + '</div>' : '') +
      (RM.mode === 'kanban' ? rmKanban() : rmRoomsPane()) + '</div>';
  }

  function rmRoomsPane() {
    var list = RM.rooms.length ? RM.rooms.map(function (r) {
      var st = r.steps && r.current ? r.steps[r.current - 1] : null;
      return '<div class="rm-item' + (r.id === RM.sel ? ' on' : '') + '"><button class="rm-item-open" data-ract="room-open" data-id="' + esc(r.id) + '">' +
        '<span class="rm-item-t">' + esc(r.title) + '</span>' +
        '<span class="rm-item-m">' + rmChip(r.statusLabel) + (st ? '<em>' + esc(st.agentName) + ' · ' + esc(st.name) + '</em>' : '') +
        '</span></button>' + rmPrTags(r.linkedPrs) + '</div>';
    }).join('') : '<div class="empty-line">아직 작업방이 없어요. 오른쪽 위 [새 작업방] 으로 시작해요.</div>';
    var r = RM.detail && RM.detail.id === RM.sel ? RM.detail : null;
    return '<div class="rm-grid"><aside class="rm-list card"><div class="rm-h">최근 작업방</div>' + list + '</aside>' +
      (r ? rmRoomMain(r) + rmRoomSide(r)
         : '<section class="rm-main card empty-state">' + icon('comment') + '<b>작업방을 고르거나 새로 만들어요</b>' +
           '<span>요청 하나를 클로드 → 코덱스 → 피클이 단계마다 넘겨받고, 단계마다 대표님이 승인해요.</span></section>') +
      '</div>';
  }

  function rmRoomMain(r) {
    var flow = r.steps.map(function (s, i) {
      return (i ? '<span class="rm-arrow" aria-hidden="true"></span>' : '') +
        '<div class="rm-node rm-node-' + esc(s.status) + (r.current === s.no ? ' cur' : '') + '">' +
        rmAvatar(s.agent, 'lg') + '<b>' + esc(s.agentName) + '</b><small>' + esc(s.name) + '</small>' + rmChip(s.label) + '</div>';
    }).join('');
    var body;
    if (RM.pane === 'outputs') {
      body = r.outputs && r.outputs.length ? r.outputs.slice().reverse().map(function (o) {
        return '<details class="rm-out"' + (o.final ? ' open' : '') + '><summary>' + rmAvatar(o.agent) +
          '<b>' + o.step + '. ' + esc(o.stepName) + '</b><em>' + esc(rmAgent(o.agent).name) + ' · ' + esc(RM_VIA[o.via] || o.via) +
          ' · ' + esc(rmTime(o.at)) + '</em>' + (o.final ? '<span class="rm-chip rm-done">최종</span>' : '') +
          '</summary><pre class="rm-pre">' + esc(o.text) + '</pre></details>';
      }).join('') : '<div class="empty-line">아직 받은 결과물이 없어요.</div>';
    } else if (RM.pane === 'activity') {
      body = (r.activity || []).slice().reverse().map(function (a) {
        return '<div class="rm-act"><time>' + esc(rmTime(a.at)) + '</time><span>' + esc(a.text) + '</span></div>';
      }).join('') || '<div class="empty-line">기록이 없어요.</div>';
    } else {
      body = (r.messages || []).map(function (m) {
        var mine = m.from === '관리자';
        var to = rmAgent(m.to).name || m.to;
        return '<div class="rm-msg' + (mine ? ' mine' : '') + '"><div class="rm-msg-h"><b>' + esc(m.from) + '</b> → ' + esc(to) +
          (m.kind === 'revise' ? ' <span class="rm-chip rm-wait">수정 요청</span>' : '') +
          '<time>' + esc(rmTime(m.at)) + '</time></div><div class="rm-msg-b">' + esc(rmClip(m.text, 1500)) + '</div></div>';
      }).join('') || '<div class="empty-line">대화가 없어요.</div>';
    }
    var cur = r.current ? r.steps[r.current - 1] : null;
    var canRevise = cur && (cur.status === 'waiting' || cur.status === 'review') && (r.status === 'running' || r.status === 'paused');
    var runBtn = r.status === 'running'
      ? '<button class="btn btn-sm btn-ghost" data-ract="room-state" data-v="pause">' + icon('pause') + '일시 정지</button>'
      : (r.status === 'paused' ? '<button class="btn btn-sm btn-ghost" data-ract="room-state" data-v="resume">' + icon('play') + '다시 시작</button>' : '');
    if (r.status === 'stopped') {
      runBtn = '<button class="btn btn-sm btn-ghost" data-ract="room-state" data-v="reopen">' + icon('play') + '다시 열기</button>';
    }
    var wait = r.driveWait;
    var waitText = wait ? (wait.minutes == null ? '전송 대기' : '넘긴 지 ' + wait.minutes + '분') +
      ' · 마지막 드라이브 확인 ' + (wait.lastAt ? rmTime(wait.lastAt) : '전') : '';
    return '<section class="rm-main card">' +
      '<div class="rm-main-h"><div><h2>' + esc(r.title) + '</h2>' + rmChip(r.statusLabel) + '</div>' + runBtn + '</div>' +
      (waitText ? '<p class="rm-auto">' + esc(waitText) + '</p>' : '') +
      rmPrEditor(r.linkedPrs) +
      '<div class="rm-flow">' + flow + '</div>' +
      '<div class="rm-tabs">' +
      '<button class="' + (RM.pane === 'chat' ? 'on' : '') + '" data-ract="pane" data-v="chat">팀 대화</button>' +
      '<button class="' + (RM.pane === 'outputs' ? 'on' : '') + '" data-ract="pane" data-v="outputs">결과물 <em>' + (r.outputs || []).length + '</em></button>' +
      '<button class="' + (RM.pane === 'activity' ? 'on' : '') + '" data-ract="pane" data-v="activity">활동 기록</button></div>' +
      '<div class="rm-body">' + body + '</div>' +
      '<form class="rm-compose" data-rform="revise"><span class="rm-to">@' + esc(cur ? cur.agentName : '-') + '</span>' +
      '<input id="rm-composer" maxlength="4000" autocomplete="off" placeholder="' +
      (canRevise ? '담당자에게 수정할 내용을 입력하세요' : '지금은 수정 요청을 보낼 단계가 없어요') + '"' + (canRevise ? '' : ' disabled') + '>' +
      '<button class="btn btn-sm btn-primary" type="submit"' + (canRevise ? '' : ' disabled') + ' aria-label="보내기">' + icon('send') + '</button></form>' +
      '</section>';
  }

  /* 자동 실행 — 이 단계를 Jin 이 직접 부르는지, 아니면 왜 기다리는지 한 줄로 알려 줍니다.
     실행은 서버(scripts/rooms_runner.py)가 하고, 화면은 상태를 보여 주고 [다시 실행] 만 보냅니다. */
  function rmAutoLine(r, cur) {
    if (!r.autoRun) return '';
    var ag = rmAgent(cur.agent);
    if (!ag.cli) return '<p class="rm-auto">' + esc(ag.name) + ' 단계는 자동 실행이 없어요. 답을 받아 등록해 주세요.</p>';
    var a = RM.auto || {};
    var st = cur.auto || {};
    if (a.busy && a.busy.room === r.id && a.busy.step === cur.no && a.busy.heavyWait) {
      return '<p class="rm-auto">' + esc(a.busy.heavyWait) + '</p>';
    }
    if (st.state === 'running') {
      return '<p class="rm-auto rm-auto-live">' + icon('play') + 'Jin 이 ' + esc(josa(ag.name, '을', '를')) + ' 직접 실행하고 있어요. 답이 오면 바로 반영해요.</p>';
    }
    if (st.state === 'failed' || st.state === 'wait_timeout') {
      return '<p class="rm-warn"><b>자동 실행을 못 했어요.</b> ' + esc(st.note || '이유를 받지 못했어요') + '</p>' +
        '<button class="btn btn-sm btn-primary rm-wide" data-ract="auto-run">' + icon('play') + '다시 실행</button>';
    }
    if (st.state === 'held') return '<p class="rm-auto">일시 정지 중에 받은 답을 두었어요. 다시 시작하면 반영해요.</p>';
    if (r.status === 'paused') return '<p class="rm-auto">일시 정지 중이라 자동 실행도 쉬어요.</p>';
    if (!a.available) return '<p class="rm-warn">자동 실행이 꺼진 채로 서버가 떠 있어요. Jin 을 평소대로 다시 켜 주세요.</p>';
    if (!a.allowed) return '<p class="rm-warn">설정의 <b>실제 AI 실행 허용</b> 이 꺼져 있어서 기다리고 있어요. 켜면 바로 실행해요.</p>';
    if (a.busy && a.busy.room !== r.id) return '<p class="rm-auto">다른 작업방 단계를 실행하고 있어요. 끝나면 이 단계를 실행해요.</p>';
    return '<p class="rm-auto">곧 Jin 이 ' + esc(josa(ag.name, '을', '를')) + ' 직접 실행해요.</p>';
  }

  function rmRoomSide(r) {
    var cur = r.current ? r.steps[r.current - 1] : null;
    var box = '';
    var live = r.status === 'running' || r.status === 'paused';
    if (r.waiting && cur) {
      var ag = rmAgent(cur.agent);
      box = '<div class="rm-box rm-box-wait"><div class="rm-box-h">' + icon('comment') + esc(ag.name) + ' 응답 대기</div>' +
        rmAutoLine(r, cur) +
        '<p>수신함에 요청을 준비했어요. 담당 에이전트가 파일이나 MCP 로 답하면 자동으로 반영해요.' +
        (r.status === 'paused' ? ' (일시 정지 중이라 답은 다시 시작할 때 반영돼요)' : '') + '</p>' +
        '<button class="btn btn-sm btn-primary rm-wide" data-ract="answer-open">' + icon('edit') + '요청 확인 · 답변 등록</button>' +
        '<button class="btn btn-sm btn-ghost rm-wide" data-ract="copy-open">' + icon('copy') + (ag.open ? '복사하고 앱 열기' : '요청 복사') + '</button>' +
        '<small class="rm-where">' + esc(ag.where || '') + '</small></div>';
    } else if (r.needsApproval && cur) {
      box = '<div class="rm-box rm-box-review"><div class="rm-box-h">' + icon('approve') + esc(cur.agentName) + ' 결과 승인 대기</div>' +
        '<p>' + esc(cur.name) + ' 결과를 확인하고 승인하면 다음 단계로 넘어가요.</p>' +
        '<button class="btn btn-sm btn-primary rm-wide" data-ract="approve">' + icon('check') + '승인 · 다음 단계</button>' +
        '<button class="btn btn-sm btn-ghost rm-wide" data-ract="pane" data-v="outputs">' + icon('eye') + '결과물 보기</button></div>';
    } else if (r.status === 'done') {
      box = '<div class="rm-box rm-box-done"><div class="rm-box-h">' + icon('check') + '모든 단계 완료</div><p>최종 결과는 결과물 탭에 있어요.</p></div>';
    }
    var steps = r.steps.map(function (s) {
      return '<li class="rm-step rm-step-' + esc(s.status) + '"><span class="rm-step-dot"></span><b>' + esc(s.name) + '</b>' +
        '<em>' + esc(s.agentName) + '</em>' + rmChip(s.label) + '</li>';
    }).join('');
    var done = r.steps.filter(function (s) { return s.status === 'done'; }).length;
    var stop = (r.status === 'running' || r.status === 'paused')
      ? '<button class="rm-stop" data-ract="room-stop">' + icon('x') + (RM.armStop && RM.armStop > Date.now() ? '한 번 더 누르면 중단해요' : '작업 중단') + '</button>' : '';
    return '<aside class="rm-side card"><div class="rm-h">작업 관리</div>' + box +
      (r.attachments && r.attachments.length ? '<b>첨부 자료</b>' + r.attachments.map(function (a) {
        return '<p class="rm-help rm-file">' + rmFileLabel(a) + '</p>';
      }).join('') : '') +
      '<div class="rm-steps-h"><b>작업 단계</b><em>' + done + ' / ' + r.steps.length + '</em></div><ol class="rm-steps">' + steps + '</ol>' +
      '<dl class="rm-kv"><dt>승인 방식</dt><dd>' + (r.approval === 'auto' ? '자동 진행' : '단계마다 승인') + '</dd>' +
      '<dt>전달 방식</dt><dd>파일 · MCP</dd>' +
      '<dt>자동 실행</dt><dd>' + (r.autoRun ? '켜짐' : '꺼짐') +
      (live ? ' <button class="rm-mini" data-ract="auto-toggle">' + (r.autoRun ? '끄기' : '켜기') + '</button>' : '') + '</dd></dl>' +
      '<button class="btn btn-sm btn-ghost rm-wide" data-ract="inbox">' + icon('inbox') + '수신함 열기</button>' + stop + '</aside>';
  }

  function rmKanban() {
    var q = RM.q.trim().toLowerCase();
    var cards = RM.cards.filter(function (c) {
      if (RM.external && !c.external) return false;
      if (!q) return true;
      return (c.title + ' ' + (c.desc || '') + ' ' + (c.channel || '')).toLowerCase().indexOf(q) >= 0;
    });
    var cols = RM_COLS.map(function (col) {
      var mine = cards.filter(function (c) { return c.column === col.id; });
      return '<div class="kb-col" data-col="' + col.id + '"><div class="kb-col-h">' + icon(col.icon) + '<b>' + col.label + '</b><em>' + mine.length + '</em>' +
        '<button class="kb-add" data-ract="card-new" data-col="' + col.id + '" aria-label="' + col.label + ' 에 카드 추가">' + icon('plus') + '</button></div>' +
        (mine.map(rmCard).join('') || '<div class="kb-empty">비어 있어요</div>') + '</div>';
    }).join('');
    return '<div class="kb-bar"><span class="kb-note">' + icon('alert') + '직접 관리하는 카드는 끌어서 옮겨요. 작업방과 연결된 카드는 진행 상태를 따라가요.</span>' +
      '<label class="kb-ext"><input type="checkbox" data-rchange="external"' + (RM.external ? ' checked' : '') + '> 외부 요청만</label>' +
      '<label class="kb-search">' + icon('search') + '<input id="rm-search" data-rinput="search" placeholder="업무 검색" value="' + esc(RM.q) + '"></label></div>' +
      '<div class="kb-board">' + cols + '</div>';
  }

  function rmCard(c) {
    var room = c.linked ? '<div class="kb-foot">' + rmAvatar(rmCardAgent(c)) + '<b>' + esc(c.roomAgent || '') + '</b>' + rmChip(c.roomStatus || '') + '</div>'
      : '<div class="kb-foot kb-link">' + icon('branch') + '작업방 연결</div>';
    return '<div class="kb-card" draggable="' + (c.linked ? 'false' : 'true') + '" data-ract="card-open" data-id="' + esc(c.id) + '">' +
      '<div class="kb-card-h"><span class="kb-pri kb-pri-' + esc(c.priority) + '">' + icon('flag') + esc(RM_PRI[c.priority] || c.priority) + '</span>' +
      (c.external ? '<span class="kb-ext-tag">외부</span>' : '') + '</div>' +
      '<b class="kb-title">' + esc(c.title) + '</b>' + (c.desc ? '<p class="kb-desc">' + esc(c.desc) + '</p>' : '') +
      rmPrTags(rmCardPrs(c)) +
      (c.channel ? '<div class="kb-meta">' + icon('inbox') + esc(c.channel) + '</div>' : '') +
      (c.due ? '<div class="kb-meta">' + icon('cal') + esc(c.due) + '</div>' : '') + room + '</div>';
  }
  function rmCardAgent(c) {
    var r = RM.rooms.filter(function (x) { return x.id === c.roomId; })[0];
    if (!r || !r.steps) return 'claude';
    var s = r.current ? r.steps[r.current - 1] : r.steps[r.steps.length - 1];
    return s ? s.agent : 'claude';
  }
  function rmCardPrs(c) {
    var r = c.linked ? RM.rooms.filter(function (x) { return x.id === c.roomId; })[0] : null;
    return r && r.linkedPrs ? r.linkedPrs : [];
  }

  /* ── 작업방 시트 ── */
  function rmAgentOptions(sel, allowNone) {
    return (allowNone ? '<option value="">— 이 단계 빼기 —</option>' : '') + RM.agents.map(function (a) {
      return '<option value="' + esc(a.id) + '"' + (a.id === sel ? ' selected' : '') + '>' + esc(a.name) + ' · ' + esc(a.where) + '</option>';
    }).join('');
  }

  function rmFileLabel(a) {
    return esc(a.name) + ' · ' + a.chars.toLocaleString('ko-KR') + '자' + (a.truncated ? ' · 뒤는 잘림' : '');
  }

  function rmAttachSetup() {
    var box = el('rm-files'), input = el('rm-path'), check = el('rm-check'), note = el('rm-file-note');
    var list = el('rm-file-list'), roots = el('rm-roots'), save = el('rm-save-roots');
    var files = box.attachments = [], status = {}, busy = false;
    function update(message) {
      var why = !status.ready ? status.reason || '마크잇다운 확인 중…'
        : !status.attachRoots.length ? '아래에서 첨부 허용 폴더를 먼저 설정하세요.'
        : files.length >= 5 ? '최대 5개까지 첨부할 수 있어요.' : '';
      input.disabled = check.disabled = busy || !!why;
      save.disabled = busy || !status.ok;
      note.textContent = message || why || 'PDF · DOCX · XLSX · PPTX · CSV · TXT · MD  |  파일당 25MB · 최대 5개';
    }
    function draw() {
      list.innerHTML = files.map(function (a, i) {
        return '<article><div class="rm-file-row"><b>' + rmFileLabel(a) + '</b>' +
          '<button class="rm-mini" data-remove="' + i + '">빼기</button></div>' +
          '<pre class="rm-pre">' + esc(a.preview || '추출된 글이 없어요.') + '</pre></article>';
      }).join('');
      update();
    }
    list.onclick = function (event) {
      var index = event.target.getAttribute('data-remove');
      if (index !== null) { files.splice(Number(index), 1); draw(); }
    };
    function post(url, data, done) {
      busy = box.busy = true;
      update(url === '/api/convert' ? '글로 바꾸는 중…' : '저장 중…');
      bkJson(url, { method: 'POST', body: JSON.stringify(data), timeout: 70000 }).then(function (doc) {
        busy = box.busy = false;
        if (!doc.ok) return update(doc.message);
        done(doc);
        draw();
      }).catch(function () { busy = box.busy = false; update('첨부 요청을 완료하지 못했어요.'); });
    }
    check.onclick = function () {
      var path = input.value.trim().replace(/^"(.*)"$/, '$1');
      if (!path) return update('파일 경로를 붙여넣으세요.');
      if (files.some(function (a) { return a.path === path; })) return update('이미 첨부한 파일이에요.');
      post('/api/convert', { path: path }, function (doc) {
        doc.path = path;
        files.push(doc);
        input.value = '';
      });
    };
    save.onclick = function () {
      var paths = roots.value.split(/\r?\n/).map(function (s) { return s.trim(); }).filter(Boolean);
      post('/api/convert/settings', { attachRoots: paths }, function (doc) {
        status.attachRoots = doc.attachRoots;
        roots.value = doc.attachRoots.join('\n');
        roots.parentNode.open = false;
      });
    };
    update();
    bkJson('/api/convert/status', { timeout: 35000 }).then(function (doc) {
      status = doc;
      roots.value = (doc.attachRoots || []).join('\n');
      update(doc.message);
    }).catch(function () { update('마크잇다운 상태를 확인하지 못했어요.'); });
  }

  function rmOpenNewRoom(card) {
    var autoOk = !!(RM.auto && RM.auto.available && RM.auto.allowed);
    var steps = (RM.defaultSteps.length ? RM.defaultSteps : [{ name: '기획', agent: 'claude' }]).slice();
    while (steps.length < 4) steps.push({ name: '', agent: '' });
    var rows = steps.map(function (s, i) {
      return '<div class="rm-row"><span class="rm-row-n">' + (i + 1) + '</span><input class="rm-in" data-step-name="' + i + '" maxlength="40" value="' + esc(s.name) + '" placeholder="단계 이름">' +
        '<select class="rm-in" data-step-agent="' + i + '">' + rmAgentOptions(s.agent, i > 0) + '</select></div>';
    }).join('');
    openSheet(card ? '카드로 작업방 만들기' : '새 작업방',
      (card ? '<p class="rm-help">카드 「' + esc(card.title) + '」 를 작업방에 연결해요. 카드는 방 진행 상태를 따라가요.</p>'
        : '<label class="rm-lab">제목<input id="rm-new-title" class="rm-in" maxlength="120" placeholder="예: 파트너 안내문 초안"></label>' +
          '<label class="rm-lab">요청 내용<textarea id="rm-new-req" class="rm-in" rows="4" placeholder="첫 담당자에게 보낼 요청을 적어요"></textarea></label>') +
      '<section id="rm-files" class="rm-file"><label class="rm-lab" for="rm-path">첨부(파일 경로 붙여넣기)</label>' +
      '<div class="rm-file-row"><input id="rm-path" class="rm-in" placeholder="이 PC의 파일 경로" disabled>' +
      '<button id="rm-check" class="btn btn-sm" disabled>확인</button></div>' +
      '<p class="rm-help" id="rm-file-note" role="status"></p><div id="rm-file-list"></div>' +
      '<details class="rm-help"><summary>첨부 허용 폴더 설정</summary>' +
      '<textarea class="rm-in" id="rm-roots" aria-label="허용 폴더" placeholder="한 줄에 한 폴더씩 최대 10개 · 비우면 첨부 꺼짐"></textarea>' +
      '<button class="btn btn-sm" id="rm-save-roots" disabled>폴더 저장</button></details></section>' +
      '<div class="rm-lab">단계와 담당 에이전트</div>' + rows +
      '<p class="rm-help">피클은 한 앱에 피클 ID 하나만 로그인돼요. 피클2~4 는 휴대폰 등 다른 기기의 다른 ID 로 답을 받아 등록해요. 다츠1~3 은 코덱스1~3 앱의 ‘다츠’ 대화방이에요.</p>' +
      '<div class="rm-lab">승인 방식</div><label class="rm-radio"><input type="radio" name="rm-appr" value="each" checked> 단계마다 승인 (권장)</label>' +
      '<label class="rm-radio"><input type="radio" name="rm-appr" value="auto"> 자동 진행 — 답이 오면 바로 다음 단계</label>' +
      '<div class="rm-lab">자동 실행</div><label class="rm-radio"><input type="checkbox" id="rm-new-auto"' + (autoOk ? ' checked' : '') + '> ' +
      '클로드 · 코덱스 · 뮤즈 단계를 직접 실행 — 뮤즈는 요금이 발생할 수 있어요</label>' +
      '<p class="rm-help">' + (autoOk
        ? '이 PC 에 로그인된 claude · codex · muse 를 Jin 이 한 번에 하나씩 불러서 답을 받아 와요. 피클 · 다츠 단계는 지금처럼 답을 받아 등록해요.'
        : '지금은 설정의 「실제 AI 실행 허용」 이 꺼져 있어요. 여기서 켜 두어도 그 스위치를 켜기 전에는 실행하지 않고 기다려요.') + '</p>' +
      (card ? '' : '<label class="rm-radio"><input type="checkbox" id="rm-new-card" checked> 칸반 카드도 만들기</label>'),
      '<button class="btn btn-ghost" data-ract="sheet-close">닫기</button>' +
      '<button class="btn btn-primary" data-ract="room-create"' + (card ? ' data-card="' + esc(card.id) + '"' : '') + '>' + icon('play') + '만들고 시작</button>',
      { kicker: '작업방', wide: true });
    rmAttachSetup();
  }

  function rmCollectSteps() {
    var out = [];
    for (var i = 0; i < 8; i++) {
      var n = document.querySelector('[data-step-name="' + i + '"]');
      var a = document.querySelector('[data-step-agent="' + i + '"]');
      if (!n || !a) break;
      if (!a.value) continue;
      out.push({ name: n.value.trim() || '작업', agent: a.value });   // '단계 1' 은 '1단계 단계 1' 처럼 겹쳐 보입니다
    }
    return out;
  }

  function rmOpenAnswer() {
    var r = RM.detail;
    if (!r || !r.waiting) return;
    var cur = r.steps[r.current - 1];
    openSheet(cur.agentName + ' · ' + cur.name + ' 답변 등록',
      '<div class="rm-lab">수신함 요청 <small>' + esc(r.answerFile || '') + ' 에 답을 써도 돼요</small></div>' +
      '<pre class="rm-pre rm-req">' + esc(r.currentRequest || '') + '</pre>' +
      '<label class="rm-lab">받은 답 (마크다운)<textarea id="rm-answer" class="rm-in" rows="9" placeholder="담당 에이전트가 준 답을 붙여 넣어요"></textarea></label>',
      '<button class="btn btn-ghost" data-ract="copy-open">' + icon('copy') + '요청 복사</button>' +
      '<button class="btn btn-primary" data-ract="answer-save">' + icon('check') + '답변 등록</button>',
      { kicker: '작업방 ' + r.id, wide: true });
  }

  function rmOpenCard(c, col) {
    var editing = !!c;
    c = c || { title: '', desc: '', priority: 'normal', column: col || 'todo', channel: '', due: '', external: false };
    var pri = ['low', 'normal', 'high', 'urgent'].map(function (p) {
      return '<option value="' + p + '"' + (c.priority === p ? ' selected' : '') + '>' + RM_PRI[p] + '</option>';
    }).join('');
    var cols = RM_COLS.map(function (x) {
      return '<option value="' + x.id + '"' + (c.column === x.id ? ' selected' : '') + '>' + x.label + '</option>';
    }).join('');
    openSheet(editing ? '카드' : '새 카드',
      '<label class="rm-lab">제목<input id="kb-title" class="rm-in" maxlength="120" value="' + esc(c.title) + '"></label>' +
      '<label class="rm-lab">설명<textarea id="kb-desc" class="rm-in" rows="3">' + esc(c.desc || '') + '</textarea></label>' +
      '<div class="rm-row2"><label class="rm-lab">중요도<select id="kb-pri" class="rm-in">' + pri + '</select></label>' +
      '<label class="rm-lab">칸<select id="kb-col" class="rm-in"' + (c.linked ? ' disabled' : '') + '>' + cols + '</select></label></div>' +
      '<div class="rm-row2"><label class="rm-lab">채널<input id="kb-ch" class="rm-in" maxlength="40" value="' + esc(c.channel || '') + '" placeholder="예: 콘텐츠 캘린더"></label>' +
      '<label class="rm-lab">마감일<input id="kb-due" class="rm-in" type="date" value="' + esc(c.due || '') + '"></label></div>' +
      '<label class="rm-radio"><input type="checkbox" id="kb-ext"' + (c.external ? ' checked' : '') + '> 외부 요청</label>' +
      (c.linked ? '<p class="rm-help">작업방과 연결된 카드라 칸은 방 진행 상태를 따라가요.</p>' : ''),
      '<button class="btn btn-ghost" data-ract="sheet-close">닫기</button>' +
      (editing && !c.linked ? '<button class="btn btn-ghost" data-ract="card-room" data-id="' + esc(c.id) + '">' + icon('branch') + '작업방 연결</button>' : '') +
      (editing && c.linked ? '<button class="btn btn-ghost" data-ract="room-open" data-id="' + esc(c.roomId) + '">' + icon('comment') + '작업방 열기</button>' : '') +
      '<button class="btn btn-primary" data-ract="card-save"' + (editing ? ' data-id="' + esc(c.id) + '"' : '') + '>' + icon('check') + '저장</button>',
      { kicker: '칸반 보드' });
  }

  function rmCopy(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return rmCopyOld(text); });
    }
    return Promise.resolve(rmCopyOld(text));
  }
  function rmCopyOld(text) {
    var ta = document.createElement('textarea');
    ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }

  function rmVal(id) { var x = el(id); return x ? x.value : ''; }

  function rmOpenRoom(id) {
    if (!id) return;
    RM.sel = id; RM.mode = 'rooms'; RM.pane = 'chat'; RM.armStop = 0;
    if (!sheet.hidden) closeSheet();
    if (ui.tab !== 'rooms') go('rooms');
    rmRefresh(true);
  }

  function rmLinkPr() {
    var r = RM.detail;
    if (!r) return;
    var pr = rmVal('rm-pr-input').trim();
    if (!pr) { toast('PR 번호나 주소를 입력해 주세요', 'alert'); return; }
    rmPost('/api/rooms/' + encodeURIComponent(r.id) + '/link_pr', { pr: pr }, 'PR을 연결했어요');
  }

  function rmPrKey(e) {
    if (!e || e.key !== 'Enter' || !e.target || e.target.id !== 'rm-pr-input') return;
    e.preventDefault();
    rmLinkPr();
  }
  document.addEventListener('keydown', rmPrKey);

  document.addEventListener('click', function (e) {
    if (e.target.closest && e.target.closest('a.rm-pr')) return;
    var t = e.target.closest && e.target.closest('[data-ract]');
    if (!t) return;
    var act = t.getAttribute('data-ract');
    var id = t.getAttribute('data-id');
    var r = RM.detail;
    if (act === 'mode') { RM.mode = t.getAttribute('data-v'); render(); return; }
    if (act === 'pane') { RM.pane = t.getAttribute('data-v'); render(); return; }
    if (act === 'sheet-close') { closeSheet(); return; }
    if (act === 'room-open') { rmOpenRoom(id); return; }
    if (r && act === 'link_pr') { rmLinkPr(); return; }
    if (r && act === 'unlink_pr') {
      rmPost('/api/rooms/' + encodeURIComponent(r.id) + '/unlink_pr',
        { repo: t.getAttribute('data-repo'), number: Number(t.getAttribute('data-number')) }, 'PR 연결을 해제했어요');
      return;
    }
    if (act === 'room-new') { if (BK.state === 'server') rmOpenNewRoom(null); else toast('PC 의 Jin 서버에서만 만들 수 있어요', 'alert'); return; }
    if (act === 'room-create') {
      var cardId = t.getAttribute('data-card');
      var appr = document.querySelector('input[name="rm-appr"]:checked');
      var body = { steps: rmCollectSteps(), approval: appr ? appr.value : 'each',
        autoRun: !!(el('rm-new-auto') && el('rm-new-auto').checked) };
      if (!body.steps.length) { toast('단계를 하나 이상 골라 주세요', 'alert'); return; }
      var path = '/api/rooms';
      if (cardId) path = '/api/cards/' + encodeURIComponent(cardId) + '/room';
      else {
        body.title = rmVal('rm-new-title').trim();
        body.request = rmVal('rm-new-req');
        body.newCard = !!(el('rm-new-card') && el('rm-new-card').checked);
        if (!body.title) { toast('제목을 적어 주세요', 'alert'); return; }
      }
      var box = el('rm-files');
      if (box && box.busy) { toast('첨부 확인이 끝날 때까지 기다려 주세요', 'alert'); return; }
      if (box && box.attachments.length) body.attachments = box.attachments.map(function (a) { return { path: a.path }; });
      t.disabled = true;
      rmPost(path, body, '작업방을 만들고 첫 단계 요청을 수신함에 넣었어요').then(function (doc) {
        t.disabled = false;
        if (doc && t.isConnected) { closeSheet(); RM.mode = 'rooms'; RM.pane = 'chat'; render(); }
      });
      return;
    }
    if (act === 'answer-open') { rmOpenAnswer(); return; }
    if (act === 'answer-save') {
      var txt = rmVal('rm-answer');
      if (!txt.trim()) { toast('받은 답을 붙여 넣어 주세요', 'alert'); return; }
      rmPost('/api/rooms/' + encodeURIComponent(r.id) + '/answer', { text: txt, step: r.current },
        r.approval === 'auto' ? '답을 등록하고 다음 단계로 넘겼어요' : '답을 등록했어요 — 승인을 기다려요').then(function (doc) {
        if (doc) { closeSheet(); RM.pane = 'outputs'; render(); }
      });
      return;
    }
    if (act === 'copy-open') {
      if (!r || !r.waiting) return;
      var ag = rmAgent(r.steps[r.current - 1].agent);
      rmCopy(r.currentRequest || '').then(function (ok) {
        toast(ok ? (ag.open ? '요청을 복사했어요 — 피클 앱에 붙여 넣어 주세요' : '요청을 복사했어요 — ' + ag.name + ' 에 붙여 넣어 주세요') : '복사하지 못했어요', ok ? '' : 'alert');
        if (ok && ag.open) { var a = document.createElement('a'); a.href = ag.open; a.rel = 'noopener'; document.body.appendChild(a); a.click(); a.remove(); }
      });
      return;
    }
    if (act === 'approve') { rmPost('/api/rooms/' + encodeURIComponent(r.id) + '/approve', {}, '승인했어요 — 다음 단계 요청을 넣었어요'); return; }
    if (act === 'room-state') { rmPost('/api/rooms/' + encodeURIComponent(r.id) + '/' + t.getAttribute('data-v'), {}, ({ pause: '일시 정지했어요', resume: '다시 시작했어요', reopen: '다시 열었어요' })[t.getAttribute('data-v')]); return; }
    if (act === 'auto-run') { rmPost('/api/rooms/' + encodeURIComponent(r.id) + '/run', {}, '자동 실행을 다시 걸었어요'); return; }
    if (act === 'auto-toggle') {
      var autoOn = !r.autoRun;
      rmPost('/api/rooms/' + encodeURIComponent(r.id) + '/auto', { on: autoOn },
        autoOn ? '이 작업방의 자동 실행을 켰어요' : '이 작업방의 자동 실행을 껐어요');
      return;
    }
    if (act === 'room-stop') {
      if (!(RM.armStop && RM.armStop > Date.now())) {
        RM.armStop = Date.now() + 4000; render();
        window.setTimeout(function () { if (RM.armStop && RM.armStop <= Date.now()) { RM.armStop = 0; if (ui.tab === 'rooms') render(); } }, 4100);
        return;
      }
      RM.armStop = 0;
      rmPost('/api/rooms/' + encodeURIComponent(r.id) + '/stop', {}, '작업을 중단했어요 — 수신함 요청은 _지난요청 으로 옮겼어요');
      return;
    }
    if (act === 'inbox') {
      rmPost('/api/rooms/open-inbox', {}, '').then(function (doc) {
        if (doc) toast(doc.opened ? '수신함 폴더를 열었어요' : '수신함: ' + doc.inbox);
      });
      return;
    }
    if (act === 'card-new') { if (BK.state === 'server') rmOpenCard(null, t.getAttribute('data-col')); return; }
    if (act === 'card-open') {
      if (e.target.closest('a,button,select,input')) return;
      var c = RM.cards.filter(function (x) { return x.id === id; })[0];
      if (c) rmOpenCard(c); return;
    }
    if (act === 'card-save') {
      var cb = { title: rmVal('kb-title').trim(), desc: rmVal('kb-desc'), priority: rmVal('kb-pri'), channel: rmVal('kb-ch'),
        due: rmVal('kb-due'), external: !!(el('kb-ext') && el('kb-ext').checked) };
      if (el('kb-col') && !el('kb-col').disabled) cb.column = rmVal('kb-col');
      if (!cb.title) { toast('제목을 적어 주세요', 'alert'); return; }
      rmPost(id ? '/api/cards/' + encodeURIComponent(id) : '/api/cards', cb, '카드를 저장했어요').then(function (doc) {
        if (doc) { closeSheet(); render(); }
      });
      return;
    }
    if (act === 'card-room') {
      var cc = RM.cards.filter(function (x) { return x.id === id; })[0];
      if (cc) rmOpenNewRoom(cc);
      return;
    }
  });

  document.addEventListener('submit', function (e) {
    var f = e.target.closest && e.target.closest('[data-rform="revise"]');
    if (!f) return;
    e.preventDefault();
    var box = el('rm-composer');
    var txt = box ? box.value.trim() : '';
    if (!txt || !RM.detail) return;
    rmPost('/api/rooms/' + encodeURIComponent(RM.detail.id) + '/revise', { text: txt },
      '수정 요청을 넣었어요 — 같은 단계에 다시 요청했어요').then(function (doc) {
      if (doc && el('rm-composer')) { el('rm-composer').value = ''; render(); }
    });
  });

  document.addEventListener('change', function (e) {
    var t = e.target;
    if (t && t.getAttribute && t.getAttribute('data-rchange') === 'external') { RM.external = !!t.checked; render(); }
  });
  document.addEventListener('input', function (e) {
    var t = e.target;
    if (t && t.getAttribute && t.getAttribute('data-rinput') === 'search') { RM.q = t.value; RM.focusSearch = true; render(); }
  });

  /* 작업방 ↔ 텔레그램 — 여러 휴대폰 연결 (scripts/rooms_telegram.py) */
  function rmOpenTelegram(st) {
    if (!st) {
      bkJson('/api/telegram', { timeout: 8000 }).then(function (doc) {
        if (doc.ok) rmOpenTelegram(doc); else toast(doc.message || '텔레그램 설정을 읽지 못했어요', 'alert');
      }).catch(function () { toast('Jin 서버에 닿지 못했어요', 'alert'); });
      return;
    }
    var body = '';
    if (!st.configured) {
      body = '<p class="rm-help">휴대폰 여러 대에서 작업방 요청을 받고, 답 · 승인 · 수정 요청을 보낼 수 있어요. ' +
        'Jin 을 인터넷에 열지 않고, 이 PC 가 텔레그램에 묻기만 해요.</p>' +
        '<ol class="tg-steps"><li>휴대폰 텔레그램에서 <b>@BotFather</b> → <b>/newbot</b> → 봇 이름 · 아이디(…bot)를 정해요.</li>' +
        '<li>BotFather 가 준 <b>토큰</b>(숫자:글자)을 아래 칸에 붙여 넣어요. 토큰은 이 PC 의 data/telegram.json 에만 저장되고 화면 · 깃허브에 다시 나오지 않아요.</li></ol>' +
        '<label class="rm-lab">봇 토큰<input id="tg-token" class="rm-in" type="password" autocomplete="off" spellcheck="false" placeholder="123456789:AA…"></label>';
    } else {
      var chats = st.chats.length ? st.chats.map(function (c) {
        var boxes = st.agents.map(function (a) {
          return '<label class="tg-ag"><input type="checkbox" data-rchange="tg-agent" data-key="' + esc(c.key) + '" data-agent="' + esc(a.id) + '"' +
            (c.agents.indexOf(a.id) >= 0 ? ' checked' : '') + '>' + esc(a.name) + '</label>';
        }).join('');
        return '<div class="tg-chat"><div class="tg-chat-h"><b>' + esc(c.name) + '</b><em>' + esc(c.mask || c.key) + ' · ' + esc(rmTime(c.pairedAt)) + ' 연결</em>' +
          '<button class="rm-stop" data-ract="tg-remove" data-key="' + esc(c.key) + '">' + icon('x') + '연결 끊기</button></div>' +
          (c.sendError ? '<p class="tg-warn">' + esc(c.sendError) + ' 다른 휴대폰은 그대로 받아요.</p>' : '') +
          '<div class="tg-ags">' + boxes + '</div>' +
          '<label class="rm-radio"><input type="checkbox" data-rchange="tg-appr" data-key="' + esc(c.key) + '"' + (c.approvals ? ' checked' : '') + '> 승인 대기 알림 받기</label>' +
          '<label class="rm-radio"><input type="checkbox" data-rchange="tg-results" data-key="' + esc(c.key) + '"' + (c.results ? ' checked' : '') + '> 작업방 완료 알림 · 답 전체 받기 (/결과)</label>' +
          '<label class="rm-radio"><input type="checkbox" data-rchange="tg-create" data-key="' + esc(c.key) + '"' + (c.create ? ' checked' : '') + '> 이 휴대폰에서 새 작업방 만들기 (/새방 제목)</label>' +
          '<label class="rm-radio"><input type="checkbox" data-rchange="tg-create-auto" data-key="' + esc(c.key) + '"' + (c.createAuto ? ' checked' : '') + (c.create ? '' : ' disabled') + '> 자동 실행으로 만들기도 허용 (구독 사용량을 써요)</label></div>';
      }).join('') : '<div class="empty-line">아직 연결한 휴대폰이 없어요.</div>';
      var pair = st.pairing
        ? '<div class="tg-code"><span>그 휴대폰 텔레그램에서 <b>@' + esc(st.bot) + '</b> 을 열고 이 글을 보내요 (' + esc(rmTime(st.pairing.until).slice(-5)) + ' 까지)</span>' +
          '<code>/start ' + esc(st.pairing.code) + '</code></div>'
        : '';
      body = '<div class="tg-bot">' + icon('send') + '<b>@' + esc(st.bot || '?') + '</b> 연결됨' +
        (st.lastError ? '<span class="rm-chip rm-off">' + esc(st.lastError) + '</span>' : (st.lastOkAt ? '<span class="rm-chip rm-done">' + esc(rmTime(st.lastOkAt)) + ' 확인</span>' : '')) +
        '<button class="rm-stop" data-ract="tg-clear">봇 연결 끊기</button></div>' +
        '<div class="rm-lab">연결한 휴대폰 <small>휴대폰마다 받을 에이전트를 골라요 (예: 휴대폰 A = 피클2)</small></div>' + chats + pair +
        '<p class="rm-help">휴대폰에서: 요청 메시지에 \'답장\'으로 답 → [등록] · 승인 메시지 [승인] 또는 \'답장\'으로 수정 요청 · /목록 · /도움. ' +
        '완료 알림을 켠 휴대폰은 작업방이 끝나면 알림과 마지막 답 앞부분을 받고, /결과 r1 이나 [답 전체 받기]로 답 전체를 받아요. ' +
        '새 작업방 만들기를 켠 휴대폰은 /새방 제목(둘째 줄부터 요청 글)을 보내고 미리보기의 [만들기]를 눌러요. ' +
        '글은 텔레그램 서버를 거쳐요 — 요청에 고객 이름 · 동호수 · 전화번호를 넣지 마세요.</p>';
    }
    openSheet('텔레그램으로 휴대폰 연결', body,
      '<button class="btn btn-ghost" data-ract="sheet-close">닫기</button>' +
      (st.configured ? '<button class="btn btn-primary" data-ract="tg-pair">' + icon('phone') + '휴대폰 연결 코드 만들기</button>'
        : '<button class="btn btn-primary" data-ract="tg-token">' + icon('check') + '저장 · 확인</button>'),
      { kicker: '작업방 · 여러 휴대폰', wide: true });
  }

  function rmTelegram(body, okMsg) {
    return bkJson('/api/telegram', { method: 'POST', body: JSON.stringify(body), timeout: 20000 }).then(function (doc) {
      if (!doc.ok) { toast(doc.message || '처리하지 못했어요', 'alert'); return; }
      if (okMsg) toast(okMsg);
      rmOpenTelegram(doc);
    }).catch(function () { toast('Jin 서버에 닿지 못했어요', 'alert'); });
  }

  document.addEventListener('click', function (e) {
    var t = e.target.closest && e.target.closest('[data-ract^="tg-"]');
    if (!t) return;
    var act = t.getAttribute('data-ract');
    if (act === 'tg-open') { if (BK.state === 'server') rmOpenTelegram(null); else toast('PC 의 Jin 서버에서만 연결할 수 있어요', 'alert'); }
    else if (act === 'tg-token') {
      var v = (el('tg-token') && el('tg-token').value || '').trim();
      if (!v) { toast('토큰을 붙여 넣어 주세요', 'alert'); return; }
      rmTelegram({ action: 'token', token: v }, '봇을 연결했어요');
    }
    else if (act === 'tg-clear') { rmTelegram({ action: 'clear' }, '봇 연결을 끊었어요'); }
    else if (act === 'tg-pair') { rmTelegram({ action: 'pair' }, '연결 코드를 만들었어요 — 10분 동안 쓸 수 있어요'); }
    else if (act === 'tg-remove') { rmTelegram({ action: 'remove', key: t.getAttribute('data-key') }, '휴대폰 연결을 끊었어요'); }
  });

  document.addEventListener('change', function (e) {
    var t = e.target;
    var kind = t && t.getAttribute && t.getAttribute('data-rchange');
    if (kind !== 'tg-agent' && kind !== 'tg-appr' && kind !== 'tg-results' && kind !== 'tg-create' && kind !== 'tg-create-auto') return;
    var key = t.getAttribute('data-key');
    if (kind === 'tg-appr') { rmTelegram({ action: 'chat', key: key, approvals: !!t.checked }, ''); return; }
    if (kind === 'tg-results') {
      rmTelegram({ action: 'chat', key: key, results: !!t.checked }, t.checked ? '이 휴대폰으로 완료 알림과 답 전체를 보내요' : '이 휴대폰으로는 완료 알림과 답 전체를 보내지 않아요');
      return;
    }
    if (kind === 'tg-create') {
      rmTelegram({ action: 'chat', key: key, create: !!t.checked }, t.checked ? '이 휴대폰에서 새 작업방을 만들 수 있어요' : '이 휴대폰의 새 작업방 만들기를 껐어요');
      return;
    }
    if (kind === 'tg-create-auto') {
      rmTelegram({ action: 'chat', key: key, createAuto: !!t.checked }, t.checked ? '이 휴대폰에서 자동 실행으로도 만들 수 있어요' : '');
      return;
    }
    var agents = [];
    document.querySelectorAll('[data-rchange="tg-agent"][data-key="' + key + '"]').forEach(function (x) {
      if (x.checked) agents.push(x.getAttribute('data-agent'));
    });
    rmTelegram({ action: 'chat', key: key, agents: agents }, '');
  });

  /* 휴대폰 공기계(DroidPod) — 남는 안드로이드 휴대폰에 온 알림(기본 카카오톡)을 이 화면에서 보고,
     대표님이 [보내기]를 두 번 누를 때만 그 알림에 답장해요 (scripts/droidpod_link.py).
     토큰 · 기기 코드는 서버가 돌려주지 않고, 요청 코드와 알림 글은 이 PC 화면에만 보여요. */
  var DP = { st: null, items: [], sel: '', drafts: {}, show: 'open', timer: 0, busy: false, at: 0,
    agent: 'claude', auto: false, arm: null };
  var DP_POLL = [20, 30, 60, 120, 300, 600, 1800];
  var DP_OUT = { sent: '보냄', not_sent: '못 보냄', unknown: '보냈는지 모름' };
  var DP_ERR = {
    duplicate_suspected: '같은 대화에 같은 글을 60초 안에 또 보내려 해서 휴대폰이 막았어요.',
    notification_changed: '그사이 알림이 바뀌었어요. [지금 확인]으로 새로 받은 뒤 새 알림에서 보내 주세요.',
    notification_gone: '알림이 사라졌어요(휴대폰에서 읽었거나 지움). 카카오톡에서 직접 답해 주세요.',
    operation_id_conflict: '같은 표시로 다른 글을 보내려 했어요. 글을 고쳐서 다시 보내 주세요.',
    insufficient_scope: '답장 권한이 없어요. \'답장 보내기도 허용\'을 켜고 다시 연결해 주세요.',
    blocked_app: '휴대폰의 Sensitive App Guard 가 막은 앱이에요.',
    blocked_notification: '휴대폰의 Sensitive App Guard 가 막은 알림이에요.',
    phone_paused: '휴대폰 DroidPod 이 일시 정지(Pause)돼 있어요.',
    network: '휴대폰에 닿지 못했어요.'
  };

  function dpShowing() { return !sheet.hidden && !!document.querySelector('#sheet-body .dp-panel'); }

  function dpLoad() {
    return bkJson('/api/droidpod', { timeout: 8000 }).then(function (st) {
      if (!st.ok) throw new Error(st.message || '휴대폰 공기계 설정을 읽지 못했어요');
      DP.st = st; DP.at = Date.now();
      if (!st.configured && !(st.counts && st.counts.total)) { DP.items = []; return; }
      return bkJson('/api/droidpod', { method: 'POST', body: JSON.stringify({ action: 'inbox', show: DP.show, limit: 60 }), timeout: 8000 })
        .then(function (doc) { if (doc.ok) DP.items = doc.items || []; });
    });
  }

  function dpOpen() {
    if (BK.state !== 'server') { toast('PC 의 Jin 서버에서만 연결할 수 있어요', 'alert'); return; }
    dpLoad().then(dpRender, function (e) { toast(e && e.message ? e.message : 'Jin 서버에 닿지 못했어요', 'alert'); });
    if (!DP.timer) DP.timer = window.setInterval(dpTick, 4000);
  }

  /* 시트를 열어 둔 동안 — 연결을 기다릴 때는 4초마다, 아니면 30초마다 새로 읽어요(글을 쓰는 중에는 건너뜀). */
  function dpTick() {
    if (!dpShowing() || DP.busy || document.hidden) return;
    var a = document.activeElement;
    if (a && a.closest && a.closest('#sheet') && /INPUT|TEXTAREA|SELECT/.test(a.tagName)) return;
    var st = DP.st || {};
    if (!st.pairing && Date.now() - DP.at < 30000) return;
    var before = dpSig();
    dpLoad().then(function () { if (dpShowing() && dpSig() !== before) dpRender(); }, function () {});   // 바뀐 게 없으면 다시 그리지 않아요
  }

  function dpSig() {
    var st = DP.st || {};
    return JSON.stringify([st.paired, st.pairing, st.scope, st.enabled, st.pollSec, st.note, st.lastError, st.counts, st.phone && st.phone.ok,
      DP.items.map(function (i) { return [i.id, i.status, i.reply && i.reply.outcome, i.draftRoom]; })]);
  }

  function dpKeep() {
    var box = el('dp-reply');
    if (box && box.getAttribute('data-id')) DP.drafts[box.getAttribute('data-id')] = box.value;
  }

  function dpRender() {
    var st = DP.st;
    if (!st) return;
    dpKeep();
    var html = '<div class="dp-panel"><p class="rm-help">남는 안드로이드 휴대폰(공기계)에 DroidPod 앱을 깔면, 그 휴대폰에 온 알림(예: 카카오톡)을 여기서 보고 ' +
      '대표님이 [보내기]를 누를 때만 답장해요. Jin 은 그 휴대폰에 묻기만 하고, Jin 을 인터넷에 열지 않아요.</p>';
    if (!st.configured) {
      html += '<ol class="tg-steps"><li>이 일에만 쓸 공기계(안드로이드 9 이상)에 DroidPod 을 <b>공식 설치 페이지</b>(hyunseob.github.io/droidpod)나 GitHub Releases 에서만 받아 깔아요.</li>' +
        '<li>앱 안내대로 알림 · 접근성 · 알림 접근 · 배터리 최적화 제외를 켜고, Tailscale 에 로그인해 <b>LIVE</b> 가 뜨게 해요. ' +
        '이 PC 에도 Tailscale 을 깔면 <b>Tailnet Only</b>(인터넷에 안 열림)로 쓸 수 있어요.</li>' +
        '<li>앱 Home 의 <b>MCP URL</b> 을 아래 칸에 넣고 저장한 뒤 [연결 시작]을 눌러요.</li></ol>';
    }
    html += '<div class="rm-lab">휴대폰 MCP 주소 <small>DroidPod 앱 Home 의 MCP URL — https://기기.테일넷.ts.net/mcp</small>' +
      '<span class="dp-url"><input id="dp-url" class="rm-in" spellcheck="false" autocomplete="off" aria-label="휴대폰 MCP 주소" placeholder="https://droidpod.….ts.net/mcp" value="' + esc(st.url || '') + '">' +
      '<button class="btn btn-sm btn-ghost" data-ract="dp-url">' + icon('check') + '저장</button></span></div>';
    if (st.pairing) {
      var p = st.pairing;
      html += '<div class="tg-code dp-code">' +
        '<span>1) 휴대폰의 동의 페이지를 열어요 — 주소가 <b>' + esc(st.origin) + '</b> 로 시작하는지 확인해요.</span>' +
        '<a href="' + esc(p.verifyUrl) + '" target="_blank" rel="noopener noreferrer">' + esc(p.verifyUrl) + '</a>' +
        '<span>2) 동의 페이지의 요청 코드가 이것과 같은지, 권한이 <b>' + (p.control ? '읽기 · 답장(phone:control)' : '읽기만(phone:read)') + '</b> 인지 비교해요.</span>' +
        '<code>' + esc(p.userCode) + '</code>' +
        '<span>3) 휴대폰 DroidPod 화면의 <b>6자리 코드</b>는 그 동의 페이지에만 넣어요. Jin · 채팅 · 텔레그램 · AI 에게는 알려 주지 않아요. ' +
        '(' + esc(rmTime(p.until).slice(-5)) + ' 까지 · 승인하면 이 화면이 저절로 바뀌어요)</span></div>';
    } else if (st.paired) {
      var ph = st.phone || {};
      var polls = DP_POLL.indexOf(st.pollSec) >= 0 ? DP_POLL : DP_POLL.concat([st.pollSec]);
      var opts = polls.map(function (s) {
        return '<option value="' + s + '"' + (s === st.pollSec ? ' selected' : '') + '>' + (s < 60 ? s + '초' : (s / 60) + '분') + '마다</option>';
      }).join('');
      html += '<div class="dp-state">' + icon('mobile') + '<b>연결됨</b>' +
        '<span class="rm-chip ' + (st.canReply ? 'rm-live' : 'rm-idle') + '">' + (st.canReply ? '읽기 · 답장' : '읽기만') + '</span>' +
        (st.lastError ? '<span class="rm-chip rm-off" title="' + esc(st.lastError) + '">' + esc(st.lastError.slice(0, 60)) + '</span>'
          : (st.lastOkAt ? '<span class="rm-chip rm-done">' + esc(rmTime(st.lastOkAt)) + ' 확인</span>' : '')) +
        '<button class="rm-stop" data-ract="dp-unpair">' + icon('x') + '연결 끊기</button></div>';
      if (ph.issues && ph.issues.length) html += '<p class="tg-warn">휴대폰 설정을 확인해 주세요: ' + esc(ph.issues.join(' · ')) + '</p>';
      if (ph.ok && st.canReply && ph.replyTool === false) {
        html += '<p class="tg-warn">휴대폰 도구 목록에 답장 도구가 없어요. 동의 페이지에서 읽기만으로 줄였을 수 있어요 — [다시 연결]해 주세요.</p>';
      }
      html += '<div class="dp-set"><label class="rm-radio"><input type="checkbox" data-rchange="dp-enabled"' + (st.enabled ? ' checked' : '') + '> 알림 받아 오기</label>' +
        '<label class="rm-radio">확인 주기 <select class="rm-in" data-rchange="dp-poll">' + opts + '</select></label></div>' +
        '<div class="rm-lab">받을 앱 <small>패키지 이름을 쉼표로 나눠 적어요 (카카오톡 = com.kakao.talk)</small>' +
        '<span class="dp-url"><input id="dp-apps" class="rm-in" spellcheck="false" autocomplete="off" aria-label="받을 앱" value="' + esc((st.apps || []).join(', ')) + '">' +
        '<button class="btn btn-sm btn-ghost" data-ract="dp-apps">' + icon('check') + '저장</button></span></div>';
      if (!st.canReply) {
        html += '<p class="rm-help">지금은 읽기만 연결했어요. 답장까지 하려면 아래 \'답장 보내기도 허용\'을 켜고 [다시 연결]을 눌러요 — 휴대폰 동의 페이지에서 한 번 더 승인해요.</p>';
      }
    }
    if (st.configured && !st.pairing) {
      html += '<label class="rm-radio"><input type="checkbox" data-rchange="dp-control"' + (st.wantControl ? ' checked' : '') + '> ' +
        '답장 보내기도 허용 — 연결할 때 phone:control 을 함께 요청해요 (끄면 읽기만)</label>';
    }
    if (st.note) html += '<p class="rm-help dp-note">' + esc(st.note) + '</p>';
    if (st.paired || DP.items.length || (st.counts && st.counts.total)) html += dpList(st);
    html += '<p class="rm-help">알림 글은 손님 쪽에서 온 글이라 AI 를 속이려는 글일 수 있어요 — Jin 은 그 글을 실행하지도, 저절로 답하지도 않아요. ' +
      '알림은 이 PC 의 data/droidpod-inbox.json 에만 두고 텔레그램으로 보내지 않아요. 멈추려면 휴대폰 DroidPod 의 Pause, 모두 끊으려면 Revoke All 을 눌러요.</p></div>';
    var foot = '<button class="btn btn-ghost" data-ract="sheet-close">닫기</button>';
    if (st.pairing) foot += '<button class="btn btn-ghost" data-ract="dp-cancel">' + icon('x') + '연결 취소</button>';
    else if (st.configured) {
      foot += '<button class="btn ' + (st.paired ? 'btn-ghost' : 'btn-primary') + '" data-ract="dp-pair">' + icon('link') + (st.paired ? '다시 연결' : '연결 시작') + '</button>';
    }
    if (st.paired && !st.pairing) foot += '<button class="btn btn-primary" data-ract="dp-fetch">' + icon('refresh') + '지금 확인</button>';
    var keep = dpShowing() ? el('sheet-body').scrollTop : 0;
    openSheet('휴대폰 공기계(DroidPod)', html, foot, { kicker: '작업방 · 휴대폰 알림', wide: true });
    if (keep) el('sheet-body').scrollTop = keep;
  }

  function dpList(st) {
    var c = st.counts || {};
    var head = '<div class="dp-list-h"><b>받은 알림</b><em>처리 안 함 ' + (c['new'] || 0) + ' · 모두 ' + (c.total || 0) + '</em>' +
      '<button class="rm-mini" data-ract="dp-show">' + (DP.show === 'open' ? '모두 보기' : '처리 안 한 것만') + '</button></div>';
    if (!DP.items.length) return head + '<div class="empty-line">' + (DP.show === 'open' ? '처리할 알림이 없어요.' : '받은 알림이 없어요.') + '</div>';
    return head + DP.items.map(function (it) { return dpItem(it, st); }).join('');
  }

  function dpItem(it, st) {
    var on = it.id === DP.sel;
    var chip = it.status === 'done' ? '<span class="rm-chip">처리함</span>'
      : (it.status === 'sent' ? '<span class="rm-chip rm-done">답장함</span>'
        : (it.canReply ? '<span class="rm-chip rm-live">답장 가능</span>' : '<span class="rm-chip">읽기만</span>'));
    var out = '';
    if (it.reply) {
      var r = it.reply;
      out = '<p class="dp-out dp-out-' + esc(r.outcome) + '"><b>' + esc(DP_OUT[r.outcome] || r.outcome) + '</b> · ' + esc(rmTime(r.at)) +
        (r.outcome === 'sent' && !r.ack ? ' · 카카오톡 반응은 확인 못 했어요(받는 쪽이 읽었는지와는 달라요)' : '') +
        (r.errorCode ? ' · ' + esc(DP_ERR[r.errorCode] || r.hint || r.errorCode) : '') +
        (r.outcome === 'unknown' ? ' · 다시 누르기 전에 휴대폰 카카오톡에서 갔는지 확인해 주세요.' : '') +
        '\n' + esc(r.text) + '</p>';
    }
    var html = '<div class="dp-item' + (on ? ' on' : '') + (it.status !== 'new' ? ' done' : '') + '"' +
      (on ? '' : ' data-ract="dp-sel" data-id="' + esc(it.id) + '"') + '>' +
      '<div class="dp-item-h"><b>' + esc(it.title || it.app) + '</b>' +
      (it.room && it.room !== it.title ? '<em>' + esc(it.room) + '</em>' : '') +
      '<em>' + esc(it.app) + ' · ' + esc(rmTime(it.at)) + '</em>' + chip + '</div>' +
      '<div class="dp-text">' + esc(it.text) + '</div>' + out;
    if (!on) return html + '</div>';
    var can = !!(st.paired && st.canReply && it.canReply);
    var why = !st.paired ? '휴대폰이 연결돼 있지 않아요.'
      : (!st.canReply ? '읽기만 연결했어요 — 답장 권한이 없어요.'
        : (!it.canReply ? '이 알림은 답장 칸이 없어요 — 휴대폰 앱에서 직접 답해 주세요.' : ''));
    var armed = !!(DP.arm && DP.arm.id === it.id && DP.arm.until > Date.now());
    var agents = (st.agents || []).map(function (a) {
      return '<option value="' + esc(a.id) + '"' + (a.id === DP.agent ? ' selected' : '') + '>' + esc(a.name) + '</option>';
    }).join('');
    var autoOk = !!(st.auto && st.auto.available && st.auto.allowed);
    return html + '<div class="dp-reply">' +
      '<textarea id="dp-reply" data-id="' + esc(it.id) + '" class="rm-in" rows="3" maxlength="1000" placeholder="보낼 답장을 적거나 고쳐요">' + esc(DP.drafts[it.id] || '') + '</textarea>' +
      '<div class="dp-acts"><button class="btn btn-sm btn-primary" data-ract="dp-send" data-id="' + esc(it.id) + '"' + (can ? '' : ' disabled') + '>' +
      icon('send') + (armed ? '한 번 더 누르면 보내요' : '보내기') + '</button>' +
      '<button class="rm-mini" data-ract="dp-done" data-id="' + esc(it.id) + '" data-v="' + (it.status === 'done' ? '0' : '1') + '">' + (it.status === 'done' ? '다시 열기' : '처리함') + '</button></div>' +
      '<p class="rm-help">' + esc(why || '[보내기]를 두 번 눌러야 보내요. 같은 글은 다시 눌러도 한 번만 가요.') + '</p>' +
      '<div class="dp-acts"><select class="rm-in" id="dp-agent" aria-label="초안을 맡길 에이전트">' + agents + '</select>' +
      '<label class="rm-radio"><input type="checkbox" id="dp-auto"' + (DP.auto ? ' checked' : '') + '> 자동 실행</label>' +
      '<button class="btn btn-sm btn-ghost" data-ract="dp-draft" data-id="' + esc(it.id) + '">' + icon('edit') + '답장 초안 만들기</button>' +
      (it.draftRoom ? '<button class="btn btn-sm btn-ghost" data-ract="dp-draft-text" data-id="' + esc(it.id) + '">' + icon('copy') + '초안 가져오기</button>' +
        '<button class="btn btn-sm btn-ghost" data-ract="room-open" data-id="' + esc(it.draftRoom) + '">' + icon('comment') + '작업방 ' + esc(it.draftRoom) + '</button>' : '') +
      '</div><p class="rm-help">답장 초안은 이 PC 에서만 다루는 작업방에 알림 글을 자료로 넣어 맡겨요(텔레그램으로 안 보냄). 맡긴 AI 에게는 알림 글이 가요. ' +
      (autoOk ? '자동 실행을 켜면 클로드 · 코덱스가 바로 초안을 써요(구독 사용량을 써요).' : '자동 실행은 설정의 「실제 AI 실행 허용」 이 켜져 있을 때만 돌아요.') + '</p></div></div>';
  }

  function dpPost(body, okMsg, timeout) {
    if (BK.state !== 'server') { toast('PC 의 Jin 서버에서만 쓸 수 있어요', 'alert'); return Promise.resolve(null); }
    DP.busy = true;
    return bkJson('/api/droidpod', { method: 'POST', body: JSON.stringify(body), timeout: timeout || 30000 }).then(function (doc) {
      DP.busy = false;
      if (!doc.ok) { toast(doc.message || '처리하지 못했어요', 'alert'); return null; }
      if (okMsg) toast(okMsg);
      return doc;
    }, function () { DP.busy = false; toast('Jin 서버에 닿지 못했어요', 'alert'); return null; });
  }

  function dpAfter(doc) {
    return dpLoad().then(function () { if (dpShowing()) dpRender(); return doc; }, function () { return doc; });
  }

  document.addEventListener('click', function (e) {
    var t = e.target.closest && e.target.closest('[data-ract^="dp-"]');
    if (!t) return;
    var act = t.getAttribute('data-ract');
    var id = t.getAttribute('data-id');
    if (act === 'dp-open') { dpOpen(); return; }
    if (DP.busy) { toast('휴대폰과 주고받는 중이에요 — 잠시 뒤 다시 눌러 주세요', 'alert'); return; }
    if (act === 'dp-sel') {
      if (e.target.closest('a,button,select,input,textarea')) return;
      dpKeep(); DP.sel = id; DP.arm = null; dpRender();
      if (el('dp-reply')) el('dp-reply').focus();
      return;
    }
    if (act === 'dp-url') {
      var u = rmVal('dp-url').trim();
      if (!u) { toast('휴대폰 MCP 주소를 넣어 주세요', 'alert'); return; }
      dpPost({ action: 'url', url: u }, '주소를 저장했어요').then(dpAfter);
      return;
    }
    if (act === 'dp-pair') { dpPost({ action: 'pair' }, '연결 요청을 만들었어요 — 휴대폰 동의 페이지에서 승인해 주세요').then(dpAfter); return; }
    if (act === 'dp-cancel') { dpPost({ action: 'cancel' }, '연결을 그만뒀어요').then(dpAfter); return; }
    if (act === 'dp-unpair') { dpPost({ action: 'unpair' }, '연결을 끊었어요 — 휴대폰 DroidPod 에서도 Jin 을 지워(Revoke) 주세요').then(dpAfter); return; }
    if (act === 'dp-apps') { dpPost({ action: 'settings', apps: rmVal('dp-apps') }, '받을 앱을 저장했어요').then(dpAfter); return; }
    if (act === 'dp-show') { DP.show = DP.show === 'open' ? 'all' : 'open'; dpAfter(null); return; }
    if (act === 'dp-fetch') {
      dpPost({ action: 'fetch' }, '').then(function (doc) {
        if (doc) toast(doc['new'] ? '새 알림 ' + doc['new'] + '개를 받았어요' : '연결을 확인했어요 — 새 알림은 없어요');
        return dpAfter(doc);
      });
      return;
    }
    if (act === 'dp-done') {
      dpPost({ action: 'done', id: id, done: t.getAttribute('data-v') === '1' }, '').then(function (doc) {
        if (doc && DP.show === 'open') DP.sel = '';
        return dpAfter(doc);
      });
      return;
    }
    if (act === 'dp-send') {
      var txt = el('dp-reply') ? el('dp-reply').value.trim() : '';
      if (!txt) { toast('보낼 답장을 적어 주세요', 'alert'); return; }
      if (!(DP.arm && DP.arm.id === id && DP.arm.until > Date.now())) {
        DP.arm = { id: id, until: Date.now() + 5000 }; dpRender();
        window.setTimeout(function () { if (DP.arm && DP.arm.until <= Date.now()) { DP.arm = null; if (dpShowing()) dpRender(); } }, 5100);
        return;
      }
      DP.arm = null;
      dpPost({ action: 'send', id: id, text: txt }, '', 45000).then(function (doc) {
        if (doc) {
          var r = (doc.item && doc.item.reply) || {};
          if (doc.outcome === 'sent') { toast('답장을 보냈어요'); delete DP.drafts[id]; if (DP.show === 'open') DP.sel = ''; }
          else if (doc.outcome === 'unknown') toast('보냈는지 확실하지 않아요 — 다시 누르기 전에 휴대폰에서 확인해 주세요', 'alert');
          else toast('보내지 못했어요 — ' + (DP_ERR[r.errorCode] || r.hint || r.errorCode || '다시 확인해 주세요'), 'alert');
        }
        return dpAfter(doc);
      });
      return;
    }
    if (act === 'dp-draft') {
      DP.agent = rmVal('dp-agent') || 'claude';
      DP.auto = !!(el('dp-auto') && el('dp-auto').checked);
      dpKeep();
      dpPost({ action: 'draft', id: id, agent: DP.agent, autoRun: DP.auto }, '').then(function (doc) {
        if (doc && doc.room) toast('작업방 ' + doc.room.id + ' 을 만들었어요 — 초안이 오면 [초안 가져오기]를 눌러요');
        return dpAfter(doc);
      });
      return;
    }
    if (act === 'dp-draft-text') {
      dpPost({ action: 'draft-text', id: id }, '').then(function (doc) {
        if (!doc || typeof doc.text !== 'string') return;
        DP.drafts[id] = doc.text;
        if (el('dp-reply')) el('dp-reply').value = doc.text;
        toast('초안을 답장 칸에 옮겼어요 — 읽고 고친 뒤 보내 주세요');
      });
      return;
    }
  });

  document.addEventListener('change', function (e) {
    var t = e.target;
    var kind = t && t.getAttribute && t.getAttribute('data-rchange');
    if (kind === 'dp-enabled') dpPost({ action: 'settings', enabled: !!t.checked }, t.checked ? '알림을 받아 와요' : '알림 받아 오기를 껐어요').then(dpAfter);
    else if (kind === 'dp-poll') dpPost({ action: 'settings', pollSec: Number(t.value) }, '확인 주기를 바꿨어요').then(dpAfter);
    else if (kind === 'dp-control') {
      dpPost({ action: 'settings', wantControl: !!t.checked }, t.checked ? '다음 연결 때 답장 권한도 요청해요' : '다음 연결 때 읽기만 요청해요').then(dpAfter);
    }
  });
  document.addEventListener('input', function (e) {
    var t = e.target;
    if (t && t.id === 'dp-reply' && t.getAttribute('data-id')) DP.drafts[t.getAttribute('data-id')] = t.value;
  });

  /* 칸반 끌어 옮기기 — 작업방과 연결되지 않은 카드만 */
  document.addEventListener('dragstart', function (e) {
    var c = e.target.closest && e.target.closest('.kb-card[draggable="true"]');
    if (!c) return;
    e.dataTransfer.setData('text/plain', c.getAttribute('data-id'));
    e.dataTransfer.effectAllowed = 'move';
    c.classList.add('dragging');
  });
  document.addEventListener('dragend', function (e) {
    var c = e.target.closest && e.target.closest('.kb-card');
    if (c) c.classList.remove('dragging');
    document.querySelectorAll('.kb-col.over').forEach(function (x) { x.classList.remove('over'); });
  });
  document.addEventListener('dragover', function (e) {
    var col = e.target.closest && e.target.closest('.kb-col');
    if (!col) return;
    e.preventDefault();
    document.querySelectorAll('.kb-col.over').forEach(function (x) { if (x !== col) x.classList.remove('over'); });
    col.classList.add('over');
  });
  document.addEventListener('drop', function (e) {
    var col = e.target.closest && e.target.closest('.kb-col');
    if (!col) return;
    e.preventDefault();
    col.classList.remove('over');
    var cid = e.dataTransfer.getData('text/plain');
    var card = RM.cards.filter(function (x) { return x.id === cid; })[0];
    var to = col.getAttribute('data-col');
    if (!card || card.linked || card.column === to) return;
    card.column = to; render();
    rmPost('/api/cards/' + encodeURIComponent(cid), { column: to }, '');
  });

  /* ── 9z. 화면 알림 ────────────────────────────────────────────────
     설정 › 화면 · 알림 의 두 스위치가 실제로 하는 일입니다. Jin 화면을 열어 둔 동안 그 화면에만 뜹니다.
     · 루프 시작 알림 — 시각이 흘러 '지금 단계' 가 바뀌면 알려 줍니다. 스위치와 상관없이 일별 루프의 지금 단계 표시는
       따라갑니다 (전에는 화면을 열어 둔 채 단계 시각을 넘기면 무언가 누르기 전까지 예전 단계가 그대로 보였습니다).
     · 승인 요청 알림 — 승인할 일(승인함의 대기 건 · 검수 대기 결과 · T3 '통과 · 승인 대기')이 새로 생기면 알려 줍니다.
       화면을 열 때 이미 있던 건, 한 번 알린 건, 대표님이 보류했다가 되돌린 건은 다시 알리지 않습니다. */
  var NOTE = { step: undefined, sig: '', seenA: null, seenQ: null, timer: 0, every: 15000 };

  function noteSchedSig() {
    return (S.settings.schedule || []).map(function (s) { return s.n + (s.on ? '+' : '-') + s.start; }).join('|');
  }

  function noteStepCheck() {
    var cur = currentStepN();
    var sig = noteSchedSig();
    /* 처음이거나 시간표를 직접 바꾼 경우 — 알릴 일이 아니라 기준만 새로 잡습니다 */
    if (NOTE.step === undefined || sig !== NOTE.sig) { NOTE.step = cur; NOTE.sig = sig; return; }
    if (cur === NOTE.step) return;
    if (!sheet.hidden || bkTyping()) return;            /* 창이 떠 있거나 글을 쓰는 중이면 다음 번에 */
    NOTE.step = cur;
    render();
    if (cur && S.settings.notify && S.settings.notify.start) {
      toast(cur + '단계 · ' + stepMeta(cur).title + ' 시작 · ' + stepRange(cur).start);
    }
  }

  /* rows = [{ k, pending }] — 처음 본 k 가운데 pending 인 것의 수. 첫 호출은 기준만 잡고 0 을 돌려줍니다. */
  function noteFresh(slot, rows) {
    var first = !NOTE[slot];
    if (first) NOTE[slot] = {};
    var n = 0;
    rows.forEach(function (r) {
      if (NOTE[slot][r.k]) return;
      NOTE[slot][r.k] = 1;
      if (!first && r.pending) n++;
    });
    return n;
  }

  function noteWaitRows() {
    var linked = {};
    var rows = [];
    (S.approvals || []).forEach(function (a) {
      if (!a || !a.id) return;
      rows.push({ k: 'a:' + a.id, pending: a.status === 'pending' });
      if (a.outputId) linked[a.outputId] = 1;
    });
    (S.outputs || []).forEach(function (o) {
      if (!o || !o.id) return;
      rows.push({ k: 'o:' + o.id, pending: o.status === 'pending' && !linked[o.id] });   /* 승인 건에 딸린 결과는 한 번만 셉니다 */
    });
    return rows;
  }

  function noteQueueRows() {
    return ((BK.queue && BK.queue.items) || []).filter(function (it) {
      return it && it.id && it.loop && it.loop.status === 'pending_approval';
    }).map(function (it) { return { k: 'q:' + it.id, pending: true }; });
  }

  function noteWaitCheck() {
    var fresh = noteFresh('seenA', noteWaitRows());
    if (BK.state === 'server' && BK.queue && BK.queue.at) fresh += noteFresh('seenQ', noteQueueRows());
    if (!fresh || !(S.settings.notify && S.settings.notify.approve)) return;
    toast('승인할 일이 ' + fresh + '건 새로 들어왔어요 · 팀 결과 · 승인함에서 볼 수 있어요', 'alert');
  }

  function noteTick() {
    if (document.hidden) return;                        /* 안 보이는 탭에서는 미뤘다가 돌아오면 바로 봅니다 */
    noteStepCheck();
    noteWaitCheck();
  }

  function noteStart() {
    if (NOTE.timer) return;
    noteStepCheck();                                    /* 지금 단계를 기준으로 잡아 둡니다 */
    NOTE.timer = window.setInterval(noteTick, NOTE.every);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) noteTick(); });
  }

  /* ── 10. 시작 ────────────────────────────────────────────────────── */
  var hash = (window.location.hash || '').replace('#', '').replace('/', '');
  if (TABS.indexOf(hash) >= 0) ui.tab = hash;
  if (!S.loops[ui.date]) ui.date = ANCHOR;
  if (!S.settings.notify) S.settings.notify = { start: true, approve: true };
  if (!S.settings.loopRules) S.settings.loopRules = {};
  applyTheme(ui.theme, { keep: true });
  render();
  persist();
  noteStart();

  /* 백엔드 확인 — server.py 가 있으면 서버 저장·실시간 로그로 바뀌고,
     없으면( GitHub Pages · file:// ) 조용히 정적 미리보기로 남습니다. */
  bkSetState('checking');
  bkProbe();

  /* 프로토타입 검증용: ?debug=1 이면 오류를 모아 화면 하단에 보여 줍니다 */
  window.__pickleErrors = [];
  if (/[?&]debug=1/.test(window.location.search)) {
    var banner = document.createElement('div');
    banner.style.cssText = 'position:fixed;left:8px;bottom:8px;z-index:999;max-width:90vw;background:#b42318;color:#fff;font:12px/1.4 monospace;padding:6px 8px;border-radius:6px;display:none';
    document.body.appendChild(banner);
    window.addEventListener('error', function (ev) {
      window.__pickleErrors.push(String(ev.message));
      banner.style.display = 'block';
      banner.textContent = 'JS 오류: ' + ev.message;
    });
    window.addEventListener('unhandledrejection', function (ev) {
      window.__pickleErrors.push('promise: ' + ev.reason);
      banner.style.display = 'block';
      banner.textContent = 'JS 오류: ' + ev.reason;
    });
  }
})();
