// F4a frame timing while scrubbing (stand-in for "mid-range Android"; agents can't hold a phone).
// Production build served by `vite preview` on 3122; /api is forwarded to a local API on 5081.
// Pixel 7 emulation (touch, DPR 2.625), Chromium CDP CPU throttling, trusted touch scrubbing.
// Usage: node scripts/hero-frames.mjs <out-dir>
import { chromium, devices } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const out = resolve(process.argv[2] || 'test-results/hero-frames');
await mkdir(out, { recursive: true });
const ROADS = { lookout: '91917c43ec47e82ef3f2155bf7d7368717b1c376af40c852d3c08edd65034f99',
  'million-dollar': '7986e2176da4' };
const browser = await chromium.launch();
const results = { timestamp: new Date().toISOString(), device: 'Pixel 7 (Chromium emulation)', build: 'vite build + preview', runs: [], errors: [] };
try {
  for (const [name, prefix] of Object.entries(ROADS)) {
    for (const throttle of [4, 6]) {
      const context = await browser.newContext({ ...devices['Pixel 7'] }), page = await context.newPage();
      page.on('pageerror', error => results.errors.push(error.message));
      await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (_ok, fail) => fail({ code: 1 }); });
      await page.route('**/api/**', async route => {
        const url = new URL(route.request().url());
        await route.fulfill({ response: await route.fetch({ url: `http://127.0.0.1:5081${url.pathname}${url.search}` }) });
      });
      let id = prefix;
      if (id.length < 64) { // resolve a short id through search, as a user would
        const search = await (await fetch('http://127.0.0.1:5081/api/search?q=Million%20Dollar%20Highway')).json();
        id = search.roads.find(r => r.id.startsWith(prefix)).id;
      }
      await page.goto(`http://127.0.0.1:3122/road/${id}`);
      await page.waitForFunction(id => document.querySelector('.browse-shell')?.dataset.arrived === id, id, { timeout: 30000 });
      await page.waitForTimeout(2500);
      const cdp = await context.newCDPSession(page);
      await cdp.send('Emulation.setCPUThrottlingRate', { rate: throttle });
      await page.evaluate(() => {
        window.frames_ = []; window.framesOn = true; let previous;
        const tick = now => { if (previous !== undefined) window.frames_.push(now - previous); previous = now; if (window.framesOn) requestAnimationFrame(tick); };
        requestAnimationFrame(tick);
      });
      const b = await page.getByRole('slider').boundingBox(), y = b.y + 28;
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: b.x + 2, y }] });
      for (let i = 0; i <= 180; i++) { // ~3 s of continuous scrubbing, back and forth
        const f = i <= 90 ? i / 90 : 2 - i / 90;
        await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: b.x + 2 + (b.width - 4) * f, y }] });
        await page.waitForTimeout(16);
      }
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
      await page.waitForTimeout(400);
      const frames = await page.evaluate(() => { window.framesOn = false; return window.frames_; });
      await cdp.send('Emulation.setCPUThrottlingRate', { rate: 1 });
      const sorted = [...frames].sort((a, b) => a - b);
      const run = { road: name, throttle, frames: sorted.length, medianMs: sorted[Math.floor(sorted.length / 2)], p95Ms: sorted[Math.floor(sorted.length * .95)],
        maxMs: sorted.at(-1), over50: sorted.filter(x => x > 50).length, over33: sorted.filter(x => x > 33.4).length,
        scrubbed: Number(await page.locator('.browse-shell').getAttribute('data-distance')) >= 0, detent: await page.locator('.browse-shell').getAttribute('data-detent') };
      results.runs.push(run); console.log(JSON.stringify(run));
      if (throttle === 6 && name === 'lookout') await page.screenshot({ path: `${out}/pixel7-lookout.png` });
      await context.close();
    }
  }
  await writeFile(`${out}/frames.json`, JSON.stringify(results, null, 2));
  if (results.errors.length) process.exitCode = 1;
} finally { await browser.close(); }
