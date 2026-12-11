/* ==========================================================================
   만물인테리어 24시 AI 운영 허브 — UI-First v3
   app.js · 일별 루프(Daily Loop) × AI 팀 체계(Team System)

   구조
   1. 상태 로드/저장 (data/mock-state.js → localStorage)
   2. 공통 유틸 (날짜 · 포맷 · 아이콘 · 토스트 · 클립보드 · 초안 가드)
   3. 계산 (단계 상태 · 팀별 처리 · 승인 대기 · 현재 단계)
   4. 탭별 렌더 (일별 루프 / AI 팀 체계 / 팀 결과·승인함 / 루프 규칙·설정)
   5. 동작 (실행 · 재시도 · 승인 · 배정 · 설정) + 시트
   ========================================================================== */

(function () {
  'use strict';

  var TABS = ['loop', 'team', 'outputs', 'settings'];
  var STORAGE_KEY = 'manmul-jin.v3';
  var DEMO = JSON.parse(JSON.stringify(window.MOCK_STATE || {}));
  var ANCHOR = DEMO.demoDate || '2026-12-12';
  var DOW = ['일', '월', '화', '수', '목', '금', '토'];

  var TAB_META = {
    loop: { title: '일별 루프', eyebrow: '하루 24시간 · 5단계 순환' },
    team: { title: 'AI 팀 체계', eyebrow: '총괄 결정 → 총괄 팀장 → 2팀' },
    outputs: { title: '팀 결과 · 승인함', eyebrow: '팀이 만들어 낸 결과와 대표님 결정' },
    settings: { title: '루프 규칙 · 설정', eyebrow: '시간표 · 한도 · 연결 · 금지 규칙' }
  };

  var STATUS_TONE = { '완료': 'done', '진행 중': 'live', '대기': 'idle', '승인 필요': 'wait', '오류': 'error', '꺼짐': 'off', '보류': 'hold' };
  var OUT_LABEL = { pending: '승인 대기', working: '진행 중', done: '완료', held: '보류' };
  var OUT_TONE = { pending: 'wait', working: 'live', done: 'done', held: 'hold' };
  var TYPE_META = {
    promo: { icon: 'camera', label: '7채널 초안' },
    notice: { icon: 'doc', label: '고객 안내문' },
    pr: { icon: 'branch', label: '깃허브 PR' },
    video: { icon: 'video', label: '쇼츠' }
  };

  var ui = {
    tab: 'loop',
    date: ANCHOR,
    teamFilter: 'all',
    outFilter: 'all',
    resetArmed: false
  };

  var S = loadState();

  /* ── 1. 상태 ─────────────────────────────────────────────────────── */
  function loadState() {
    var base = JSON.parse(JSON.stringify(DEMO));
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return base;
      var saved = JSON.parse(raw);
      if (!saved || saved.v !== 3 || !saved.state) return base;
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
        v: 3,
        state: S,
        ui: { tab: ui.tab, date: ui.date }
      }));
    } catch (e) { /* 시크릿 모드·file:// 제한이면 저장은 건너뜀 */ }
  }

  /* ── 2. 유틸 ─────────────────────────────────────────────────────── */
  function el(id) { return document.getElementById(id); }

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
    return d.getFullYear() + '년 ' + (d.getMonth() + 1) + '월 ' + d.getDate() + '일 ' + DOW[d.getDay()] + '요일';
  }
  function toMin(hhmm) {
    var p = String(hhmm || '00:00').split(':');
    return (Number(p[0]) || 0) * 60 + (Number(p[1]) || 0);
  }
  function nowMin() {
    var d = new Date();
    return d.getHours() * 60 + d.getMinutes();
  }
  function nowHM() {
    var d = new Date();
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }
  function clockLabel(min) {
    return String(Math.floor(min / 60)).padStart(2, '0') + ':' + String(min % 60).padStart(2, '0');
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

  /* ── 3. 계산 ─────────────────────────────────────────────────────── */
  function teamById(id) {
    return (S.teams || []).filter(function (t) { return t.id === id; })[0] || { id: '', name: '', short: '', who: '' };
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
  function scheduleOf(n) {
    return (S.settings.schedule || []).filter(function (s) { return s.n === n; })[0];
  }
  function stepMeta(n) {
    return (DEMO.loopSteps || []).filter(function (s) { return s.n === n; })[0] || { n: n, title: n + '단계', desc: '', owner: 'lead', icon: 'loop' };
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
    ensureLoop(dateKey).steps.forEach(function (st) {
      st.tasks.forEach(function (t) { if (t.team === teamId && t.status === '완료') n++; });
    });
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
    var found = null;
    ensureLoop(ANCHOR).steps.forEach(function (st, i) {
      st.tasks.forEach(function (t) {
        if (found) return;
        if (t.team === teamId && (t.status === '진행 중' || t.status === '대기')) {
          found = { n: i + 1, text: t.t };
        }
      });
    });
    return found;
  }

  function siteById(id) {
    return (S.sites || []).filter(function (s) { return s.id === id; })[0] || {};
  }

  /* ── 4-A. 일별 루프 ──────────────────────────────────────────────── */
  function viewLoop() {
    var dateKey = ui.date;
    var loop = ensureLoop(dateKey);
    var isToday = dateKey === ANCHOR;
    var note = loop.note || (isToday ? '오늘 루프가 돌고 있습니다' : '');

    return '' +
      '<div class="loop stack">' +
        dateBar() +
        loopCard(dateKey, isToday, note) +
        kpiRow(dateKey) +
        '<div class="steps" role="list">' + [1, 2, 3, 4, 5].map(function (n) {
          return stepCard(dateKey, n, isToday);
        }).join('') + '</div>' +
        '<p class="loop-foot">' + icon('shield') + '<span>팀이 만든 결과는 <b>팀 결과 · 승인함</b>에 모입니다. 머지·재게시·발송은 대표님 승인 후에 실행됩니다.</span></p>' +
      '</div>';
  }

  function dateBar() {
    var prev = addDays(ANCHOR, -1);
    var next = addDays(ANCHOR, 1);
    function btn(d, label, arrow) {
      var on = ui.date === d;
      return '' +
        '<button class="date-btn' + (on ? ' active' : '') + (arrow === 'prev' ? ' prev' : '') + (arrow === 'next' ? ' next' : '') + '" ' +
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

  function loopCard(dateKey, isToday, note) {
    var total = 1440;
    var nowPct = Math.min(100, Math.max(0, nowMin() / total * 100));
    var cur = isToday ? currentStepN() : null;
    var curMeta = cur ? stepMeta(cur) : null;
    var curRange = cur ? stepRange(cur) : null;
    var done = doneSteps(dateKey);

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

    var statusLine;
    if (isToday && curMeta) {
      statusLine = '<b>' + cur + '단계 ' + esc(curMeta.title) + '</b> 진행 중 · ' + esc(curRange.start) + '~' + esc(curRange.end) +
        ' · 다음 단계는 ' + esc(stepRange(cur === 5 ? 1 : cur + 1).start) + '에 시작합니다.';
    } else if (isToday) {
      statusLine = '<b>오늘 루프가 모두 꺼져 있어요.</b> 설정에서 단계를 켜면 다시 돌아갑니다.';
    } else if (dateKey < ANCHOR) {
      statusLine = '<b>지난 날짜</b>입니다. ' + (note ? esc(note) : '마감된 루프를 다시 볼 수 있습니다.') ;
    } else {
      statusLine = '<b>아직 오지 않은 날</b>입니다. 루프는 예정대로 돌아갑니다.';
    }

    return '' +
      '<section class="card loop-card">' +
        '<div class="loop-head">' +
          '<div>' +
            '<p class="kicker">' + esc(fullLabel(dateKey)) + '</p>' +
            '<h2>루프 진행 <b>' + done + '<span>/5</span></b></h2>' +
            '<p class="loop-sub">' + esc(note) + '</p>' +
          '</div>' +
          '<div class="loop-badge' + (isToday ? ' live' : '') + '">' + icon(isToday ? 'loop' : 'clock') +
            (isToday ? '지금 ' + clockLabel(nowMin()) : (dateKey < ANCHOR ? '지난 루프' : '예정 루프')) + '</div>' +
        '</div>' +
        '<div class="loopbar" role="img" aria-label="24시간 5단계 루프 진행률">' +
          segs +
          (isToday ? '<i class="nowline" style="left:' + nowPct.toFixed(2) + '%"></i>' : '') +
        '</div>' +
        '<div class="loop-legend">' + [1, 2, 3, 4, 5].map(function (n) {
          var st = stepStatus(dateKey, n);
          return '<span class="lg"><i class="dot ' + (STATUS_TONE[st] || 'idle') + '"></i>' + n + '단계 <em>' + esc(st) + '</em></span>';
        }).join('') + '</div>' +
        '<p class="loop-now">' + icon('bolt') + '<span>' + statusLine + '</span></p>' +
      '</section>';
  }

  function kpiRow(dateKey) {
    var done = doneSteps(dateKey);
    var running = [1, 2, 3, 4, 5].filter(function (n) { return stepStatus(dateKey, n) === '진행 중'; }).length;
    var pending = pendingApprovals(dateKey).length;
    var teams = S.teams.map(function (t) {
      return '<span class="kpi-team"><i class="dot ' + esc(t.id) + '"></i>' + esc(t.short) + ' <b>' + teamDoneCount(dateKey, t.id) + '</b></span>';
    }).join('');

    return '' +
      '<div class="kpi">' +
        '<div class="kpi-card">' +
          '<span>' + icon('check') + '완료 루프 단계</span>' +
          '<b>' + done + '<em>/5</em></b>' +
          '<small>' + (running ? '진행 중 ' + running + '단계' : '지금은 멈춰 있어요') + '</small>' +
        '</div>' +
        '<div class="kpi-card">' +
          '<span>' + icon('users') + '팀별 처리 건수</span>' +
          '<div class="kpi-teams">' + teams + '</div>' +
          '<small>이 날 루프와 큐에서 끝낸 일</small>' +
        '</div>' +
        '<button class="kpi-card' + (pending ? ' alert' : '') + '" data-act="go" data-tab="outputs" data-filter="pending">' +
          '<span>' + icon('approve') + '대표님 승인 대기</span>' +
          '<b>' + pending + '<em>건</em></b>' +
          '<small>' + (pending ? '눌러서 승인함 열기' : '대기 중인 결정이 없어요') + '</small>' +
        '</button>' +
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

    var rows = tasks.length ? tasks.map(function (t) {
      var tm = teamById(t.team);
      var tTone = STATUS_TONE[t.status] || 'idle';
      return '' +
        '<li class="task">' +
          '<i class="dot ' + esc(t.team) + '"></i>' +
          '<span class="task-t">' + esc(t.t) + '</span>' +
          '<span class="task-team">' + esc(tm.short || tm.name) + '</span>' +
          '<span class="task-state ' + tTone + '">' + esc(t.status) + '</span>' +
        '</li>';
    }).join('') : '<li class="task empty">아직 태스크가 없습니다</li>';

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
        '<p class="step-desc">' + esc(meta.desc) + '</p>' +
        '<ul class="tasks">' + rows + '</ul>' +
        '<div class="step-actions">' + actions + '</div>' +
      '</article>';
  }

  /* ── 4-B. AI 팀 체계 ─────────────────────────────────────────────── */
  function viewTeam() {
    return '' +
      '<div class="stack">' +
        orgCard() +
        '<div class="team-grid">' + S.teams.map(teamCard).join('') + '</div>' +
        orderCard() +
        queueCard() +
      '</div>';
  }

  function orgCard() {
    var pending = pendingApprovals(ANCHOR).length;
    var lead = teamById('lead');
    var promo = teamById('promo');
    var field = teamById('field');
    return '' +
      '<section class="card org">' +
        '<div class="card-head"><h2>' + icon('users') + 'AI 조직도</h2><span class="sub">총괄 결정 → 총괄 팀장 → 2팀</span></div>' +
        '<div class="org">' +
          '<div class="org-row">' +
            '<div class="org-node rep"><span class="org-role">총괄 결정</span><strong>' + esc(S.profile.name) + ' 대표</strong><small>승인 대기 ' + pending + '건</small></div>' +
          '</div>' +
          '<div class="org-link"><i></i><span>지시 · 승인</span></div>' +
          '<div class="org-row">' +
            '<div class="org-node lead"><span class="org-role">총괄 팀장</span><strong>' + esc(lead.who) + '</strong><small>' + esc(lead.area) + '</small></div>' +
          '</div>' +
          '<div class="org-split"><i></i><b></b><i></i></div>' +
          '<div class="org-row two">' +
            '<div class="org-node promo"><span class="org-role">홍보·콘텐츠팀</span><strong>' + esc(promo.who) + '</strong><small>' + esc(promo.area) + '</small></div>' +
            '<div class="org-node field"><span class="org-role">현장·정산·개발팀</span><strong>' + esc(field.who) + '</strong><small>' + esc(field.area) + '</small></div>' +
          '</div>' +
        '</div>' +
      '</section>';
  }

  function meter(w) {
    var limit = teamLimitPct();
    return '' +
      '<div class="meter-line">' +
        '<div class="meter-top"><span>오늘 한도</span><b>' + w.usage + '%</b></div>' +
        '<div class="meter"><i class="' + (w.usage >= limit ? 'hot' : '') + '" style="width:' + Math.min(100, w.usage) + '%"></i>' +
          '<span class="meter-mark" style="left:' + limit + '%" title="교대 기준 ' + limit + '%"></span></div>' +
        '<p class="meter-note">' + limit + '%에서 다음 모델로 교대 · ' + esc((S.settings.limit && S.settings.limit.reset) || '매일 00:00') + ' 리셋</p>' +
      '</div>';
  }

  function teamCard(t) {
    var task = teamCurrentTask(t.id);
    return '' +
      '<article class="team-card ' + esc(t.state) + '">' +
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
      '</article>';
  }

  var QUICK_ORDERS = ['드라이브 새 사진 정리', '만물웹 PR 점검', '미수금 안내문 생성', '유튜브 예약 확인'];

  function orderCard() {
    var opts = [['auto', '총괄 팀장 자동 배분']].concat(S.teams.map(function (t) { return [t.id, t.name]; }))
      .map(function (p) { return '<option value="' + esc(p[0]) + '">' + esc(p[1]) + '</option>'; }).join('');
    var chips = QUICK_ORDERS.map(function (q) {
      return '<button type="button" class="quick" data-act="order-chip" data-text="' + esc(q) + '">' + icon('plus') + esc(q) + '</button>';
    }).join('');
    return '' +
      '<section class="card order-card" id="order-card">' +
        '<div class="card-head"><h2>' + icon('bolt') + '팀에 작업 지시</h2><span class="sub">배정하면 그 팀 큐와 오늘 루프에 바로 들어갑니다</span></div>' +
        '<form class="order-form" id="order-form" autocomplete="off">' +
          '<input class="input order-input" id="order-input" maxlength="90" placeholder="예: 법동 방수 2차 사진으로 쇼츠 만들어 줘" aria-label="팀 작업 지시" />' +
          '<select class="order-select" id="order-select" aria-label="담당 팀">' + opts + '</select>' +
          '<button class="btn btn-primary order-add" type="submit">' + icon('plus') + '팀에 배정</button>' +
        '</form>' +
        '<div class="order-chips">' + chips + '</div>' +
        '<p class="order-hint">빠른 지시를 누르면 입력창에 채워집니다 · 한도 대기 중인 팀에 배정하면 재개 후 실행됩니다</p>' +
      '</section>';
  }

  function queueCard() {
    var filters = [['all', '전체'], ['lead', '총괄 팀장'], ['promo', '홍보팀'], ['field', '현장·정산·개발팀']].map(function (p) {
      var count = p[0] === 'all' ? S.queue.length : S.queue.filter(function (q) { return q.team === p[0]; }).length;
      return '<button class="filter' + (ui.teamFilter === p[0] ? ' active' : '') + '" data-act="team-filter" data-id="' + p[0] + '">' +
        p[1] + '<em>' + count + '</em></button>';
    }).join('');

    var list = S.queue.filter(function (q) { return ui.teamFilter === 'all' || q.team === ui.teamFilter; });
    var rows = list.length ? list.map(function (q) {
      var tone = q.status === '진행 중' ? 'live' : q.status === '완료' ? 'done' : q.status === '오류' ? 'error' : 'idle';
      return '' +
        '<div class="queue-row' + (q.status === '오류' ? ' is-error' : '') + '">' +
          '<i class="dot ' + esc(q.team) + '"></i>' +
          '<div class="q-body">' +
            '<p class="q-title">' + esc(q.title) + '</p>' +
            '<p class="q-sub">' + esc(q.who) + ' · ' + esc(q.kind) + (q.waited && q.waited !== '—' ? ' · ' + esc(q.waited) : '') + '</p>' +
            (q.error ? '<p class="q-error">' + icon('alert') + esc(q.error) + '</p>' : '') +
          '</div>' +
          '<span class="task-state ' + tone + '">' + esc(q.status) + '</span>' +
          (q.status === '오류' ? '<button class="btn btn-sm btn-warn q-retry" data-act="queue-retry" data-id="' + esc(q.id) + '">' + icon('refresh') + '재시도</button>' : '') +
        '</div>';
    }).join('') : '<p class="empty-line">이 팀의 작업 큐가 비어 있어요.</p>';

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

    var pending = S.outputs.filter(function (o) { return o.status === 'pending'; }).length;
    var done = counts.done;

    return '' +
      '<div class="stack">' +
        '<div class="summary-row">' +
          '<div class="sum-card"><span>' + icon('approve') + '승인 대기</span><b>' + pending + ' 건</b><em>되돌리기 힘든 일만 모았습니다</em></div>' +
          '<div class="sum-card"><span>' + icon('check') + '오늘 완료</span><b>' + done + ' 건</b><em>팀이 끝까지 처리</em></div>' +
          '<div class="sum-card"><span>' + icon('shield') + '가드</span><b>' + guardSummary() + '</b><em>동·호수 · 금지 문구</em></div>' +
        '</div>' +
        '<div class="filters">' + filters + '</div>' +
        '<div class="out-grid">' + (list.length ? list.map(outputCard).join('') : '<p class="empty-line card">이 조건에 맞는 결과가 없어요.</p>') + '</div>' +
        '<p class="loop-foot">' + icon('shield') + '<span>승인 실행은 로그를 남기고, 보류한 건은 <b>다시 올리기</b>로 되돌릴 수 있습니다.</span></p>' +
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

  function outputCard(o) {
    var team = teamById(o.team);
    var meta = TYPE_META[o.type] || TYPE_META.promo;
    var tone = OUT_TONE[o.status] || 'idle';
    var body = '';

    if (o.type === 'promo') {
      var c = caseById(o.caseId);
      if (c) {
        var before = c.photos.filter(function (p) { return p.phase === 'before'; }).slice(0, 3);
        var after = c.photos.filter(function (p) { return p.phase === 'after'; }).slice(0, 3);
        var strip = before.concat(after).map(function (p, i) {
          var idx = c.photos.indexOf(p);
          return '<button class="ph ' + p.phase + '" data-act="out-photo" data-case="' + esc(c.id) + '" data-idx="' + idx + '" title="' + esc(p.caption) + '">' +
            '<span class="ph-img" style="' + toneBg(p.tone) + '"></span><span class="ph-tag">' + (p.phase === 'before' ? '전' : '후') + '</span></button>';
        }).join('');
        var chips = Object.keys(c.channels).map(function (k) {
          var info = (S.channels || []).filter(function (x) { return x.id === k; })[0] || { name: k };
          var d = c.channels[k];
          var chTone = d.status === 'done' ? 'done' : d.status === 'ready' ? 'ready' : d.status === 'held' ? 'hold' : 'draft';
          return '<button class="ch-chip" data-act="out-draft" data-case="' + esc(c.id) + '" data-ch="' + esc(k) + '">' +
            '<i class="dot ' + chTone + '"></i>' + esc(info.name) + '</button>';
        }).join('');
        var issues = 0;
        Object.keys(c.channels).forEach(function (k) {
          var d = c.channels[k];
          issues += guardCheck((d.title || '') + '\n' + (d.text || '')).length;
        });
        body = '' +
          '<div class="photo-strip">' + strip + '</div>' +
          '<div class="ch-chips">' + chips + '</div>' +
          '<div class="guard-line ' + (issues ? 'bad' : '') + '">' + icon(issues ? 'alert' : 'shield') +
            (issues ? '가드 ' + issues + '건 — 초안을 고쳐 주세요' : '가드 통과 · 동·호수 없음 · 금지 문구 없음 · EXIF/GPS 제거') + '</div>' +
          '<p class="out-note">' + esc(c.dong) + ' · ' + esc(c.trade) + ' · 사진 ' + c.photos.length + '장 · 채널 7개</p>';
      }
    } else if (o.type === 'notice') {
      var text = noticeBundle(o);
      body = '' +
        '<pre class="notice">' + esc(text.split('\n').slice(0, 5).join('\n')) + '\n…</pre>' +
        '<div class="guard-line">' + icon('shield') + '연락처 ' + esc(S.settings.contact) + ' · 금액 확인 완료</div>';
    } else if (o.type === 'pr') {
      body = '' +
        '<p class="pr-url">' + icon('branch') + '<span>' + esc(o.url || '') + '</span></p>' +
        '<div class="guard-line">' + icon('check') + 'CI 초록불 · 머지하면 만물웹에 바로 반영</div>';
    } else {
      body = '<div class="guard-line">' + icon('check') + '게시기록 원장 등록 · 예약 시간 10:30</div>';
    }

    var actions = '';
    if (o.status === 'pending') {
      actions = '<button class="btn btn-primary btn-sm" data-act="out-approve" data-id="' + esc(o.id) + '">' + icon('approve') + '승인 실행</button>' +
        '<button class="btn btn-sm btn-warn" data-act="out-hold" data-id="' + esc(o.id) + '">보류</button>' +
        '<button class="btn btn-sm" data-act="out-copy" data-id="' + esc(o.id) + '">' + icon('copy') + '복사</button>';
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

    return '' +
      '<article class="out-card ' + esc(tone) + '">' +
        '<div class="out-head">' +
          '<span class="out-type ' + esc(o.type) + '">' + icon(meta.icon) + esc(meta.label) + '</span>' +
          '<span class="team-badge ' + esc(o.team) + '">' + esc(team.short || team.name) + '</span>' +
          '<span class="badge status ' + tone + '"><i class="badge-dot"></i>' + esc(OUT_LABEL[o.status]) + '</span>' +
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

    var budgetPct = Math.round(st.budget.used / st.budget.limit * 100);

    return '' +
      '<div class="settings">' +
        '<div class="col">' +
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
        '</div>' +
        '<div class="col">' +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('bolt') + '70% 한도 교대 규칙</h2><span class="sub">' + limit + '% 기준</span></div>' +
            '<div class="limit-row">' +
              '<div class="limit-gauge">' +
                '<div class="meter-top"><span>오늘 공용 한도</span><b>' + st.budget.used + ' / ' + st.budget.limit + ' 호출</b></div>' +
                '<div class="meter"><i style="width:' + budgetPct + '%"></i></div>' +
              '</div>' +
              '<label class="limit-input"><span>교대 기준</span><input class="input num-input" type="number" min="40" max="95" step="5" id="limit-threshold" value="' + limit + '" data-act="limit-threshold" /><em>%</em></label>' +
            '</div>' +
            '<div class="rule-row">' +
              '<span class="rule-ico">' + icon('shift') + '</span>' +
              '<span class="set-body"><strong>한도에 닿으면 다음 모델로 교대</strong><small>홍보 작업은 총괄로, 현장 작업은 코덱스2로 넘깁니다 · ' + esc(st.limit.reset) + ' 리셋</small></span>' +
              '<button class="switch" role="switch" aria-checked="' + (st.limit.autoSwitch ? 'true' : 'false') + '" aria-label="70% 한도 교대 규칙" data-act="limit-toggle"></button>' +
            '</div>' +
            '<div class="limit-grid">' + S.teams.map(function (t) {
              return '<div class="limit-cell"><span>' + esc(t.who) + '</span><b>' + t.usage + '%</b></div>';
            }).join('') + '</div>' +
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
                '<button class="btn btn-ghost btn-sm" data-act="reset-demo">' + icon('refresh') + (ui.resetArmed ? '한 번 더 누르면 초기화' : '데모 초기화') + '</button>' +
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
    live.innerHTML = '<i></i>' + (working === S.teams.length ? '3AI 팀 가동' : working + '/' + S.teams.length + ' 팀 가동');

    var usagePct = Math.round(S.settings.budget.used / S.settings.budget.limit * 100);
    el('side-usage-text').textContent = S.settings.budget.used + ' / ' + S.settings.budget.limit;
    el('side-usage-bar').style.width = usagePct + '%';

    var badges = {
      loop: pendingApprovals(ui.date).length,
      team: S.queue.filter(function (q) { return q.status === '진행 중' || q.status === '오류'; }).length,
      outputs: S.outputs.filter(function (o) { return o.status === 'pending'; }).length,
      settings: 0
    };
    Object.keys(badges).forEach(function (k) {
      var b = el('nav-badge-' + k);
      if (b) b.textContent = badges[k] ? String(badges[k]) : '';
    });

    el('view').innerHTML = VIEWS[tab]();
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

  /* 시트 */
  var sheet = el('sheet');
  var sheetTitle = el('sheet-title');
  var sheetBody = el('sheet-body');
  var sheetFoot = el('sheet-foot');
  var editing = null;

  function openSheet(title, bodyHtml, footHtml) {
    sheetTitle.textContent = title;
    sheetBody.innerHTML = bodyHtml;
    sheetFoot.innerHTML = footHtml || '';
    sheet.hidden = false;
    document.body.style.overflow = 'hidden';
  }
  function closeSheet() {
    sheet.hidden = true;
    sheetBody.innerHTML = '';
    sheetFoot.innerHTML = '';
    document.body.style.overflow = '';
    editing = null;
  }

  function openDraftSheet(caseId, chId) {
    var c = caseById(caseId);
    if (!c) return;
    var d = c.channels[chId];
    var info = (S.channels || []).filter(function (x) { return x.id === chId; })[0] || { full: chId };
    editing = { caseId: caseId, channel: chId };
    var hasTitle = Object.prototype.hasOwnProperty.call(d, 'title');
    openSheet(
      info.full + ' 초안 수정',
      (hasTitle ? '<div class="sheet-label"><span>제목</span><b id="sheet-title-count">' + (d.title || '').length + '자' +
        (chId === 'danggeun' ? ' (30자 권장)' : '') + '</b></div>' +
        '<input class="sheet-input" id="sheet-title-input" value="' + esc(d.title || '') + '" maxlength="120" />' : '') +
      '<div class="sheet-label"><span>본문</span><b id="sheet-body-count">' + (d.text || '').length + '자</b></div>' +
      '<textarea class="sheet-area" id="sheet-text-area" spellcheck="false">' + esc(d.text || '') + '</textarea>' +
      '<div class="sheet-guard" id="sheet-guard"></div>',
      '<button class="btn" data-act="sheet-close">취소</button>' +
      '<button class="btn btn-primary" data-act="sheet-save">' + icon('check') + '저장</button>'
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
    if (bc) bc.textContent = area.value.length + '자';
    var tc = el('sheet-title-count');
    if (tc && titleInput) tc.textContent = titleInput.value.length + '자' + (editing && editing.channel === 'danggeun' ? ' (30자 권장)' : '');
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
    var name = (S.channels || []).filter(function (x) { return x.id === editing.channel; })[0];
    var chName = name ? name.name : editing.channel;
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
      '<div class="photo-big"><span class="photo-img" style="' + toneBg(p.tone) + '"></span><span class="photo-phase">' + (p.phase === 'before' ? '전' : '후') + '</span></div>' +
      '<p class="photo-big-cap">' + esc(p.caption) + ' · ' + mdLabel(c.date) + ' · ' + esc(c.dong) + '</p>' +
      '<div class="guard-ok" style="margin-top:10px">' + icon('shield') + '<span>동·호수 노출 없음 · 게시본은 EXIF/GPS를 지운 사본입니다</span></div>',
      '<button class="btn btn-primary" data-act="sheet-close">' + icon('check') + '확인</button>'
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
    openSheet(n + '단계 승인', body, '<button class="btn" data-act="sheet-close">닫기</button>');
  }

  /* ── 6. 동작 ─────────────────────────────────────────────────────── */
  function runStep(n) {
    var loop = ensureLoop(ui.date);
    var tasks = loop.steps[n - 1].tasks;
    var started = 0;
    tasks.forEach(function (t) { if (t.status === '대기') { t.status = '진행 중'; started++; } });
    var meta = stepMeta(n);
    pushShift((started ? '실행' : '확인') + ' · ' + n + '단계 ' + meta.title + ' — ' + (started || tasks.length) + '개 태스크');
    persist();
    render();
    toast(started ? n + '단계를 실행했어요 · ' + started + '개 태스크 진행 중' : n + '단계에 대기 중인 태스크가 없어요');
  }

  function finishStep(n) {
    var loop = ensureLoop(ui.date);
    var tasks = loop.steps[n - 1].tasks;
    var done = 0;
    tasks.forEach(function (t) { if (t.status === '진행 중') { t.status = '완료'; done++; } });
    var meta = stepMeta(n);
    pushShift('완료 · ' + n + '단계 ' + meta.title + ' — ' + done + '개 태스크');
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
    var team = pickTeam(sel ? sel.value : 'auto');
    var limited = team.usage >= teamLimitPct();
    S.queue.unshift({
      id: 'q' + Date.now(),
      title: text,
      team: team.id,
      who: team.who,
      kind: '지시',
      status: limited ? '대기' : '진행 중',
      waited: '방금',
      at: nowHM()
    });
    var n = currentStepN() || 1;
    ensureLoop(ANCHOR).steps[n - 1].tasks.push({ t: text, team: team.id, status: limited ? '대기' : '진행 중', added: true });
    S.settings.budget.used = Math.min(S.settings.budget.limit, S.settings.budget.used + 1);
    pushShift('배정 · ' + team.who + ' ← "' + text + '" (' + n + '단계 루프에 추가)');
    persist();
    render();
    toast(team.name + '에 배정했어요 · ' + n + '단계 루프와 작업 큐에 추가' + (limited ? ' (한도 대기 — 재개 후 실행)' : ''), limited ? 'alert' : '');
    var again = el('order-input');
    if (again) again.focus();
  }

  function approve(id) {
    var a = approvalById(id);
    if (!a || a.status === 'done') return;
    var out = a.outputId ? outputById(a.outputId) : null;

    if (out && out.type === 'promo') {
      var c = caseById(out.caseId);
      if (c) {
        var bad = null;
        Object.keys(c.channels).forEach(function (k) {
          var d = c.channels[k];
          if (!bad && guardCheck((d.title || '') + '\n' + (d.text || '')).length) bad = k;
        });
        if (bad) {
          toast('가드에 걸린 채널이 있어요 — 먼저 고쳐 주세요', 'alert');
          openDraftSheet(c.id, bad);
          return;
        }
        Object.keys(c.channels).forEach(function (k) { c.channels[k].status = 'done'; });
        (S.channels || []).forEach(function (ch) {
          if (c.channels[ch.id] && ch.limit) ch.used = Math.min(ch.limit, (ch.used || 0) + 1);
        });
      }
    }

    a.status = 'done';
    a.doneAt = nowHM();
    if (out) { out.status = 'done'; out.doneAt = nowHM(); }
    S.settings.budget.used = Math.min(S.settings.budget.limit, S.settings.budget.used + 1);
    pushShift('대표 승인 → 실행 · ' + a.title);
    persist();
    closeSheet();
    render();
    toast(a.title + ' — 승인해서 실행했어요');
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
    toast(a.title + ' — 보류로 내렸어요');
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
    toast(o.title + ' — 보류로 내렸어요');
  }

  function outRestore(outId) {
    var o = outputById(outId);
    if (!o) return;
    if (o.approvalId) {
      var a = approvalById(o.approvalId);
      if (a) a.status = 'pending';
      o.status = 'pending';
      persist(); render();
      toast(o.title + ' — 승인 대기로 다시 올렸어요');
      return;
    }
    o.status = 'pending';
    persist(); render();
    toast('다시 승인 대기로 올렸어요');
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
      '· 문의: ' + S.settings.contact,
      '',
      '작업 사진도 함께 보내드립니다. 불편한 점 있으시면 언제든 연락 주세요.',
      '감사합니다.'
    ].join('\n');
  }
  function noticeBundle(o) {
    var sites = (o.sites || []).map(siteById).filter(function (s) { return s.id; });
    return sites.map(noticeText).join('\n\n─ ─ ─\n\n');
  }

  function outputCopyText(o) {
    if (o.type === 'promo') {
      var c = caseById(o.caseId);
      if (!c) return o.title;
      return Object.keys(c.channels).map(function (k) {
        var info = (S.channels || []).filter(function (x) { return x.id === k; })[0] || { name: k };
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
    toast('재시도를 큐에 넣었어요 · ' + q.who);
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

  /* ── 7. 이벤트 ───────────────────────────────────────────────────── */
  document.addEventListener('click', function (e) {
    var nav = e.target.closest('[data-tab]');
    if (nav) { go(nav.getAttribute('data-tab')); return; }

    if (e.target === sheet) { closeSheet(); return; }

    var t = e.target.closest('[data-act]');
    if (!t) return;
    var act = t.getAttribute('data-act');

    switch (act) {
      case 'sheet-close': closeSheet(); break;
      case 'sheet-save': saveSheet(); break;

      case 'go': go(t.getAttribute('data-tab'), { filter: t.getAttribute('data-filter') || '' }); break;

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
        var tid = t.getAttribute('data-id');
        var sel = el('order-select');
        if (sel) sel.value = tid;
        var inp = el('order-input');
        var card = el('order-card');
        if (card) card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        if (inp) window.setTimeout(function () { inp.focus(); }, 160);
        toast(teamById(tid).name + '에 지시할 내용을 적어 주세요');
        break;
      }

      case 'queue-retry': retryQueue(t.getAttribute('data-id')); break;

      case 'out-approve': {
        var o = outputById(t.getAttribute('data-id'));
        if (!o) break;
        if (o.approvalId && approvalById(o.approvalId)) approve(o.approvalId);
        else { o.status = 'done'; pushShift('대표 승인 → 실행 · ' + o.title); persist(); render(); toast(o.title + ' — 승인했어요'); }
        break;
      }

      case 'out-hold': outHold(t.getAttribute('data-id')); break;
      case 'out-restore': outRestore(t.getAttribute('data-id')); break;
      case 'out-copy': copyOutput(t.getAttribute('data-id')); break;

      case 'out-draft': openDraftSheet(t.getAttribute('data-case'), t.getAttribute('data-ch')); break;
      case 'out-photo': openPhotoSheet(t.getAttribute('data-case'), Number(t.getAttribute('data-idx'))); break;

      case 'approve': approve(t.getAttribute('data-id')); break;
      case 'defer': defer(t.getAttribute('data-id')); break;

      case 'sched-toggle': {
        var sc = scheduleOf(Number(t.getAttribute('data-n')));
        if (!sc) break;
        sc.on = !sc.on;
        persist(); render();
        toast(stepMeta(sc.n).title + ' ' + (sc.on ? '자동 실행 켜짐' : '꺼짐'));
        break;
      }

      case 'limit-toggle':
        S.settings.limit.autoSwitch = !S.settings.limit.autoSwitch;
        persist(); render();
        toast('한도 교대 규칙 ' + (S.settings.limit.autoSwitch ? '켜짐' : '꺼짐'));
        break;

      case 'conn-toggle': {
        var cid = t.getAttribute('data-id');
        var conn = S.settings.connections.filter(function (x) { return x.id === cid; })[0];
        if (!conn) break;
        if (conn.state === 'off') { conn.state = 'on'; toast(conn.name + ' 연결을 켰어요 (데모)'); }
        else if (conn.state === 'check' || conn.state === 'limit') { toast(conn.name + '은(는) 확인이 필요해 연결을 유지했어요', 'alert'); break; }
        else { conn.state = 'off'; toast(conn.name + ' 연결을 껐어요 (데모)'); }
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
        var val = (pi.value || '').trim();
        if (!val) { toast('금지할 문구를 입력해 주세요', 'alert'); break; }
        if (S.settings.phrases.indexOf(val) >= 0) { toast('이미 등록된 문구예요', 'alert'); break; }
        S.settings.phrases.push(val);
        persist(); render();
        toast('"' + val + '" 문구를 금지 목록에 넣었어요');
        break;
      }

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
          toast('한 번 더 누르면 데모 데이터로 돌아갑니다');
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
        toast('데모 데이터로 초기화했어요');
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
    if (e.target.id === 'sheet-text-area' || e.target.id === 'sheet-title-input') updateSheetGuard();
  });

  document.addEventListener('change', function (e) {
    var t = e.target;
    if (!t || !t.getAttribute) return;
    var act = t.getAttribute('data-act');

    if (act === 'sched-time') {
      var n = Number(t.getAttribute('data-n'));
      var sc = scheduleOf(n);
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
      toast(n + '단계 시작을 ' + sc.start + '로 바꿨어요');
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
    if (e.key === 'Escape' && !sheet.hidden) closeSheet();
    if (e.key === 'Enter' && e.target && e.target.id === 'phrase-input') {
      var btn = document.querySelector('[data-act="phrase-add"]');
      if (btn) btn.click();
    }
  });

  /* ── 8. 시작 ─────────────────────────────────────────────────────── */
  var hash = (window.location.hash || '').replace('#', '').replace('/', '');
  if (TABS.indexOf(hash) >= 0) ui.tab = hash;
  if (!S.loops[ui.date]) ui.date = ANCHOR;
  render();
  persist();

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
