// F4b local evidence: the approved 72479f3 "Road detail (swipe)" story next to the delivered
// carousel on a live local API, at rest and mid-drag (60% of the way to the next card).
// Dev server on 3123 (VITE_API_URL → local API) and the exact 72479f3 Storybook on 6016.
// Usage: node scripts/carousel-proof.mjs <out-dir>
import { chromium } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const out = resolve(process.argv[2] || 'test-results/carousel-proof');
await mkdir(out, { recursive: true });
const sizes = [[390, 844], [360, 740], [430, 932]], errors = [];
const browser = await chromium.launch();
async function midDrag(page, selector, name) {
  const b = await page.locator(selector).boundingBox(), x = b.x + b.width / 2, y = b.y + b.height / 2, width = (await page.viewportSize()).width;
  await page.mouse.move(x, y); await page.mouse.down();
  for (let i = 1; i <= 15; i++) await page.mouse.move(x - width * .45 * i / 15, y);
  await page.waitForTimeout(150); await page.screenshot({ path: `${out}/${name}` });
  await page.mouse.move(x, y, { steps: 5 }); await page.mouse.up(); // cancel back to rest
}
try {
  for (const [w, h] of sizes) {
    const page = await browser.newPage({ viewport: { width: w, height: h } });
    await page.goto('http://127.0.0.1:6016/iframe.html?id=restyle--road-detail-swipe&viewMode=story');
    await page.locator('.serpe12[data-arrival=ready] .maplibregl-canvas').waitFor({ timeout: 30000 }); await page.waitForTimeout(3000);
    await page.screenshot({ path: `${out}/prototype-rest-${w}x${h}.png` });
    await midDrag(page, '.rs-card-current h1', `prototype-drag-${w}x${h}.png`);
    await page.close();
  }
  for (const [w, h] of sizes) {
    const page = await browser.newPage({ viewport: { width: w, height: h } });
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (_ok, fail) => fail({ code: 1 }); });
    await page.goto('http://127.0.0.1:3123/');
    await page.locator('.browse-road-row .browse-row-button').first().click();
    await page.waitForFunction(() => { const d = document.querySelector('.browse-shell')?.dataset; return d?.arrived && d.arrived === d.selected; }, null, { timeout: 30000 });
    await page.waitForFunction(() => document.querySelector('.browse-card-neighbor[data-road-id]'), null, { timeout: 15000 });
    await page.locator('.maplibregl-canvas').waitFor(); await page.waitForTimeout(2500);
    await page.screenshot({ path: `${out}/delivered-rest-${w}x${h}.png` });
    await midDrag(page, '.browse-card-current h1', `delivered-drag-${w}x${h}.png`);
    await page.close();
  }
  const pair = (k, w, h) => `<section><figure><figcaption>Approved prototype</figcaption><img src="prototype-${k}-${w}x${h}.png"></figure><figure><figcaption>F4b · live local full-US API</figcaption><img src="delivered-${k}-${w}x${h}.png"></figure></section>`;
  await writeFile(`${out}/comparison.html`, `<!doctype html><meta charset="utf-8"><title>F4b carousel comparison</title><style>body{font:16px system-ui;margin:24px;background:#eee}section{display:flex;gap:24px;margin-bottom:40px}img{max-width:44vw}figure{margin:0}</style><h1>Approved 72479f3 → F4b swipe carousel</h1><p>At rest and mid-drag (45% of the screen width). The prototype pages through its 10 fixture roads; the delivered app pages through the list the road was opened from (live data). Not delivered: the accent picker ("Colour", comparison only), device status chrome.</p>${sizes.map(([w, h]) => `<h2>${w} × ${h} · at rest</h2>${pair('rest', w, h)}<h2>${w} × ${h} · mid-drag</h2>${pair('drag', w, h)}`).join('')}`);
  console.log(JSON.stringify({ errors })); if (errors.length) process.exitCode = 1;
} finally { await browser.close(); }
