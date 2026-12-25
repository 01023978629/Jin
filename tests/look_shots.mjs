// 화면을 크롬으로 찍고, 글자가 잘리거나 옆으로 넘치는 곳을 적습니다. 깃허브 검사(look.yml)에서만 돌립니다.
// 쓰는 법: node tests/look_shots.mjs <주소> <사진 폴더>
import { chromium } from 'playwright-core';
import { mkdirSync, writeFileSync } from 'node:fs';

const [base, folder] = process.argv.slice(2);
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome' });
const report = [];
const pages = ['manmul', 'loop', 'team', 'outputs', 'rooms', 'settings'].map(tab => [tab, `${base}/#${tab}`]);
for (const tab of ['ok', 'site', 'call', 'ai', 'more']) pages.push([`sample-${tab}`, `${base}/parts/look/sample.html`, `[data-tab=${tab}]`]);
for (const grad of ['teal', 'violet']) pages.push([`sample-${grad}`, `${base}/parts/look/sample.html`, `[data-grad=${grad}]`]);
for (const [size, width, height] of [['pc', 1280, 900], ['phone', 390, 844]]) {
  for (const theme of ['light', 'dark']) {
    const context = await browser.newContext({ viewport: { width, height }, colorScheme: theme, reducedMotion: 'reduce' });
    await context.addInitScript(t => localStorage.setItem('manmul-jin.theme', t), theme);
    for (const [name, url, press] of pages) {
      const page = await context.newPage();
      const errors = [];
      page.on('pageerror', error => errors.push(String(error)));
      await page.goto(url);
      if (press) await page.click(press);
      await page.waitForTimeout(press ? 400 : 1500);
      const seen = await page.evaluate(() => {
        const shown = [...document.querySelectorAll('body *')].filter(e => e.checkVisibility?.({ checkOpacity: true, checkVisibilityCSS: true }));
        const text = e => [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim());
        const label = e => `${e.className || e.tagName} "${e.textContent.trim().slice(0, 24)}"`;
        const rgb = c => (c.match(/[\d.]+/g) || []).map(Number);
        const light = ([r, g, b]) => [r, g, b].map(v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((n, v, i) => n + v * [.2126, .7152, .0722][i], 0);
        const ground = e => { for (; e; e = e.parentElement) { const s = getComputedStyle(e); if (s.backgroundImage !== 'none') return s.backgroundImage.match(/rgba?\([^)]+\)/g).map(rgb).filter(c => c.length === 3); const c = rgb(s.backgroundColor); if (c.length === 3 || c[3] > .95) return [c]; if (c[3] > 0) return []; } return [[255, 255, 255]]; };
        return {
          wider: document.documentElement.scrollWidth - innerWidth,
          small: [...new Set(shown.filter(e => text(e) && parseFloat(getComputedStyle(e).fontSize) < 13).map(label))].slice(0, 15),
          cut: [...new Set(shown.filter(e => text(e) && e.scrollWidth > e.clientWidth + 2 && e.clientWidth > 1 && getComputedStyle(e).overflowX !== 'visible').map(label))].slice(0, 15),
          pale: [...new Set(shown.filter(e => {
            if (!text(e)) return false;
            // 그라데이션이면 그 안의 모든 색과 견줍니다
            return ground(e).some(g => {
              const [a, b] = [light(rgb(getComputedStyle(e).color)), light(g)].sort((x, y) => y - x);
              return (a + .05) / (b + .05) < 4.5;
            });
          }).map(label))].slice(0, 15)
        };
      });
      await page.screenshot({ path: `${folder}/${name}-${size}-${theme}.jpg`, type: 'jpeg', quality: 55 });
      report.push({ name, size, theme, errors, ...seen });
      await page.close();
    }
    await context.close();
  }
}
await browser.close();
writeFileSync(`${folder}/report.json`, JSON.stringify(report, null, 1));
const bad = report.filter(r => r.wider > 0 || r.errors.length);
for (const r of report) {
  console.log(`${r.name} ${r.size} ${r.theme}: 넘침 ${r.wider}`, r.errors.join(' | '));
  for (const [what, list] of [['작은 글자', r.small], ['잘림', r.cut], ['흐림', r.pale]]) if (list.length) console.log(`  ${what}: ${list.join(' / ')}`);
}
if (bad.length) { console.error('옆으로 넘치거나 오류가 난 화면', bad.map(r => `${r.name}-${r.size}-${r.theme}`)); process.exit(1); }
