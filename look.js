/* 줄자 그림. steps = [{name, done, of}], done 이 null 이면 아직 모르는 것. 화면의 글은 chain.py 가 준 말과 같게 보입니다. */
function jinEsc(text) {
  return String(text).replace(/[&<>"']/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; });
}
function jinTape(steps) {
  /* 모양이 어긋난 값(없음 · 음수 · 글자)이 와도 막대가 넘치거나 뒤로 가지 않게 합니다 */
  steps = Array.isArray(steps) ? steps.filter(function (s) { return s && typeof s === 'object'; }) : [];
  if (!steps.length) return '';
  function num(v) { v = Number(v); return isFinite(v) && v > 0 ? v : 0; }
  function name(s) { return s.name == null ? '' : s.name; }
  /* 전체를 모르는데 시작은 했으면 반만 뽑고, 아무것도 모르면 빠졌다고 하지 않습니다 */
  var part = steps.map(function (s) { return num(s.of) ? Math.min(num(s.done) / num(s.of), 1) : num(s.done) ? .5 : 0; });
  var dark = steps.map(function (s) { return !num(s.of) && !num(s.done); });
  var last = part.reduce(function (n, p, i) { return p > 0 ? i : n; }, -1);
  var now = part.findIndex(function (p) { return p < 1; });
  var at = last < 0 ? 0 : (last + part[last]) / steps.length * 100;
  var said = steps.map(function (s, i) { return name(s) + (part[i] >= 1 ? ' 됨' : i < last && !part[i] ? (dark[i] ? ' 모름' : ' 빠짐') : part[i] ? ' 하는 중' : ' 아직'); }).join(', ');
  return '<div class="j-tape" role="img" aria-label="' + jinEsc(said) + '" style="--at:' + at.toFixed(1) + '%"><div class="j-pull"><i></i></div><ul class="j-marks" aria-hidden="true">' +
    steps.map(function (s, i) {
      return '<li class="' + (part[i] >= 1 ? 'whole' : i < last && !part[i] && !dark[i] ? 'gap' : i === now ? 'now' : '') + '">' + jinEsc(name(s)) + '</li>';
    }).join('') + '</ul></div>';
}
