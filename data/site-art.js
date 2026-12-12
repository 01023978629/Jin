/* ==========================================================================
   만물인테리어 24시 AI 운영 허브 — UI-First v5
   data/site-art.js — 공정별 커스텀 SVG 현장 일러스트

   스톡 사진 대신, 어떤 시공인지 한눈에 읽히는 그림을 그립니다.
     vent        환풍기 덕트 (전: 틈·녹·바람 / 후: 새 그릴·실링)
     waterproof  욕실 도막방수 (전: 1차 도포 / 후: 2차 + 보강 + 담수)
     pipe        베란다 우수관 (전: 부식·누수 / 후: 새 배관·클램프)
     valve       분배기 밸브 (전: 녹·패킹 / 후: 새 황동·핸들·압력계)
     floor       창가 바닥 미장 (전: 들뜸·물얼룩 / 후: 미장 마감)

   window.SITE_ART.svg(kind, after) -> '<svg viewBox="0 0 160 120" …>'
   ========================================================================== */

(function () {
  'use strict';

  var seq = 0;

  var LABEL = {
    vent: '환풍기 덕트',
    waterproof: '욕실 도막방수',
    pipe: '베란다 우수관',
    valve: '분배기 밸브',
    floor: '창가 바닥 미장'
  };

  function g(id, stops, x2, y2) {
    return '<linearGradient id="' + id + '" x1="0" y1="0" x2="' + (x2 == null ? 0.4 : x2) + '" y2="' + (y2 == null ? 1 : y2) + '">' + stops + '</linearGradient>';
  }
  function st(o, c, op) {
    return '<stop offset="' + o + '" stop-color="' + c + '"' + (op == null ? '' : ' stop-opacity="' + op + '"') + '/>';
  }
  function dots(list, fill, op, r) {
    return list.map(function (p) {
      return '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="' + (p[2] || r || 1.4) + '" fill="' + fill + '" opacity="' + (p[3] || op || 0.7) + '"/>';
    }).join('');
  }

  /* ── 환풍기 덕트 ─────────────────────────────────────────────────── */
  function vent(after, u) {
    var out = '<defs>' +
      g(u + 'w', st(0, '#f6f0e5') + st(1, '#d9ccb8')) +
      g(u + 'f', after ? st(0, '#ffffff') + st(1, '#c4d2de') : st(0, '#b39b80') + st(1, '#6a5844')) +
      g(u + 'sl', after ? st(0, '#ffffff') + st(1, '#cddae4') : st(0, '#b9a68a') + st(1, '#584734')) +
      g(u + 'du', st(0, '#141d24') + st(1, '#3b4751')) +
      '<clipPath id="' + u + 'cl"><rect x="50" y="45" width="60" height="38" rx="3"/></clipPath>' +
      '</defs>';

    out += '<rect width="160" height="120" fill="url(#' + u + 'w)"/>';
    out += '<rect width="160" height="15" fill="#fdfaf3" opacity=".95"/>';
    out += '<path d="M0 15H160" stroke="#c7baa5" stroke-width="1.2" fill="none"/>';
    out += '<rect y="103" width="160" height="17" fill="#c9bca2" opacity=".5"/>';
    out += '<path d="M0 103H160" stroke="#b4a68f" stroke-width="1.2" fill="none"/>';
    out += '<g stroke="#b9c3cb" stroke-width=".8" opacity=".4" fill="none">' +
      '<path d="M16 103v17M40 103v17M64 103v17M88 103v17M112 103v17M136 103v17"/></g>';
    /* 벽 그늘 */
    out += '<ellipse cx="82" cy="66" rx="52" ry="36" fill="#b09f86" opacity=".22"/>';
    /* 덕트 구멍 */
    out += '<ellipse cx="80" cy="30" rx="30" ry="6" fill="#6b5946" opacity=".3"/>';
    out += '<rect x="48" y="44" width="68" height="50" rx="5" fill="#6d5c49" opacity=".35"/>';
    /* 프레임 */
    out += '<rect x="42" y="38" width="76" height="52" rx="5" fill="url(#' + u + 'f)" stroke="' + (after ? '#a9bccb' : '#4f3f2d') + '" stroke-width="1.8"/>';
    out += '<rect x="50" y="45" width="60" height="38" rx="3" fill="url(#' + u + 'du)"/>';

    /* 날개 */
    var rows = '';
    for (var i = 0; i < 5; i++) {
      var y = 48 + i * 7;
      if (after) {
        rows += '<rect x="50" y="' + y + '" width="60" height="4.6" rx="2.2" fill="url(#' + u + 'sl)"/>';
        rows += '<path d="M52 ' + (y + 1.1) + 'H108" stroke="#ffffff" stroke-width="1" opacity=".8" fill="none"/>';
      } else {
        var tilt = i === 3 ? 5 : (i === 4 ? -3 : (i === 1 ? 1.5 : 0));
        rows += '<g transform="rotate(' + tilt + ' 80 ' + (y + 2.3) + ')">' +
          '<rect x="46" y="' + y + '" width="68" height="4.6" rx="2" fill="url(#' + u + 'sl)"/>' +
          '<path d="M48 ' + (y + 4.2) + 'H112" stroke="#2f251c" stroke-width=".9" opacity=".45" fill="none"/></g>';
      }
    }
    out += '<g clip-path="url(#' + u + 'cl)">' + rows + '</g>';

    if (!after) {
      /* 빠진 날개 틈 · 바람 · 녹 */
      out += '<path d="M96 60 L110 66 L110 82 L96 82 Z" fill="#0f171d" opacity=".65"/>';
      out += '<path d="M112 56 L146 47 M116 64 L150 58 M114 72 L144 74" stroke="#8fc6d8" stroke-width="2.3" opacity=".9" fill="none" stroke-linecap="round"/>';
      out += '<path d="M140 44 q7 -3 9 2 t-2 7" stroke="#a9d7e5" stroke-width="1.8" opacity=".75" fill="none"/>';
      out += '<path d="M48 82 q12 -5 24 -1" stroke="#8a4c2b" stroke-width="3" opacity=".5" fill="none"/>';
      out += dots([[52, 50, 2.4, .55], [101, 48, 2, .5], [104, 80, 1.8, .5], [57, 77, 1.5, .4]], '#8b4a27');
      out += '<ellipse cx="80" cy="40" rx="24" ry="3.4" fill="#3a2d22" opacity=".5"/>';
      out += '<circle cx="104" cy="82" r="2.2" fill="#241c15"/>';
    } else {
      /* 실링 비드 · 새 나사 */
      out += '<rect x="38" y="34" width="84" height="60" rx="9" fill="none" stroke="#e6ebef" stroke-width="5"/>';
      out += '<rect x="38" y="34" width="84" height="60" rx="9" fill="none" stroke="#ffffff" stroke-width="1.8" opacity=".95"/>';
      out += '<path d="M120 50 L144 44 M124 58 L148 54" stroke="#a8d3c6" stroke-width="2.2" opacity=".65" fill="none" stroke-linecap="round"/>';
      out += '<circle cx="46" cy="42" r="2.1" fill="#fbfdfe" stroke="#a7b6c2" stroke-width=".8"/>';
      out += '<circle cx="114" cy="42" r="2.1" fill="#fbfdfe" stroke="#a7b6c2" stroke-width=".8"/>';
      out += '<circle cx="46" cy="86" r="2.1" fill="#fbfdfe" stroke="#a7b6c2" stroke-width=".8"/>';
      out += '<circle cx="114" cy="86" r="2.1" fill="#fbfdfe" stroke="#a7b6c2" stroke-width=".8"/>';
      out += '<path d="M51 41 L63 41" stroke="#ffffff" stroke-width="2" opacity=".85" fill="none"/>';
      out += '<rect x="50" y="45" width="60" height="38" rx="3" fill="none" stroke="#93a7b5" stroke-width=".8" opacity=".6"/>';
    }
    return out;
  }

  /* ── 욕실 도막방수 (1차 · 2차) ───────────────────────────────────── */
  function waterproof(after, u) {
    var out = '<defs>' +
      g(u + 'fl', st(0, '#e4edf1') + st(1, '#c8d6dc')) +
      g(u + 'coat', after ? st(0, '#41616f') + st(1, '#243c48') : st(0, '#7b8b94') + st(1, '#586872')) +
      g(u + 'wt', st(0, '#9fd2e2', .5) + st(1, '#5b9db6', .4)) +
      '</defs>';
    out += '<rect width="160" height="120" fill="#e9eff2"/>';
    /* 욕실 벽 테두리 */
    out += '<rect x="0" y="0" width="160" height="120" fill="none" stroke="#c8d5dc" stroke-width="10"/>';
    out += '<rect x="10" y="10" width="140" height="100" fill="none" stroke="#f7fbfc" stroke-width="2.6"/>';
    out += '<rect x="14" y="14" width="132" height="92" rx="7" fill="url(#' + u + 'fl)"/>';
    out += '<g stroke="#b9c9d1" stroke-width="1" opacity=".55" fill="none">' +
      '<path d="M36 14v92M58 14v92M80 14v92M102 14v92M124 14v92M14 36h132M14 58h132M14 80h132M14 102h132"/></g>';

    if (after) {
      out += '<rect x="14" y="14" width="132" height="92" rx="7" fill="url(#' + u + 'coat)"/>';
      out += '<g stroke="#5c7f8d" stroke-width="1" opacity=".45" fill="none">' +
        '<path d="M36 14v92M58 14v92M80 14v92M102 14v92M124 14v92"/></g>';
      out += dots([[26, 26, 1.6, .5], [42, 46, 1.2, .45], [68, 30, 1.5, .4], [74, 74, 1.8, .5], [92, 40, 1.3, .45],
        [110, 68, 1.6, .4], [128, 30, 1.2, .45], [134, 90, 1.7, .5], [30, 82, 1.4, .4], [64, 96, 1.5, .45],
        [98, 100, 1.2, .4], [120, 54, 1.4, .45], [48, 68, 1.1, .4], [86, 22, 1.2, .35]], '#7ea4b3');
      /* 보강 테이프 — 배관 주위 + 배수구 + 모서리 */
      out += '<rect x="95" y="18" width="40" height="30" rx="8" fill="none" stroke="#cfd9dc" stroke-width="4.2" opacity=".85"/>';
      out += '<path d="M18 22 H52" stroke="#cfd9dc" stroke-width="5" opacity=".8" stroke-linecap="round" fill="none"/>';
      out += '<circle cx="58" cy="74" r="15" fill="none" stroke="#cfd9dc" stroke-width="4" opacity=".7"/>';
      out += '<path d="M18 104 H46" stroke="#c4d1d5" stroke-width="4.4" opacity=".55" stroke-linecap="round" fill="none"/>';
      /* 담수 */
      out += '<rect x="14" y="14" width="132" height="92" rx="7" fill="url(#' + u + 'wt)"/>';
      out += '<path d="M26 30 q14 -5 28 0 M46 50 q16 -5 32 0 M84 96 q16 -5 30 0 M110 66 q10 -4 18 0" stroke="#e9f6fb" stroke-width="1.6" opacity=".5" fill="none"/>';
    } else {
      /* 1차 도포 — 왼쪽 절반, 젖은 경계와 롤러 자국 */
      out += '<path d="M14 18 L88 15 C84 40 92 62 96 86 C97 96 96 102 94 105 L14 105 Z" fill="url(#' + u + 'coat)"/>';
      out += '<path d="M88 15 C84 40 92 62 96 86 C97 96 96 102 94 105" stroke="#43525b" stroke-width="2" fill="none"/>';
      out += '<path d="M88 15 C84 40 92 62 96 86 C97 96 96 102 94 105" stroke="#a9c3c9" stroke-width="1" fill="none" opacity=".8"/>';
      out += '<g stroke="#71838b" stroke-width="4.4" opacity=".6" fill="none" stroke-linecap="round">' +
        '<path d="M22 26 L28 96 M40 24 L46 98 M58 22 L64 98 M76 20 L82 92"/></g>';
      out += '<g stroke="#93a6ad" stroke-width="1.6" opacity=".6" fill="none">' +
        '<path d="M22 26 L28 96 M40 24 L46 98 M58 22 L64 98 M76 20 L82 92"/></g>';
      /* 롤러 · 프라이머 통 */
      out += '<g transform="rotate(22 120 92)"><rect x="102" y="87" width="32" height="10" rx="5" fill="#cfdae0" stroke="#9fadb6" stroke-width=".9"/>' +
        '<path d="M104 90h28M104 94h28" stroke="#b3c1c9" stroke-width="1.2" fill="none"/></g>';
      out += '<g transform="rotate(22 138 88)"><rect x="132" y="74" width="4" height="15" rx="2" fill="#8d9aa3"/></g>';
    }

    /* 배관 관통부 */
    out += '<circle cx="116" cy="30" r="8.4" fill="#c4cfd5"/><circle cx="116" cy="30" r="4.8" fill="#74828a"/>';
    out += '<circle cx="132" cy="46" r="6.6" fill="#c4cfd5"/><circle cx="132" cy="46" r="3.4" fill="#74828a"/>';
    out += '<path d="M116 21.6 c3 -3.4 8 -3.4 10 0" stroke="#e8eef2" stroke-width="1.4" fill="none" opacity=".85"/>';

    /* 배수구 */
    out += '<ellipse cx="58" cy="74" rx="13" ry="9" fill="#aebdc4"/>';
    out += '<ellipse cx="58" cy="73" rx="9.5" ry="6.4" fill="#55666f"/>';
    out += '<g stroke="#29373f" stroke-width="1.5" opacity=".85" fill="none"><path d="M51 71h14M51 75h14M55 68v10M62 68v10"/></g>';
    if (after) out += '<ellipse cx="58" cy="73" rx="9" ry="6" fill="#7fc0d4" opacity=".5"/>';
    return out;
  }

  /* ── 베란다 우수관 ───────────────────────────────────────────────── */
  function pipe(after, u) {
    var out = '<defs>' +
      g(u + 'w', st(0, '#f1ebe0') + st(1, '#d8cdbb')) +
      g(u + 'sky', st(0, '#d8ecf3') + st(1, '#b7d5e0')) +
      g(u + 'p', after ? st(0, '#ffffff') + st(1, '#c7d4dd') : st(0, '#a8a49c') + st(1, '#6f6a61'), 1, 0) +
      '</defs>';
    out += '<rect width="160" height="120" fill="url(#' + u + 'w)"/>';
    /* 창 */
    out += '<rect x="12" y="10" width="62" height="54" rx="3" fill="url(#' + u + 'sky)"/>';
    out += '<path d="M12 27h62" stroke="#ffffff" stroke-width="2" opacity=".5" fill="none"/>';
    out += '<rect x="12" y="10" width="62" height="54" rx="3" fill="none" stroke="#ccd6da" stroke-width="3.2"/>';
    out += '<path d="M43 10v54M12 37h62" stroke="#ccd6da" stroke-width="2.4" fill="none"/>';
    out += '<rect x="8" y="63" width="70" height="5" rx="2" fill="#e8e3d9" stroke="#c7c0b2" stroke-width="1"/>';
    /* 바닥 */
    out += '<path d="M0 96 L160 84 L160 120 L0 120 Z" fill="#d6cdbd"/>';
    out += '<path d="M0 96 L160 84" stroke="#bdb29e" stroke-width="1.4" fill="none"/>';
    out += '<g stroke="#c2b7a3" stroke-width="1" opacity=".55" fill="none"><path d="M20 95 L14 120M64 92 L60 120M108 89 L106 120M144 87 L146 120"/></g>';
    out += '<g stroke="#c9bdab" stroke-width="1" opacity=".35" fill="none"><path d="M0 74h160M0 85h160"/></g>';
    /* 배관 그늘 */
    out += '<path d="M118 10 V90 Q118 106 132 106 H146" stroke="#8a7d68" stroke-width="16" fill="none" opacity=".16" stroke-linecap="round"/>';
    /* 배관 본체 */
    out += '<path d="M112 4 V90 Q112 104 126 104 H146" stroke="url(#' + u + 'p)" stroke-width="14" fill="none" stroke-linecap="round"/>';
    out += '<path d="M108 6 V88 Q108 98 116 98 H124" stroke="#ffffff" stroke-width="2.2" opacity="' + (after ? '.85' : '.3') + '" fill="none"/>';
    /* 천장 관통 칼라 */
    out += '<rect x="101" y="0" width="22" height="8" rx="2.5" fill="' + (after ? '#eff4f7' : '#8d877e') + '" stroke="' + (after ? '#c6d2da' : '#6c675e') + '" stroke-width="1"/>';
    /* 클램프 */
    out += '<rect x="103" y="28" width="18" height="7" rx="2.2" fill="' + (after ? '#ccd6dc' : '#8c7861') + '" stroke="' + (after ? '#a9b8c2' : '#695844') + '" stroke-width="1"/>';
    out += '<rect x="103" y="60" width="18" height="7" rx="2.2" fill="' + (after ? '#ccd6dc' : '#8c7861') + '" stroke="' + (after ? '#a9b8c2' : '#695844') + '" stroke-width="1"/>';
    /* 바닥 배수구 */
    out += '<ellipse cx="140" cy="108" rx="13" ry="5.5" fill="#b7c2c2"/>';
    out += '<ellipse cx="140" cy="107" rx="9" ry="3.6" fill="#6d7a7c"/>';

    if (!after) {
      out += dots([[109, 44, 3, .5], [116, 52, 2.2, .45], [110, 72, 2.6, .45], [117, 20, 1.8, .4]], '#8d5533');
      out += '<path d="M104 38 q7 3 14 0 M104 70 q7 3 14 0" stroke="#c3a888" stroke-width="4.4" opacity=".55" fill="none"/>';
      out += '<path d="M105 88 q7 4 14 0" stroke="#7f8f8b" stroke-width="5" opacity=".45" fill="none"/>';
      out += '<path d="M104 24 q-5 14 0 26" stroke="#a9b3a5" stroke-width="4" opacity=".3" fill="none"/>';
      out += '<ellipse cx="104" cy="98" rx="15" ry="6" fill="#a3b1ad" opacity=".45"/>';
      out += '<ellipse cx="134" cy="114" rx="20" ry="5" fill="#8fa8ad" opacity=".45"/>';
      out += '<path d="M119 92 q3 6 0 10 M124 98 q3 6 0 10" stroke="#7db6cc" stroke-width="2" opacity=".8" fill="none" stroke-linecap="round"/>';
    } else {
      /* 실링 칼라 · 깨끗한 마감 */
      out += '<path d="M102 8 q10 -5 20 0 l-2 6 q-8 -3 -16 0 z" fill="#f2f6f8" stroke="#c3cfd7" stroke-width="1"/>';
      out += '<circle cx="112" cy="31.5" r="1.3" fill="#96a5af"/>';
      out += '<circle cx="112" cy="63.5" r="1.3" fill="#96a5af"/>';
      out += '<ellipse cx="127" cy="104" rx="8" ry="2.6" fill="#b6c1c4" opacity=".35"/>';
      out += '<path d="M107 12 v70" stroke="#ffffff" stroke-width="1.2" opacity=".6" fill="none"/>';
    }
    return out;
  }

  /* ── 분배기 밸브 ─────────────────────────────────────────────────── */
  function valve(after, u) {
    var out = '<defs>' +
      g(u + 'w', st(0, '#f2ede4') + st(1, '#dbd3c4')) +
      g(u + 'b', after ? st(0, '#e8c988') + st(1, '#a97f36', 0) : st(0, '#a8926a') + st(1, '#6f5e3c', 0), 1, 0) +
      g(u + 'p', after ? st(0, '#ffffff') + st(1, '#d2dde5', 0) : st(0, '#b6b1a6') + st(1, '#89837a', 0), 1, 0) +
      '</defs>';
    out += '<rect width="160" height="120" fill="url(#' + u + 'w)"/>';
    out += '<ellipse cx="80" cy="106" rx="70" ry="16" fill="#8f8069" opacity=".16"/>';
    /* 분배기 함 */
    out += '<rect x="18" y="10" width="124" height="64" rx="6" fill="#e9e2d6" stroke="#bfb29c" stroke-width="2"/>';
    out += '<rect x="22" y="14" width="116" height="56" rx="4" fill="#f2ece1"/>';
    out += '<path d="M22 14h116v9H22z" fill="#ddd4c4" opacity=".75"/>';
    out += '<text x="27" y="20.6" font-size="4.8" opacity=".62" fill="' + (after ? '#8d7c5f' : '#a89a82') + '" font-family="system-ui,-apple-system,sans-serif" letter-spacing=".5">MANMUL MANIFOLD</text>';

    /* 황동 분배관 */
    out += '<rect x="28" y="46" width="104" height="10" rx="4" fill="url(#' + u + 'b)" stroke="' + (after ? '#8a682c' : '#5f5134') + '" stroke-width="1" opacity=".95"/>';
    out += '<rect x="28" y="47" width="104" height="2.4" rx="1" fill="#ffffff" opacity="' + (after ? '.65' : '.25') + '"/>';

    /* 출구 4개 */
    var xs = [40, 68, 96, 124];
    xs.forEach(function (x, i) {
      /* 아래 배관 */
      out += '<rect x="' + (x - 3) + '" y="56" width="6" height="38" rx="2.6" fill="url(#' + u + 'p)"/>';
      out += '<rect x="' + (x - 4.6) + '" y="92" width="9.2" height="5" rx="2" fill="' + (after ? '#d9c08a' : '#95815c') + '"/>';
      out += '<rect x="' + (x - 3) + '" y="56" width="1.8" height="38" rx="1" fill="#ffffff" opacity="' + (after ? '.7' : '.25') + '"/>';
      /* 밸브 몸통 */
      out += '<circle cx="' + x + '" cy="45" r="6.4" fill="url(#' + u + 'b)" stroke="' + (after ? '#8a682c' : '#5f5134') + '" stroke-width="1.1"/>';
      if (after) {
        var hc = i % 2 ? '#3d7dbd' : '#c1513c';
        out += '<rect x="' + (x - 9) + '" y="42.4" width="18" height="4.2" rx="2" fill="' + hc + '" stroke="' + (i % 2 ? '#2c5e92' : '#96382a') + '" stroke-width=".8"/>';
        out += '<circle cx="' + x + '" cy="45" r="1.9" fill="#faf6ec"/>';
      } else {
        if (i === 2) {
          out += '<circle cx="' + x + '" cy="45" r="2.4" fill="#54472f"/>';
        } else {
          out += '<rect x="' + (x - 7) + '" y="43.4" width="14" height="3.4" rx="1.7" fill="#8b7149" transform="rotate(' + (i * 11 - 14) + ' ' + x + ' 45)"/>';
        }
        out += dots([[x - 2, 48, 1.2, .6], [x + 3, 41, 1, .5]], '#7f9a6c');
      }
      /* 아래쪽 연결 너트 */
      out += '<rect x="' + (x - 4.2) + '" y="55" width="8.4" height="4" rx="1.6" fill="' + (after ? '#d9c08a' : '#95815c') + '"/>';
    });

    if (!after) {
      out += '<path d="M68 50 q2 8 -1 14" stroke="#8e6b45" stroke-width="2" opacity=".55" fill="none"/>';
      out += '<path d="M124 50 q3 10 0 17" stroke="#8e6b45" stroke-width="2" opacity=".5" fill="none"/>';
      out += dots([[67, 66, 2.2, .7], [123, 70, 1.8, .6], [40, 62, 1.4, .5]], '#7db6cc');
      out += '<ellipse cx="96" cy="112" rx="18" ry="4" fill="#a9b3ad" opacity=".3"/>';
      out += '<path d="M30 44 q14 -4 28 0" stroke="#b9ab90" stroke-width="2" opacity=".55" fill="none"/>';
    } else {
      /* 압력계 */
      out += '<circle cx="128" cy="28" r="9" fill="#fdfdfb" stroke="#b6c2ca" stroke-width="1.6"/>';
      out += '<path d="M120.6 31.5 a8 8 0 0 1 14.6 0" stroke="#d7e3ea" stroke-width="3" fill="none"/>';
      out += '<path d="M128 28 L133 23.6" stroke="#c1513c" stroke-width="1.6" fill="none" stroke-linecap="round"/>';
      out += '<circle cx="128" cy="28" r="1.3" fill="#5d6a72"/>';
      out += '<text x="124" y="36" font-size="4.2" fill="#8b98a1" font-family="system-ui,sans-serif">bar</text>';
      out += '<path d="M27 26 h18" stroke="#ffffff" stroke-width="1.8" opacity=".8" fill="none"/>';
    }
    return out;
  }

  /* ── 창가 바닥 미장 ──────────────────────────────────────────────── */
  function floor(after, u) {
    var out = '<defs>' +
      g(u + 'w', st(0, '#f3f5f3') + st(1, '#e1e6e3')) +
      g(u + 'sky', st(0, '#dceff4') + st(1, '#c0dee8')) +
      g(u + 'fl', st(0, '#ddd6c8') + st(1, '#c7bead')) +
      '</defs>';
    out += '<rect width="160" height="120" fill="url(#' + u + 'w)"/>';
    out += '<rect x="92" y="8" width="60" height="52" rx="3" fill="url(#' + u + 'sky)"/>';
    out += '<rect x="92" y="8" width="60" height="52" rx="3" fill="none" stroke="#dbe1e4" stroke-width="3.4"/>';
    out += '<path d="M122 8v52M92 34h60" stroke="#dbe1e4" stroke-width="2.6" fill="none"/>';
    out += '<path d="M96 19 q10 -6 20 -1" stroke="#ffffff" stroke-width="2" opacity=".6" fill="none"/>';
    out += '<rect x="88" y="60" width="68" height="5" rx="2" fill="#eceef0" stroke="#d0d6da" stroke-width="1"/>';
    out += '<path d="M0 80 H160" stroke="#cfd6d4" stroke-width="3" opacity=".65" fill="none"/>';
    out += '<path d="M0 92 L160 76 L160 120 L0 120 Z" fill="url(#' + u + 'fl)"/>';
    out += '<g stroke="#bdb4a2" stroke-width="1.1" opacity=".5" fill="none">' +
      '<path d="M0 104 L160 92M0 114 L160 104M38 96 L34 120M78 93 L76 120M118 89 L118 120"/></g>';

    if (after) {
      /* 미장 마감 — 작은 사각 패치 */
      out += '<path d="M46 112 L48 90 Q60 84 84 83 L100 83 L104 112 Z" fill="#d7dbda"/>';
      out += '<path d="M46 112 L48 90 Q60 84 84 83 L100 83" stroke="#b2b8b7" stroke-width="1.6" fill="none"/>';
      out += '<g stroke="#e4e8e7" stroke-width="2.2" opacity=".9" fill="none">' +
        '<path d="M52 108 q14 -12 30 -16 M56 112 q14 -11 30 -14"/></g>';
      out += '<path d="M50 90 q14 -5 28 -6" stroke="#ffffff" stroke-width="1.4" opacity=".55" fill="none"/>';
      /* 흙손 */
      out += '<g transform="rotate(-16 36 104)"><rect x="22" y="101" width="24" height="4.2" rx="1.5" fill="#c5ced3" stroke="#9da9b2" stroke-width=".8"/>' +
        '<rect x="44" y="102" width="9" height="2.4" rx="1.2" fill="#8d99a2"/></g>';
    } else {
      /* 들뜬 바닥 · 물얼룩 */
      out += '<path d="M40 112 L44 90 Q58 82 82 81 L100 81 L104 112 Z" fill="#a98f72"/>';
      out += '<path d="M44 90 Q58 82 82 81 L100 81" stroke="#8a7962" stroke-width="2.2" fill="none"/>';
      out += '<path d="M46 89 q12 -6 24 -6 q14 -1 24 1" stroke="#f2e9da" stroke-width="1.8" opacity=".8" fill="none"/>';
      out += '<g stroke="#7c6a53" stroke-width="1.4" opacity=".6" fill="none">' +
        '<path d="M58 92 q8 4 6 13 M78 87 q7 6 5 17 M94 87 q5 6 3 14"/></g>';
      out += '<ellipse cx="64" cy="104" rx="16" ry="6" fill="#859896" opacity=".45"/>';
      out += '<ellipse cx="54" cy="111" rx="11" ry="3.4" fill="#7b9090" opacity=".35"/>';
      out += '<path d="M96 83 q9 -6 16 -2" stroke="#e6d9c4" stroke-width="2.6" fill="none" opacity=".85"/>';
      out += '<g transform="rotate(-7 100 108)"><rect x="84" y="104" width="38" height="7.4" rx="1.6" fill="#e6c45a" opacity=".85"/>' +
        '<path d="M87 107h32M87 110h32" stroke="#c5a53a" stroke-width=".8" opacity=".7" fill="none"/></g>';
    }
    return out;
  }

  var KINDS = { vent: vent, waterproof: waterproof, pipe: pipe, valve: valve, floor: floor };

  function svg(kind, after) {
    var fn = KINDS[kind] || vent;
    var u = 'a' + (++seq) + '-';
    return '<svg class="art-svg" viewBox="0 0 160 120" preserveAspectRatio="xMidYMid slice" ' +
      'role="img" aria-label="' + (LABEL[kind] || '현장') + (after ? ' 시공 후' : ' 시공 전') + ' 일러스트" ' +
      'fill="none" stroke="none">' + fn(!!after, u) + '</svg>';
  }

  window.SITE_ART = { svg: svg, label: LABEL };
})();
