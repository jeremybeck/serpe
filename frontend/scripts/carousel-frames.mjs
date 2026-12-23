// F4b swipe timing on a production build (stand-in for physical phones): Pixel 7 emulation,
// CPU throttling 4×/6×, trusted CDP touch drags on the card (slow drag, flick, cancel).
// Records long frames and finger-to-card error per frame. vite preview on 3124; /api → 5083.
// Usage: node scripts/carousel-frames.mjs <out-dir>
import { chromium, devices } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const out = resolve(process.argv[2] || 'test-results/carousel-frames');
await mkdir(out, { recursive: true });
const browser = await chromium.launch(), results = { timestamp: new Date().toISOString(), device: 'Pixel 7 (Chromium emulation)', runs: [], errors: [] };
try {
  for (const throttle of [4, 6]) {
    const context = await browser.newContext({ ...devices['Pixel 7'] }), page = await context.newPage();
    page.on('pageerror', error => results.errors.push(error.message));
    await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (_ok, fail) => fail({ code: 1 }); });
    await page.route('**/api/**', async route => { const u = new URL(route.request().url()); await route.fulfill({ response: await route.fetch({ url: `http://127.0.0.1:5083${u.pathname}${u.search}` }) }); });
    await page.goto('http://127.0.0.1:3124/');
    await page.locator('.browse-road-row .browse-row-button').first().click();
    await page.waitForFunction(() => { const d = document.querySelector('.browse-shell')?.dataset; return d?.arrived && d.arrived === d.selected; }, null, { timeout: 30000 });
    await page.waitForFunction(() => document.querySelector('.browse-card-neighbor[data-road-id]'), null, { timeout: 15000 });
    await page.waitForTimeout(1500);
    const cdp = await context.newCDPSession(page);
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: throttle });
    await page.evaluate(() => {
      window.frames_ = []; window.lag = []; window.framesOn = true; let previous;
      const tick = now => {
        if (previous !== undefined) {
          const root = document.querySelector('.browse-shell'), t = document.querySelector('.browse-track');
          const phase = document.querySelector('.browse-carousel')?.dataset.dragging === 'true' ? 'dragging' : t?.dataset.settling === 'true' ? 'settling'
            : root?.dataset.arrival !== 'ready' ? `arrival:${root.dataset.arrival}` : root?.dataset.arrived !== root?.dataset.selected ? 'loading' : 'idle';
          window.frames_.push(now - previous); window.phases = window.phases || []; window.phases.push(phase);
        }
        previous = now;
        const track = document.querySelector('.browse-track');
        if (window.finger !== undefined && track) window.lag.push(Math.abs(Number(track.dataset.offset) - window.finger));
        if (window.framesOn) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
    const h = await page.locator('.browse-card-current h1').boundingBox(), y = h.y + h.height / 2, x0 = h.x + h.width / 2;
    async function drag(dx, steps, pause) {
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: x0, y }] });
      for (let i = 1; i <= steps; i++) {
        await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: x0 + dx * i / steps, y }] });
        await page.evaluate(v => { window.finger = v; }, Math.abs(dx * i / steps) > 8 ? dx * i / steps : undefined);
        await page.waitForTimeout(pause);
      }
      await page.evaluate(() => { window.finger = undefined; });
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
      await page.waitForFunction(() => { const d = document.querySelector('.browse-shell').dataset; return document.querySelector('.browse-track').dataset.settling === 'false' && d.arrived === d.selected; }, null, { timeout: 20000 });
      await page.waitForTimeout(Number(process.env.REST_MS || 300)); // REST_MS: idle time before the next gesture
    }
    await drag(-180, 30, 16);   // slow drag, commits
    await drag(-70, 4, 8);      // flick, commits
    await drag(-50, 12, 16);    // short drag, springs back
    await drag(160, 30, 16);    // back to the previous road
    const data = await page.evaluate(() => { window.framesOn = false; return { frames: window.frames_, lag: window.lag, phases: window.phases }; });
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: 1 });
    const f = [...data.frames].sort((a, b) => a - b), l = [...data.lag].sort((a, b) => a - b);
    const run = { throttle, frames: f.length, medianMs: f[f.length >> 1], p95Ms: f[Math.floor(f.length * .95)], maxMs: f.at(-1), over50: f.filter(x => x > 50).length,
      dragFrames: l.length, fingerErrorP95Px: l[Math.floor(l.length * .95)] ?? null, fingerErrorMaxPx: l.at(-1) ?? null,
      counter: await page.locator('.browse-counter').textContent(),
      over50ByPhase: data.frames.reduce((m, ms, i) => { if (ms > 50) m[data.phases[i]] = (m[data.phases[i]] || 0) + 1; return m; }, {}),
      over50WhileDragging: data.frames.filter((ms, i) => ms > 50 && data.phases[i] === 'dragging').length };
    results.runs.push(run); console.log(JSON.stringify(run));
    await context.close();
  }
  await writeFile(`${out}/carousel-frames.json`, JSON.stringify(results, null, 2));
  if (results.errors.length) process.exitCode = 1;
} finally { await browser.close(); }
