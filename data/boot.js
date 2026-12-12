/* ==========================================================================
   만물인테리어 24시 AI 운영 허브 — data/boot.js
   화면(app.js)보다 먼저 돌면서 '어떤 데이터로 시작할지'를 정합니다.

   1) 기본은 LIVE — data/live-state.json 을 fetch 해서 window.MOCK_STATE 로 넘깁니다.
   2) fetch 가 안 되면(예: file:// 로 열었거나 파일이 없음) DEMO 데이터로 내려갑니다.
   3) 설정 탭의 [LIVE / 데모] 토글이 localStorage 'manmul-jin.mode' 를 바꾸고 새로고침합니다.
   4) 저장 키는 모드별로 분리합니다 — LIVE 'manmul-jin.v5.live' · DEMO 'manmul-jin.v5.demo'.
      여기서 정한 키를 window.JIN_STORAGE_KEY 로 넘겨 app.js 가 그대로 쓰게 합니다.
      (예전 통합 키 'manmul-jin.v5' 는 app.js 가 같은 모드일 때 한 번만 옮겨 옵니다.)
   ========================================================================== */
(function () {
  'use strict';

  var MODE_KEY = 'manmul-jin.mode';
  var STORAGE_BASE = 'manmul-jin.v5';
  var mode = 'live';
  try { mode = window.localStorage.getItem(MODE_KEY) || 'live'; } catch (e) { /* 제한 환경 */ }

  window.JIN_MODE = 'demo';                       /* 성공해야 live 로 바뀝니다 */
  window.JIN_BOOT = { requested: mode, error: '', loadedAt: '' };

  /* 모드가 확정될 때마다 그 모드의 저장 키를 같이 정해 둡니다 */
  function useMode(next, error) {
    window.JIN_MODE = next;
    window.JIN_STORAGE_KEY = STORAGE_BASE + '.' + next;
    if (error) window.JIN_BOOT.error = error;
  }
  useMode('demo', '');

  function startApp() {
    var s = document.createElement('script');
    s.src = 'app.js';
    s.async = false;
    s.onerror = function () {
      /* app.js 조차 못 읽는 경우: 화면에 알만 남깁니다 */
      var v = document.getElementById('view');
      if (v) v.textContent = 'app.js 를 읽지 못했습니다. 폴더 구조를 확인해 주세요.';
    };
    document.body.appendChild(s);
  }

  if (mode !== 'live') {
    useMode('demo', '설정에서 데모 데이터를 골랐습니다');
    startApp();
    return;
  }

  /* file:// 로 열면 fetch 자체가 막히므로 시도하지 않고 바로 DEMO 로 내려갑니다. */
  if (window.location.protocol === 'file:') {
    useMode('demo', 'file:// 로 열어 LIVE 파일을 읽을 수 없습니다 (로컬 서버로 열면 LIVE)');
    startApp();
    return;
  }

  var ctrl = (typeof window.AbortController === 'function') ? new window.AbortController() : null;
  var timer = window.setTimeout(function () { if (ctrl) ctrl.abort(); }, 5000);

  function done() { window.clearTimeout(timer); }

  fetch('data/live-state.json?t=' + Date.now(), {
    cache: 'no-store',
    signal: ctrl ? ctrl.signal : undefined
  }).then(function (r) {
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  }).then(function (state) {
    if (!state || !state.loops || !state.teams || !state.settings) {
      throw new Error('LIVE 상태 형식이 아닙니다');
    }
    done();
    window.MOCK_STATE = state;
    useMode('live', '');
    window.JIN_META = state.live || {};
    window.JIN_BOOT.loadedAt = (state.live && state.live.generatedAt) || '';
    startApp();
  }).catch(function (err) {
    done();
    useMode('demo', String((err && err.message) || err));
    startApp();
  });
})();
