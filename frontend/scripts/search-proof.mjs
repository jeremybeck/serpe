// F5 local evidence: the approved 72479f3 Explorer, Twistiness picker and empty-state stories
// next to the delivered search capsule, chips, More sheet, grouped search and "No roads match"
// on a live local API. Dev server on 3125 (VITE_API_URL → local API) and the 72479f3 Storybook on 6016.
// Usage: node scripts/search-proof.mjs <out-dir>
import { chromium } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const out = resolve(process.argv[2] || 'test-results/search-proof');
await mkdir(out, { recursive: true });
const sizes = [[390, 844], [360, 740], [430, 932]], errors = [];
const browser = await chromium.launch();
const story = id => `http://127.0.0.1:6016/iframe.html?id=restyle--${id}&viewMode=story`;
try {
  for (const [w, h] of sizes) {
    const page = await browser.newPage({ viewport: { width: w, height: h } });
    await page.goto(story('explorer-half')); await page.locator('.serpe12 .maplibregl-canvas').waitFor({ timeout: 30000 }); await page.waitForTimeout(2500);
    await page.screenshot({ path: `${out}/prototype-chips-${w}x${h}.png` });
    await page.getByRole('button', { name: 'Choose twistiness' }).click(); await page.waitForTimeout(600);
    await page.screenshot({ path: `${out}/prototype-picker-${w}x${h}.png` });
    await page.goto(story('empty-state')); await page.locator('.serpe12 .maplibregl-canvas').waitFor({ timeout: 30000 }); await page.waitForTimeout(2500);
    await page.screenshot({ path: `${out}/prototype-empty-${w}x${h}.png` });
    await page.close();
  }
  for (const [w, h] of sizes) {
    const page = await browser.newPage({ viewport: { width: w, height: h } });
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (_ok, fail) => fail({ code: 1 }); });
    await page.goto('http://127.0.0.1:3125/'); await page.locator('.browse-shell[aria-busy=false]').waitFor({ timeout: 30000 });
    await page.locator('.maplibregl-canvas').waitFor(); await page.waitForTimeout(2500);
    await page.screenshot({ path: `${out}/delivered-chips-${w}x${h}.png` });
    await page.getByRole('button', { name: 'Choose twistiness' }).click(); await page.waitForTimeout(900);
    await page.screenshot({ path: `${out}/delivered-picker-${w}x${h}.png` });
    await page.getByRole('button', { name: 'Cancel' }).click(); await page.waitForTimeout(400);
    await page.getByRole('button', { name: /More filters/ }).click(); await page.waitForTimeout(900);
    await page.screenshot({ path: `${out}/delivered-more-${w}x${h}.png` });
    await page.getByRole('button', { name: 'Cancel' }).click(); await page.waitForTimeout(400);
    await page.getByRole('searchbox', { name: 'Search places or roads' }).fill('Trail Ridge Road');
    await page.locator('.browse-search-group').first().waitFor({ timeout: 15000 }); await page.waitForTimeout(400);
    await page.screenshot({ path: `${out}/delivered-search-${w}x${h}.png` });
    await page.getByRole('button', { name: 'Clear search' }).click();
    // A view with nothing at 20 mi+ and Technical: the empty state with its one-tap fix.
    await page.evaluate(() => window.__serpeMap.setView([39.74, -104.99], 13, { animate: false }));
    await page.getByRole('button', { name: 'Choose twistiness' }).click(); await page.getByRole('radio', { name: 'Technical', exact: true }).check();
    await page.getByRole('button', { name: /^Show / }).click();
    await page.getByRole('heading', { name: /No roads/ }).waitFor({ timeout: 15000 }); await page.waitForTimeout(800);
    await page.screenshot({ path: `${out}/delivered-empty-${w}x${h}.png` });
    await page.close();
  }
  const pair = (k, w, h) => `<section><figure><figcaption>Approved prototype</figcaption><img src="prototype-${k}-${w}x${h}.png"></figure><figure><figcaption>F5 · live local full-US API</figcaption><img src="delivered-${k}-${w}x${h}.png"></figure></section>`;
  const extra = (w, h) => `<section><figure><figcaption>F5 More sheet</figcaption><img src="delivered-more-${w}x${h}.png"></figure><figure><figcaption>F5 grouped search (split road)</figcaption><img src="delivered-search-${w}x${h}.png"></figure></section>`;
  await writeFile(`${out}/comparison.html`, `<!doctype html><meta charset="utf-8"><title>F5 search and filters comparison</title><style>body{font:16px system-ui;margin:24px;background:#eee}section{display:flex;gap:24px;margin-bottom:40px}img{max-width:44vw}figure{margin:0}</style><h1>Approved 72479f3 → F5 search and filters</h1><p>The prototype searched only its 10 fixture roads and had no More sheet (README defines it). Length offers 2/5/10/20 mi per README (the prototype also had "Any length"; see PROOF). The prototype's "Colour" accent control and device status chrome are not delivered.</p>${sizes.map(([w, h]) => `<h2>${w} × ${h}</h2>${pair('chips', w, h)}${pair('picker', w, h)}${pair('empty', w, h)}${extra(w, h)}`).join('')}`);
  console.log(JSON.stringify({ errors })); if (errors.length) process.exitCode = 1;
} finally { await browser.close(); }
