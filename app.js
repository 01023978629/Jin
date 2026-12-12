/* ==========================================================================
   만물인테리어 24시 AI 운영 허브 — UI-First v5
   app.js · 일별 루프(Daily Loop) × AI 팀 체계(Team System) × 시공 전후 비교

   구조
   1. 상태 로드/저장 (data/mock-state.js → localStorage)
   2. 공통 유틸 (날짜 · 포맷 · 아이콘 · 토스트 · 클립보드 · 초안 가드)
   3. 계산 (단계 상태 · 팀별 처리 · 승인 대기 · 주간 흐름)
   4. 탭별 렌더 (일별 루프 / AI 팀 체계 / 팀 결과·승인함 / 루프 규칙·설정)
   5. 시트 (태스크 상세 · 팀원 상세 · 채널 미리보기 · 승인 · PR)
   6. 동작 (실행 · 재시도 · 승인 · 배정 · 설정 · 체크리스트)
   ========================================================================== */

(function () {
  'use strict';

  var TABS = ['loop', 'team', 'outputs', 'settings'];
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
  var ANCHOR = DEMO.demoDate || '2026-12-12';
  var DOW = ['일', '월', '화', '수', '목', '금', '토'];
  var DOW_FULL = ['일요일', '월요일', '화요일', '수요일', '목요일', '금요일', '토요일'];

  var TAB_META = {
    loop: { title: '일별 루프', eyebrow: '하루 24시간 · 5단계 순환' },
    team: { title: 'AI 팀 체계', eyebrow: '대표 결정 → 총괄 팀장 → 3팀' },
    outputs: { title: '팀 결과 · 승인함', eyebrow: '팀이 만들어 낸 결과와 대표님 결정' },
    settings: { title: '루프 규칙 · 설정', eyebrow: '시간표 · 한도 · 연결 · 금지 규칙' }
  };

  var STATUS_TONE = { '완료': 'done', '진행 중': 'live', '대기': 'idle', '승인 필요': 'wait', '오류': 'error', '꺼짐': 'off', '보류': 'hold' };
  var OUT_LABEL = { pending: '승인 대기', working: '진행 중', done: '완료', held: '보류' };
  var OUT_TONE = { pending: 'wait', working: 'live', done: 'done', held: 'hold' };
  var TYPE_META = {
    promo: { icon: 'camera', label: '채널 초안' },
    notice: { icon: 'doc', label: '고객 안내문' },
    pr: { icon: 'branch', label: '깃허브 PR' },
    video: { icon: 'video', label: '쇼츠' },
    blog: { icon: 'doc', label: '블로그 정리' },
    grant: { icon: 'won', label: '지원사업' },
    file: { icon: 'doc', label: '자료 정리' }
  };

  /* v5.5 — 실행 유형 · 대상 저장소 · 실행 모드 */
  var ORDER_KINDS = [
    { id: 'auto', label: '자동', hint: '문장을 읽고 알맞은 실행기를 고릅니다' },
    { id: 'coding', label: '💻 코딩·테스트', hint: '선택한 저장소에서 CLI 실행 또는 git · 문법 · 테스트를 실제로 돌립니다' },
    { id: 'content', label: '📝 사례·초안', hint: '최신 현장 사진으로 7채널 초안 파일을 만들고 가드를 검증합니다 (게시는 승인 뒤)' },
    { id: 'sync', label: '🔄 동기화', hint: '원천 수집 → data/live-state.json 생성을 실제로 돌립니다' },
    { id: 'doctor', label: '🩺 PC 진단', hint: '이 PC의 Python · Git · CLI · 저장소 · 포트를 점검합니다' }
  ];
  var ORDER_REPOS = ['Jin', 'manmool', 'hyeonjang'];
  var KIND_LABEL = { auto: '자동', coding: '💻 코딩·테스트', content: '📝 사례·초안', sync: '🔄 동기화',
    doctor: '🩺 PC 진단', cli: 'CLI 점검', 'dry-run': '일반 지시', error: '오류' };
  var RUN_MODE_LABEL = { 'live-cli': 'live-cli', 'local-check': 'local-check', 'generated-draft': '초안 생성',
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
    ba: {},          /* 사례별 전/후 비교 위치 · 컷 선택 */
    probe: '',       /* 설정의 가드 미리보기 문구 */
    reel: null,      /* 릴스·쇼츠 미리보기 재생 상태 */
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
      if (!saved || saved.v !== 5 || !saved.state) return null;
      return saved;
    } catch (e) { return null; }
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
      if (saved.ui) {
        if (TABS.indexOf(saved.ui.tab) >= 0) ui.tab = saved.ui.tab;
        if (st.loops[saved.ui.date]) ui.date = saved.ui.date;
      }
      return st;
    } catch (e) { return base; }
  }

  function persist() {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify({
        v: 5,
        mode: MODE,
        state: S,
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
    /* 서버가 붙어 있으면 /api/runtime 에도 남겨 다른 브라우저에서도 같은 모드로 뜨게 합니다 */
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
  function mdLabel(s) {
    var d = parseDate(s);
    return (d.getMonth() + 1) + '/' + d.getDate();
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

  function toneBg(t) {
    var g = [
      'linear-gradient(150deg,#c6d2df,#7d8fa5)',
      'linear-gradient(150deg,#e2d3c0,#a3856a)',
      'linear-gradient(150deg,#c4cfd9,#6f8092)',
      'linear-gradient(150deg,#d4e2e4,#7f9fa3)',
      'linear-gradient(150deg,#ded6ca,#a2927c)',
      'linear-gradient(150deg,#ccd8e6,#7f93ab)',
      'linear-gradient(150deg,#d8e0e8,#8f9dad)',
      'linear-gradient(150deg,#d5ddd2,#8b9a85)'
    ];
    var pick = g[Math.abs(Number(t) || 0) % g.length];
    return 'background-image:repeating-linear-gradient(45deg,rgba(255,255,255,.10) 0 7px,rgba(255,255,255,0) 7px 14px),' + pick;
  }

  /* 시공 일러스트 — 공정별 커스텀 SVG (data/site-art.js) */
  var ART_FALLBACK = { vent: 2, waterproof: 4, pipe: 3, valve: 5, floor: 1 };

  function artKindOf(c) {
    if (!c) return 'vent';
    var p = (c.photos || []).filter(function (x) { return x && x.art; })[0];
    if (p) return p.art;
    var tr = String(c.trade || '') + ' ' + String(c.title || '');
    if (tr.indexOf('방수') >= 0) return 'waterproof';
    if (tr.indexOf('배관') >= 0 || tr.indexOf('우수') >= 0 || tr.indexOf('누수') >= 0) return 'pipe';
    if (tr.indexOf('분배') >= 0 || tr.indexOf('밸브') >= 0) return 'valve';
    if (tr.indexOf('미장') >= 0 || tr.indexOf('바닥') >= 0 || tr.indexOf('장판') >= 0) return 'floor';
    return 'vent';
  }
  function photoArt(p, c) { return (p && p.art) || artKindOf(c); }
  function artSvg(kind, after) {
    if (window.SITE_ART && window.SITE_ART.svg) return window.SITE_ART.svg(kind, after);
    return '<span class="art-grad" style="' + toneBg(ART_FALLBACK[kind] || 2) + '"></span>';
  }
  function artKindLabel(kind) {
    return (window.SITE_ART && window.SITE_ART.label && window.SITE_ART.label[kind]) || '현장';
  }
  function artTile(p, c, opts) {
    var o = opts || {};
    var after = p.phase !== 'before';
    return '<span class="art ' + (o.cls || '') + '">' + artSvg(photoArt(p, c), after) +
      (o.badge === false ? '' : '<em class="art-tag' + (after ? ' after' : '') + '">' + (after ? '후' : '전') + '</em>') +
      (o.caption && p.caption ? '<span class="art-cap">' + esc(p.caption) + '</span>' : '') +
      '</span>';
  }

  /* 전/후 비교 컷 묶음 — 같은 공정(art)의 before/after를 짝지음 */
  function baPairs(c) {
    var before = [], after = [];
    (c.photos || []).forEach(function (p, i) {
      if (p.phase === 'before') before.push(i); else after.push(i);
    });
    if (!before.length || !after.length) return [];
    return before.map(function (bi, k) {
      var art = c.photos[bi].art;
      var ai = after.filter(function (i) { return !art || c.photos[i].art === art; })[0];
      if (ai == null) ai = after[Math.min(k, after.length - 1)];
      return { bi: bi, ai: ai };
    }).slice(0, 3);
  }
  function baState(c) {
    if (!ui.ba[c.id]) ui.ba[c.id] = { pair: 0, pos: 55 };
    var pairs = baPairs(c);
    if (!pairs.length) return null;
    var st = ui.ba[c.id];
    if (st.pair >= pairs.length) st.pair = 0;
    return { pairs: pairs, pair: pairs[st.pair], pos: st.pos, index: st.pair };
  }

  /* 자율 권한 매트릭스 — 되돌리기 힘든 일은 ask(승인) 기본 */
  var AUTONOMY_BY_KIND = { '게시': 'publish', '발송': 'notice', '깃허브': 'merge', '머지': 'merge', '전화': 'call', '결제': 'pay', '사진': 'photo' };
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
  function toast(msg, kind) {
    if (!toastStack) return;
    var t = document.createElement('div');
    t.className = 'toast';
    t.innerHTML = icon(kind === 'alert' ? 'alert' : 'check') + '<span>' + esc(msg) + '</span>';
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

  /* 초안 가드 — 동·호수 / 금지 문구 / 연락처 */
  function guardCheck(text) {
    var issues = [];
    var t = String(text || '');
    var rules = {};
    (S.settings.rules || []).forEach(function (r) { rules[r.id] = r.on; });

    if (rules.r3 !== false) {
      (S.settings.phrases || []).forEach(function (p) {
        if (p && t.indexOf(p) >= 0) issues.push('금지 문구 "' + p + '"가 들어 있어요');
      });
    }
    if (rules.r1 !== false) {
      var dh = t.match(/\d{1,4}\s*동\s*\d{1,4}\s*호/g);
      if (dh) issues.push('동·호수로 보이는 값이 있어요 (' + dh[0] + ')');
      var ho = t.match(/[^\d가-힣]\d{1,4}\s*호(?!\s*(?:점|관|실|선|차|월|일))/g);
      if (ho && !dh) issues.push('호수로 보이는 값이 있어요 (' + ho[0].replace(/^[^\d]+/, '') + ')');
    }
    var phones = t.match(/0\d{1,2}[- .]?\d{3,4}[- .]?\d{4}/g) || [];
    var allowed = String(S.settings.contact || '').replace(/[^0-9]/g, '');
    phones.forEach(function (p) {
      if (p.replace(/[^0-9]/g, '') !== allowed) issues.push('연락처는 ' + S.settings.contact + '만 써요 (' + p + ')');
    });
    return issues;
  }

  /* 가드 4종 점검 결과 — 미리보기 패널용 */
  function guardItems(text) {
    var t = String(text || '');
    var rules = {};
    (S.settings.rules || []).forEach(function (r) { rules[r.id] = r.on; });

    var doho = false;
    if (rules.r1 !== false) {
      doho = /(\d{1,4}\s*동\s*\d{1,4}\s*호)/.test(t) || /[^\d가-힣]\d{1,4}\s*호(?!\s*(?:점|관|실|선|차|월|일))/.test(t);
    }
    var phrases = [];
    if (rules.r3 !== false) {
      (S.settings.phrases || []).forEach(function (p) { if (p && t.indexOf(p) >= 0) phrases.push(p); });
    }
    var phones = t.match(/0\d{1,2}[- .]?\d{3,4}[- .]?\d{4}/g) || [];
    var allowed = String(S.settings.contact || '').replace(/[^0-9]/g, '');
    var badPhones = phones.filter(function (p) { return p.replace(/[^0-9]/g, '') !== allowed; });
    var hasContact = phones.some(function (p) { return p.replace(/[^0-9]/g, '') === allowed; });

    return [
      { id: 'doho', ok: !doho, label: '동·호수', detail: doho ? '주소로 보이는 값이 있어요' : '노출 없음' },
      { id: 'phrase', ok: !phrases.length, label: '금지 문구', detail: phrases.length ? phrases.join(', ') : ((S.settings.phrases || []).length ? '"' + S.settings.phrases.join('", "') + '" 차단 중' : '등록된 문구 없음') },
      { id: 'phone', ok: !badPhones.length, label: '연락처', detail: badPhones.length ? badPhones.join(', ') : (hasContact ? '010-2397-8629 유지' : '이 채널은 연락처 미표기') },
      { id: 'exif', ok: true, label: 'EXIF/GPS', detail: '게시본에서 제거' }
    ];
  }

  /* ── 3. 계산 ─────────────────────────────────────────────────────── */
  function teamById(id) {
    return (S.teams || []).filter(function (t) { return t.id === id; })[0] || { id: '', name: '', short: '', who: '', usage: 0, history: [] };
  }
  function caseById(id) {
    return (S.cases || []).filter(function (c) { return c.id === id; })[0];
  }
  function outputById(id) {
    return (S.outputs || []).filter(function (o) { return o.id === id; })[0];
  }
  function approvalById(id) {
    return (S.approvals || []).filter(function (a) { return a.id === id; })[0];
  }
  function siteById(id) {
    return (S.sites || []).filter(function (s) { return s.id === id; })[0] || {};
  }
  function channelById(id) {
    return (S.channels || []).filter(function (c) { return c.id === id; })[0] || { id: id, name: id, full: id, titleLimit: 0, bodyLimit: 0 };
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

  function teamStateLabel(state) {
    return state === 'working' ? '가동' : state === 'limit' ? '한도 대기' : '대기';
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

  function checkList(n) { return (DEMO.checklist && DEMO.checklist[n]) || []; }
  function checkState() {
    if (!S.today) S.today = { checks: {} };
    if (!S.today.checks) S.today.checks = {};
    return S.today.checks;
  }
  function checkedCount(n) {
    var st = checkState();
    return checkList(n).filter(function (c) { return !!st[c.id]; }).length;
  }

  /* 태스크 상세 — 입력/산출물 요약 (데이터에 없으면 키워드로 구성) */
  var GUESS = [
    { k: /원장|게시기록/, input: '드라이브 홍보_게시기록.md · 어제 게시분', output: '채널별 게시 줄 · 링크 기록' },
    { k: /사진|EXIF|촬영/, input: '드라이브 만물_바탕화면백업/현장사진', output: 'EXIF/GPS 제거 사본 · 사례 묶음' },
    { k: /PR|CI|깃허브|머지/, input: 'github 01023978629 저장소 · 열린 PR', output: 'CI 로그 요약 · PR 상태' },
    { k: /캘린더|일정|예약/, input: '구글 캘린더 3dncjf@gmail.com', output: '오늘 일정 · 방문 순서' },
    { k: /날씨|브리핑/, input: '기상청 · 에어코리아 대전', output: '아침 브리핑 1장 · 출동 준비' },
    { k: /자재|공구/, input: '자재 재고표 · 현장 견적', output: '부족 자재 목록 · 발주' },
    { k: /담수/, input: '현장 담수 기록·사진', output: '누수 판정 · 마감 가능 여부' },
    { k: /내역서|수금|대사/, input: '내역서 · 통장 입금 내역', output: '대사 결과 · 잔금 확정' },
    { k: /미수금|안내문/, input: '정산표 · 잔금 내역', output: '카톡 안내문 초안' },
    { k: /A\/S|보증/, input: '보증 기간표 · A/S 접수', output: '방문 일정 · 처리 메모' },
    { k: /쇼츠|영상|편집/, input: '현장 사진 · 인준 중저음 설정', output: '9:16 MP4 · 설명 소리' },
    { k: /견적|방문/, input: '문의 접수 · 현장 실측', output: '견적서 초안 · 자재 산출' },
    { k: /초안/, input: '사진 묶음 · 금지 규칙', output: '7채널 초안 · 가드 통과' },
    { k: /루프|다음 날|마감/, input: '오늘 처리 내역 · 예약 목록', output: '내일 루프 초안' }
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
    var caseObj = task.caseId ? caseById(task.caseId) : null;
    return {
      task: task, n: n, i: i, meta: meta, range: range, at: at, team: team, approval: ap, caseObj: caseObj,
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
        '<div class="steps" role="list">' + [1, 2, 3, 4, 5].map(function (n) {
          return stepCard(dateKey, n, isToday);
        }).join('') + '</div>' +
        '<p class="loop-foot">' + icon('shield') + '<span>팀이 만든 결과는 <b>팀 결과 · 승인함</b>에 모입니다. 머지·재게시·발송은 대표님 승인 후에 실행됩니다.</span></p>' +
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
      timeLine = esc(loopNote(dateKey)) + (errs ? ' · <span class="hero-time-wait">오류 ' + errs + '건</span>' : '');
    } else {
      kicker = '<i class="hero-dot future"></i>예정 루프 · ' + esc(mdLabel(dateKey)) + ' ' + dayLabel(dateKey);
      title = '<em>' + allTasks(dateKey).length + '개</em>태스크 예약';
      timeLine = esc(loopNote(dateKey)) + ' · 첫 단계 <b>' + esc(stepRange(1).start) + '</b> 시작';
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
    if (sc && sc.on === false) {
      actions = '<span class="step-hint">' + icon('pause') + '설정에서 꺼진 단계입니다</span>';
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

    var panel = '';
    if (dateKey === ANCHOR && (n === 2 || n === 3)) panel = fieldPanel(n);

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
        panel +
        '<div class="step-actions">' + actions + '</div>' +
      '</article>';
  }

  /* 오늘 현장 — 2단계(날씨·일정·자재) / 3단계(사진·게시) */
  function fieldPanel(n) {
    if (n === 2) {
      var t = (S.today && S.today.weather) || {};
      var hours = (S.today && S.today.hours) || [];
      var route = (S.today && S.today.route) || { legs: [] };
      var sites = (S.today && S.today.sites) || [];

      var hourCells = hours.map(function (h) {
        return '' +
          '<div class="fp-hour" role="listitem">' +
            '<span class="fph-top">' + icon(h.icon || 'sun') + esc(h.label) + '</span>' +
            '<b>' + esc(h.temp) + '°</b>' +
            '<small>' + esc(h.sky) + ' · 비 ' + esc(h.rain) + '</small>' +
            '<em>' + esc(h.time) + '</em>' +
          '</div>';
      }).join('');

      var siteRows = sites.map(function (s, i) {
        var leg = (route.legs || [])[i] || {};
        return '' +
          '<button class="fp-site" data-act="site-open" data-case="' + esc(s.caseId || '') + '" data-name="' + esc(s.name) + '" data-time="' + esc(s.time) + '">' +
            '<span class="fp-time">' + esc(s.time) + '</span>' +
            '<span class="fp-site-body"><b>' + esc(s.name) + '</b><small>' + esc(s.dong) + ' · ' + esc(s.who) +
              (leg.travel ? ' · ' + esc(leg.travel) : '') + '</small></span>' +
            '<span class="badge status ' + (STATUS_TONE[s.status] || 'idle') + '">' + esc(s.status) + '</span>' +
          '</button>';
      }).join('');

      return '' +
        '<div class="field-panel">' +
          '<div class="fp-weather">' +
            '<span class="fp-ico">' + icon('cloud') + '</span>' +
            '<div class="fp-w-main"><strong>' + esc(t.place) + ' · ' + esc(t.sky) + '</strong>' +
              '<small>' + esc(t.min) + '° / ' + esc(t.max) + '° · 미세먼지 ' + esc(t.pm) + ' · 강수 ' + esc(t.rain) + ' · ' + esc(t.wind) + '</small></div>' +
            '<span class="fp-now">' + esc(t.now) + '°</span>' +
          '</div>' +
          (hours.length
            ? '<div class="fp-hours" role="list" aria-label="오전·오후·저녁 예보">' + hourCells + '</div>'
            : '') +
          '<div class="fp-block fp-sites-block">' +
            '<p class="fp-title">오늘 동선 <b>' + sites.length + '곳</b> <span class="fp-total">' +
              icon('pin') + esc(route.total || '') + '</span></p>' +
            '<div class="fp-sites">' + siteRows + '</div>' +
            (route.note ? '<p class="fp-route-note">' + icon('alert') + esc(route.note) + '</p>' : '') +
          '</div>' +
        '</div>';
    }

    var pics = (S.cases || []).filter(function (c) { return c.date >= addDays(ANCHOR, -1); }).slice(0, 3);
    var total3 = checkList(3).length;
    var got3 = checkedCount(3);
    var total2 = checkList(2).length;
    var got2 = checkedCount(2);
    return '' +
      '<div class="field-panel">' +
        '<div class="fp-block fp-cases-block">' +
          '<p class="fp-title">오늘 올릴 사진 <b>' + pics.length + '묶음</b></p>' +
          '<div class="fp-cases">' +
            pics.map(function (c) {
              var first = c.photos.filter(function (p) { return p.phase === 'after'; })[0] || c.photos[0];
              return '<button class="fp-case" data-act="preview" data-case="' + esc(c.id) + '">' +
                artTile(first, c, { cls: 'art-mini', badge: false }) +
                '<span><b>' + esc(c.title) + '</b><small>' + esc(c.dong) + ' · ' + c.photos.length + '장 · ' + esc(artKindLabel(artKindOf(c))) + '</small></span>' +
                icon('chevron') + '</button>';
            }).join('') +
          '</div>' +
        '</div>' +
        '<div class="fp-block fp-mats-block">' +
          '<p class="fp-title">출동 자재 · 공구 <b>' + got2 + '/' + total2 + '</b></p>' +
          '<div class="fp-checks">' + checkList(2).map(checkRow).join('') + '</div>' +
        '</div>' +
        '<div class="fp-block fp-checks-block">' +
          '<p class="fp-title">현장 · 게시 체크리스트 <b>' + got3 + '/' + total3 + '</b></p>' +
          '<div class="fp-checks">' + checkList(3).map(checkRow).join('') + '</div>' +
        '</div>' +
      '</div>';
  }

  function checkRow(c) {
    var st = checkState();
    var on = !!st[c.id];
    return '' +
      '<label class="chk' + (on ? ' on' : '') + '">' +
        '<input type="checkbox" data-act="check" data-id="' + esc(c.id) + '"' + (on ? ' checked' : '') + ' />' +
        '<span class="chk-box">' + icon('check') + '</span>' +
        '<span class="chk-label">' + esc(c.label) + '</span>' +
        '<span class="chk-tag">' + esc(c.tag) + '</span>' +
      '</label>';
  }

  /* ── 4-B. AI 팀 체계 ─────────────────────────────────────────────── */
  function viewTeam() {
    return '' +
      '<div class="stack">' +
        orgCard() +
        pipelineCard() +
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
    var lanes = (plan.lanes || []).map(function (lane) {
      var team = teamById(lane.team);
      var blocks = (lane.blocks || []).map(function (b) {
        var left = shiftPct(b.start), right = shiftPct(b.end);
        var w = Math.max(1.5, right - left);
        return '<span class="shift-block ' + esc(b.tone || 'live') + (w < 7 ? ' tight' : '') + '" style="left:' + left.toFixed(2) + '%;width:' + w.toFixed(2) + '%" ' +
          'title="' + esc(b.start + '~' + b.end + ' ' + b.label) + '"><em>' + esc(b.label) + '</em><small>' + esc(b.start) + '</small></span>';
      }).join('');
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
          '<span class="sub">지금 <b>' + nowHM() + '</b> · 70%에서 바통 · 교대 기록 ' + (S.shifts || []).length + '건</span></div>' +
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
        '<p class="handoff-note">' + icon('shield') + '<span>인계는 기록만 남기고, 게시 · 발송 · 머지처럼 <b>되돌리기 힘든 일</b>은 대표님 승인 뒤에 실행됩니다.</span></p>' +
      '</section>';
  }


  function orgCard() {
    var pending = pendingApprovals(ANCHOR).length;
    var lead = teamById('lead');
    var promo = teamById('promo');
    var field = teamById('field');
    var publish = teamById('publish');

    function node(t, cls, role) {
      return '' +
        '<button class="org-node ' + cls + '" data-act="team-open" data-id="' + esc(t.id) + '">' +
          '<span class="org-role">' + esc(role) + '</span>' +
          '<strong>' + esc(t.who) + '</strong>' +
          '<small>' + esc(t.area) + '</small>' +
          '<span class="org-state ' + esc(t.state) + '">' + esc(teamStateLabel(t.state)) + ' · ' + esc(usageText(t)) + '</span>' +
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
          '<div class="org-row">' + node(lead, 'lead', '총괄 팀장') + '</div>' +
          '<div class="org-split3"><i></i><i></i><i></i></div>' +
          '<div class="org-row three">' +
            node(promo, 'promo', '홍보·콘텐츠팀') +
            node(field, 'field', '현장·정산·개발팀') +
            node(publish, 'publish', '채널 실행팀') +
          '</div>' +
        '</div>' +
      '</section>';
  }

  function pipelineStages() {
    var pending = pendingApprovals(ANCHOR).length;
    var working = (S.outputs || []).filter(function (o) { return o.status === 'working'; });
    var mdNow = mdLabel(ANCHOR);
    var doneToday = (S.outputs || []).filter(function (o) { return o.status === 'done' && String(o.at).indexOf(mdNow) === 0; });
    var casesToday = (S.cases || []).filter(function (c) { return c.date >= addDays(ANCHOR, -1); });

    var collectItems = casesToday.slice(0, 2).map(function (c) { return c.title + ' · ' + c.photos.length + '장'; });
    var approveItems = pendingApprovals(ANCHOR).map(function (a) { return a.title; });
    var reviewItems = (S.outputs || []).filter(function (o) {
      return (o.type === 'promo' || o.type === 'blog') && o.status !== 'done';
    }).map(function (o) { return o.title; });

    return [
      { id: 'collect', name: '사진 수집', owner: '홍보·콘텐츠팀', who: '코덱스1', tone: 'done', count: casesToday.length + '묶음', items: collectItems, note: '드라이브 감시 · EXIF 제거' },
      { id: 'draft', name: '초안 생성', owner: '홍보·콘텐츠팀', who: '코덱스1', tone: working.length ? 'live' : 'done', count: working.length + '건',
        items: working.map(function (o) { return o.title; }), note: '채널 초안 · 쇼츠 · 가드' },
      { id: 'review', name: '총괄 검수', owner: '총괄 팀장', who: '클로드', tone: reviewItems.length ? 'live' : 'done', count: reviewItems.length + '건',
        items: reviewItems, note: '문구 · 금액 · 링크 확인' },
      { id: 'approve', name: '대표 승인', owner: S.profile.name + ' 대표', who: '대표', tone: pending ? 'wait' : 'done', count: pending + '건', items: approveItems, note: '되돌리기 힘든 일' },
      { id: 'publish', name: '채널 게시', owner: '채널 실행팀', who: '피클', tone: doneToday.length ? 'done' : 'idle', count: doneToday.length + '건',
        items: doneToday.map(function (o) { return o.title; }), note: '게시 · 예약 · 원장' }
    ];
  }

  function pipelineCard() {
    var stages = pipelineStages();
    var track = stages.map(function (s, idx) {
      return '' +
        (idx ? '<i class="pipe-arrow">' + icon('chevron') + '</i>' : '') +
        '<button class="pipe-stage ' + s.tone + '" data-act="pipe-open" data-id="' + esc(s.id) + '">' +
          '<span class="pipe-top"><b>' + esc(s.name) + '</b><em>' + esc(s.count) + '</em></span>' +
          '<span class="pipe-who">' + esc(s.who) + '</span>' +
          '<span class="pipe-items">' + esc(s.items.length ? s.items[0] : '대기 없음') + '</span>' +
        '</button>';
    }).join('');

    return '' +
      '<section class="card pipe-card">' +
        '<div class="card-head"><h2>' + icon('branch') + '팀 간 협업 파이프라인</h2><span class="sub">사진 → 초안 → 검수 → 승인 → 게시</span></div>' +
        '<div class="pipe-track">' + track + '</div>' +
        '<p class="pipe-foot">' + icon('alert') + '<span>지금은 <b>대표 승인 ' + pendingApprovals(ANCHOR).length + '건</b>에서 멈춰 있습니다. 승인하면 채널 실행팀(피클)이 예약·게시로 넘깁니다.</span></p>' +
      '</section>';
  }

  function usagePctOf(t) {
    if (typeof t.count === 'number' && t.target) return Math.round(t.count / t.target * 100);
    return Number(t.usage) || 0;
  }
  function usageText(t) {
    if (typeof t.count === 'number' && t.target) return '오늘 ' + t.count + ' / ' + t.target + (t.unit || '건');
    return (Number(t.usage) || 0) + '%';
  }
  function meter(w) {
    var limit = teamLimitPct();
    var pct = usagePctOf(w);
    var real = (typeof w.count === 'number' && w.target);
    return '' +
      '<div class="meter-line">' +
        '<div class="meter-top"><span>' + (real ? '오늘 처리' : '오늘 한도') + '</span><b>' + esc(usageText(w)) + '</b></div>' +
        '<div class="meter"><i class="' + (pct >= limit ? 'hot' : '') + '" style="width:' + Math.max(2, Math.min(100, pct)) + '%"></i>' +
          '<span class="meter-mark" style="left:' + limit + '%" title="교대 기준 ' + limit + '%"></span></div>' +
        '<p class="meter-note">' + (real ? '일일 목표 ' + w.target + (w.unit || '건') + ' · ' : '') +
          limit + '%에서 다음 모델로 교대 · ' + esc((S.settings.limit && S.settings.limit.reset) || '매일 00:00') + ' 리셋</p>' +
      '</div>';
  }

  function teamCard(t) {
    var task = teamCurrentTask(t.id);
    return '' +
      '<article class="team-card ' + esc(t.state) + '" data-act="team-open" data-id="' + esc(t.id) + '" tabindex="0" role="button" aria-label="' + esc(t.name + ' 상세') + '">' +
        '<div class="team-head">' +
          '<span class="light ' + esc(t.state) + '"></span>' +
          '<div><strong>' + esc(t.name) + '</strong><small>' + esc(t.who) + ' · ' + esc(teamStateLabel(t.state)) + '</small></div>' +
          '<span class="badge status ' + (t.state === 'working' ? 'live' : t.state === 'limit' ? 'wait' : 'idle') + '">' + esc(teamStateLabel(t.state)) + '</span>' +
        '</div>' +
        '<p class="team-area">' + esc(t.area) + '</p>' +
        meter(t) +
        '<p class="team-doing">' + icon('loop') + '<span>' + (task ? '<b>' + task.n + '단계</b> ' + esc(task.text) : esc(t.note)) + '</span></p>' +
        '<div class="team-actions">' +
          '<button class="btn btn-sm btn-ghost" data-act="team-filter" data-id="' + esc(t.id) + '">' + icon('list') + '작업 큐</button>' +
          '<button class="btn btn-sm" data-act="order-for" data-id="' + esc(t.id) + '">' + icon('bolt') + '지시</button>' +
        '</div>' +
        '<span class="team-more">상세 보기' + icon('chevron') + '</span>' +
      '</article>';
  }

  var QUICK_ORDERS = ['드라이브 새 사진 정리', '만물웹 PR 점검', '미수금 안내문 생성', '유튜브 예약 확인'];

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
    var opts = [['auto', '총괄 팀장 자동 배분']].concat(S.teams.map(function (t) { return [t.id, t.name]; }))
      .map(function (p) { return '<option value="' + esc(p[0]) + '">' + esc(p[1]) + '</option>'; }).join('');
    var chips = QUICK_ORDERS.map(function (q) {
      return '<button type="button" class="quick" data-act="order-chip" data-text="' + esc(q) + '">' + icon('plus') + esc(q) + '</button>';
    }).join('');
    var kindHint = (ORDER_KINDS.filter(function (k) { return k.id === ui.orderKind; })[0] || ORDER_KINDS[0]).hint;
    return '' +
      '<section class="card order-card" id="order-card">' +
        '<div class="card-head"><h2>' + icon('bolt') + '24시 AI에 작업 지시</h2><span class="sub">실행 유형을 고르면 엔진이 실제로 일합니다</span></div>' +
        '<form class="order-form" id="order-form" autocomplete="off">' +
          '<input class="input order-input" id="order-input" maxlength="300" placeholder="예: 법동 방수 2차 사진으로 쇼츠 초안 만들어 줘" aria-label="팀 작업 지시" />' +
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
      promo: S.outputs.filter(function (o) { return o.team === 'promo'; }).length,
      field: S.outputs.filter(function (o) { return o.team === 'field'; }).length,
      done: S.outputs.filter(function (o) { return o.status === 'done'; }).length
    };
    var filters = [['all', '전체'], ['pending', '승인 대기'], ['promo', '홍보팀'], ['field', '현장·정산팀'], ['done', '완료']].map(function (p) {
      return '<button class="filter' + (ui.outFilter === p[0] ? ' active' : '') + '" data-act="out-filter" data-id="' + p[0] + '">' +
        p[1] + '<em>' + counts[p[0]] + '</em></button>';
    }).join('');

    var list = S.outputs.filter(function (o) {
      var f = ui.outFilter;
      if (f === 'all') return true;
      if (f === 'pending') return o.status === 'pending';
      if (f === 'done') return o.status === 'done';
      return o.team === f;
    });

    var pending = counts.pending;
    var done = counts.done;

    return '' +
      '<div class="stack">' +
        '<div class="summary-row">' +
          '<div class="sum-card' + (pending ? ' wait' : '') + '"><span>' + icon('approve') + '승인 대기</span><b>' + pending + ' 건</b><em>되돌리기 힘든 일만 모았습니다</em></div>' +
          '<div class="sum-card"><span>' + icon('check') + '완료 결과</span><b>' + done + ' 건</b><em>팀이 끝까지 처리</em></div>' +
          '<div class="sum-card"><span>' + icon('shield') + '가드</span><b>' + guardSummary() + '</b><em>동·호수 · 금지 문구</em></div>' +
        '</div>' +
        (pending ? bulkBar(pending) : '') +
        bkQueueCard(3, true, 'out-queue') +
        bkRunsCard() +
        '<div class="filters">' + filters + '</div>' +
        (list.length
          ? '<div class="out-grid">' + list.map(outputCard).join('') + '</div>'
          : '<div class="card empty-state">' + icon('inbox') + '<b>이 조건에 맞는 결과가 없어요</b><small>다른 필터를 눌러 보세요. 승인 대기 ' + pending + '건이 남아 있습니다.</small><button class="btn btn-sm" data-act="out-filter" data-id="all">전체 보기</button></div>') +
        '<p class="loop-foot">' + icon('shield') + '<span>승인 실행은 로그를 남기고, 보류한 건은 <b>다시 올리기</b>로 되돌릴 수 있습니다.</span></p>' +
      '</div>';
  }

  function bulkBar(pending) {
    return '' +
      '<div class="bulk-bar">' +
        '<div class="bulk-text"><b>승인 대기 ' + pending + '건</b><small>가드 통과한 건부터 바로 실행할 수 있어요</small></div>' +
        '<button class="btn btn-primary" data-act="bulk-open">' + icon('approve') + '전체 확인</button>' +
      '</div>';
  }

  function guardSummary() {
    var bad = 0, total = 0;
    S.outputs.forEach(function (o) {
      if (o.type !== 'promo') return;
      var c = caseById(o.caseId);
      if (!c) return;
      Object.keys(c.channels).forEach(function (k) {
        total++;
        var d = c.channels[k];
        if (guardCheck((d.title || '') + '\n' + (d.text || '')).length) bad++;
      });
    });
    return bad ? bad + ' / ' + total + ' 주의' : total + ' / ' + total + ' 통과';
  }

  function caseGuardBad(c) {
    return Object.keys(c.channels).some(function (k) {
      var d = c.channels[k];
      return guardCheck((d.title || '') + '\n' + (d.text || '')).length > 0;
    });
  }
  function firstBadChannel(c) {
    var found = null;
    Object.keys(c.channels).forEach(function (k) {
      if (found) return;
      var d = c.channels[k];
      if (guardCheck((d.title || '') + '\n' + (d.text || '')).length) found = k;
    });
    return found;
  }

  function outputCard(o) {
    var team = teamById(o.team);
    var meta = TYPE_META[o.type] || TYPE_META.promo;
    var tone = OUT_TONE[o.status] || 'idle';
    var body = '';

    if (o.type === 'promo') {
      var c = caseById(o.caseId);
      if (c) {
        var bad = caseGuardBad(c);
        var before = c.photos.filter(function (p) { return p.phase === 'before'; }).slice(0, 3);
        var after = c.photos.filter(function (p) { return p.phase === 'after'; }).slice(0, 3);
        var strip = before.concat(after).map(function (p) {
          var idx = c.photos.indexOf(p);
          return '<button class="ph ' + p.phase + '" data-act="out-photo" data-case="' + esc(c.id) + '" data-idx="' + idx + '" title="' + esc(p.caption) + '">' +
            '<span class="ph-art">' + artSvg(photoArt(p, c), p.phase !== 'before') + '</span>' +
            '<span class="ph-tag">' + (p.phase === 'before' ? '전' : '후') + '</span></button>';
        }).join('');
        var chips = Object.keys(c.channels).map(function (k) {
          var info = channelById(k);
          var d = c.channels[k];
          var chTone = d.status === 'done' ? 'done' : d.status === 'ready' ? 'ready' : d.status === 'held' ? 'hold' : 'draft';
          return '<button class="ch-chip" data-act="preview" data-case="' + esc(c.id) + '" data-ch="' + esc(k) + '">' +
            '<i class="dot ' + chTone + '"></i>' + esc(info.name) + '</button>';
        }).join('');
        body = '' +
          '<div class="photo-strip">' + strip + '</div>' +
          '<div class="ch-chips">' + chips + '</div>' +
          '<div class="guard-chips">' +
            (bad
              ? '<span class="gc bad">' + icon('alert') + '가드 확인 필요</span>'
              : '<span class="gc ok">' + icon('shield') + '동·호수 없음</span>' +
                '<span class="gc ok">' + icon('shield') + '금지 문구 없음</span>' +
                '<span class="gc ok">010-2397-8629 유지</span>') +
          '</div>' +
          '<button class="pv-cta" data-act="preview" data-case="' + esc(c.id) + '">' + icon('eye') + '채널별 미리보기 · 가드 점검<' + '/button>' +
          '<p class="out-note">' + esc(c.dong) + ' · ' + esc(c.trade) + ' · 사진 ' + c.photos.length + '장 · 채널 7개</p>';
      }
    } else if (o.type === 'notice') {
      body = noticeBody(o);
    } else if (o.type === 'pr') {
      var pr = o.pr || { files: 0, add: 0, del: 0, checks: [] };
      body = '' +
        '<div class="pr-metrics">' +
          '<span><b>' + pr.files + '</b>변경 파일</span>' +
          '<span><b class="up">+' + pr.add + '</b>추가</span>' +
          '<span><b class="down">−' + pr.del + '</b>삭제</span>' +
          '<span class="ci-ok">' + icon('check') + 'CI ' + pr.checks.filter(function (x) { return x.ok; }).length + '/' + pr.checks.length + '</span>' +
        '</div>' +
        '<p class="pr-scope"><b>영향 범위</b> ' + esc(pr.scope || '') + '</p>' +
        '<ul class="ci-list">' + (pr.checks || []).map(function (ck) {
          return '<li>' + icon(ck.ok ? 'check' : 'alert') + esc(ck.name) + '</li>';
        }).join('') + '</ul>' +
        '<p class="pr-url">' + icon('branch') + '<span>' + esc(o.url || '') + '</span></p>' +
        '<button class="pv-cta" data-act="pr-open" data-id="' + esc(o.id) + '">' + icon('eye') + 'PR 상세 · 변경 파일<' + '/button>';
    } else if (o.type === 'video') {
      body = '' +
        '<div class="slot-list">' + (o.slots || []).map(function (s) {
          return '<span class="slot">' + icon('clock') + esc(s) + '</span>';
        }).join('') + '</div>' +
        '<div class="guard-line">' + icon('check') + esc(o.ledgerNote || ('게시기록 원장 등록 · 예약 ' + (o.reserved || 0) + '편')) + '</div>';
    } else {
      body = '' +
        '<div class="slot-list">' + (o.slots || []).map(function (s) {
          return '<span class="slot">' + icon('clock') + esc(s) + '</span>';
        }).join('') + '</div>' +
        '<p class="out-note">' + esc(o.note || '승인하면 실행 큐로 넘어갑니다. 되돌리기 힘든 일은 이 화면에서만 결정합니다.') + '</p>';
    }

    var editable = (o.type === 'promo' || o.type === 'notice' || o.type === 'pr');
    var actions = '';
    if (o.status === 'pending') {
      actions = '<button class="btn btn-primary btn-sm" data-act="out-approve" data-id="' + esc(o.id) + '">' + icon('approve') + '승인 실행</button>' +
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
        '<span class="step-hint">' + icon('clock') + '팀이 작업 중</span>';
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

  function noticeBody(o) {
    var sites = (o.sites || []).map(siteById).filter(function (s) { return s.id; });
    if (!sites.length) return '<div class="empty-state">' + icon('doc') + '<b>정산 내역이 없어요</b></div>';
    var rows = sites.map(function (s) {
      var rest = Math.max(0, s.quote - s.paid);
      return '<tr>' +
        '<td><b>' + esc(s.dong) + '</b><small>' + esc(s.title) + '</small></td>' +
        '<td class="num">' + won(s.quote) + '</td>' +
        '<td class="num">' + won(s.paid) + '</td>' +
        '<td class="num' + (rest ? ' rest' : '') + '">' + (rest ? won(rest) : '완료') + '</td>' +
      '</tr>';
    }).join('');
    var totalRest = sites.reduce(function (n, s) { return n + Math.max(0, s.quote - s.paid); }, 0);
    var first = sites[0];
    return '' +
      '<div class="settle">' +
        '<table class="set-table">' +
          '<thead><tr><th>현장</th><th class="num">견적</th><th class="num">입금</th><th class="num">잔금</th></tr></thead>' +
          '<tbody>' + rows + '</tbody>' +
          '<tfoot><tr><td colspan="2">잔금 합계 · ' + sites.length + '건</td><td class="num rest">' + won(totalRest) + '</td></tr></tfoot>' +
        '</table>' +
      '</div>' +
      '<div class="kakao">' +
        '<p class="kakao-top">' + icon('copy') + '카톡 복사용 문구 미리보기</p>' +
        '<div class="kakao-bubble">' + esc(noticeText(first).split('\n').slice(0, 6).join('\n')) + '\n…</div>' +
      '</div>' +
      '<div class="guard-line">' + icon('shield') + '연락처 ' + esc(S.settings.contact) + ' · 금액 확인 완료 · 계좌 확인 완료</div>' +
      '<button class="pv-cta" data-act="notice-open" data-id="' + esc(o.id) + '">' + icon('eye') + '안내문 2건 전체 보기<' + '/button>';
  }

  /* ── 4-D. 루프 규칙 · 설정 ───────────────────────────────────────── */
  function probeResult(text) {
    if (!text) return '<p class="probe-empty">문구를 붙여 넣으면 금지어 · 동·호수 · 연락처를 바로 검사합니다.</p>';
    var items = guardItems(text).filter(function (x) { return x.id !== 'exif'; });
    return '<ul class="probe-list">' + items.map(function (x) {
      return '<li class="' + (x.ok ? 'ok' : 'bad') + '"><i></i><b>' + esc(x.label) + '</b><span>' + esc(x.detail) + '</span></li>';
    }).join('') + '</ul>';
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
          '<button class="switch" role="switch" aria-checked="' + (sc.on ? 'true' : 'false') + '" aria-label="' + esc(m.title) + ' 자동 실행" data-act="sched-toggle" data-n="' + sc.n + '"></button>' +
        '</div>';
    }).join('');

    function connRow(c) {
      var key = c.state === 'off' ? 'off' : c.state === 'check' ? 'check' : c.state === 'limit' ? 'limit' : 'on';
      var checked = key === 'off' ? 'false' : 'true';
      var tag = key === 'check' ? '<span class="state-tag check">확인 필요</span>'
        : key === 'limit' ? '<span class="state-tag limit">한도</span>' : '';
      return '' +
        '<div class="set-row">' +
          '<span class="set-body"><strong>' + esc(c.name) + '</strong><small>' + esc(c.detail) + '</small></span>' + tag +
          '<button class="switch" role="switch" aria-checked="' + checked + '" aria-label="' + esc(c.name) + ' 연결" data-act="conn-toggle" data-id="' + esc(c.id) + '"></button>' +
        '</div>';
    }
    var groups = ['자료', '홍보'].map(function (g) {
      var rows = st.connections.filter(function (c) { return c.group === g; }).map(connRow).join('');
      return '<p class="set-group-title">' + g + '</p>' + rows;
    }).join('');

    var rules = st.rules.map(function (r) {
      return '' +
        '<div class="rule-row">' +
          '<span class="rule-ico">' + icon('shield') + '</span>' +
          '<span class="set-body"><strong>' + esc(r.label) + '</strong><small>' + esc(r.desc) + '</small></span>' +
          '<button class="switch" role="switch" aria-checked="' + (r.on ? 'true' : 'false') + '" aria-label="' + esc(r.label) + '" data-act="rule-toggle" data-id="' + esc(r.id) + '"></button>' +
        '</div>';
    }).join('');

    var phrases = st.phrases.length ? st.phrases.map(function (p, i) {
      return '<span class="phrase">' + esc(p) + '<button data-act="phrase-remove" data-idx="' + i + '" aria-label="' + esc(p) + ' 삭제">' + icon('x') + '</button></span>';
    }).join('') : '<span class="phrase-empty">등록된 금지 문구가 없습니다.</span>';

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

    var budgetPct = st.budget.limit ? Math.round(st.budget.used / st.budget.limit * 100) : 0;
    var budgetCap = st.budget.caption || '오늘 공용 한도';
    var todayTeam = S.teams.map(function (t) {
      return '<div class="limit-cell"><span>' + esc(t.who) + '</span><b>' + esc(usageText(t)) + '</b></div>';
    }).join('');

    var modeSrc = ((META.sources) || []).map(function (s) {
      return '<li><b>' + esc(s.label) + '</b><span>' + esc(s.detail) + '</span>' + (s.at ? '<em>' + esc(s.at) + '</em>' : '') + '</li>';
    }).join('');

    return '' +
      '<div class="settings">' +
        '<div class="col">' +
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
            '<p class="order-hint">시작 시각을 바꾸면 루프 바와 현재 단계가 바로 따라갑니다. 끈 단계는 루프에서 건너뜁니다.</p>' +
          '</section>' +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('link') + '연결 상태</h2><span class="sub">' +
              st.connections.filter(function (c) { return c.state !== 'off'; }).length + '개 연결</span></div>' +
            groups +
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
              '<span class="set-body"><strong>루프 시작 알림</strong><small>단계가 시작되면 폰으로 알려 줍니다</small></span>' +
              '<button class="switch" role="switch" aria-checked="' + (st.notify && st.notify.start ? 'true' : 'false') + '" aria-label="루프 시작 알림" data-act="notify-toggle" data-id="start"></button>' +
            '</div>' +
            '<div class="rule-row">' +
              '<span class="rule-ico">' + icon('approve') + '</span>' +
              '<span class="set-body"><strong>승인 요청 알림</strong><small>대표님 결정이 필요할 때만 울립니다</small></span>' +
              '<button class="switch" role="switch" aria-checked="' + (st.notify && st.notify.approve ? 'true' : 'false') + '" aria-label="승인 요청 알림" data-act="notify-toggle" data-id="approve"></button>' +
            '</div>' +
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
          '</section>' +
          '<section class="card auto-card">' +
            '<div class="card-head"><h2>' + icon('bolt') + '자율 권한 매트릭스</h2><span class="sub">자동 <b>' + autoN + '</b> · 승인 <b>' + (autonomy.length - autoN) + '</b></span></div>' +
            '<p class="auto-lead">AI 팀이 어디까지 스스로 하고, 어디서 대표님을 부를지 정합니다. <b>되돌리기 힘든 일</b>은 승인을 권장합니다.</p>' +
            '<div class="auto-list">' + autoRows + '</div>' +
            '<p class="order-hint">바꾼 권한은 승인함의 <b>자동 실행</b> 표시와 가드 검사에 바로 반영됩니다.</p>' +
          '</section>' +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('bolt') + '70% 한도 교대 규칙</h2><span class="sub">' + limit + '% 기준</span></div>' +
            '<div class="limit-row">' +
              '<div class="limit-gauge">' +
                '<div class="meter-top"><span>' + esc(budgetCap) + '</span><b>' + st.budget.used + (st.budget.limit ? ' / ' + st.budget.limit : '') + ' 호출</b></div>' +
                '<div class="meter"><i style="width:' + (st.budget.limit ? budgetPct : 100) + '%;' + (st.budget.limit ? '' : 'opacity:.45') + '"></i></div>' +
                (st.budget.note ? '<p class="meter-note">' + esc(st.budget.note) + '</p>' : '' ) +
              '</div>' +
              '<label class="limit-input"><span>교대 기준</span><input class="input num-input" type="number" min="40" max="95" step="5" id="limit-threshold" value="' + limit + '" data-act="limit-threshold" /><em>%</em></label>' +
            '</div>' +
            '<div class="rule-row">' +
              '<span class="rule-ico">' + icon('shift') + '</span>' +
              '<span class="set-body"><strong>한도에 닿으면 다음 모델로 교대</strong><small>홍보 작업은 총괄로, 현장 작업은 코덱스2로 넘깁니다 · ' + esc(st.limit.reset) + ' 리셋</small></span>' +
              '<button class="switch" role="switch" aria-checked="' + (st.limit.autoSwitch ? 'true' : 'false') + '" aria-label="70% 한도 교대 규칙" data-act="limit-toggle"></button>' +
            '</div>' +
            '<div class="limit-grid">' + todayTeam + '</div>' +
          '</section>' +
          '<section class="card sched-card" id="sched-card">' +
            '<div class="card-head"><h2>' + icon('loop') + '24시 자동 루프</h2><span class="sub">스케줄러 · 큐 워커</span></div>' +
            '<div id="sched-card-body"></div>' +
          '</section>' +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('shield') + '금지 문구 · 연락처 규칙</h2><span class="sub">초안 가드에 적용</span></div>' +
            rules +
            '<div class="field">' +
              '<label for="contact-input">연락처</label>' +
              '<input class="input" id="contact-input" value="' + esc(st.contact) + '" inputmode="tel" />' +
              '<button class="btn btn-sm" data-act="contact-save">확인</button>' +
            '</div>' +
            '<p class="set-group-title" style="margin-top:16px">금지 문구</p>' +
            '<div class="phrases" id="phrases">' + phrases + '</div>' +
            '<div class="field" style="margin-top:10px">' +
              '<input class="input" id="phrase-input" placeholder="금지할 문구 입력 (예: 1인 직접 시공)" />' +
              '<button class="btn btn-sm btn-dark" data-act="phrase-add">' + icon('plus') + '추가</button>' +
            '</div>' +
            '<div class="phrase-presets"><span>빠른 추가</span>' +
              ['최저가', '원청', '전국 1위'].map(function (w) {
                return '<button class="phrase-preset" data-act="phrase-preset" data-text="' + esc(w) + '">+ ' + esc(w) + '</button>';
              }).join('') +
            '</div>' +
            '<p class="set-group-title" style="margin-top:16px">가드 미리보기</p>' +
            '<div class="probe">' +
              '<input class="input" id="guard-probe" value="' + esc(ui.probe || '') + '" placeholder="예: 101동 1203호 1인 직접 시공 010-1111-2222" aria-label="가드 미리보기 문구" />' +
              '<div class="probe-out" id="guard-probe-out">' + probeResult(ui.probe || '') + '</div>' +
            '</div>' +
            '<div class="rule-row" style="margin-top:14px">' +
              '<span class="rule-ico">' + icon('camera') + '</span>' +
              '<span class="set-body"><strong>새 사진 자동 초안</strong><small>드라이브에 사진이 올라오면 7개 채널 초안을 만듭니다</small></span>' +
              '<button class="switch" role="switch" aria-checked="' + (st.newPhotoAuto ? 'true' : 'false') + '" aria-label="새 사진 자동 초안" data-act="auto-toggle"></button>' +
            '</div>' +
          '</section>' +
          '<section class="card">' +
            '<div class="save-bar">' +
              '<span class="hint">바꾼 설정은 이 브라우저에만 저장됩니다.</span>' +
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
  var VIEWS = { loop: viewLoop, team: viewTeam, outputs: viewOutputs, settings: viewSettings };

  function render() {
    var tab = TABS.indexOf(ui.tab) >= 0 ? ui.tab : 'loop';
    ui.tab = tab;

    document.querySelectorAll('[data-tab]').forEach(function (b) {
      var on = b.getAttribute('data-tab') === tab;
      b.classList.toggle('active', on);
      if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });

    el('page-title').textContent = TAB_META[tab].title;
    el('eyebrow').textContent = tab === 'loop'
      ? mdLabel(ui.date) + ' ' + dayLabel(ui.date) + ' · ' + TAB_META.loop.eyebrow
      : TAB_META[tab].eyebrow;

    var working = S.teams.filter(function (t) { return t.state === 'working'; }).length;
    var live = el('live-pill');
    live.classList.toggle('is-paused', working === 0);
    live.innerHTML = '<i></i>' + (working === S.teams.length ? S.teams.length + 'AI 팀 가동' : working + '/' + S.teams.length + ' 팀 가동');

    var budget = S.settings.budget || { used: 0, limit: 0 };
    var usagePct = budget.limit ? Math.round(budget.used / budget.limit * 100) : 0;
    var cap = el('side-usage-cap');
    if (cap) cap.textContent = budget.caption || '오늘 한도';
    el('side-usage-text').textContent = budget.limit ? (budget.used + ' / ' + budget.limit) : (budget.used + '건');
    el('side-usage-bar').style.width = (budget.limit ? usagePct : 100) + '%';
    el('side-usage-bar').style.opacity = budget.limit ? '1' : '.45';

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
    afterRender(tab);
    bkRenderSched();
    bkRenderQueue();
    bkRenderRuns();
    bkRenderDoctor();
  }

  /* 렌더 뒤 실제 폭을 재서 손보는 일들 */
  function afterRender(tab) {
    if (tab === 'team') layoutShiftPins();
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
  var editing = null;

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
    stopReel();
    sheet.hidden = true;
    sheetBody.innerHTML = '';
    sheetFoot.innerHTML = '';
    sheetPanel.classList.remove('wide');
    document.body.style.overflow = '';
    editing = null;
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
        : '<div class="ts-approval none"><b>승인 없이 실행되는 태스크</b><small>대표님 결정이 필요한 지점이 아닙니다. 결과만 승인함에 쌓입니다.</small></div>') +
      (d.caseObj ? '<button class="pv-cta" data-act="preview" data-case="' + esc(d.caseObj.id) + '">' + icon('eye') + '연결된 사례 프리뷰 · ' + esc(d.caseObj.title) + '</button>' : '');

    var foot = '' +
      '<button class="btn" data-act="sheet-close">닫기</button>' +
      '<button class="btn btn-primary" data-act="task-rerun" data-date="' + esc(dateKey) + '" data-n="' + n + '" data-i="' + i + '">' +
        icon('refresh') + (d.task.status === '완료' ? '다시 실행' : '재실행') + '</button>';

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
        '<span class="badge status ' + (t.state === 'working' ? 'live' : t.state === 'limit' ? 'wait' : 'idle') + '"><i class="badge-dot"></i>' + esc(teamStateLabel(t.state)) + '</span>' +
        '<span class="ts-step">' + esc(t.area) + '</span>' +
      '</div>' +
      '<h3 class="ts-title">' + esc(t.name) + ' · ' + esc(t.who) + '</h3>' +
      '<p class="ts-lead">' + esc(t.desc) + '</p>' +
      '<div class="ts-block"><p class="ts-label">' + icon('loop') + '지금 하는 일</p>' +
        '<p class="ts-text">' + (task ? '<b>' + task.n + '단계</b> ' + esc(task.text) : esc(t.note)) + '</p></div>' +
      '' +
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
        '<p class="meter-note">교대 기준 ' + limit + '% · ' + esc((S.settings.limit && S.settings.limit.reset) || '매일 00:00') + ' 리셋</p>' +
      '</div>' +
      '<div class="ts-block"><p class="ts-label">' + icon('shift') + '교대 규칙</p><p class="ts-text">' + esc(t.shift || '') + '</p>' +
        '<p class="ts-sub">가동 시작 ' + esc(t.since || '—') + ' · 오늘 처리 ' + teamDoneCount(ANCHOR, t.id) + '건</p></div>';

    var foot = '' +
      '<button class="btn" data-act="sheet-close">닫기</button>' +
      '<button class="btn btn-ghost" data-act="team-jump" data-id="' + esc(t.id) + '">' + icon('bolt') + '이 팀에 지시</button>' +
      '<button class="btn ' + (t.state === 'idle' ? 'btn-primary' : 'btn-warn') + '" data-act="team-state" data-id="' + esc(t.id) + '">' +
        icon(t.state === 'idle' ? 'play' : 'pause') + (t.state === 'idle' ? '재개' : '일시정지') + '</button>';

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
          return '<button class="rep-team" data-act="team-open" data-id="' + esc(t.id) + '"><i class="dot ' + (t.state === 'working' ? 'done' : t.state === 'limit' ? 'wait' : 'idle') + '"></i><b>' + esc(t.who) + '</b><small>' + esc(teamStateLabel(t.state)) + ' · ' + esc(usageText(t)) + '</small></button>';
        }).join('') + '</div></div>';

    openSheet('대표 결정', body,
      '<button class="btn" data-act="sheet-close">닫기</button>' +
      '<button class="btn btn-primary" data-act="go-close" data-tab="outputs" data-filter="pending">' + icon('approve') + '승인함 열기</button>',
      { kicker: 'AI 팀 체계 · 총괄 결정' });
  }

  function previewCounts(c, ch) {
    var d = c.channels[ch] || {};
    var meta = channelById(ch);
    var title = (d.title || ''), body = (d.text || '');
    return {
      title: title.length, titleMax: meta.titleLimit || 0,
      body: body.length, bodyMax: meta.bodyLimit || 0,
      photos: c.photos.length, photosMax: ch === 'danggeun' ? 5 : 0
    };
  }

  function artTiles(c, n, cap) {
    return c.photos.slice(0, n || 6).map(function (p) {
      var after = p.phase !== 'before';
      return '<span class="pv-tile art-tile">' + artSvg(photoArt(p, c), after) +
        '<em class="' + (after ? 'after' : '') + '">' + (after ? '후' : '전') + '</em>' +
        (cap ? '<span class="pv-tile-cap">' + esc(p.caption) + '</span>' : '') + '</span>';
    }).join('');
  }

  function fmtSec(sec) {
    var m = Math.floor(sec / 60), s = Math.floor(sec % 60);
    return String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
  }

  function reelData(c, ch) {
    var d = c.channels[ch] || {};
    var body = String(d.text || '');
    var ytScript = String((c.channels.youtube || {}).text || '');
    var chapters = [], m;
    var re = /\[(\d{2}):(\d{2})\]\s*([^\n]+)/g;
    var src = /\[\d{2}:\d{2}\]/.test(body) ? body : ytScript;
    while ((m = re.exec(src))) {
      chapters.push({ sec: Number(m[1]) * 60 + Number(m[2]), at: m[1] + ':' + m[2], label: m[3].trim() });
    }
    if (!chapters.length) chapters = [{ sec: 0, at: '00:00', label: '시공 전' }];
    var dur = /(\d+)초/.exec(body) || /(\d+)초/.exec(ytScript);
    var total = dur ? Number(dur[1]) : chapters[chapters.length - 1].sec + 6;
    return { chapters: chapters, total: total, script: body, height: ch === 'youtube' ? '9:16' : '9:16' };
  }

  function reelPlayer(c, ch) {
    var r = reelData(c, ch);
    ui.reel = { caseId: c.id, ch: ch, sec: 0, total: r.total, chapters: r.chapters, timer: null };
    return '' +
      '<div class="pv-player" id="pv-player">' +
        '<div class="pv-prog"><i id="pv-prog-bar" style="width:0%"></i></div>' +
        '<div class="pv-player-row">' +
          '<button class="pv-play" data-act="pv-play" aria-label="나레이션 미리보기 재생" aria-pressed="false"><svg><use href="#i-play"/></svg></button>' +
          '<span class="pv-time" id="pv-time">00:00 / ' + fmtSec(r.total) + '</span>' +
          '<span class="pv-voice">' + icon('mic') + '인준 중저음</span>' +
          '<span class="pv-speed">5× 미리보기</span>' +
        '</div>' +
        '<div class="pv-chaps" aria-label="자막 장면">' +
          r.chapters.map(function (x) {
            return '<button class="pv-chap" data-act="pv-seek" data-sec="' + x.sec + '" data-label="' + esc(x.label) + '">' +
              '<em>' + esc(x.at) + '</em>' + esc(x.label) + '</button>';
          }).join('') +
        '</div>' +
      '</div>';
  }

  function previewHtml(c, ch) {
    var d = c.channels[ch] || {};
    var body = String(d.text || '');
    var title = String(d.title || '');
    var photos = c.photos;
    var replyIcons = '<span class="pv-act">' + icon('heart') + '</span><span class="pv-act">' + icon('comment') + '</span><span class="pv-act">' + icon('send') + '</span>';
    var afterShot = photos.filter(function (p) { return p.phase === 'after'; })[0] || photos[0];
    var kind = photoArt(afterShot, c);

    if (ch === 'danggeun') {
      return '' +
        '<div class="pv pv-dg">' +
          '<div class="pv-dg-top">' +
            '<span class="pv-av">만</span>' +
            '<span class="pv-dg-who"><b>만물인테리어</b><small>대전 동구 · 인테리어</small></span>' +
            '<span class="pv-tag">작업 사례</span>' +
          '</div>' +
          '<div class="pv-dg-photos">' + artTiles(c, 5, false) + '</div>' +
          '<h4 class="pv-title">' + esc(title) + '</h4>' +
          '<p class="pv-body">' + esc(body) + '</p>' +
          '<div class="pv-dg-tags"><span>#작업사례</span><span>#대전인테리어</span><span>#만물인테리어</span></div>' +
          '<p class="pv-small">외부 링크 없이 앱 안에서만 안내 · 사진 ' + Math.min(photos.length, 5) + '장 · ' + esc(artKindLabel(kind)) + '</p>' +
        '</div>';
    }

    if (ch === 'instagram') {
      var r = reelData(c, ch);
      return '' +
        '<div class="pv pv-reel-wrap">' +
          '<div class="pv-reel">' +
            '<div class="pv-reel-frame">' +
              '<span class="pv-frame-art">' + artSvg(kind, true) + '</span>' +
              '<div class="pv-reel-top"><b>릴스</b><span>' + icon('camera') + '</span></div>' +
              '<div class="pv-reel-side">' + icon('heart') + icon('comment') + icon('send') + '</div>' +
              '<div class="pv-reel-grad"></div>' +
              '<p class="pv-sub" id="pv-sub">' + esc(r.chapters[0].label) + '</p>' +
              '<div class="pv-reel-bottom">' +
                '<div class="pv-reel-user"><span class="pv-av sm">만</span><b>harin_8264</b><span class="pv-follow">팔로우</span></div>' +
                '<p class="pv-reel-cap">' + esc(body.split('\n').slice(0, 2).join('\n')) + '</p>' +
                '<p class="pv-reel-audio">' + icon('audio') + '인준 중저음 · 원본 오디오</p>' +
              '</div>' +
            '</div>' +
            reelPlayer(c, ch) +
            '<p class="pv-small center">9:16 릴스 · 캡션 ' + body.length + '자 · 해시태그 ' + (body.match(/#/g) || []).length + '개</p>' +
          '</div>' +
        '</div>';
    }

    if (ch === 'youtube') {
      var ry = reelData(c, ch);
      return '' +
        '<div class="pv pv-yt-wrap">' +
          '<div class="pv-yt">' +
            '<div class="pv-yt-frame">' +
              '<span class="pv-frame-art">' + artSvg(kind, true) + '</span>' +
              '<span class="pv-yt-reserve">' + icon('clock') + '10:30 예약</span>' +
              '<div class="pv-reel-side">' + icon('heart') + icon('comment') + icon('send') + '</div>' +
              '<div class="pv-reel-grad"></div>' +
              '<p class="pv-sub" id="pv-sub">' + esc(ry.chapters[0].label) + '</p>' +
              '<div class="pv-yt-bottom">' +
                '<div class="pv-yt-ch"><span class="pv-av sm">전</span><b>전우철 @이월탕탕</b><span class="pv-follow">구독</span></div>' +
                '<p class="pv-yt-title">' + esc(title) + '</p>' +
                '<p class="pv-yt-meta">9:16 · ' + ry.total + '초 · 설명 소리(인준 중저음)</p>' +
              '</div>' +
            '</div>' +
            reelPlayer(c, ch) +
            '<p class="pv-small center">쇼츠 · 제목 ' + title.length + '/100자 · 자막 ' + ry.chapters.length + '장면 · 일일 한도 6편</p>' +
          '</div>' +
        '</div>';
    }

    if (ch === 'threads') {
      return '' +
        '<div class="pv pv-threads">' +
          '<div class="pv-th-top"><span class="pv-av">만</span><span><b>harin_8264</b><small>방금</small></span><span class="pv-more">···</span></div>' +
          '<p class="pv-body">' + esc(body) + '</p>' +
          '<div class="pv-th-actions">' + replyIcons + '<span class="pv-th-count">' + body.length + '/500</span></div>' +
          '<p class="pv-warn">' + icon('alert') + '게시 후 15분이 지나면 수정할 수 없습니다 — 지금은 수정 가능</p>' +
        '</div>';
    }

    if (ch === 'meta') {
      return '' +
        '<div class="pv pv-meta">' +
          '<div class="pv-th-top"><span class="pv-av">만</span><span><b>만물인테리어</b><small>12월 11일 · 전체 공개</small></span><span class="pv-more">···</span></div>' +
          '<p class="pv-body"><b class="pv-lead-line">' + esc(title) + '</b>\n' + esc(body) + '</p>' +
          '<div class="pv-meta-photos">' + artTiles(c, 4, false) + '</div>' +
          '<div class="pv-th-actions">' + replyIcons + '<span class="pv-th-count">부스트 OFF</span></div>' +
        '</div>';
    }

    if (ch === 'kakaomap') {
      return '' +
        '<div class="pv pv-km">' +
          '<div class="pv-km-map"><span class="pv-pin">' + icon('pin') + '</span><span class="pv-km-name">만물인테리어</span></div>' +
          '<h4 class="pv-title">' + esc(title) + '</h4>' +
          '<div class="pv-km-photos">' + artTiles(c, 3, false) + '</div>' +
          '<p class="pv-body">' + esc(body) + '</p>' +
          '<div class="pv-km-foot"><span>블로그형</span><span>카카오맵 동시 발행 ON</span></div>' +
        '</div>';
    }

    /* manmool */
    var beforeShot = photos.filter(function (p) { return p.phase === 'before'; })[0] || photos[0];
    return '' +
      '<article class="pv pv-web">' +
        '<p class="pv-crumb">만물인테리어 › 시공사례 › ' + esc(c.trade) + '</p>' +
        '<h3 class="pv-web-title">' + esc(title) + '</h3>' +
        '<p class="pv-web-meta">' + esc(c.date) + ' · ' + esc(c.dong) + ' · 사진 ' + photos.length + '장 · PR로 배포</p>' +
        '<div class="pv-web-hero">' +
          '<span class="pvh-half">' + artSvg(photoArt(beforeShot, c), false) + '<em>전</em></span>' +
          '<span class="pvh-half">' + artSvg(photoArt(afterShot, c), true) + '<em>후</em></span>' +
        '</div>' +
        '<p class="pv-body">' + esc(body) + '</p>' +
        '<div class="pv-web-cta"><b>010-2397-8629</b><span>대전 전 지역 방문 상담</span></div>' +
      '</article>';
  }

  /* 전/후 드래그 비교 슬라이더 */
  function baSliderHtml(c, activeCh) {
    var ba = baState(c);
    if (!ba) return '';
    var before = c.photos[ba.pair.bi], after = c.photos[ba.pair.ai];
    var chips = ba.pairs.length > 1 ? ba.pairs.map(function (p, i) {
      return '<button class="ba-chip' + (i === ba.index ? ' on' : '') + '" data-act="ba-pair" data-case="' + esc(c.id) + '" data-ch="' + esc(activeCh) + '" data-pair="' + i + '">컷 ' + (i + 1) + '</button>';
    }).join('') : '';
    return '' +
      '<div class="ba-wrap" id="ba-wrap" style="--pos:' + ba.pos + '%">' +
        '<div class="ba-head">' +
          '<b>' + icon('compare') + '시공 전 ↔ 후</b>' +
          '<span>' + esc(before.caption) + ' → ' + esc(after.caption) + '</span>' +
          (chips ? '<span class="ba-chips">' + chips + '</span>' : '') +
        '</div>' +
        '<div class="ba">' +
          '<span class="ba-layer ba-after">' + artSvg(photoArt(after, c), true) + '</span>' +
          '<span class="ba-layer ba-before">' + artSvg(photoArt(before, c), false) + '</span>' +
          '<span class="ba-badge l">전</span><span class="ba-badge r">후</span>' +
          '<span class="ba-line"></span>' +
          '<input class="ba-range" id="ba-range" type="range" min="0" max="100" value="' + ba.pos + '" ' +
            'data-act="ba" aria-label="시공 전후 비교 슬라이더 (좌우로 밀어 보기)" />' +
        '</div>' +
        '<p class="ba-hint">' + icon('grip') + '가운데 손잡이를 좌우로 밀어 전후를 비교하세요 · ' + esc(artKindLabel(photoArt(after, c))) + '</p>' +
      '</div>';
  }

  function guardPanel(c, ch) {
    var d = c.channels[ch] || {};
    var g = guardItems((d.title || '') + '\n' + (d.text || ''));
    var cnt = previewCounts(c, ch);
    var bad = g.filter(function (x) { return !x.ok; }).length;
    var over = [];
    if (cnt.titleMax && cnt.title > cnt.titleMax) over.push('제목 ' + cnt.title + '/' + cnt.titleMax + '자');
    if (cnt.bodyMax && cnt.body > cnt.bodyMax) over.push('본문 ' + cnt.body + '/' + cnt.bodyMax + '자');
    if (cnt.photosMax && cnt.photos > cnt.photosMax) over.push('사진 ' + cnt.photos + '/' + cnt.photosMax + '장');

    var counts = '' +
      '<div class="pv-counts">' +
        (cnt.titleMax
          ? '<div><span>제목</span><b class="' + (cnt.title > cnt.titleMax ? 'over' : '') + '">' + cnt.title + ' / ' + cnt.titleMax + '자</b></div>'
          : '<div><span>제목</span><b>본문형</b></div>') +
        (cnt.bodyMax
          ? '<div><span>본문</span><b class="' + (cnt.body > cnt.bodyMax ? 'over' : '') + '">' + cnt.body + ' / ' + cnt.bodyMax + '자</b></div>'
          : '') +
        (cnt.photosMax
          ? '<div><span>사진</span><b class="' + (cnt.photos > cnt.photosMax ? 'over' : '') + '">' + cnt.photos + ' / ' + cnt.photosMax + '장</b></div>'
          : '<div><span>사진</span><b>' + cnt.photos + '장</b></div>') +
      '</div>';

    return '' +
      '<div class="pv-guard-head">' + icon('shield') + '<b>가드 점검</b>' +
        '<span class="pv-guard-count ' + (bad ? 'bad' : (over.length ? 'warn' : 'ok')) + '">' +
          (bad ? bad + '건 확인' : (over.length ? '규격 ' + over.length + '건' : g.length + '/' + g.length + ' 통과')) + '</span>' +
      '</div>' +
      '<ul class="pv-rules">' + g.map(function (x) {
        return '<li class="' + (x.ok ? 'ok' : 'bad') + '"><i></i><div><b>' + esc(x.label) + '</b><small>' + esc(x.detail) + '</small></div></li>';
      }).join('') + '</ul>' +
      counts +
      '<p class="pv-channel-note">' + esc(channelById(ch).note || '') + ' · 계정 ' + esc(channelById(ch).account || '—') + '</p>' +
      (over.length ? '<div class="pv-over">' + icon('alert') + '<span>규격 초과 · ' + esc(over.join(' · ')) + '</span></div>' : '') +
      (bad
        ? '<button class="btn btn-warn btn-sm pv-fix" data-act="draft-open" data-case="' + esc(c.id) + '" data-ch="' + esc(ch) + '">' + icon('edit') + '초안 고치기</button>'
        : (over.length
            ? '<p class="pv-small">사진 수나 글자 수를 줄이면 이 채널 규격에 맞습니다.</p>'
            : '<div class="guard-ok sm">' + icon('check') + '<span>이 채널은 바로 올릴 수 있어요</span></div>'));
  }

  function openPreviewSheet(caseId, ch) {
    var c = caseById(caseId);
    if (!c) return;
    stopReel();
    var chIds = Object.keys(c.channels);
    var active = (ch && c.channels[ch]) ? ch : chIds[0];
    var tabs = chIds.map(function (k) {
      var info = channelById(k);
      var st = c.channels[k].status;
      return '<button class="pv-tab' + (k === active ? ' active' : '') + '" data-act="pv-ch" data-case="' + esc(c.id) + '" data-ch="' + esc(k) + '">' +
        '<i class="dot ' + (st === 'done' ? 'done' : st === 'ready' ? 'ready' : 'draft') + '"></i>' + esc(info.name) + '</button>';
    }).join('');

    var body = '' +
      baSliderHtml(c, active) +
      '<div class="pv-tabs">' + tabs + '</div>' +
      '<div class="pv-stage">' +
        '<div class="pv-left">' + previewHtml(c, active) + '</div>' +
        '<aside class="pv-guard">' + guardPanel(c, active) + '</aside>' +
      '</div>';

    var foot = '' +
      '<button class="btn" data-act="sheet-close">닫기</button>' +
      '<button class="btn btn-ghost" data-act="draft-open" data-case="' + esc(c.id) + '" data-ch="' + esc(active) + '">' + icon('edit') + '초안 수정</button>' +
      '<button class="btn btn-primary" data-act="pv-copy" data-case="' + esc(c.id) + '" data-ch="' + esc(active) + '">' + icon('copy') + '이 채널 문구 복사</button>';

    openSheet(c.title + ' · ' + channelById(active).full, body, foot, { kicker: '채널별 미리보기 · 가드 점검', wide: true });
  }

  function openNoticeSheet(outId) {
    var o = outputById(outId);
    if (!o) return;
    var sites = (o.sites || []).map(siteById).filter(function (s) { return s.id; });
    var body = sites.map(function (s) {
      var rest = Math.max(0, s.quote - s.paid);
      return '' +
        '<div class="notice-block">' +
          '<div class="notice-head"><b>' + esc(s.dong) + ' ' + esc(s.title) + '</b>' +
            '<span class="chip ' + (rest ? 'amber' : '') + '">' + (rest ? '잔금 ' + won(rest) : '정산 완료') + '</span></div>' +
          '<div class="kakao-bubble">' + esc(noticeText(s)) + '</div>' +
          '<button class="btn btn-sm notice-copy" data-act="notice-copy" data-site="' + esc(s.id) + '">' + icon('copy') + '이 안내문 복사</button>' +
        '</div>';
    }).join('');
    openSheet('미수금 안내문 2건', body,
      '<button class="btn" data-act="sheet-close">닫기</button>' +
      '<button class="btn btn-primary" data-act="notice-copy-all" data-id="' + esc(o.id) + '">' + icon('copy') + '두 건 모두 복사</button>',
      { kicker: '팀 결과 · 고객 발송' });
  }

  function openPrSheet(outId) {
    var o = outputById(outId);
    if (!o) return;
    var pr = o.pr || {};
    var files = pr.fileList || ['data/site.json', 'content/cases/daero-vent.md', 'content/cases/daero-wall.md', 'sitemap.xml'];
    var body = '' +
      '<div class="ts-top"><span class="badge status ' + (pr.checks && pr.checks.every(function (c) { return c.ok; }) ? 'done' : 'error') + '">' +
        '<i class="badge-dot"></i>CI ' + (pr.checks || []).filter(function (c) { return c.ok; }).length + '/' + (pr.checks || []).length + ' 통과</span>' +
        '<span class="ts-step">' + esc(pr.base || 'main') + ' ← ' + esc(pr.head || '') + '</span></div>' +
      '<h3 class="ts-title">' + esc(o.title) + '</h3>' +
      '<p class="ts-lead">' + esc(pr.scope || '') + '</p>' +
      '<div class="pr-metrics">' +
        '<span><b>' + (pr.files || 0) + '</b>변경 파일</span>' +
        '<span><b class="up">+' + (pr.add || 0) + '</b>추가</span>' +
        '<span><b class="down">−' + (pr.del || 0) + '</b>삭제</span>' +
      '</div>' +
      '<div class="ts-block"><p class="ts-label">' + icon('doc') + '변경 파일</p><ul class="file-list">' +
        files.map(function (f) { return '<li>' + icon('doc') + '<code>' + esc(f) + '</code></li>'; }).join('') +
      '</ul></div>' +
      '<div class="ts-block"><p class="ts-label">' + icon('check') + 'CI 검사</p><ul class="ci-list">' +
        (pr.checks || []).map(function (ck) { return '<li>' + icon(ck.ok ? 'check' : 'alert') + esc(ck.name) + '</li>'; }).join('') +
      '</ul></div>' +
      '<p class="pr-url">' + icon('branch') + '<span>' + esc(o.url || '') + '</span></p>' +
      '<p class="ts-sub">' + esc(o.mergeNote || '머지하면 만물웹에 바로 반영됩니다.') + '</p>';

    openSheet('PR 상세', body,
      '<button class="btn" data-act="sheet-close">닫기</button>' +
      '<button class="btn btn-primary" data-act="out-approve" data-id="' + esc(o.id) + '">' + icon('approve') + '머지 승인</button>',
      { kicker: '팀 결과 · 깃허브 PR' });
  }

  function openBulkSheet() {
    var pending = pendingApprovals(ANCHOR);
    if (!pending.length) { toast('승인 대기 건이 없어요'); return; }
    var rows = pending.map(function (a) {
      var out = a.outputId ? outputById(a.outputId) : null;
      var c = out && out.type === 'promo' ? caseById(out.caseId) : null;
      var bad = c ? caseGuardBad(c) : false;
      return '' +
        '<label class="bulk-row' + (bad ? ' bad' : '') + '">' +
          '<input type="checkbox" data-bulk-id="' + esc(a.id) + '"' + (bad ? '' : ' checked') + ' />' +
          '<span class="bulk-check">' + icon('check') + '</span>' +
          '<span class="bulk-body">' +
            '<span class="bulk-title">' + esc(a.title) + '</span>' +
            '<span class="bulk-sub">' + esc(a.kind) + ' · ' + esc(a.wait) + (c ? (bad ? ' · 가드 확인 필요' : ' · 가드 통과') : ' · 대표 결정') + '</span>' +
          '</span>' +
          '<span class="chip">' + a.step + '단계</span>' +
        '</label>';
    }).join('');

    openSheet('승인 대기 전체', rows,
      '<button class="btn" data-act="sheet-close">닫기</button>' +
      '<button class="btn btn-primary" data-act="bulk-approve">' + icon('approve') + '선택한 건 승인</button>',
      { kicker: '되돌리기 힘든 일만 모았습니다' });
  }

  function openPipelineSheet(id) {
    var s = pipelineStages().filter(function (x) { return x.id === id; })[0];
    if (!s) return;
    var body = '' +
      '<div class="ts-top"><span class="badge status ' + (s.tone === 'wait' ? 'wait' : s.tone === 'live' ? 'live' : 'done') + '"><i class="badge-dot"></i>' + esc(s.count) + '</span>' +
        '<span class="ts-step">' + esc(s.owner) + ' · ' + esc(s.who) + '</span></div>' +
      '<h3 class="ts-title">' + esc(s.name) + '</h3>' +
      '<p class="ts-lead">' + esc(s.note) + '</p>' +
      '<div class="ts-block"><p class="ts-label">' + icon('list') + '여기 있는 일 <em>' + s.items.length + '건</em></p>' +
        (s.items.length
          ? '<ul class="ts-today">' + s.items.map(function (x) { return '<li><span class="ts-t">' + esc(x) + '</span></li>'; }).join('') + '</ul>'
          : '<div class="empty-state sm">' + icon('inbox') + '<b>여기 있는 일이 없어요</b><small>앞 단계가 끝나면 들어옵니다.</small></div>') +
      '</div>';

    var foot = '<button class="btn" data-act="sheet-close">닫기</button>';
    if (id === 'approve') foot += '<button class="btn btn-primary" data-act="go-close" data-tab="outputs" data-filter="pending">' + icon('approve') + '승인함 열기</button>';
    else if (id === 'collect' || id === 'draft') foot += '<button class="btn btn-primary" data-act="go-close" data-tab="outputs" data-filter="all">' + icon('inbox') + '결과 보기</button>';
    else foot += '<button class="btn btn-primary" data-act="go-close" data-tab="outputs" data-filter="done">' + icon('check') + '게시 결과 보기</button>';

    openSheet('협업 단계', body, foot, { kicker: '팀 간 파이프라인' });
  }

  function openDraftSheet(caseId, chId) {
    var c = caseById(caseId);
    if (!c) return;
    var d = c.channels[chId];
    var info = channelById(chId);
    editing = { caseId: caseId, channel: chId };
    var hasTitle = Object.prototype.hasOwnProperty.call(d, 'title');
    openSheet(
      info.full + ' 초안 수정',
      '<p class="ts-lead">' + esc(c.title) + ' · ' + esc(c.dong) + ' · 사진 ' + c.photos.length + '장</p>' +
      (hasTitle ? '<div class="sheet-label"><span>제목</span><b id="sheet-title-count">' + (d.title || '').length + '자' +
        (info.titleLimit ? ' / ' + info.titleLimit + '자' : '') + '</b></div>' +
        '<input class="sheet-input" id="sheet-title-input" value="' + esc(d.title || '') + '" maxlength="160" />' : '') +
      '<div class="sheet-label"><span>본문</span><b id="sheet-body-count">' + (d.text || '').length + '자' +
        (info.bodyLimit ? ' / ' + info.bodyLimit + '자' : '') + '</b></div>' +
      '<textarea class="sheet-area" id="sheet-text-area" spellcheck="false">' + esc(d.text || '') + '</textarea>' +
      '<div class="sheet-guard" id="sheet-guard"></div>',
      '<button class="btn" data-act="sheet-close">취소</button>' +
      '<button class="btn btn-primary" data-act="sheet-save">' + icon('check') + '저장</button>',
      { kicker: '초안 가드가 저장 전에 검사합니다' }
    );
    updateSheetGuard();
  }

  function updateSheetGuard() {
    var area = el('sheet-text-area');
    var titleInput = el('sheet-title-input');
    if (!area) return;
    var issues = guardCheck(((titleInput && titleInput.value) || '') + '\n' + area.value);
    var box = el('sheet-guard');
    if (box) {
      box.innerHTML = issues.length
        ? issues.map(function (m) { return '<div class="guard-line">' + icon('alert') + '<span>' + esc(m) + '</span></div>'; }).join('')
        : '<div class="guard-ok">' + icon('shield') + '<span>필수 규칙을 모두 통과했어요 (동·호수 없음 · 금지 문구 없음 · 연락처 정상)</span></div>';
    }
    var bc = el('sheet-body-count');
    if (bc) {
      var info = editing ? channelById(editing.channel) : {};
      bc.textContent = area.value.length + '자' + (info.bodyLimit ? ' / ' + info.bodyLimit + '자' : '');
    }
    var tc = el('sheet-title-count');
    if (tc && titleInput) {
      var inf = editing ? channelById(editing.channel) : {};
      tc.textContent = titleInput.value.length + '자' + (inf.titleLimit ? ' / ' + inf.titleLimit + '자' : '');
    }
  }

  function saveSheet() {
    if (!editing) return;
    var c = caseById(editing.caseId);
    if (!c) return;
    var d = c.channels[editing.channel];
    var titleInput = el('sheet-title-input');
    var area = el('sheet-text-area');
    if (titleInput) d.title = titleInput.value;
    d.text = area.value;
    var chName = channelById(editing.channel).name;
    persist();
    closeSheet();
    render();
    toast(chName + ' 초안을 저장했어요');
  }

  function openPhotoSheet(caseId, idx) {
    var c = caseById(caseId);
    if (!c) return;
    var p = c.photos[idx];
    if (!p) return;
    openSheet(
      c.title + ' · ' + (p.phase === 'before' ? '시공 전' : '시공 후'),
      '<div class="photo-big photo-art"><span class="photo-img">' + artSvg(photoArt(p, c), p.phase !== 'before') + '</span><span class="photo-phase">' + (p.phase === 'before' ? '전' : '후') + '</span></div>' +
      '<p class="photo-big-cap">' + esc(p.caption) + ' · ' + esc(artKindLabel(photoArt(p, c))) + ' 공정 일러스트 · ' + mdLabel(c.date) + ' · ' + esc(c.dong) + '</p>' +
      '<div class="guard-ok" style="margin-top:10px">' + icon('shield') + '<span>동·호수 노출 없음 · 게시본은 EXIF/GPS를 지운 사본입니다</span></div>',
      '<button class="btn btn-primary" data-act="sheet-close">' + icon('check') + '확인</button>',
      { kicker: '현장 사진' }
    );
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
            '<button class="btn btn-primary btn-sm" data-act="approve" data-id="' + esc(a.id) + '">' + icon('check') + '승인 실행</button>' +
            '<button class="btn btn-sm" data-act="defer" data-id="' + esc(a.id) + '">보류</button>' +
          '</div>' +
        '</div>';
    }).join('');
    openSheet(n + '단계 승인', body, '<button class="btn" data-act="sheet-close">닫기</button>', { kicker: mdLabel(ui.date) + ' · ' + stepMeta(n).title });
  }

  /* ── 7. 동작 ─────────────────────────────────────────────────────── */
  function runStep(n) {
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

  function pickTeam(pref) {
    if (pref && pref !== 'auto') {
      var named = teamById(pref);
      if (named && named.id) return named;
    }
    var live = S.teams.filter(function (t) { return t.state !== 'limit' && t.id !== 'lead'; });
    if (!live.length) live = S.teams.slice();
    live.sort(function (a, b) { return a.usage - b.usage; });
    return live[0] || teamById('lead');
  }

  /* 실행 유형에 맞는 기본 담당 팀 — 대표님이 팀을 직접 고르면 그 선택을 존중합니다. */
  function autoTeamFor(kind) {
    if (kind === 'content') return 'promo';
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
    var limited = team.usage >= teamLimitPct();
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
    bud.used = bud.limit ? Math.min(bud.limit, bud.used + 1) : bud.used + 1;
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
      (r.limited ? ' (한도 대기 — 재개 후 실행)' : '') + ' · ' + r.stored, r.limited ? 'alert' : '');
  }

  function addOrder() {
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
    var opts = [['auto', '총괄 팀장 자동 배분']].concat(S.teams.map(function (t) { return [t.id, t.name]; }))
      .map(function (p) { return '<option value="' + esc(p[0]) + '">' + esc(p[1]) + '</option>'; }).join('');
    var body = '' +
      '<div class="ai-order">' +
        '<div class="ai-order-top">' + icon('bolt') + '<b>24시 AI에 지시</b>' +
          '<small>실행 유형을 고르면 서버가 실제로 일하고, 상세는 결과·승인함에 남습니다</small></div>' +
        '<label class="sheet-label" for="ai-input"><span>지시 내용</span><b>한 줄이면 충분합니다</b></label>' +
        '<textarea class="sheet-area ai-order-area" id="ai-input" maxlength="300" spellcheck="false" placeholder="예: 대종로 방수 2차 사진으로 쇼츠 초안 만들어 줘"></textarea>' +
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

    if (out && out.type === 'promo') {
      var c = caseById(out.caseId);
      if (c) {
        var bad = firstBadChannel(c);
        if (bad) return { ok: false, reason: 'guard', channel: bad, caseId: c.id, title: a.title };
        Object.keys(c.channels).forEach(function (k) { c.channels[k].status = 'done'; });
        (S.channels || []).forEach(function (ch) {
          if (c.channels[ch.id] && ch.limit) ch.used = Math.min(ch.limit, (ch.used || 0) + 1);
        });
      }
    }

    a.status = 'done';
    a.doneAt = nowHM();
    if (out) { out.status = 'done'; out.doneAt = nowHM(); }
    var bud = S.settings.budget;
    bud.used = bud.limit ? Math.min(bud.limit, bud.used + 1) : bud.used + 1;
    pushShift('대표 승인 → 실행 · ' + a.title);
    if (out && out.type === 'promo') {
      pushShift('피클 채널 실행 · 7채널 예약 등록 (유튜브 10:30)');
    }
    return { ok: true, title: a.title };
  }

  function approve(id) {
    var r = approveCore(id);
    if (!r.ok && r.reason === 'guard') {
      persist();
      toast('가드에 걸린 채널이 있어요 — 먼저 고쳐 주세요', 'alert');
      openDraftSheet(r.caseId, r.channel);
      return;
    }
    persist();
    closeSheet();
    render();
    if (r.ok) {
      toast(r.title + ' — 승인해서 실행했어요 · ' + bkDecide(id, 'approve', r.title));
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

  function noticeText(site) {
    var rest = Math.max(0, site.quote - site.paid);
    return [
      '안녕하세요, 만물인테리어입니다.',
      site.dong + ' ' + site.title + ' 공사 관련해 안내드립니다.',
      '',
      '· 공사 완료: ' + site.doneAt,
      '· 보증 기간: ' + site.warrantyUntil + '까지 (' + site.warrantyMonths + '개월)',
      rest > 0 ? '· 남은 금액: ' + won(rest) : '· 정산 완료: ' + won(site.paid),
      rest > 0 ? '· 입금 계좌: 문자로 안내드린 계좌와 같습니다' : '',
      '· 문의: ' + S.settings.contact,
      '',
      '작업 사진도 함께 보내드립니다. 불편한 점 있으시면 언제든 연락 주세요.',
      '감사합니다.'
    ].filter(function (x, i) { return x !== '' || i < 3; }).join('\n');
  }
  function noticeBundle(o) {
    var sites = (o.sites || []).map(siteById).filter(function (s) { return s.id; });
    return sites.map(noticeText).join('\n\n─ ─ ─\n\n');
  }

  function outputCopyText(o) {
    if (o.type === 'promo') {
      var c = caseById(o.caseId);
      if (!c) return o.title;
      var order = ['danggeun', 'kakaomap', 'meta', 'threads', 'instagram', 'youtube', 'manmool'];
      return order.filter(function (k) { return c.channels[k]; }).map(function (k) {
        var info = channelById(k);
        var d = c.channels[k];
        return '[' + info.name + ']\n' + (d.title ? d.title + '\n' : '') + d.text;
      }).join('\n\n──────\n\n');
    }
    if (o.type === 'notice') return noticeBundle(o);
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

  /* 커맨드 팔레트 · 퀵 액션 · 핸드오프 · 미리보기 재생 */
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
      (h.caseId && caseById(h.caseId)
        ? '<button class="pv-cta" data-act="preview" data-case="' + esc(h.caseId) + '">' + icon('compare') + '연결된 사례 · ' + esc(caseById(h.caseId).title) + '</button>'
        : '') +
      (h.outputId && outputById(h.outputId) ? (function (o) {
        var act = o.type === 'promo' ? 'preview' : o.type === 'pr' ? 'pr-open' : 'out-edit';
        var attr = o.type === 'promo' ? ' data-case="' + esc(o.caseId || '') + '"' : ' data-id="' + esc(o.id) + '"';
        return '<button class="pv-cta" data-act="' + act + '"' + attr + '>' + icon('inbox') + '연결된 결과 · ' + esc(o.title) + '</button>';
      })(outputById(h.outputId)) : '');

    var foot = '<button class="btn" data-act="sheet-close">닫기</button>';
    if (h.status === 'wait') foot += '<button class="btn btn-primary" data-act="go-close" data-tab="outputs" data-filter="pending">' + icon('approve') + '승인함에서 결정</button>';

    openSheet('핸드오프 상세', body, foot, { kicker: 'AI 팀 · ' + from + ' → ' + to });
  }

  function stopReel() {
    if (ui.reel && ui.reel.timer) { window.clearInterval(ui.reel.timer); ui.reel.timer = null; }
  }
  function reelChapterAt(sec) {
    var r = ui.reel;
    if (!r) return null;
    var found = r.chapters[0];
    r.chapters.forEach(function (c) { if (sec >= c.sec) found = c; });
    return found;
  }
  function updateReelDom() {
    var r = ui.reel;
    if (!r) return;
    var pct = Math.min(100, r.total ? r.sec / r.total * 100 : 0);
    var bar = el('pv-prog-bar');
    if (bar) bar.style.width = pct.toFixed(2) + '%';
    var time = el('pv-time');
    if (time) time.textContent = fmtSec(r.sec) + ' / ' + fmtSec(r.total);
    var sub = el('pv-sub');
    var chap = reelChapterAt(r.sec);
    if (sub && chap) sub.textContent = chap.label;
    var btn = document.querySelector('[data-act="pv-play"]');
    if (btn) {
      btn.setAttribute('aria-pressed', r.timer ? 'true' : 'false');
      btn.innerHTML = '<svg><use href="#i-' + (r.timer ? 'pause' : 'play') + '"/></svg>';
    }
    document.querySelectorAll('.pv-chap').forEach(function (b) {
      var s = Number(b.getAttribute('data-sec'));
      b.classList.toggle('on', !!chap && s === chap.sec);
    });
  }
  function toggleReel() {
    if (!ui.reel) return;
    if (ui.reel.timer) { stopReel(); updateReelDom(); return; }
    if (ui.reel.sec >= ui.reel.total) ui.reel.sec = 0;
    ui.reel.timer = window.setInterval(function () {
      if (!ui.reel) return;
      ui.reel.sec = Math.min(ui.reel.total, ui.reel.sec + 1);
      if (ui.reel.sec >= ui.reel.total) stopReel();
      updateReelDom();
    }, 200);
    updateReelDom();
  }
  function seekReel(sec) {
    if (!ui.reel) return;
    ui.reel.sec = Math.max(0, Math.min(ui.reel.total, Number(sec) || 0));
    updateReelDom();
  }

  function setBaPos(pos) {
    var wrap = el('ba-wrap');
    var v = Math.max(0, Math.min(100, Number(pos)));
    if (wrap) wrap.style.setProperty('--pos', v + '%');
    var c = document.querySelector('[data-act="ba"]');
    var caseId = c ? c.getAttribute('data-case') : '';
    if (caseId) {
      if (!ui.ba[caseId]) ui.ba[caseId] = { pair: 0, pos: 55 };
      ui.ba[caseId].pos = v;
    }
  }
  function setBaPair(caseId, ch, i) {
    if (!ui.ba[caseId]) ui.ba[caseId] = { pair: 0, pos: 55 };
    ui.ba[caseId].pair = Number(i) || 0;
    openPreviewSheet(caseId, ch);
  }

  function setAutonomy(id, mode) {
    var row = ((S.settings.autonomy) || []).filter(function (x) { return x.id === id; })[0];
    if (!row) return;
    var hard = ['publish', 'notice', 'merge', 'call', 'pay'].indexOf(id) >= 0;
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

  function addPhrase(text) {
    var val = String(text || '').trim();
    if (!val) { toast('금지할 문구를 입력해 주세요', 'alert'); return; }
    if ((S.settings.phrases || []).indexOf(val) >= 0) { toast('이미 등록된 문구예요', 'alert'); return; }
    S.settings.phrases.push(val);
    var y = window.scrollY;
    persist();
    render();
    window.scrollTo(0, y);
    toast('"' + val + '" 문구를 금지 목록에 넣었어요 · 승인함 가드에 바로 적용');
  }

  function paletteData() {
    var items = [];
    var tabIcon = { loop: 'loop', team: 'users', outputs: 'inbox', settings: 'gear' };
    TABS.forEach(function (t) {
      items.push({ kind: '화면', icon: tabIcon[t], label: TAB_META[t].title, meta: TAB_META[t].eyebrow, keys: t + ' ' + TAB_META[t].title, run: function () { go(t); } });
    });
    (S.cases || []).forEach(function (c) {
      items.push({
        kind: '현장', icon: 'image', label: c.title, meta: c.dong + ' · ' + c.trade + ' · 사진 ' + c.photos.length + '장',
        keys: c.dong + ' ' + c.trade + ' ' + c.title,
        run: function () { openPreviewSheet(c.id, ''); }
      });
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
        kind: '팀원', icon: 'users', label: t.who + ' · ' + t.name, meta: t.area + ' · ' + teamStateLabel(t.state) + ' · ' + usageText(t),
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
    }).join('') : '<div class="cmdk-empty">' + icon('search') + '<b>찾는 것이 없어요</b><small>현장명 · 태스크 · 팀원 이름 · PR 번호로 다시 쳐 보세요.</small></div>';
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
    var input = el('contact-input');
    if (input) {
      var v = input.value.trim();
      if (!/^0\d{1,2}-?\d{3,4}-?\d{4}$/.test(v)) { toast('연락처 형식을 확인해 주세요', 'alert'); return; }
      S.settings.contact = v;
    }
    persist();
    render();
    toast('설정을 저장했어요');
  }

  function refreshLive() {
    if (!window.fetch) { toast('이 브라우저에서는 새로고침을 지원하지 않아요', 'alert'); return; }
    toast('LIVE 데이터를 다시 읽는 중…');
    fetch('data/live-state.json?t=' + Date.now(), { cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (state) {
        if (!state || !state.loops || !state.teams) throw new Error('LIVE 상태 형식이 아닙니다');
        DEMO = JSON.parse(JSON.stringify(state));
        ANCHOR = DEMO.demoDate || ANCHOR;
        META = state.live || {};
        window.JIN_META = META;
        S = JSON.parse(JSON.stringify(DEMO));
        ui.date = ANCHOR;
        ui.ba = {};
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
      case 'run-copy': runCopy(); break;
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
      case 'account-usage-refresh': bkLoadAccountUsage(); break;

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
      case 'pv-play': toggleReel(); break;
      case 'pv-seek': seekReel(t.getAttribute('data-sec')); break;
      case 'ba-pair': setBaPair(t.getAttribute('data-case'), t.getAttribute('data-ch'), t.getAttribute('data-pair')); break;
      case 'sheet-save': saveSheet(); break;

      case 'go': go(t.getAttribute('data-tab'), { filter: t.getAttribute('data-filter') || '' }); break;
      case 'go-close':
        closeSheet();
        go(t.getAttribute('data-tab'), { filter: t.getAttribute('data-filter') || '' });
        break;

      case 'date': {
        var d = t.getAttribute('data-date');
        if (!S.loops[d]) { toast('이 날짜 루프는 아직 없어요', 'alert'); break; }
        ui.date = d;
        persist(); render();
        window.scrollTo(0, 0);
        toast(mdLabel(d) + ' ' + dayLabel(d) + '요일 루프를 열었어요');
        break;
      }

      case 'step-scroll': {
        var target = el('step-' + t.getAttribute('data-n'));
        if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        break;
      }

      case 'step-run': runStep(Number(t.getAttribute('data-n'))); break;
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
        team.state = team.state === 'idle' ? 'working' : 'idle';
        pushShift((team.state === 'working' ? '재개' : '일시정지') + ' · ' + team.who);
        persist(); render(); openTeamSheet(tid);
        toast(team.who + ' ' + (team.state === 'working' ? '가동을 재개했어요' : '일시정지했어요'));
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

      case 'pipe-open': openPipelineSheet(t.getAttribute('data-id')); break;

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
        else { o.status = 'done'; pushShift('대표 승인 → 실행 · ' + o.title); persist(); closeSheet(); render(); toast(o.title + ' — 승인했어요 · ' + bkDecide(o.id, 'approve', o.title)); }
        break;
      }

      case 'out-hold': outHold(t.getAttribute('data-id')); break;
      case 'out-restore': outRestore(t.getAttribute('data-id')); break;
      case 'out-copy': copyOutput(t.getAttribute('data-id')); break;

      case 'out-edit': {
        var oo = outputById(t.getAttribute('data-id'));
        if (!oo) break;
        if (oo.type === 'promo' && oo.caseId) openDraftSheet(oo.caseId, 'danggeun');
        else if (oo.type === 'notice') openNoticeSheet(oo.id);
        else if (oo.type === 'pr') openPrSheet(oo.id);
        else toast('이 결과는 초안 수정이 필요 없어요');
        break;
      }

      case 'preview': openPreviewSheet(t.getAttribute('data-case'), t.getAttribute('data-ch') || ''); break;
      case 'pv-ch': openPreviewSheet(t.getAttribute('data-case'), t.getAttribute('data-ch')); break;

      case 'pv-copy': {
        var pc = caseById(t.getAttribute('data-case'));
        var pch = t.getAttribute('data-ch');
        if (!pc) break;
        var pd = pc.channels[pch];
        var pInfo = channelById(pch);
        copyText('[' + pInfo.name + ']\n' + (pd.title ? pd.title + '\n' : '') + pd.text).then(function (ok) {
          toast(ok ? pInfo.name + ' 문구를 복사했어요' : '복사가 막혔어요 — 시트에서 직접 선택해 주세요', ok ? '' : 'alert');
        });
        break;
      }

      case 'draft-open': openDraftSheet(t.getAttribute('data-case'), t.getAttribute('data-ch')); break;
      case 'out-photo': openPhotoSheet(t.getAttribute('data-case'), Number(t.getAttribute('data-idx'))); break;

      case 'site-open': {
        var sc2 = t.getAttribute('data-case');
        if (sc2 && caseById(sc2)) openPreviewSheet(sc2, '');
        else toast(t.getAttribute('data-name') + ' · ' + t.getAttribute('data-time') + ' 방문');
        break;
      }

      case 'notice-open': openNoticeSheet(t.getAttribute('data-id')); break;
      case 'notice-copy': {
        var st2 = siteById(t.getAttribute('data-site'));
        if (!st2.id) break;
        copyText(noticeText(st2)).then(function (ok) { toast(ok ? '안내문을 복사했어요' : '복사가 막혔어요', ok ? '' : 'alert'); });
        break;
      }
      case 'notice-copy-all': {
        var on2 = outputById(t.getAttribute('data-id'));
        if (!on2) break;
        copyText(noticeBundle(on2)).then(function (ok) { toast(ok ? '안내문 2건을 복사했어요' : '복사가 막혔어요', ok ? '' : 'alert'); });
        break;
      }

      case 'pr-open': openPrSheet(t.getAttribute('data-id')); break;

      case 'bulk-open': openBulkSheet(); break;
      case 'bulk-approve': {
        var boxes = Array.prototype.slice.call(document.querySelectorAll('[data-bulk-id]:checked'));
        if (!boxes.length) { toast('승인할 건을 선택해 주세요', 'alert'); break; }
        var ok = 0, skip = 0, firstBad = null;
        boxes.forEach(function (b) {
          var bid = b.getAttribute('data-bulk-id');
          var r = approveCore(bid);
          if (r.ok) { ok++; bkDecide(bid, 'approve', r.title); }
          else { skip++; if (r.reason === 'guard' && !firstBad) firstBad = r; }
        });
        persist(); closeSheet(); render();
        toast(ok + '건을 승인했어요' + (skip ? ' · ' + skip + '건은 가드 확인 필요' : '') + ' · ' + (BK.state === 'server' ? '서버 기록됨' : '브라우저 임시 저장'), skip ? 'alert' : '');
        if (firstBad) openDraftSheet(firstBad.caseId, firstBad.channel);
        break;
      }

      case 'approve': approve(t.getAttribute('data-id')); break;
      case 'defer': defer(t.getAttribute('data-id')); break;

      case 'sched-toggle': {
        var sc3 = scheduleOf(Number(t.getAttribute('data-n')));
        if (!sc3) break;
        sc3.on = !sc3.on;
        persist(); render();
        toast(stepMeta(sc3.n).title + ' ' + (sc3.on ? '자동 실행 켜짐' : '꺼짐'));
        break;
      }

      case 'limit-toggle':
        S.settings.limit.autoSwitch = !S.settings.limit.autoSwitch;
        persist(); render();
        toast('한도 교대 규칙 ' + (S.settings.limit.autoSwitch ? '켜짐' : '꺼짐'));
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

      case 'conn-toggle': {
        var cid = t.getAttribute('data-id');
        var conn = S.settings.connections.filter(function (x) { return x.id === cid; })[0];
        if (!conn) break;
        if (conn.state === 'off') { conn.state = 'on'; toast(conn.name + ' 연결 표시를 켰어요 — 실제 연결은 Jin 설정에서 바뀝니다'); }
        else if (conn.state === 'check' || conn.state === 'limit') { toast(conn.name + '은(는) 확인이 필요해 연결을 유지했어요', 'alert'); break; }
        else { conn.state = 'off'; toast(conn.name + ' 연결 표시를 껐어요 — 실제 연결은 Jin 설정에서 바뀝니다'); }
        persist(); render();
        break;
      }

      case 'rule-toggle': {
        var rid = t.getAttribute('data-id');
        var rule = S.settings.rules.filter(function (x) { return x.id === rid; })[0];
        if (!rule) break;
        rule.on = !rule.on;
        persist(); render();
        toast(rule.label + ' ' + (rule.on ? '켜짐' : '꺼짐'));
        break;
      }

      case 'auto-toggle':
        S.settings.newPhotoAuto = !S.settings.newPhotoAuto;
        persist(); render();
        toast('새 사진 자동 초안 ' + (S.settings.newPhotoAuto ? '켜짐' : '꺼짐'));
        break;

      case 'phrase-add': {
        var pi = el('phrase-input');
        if (!pi) break;
        addPhrase(pi.value);
        break;
      }

      case 'phrase-preset': addPhrase(t.getAttribute('data-text')); break;

      case 'phrase-remove': {
        var idx = Number(t.getAttribute('data-idx'));
        var removed = S.settings.phrases.splice(idx, 1)[0];
        persist(); render();
        toast('"' + removed + '" 문구를 뺐어요');
        break;
      }

      case 'contact-save': saveSettings(); break;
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
        stopReel();
        S = JSON.parse(JSON.stringify(DEMO));
        ui.resetArmed = false;
        ui.date = ANCHOR;
        ui.teamFilter = 'all';
        ui.outFilter = 'all';
        ui.ba = {};
        ui.probe = '';
        ui.reel = null;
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
    if (id === 'sheet-text-area' || id === 'sheet-title-input') updateSheetGuard();
    if (id === 'guard-probe') {
      ui.probe = e.target.value;
      var box = el('guard-probe-out');
      if (box) box.innerHTML = probeResult(ui.probe);
      return;
    }
    if (id === 'ba-range') { setBaPos(e.target.value); return; }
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

    if (act === 'check') {
      var id = t.getAttribute('data-id');
      var st = checkState();
      st[id] = !!t.checked;
      persist();
      render();
      var n = String(id).indexOf('st2') === 0 ? 2 : 3;
      var total = checkList(n).length;
      var got = checkedCount(n);
      if (got === total) toast(n + '단계 체크리스트를 다 마쳤어요');
      return;
    }

    if (act === 'sched-interval') {
      var iv = Number(t.value);
      if (!iv) return;
      bkSchedPost({ sync_interval_min: iv }, '동기화 주기를 ' + iv + '분으로 바꿨어요');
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
    if (e.key === 'Enter' && e.target && e.target.id === 'phrase-input') {
      var btn = document.querySelector('[data-act="phrase-add"]');
      if (btn) btn.click();
      return;
    }
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && e.target && e.target.id === 'ai-input') {
      e.preventDefault();
      submitAiOrder();
      return;
    }
    var tag = (e.target && e.target.tagName) || '';
    if (/INPUT|TEXTAREA|SELECT/.test(tag)) return;
    if (e.key >= '1' && e.key <= '4') {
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
    sched: null,            /* GET /api/scheduler 결과 (설정 · 지금 단계 · 팀 사용률) */
    loopRules: null,        /* v5.6 GET/POST /api/runtime 의 loop_rules */
    accountUsage: null,     /* GET /api/account-usage · 요약과 상세에 같은 기록 사용 */
    accountUsageRequest: null,
    accountUsageAt: 0,
    doctor: null,           /* GET /api/doctor 결과 */
    doctorAt: 0,
    pollTimer: 0,
    pollBusy: false,
    schedBusy: false
  };
  var BK_TIMEOUT = 4500;

  function bkJson(path, opts) {
    if (!window.fetch) return Promise.reject(new Error('fetch 를 지원하지 않는 브라우저입니다'));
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

  function bkLog(kind, message, detail) {
    BK.local.unshift({ at: nowHM(), kind: kind, message: message, detail: detail || '', ok: kind !== 'error' });
    BK.local = BK.local.slice(0, 40);
    bkUpdateBadges();
    if (BK.open) bkRenderLog();
  }

  function bkLines() { return BK.state === 'server' ? BK.logs : BK.local; }

  function bkSetState(state, note) {
    BK.state = state;
    var badge = el('conn-badge');
    if (badge) {
      badge.setAttribute('data-state', state);
      badge.title = note || (state === 'server'
        ? '로컬 백엔드(server.py) 연결됨 · 서버 저장 · 실시간 실행 로그'
        : state === 'static'
          ? '정적 미리보기 — server.py 가 없어 브라우저(localStorage)에만 저장합니다'
          : '백엔드 연결을 확인하는 중입니다');
      var txt = el('conn-text');
      if (txt) txt.textContent = state === 'server' ? '서버 연결됨' : state === 'static' ? '정적 미리보기' : '연결 확인 중';
      badge.setAttribute('aria-label', '백엔드 상태: ' + (state === 'server' ? '서버 연결됨' : state === 'static' ? '정적 미리보기' : '연결 확인 중'));
    }
    document.body.setAttribute('data-backend', state);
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
      bkSetState('server', '로컬 백엔드 연결됨 · 포트 ' + doc.port + ' · Python ' + doc.python);
      bkLog('server', '백엔드 연결됨 · 포트 ' + doc.port, '마지막 동기화 ' + ((doc.live && doc.live.generatedLabel) || '—'));
      bkLoadLogs();
      bkLoadRuntime();
      bkLoadQueue();
      bkLoadRuns();
      bkLoadAccountUsage();
      bkPollStart();
      bkLoadDoctor();
      render();
    }).catch(function () {
      BK.health = null;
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
      checklist: (S.today && S.today.checks) || {},
      settings: {
        autonomy: st.autonomy || [],
        phrases: st.phrases || [],
        limit: st.limit || {},
        contact: st.contact || '',
        schedule: st.schedule || [],
        newPhotoAuto: !!st.newPhotoAuto
      },
      ui: { tab: ui.tab, date: ui.date }
    };
  }

  function bkPushRuntime() {
    /* 서버 상태를 읽기 전(BK.loaded=false)에는 보내지 않습니다 —
       막 새로고침한 화면이 빈 지시 목록으로 서버 기록을 덮어쓰지 않도록. */
    if (BK.state !== 'server' || !BK.loaded) return;
    window.clearTimeout(BK.pushTimer);
    BK.pushTimer = window.setTimeout(bkPushNow, 450);
  }

  function bkPushNow() {
    if (BK.state !== 'server') return;
    window.clearTimeout(BK.pushTimer);
    bkJson('/api/runtime', { method: 'POST', body: JSON.stringify(bkRuntimePayload()) }).then(function (doc) {
      if (doc && doc.ok) {
        BK.savedAt = doc.savedAt || BK.savedAt;
        BK.runtime = doc.runtime || BK.runtime;
        bkUpdateBadges();
      }
    }).catch(function () { /* 조용히 — 다음 상태 변화에서 다시 시도합니다 */ });
  }

  /* 새로고침·다른 브라우저에서도 서버에 남은 상태를 되살립니다. */
  function bkApplyRuntime(rt) {
    if (!rt) return false;
    var changed = false;
    var i, k;

    if (rt.checklist && typeof rt.checklist === 'object') {
      var checks = checkState();
      Object.keys(rt.checklist).forEach(function (id) {
        if (rt.checklist[id] && !checks[id]) { checks[id] = true; changed = true; }
      });
    }

    var s = rt.settings || {};
    if (Array.isArray(s.autonomy)) {
      s.autonomy.forEach(function (row) {
        var t = (S.settings.autonomy || []).filter(function (x) { return x.id === row.id; })[0];
        if (t && row.mode && t.mode !== row.mode) { t.mode = row.mode; changed = true; }
      });
    }
    if (Array.isArray(s.phrases)) {
      if (!Array.isArray(S.settings.phrases)) S.settings.phrases = [];
      s.phrases.forEach(function (p) {
        if (p && S.settings.phrases.indexOf(p) < 0) { S.settings.phrases.push(p); changed = true; }
      });
    }
    if (s.limit && typeof s.limit.threshold === 'number' && S.settings.limit && S.settings.limit.threshold !== s.limit.threshold) {
      S.settings.limit.threshold = s.limit.threshold;
      changed = true;
    }
    if (s.contact && S.settings.contact !== s.contact) { S.settings.contact = s.contact; changed = true; }
    if (typeof s.newPhotoAuto === 'boolean' && S.settings.newPhotoAuto !== s.newPhotoAuto) {
      S.settings.newPhotoAuto = s.newPhotoAuto; changed = true;
    }
    if (Array.isArray(s.schedule)) {
      s.schedule.forEach(function (row) {
        var t = ((S.settings.schedule) || []).filter(function (x) { return x.n === row.n; })[0];
        if (t && row.start && t.start !== row.start) { t.start = row.start; changed = true; }
      });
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
    return ({ queued: '대기', running: '진행 중', done: '완료', failed: '오류', canceled: '취소' })[it.status] || '';
  }

  function bkQueueRow(it) {
    var s = Q_STATUS[it.status] || { label: it.status || '—', tone: 'idle' };
    var sub = [];
    if (it.executor_who) sub.push(it.executor_who);
    if (it.handoff && it.handoff.from && it.handoff.from !== it.handoff.to) {
      sub.push('한도 교대 ' + it.handoff.fromWho + '→' + it.handoff.toWho);
    }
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
      acts += '<button class="btn btn-sm btn-ghost sq-act" data-act="run-open" data-run="' + esc(it.run_id) + '" data-id="' + esc(it.id) + '" title="AI 실행 상세 · 터미널 출력 · diff · 초안">' + icon('eye') + '상세·결과</button>';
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
      if (Date.now() - (BK.runsAt || 0) > 5000) bkLoadRuns();
    }).catch(function () { BK.pollBusy = false; });
  }

  function bkPollStart() {
    if (BK.pollTimer) return;
    BK.pollTimer = window.setInterval(function () {
      if (BK.state !== 'server' || document.hidden) return;
      bkLoadQueue();
      if (Date.now() - BK.accountUsageAt >= 30000) bkLoadAccountUsage();
    }, 2500);
  }

  /* ── 자동 루프 바 ── */
  function bkSchedDoc() { return (BK.sched && BK.sched.scheduler) || null; }
  function bkSchedStage() { return (BK.sched && BK.sched.stage) || {}; }

  function accountUsageLabel(account) {
    if (account.usedPct != null) return (account.provider === 'claudeAgent' ? '사용 ' : '') + account.usedPct + '%';
    if (account.windows.length) return '새 기록 대기';
    return account.provider === 'claudeAgent' ? '구독 한도 확인 불가' : '최근 기록 없음';
  }

  function accountUsageAtLimit(account) {
    return account.usedPct === 100;
  }

  function bkAccountUsageSummary() {
    var doc = BK.accountUsage;
    if (!doc) {
      return '<div class="sb-usage-top"><span>AI 계정 사용률</span></div>' +
        '<div class="sb-teams"><span class="sb-team">' +
        (BK.accountUsageRequest || !BK.accountUsageAt ? '계정 기록 확인 중' : '계정 기록 확인 불가') +
        '</span><span class="sb-team"><em>클로드</em><b>구독 한도 확인 불가</b></span></div>';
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
      return '<div class="sb-team' + (accountUsageAtLimit(account) ? ' hot' : '') + '">' +
        '<div class="sb-account"><em>' + esc(label) + '</em><b>' + esc(accountUsageLabel(account)) + '</b></div>' +
        (resets || '<div class="sb-reset">초기화 기록 없음</div>') + '</div>';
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
    var stageTxt = stage && stage.n ? (stage.n + '단계 ' + (stage.title || '')) : '단계 확인 중';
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
        '<div class="sc-field"><span>지금 단계</span><b>' + esc((stage.n ? stage.n + '단계 ' : '—') + (stage.title || '')) + '</b></div>' +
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
        '<span class="sc-hint">' + icon('shield') + '읽기 · 생성만 합니다. 게시 · 전송 · 결제는 승인 뒤에만.</span>' +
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

  function bkLoadAccountUsage() {
    if (BK.state !== 'server' || BK.accountUsageRequest) return;
    BK.accountUsageRequest = bkJson('/api/account-usage', { timeout: 15000 }).then(function (doc) {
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
      return '<article class="account-usage-card"><header><strong>' + esc(label) + '</strong>' +
        '<b class="' + (aboveLimit ? 'hot' : '') + '">' + esc(accountUsageLabel(account)) + '</b></header>' +
        (value == null ? '' : '<div class="meter"><i class="' + (aboveLimit ? 'hot' : '') + '" style="width:' +
          Math.max(0, Math.min(100, value)) + '%"></i></div>') +
        '<ul>' + (account.windows.length ? account.windows.map(function (window) {
          return accountUsageWindow(window, isClaude);
        }).join('') :
          '<li>계정 사용량 기록이 없습니다.</li>') + '</ul>' + detail + '</article>';
    }).join('');
    host.innerHTML = '<p class="meter-note">최근 계정 기록 · 한국시간 ' + esc(accountUsageTime(doc.checkedAt)) +
      ' 확인</p><div class="account-usage-grid">' + cards + '</div>';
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
        '<span>server.py 를 켜면 이 PC 의 Python · Git · gog · gh · 날씨 · Claude/Codex CLI · 저장소 쓰기 · 포트를 한 번에 점검합니다.</span></p>';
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
  var RUN_SHEET = { doc: null, draft: '', qid: '', round: 0 };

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
      '<span class="sub">' + (BK.state === 'server' ? '최근 실행 · 상세에서 출력 · diff · 초안' : '서버를 켜면 실행 상세가 이곳에 쌓입니다') + '</span></div>' +
      '<div id="runs-body"></div>' +
    '</section>';
  }

  function bkRenderRuns() {
    var host = el('runs-body');
    if (!host) return;
    if (BK.state !== 'server') {
      host.innerHTML = '<p class="sq-static">' + icon('cloud') +
        '<span>server.py 를 켜면 <b>코딩·테스트</b>와 <b>사례·초안</b> 실행이 실제 결과와 함께 이곳에 쌓이고,<br>모드 · 터미널 출력 · git diff · 초안 본문 · 재실행을 상세에서 바로 봅니다.</span></p>';
      return;
    }
    var list = BK.runs || [];
    if (!list.length) {
      host.innerHTML = '<div class="sq-empty">' + icon('list') + '<b>아직 실행 기록이 없어요</b>' +
        '<small>팀에 <b>코딩·테스트</b> 또는 <b>사례·초안</b>으로 지시하면 여기에 결과가 쌓입니다.</small></div>';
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

  function runGuardChips(g) {
    g = g || {};
    if (!g.checked) return '';
    return '<div class="run-guard">' +
      (g.ok
        ? '<span class="gc ok">' + icon('shield') + '가드 통과</span>'
        : '<span class="gc bad">' + icon('alert') + '가드 확인 필요 · ' + esc((g.problems || []).join(', ')) + '</span>') +
      '<span class="gc ' + (g.dongho ? 'bad' : 'ok') + '">동·호수 ' + (g.dongho || 0) + '</span>' +
      '<span class="gc ' + ((g.phrases || []).length ? 'bad' : 'ok') + '">금지 문구 ' + ((g.phrases || []).length || 0) + '</span>' +
      '<span class="gc ' + ((g.names || []).length ? 'bad' : 'ok') + '">고객명·원청명 ' + ((g.names || []).length || 0) + '</span>' +
      '<span class="gc ' + (g.phones ? 'bad' : 'ok') + '">연락처 ' + (g.phones || 0) + '</span>' +
    '</div>';
  }

  function runDraftBox(run, text) {
    var gen = (run && run.generated) || {};
    if (!gen.id) return '';
    var html = '<p class="run-label">' + icon('doc') + '생성된 초안 <em>' + esc(gen.path || ('data/generated/' + gen.id + '.md')) + '</em></p>';
    html += runGuardChips(run.guard);
    if (text == null) {
      html += '<p class="run-loading sm">' + icon('clock') + '<span>초안 본문을 불러오는 중입니다…</span></p>';
    } else {
      html += '<pre class="run-pre run-draft" id="run-draft-text">' + esc(text) + '</pre>';
    }
    return html;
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

  function renderRunSheet(run, qid) {
    var checks = run.checks || [];
    var okN = checks.filter(function (c) { return c.ok; }).length;
    var gen = run.generated || {};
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
        : '') +
      '<div id="run-draft-box">' + runDraftBox(run, null) + '</div>';
    var foot = '<button class="btn" data-act="sheet-close">닫기</button>' +
      (gen.id ? '<button class="btn" data-act="run-copy" data-run="' + esc(run.id) + '">' + icon('copy') + '초안 복사</button>' : '') +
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
        '<p class="run-loading">' + icon('cloud') + '<span>정적 미리보기에서는 실행 상세를 서버에서 읽습니다.<br><b>python3 server.py</b> 로 열면 모드 · 터미널 출력 · diff · 초안이 여기에 나타납니다.</span></p>',
        '<button class="btn" data-act="sheet-close">닫기</button>', { kicker: 'v5.5 · 실행 상세' });
      return;
    }
    RUN_SHEET = { doc: null, draft: '', qid: '', round: 0 };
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
      var gen = doc.run.generated || {};
      if (gen.id) {
        bkJson('/api/outputs/' + encodeURIComponent(gen.id), { timeout: 8000 }).then(function (o) {
          if (!o || !o.ok) return;
          RUN_SHEET.draft = o.text || '';
          var box = el('run-draft-box');
          if (box && RUN_SHEET.doc) box.innerHTML = runDraftBox(RUN_SHEET.doc, RUN_SHEET.draft);
        }).catch(function () { /* 초안은 없어도 상세는 봅니다 */ });
      }
    }).catch(function () { toast('실행 기록을 불러오지 못했어요 — 서버 연결을 확인해 주세요', 'alert'); });
  }

  function runCopy() {
    var gen = (RUN_SHEET.doc || {}).generated || {};
    if (!gen.id) {
      toast('복사할 초안이 없어요', 'alert');
      return;
    }
    function done(text) {
      copyText(text).then(function (ok) {
        toast(ok ? '초안을 클립보드에 복사했어요' : '복사하지 못했어요 — 본문을 직접 선택해 주세요', ok ? '' : 'alert');
      });
    }
    if (RUN_SHEET.draft) { done(RUN_SHEET.draft); return; }
    bkJson('/api/outputs/' + encodeURIComponent(gen.id)).then(function (o) {
      if (o && o.ok) { RUN_SHEET.draft = o.text || ''; done(RUN_SHEET.draft); }
      else toast('초안을 불러오지 못했어요', 'alert');
    }).catch(function () { toast('초안을 불러오지 못했어요', 'alert'); });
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
    error: '오류', static: '정적', shift: '교대', loop: '루프' };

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
  function bkReloadLive() {
    return fetch('data/live-state.json?t=' + Date.now(), { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(function (state) {
      if (!state || !state.loops || !state.teams || !state.settings) throw new Error('LIVE 상태 형식이 아닙니다');
      var keepDate = ui.date;
      DEMO = JSON.parse(JSON.stringify(state));
      ANCHOR = DEMO.demoDate || ANCHOR;
      META = state.live || {};
      window.JIN_META = META;
      S = JSON.parse(JSON.stringify(DEMO));
      ui.date = S.loops[keepDate] ? keepDate : ANCHOR;
      ui.ba = {};
      return state;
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

    if (BK.state !== 'server') {
      bkLog('static', '정적 미리보기 — 파일만 다시 읽어요', 'data/live-state.json');
      toast('정적 미리보기 — 서버가 없어 파일만 다시 읽었어요', 'alert');
      window.setTimeout(function () {
        bkReloadLive().then(function () { done(); render(); bkLog('static', '파일 다시 읽기 완료 · ' + (META.generatedLabel || '')); })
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
      bkReloadLive().then(function () {
        if (BK.runtime) bkApplyRuntime(BK.runtime);
        done();
        render();
        bkLoadLogs();
        if (doc && doc.ok && !doc.fallback) {
          bkLog('sync', '동기화 완료 · ' + ((doc.live && doc.live.generatedLabel) || '') + ' (' + sec + '초)');
          toast('최신 데이터로 동기화했어요 · ' + ((doc.live && doc.live.generatedLabel) || ''));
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
            settle(last ? { ok: !!last.ok, fallback: !!last.fallback, message: last.message,
                            live: { generatedLabel: last.label } } : null);
          }).catch(function () {
            if (Date.now() < until) return watch();
            settle(null);
          });
        }, 1800);
      })();
    });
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
