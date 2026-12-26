// F4a local evidence: the approved 72479f3 "Road detail – scrubbing" story (Lookout at
// 6,000 m) and its best-stretch view, next to the delivered hero on a live local API.
// Dev server on 3121 (VITE_API_URL → local API) and the exact 72479f3 Storybook on 6016.
// Usage: node scripts/hero-proof.mjs <out-dir>
import { chromium } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const out = resolve(process.argv[2] || 'test-results/hero-proof');
const LOOKOUT = '91917c43ec47e82ef3f2155bf7d7368717b1c376af40c852d3c08edd65034f99';
await mkdir(out, { recursive: true });
const sizes = [[390, 844], [360, 740], [430, 932]], errors = [];
const browser = await chromium.launch();
try {
  for (const [width, height] of sizes) {
    const page = await browser.newPage({ viewport: { width, height } });
    await page.goto('http://127.0.0.1:6016/iframe.html?id=restyle--road-detail-scrubbing&viewMode=story');
    await page.locator('.serpe12[data-arrival=ready] .maplibregl-canvas').waitFor({ timeout: 30000 });
    await page.waitForTimeout(3000);
    await page.screenshot({ path: `${out}/prototype-scrub-${width}x${height}.png` });
    await page.locator('.rs-best').click(); await page.waitForTimeout(1500);
    await page.screenshot({ path: `${out}/prototype-best-${width}x${height}.png` });
    await page.close();
  }
  for (const [width, height] of sizes) {
    const page = await browser.newPage({ viewport: { width, height } });
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (_ok, fail) => fail({ code: 1 }); });
    await page.goto(`http://127.0.0.1:3121/road/${LOOKOUT}`);
    await page.waitForFunction(id => document.querySelector('.browse-shell')?.dataset.arrived === id, LOOKOUT, { timeout: 30000 });
    await page.locator('.maplibregl-canvas').waitFor(); await page.waitForTimeout(2500);
    const slider = page.getByRole('slider'); await slider.focus(); await page.keyboard.press('Home');
    for (let i = 0; i < 60; i++) await page.keyboard.press('ArrowRight'); // 6,000 m, as the story
    await page.waitForTimeout(800); await slider.blur();
    await page.screenshot({ path: `${out}/delivered-scrub-${width}x${height}.png` });
    await page.getByRole('button', { name: /Best 2 mi/ }).click(); await page.waitForTimeout(1500);
    await page.screenshot({ path: `${out}/delivered-best-${width}x${height}.png` });
    await page.close();
  }
  const pair = (kind, w, h) => `<section><figure><figcaption>Approved prototype (fixture Lookout)</figcaption><img src="prototype-${kind}-${w}x${h}.png"></figure><figure><figcaption>F4a · live local full-US API</figcaption><img src="delivered-${kind}-${w}x${h}.png"></figure></section>`;
  await writeFile(`${out}/comparison.html`, `<!doctype html><meta charset="utf-8"><title>F4a hero comparison</title><style>body{font:16px system-ui;margin:24px;background:#eee}section{display:flex;gap:24px;margin-bottom:40px}img{max-width:44vw}figure{margin:0}</style><h1>Approved 72479f3 → F4a hero scrub</h1><p>Lookout Mountain Road at 6,000 m, then the best-stretch view. The prototype's fixture geometry and score differ from live data (7.4 vs 6.2 mi). Not in F4a: the carousel and pager (F4b), the accent picker, device status chrome.</p>${sizes.map(([w, h]) => `<h2>${w} × ${h} · scrubbing</h2>${pair('scrub', w, h)}<h2>${w} × ${h} · best stretch</h2>${pair('best', w, h)}`).join('')}`);
  console.log(JSON.stringify({ errors }));
  if (errors.length) process.exitCode = 1;
} finally { await browser.close(); }
