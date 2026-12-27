// S18 evidence: before (v1-polish) and after (Scrub focus) screenshots of three road shapes at 390x844 and
// 375x667, in the browser and as installed (safe areas emulated), with the fit box's and the road's share of
// the viewport height. Fixture payloads are routed, so both builds see the same data.
// Usage: node scripts/scrub-focus-proof.mjs <out-dir> <after-origin> [before-origin]
//   e.g. node scripts/scrub-focus-proof.mjs test-results/s18 http://127.0.0.1:3130 http://127.0.0.1:3131
import { chromium } from '@playwright/test';
import { mkdir, writeFile, readFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const [outArg, after, before] = process.argv.slice(2);
const out = resolve(outArg || 'test-results/s18');
await mkdir(out, { recursive: true });
const fixture = async name => JSON.parse(await readFile(`e2e/fixtures/f3/${name}.json`, 'utf8'));
const list = await fixture('golden-z10');
const ROADS = { lookout: await fixture('lookout'), 'million-dollar': await fixture('million-dollar'), 'trail-ridge': await fixture('trail-ridge-1') };
const SHAPES = { lookout: 'compact twisty', 'million-dollar': 'long N–S', 'trail-ridge': 'long E–W' };
const SIZES = [
  { name: '390x844', w: 390, h: 844 },
  { name: '390x844-installed', w: 390, h: 844, insets: { top: 47, bottom: 34 } }, // iPhone 12–15 Home Screen app
  { name: '375x667', w: 375, h: 667 },
  { name: '375x667-installed', w: 375, h: 667, insets: { top: 20, bottom: 0 } },  // iPhone SE Home Screen app
];
const coverage = { available: true, type: 'FeatureCollection', features: [{ type: 'Feature', properties: { name: 'US' },
  geometry: { type: 'Polygon', coordinates: [[[-125, 24], [-66, 24], [-66, 50], [-125, 50], [-125, 24]]] } }] };

/** In the page: the fit box (the map the camera fits the road into) and the road's projected box. */
function measure(coords) {
  const root = document.querySelector('.browse-shell'), map = window.__serpeMap, H = innerHeight, W = innerWidth;
  const sheetTop = document.querySelector('.browse-sheet').getBoundingClientRect().top;
  const row = document.querySelector('.serpe-top-row');
  // After (S18): 24 px under the top row, 24 px over the sheet, 16 px sides.
  // Before (v1-polish): under the capsule and the 44 px band + 16, over the sheet + 24 + 80 tool clearance, 24 px sides.
  const box = row ? { top: row.getBoundingClientRect().bottom + 24, bottom: sheetTop - 24, left: 16, right: W - 16 }
    : { top: document.querySelector('.browse-capsule').getBoundingClientRect().bottom + 44 + 16, bottom: sheetTop - 24 - 80, left: 24, right: W - 24 };
  const pts = coords.map(([lon, lat]) => map.latLngToContainerPoint([lat, lon]));
  const ys = pts.map(p => p.y), xs = pts.map(p => p.x);
  const road = { top: Math.min(...ys), bottom: Math.max(...ys), left: Math.min(...xs), right: Math.max(...xs) };
  const fitH = box.bottom - box.top, roadH = road.bottom - road.top, roadW = road.right - road.left;
  return { detent: root.dataset.detent, fit_px: Math.round(fitH), fit_share: +(fitH / H).toFixed(3), road_px: [Math.round(roadW), Math.round(roadH)],
    road_share: +(roadH / H).toFixed(3), bound: roadW / (box.right - box.left) > roadH / fitH ? 'width' : 'height',
    inside: road.top >= box.top - 1 && road.bottom <= box.bottom + 1 && road.left >= box.left - 1 && road.right <= box.right + 1 };
}

const browser = await chromium.launch(), results = [], errors = [];
try {
  for (const [build, origin] of [['after', after], ['before', before]].filter(([, o]) => o)) {
    for (const size of SIZES) for (const [key, road] of Object.entries(ROADS)) {
      const page = await browser.newPage({ viewport: { width: size.w, height: size.h } });
      page.on('pageerror', e => errors.push(`${build} ${size.name} ${key}: ${e.message}`));
      if (size.insets) await (await page.context().newCDPSession(page)).send('Emulation.setSafeAreaInsetsOverride', { insets: { left: 0, right: 0, ...size.insets } });
      await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (_ok, fail) => fail({ code: 1 }); });
      await page.route('**/api/coverage', r => r.fulfill({ json: coverage }));
      await page.route('**/api/roads?*', r => r.fulfill({ json: list }));
      await page.route('**/api/roads/*', r => r.fulfill({ json: road }));
      await page.goto(`${origin}/road/${road.id}`);
      await page.waitForFunction(id => document.querySelector('.browse-shell')?.dataset.arrived === id, road.id, { timeout: 30000 });
      await page.waitForTimeout(1500);
      const slider = page.getByRole('slider'); await slider.focus(); await page.keyboard.press('Home');
      const steps = Math.round(road.scored_length_m * .38 / 100);
      for (let i = 0; i < steps; i++) await page.keyboard.press('ArrowRight');
      await page.waitForTimeout(600); await slider.blur();
      const coords = road.geometry.type === 'LineString' ? road.geometry.coordinates : road.geometry.coordinates.flat();
      const m = await page.evaluate(measure, coords);
      const file = `${build}-${size.name}-${key}.png`;
      await page.screenshot({ path: `${out}/${file}` });
      results.push({ build, size: size.name, road: key, shape: SHAPES[key], file, ...m });
      await page.close();
    }
  }
  await writeFile(`${out}/results.json`, JSON.stringify(results, null, 1));
  const row = (size, key) => ['before', 'after'].map(b => results.find(r => r.build === b && r.size === size && r.road === key)).filter(Boolean);
  await writeFile(`${out}/comparison.html`, `<!doctype html><meta charset="utf-8"><title>S18 scrub focus: before and after</title>
<style>body{font:15px system-ui;margin:24px;background:#eee}section{display:flex;gap:16px;margin-bottom:28px;flex-wrap:wrap}figure{margin:0}img{width:300px;border:1px solid #0002}figcaption{max-width:300px}</style>
<h1>S18 scrub focus: road open, scrubbed to 38%</h1><p>Fit box = the map the camera fits the road into, as a share of the viewport height. Road = the fitted road's own height share.</p>
${SIZES.map(s => Object.keys(ROADS).map(k => `<h2>${s.name} · ${k} (${SHAPES[k]})</h2><section>${row(s.name, k).map(r => `<figure><img src="${r.file}"><figcaption><b>${r.build === 'after' ? 'Scrub focus' : 'Today (v1-polish)'}</b> · ${r.detent} · fit box ${Math.round(r.fit_share * 100)}% · road ${Math.round(r.road_share * 100)}% (${r.bound}-bound)</figcaption></figure>`).join('')}</section>`).join('')).join('')}`);
  console.table(results.map(({ build, size, road, detent, fit_share, road_share, bound, inside }) => ({ build, size, road, detent, fit_share, road_share, bound, inside })));
  console.log(JSON.stringify({ errors }));
  if (errors.length) process.exitCode = 1;
} finally { await browser.close(); }
