/* ==========================================================================
   만물인테리어 24시 AI 운영 허브 — UI-First v2
   app.js · 화면 렌더 + 상호작용 (백엔드 없이 동작하는 프로토타입)

   구조
   1. 상태 로드/저장 (data/mock-state.js → localStorage)
   2. 공통 유틸 (포맷 · 아이콘 · 토스트 · 클립보드 · 초안 가드)
   3. 탭별 렌더 함수 (오늘 / 사진→홍보 / 현장·정산 / 24시 AI / 설정)
   4. 이벤트 위임 + 시트(수정·사진 확대)
   ========================================================================== */

(function () {
  'use strict';

  var TABS = ['today', 'promo', 'sites', 'ai', 'settings'];
  var STORAGE_KEY = 'manmul-jin.v2';
  var DEMO = JSON.parse(JSON.stringify(window.MOCK_STATE || {}));

  var TAB_META = {
    today: { title: '오늘', eyebrow: '만물인테리어 · 대전' },
    promo: { title: '사진 → 홍보', eyebrow: '사진이 올라오면 채널별 초안까지' },
    sites: { title: '현장 · 정산 · A/S', eyebrow: '견적 · 수금 · 보증 한눈에' },
    ai: { title: '24시 AI', eyebrow: '클로드 · 코덱스1 · 코덱스2 릴레이' },
    settings: { title: '설정', eyebrow: '연결 상태와 필수 규칙' }
  };

  var STATUS_LABEL = { draft: '초안', ready: '게시 대기', done: '게시 완료', held: '보류' };
  var SITE_LABEL = { unpaid: '미수금', done: '완료', as: 'A/S' };

  /* ── 1. 상태 ─────────────────────────────────────────────────────── */
  var ui = {
    tab: 'today',
    caseId: null,
    channel: 'danggeun',
    siteFilter: 'all',
    openSched: null,
    openSite: null,
    weatherMore: false,
    editing: null,
    resetArmed: false
  };

  var S = loadState();
  if (!ui.caseId && S.cases && S.cases.length) ui.caseId = S.cases[0].id;

  function loadState() {
    var base = JSON.parse(JSON.stringify(DEMO));
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return base;
      var saved = JSON.parse(raw);
      if (!saved || saved.v !== 2) return base;

      (saved.cases || []).forEach(function (sc) {
        var c = (base.cases || []).filter(function (x) { return x.id === sc.id; })[0];
        if (!c) return;
        Object.keys(sc.channels || {}).forEach(function (k) {
          if (c.channels[k]) {
            c.channels[k].status = sc.channels[k].status || c.channels[k].status;
            c.channels[k].title = sc.channels[k].title != null ? sc.channels[k].title : c.channels[k].title;
            c.channels[k].text = sc.channels[k].text != null ? sc.channels[k].text : c.channels[k].text;
          }
        });
      });
      if (saved.settings) base.settings = Object.assign({}, base.settings, saved.settings);
      if (saved.relay) {
        base.relay.paused = !!saved.relay.paused;
        if (saved.relay.budget) base.relay.budget = saved.relay.budget;
        if (saved.relay.queue) base.relay.queue = saved.relay.queue;
        if (saved.relay.logs) base.relay.logs = saved.relay.logs;
        if (saved.relay.workers) base.relay.workers = saved.relay.workers;
        if (saved.relay.routines) base.relay.routines = saved.relay.routines;
        if (saved.relay.approvals) base.relay.approvals = saved.relay.approvals;
      }
      if (saved.ui) {
        if (TABS.indexOf(saved.ui.tab) >= 0) ui.tab = saved.ui.tab;
        if (saved.ui.caseId) ui.caseId = saved.ui.caseId;
        if (saved.ui.channel) ui.channel = saved.ui.channel;
      }
    } catch (e) { /* 저장값이 깨졌으면 데모 상태로 시작 */ }
    return base;
  }

  function persist() {
    try {
      var snap = {
        v: 2,
        ui: { tab: ui.tab, caseId: ui.caseId, channel: ui.channel },
        settings: S.settings,
        relay: {
          paused: S.relay.paused,
          budget: S.relay.budget,
          queue: S.relay.queue,
          logs: S.relay.logs,
          workers: S.relay.workers,
          routines: S.relay.routines,
          approvals: S.relay.approvals
        },
        cases: S.cases.map(function (c) {
          var ch = {};
          Object.keys(c.channels).forEach(function (k) {
            ch[k] = { status: c.channels[k].status, title: c.channels[k].title, text: c.channels[k].text };
          });
          return { id: c.id, channels: ch };
        })
      };
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(snap));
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

  function man(n) {
    n = Number(n) || 0;
    if (Math.abs(n) >= 100000000) return (n / 100000000).toFixed(1).replace('.0', '') + '억';
    if (Math.abs(n) >= 10000) return (Math.round(n / 10000)).toLocaleString('ko-KR') + '만';
    return Number(n).toLocaleString('ko-KR');
  }

  var BASE = new Date((S.demoDate || '2026-12-12') + 'T00:00:00+09:00');

  function daysUntil(dateStr) {
    var d = new Date(dateStr + 'T00:00:00+09:00');
    return Math.round((d - BASE) / 86400000);
  }

  function ddayText(dateStr) {
    var d = daysUntil(dateStr);
    if (d > 0) return 'D-' + d;
    if (d === 0) return 'D-day';
    return '만료 ' + Math.abs(d) + '일';
  }

  function ddayClass(dateStr) {
    var d = daysUntil(dateStr);
    if (d <= 30) return 'urgent';
    if (d <= 90) return 'soon';
    return '';
  }

  function dateLabel(s) {
    // 2026-12-11 → 12/11
    var p = String(s).split('-');
    return p.length === 3 ? (Number(p[1]) + '/' + Number(p[2])) : s;
  }

  function nowHM() {
    var d = new Date();
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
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
    }, 2400);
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

  /* ── 3. 공통 조각 ────────────────────────────────────────────────── */
  function siteById(id) { return (S.sites || []).filter(function (s) { return s.id === id; })[0]; }

  function channelById(id) { return (S.channels || []).filter(function (c) { return c.id === id; })[0] || {}; }

  function unpaidTotal() {
    return (S.sites || []).reduce(function (a, s) { return a + Math.max(0, s.quote - s.paid); }, 0);
  }

  function unpaidCount() {
    return (S.sites || []).filter(function (s) { return s.quote - s.paid > 0; }).length;
  }

  function readyCount() {
    var n = 0;
    (S.cases || []).forEach(function (c) {
      Object.keys(c.channels).forEach(function (k) { if (c.channels[k].status === 'ready') n++; });
    });
    return n;
  }

  function draftCount() {
    var n = 0;
    (S.cases || []).forEach(function (c) {
      Object.keys(c.channels).forEach(function (k) { if (c.channels[k].status === 'draft') n++; });
    });
    return n;
  }

  function asCount() {
    return (S.sites || []).filter(function (s) { return s.status === 'as'; }).length;
  }

  /* ── 4. 오늘 ─────────────────────────────────────────────────────── */
  function viewToday() {
    var w = S.weather;
    var todaySch = S.schedule.filter(function (s) { return s.day === 'today'; });
    var tomorrowSch = S.schedule.filter(function (s) { return s.day === 'tomorrow'; });

    return '' +
      '<div class="today stack">' +
        heroBlock() +
        '<div class="today-grid">' +
          '<div class="col-main">' +
            scheduleCard('오늘 일정', todaySch, 'clock') +
            aiBriefCard() +
            scheduleCard('내일 일정', tomorrowSch, 'today') +
          '</div>' +
          '<aside class="col-side">' +
            weatherCard(w) +
            alertCard() +
          '</aside>' +
        '</div>' +
      '</div>';
  }

  function heroBlock() {
    return '' +
      '<section class="hero">' +
        '<div class="hero-main">' +
          '<p class="kicker">2026년 12월 12일 토요일 · 대전 동구</p>' +
          '<h2>' + esc(S.profile.greeting) + ', ' + esc(S.profile.name.slice(1)) + '님</h2>' +
          '<p class="hero-sub">오늘 현장 2곳 · 내일 2곳 · 챙길 알림 4건</p>' +
        '</div>' +
        '<div class="hero-stats">' +
          '<div class="stat"><span>미수금</span><b>' + man(unpaidTotal()) + ' 원</b><em>' + unpaidCount() + '건</em></div>' +
          '<div class="stat"><span>게시 대기</span><b>' + readyCount() + '건</b><em>초안 ' + draftCount() + '건</em></div>' +
          '<div class="stat"><span>A/S</span><b>' + asCount() + '건</b><em>보증 내</em></div>' +
        '</div>' +
      '</section>';
  }

  function weatherCard(w) {
    var hourly = (w.hourly || []).map(function (h) {
      return '<div class="hour">' + icon(h.icon) + '<b>' + h.temp + '°</b><span>' + esc(h.t) + '</span></div>';
    }).join('');

    return '' +
      '<section class="card">' +
        '<div class="card-head">' +
          '<h2>' + icon('pin') + esc(w.place) + ' 날씨</h2>' +
          '<button class="btn btn-sm btn-ghost" data-act="weather-more" aria-expanded="' + (ui.weatherMore ? 'true' : 'false') + '">' +
            (ui.weatherMore ? '접기' : '자세히') +
          '</button>' +
        '</div>' +
        '<div class="weather-now">' +
          '<div class="weather-icon ' + (w.icon === 'sun' ? 'sun' : w.icon === 'cloud' ? 'cloud' : '') + '">' + icon(w.icon) + '</div>' +
          '<div>' +
            '<div class="weather-temp"><b>' + w.temp + '°</b><span>' + esc(w.condition) + '</span></div>' +
            '<p class="weather-sub">체감 ' + w.feels + '° · 최저 ' + w.min + '° / 최고 ' + w.max + '°</p>' +
          '</div>' +
        '</div>' +
        '<div class="weather-hourly">' + hourly + '</div>' +
        '<div class="weather-more' + (ui.weatherMore ? ' open' : '') + '">' +
          '<div>습도<b>' + w.humidity + '%</b></div>' +
          '<div>바람<b>' + w.wind + 'm/s</b></div>' +
          '<div>미세먼지<b>' + esc(w.dustLabel) + ' ' + w.dustValue + '</b></div>' +
        '</div>' +
        '<p class="weather-note">' + icon('alert') + '<span>' + esc(w.note) + '</span></p>' +
      '</section>';
  }

  function alertCard() {
    var rows = (S.alerts || []).map(function (a) {
      return '' +
        '<button class="alert-row" data-act="alert-open" data-tab-target="' + esc(a.target.tab) + '" data-filter="' + esc(a.target.filter || '') + '">' +
          '<span class="alert-ico ' + esc(a.tone) + '">' + icon(a.kind === '미수금' ? 'won' : a.kind === 'PR' ? 'link' : a.kind === '예약' ? 'upload' : 'alert') + '</span>' +
          '<span class="alert-body">' +
            '<span class="alert-title">' + esc(a.title) + '</span>' +
            '<span class="alert-sub">' + esc(a.sub) + '</span>' +
          '</span>' +
          '<span class="sched-chev">' + icon('chevron') + '</span>' +
        '</button>';
    }).join('');

    return '' +
      '<section class="card">' +
        '<div class="card-head"><h2>' + icon('alert') + '챙길 알림</h2><span class="sub">' + (S.alerts || []).length + '건</span></div>' +
        '<div class="alert-list">' + rows + '</div>' +
      '</section>';
  }

  function scheduleCard(title, items, ico) {
    if (!items.length) return '';
    var rows = items.map(function (s) {
      var open = ui.openSched === s.id;
      var tasks = (s.tasks || []).map(function (t) {
        return '<li>' + icon('check') + '<span>' + esc(t) + '</span></li>';
      }).join('');
      return '' +
        '<article class="sched-item' + (open ? ' open' : '') + '">' +
          '<button class="sched-btn" data-act="sched-toggle" data-id="' + esc(s.id) + '" aria-expanded="' + (open ? 'true' : 'false') + '">' +
            '<span class="sched-time"><b>' + esc(s.time) + '</b><span>' + esc(s.endTime) + '</span></span>' +
            '<span class="sched-body">' +
              '<span class="sched-title">' + esc(s.title) +
                '<span class="badge ' + (s.state === '확정' ? 'done' : s.state === '조율 중' ? 'held' : 'info') + '">' + esc(s.state) + '</span>' +
              '</span>' +
              '<span class="sched-meta">' +
                '<span class="chip">' + icon('pin') + esc(s.dong) + '</span>' +
                '<span class="chip">' + icon('users') + s.people + '명</span>' +
                '<span class="chip brand">' + esc(s.trade) + '</span>' +
              '</span>' +
            '</span>' +
            '<span class="sched-chev">' + icon('chevron') + '</span>' +
          '</button>' +
          '<div class="sched-detail">' +
            (tasks ? '<ul>' + tasks + '</ul>' : '') +
            (s.note ? '<p class="note">' + esc(s.note) + '</p>' : '') +
          '</div>' +
        '</article>';
    }).join('');

    return '' +
      '<section class="card">' +
        '<div class="card-head"><h2>' + icon(ico) + esc(title) + '</h2><span class="sub">' + items.length + '곳</span></div>' +
        '<div class="sched">' + rows + '</div>' +
      '</section>';
  }

  function aiBriefCard() {
    var b = S.aiBrief;
    var list = (b.bullets || []).map(function (t) { return '<li>' + esc(t) + '</li>'; }).join('');
    return '' +
      '<section class="card ai-card">' +
        '<div class="ai-head">' +
          '<div class="ai-avatar">' + icon('ai') + '</div>' +
          '<div>' +
            '<h3>' + esc(b.headline) + '</h3>' +
            '<p>밤사이 요약 · ' + esc(b.at) + ' 기준</p>' +
          '</div>' +
        '</div>' +
        '<ul class="ai-bullets">' + list + '</ul>' +
        '<div class="ai-next">' + icon('bolt') + '<span><b>다음 할 일</b> ' + esc(b.next) + '</span></div>' +
      '</section>';
  }

  /* ── 5. 사진 → 홍보 ──────────────────────────────────────────────── */
  function viewPromo() {
    var c = S.cases.filter(function (x) { return x.id === ui.caseId; })[0] || S.cases[0];
    ui.caseId = c.id;
    if (!c.channels[ui.channel]) ui.channel = Object.keys(c.channels)[0];

    var rail = S.cases.map(function (x) {
      var pending = Object.keys(x.channels).filter(function (k) { return x.channels[k].status !== 'done'; }).length;
      return '' +
        '<button class="case-card' + (x.id === c.id ? ' active' : '') + '" data-act="case-select" data-id="' + esc(x.id) + '">' +
          '<span class="case-thumb" style="' + toneBg(x.photos[0] && x.photos[0].tone) + '"><span>' + x.photos.length + '장</span></span>' +
          '<span class="case-info">' +
            '<strong>' + esc(x.title) + '</strong>' +
            '<small>' + esc(x.dong) + ' · ' + esc(x.trade) + ' · ' + dateLabel(x.date) + '</small>' +
            '<span class="badge ' + (pending ? 'info' : 'done') + '">' + (pending ? pending + '개 채널 대기' : '게시 완료') + '</span>' +
          '</span>' +
        '</button>';
    }).join('');

    var before = c.photos.filter(function (p) { return p.phase === 'before'; }).length;
    var after = c.photos.length - before;

    var photos = c.photos.map(function (p, i) {
      return '' +
        '<button class="photo ' + p.phase + '" data-act="photo-open" data-case="' + esc(c.id) + '" data-idx="' + i + '" title="' + esc(p.caption) + '">' +
          '<span class="photo-img" style="' + toneBg(p.tone) + '"></span>' +
          '<span class="photo-ico">' + icon('image') + '</span>' +
          '<span class="photo-phase">' + (p.phase === 'before' ? '전' : '후') + '</span>' +
          '<span class="photo-cap">' + esc(p.caption) + '</span>' +
        '</button>';
    }).join('');

    return '' +
      '<div class="promo">' +
        '<div class="case-rail"><h2>현장 사진 묶음</h2>' + rail + '</div>' +
        '<div class="promo-main">' +
          '<section class="card">' +
            '<div class="card-head">' +
              '<h2>' + icon('image') + esc(c.title) + '</h2>' +
              '<span class="sub">' + dateLabel(c.date) + ' · 전 ' + before + ' / 후 ' + after + '</span>' +
            '</div>' +
            '<div class="photos">' + photos + '</div>' +
          '</section>' +
          draftCard(c) +
        '</div>' +
      '</div>';
  }

  function draftCard(c) {
    var chId = ui.channel;
    var d = c.channels[chId];
    var info = channelById(chId);
    var issues = guardCheck((d.title ? d.title + '\n' : '') + (d.text || ''));
    var status = d.status;
    var titleLen = (d.title || '').length;
    var overLimit = info.limit && info.used >= info.limit && status !== 'done';

    var mainBtn;
    if (status === 'done') {
      mainBtn = '<button class="btn btn-primary" disabled>' + icon('check') + '게시 완료</button>';
    } else if (status === 'ready') {
      mainBtn = '<button class="btn btn-primary" data-act="publish" data-ch="' + esc(chId) + '">' + icon('upload') + '지금 올리기</button>';
    } else {
      mainBtn = '<button class="btn btn-primary" data-act="publish" data-ch="' + esc(chId) + '">' + icon('upload') + '승인 후 올리기</button>';
    }

    return '' +
      '<section class="card">' +
        '<div class="draft-head">' +
          '<div class="draft-ch">' +
            '<span class="avatar">' + esc(info.name ? info.name.charAt(0) : '?') + '</span>' +
            '<span><strong>' + esc(info.full || '') + '</strong><small>' + esc(info.account || '') + ' · ' + esc(info.note || '') + '</small></span>' +
          '</div>' +
          '<span class="badge ' + esc(status) + '"><span class="badge-dot"></span>' + esc(STATUS_LABEL[status]) + '</span>' +
        '</div>' +
        '<div class="ch-tabs" role="tablist">' + S.channels.map(function (ch) {
          var dd = c.channels[ch.id];
          if (!dd) return '';
          return '' +
            '<button class="ch-tab' + (chId === ch.id ? ' active' : '') + '" data-act="ch-select" data-id="' + esc(ch.id) + '" role="tab" aria-selected="' + (chId === ch.id) + '">' +
              '<span class="dot ' + esc(dd.status) + '"></span>' + esc(ch.name) +
            '</button>';
        }).join('') + '</div>' +
        (d.title ? '<div class="draft-title"><span>' + esc(d.title) + '</span><span>' + titleLen + '자' + (chId === 'danggeun' && titleLen > 30 ? ' · 30자 초과' : '') + '</span></div>' : '') +
        '<div class="draft-text">' + (d.text ? esc(d.text) : '<span class="muted">아직 초안이 없습니다. [수정]에서 바로 쓸 수 있어요.</span>') + '</div>' +
        '<div class="draft-meta">' +
          '<span class="guard ' + (issues.length ? 'bad' : '') + '">' + icon(issues.length ? 'alert' : 'shield') + (issues.length ? '가드 ' + issues.length + '건' : '가드 통과') + '</span>' +
          '<span>' + (info.limit ? '오늘 ' + info.used + '/' + info.limit + '건' : '한도 없음') + '</span>' +
          '<span>' + (d.text || '').length + '자</span>' +
          (overLimit ? '<span style="color:#a86407;font-weight:700">한도 초과분은 다음 날 예약</span>' : '') +
        '</div>' +
        '<div class="draft-actions">' +
          mainBtn +
          '<button class="btn" data-act="edit" data-ch="' + esc(chId) + '">' + icon('edit') + '수정</button>' +
          '<button class="btn btn-warn" data-act="hold" data-ch="' + esc(chId) + '">' + (status === 'held' ? '보류 해제' : '보류') + '</button>' +
        '</div>' +
      '</section>';
  }

  /* ── 6. 현장 · 정산 · A/S ────────────────────────────────────────── */
  function viewSites() {
    var f = ui.siteFilter;
    var list = S.sites.filter(function (s) { return f === 'all' || s.status === f; });
    var counts = {
      all: S.sites.length,
      unpaid: S.sites.filter(function (s) { return s.status === 'unpaid'; }).length,
      done: S.sites.filter(function (s) { return s.status === 'done'; }).length,
      as: S.sites.filter(function (s) { return s.status === 'as'; }).length
    };

    var monthSites = S.sites.filter(function (s) { return String(s.doneAt).slice(0, 7) === '2026-12'; });
    var mQuote = monthSites.reduce(function (a, s) { return a + s.quote; }, 0);
    var mPaid = monthSites.reduce(function (a, s) { return a + s.paid; }, 0);

    var filters = [['all', '전체'], ['unpaid', '미수금'], ['done', '완료'], ['as', 'A/S']].map(function (pair) {
      return '<button class="filter' + (f === pair[0] ? ' active' : '') + '" data-act="filter" data-id="' + pair[0] + '">' +
        pair[1] + '<em>' + counts[pair[0]] + '</em></button>';
    }).join('');

    var cards = list.map(siteCard).join('');

    return '' +
      '<div class="stack">' +
        '<div class="summary-row">' +
          '<div class="sum-card"><span>' + icon('won') + '이번 달 견적</span><b>' + man(mQuote) + ' 원</b><em>' + monthSites.length + '건</em></div>' +
          '<div class="sum-card"><span>' + icon('check') + '이번 달 수금</span><b>' + man(mPaid) + ' 원</b><em>' + Math.round(mPaid / mQuote * 100) + '%</em></div>' +
          '<div class="sum-card accent"><span>' + icon('alert') + '미수금</span><b>' + man(unpaidTotal()) + ' 원</b><em>' + unpaidCount() + '건 남음</em></div>' +
        '</div>' +
        '<div class="filters">' + filters + '</div>' +
        '<div class="site-grid">' + cards + '</div>' +
      '</div>';
  }

  function siteCard(s) {
    var rest = Math.max(0, s.quote - s.paid);
    var pct = s.quote ? Math.min(100, Math.round(s.paid / s.quote * 100)) : 0;
    var open = ui.openSite === s.id;
    return '' +
      '<article class="site-card' + (open ? ' open' : '') + '">' +
        '<div class="site-top">' +
          '<div>' +
            '<h3>' + esc(s.dong) + ' · ' + esc(s.title) + '</h3>' +
            '<div class="chips">' +
              '<span class="chip">' + esc(s.trade) + '</span>' +
              '<span class="chip">' + dateLabel(s.doneAt) + ' 완료</span>' +
            '</div>' +
          '</div>' +
          '<span class="badge ' + (s.status === 'unpaid' ? 'warn' : s.status === 'as' ? 'held' : 'done') + '"><span class="badge-dot"></span>' + SITE_LABEL[s.status] + '</span>' +
        '</div>' +
        '<div class="money">' +
          '<div class="money-row"><span>견적</span><b>' + won(s.quote) + '</b></div>' +
          '<div class="money-row"><span>수금</span><b>' + won(s.paid) + '</b></div>' +
          '<div class="money-bar' + (rest > 0 ? ' partial' : '') + '"><i style="width:' + pct + '%"></i></div>' +
          (rest > 0 ? '<div class="money-row rest"><span>남은 금액</span><b>' + won(rest) + '</b></div>' : '') +
        '</div>' +
        '<div class="site-foot">' +
          '<span class="warranty ' + ddayClass(s.warrantyUntil) + '">' + icon('shield') + '보증 <b>' + ddayText(s.warrantyUntil) + '</b> · ' + s.warrantyMonths + '개월</span>' +
          '<span style="display:flex;gap:6px">' +
            '<button class="btn btn-sm" data-act="copy-notice" data-id="' + esc(s.id) + '">' + icon('copy') + '안내문</button>' +
            '<button class="btn btn-sm btn-ghost" data-act="site-toggle" data-id="' + esc(s.id) + '" aria-expanded="' + (open ? 'true' : 'false') + '">상세</button>' +
          '</span>' +
        '</div>' +
        (s.asNote && !open ? '<p class="as-line">' + icon('alert') + '<span>' + esc(s.asNote) + '</span></p>' : '') +
        '<div class="site-note">' +
          (s.asNote ? '<p class="as">' + icon('alert') + '<span>' + esc(s.asNote) + '</span></p>' : '') +
          (s.memo ? '<p class="memo">' + esc(s.memo) + '</p>' : '') +
        '</div>' +
      '</article>';
  }

  function customerNotice(s) {
    var rest = Math.max(0, s.quote - s.paid);
    var lines = [
      '안녕하세요, 만물인테리어입니다.',
      esc(s.dong) + ' ' + s.title + ' 공사 관련해 안내드립니다.',
      '',
      '· 공사 완료: ' + s.doneAt,
      '· 보증 기간: ' + s.warrantyUntil + '까지 (' + s.warrantyMonths + '개월)',
      rest > 0 ? '· 남은 금액: ' + won(rest) : '· 정산 완료: ' + won(s.paid),
      '· 문의: ' + S.settings.contact,
      '',
      '작업 사진도 함께 보내드립니다. 불편한 점 있으시면 언제든 연락 주세요.',
      '감사합니다.'
    ];
    return lines.join('\n');
  }

  /* ── 7. 24시 AI ──────────────────────────────────────────────────── */
  /* 지시 대상: '자동 배정'이면 한도가 남은 AI 중 사용률이 가장 낮은 쪽 */
  function pickWorker(pref) {
    var ws = S.relay.workers || [];
    if (pref && pref !== 'auto') {
      var named = ws.filter(function (x) { return x.name === pref; })[0];
      if (named) return named.name;
    }
    var live = ws.filter(function (x) { return x.state !== 'limit'; });
    if (!live.length) live = ws.slice();
    live.sort(function (a, b) { return (a.usage || 0) - (b.usage || 0); });
    return live[0] ? live[0].name : '클로드';
  }

  var QUICK_ORDERS = ['드라이브 새 사진 정리', '만물웹 PR 점검', '미수금 안내문 생성', '유튜브 예약 확인'];

  function orderCard() {
    var targets = ['자동 배정', '클로드', '코덱스1', '코덱스2'];
    var opts = targets.map(function (t, i) {
      return '<option value="' + (i === 0 ? 'auto' : esc(t)) + '">' + esc(t) + '</option>';
    }).join('');
    var chips = QUICK_ORDERS.map(function (t) {
      return '<button type="button" class="quick" data-act="order-chip" data-text="' + esc(t) + '">' +
        icon('plus') + esc(t) + '</button>';
    }).join('');

    return '' +
      '<section class="card order-card">' +
        '<div class="card-head">' +
          '<h2>' + icon('bolt') + 'AI 작업 지시</h2>' +
          '<span class="sub">바로 큐 맨 위에 넣기</span>' +
        '</div>' +
        '<form class="order-form" id="order-form" autocomplete="off">' +
          '<input class="input order-input" id="order-input" maxlength="90" ' +
            'placeholder="예: 내동 창가 바닥 쇼츠 9:16 만들어 줘" aria-label="AI 작업 지시" />' +
          '<select class="order-select" id="order-target" aria-label="지시 대상">' + opts + '</select>' +
          '<button class="btn btn-primary order-add" type="submit">' + icon('plus') + '지시 추가</button>' +
        '</form>' +
        '<div class="order-chips">' + chips + '</div>' +
        '<p class="order-hint">빠른 지시를 누르면 입력창에 채워집니다 · 넣은 지시는 아래 작업 큐 맨 위에서 바로 시작해요</p>' +
      '</section>';
  }

  function routineCard() {
    var r = S.relay;
    var list = r.routines || [];
    var onCount = list.filter(function (x) { return x.on; }).length;
    var rows = list.map(function (it) {
      return '' +
        '<div class="routine' + (it.on ? '' : ' off') + '">' +
          '<div class="routine-main">' +
            '<div class="routine-line">' +
              '<span class="routine-cadence">' + esc(it.cadence) + '</span>' +
              '<strong class="routine-name">' + esc(it.name) + '</strong>' +
              '<span class="routine-tag ' + (it.on ? 'on' : 'off') + '">' + (it.on ? 'ON' : 'OFF') + '</span>' +
            '</div>' +
            '<p class="routine-desc">' + esc(it.desc) + '</p>' +
            '<div class="routine-times">' +
              '<span>마지막 실행 <b>' + esc(it.last) + '</b></span><i>·</i>' +
              '<span>다음 실행 <b>' + (it.on ? esc(it.next) : '꺼짐') + '</b></span>' +
            '</div>' +
          '</div>' +
          '<div class="routine-side">' +
            '<button class="switch" role="switch" aria-checked="' + (it.on ? 'true' : 'false') + '" ' +
              'aria-label="' + esc(it.name) + ' 자동 실행" data-act="routine-toggle" data-id="' + esc(it.id) + '"></button>' +
            '<button class="btn btn-sm routine-run" data-act="routine-run" data-id="' + esc(it.id) + '"' +
              (it.on ? '' : ' disabled title="루틴을 켜야 실행할 수 있어요"') + '>' + icon('play') + '지금 실행</button>' +
          '</div>' +
        '</div>';
    }).join('');

    return '' +
      '<section class="card" id="routines">' +
        '<div class="card-head">' +
          '<h2>' + icon('refresh') + '24시 자동 운영 루틴</h2>' +
          '<span class="sub">' + onCount + ' / ' + list.length + ' 켜짐</span>' +
        '</div>' +
        '<div class="routines">' + rows + '</div>' +
      '</section>';
  }

  function approvalCard() {
    var list = S.relay.approvals || [];
    var pending = list.filter(function (x) { return x.state !== 'deferred'; });
    var deferred = list.filter(function (x) { return x.state === 'deferred'; });

    var items = pending.length ? pending.map(function (a) {
      return '' +
        '<article class="approval">' +
          '<div class="approval-top">' +
            '<span class="chip amber">' + esc(a.kind) + '</span>' +
            '<span class="approval-wait">' + esc(a.wait) + '</span>' +
          '</div>' +
          '<strong class="approval-title">' + esc(a.title) + '</strong>' +
          '<p class="approval-detail">' + esc(a.detail) + '</p>' +
          '<div class="approval-actions">' +
            '<button class="btn btn-primary btn-sm" data-act="approve" data-id="' + esc(a.id) + '">' + icon('check') + '승인 실행</button>' +
            '<button class="btn btn-sm" data-act="defer" data-id="' + esc(a.id) + '">보류</button>' +
          '</div>' +
        '</article>';
    }).join('') : '<p class="approvals-empty">' +
      (deferred.length ? '대기 중인 건이 없어요. 보류한 건은 아래에서 다시 올릴 수 있어요.' : '승인 대기 중인 건이 없어요. AI가 끝까지 알아서 처리합니다.') +
      '</p>';

    var held = deferred.map(function (a) {
      return '' +
        '<div class="approval deferred">' +
          '<span class="badge held"><span class="badge-dot"></span>보류</span>' +
          '<span class="approval-title">' + esc(a.title) + '</span>' +
          '<button class="btn btn-sm" data-act="undefer" data-id="' + esc(a.id) + '">다시 올리기</button>' +
        '</div>';
    }).join('');

    return '' +
      '<section class="card" id="approvals">' +
        '<div class="card-head">' +
          '<h2>' + icon('shield') + 'AI 운영 승인 대기함</h2>' +
          '<span class="sub">' + pending.length + '건 · 대표님 확인 1번' + (deferred.length ? ' · 보류 ' + deferred.length : '') + '</span>' +
        '</div>' +
        '<div class="approvals">' + items + held + '</div>' +
        '<p class="order-hint">머지·재게시·발송처럼 되돌리기 힘든 건은 여기서 한 번만 눌러 주세요.</p>' +
      '</section>';
  }

  function viewAI() {
    var r = S.relay;
    var pct = Math.round(r.budget.used / r.budget.limit * 100);
    var remain = Math.max(0, r.budget.limit - r.budget.used);

    var workers = r.workers.map(function (w) {
      var state = r.paused ? 'paused' : w.state;
      var stateText = state === 'working' ? '가동 중' : state === 'limit' ? '한도 대기' : state === 'paused' ? '일시정지' : '대기';
      var note = r.paused ? '릴레이가 멈춰 있어요' : w.note;
      return '' +
        '<article class="worker ' + state + '">' +
          '<div class="worker-head">' +
            '<span class="light ' + state + '"></span>' +
            '<strong>' + esc(w.name) + '</strong>' +
            '<small>' + stateText + '</small>' +
          '</div>' +
          '<p class="role">' + esc(w.role) + '</p>' +
          '<div class="meter-line">' +
            '<div class="meter-top"><span>오늘 사용률</span><b>' + w.usage + '%</b></div>' +
            '<div class="meter"><i class="' + (w.usage >= 70 ? 'hot' : '') + '" style="width:' + Math.min(100, w.usage) + '%"></i></div>' +
          '</div>' +
          '<p class="note">' + esc(note) + '</p>' +
        '</article>';
    }).join('');

    var queue = r.queue.length ? r.queue.map(function (q, i) {
      return '' +
        '<div class="queue-row">' +
          '<span class="q-num">' + (i + 1) + '</span>' +
          '<span class="q-body">' +
            '<span class="q-title">' + esc(q.title) + '</span>' +
            '<span class="q-sub"><span class="q-who">' + esc(q.worker) + '</span><span>· ' + esc(q.kind) + '</span><span>· ' + esc(q.waited) + ' 대기</span></span>' +
          '</span>' +
          '<span class="badge draft">대기</span>' +
        '</div>';
    }).join('') : '<p class="muted" style="padding:16px 8px;font-size:13px">대기 중인 작업이 없어요. 새 작업은 설정에서 자동으로 들어옵니다.</p>';

    var flagLabel = { ok: '완료', warn: '확인', hold: '보류', limit: '한도', error: '오류' };
    var errorCount = r.logs.filter(function (l) { return l.result === 'error'; }).length;
    var logs = r.logs.slice(0, 9).map(function (l, i) {
      var retry = l.result === 'error'
        ? (l.retried
          ? '<span class="retry-note">' + icon('check') + '재시도 예약</span>'
          : '<button class="btn btn-sm btn-warn log-retry" data-act="log-retry" data-idx="' + i + '">' + icon('refresh') + '재시도</button>')
        : '';
      return '' +
        '<div class="log-row' + (l.result === 'error' ? ' is-error' : '') + '">' +
          '<span class="log-at">' + esc(l.at) + '</span>' +
          '<span class="log-worker">' + esc(l.worker) + '</span>' +
          '<span class="log-text">' + esc(l.text) + '</span>' +
          '<span class="log-flag ' + esc(l.result) + '">' + (flagLabel[l.result] || l.result) + '</span>' +
          retry +
        '</div>';
    }).join('');

    return '' +
      '<div class="stack">' +
        '<div class="workers">' + workers + '</div>' +
        orderCard() +
        '<div class="ai-grid">' +
          '<section class="card budget-card">' +
            '<div class="card-head"><h2>' + icon('bolt') + '일일 한도</h2><span class="sub">상한 ' + S.settings.maxUsagePct + '%</span></div>' +
            '<div class="gauge-wrap">' +
              '<div class="gauge" style="--p:' + pct + '"><span class="gauge-in"><b>' + pct + '%</b><span>사용</span></span></div>' +
              '<div class="budget-facts">' +
                '<div><span style="color:#7d8a9e">오늘 호출</span><b>' + r.budget.used + ' / ' + r.budget.limit + '</b></div>' +
                '<div><span style="color:#7d8a9e">남은 호출</span><b>' + remain + '</b></div>' +
                '<div><span style="color:#7d8a9e">다음 리셋</span><b>내일 00:00</b></div>' +
                '<div><span style="color:#7d8a9e">교대 규칙</span><b>70%에서 다음 AI</b></div>' +
              '</div>' +
            '</div>' +
            '<div class="relay-actions">' +
              '<button class="btn ' + (r.paused ? 'btn-primary' : 'btn-dark') + '" data-act="relay-toggle">' +
                icon(r.paused ? 'play' : 'pause') + (r.paused ? '릴레이 재개' : '릴레이 일시정지') +
              '</button>' +
              '<button class="btn" data-act="run-next"' + (r.paused ? ' disabled' : '') + '>' + icon('bolt') + '다음 작업 실행</button>' +
            '</div>' +
            '<p class="muted" style="font-size:12px">' + esc(r.mode) + ' · ' + esc(r.updatedAt) + ' 갱신</p>' +
          '</section>' +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('list') + '작업 큐</h2><span class="sub">' + r.queue.length + '건</span></div>' +
            '<div class="queue">' + queue + '</div>' +
          '</section>' +
        '</div>' +
        routineCard() +
        '<div class="ai-ops-grid">' +
          approvalCard() +
          '<section class="card" id="ai-logs">' +
            '<div class="card-head">' +
              '<h2>' + icon('clock') + '최근 실행 로그</h2>' +
              '<span class="sub">밤사이' + (errorCount ? ' · 오류 ' + errorCount + '건' : '') + '</span>' +
            '</div>' +
            '<div class="logs">' + logs + '</div>' +
          '</section>' +
        '</div>' +
      '</div>';
  }

  /* ── 8. 설정 ─────────────────────────────────────────────────────── */
  function viewSettings() {
    var st = S.settings;

    function connRow(c) {
      var stateKey = c.state === 'off' ? 'off' : c.state === 'check' ? 'check' : c.state === 'limit' ? 'limit' : 'on';
      var checked = stateKey === 'off' ? 'false' : 'true';
      var tag = stateKey === 'check' ? '<span class="state-tag check">확인 필요</span>'
        : stateKey === 'limit' ? '<span class="state-tag limit">한도</span>' : '';
      return '' +
        '<div class="set-row">' +
          '<span class="set-body"><strong>' + esc(c.name) + '</strong><small>' + esc(c.detail) + '</small></span>' +
          tag +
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

    var limits = S.channels.map(function (c) {
      return '<div class="limit-cell"><span>' + esc(c.name) + '</span><b>' + (c.limit ? c.limit + '건' : '제한') + '</b></div>';
    }).join('');

    return '' +
      '<div class="settings">' +
        '<div class="col">' +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('link') + '연결 상태</h2><span class="sub">' + st.connections.filter(function (c) { return c.state !== 'off'; }).length + '개 연결</span></div>' +
            groups +
          '</section>' +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('camera') + '게시 한도</h2><span class="sub">하루 기준</span></div>' +
            '<div class="limit-grid">' + limits + '</div>' +
            '<div class="rule-row" style="margin-top:14px">' +
              '<span class="rule-ico">' + icon('bolt') + '</span>' +
              '<span class="set-body"><strong>새 사진 자동 초안</strong><small>드라이브에 사진이 올라오면 7개 채널 초안을 만듭니다</small></span>' +
              '<button class="switch" role="switch" aria-checked="' + (st.newPhotoAuto ? 'true' : 'false') + '" aria-label="새 사진 자동 초안" data-act="auto-toggle"></button>' +
            '</div>' +
          '</section>' +
        '</div>' +
        '<div class="col">' +
          '<section class="card">' +
            '<div class="card-head"><h2>' + icon('shield') + '필수 규칙</h2><span class="sub">초안 가드에 적용</span></div>' +
            rules +
            '<div class="field">' +
              '<label for="contact-input">연락처</label>' +
              '<input class="input" id="contact-input" value="' + esc(st.contact) + '" inputmode="tel" />' +
              '<button class="btn btn-sm" data-act="contact-save">확인</button>' +
            '</div>' +
            '<p class="set-group-title" style="margin-top:16px">금지 문구</p>' +
            '<div class="phrases" id="phrases">' + phrases + '</div>' +
            '<div class="field" style="margin-top:10px">' +
              '<input class="input" id="phrase-input" placeholder="금지할 문구 입력" />' +
              '<button class="btn btn-sm btn-dark" data-act="phrase-add">' + icon('plus') + '추가</button>' +
            '</div>' +
          '</section>' +
          '<section class="card">' +
            '<div class="save-bar">' +
              '<span class="hint">바꾼 설정은 이 브라우저에만 저장됩니다.</span>' +
              '<span style="display:flex;gap:8px">' +
                '<button class="btn btn-ghost btn-sm" data-act="reset-demo">' + icon('refresh') + (ui.resetArmed ? '한 번 더 누르면 초기화' : '데모 초기화') + '</button>' +
                '<button class="btn btn-primary btn-sm" data-act="save-settings">' + icon('check') + '저장</button>' +
              '</span>' +
            '</div>' +
          '</section>' +
        '</div>' +
      '</div>';
  }

  /* ── 9. 렌더 ─────────────────────────────────────────────────────── */
  var VIEWS = { today: viewToday, promo: viewPromo, sites: viewSites, ai: viewAI, settings: viewSettings };

  function render() {
    var tab = TABS.indexOf(ui.tab) >= 0 ? ui.tab : 'today';
    ui.tab = tab;

    document.querySelectorAll('[data-tab]').forEach(function (b) {
      var on = b.getAttribute('data-tab') === tab;
      b.classList.toggle('active', on);
      if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });

    el('page-title').textContent = TAB_META[tab].title;
    el('eyebrow').textContent = TAB_META[tab].eyebrow;

    var live = el('live-pill');
    var paused = S.relay.paused;
    live.classList.toggle('is-paused', paused);
    live.innerHTML = '<i></i>' + (paused ? '릴레이 일시정지' : '3AI 릴레이 가동');

    var usagePct = Math.round(S.relay.budget.used / S.relay.budget.limit * 100);
    el('side-usage-text').textContent = S.relay.budget.used + ' / ' + S.relay.budget.limit;
    el('side-usage-bar').style.width = usagePct + '%';

    var badges = {
      today: (S.alerts || []).length,
      promo: draftCount(),
      sites: unpaidCount(),
      ai: S.relay.queue.length,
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
    if (opts && opts.filter) ui.siteFilter = opts.filter;
    persist();
    render();
    if (changed) {
      window.scrollTo(0, 0);
      try { window.history.replaceState(null, '', '#' + tab); } catch (e) {}
    }
  }

  /* ── 10. 동작 ────────────────────────────────────────────────────── */
  var sheet = el('sheet');
  var sheetTitle = el('sheet-title');
  var sheetBody = el('sheet-body');
  var sheetFoot = el('sheet-foot');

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
    ui.editing = null;
  }

  function openDraftSheet(chId) {
    var c = S.cases.filter(function (x) { return x.id === ui.caseId; })[0];
    if (!c) return;
    var d = c.channels[chId];
    var info = channelById(chId);
    ui.editing = { caseId: c.id, channel: chId };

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
    box.innerHTML = issues.length
      ? issues.map(function (m) { return '<div class="guard-line">' + icon('alert') + '<span>' + esc(m) + '</span></div>'; }).join('')
      : '<div class="guard-ok">' + icon('shield') + '<span>필수 규칙을 모두 통과했어요 (동·호수 없음 · 금지 문구 없음 · 연락처 정상)</span></div>';
    el('sheet-body-count').textContent = area.value.length + '자';
    if (titleInput && el('sheet-title-count')) el('sheet-title-count').textContent = titleInput.value.length + '자' + (ui.editing.channel === 'danggeun' ? ' (30자 권장)' : '');
  }

  function saveSheet() {
    if (!ui.editing) return;
    var c = S.cases.filter(function (x) { return x.id === ui.editing.caseId; })[0];
    var d = c.channels[ui.editing.channel];
    var titleInput = el('sheet-title-input');
    var area = el('sheet-text-area');
    if (titleInput) d.title = titleInput.value;
    d.text = area.value;
    if (d.status === 'held') d.status = 'draft';
    persist();
    var chId = ui.editing.channel;
    closeSheet();
    render();
    toast(channelById(chId).name + ' 초안을 저장했어요');
  }

  function openPhotoSheet(caseId, idx) {
    var c = S.cases.filter(function (x) { return x.id === caseId; })[0];
    if (!c) return;
    var p = c.photos[idx];
    openSheet(
      c.title + ' · ' + (p.phase === 'before' ? '시공 전' : '시공 후'),
      '<div class="photo-big"><span class="photo-img" style="' + toneBg(p.tone) + '"></span><span class="photo-phase">' + (p.phase === 'before' ? '전' : '후') + '</span></div>' +
      '<p class="photo-big-cap">' + esc(p.caption) + ' · ' + dateLabel(c.date) + ' · ' + esc(c.dong) + '</p>' +
      '<p class="muted" style="font-size:12px;margin-top:8px">게시할 때는 위치정보(EXIF·GPS)를 지운 사본만 올라갑니다. 원본은 그대로 둡니다.</p>',
      '<button class="btn btn-primary" data-act="sheet-close">' + icon('check') + '확인</button>'
    );
  }

  function publish(chId) {
    var c = S.cases.filter(function (x) { return x.id === ui.caseId; })[0];
    var d = c.channels[chId];
    var info = channelById(chId);
    var issues = guardCheck((d.title || '') + '\n' + (d.text || ''));

    if (d.status === 'done') return;

    if (issues.length) {
      toast('가드에 걸려요 — ' + issues.length + '건 먼저 고쳐 주세요', 'alert');
      openDraftSheet(chId);
      return;
    }

    if (d.status === 'draft' || d.status === 'held') {
      d.status = 'ready';
      toast(info.name + ' 승인 — 다음 실행에 올라갑니다');
    } else if (d.status === 'ready') {
      d.status = 'done';
      var used = S.channels.filter(function (x) { return x.id === chId; })[0];
      if (used) used.used = Math.min(used.limit || 99, (used.used || 0) + 1);
      S.relay.logs.unshift({ at: nowHM(), worker: '클로드', text: info.name + ' 게시 완료 · ' + c.title, result: 'ok' });
      toast(info.name + '에 올렸어요 (데모) · ' + nowHM());
    }
    persist();
    render();
  }

  function toggleHold(chId) {
    var c = S.cases.filter(function (x) { return x.id === ui.caseId; })[0];
    var d = c.channels[chId];
    if (d.status === 'held') { d.status = 'draft'; toast('보류를 풀었어요'); }
    else { d.status = 'held'; toast(channelById(chId).name + ' 초안을 보류했어요'); }
    persist();
    render();
  }

  function runNext() {
    var r = S.relay;
    if (r.paused) { toast('릴레이가 일시정지 중이에요', 'alert'); return; }
    if (!r.queue.length) { toast('대기 중인 작업이 없어요', 'alert'); return; }
    var q = r.queue.shift();
    r.logs.unshift({ at: nowHM(), worker: q.worker, text: q.title + ' — 완료', result: 'ok' });
    r.logs = r.logs.slice(0, 12);
    r.budget.used = Math.min(r.budget.limit, r.budget.used + 1);
    r.updatedAt = nowHM();
    var w = r.workers.filter(function (x) { return x.name === q.worker; })[0];
    if (w) w.usage = Math.min(100, w.usage + 1);
    persist();
    render();
    toast(q.worker + ' · "' + q.title.slice(0, 18) + '…" 완료 (데모)');
  }

  /* AI 운영 — 지시 넣기 · 루틴 실행 · 승인 · 재시도 */
  function addOrder() {
    var input = el('order-input');
    var sel = el('order-target');
    if (!input) return;
    var text = (input.value || '').trim();
    if (!text) {
      toast('지시할 내용을 먼저 적어 주세요', 'alert');
      input.focus();
      return;
    }
    var worker = pickWorker(sel ? sel.value : 'auto');
    S.relay.queue.unshift({
      id: 'q' + Date.now(),
      title: text,
      worker: worker,
      kind: '지시',
      waited: '방금'
    });
    S.relay.updatedAt = nowHM();
    persist();
    render();
    toast(worker + '에게 지시를 넣었어요 · 큐 맨 위');
    var again = el('order-input');
    if (again) again.focus();
  }

  function runRoutine(id) {
    var it = (S.relay.routines || []).filter(function (x) { return x.id === id; })[0];
    if (!it) return;
    if (!it.on) { toast('꺼진 루틴이에요 — 먼저 켜 주세요', 'alert'); return; }
    var worker = pickWorker('auto');
    var at = nowHM();
    it.last = at;
    S.relay.queue.unshift({
      id: 'q' + Date.now(),
      title: it.name,
      worker: worker,
      kind: '루틴',
      waited: '방금'
    });
    S.relay.logs.unshift({ at: at, worker: worker, text: '수동 실행 · ' + it.name, result: 'ok' });
    S.relay.logs = S.relay.logs.slice(0, 12);
    S.relay.updatedAt = at;
    persist();
    render();
    toast('루틴을 지금 실행했어요 · 큐에 넣었습니다');
  }

  function approveItem(id) {
    var it = (S.relay.approvals || []).filter(function (x) { return x.id === id; })[0];
    if (!it) return;
    S.relay.approvals = S.relay.approvals.filter(function (x) { return x.id !== id; });
    S.relay.budget.used = Math.min(S.relay.budget.limit, S.relay.budget.used + 1);
    S.relay.logs.unshift({ at: nowHM(), worker: '클로드', text: '대표 승인 → 실행 · ' + it.title, result: 'ok' });
    S.relay.logs = S.relay.logs.slice(0, 12);
    S.relay.updatedAt = nowHM();
    persist();
    render();
    toast(it.title + ' — 승인해서 실행했어요');
  }

  function deferItem(id) {
    var it = (S.relay.approvals || []).filter(function (x) { return x.id === id; })[0];
    if (!it) return;
    it.state = 'deferred';
    S.relay.logs.unshift({ at: nowHM(), worker: '클로드', text: '대표 보류 · ' + it.title, result: 'hold' });
    S.relay.logs = S.relay.logs.slice(0, 12);
    persist();
    render();
    toast(it.title + ' — 보류로 내렸어요');
  }

  function undeferItem(id) {
    var it = (S.relay.approvals || []).filter(function (x) { return x.id === id; })[0];
    if (!it) return;
    it.state = 'pending';
    persist();
    render();
    toast(it.title + ' — 승인 대기함으로 다시 올렸어요');
  }

  function retryLog(idx) {
    var l = S.relay.logs[idx];
    if (!l || l.result !== 'error') return;
    if (l.retried) { toast('이미 재시도를 예약했어요', 'alert'); return; }
    l.retried = true;
    var at = nowHM();
    S.relay.queue.unshift({
      id: 'q' + Date.now(),
      title: '재시도 · ' + l.text,
      worker: l.worker,
      kind: '재시도',
      waited: '방금'
    });
    S.relay.logs.unshift({ at: at, worker: l.worker, text: '재시도 예약 · ' + l.text, result: 'warn' });
    S.relay.logs = S.relay.logs.slice(0, 12);
    S.relay.updatedAt = at;
    persist();
    render();
    toast('재시도를 예약했어요 · 다음 실행에서 다시 시도합니다');
  }

  function copyNotice(siteId) {
    var s = siteById(siteId);
    if (!s) return;
    var text = customerNotice(s);
    copyText(text).then(function (ok) {
      if (ok) toast(s.dong + ' 고객 안내문을 복사했어요');
      else openSheet('고객 안내문', '<div class="sheet-label"><span>아래 내용을 직접 선택해 복사해 주세요</span></div>' +
        '<textarea class="sheet-area" readonly>' + esc(text) + '</textarea>',
        '<a class="btn btn-primary" href="tel:' + S.settings.contact.replace(/[^0-9+]/g, '') + '">' + icon('phone') + '전화 걸기</a>' +
        '<button class="btn" data-act="sheet-close">닫기</button>');
    });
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

  /* ── 11. 이벤트 ──────────────────────────────────────────────────── */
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

      case 'sched-toggle':
        ui.openSched = ui.openSched === t.getAttribute('data-id') ? null : t.getAttribute('data-id');
        render();
        break;

      case 'weather-more':
        ui.weatherMore = !ui.weatherMore;
        render();
        break;

      case 'alert-open':
        go(t.getAttribute('data-tab-target'), { filter: t.getAttribute('data-filter') || 'all' });
        break;

      case 'case-select':
        ui.caseId = t.getAttribute('data-id');
        ui.channel = 'danggeun';
        persist(); render();
        break;

      case 'ch-select':
        ui.channel = t.getAttribute('data-id');
        persist(); render();
        break;

      case 'publish': publish(t.getAttribute('data-ch') || ui.channel); break;
      case 'hold': toggleHold(t.getAttribute('data-ch') || ui.channel); break;
      case 'edit': openDraftSheet(t.getAttribute('data-ch') || ui.channel); break;
      case 'photo-open': openPhotoSheet(t.getAttribute('data-case'), Number(t.getAttribute('data-idx'))); break;

      case 'filter':
        ui.siteFilter = t.getAttribute('data-id');
        render();
        break;

      case 'site-toggle':
        ui.openSite = ui.openSite === t.getAttribute('data-id') ? null : t.getAttribute('data-id');
        render();
        break;

      case 'copy-notice': copyNotice(t.getAttribute('data-id')); break;

      case 'relay-toggle':
        S.relay.paused = !S.relay.paused;
        S.relay.updatedAt = nowHM();
        persist(); render();
        toast(S.relay.paused ? '릴레이를 일시정지했어요' : '릴레이를 다시 켰어요');
        break;

      case 'run-next': runNext(); break;

      case 'order-chip': {
        var oi = el('order-input');
        if (oi) {
          oi.value = t.getAttribute('data-text') || '';
          oi.focus();
          oi.setSelectionRange(oi.value.length, oi.value.length);
        }
        break;
      }

      case 'routine-toggle': {
        var ri = (S.relay.routines || []).filter(function (x) { return x.id === t.getAttribute('data-id'); })[0];
        if (!ri) break;
        ri.on = !ri.on;
        persist(); render();
        toast(ri.name + ' ' + (ri.on ? '자동 실행 켜짐' : '자동 실행 꺼짐'));
        break;
      }

      case 'routine-run': runRoutine(t.getAttribute('data-id')); break;

      case 'approve': approveItem(t.getAttribute('data-id')); break;
      case 'defer': deferItem(t.getAttribute('data-id')); break;
      case 'undefer': undeferItem(t.getAttribute('data-id')); break;

      case 'log-retry': retryLog(Number(t.getAttribute('data-idx'))); break;

      case 'conn-toggle': {
        var id = t.getAttribute('data-id');
        var c = S.settings.connections.filter(function (x) { return x.id === id; })[0];
        if (!c) break;
        if (c.state === 'off') { c.state = 'on'; toast(c.name + ' 연결을 켰어요 (데모)'); }
        else {
          if (c.state === 'check' || c.state === 'limit') toast(c.name + '은(는) 확인이 필요해 연결을 유지했어요', 'alert');
          else { c.state = 'off'; toast(c.name + ' 연결을 껐어요 (데모)'); }
        }
        persist(); render();
        break;
      }

      case 'rule-toggle': {
        var rid = t.getAttribute('data-id');
        var r = S.settings.rules.filter(function (x) { return x.id === rid; })[0];
        if (r) { r.on = !r.on; persist(); render(); toast(r.label + ' ' + (r.on ? '켜짐' : '꺼짐')); }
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
          window.setTimeout(function () { ui.resetArmed = false; if (ui.tab === 'settings') render(); }, 4000);
          break;
        }
        try { window.localStorage.removeItem(STORAGE_KEY); } catch (err) {}
        S = JSON.parse(JSON.stringify(DEMO));
        ui.resetArmed = false;
        ui.caseId = S.cases[0].id;
        ui.channel = 'danggeun';
        ui.siteFilter = 'all';
        ui.openSched = null;
        ui.openSite = null;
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

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !sheet.hidden) closeSheet();
    if (e.key === 'Enter' && e.target && e.target.id === 'phrase-input') {
      var btn = document.querySelector('[data-act="phrase-add"]');
      if (btn) btn.click();
    }
  });

  /* 시트가 열려 있지 않으면 hidden 속성이 있어도 클릭 대상이 되지 않도록 */
  sheet.addEventListener('transitionend', function () {});

  /* ── 12. 시작 ────────────────────────────────────────────────────── */
  var hash = (window.location.hash || '').replace('#', '').replace('/', '');
  if (TABS.indexOf(hash) >= 0) ui.tab = hash;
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
