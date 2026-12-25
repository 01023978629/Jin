/* 줄자 그림. steps = [{name, done, of}], done 이 null 이면 아직 모르는 것. 화면의 글은 chain.py 가 준 말과 같게 보입니다. */
function jinEsc(text) {
  return String(text).replace(/[&<>"']/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; });
}
function jinTape(steps) {
  /* 전체를 모르는데 시작은 했으면 반만 뽑고, 아무것도 모르면 빠졌다고 하지 않습니다 */
  var part = steps.map(function (s) { return s.of ? Math.min((s.done || 0) / s.of, 1) : s.done ? .5 : 0; });
  var dark = steps.map(function (s) { return !s.of && !s.done; });
  var last = part.reduce(function (n, p, i) { return p > 0 ? i : n; }, -1);
  var now = part.findIndex(function (p) { return p < 1; });
  var at = last < 0 ? 0 : (last + part[last]) / steps.length * 100;
  var said = steps.map(function (s, i) { return s.name + (part[i] >= 1 ? ' 됨' : i < last && !part[i] ? (dark[i] ? ' 모름' : ' 빠짐') : part[i] ? ' 하는 중' : ' 아직'); }).join(', ');
  return '<div class="j-tape" role="img" aria-label="' + jinEsc(said) + '" style="--at:' + at.toFixed(1) + '%"><div class="j-pull"><i></i></div><ul class="j-marks" aria-hidden="true">' +
    steps.map(function (s, i) {
      return '<li class="' + (part[i] >= 1 ? 'whole' : i < last && !part[i] && !dark[i] ? 'gap' : i === now ? 'now' : '') + '">' + jinEsc(s.name) + '</li>';
    }).join('') + '</ul></div>';
}

/* 꾸미는 그림. 모두 직접 그린 단색 그림이고, 색은 look.css 의 변수를 따라 밝고 어두운 화면에 함께 맞습니다.
   뜻은 늘 옆의 글이 말하므로 화면 읽기에서는 건너뜁니다. */
var JIN_ART = {
  home: '<path class="f" d="M10 23v17h28V23"/><path class="t" d="M20 40V29h8v11"/><path d="M6 25 24 9l18 16"/>',
  bath: '<path class="f" d="M6 26h36v3c0 7-4 10-10 10H16c-6 0-10-3-10-10z"/><path d="M12 26V13c0-5 8-5 8 0M15 39l-2 4M33 39l2 4"/><circle class="t" cx="31" cy="19" r="3"/><circle class="t" cx="37" cy="13" r="2"/>',
  drop: '<path class="f" d="M24 6c8 10 12 15 12 22a12 12 0 0 1-24 0c0-7 4-12 12-22z"/><path class="t" d="M19 29a5 5 0 0 0 5 5"/>',
  window: '<path class="f" d="M9 8h30v28H9z"/><path d="M24 8v28M9 22h30"/><path class="t" d="M6 36h36v5H6z"/>',
  paint: '<path class="t" d="M8 9h27v11H8z"/><path d="M35 14h6v12H24v6"/><path class="f" d="M21 32h6v10h-6z"/>',
  cook: '<path class="f" d="M10 20h28v14c0 4-2 6-6 6H16c-4 0-6-2-6-6z"/><path d="M6 20h36M10 26H6M38 26h4"/><path class="t" d="M20 15h8v5h-8z"/>',
  start: '<path class="t" d="M12 9h18l6 6v5H12z"/><path class="f" d="M20 20h6v21h-6z"/>',
  check: '<path class="f" d="M11 6h20l7 7v29H11z"/><path d="M17 15h9M17 22h14"/><path class="t" d="m17 32 5 5 10-10-3-3-7 7-2-2z"/>',
  reply: '<path class="f" d="M6 9h36v24H22l-9 8v-8H6z"/><circle class="t" cx="17" cy="21" r="2.5"/><circle class="t" cx="24" cy="21" r="2.5"/><circle class="t" cx="31" cy="21" r="2.5"/>',
  tell: '<path class="t" d="M20 17 38 8v28l-18-9z"/><path class="f" d="M8 17h12v10H8z"/><path d="m13 27 3 13h6l-3-13"/>',
  money: '<path class="f" d="M5 13h38v23H5z"/><circle class="t" cx="24" cy="24.5" r="6.5"/><path d="M11 19v11M37 19v11"/>',
  day: '<path class="f" d="M8 11h32v30H8z"/><path class="t" d="M8 11h32v9H8z"/><path d="M16 6v8M32 6v8M15 28h5M28 28h5M15 34h5"/>',
  team: '<path class="f" d="M10 41c0-9 5-13 14-13s14 4 14 13z"/><path class="t" d="M14 17a10 10 0 0 1 20 0z"/><path d="M16 17v3a8 8 0 0 0 16 0v-3M11 17h26"/>',
  tools: '<path class="f" d="M6 20h36v20H6z"/><path d="M17 20v-7h14v7M6 28h36"/><path class="t" d="M20 25h8v7h-8z"/>',
  rest: '<path class="f" d="M10 18h24v14c0 5-3 8-8 8h-8c-5 0-8-3-8-8z"/><path d="M34 22h3c6 0 6 11 0 11h-3M7 43h30"/><path class="t" d="M18 14c-3-4 3-4 0-8M26 14c-3-4 3-4 0-8"/>'
};
function jinArt(name) {
  return '<svg class="j-art" viewBox="0 0 48 48" aria-hidden="true">' + (JIN_ART[name] || JIN_ART.home) + '</svg>';
}
/* 공사 이름에서 알맞은 그림을 고릅니다 */
function jinSiteArt(name) {
  var kinds = [['욕실|화장실|욕조', 'bath'], ['누수|방수|배관|보일러|난방|배수', 'drop'], ['창호|창문|샷시|새시|유리', 'window'], ['도배|도장|페인트|벽지', 'paint'], ['주방|싱크', 'cook']];
  var hit = kinds.find(function (k) { return new RegExp(k[0]).test(name); });
  return jinArt(hit ? hit[1] : 'home');
}
/* AI 직원 얼굴: 안전모 색으로 서로 다르게 보입니다 */
function jinFace(n) {
  var look = ['M19 29h.01M29 29h.01', 'M18 29.5q1.5-2 3 0M27 29.5q1.5-2 3 0', 'M17 28.5h5M26 28.5h5', 'M19 29h.01M27 29.5q1.5-2 3 0'][n % 4];
  return '<svg class="j-face c' + n % 5 + '" viewBox="0 0 48 48" aria-hidden="true"><circle class="g" cx="24" cy="24" r="24"/><path class="b" d="M9 48c1-7 6-10 15-10s14 3 15 10z"/>' +
    '<circle class="s" cx="24" cy="28" r="11.5"/><path class="h" d="M12 23a12 12 0 0 1 24 0z"/><path class="h" d="M9 22.5h30v3.5H9z"/><path class="r" d="M22 11h4v11h-4z"/><path class="e" d="' + look + '"/><path class="m" d="M21 33.5q3 2.5 6 0"/></svg>';
}
/* 화면마다 다른 작은 풍경. 아래 칸의 윗변을 바닥 삼아 섭니다 */
function jinScene(name) {
  var thing = {
    lamp: '<path d="M14 80V40M4 80h20"/><path class="t" d="M4 40 10 22h8l6 18z"/>',
    plant: '<path class="b" d="M4 60h24l-4 20H8z"/><path class="p" d="M16 60C2 52 2 38 6 32c8 6 10 16 10 28zM16 60c0-16 4-28 14-34 2 12 0 26-14 34z"/>',
    mug: '<path class="f" d="M2 56h22v18c0 4-2 6-6 6H8c-4 0-6-2-6-6zM24 61h4c5 0 5 11 0 11h-4"/><path d="M9 50c-3-4 3-5 0-9M17 50c-3-4 3-5 0-9"/>',
    ladder: '<path d="M6 80 20 16h6l14 64M17 30h12M14 44h18M11 58h24M8 71h30"/>',
    bucket: '<path class="b" d="M2 56h28l-4 24H6z"/><path d="M4 56c0-16 24-16 24 0"/><path class="t" d="M2 56h28v5H2z"/>',
    roller: '<path class="t" d="M2 24h26v11H2z"/><path d="M28 29h7v13H19v8"/><path class="b" d="M16 50h6v30h-6z"/>',
    phone: '<path class="b" d="M4 58h34l3 22H1z"/><path class="t" d="M0 46h42v9H31v-3H11v3H0z"/><circle class="f" cx="21" cy="68" r="6"/>',
    note: '<path class="f" d="M2 40h26v40H2z"/><path d="M8 50h14M8 58h14M8 66h8"/>',
    box: '<path class="b" d="M2 50h46v30H2z"/><path d="M16 50v-9h18v9M2 62h46"/><path class="t" d="M20 58h10v9H20z"/>',
    cone: '<path class="t" d="M12 36h6l8 40H4z"/><path class="f" d="M9 52h12l2 10H7z"/><path d="M0 79h30"/>',
    level: '<path class="t" d="M0 68h54v12H0z"/><path class="f" d="M20 71h14v6H20z"/>'
  };
  var row = { ok: [['note', 6], ['mug', 44], ['plant', 86], ['lamp', 126]], site: [['cone', 0], ['ladder', 40], ['bucket', 86], ['roller', 124]], call: [['phone', 0], ['mug', 54], ['plant', 98]], ai: [['ladder', 0], ['mug', 50], ['plant', 92], ['lamp', 132]], more: [['level', 0], ['box', 62], ['cone', 120]] }[name] || [];
  return '<svg class="j-scene" viewBox="0 0 160 80" preserveAspectRatio="xMaxYMax meet" aria-hidden="true">' +
    row.map(function (t) { return '<g transform="translate(' + t[1] + ')">' + thing[t[0]] + '</g>'; }).join('') + '</svg>';
}
