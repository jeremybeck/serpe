// F3 local evidence: approved 72479f3 "Road detail" story next to the delivered
// detail sheet on live local API data. Start this checkout's dev server on 3118
// (VITE_API_URL pointing at the local API) and the exact 72479f3 Storybook on 6016.
// Usage: node scripts/detail-proof.mjs <out-dir> [road-id]
import { chromium } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const out = resolve(process.argv[2] || 'test-results/detail-proof');
const road = process.argv[3] || '91917c43ec47e82ef3f2155bf7d7368717b1c376af40c852d3c08edd65034f99'; // Lookout Mountain Road
await mkdir(out, { recursive: true });
const sizes = [[390, 844], [360, 740], [430, 932]];
const results = { timestamp: new Date().toISOString(), reference: '72479f3 restyle--road-detail-swipe', road, viewports: [], errors: [] };
const browser = await chromium.launch();
try {
  for (const [width, height] of sizes) {
    const page = await browser.newPage({ viewport: { width, height } });
    await page.goto('http://127.0.0.1:6016/iframe.html?id=restyle--road-detail-swipe&viewMode=story');
    await page.locator('.serpe12[data-arrival=ready] .maplibregl-canvas').waitFor({ timeout: 30000 });
    await page.waitForTimeout(3000);
    await page.screenshot({ path: `${out}/prototype-${width}x${height}.png` });
    await page.close();
  }
  for (const [width, height] of sizes) {
    const page = await browser.newPage({ viewport: { width, height } });
    page.on('pageerror', error => results.errors.push(error.message));
    await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (_ok, fail) => fail({ code: 1 }); });
    await page.goto(`http://127.0.0.1:3118/road/${road}`);
    await page.waitForFunction(() => { const d = document.querySelector('.browse-shell')?.dataset; return d?.arrival === 'ready' && d.reveal === '1'; }, null, { timeout: 30000 });
    await page.locator('.maplibregl-canvas').waitFor();
    await page.waitForTimeout(3000);
    await page.screenshot({ path: `${out}/delivered-${width}x${height}.png` });
    results.viewports.push({ width, height, zoom: await page.evaluate(() => window.__serpeMap.getZoom()),
      detent: await page.locator('.browse-shell').getAttribute('data-detent'),
      basemapError: await page.getByText('Basemap unavailable. Roads are still shown.').count() });
    await page.close();
  }
  await writeFile(`${out}/metrics.json`, JSON.stringify(results, null, 2));
  await writeFile(`${out}/comparison.html`, `<!doctype html><meta charset="utf-8"><title>F3 detail comparison</title><style>body{font:16px system-ui;margin:24px;background:#eee}section{display:flex;gap:24px;margin-bottom:40px}img{max-width:44vw}figure{margin:0}</style><h1>Approved 72479f3 → F3 road detail</h1><p>Compare the Detail detent, title, subtitle, score row, ribbon with best-stretch bracket, sticky Open in Maps · Save · Share footer, whole-road fit, dimmed roads and Start/End pills. Not in F3: the scrub readout and chevron (F4a), the card carousel and pager (F4b), the accent picker (comparison only), device status chrome.</p>${sizes.map(([w, h]) => `<h2>${w} × ${h}</h2><section><figure><figcaption>Approved prototype (fixture road)</figcaption><img src="prototype-${w}x${h}.png"></figure><figure><figcaption>F3 · live local full-US API</figcaption><img src="delivered-${w}x${h}.png"></figure></section>`).join('')}`);
  console.log(JSON.stringify(results, null, 2));
  if (results.errors.length || results.viewports.some(v => v.basemapError)) process.exitCode = 1;
} finally { await browser.close(); }
