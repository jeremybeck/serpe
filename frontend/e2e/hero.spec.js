import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { readFileSync } from 'node:fs';
import { occlusionInPage } from './heroChecks.mjs';
// Real /api payloads from the capped full-US practice DB (see detail.spec.js).
const fixture = name => JSON.parse(readFileSync(`e2e/fixtures/f3/${name}.json`, 'utf8')); // run from frontend/
const list = fixture('golden-z10'), lookout = fixture('lookout');
const ROADS = [lookout, fixture('trail-ridge-1'), fixture('trail-ridge-2'), fixture('million-dollar')];
const DETAILS = Object.fromEntries(ROADS.map(road => [road.id, road]));
const coverage = { available: true, type: 'FeatureCollection', features: [{ type: 'Feature', properties: { name: 'US' },
  geometry: { type: 'Polygon', coordinates: [[[-125, 24], [-66, 24], [-66, 50], [-125, 50], [-125, 24]]] } }] };
const LABELS = ['Relaxed', 'Flowing', 'Twisty', 'Very twisty', 'Technical'];
const coords = road => road.geometry.type === 'LineString' ? road.geometry.coordinates : road.geometry.coordinates.flat();

async function setup(page) {
  await page.addInitScript(() => {
    navigator.geolocation.getCurrentPosition = (ok, fail) => fail({ code: 1 });
    window.vibrations = []; navigator.vibrate = pattern => { window.vibrations.push(pattern); return true; };
    // Readout motion per animation frame (prototype 1.4: at most 24 px per frame, never vertical).
    window.readoutFrames = { maxXDelta: 0, frames: 0, previous: null, tops: new Set() };
    const frame = () => {
      const chip = document.querySelector('.serpe-map-readout');
      if (chip && getComputedStyle(chip).display !== 'none' && chip.offsetParent) {
        const box = chip.getBoundingClientRect(), f = window.readoutFrames;
        if (f.previous !== null) f.maxXDelta = Math.max(f.maxXDelta, Math.abs(box.x - f.previous));
        f.previous = box.x; f.frames++; f.tops.add(Math.round(box.top * 10) / 10);
      }
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
  });
  await page.route('**/api/coverage', route => route.fulfill({ json: coverage }));
  await page.route('**/api/roads?*', route => route.fulfill({ json: list }));
  await page.route('**/api/roads/*', route => {
    const id = decodeURIComponent(new URL(route.request().url()).pathname.split('/').pop());
    return DETAILS[id] ? route.fulfill({ json: DETAILS[id] }) : route.fulfill({ status: 404, json: { error: 'road_not_found', hint: null } });
  });
}
const shell = page => page.locator('.browse-shell');
// The best-stretch action: the in-sheet button on desktop (and at Detail), the top row's toggle at Scrub (S18 follow-up).
const bestButton = page => page.getByRole('button', { name: /^(Best (2 mi|stretch)|Show best)/ });
async function open(page, road) {
  await page.goto(`/road/${road.id}`);
  await expect(shell(page)).toHaveAttribute('data-arrived', road.id, { timeout: 10000 });
  await expect(shell(page)).toHaveAttribute('data-arrival', 'ready');
}
const settle = page => page.waitForTimeout(420); // 160 ms glide + the readout spring

/** The test's own track model: haversine along the geometry, scaled to scored_length_m. */
function track(road) {
  const pts = coords(road).map(([lon, lat]) => [lat, lon]), R = 6371008.8, rad = Math.PI / 180, raw = [0];
  for (let i = 1; i < pts.length; i++) {
    const [a1, b1] = pts[i - 1], [a2, b2] = pts[i];
    const h = Math.sin((a2 - a1) * rad / 2) ** 2 + Math.cos(a1 * rad) * Math.cos(a2 * rad) * Math.sin((b2 - b1) * rad / 2) ** 2;
    raw.push(raw[i - 1] + 2 * R * Math.asin(Math.min(1, Math.sqrt(h))));
  }
  return { pts, d: raw.map(x => x / raw.at(-1) * road.scored_length_m) };
}

async function occlusion(page, road) {
  return page.evaluate(occlusionInPage, coords(road));
}
async function sweep(page, road, steps) {
  const slider = page.getByRole('slider');
  await slider.focus(); await page.keyboard.press('Home'); await settle(page);
  const b = await slider.boundingBox(), stats = { samples: 0, distances: new Set(), tops: new Set(), markerVisible: 0, pills: 0, fallbackPills: 0, failures: [] };
  const sample = async () => {
    const s = await occlusion(page, road);
    stats.samples++; stats.distances.add(s.distance); stats.tops.add(Math.round(s.readoutTop * 10)); stats.markerVisible += Number(s.markerVisible);
    stats.pills += s.pills; stats.fallbackPills += s.fallbackPills;
    if (s.mode === 'whole' && !s.markerVisible) s.violations.push('missing-whole-road-chevron');
    if (s.mode === 'whole' && s.pills !== 2) s.violations.push('missing-whole-road-endpoint-label');
    if (s.violations.length) stats.failures.push(s);
  };
  await page.mouse.move(b.x + 1, b.y + 28); await page.mouse.down();
  for (let i = 0; i <= steps; i++) {
    await page.mouse.move(b.x + 1 + (b.width - 2) * i / steps, b.y + 28);
    await page.evaluate(() => new Promise(requestAnimationFrame)); await sample();
  }
  await page.mouse.up(); await slider.focus(); await page.keyboard.press('End'); await settle(page); await sample();
  return { ...stats, distances: stats.distances.size, tops: [...stats.tops] };
}

test.beforeEach(async ({ page }) => setup(page));

test('B7 the heading chevron sits on the road at the scrubbed distance; the camera stays still', async ({ page }, info) => {
  await open(page, lookout);
  const t = track(lookout), view = () => page.evaluate(() => { const c = window.__serpeMap.getCenter(); return [c.lat, c.lng, window.__serpeMap.getZoom()]; });
  const before = await view();
  const slider = page.getByRole('slider'), b = await slider.boundingBox();
  for (const fraction of [.08, .33, .5, .6, .77, .95]) {
    await page.mouse.click(b.x + b.width * fraction, b.y + 28); await settle(page);
    const distance = Number(await shell(page).getAttribute('data-distance'));
    expect(Math.abs(distance - fraction * lookout.scored_length_m)).toBeLessThan(lookout.scored_length_m * .01);
    let i = t.d.findIndex(x => x > distance) - 1; if (i < 0) i = t.d.length - 2;
    const result = await page.evaluate(([a, c]) => {
      const map = window.__serpeMap, box = map.getContainer().getBoundingClientRect();
      const p = map.latLngToContainerPoint(a), q = map.latLngToContainerPoint(c), mark = document.querySelector('.serpe-heading-marker').getBoundingClientRect();
      const m = { x: mark.left + mark.width / 2 - box.left, y: mark.top + mark.height / 2 - box.top };
      const len = (q.x - p.x) ** 2 + (q.y - p.y) ** 2, u = len ? Math.max(0, Math.min(1, ((m.x - p.x) * (q.x - p.x) + (m.y - p.y) * (q.y - p.y)) / len)) : 0;
      return Math.hypot(m.x - p.x - u * (q.x - p.x), m.y - p.y - u * (q.y - p.y));
    }, [t.pts[i], t.pts[i + 1]]);
    expect(result, `chevron off its segment at ${distance} m`).toBeLessThan(2);
    const run = lookout.display_runs.find(([s, e]) => distance >= s && distance < e) || lookout.display_runs.at(-1);
    await expect(page.locator('.serpe-map-readout')).toHaveText(`Mile ${(distance / 1609.344).toFixed(1)} ·${run[2]}${LABELS[run[2] - 1]}`);
    await expect(slider).toHaveAttribute('aria-valuetext', `Mile ${(distance / 1609.344).toFixed(1)} · ${LABELS[run[2] - 1]} along Lookout Mountain Road`);
  }
  expect(await view()).toEqual(before);
  await page.screenshot({ path: info.outputPath('scrub-77.png') });
});

for (const road of ROADS) {
  test(`occlusion: ${road.title} (${road.subtitle}), whole road and best stretch`, async ({ page }, info) => {
    test.setTimeout(120000);
    await open(page, road);
    const whole = await sweep(page, road, 120);
    await bestButton(page).click();
    await expect(shell(page)).toHaveAttribute('data-map-mode', 'best'); await page.waitForTimeout(900);
    const best = await sweep(page, road, 120);
    const frames = await page.evaluate(() => ({ maxXDelta: window.readoutFrames.maxXDelta, frames: window.readoutFrames.frames, tops: [...window.readoutFrames.tops] }));
    info.attachments.push({ name: 'occlusion.json', contentType: 'application/json', body: Buffer.from(JSON.stringify({ road: road.id, whole, best, frames }, null, 2)) });
    expect(whole.failures, JSON.stringify(whole.failures[0])).toEqual([]);
    expect(best.failures, JSON.stringify(best.failures[0])).toEqual([]);
    expect(whole.distances).toBeGreaterThan(100);
    expect(whole.tops).toHaveLength(1); expect(best.tops).toEqual(whole.tops); // the readout never moves vertically
    expect(frames.maxXDelta).toBeLessThanOrEqual(24.1);
    await page.getByRole('button', { name: 'Whole road' }).click();
    await expect(shell(page)).toHaveAttribute('data-map-mode', 'whole');
  });
}

test('best stretch: the camera glides to the 2-mile window with an accent wash; Whole road returns', async ({ page }, info) => {
  await open(page, lookout);
  await bestButton(page).click();
  await expect(shell(page)).toHaveAttribute('data-map-mode', 'best'); await page.waitForTimeout(900);
  await expect(page.locator('path.serpe-best-highlight')).toHaveCount(1);
  expect(await page.locator('path.serpe-best-highlight').getAttribute('stroke')).toBe('#14532D');
  const t = track(lookout), [s, e] = [lookout.best_stretch.start_m, lookout.best_stretch.end_m];
  const window2 = t.pts.filter((_, i) => t.d[i] >= s && t.d[i] <= e);
  const outside = await page.evaluate(pts => {
    const map = window.__serpeMap, box = map.getContainer().getBoundingClientRect(), band = document.querySelector('.serpe-readout-band').getBoundingClientRect();
    const sheet = document.querySelector('.browse-sheet')?.getBoundingClientRect().top ?? box.bottom;
    return pts.filter(p => { const q = map.latLngToContainerPoint(p), y = q.y + box.top, x = q.x + box.left; return !(x >= box.left && x <= box.right && y >= band.bottom && y <= sheet); }).length;
  }, window2);
  expect(outside).toBe(0);
  const whole = page.getByRole('button', { name: 'Whole road' });
  await expect(whole).toBeVisible();
  await page.screenshot({ path: info.outputPath('best-stretch.png') });
  await whole.click();
  await expect(shell(page)).toHaveAttribute('data-map-mode', 'whole'); await expect(whole).toHaveCount(0);
});

test('keyboard: rapid arrow presses add up (100 m each) while the display glides', async ({ page }) => {
  await open(page, lookout);
  const slider = page.getByRole('slider'); await slider.focus(); await page.keyboard.press('Home'); await settle(page);
  for (let i = 0; i < 60; i++) await page.keyboard.press('ArrowRight');
  await settle(page);
  await expect(slider).toHaveAttribute('aria-valuenow', '6000');
  await page.keyboard.press('End'); await settle(page);
  await expect(slider).toHaveAttribute('aria-valuenow', String(Math.round(lookout.scored_length_m)));
});

test('step tick: 1 → 1.15 → 1 and a 10 ms vibration at each step change', async ({ page }) => {
  await open(page, lookout);
  const slider = page.getByRole('slider'); await slider.focus(); await page.keyboard.press('Home'); await settle(page);
  for (let i = 0; i < 12; i++) { await page.keyboard.press('ArrowRight'); await page.waitForTimeout(60); }
  await settle(page);
  const ticks = Number(await page.locator('.serpe-step-tick').getAttribute('data-tick'));
  expect(ticks).toBeGreaterThan(0);
  expect(await page.evaluate(() => window.vibrations)).toEqual(Array(ticks).fill(10));
  expect(await page.locator('.serpe-step-tick').evaluate(el => getComputedStyle(el).animationName)).toBe('serpe-step-tick');
});

test('reduced motion: the readout and chevron jump, with no tick or vibration', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await open(page, lookout);
  const slider = page.getByRole('slider'); await slider.focus(); await page.keyboard.press('Home');
  for (let i = 0; i < 12; i++) await page.keyboard.press('ArrowRight');
  await page.evaluate(() => new Promise(requestAnimationFrame));
  await expect(shell(page)).toHaveAttribute('data-distance', '1200');
  expect(await page.locator('.serpe-step-tick').getAttribute('data-tick')).toBe('0');
  expect(await page.evaluate(() => window.vibrations)).toEqual([]);
});

test('the ribbon zone is isolated: dragging on it scrubs and never resizes the sheet', async ({ page }, info) => {
  test.skip(info.project.name === 'desktop', 'The desktop rail has no detents');
  await open(page, lookout);
  const b = await page.getByRole('slider').boundingBox();
  await page.mouse.move(b.x + 10, b.y + 28); await page.mouse.down();
  await page.mouse.move(b.x + b.width / 2, b.y - 150, { steps: 12 }); await page.mouse.up(); await settle(page);
  await expect(shell(page)).toHaveAttribute('data-detent', 'scrub'); // S18: no auto-compact or resize while scrubbing
  expect(Number(await shell(page).getAttribute('data-distance'))).toBeGreaterThan(lookout.scored_length_m * .4);
  await page.getByRole('button', { name: 'Resize road sheet' }).focus(); await page.keyboard.press('ArrowUp');
  await expect(shell(page)).toHaveAttribute('data-detent', 'detail');
  // Scrubbing at Detail moves nothing either.
  const d = await page.getByRole('slider').boundingBox();
  await page.mouse.move(d.x + d.width / 2, d.y + 28); await page.mouse.down();
  await page.mouse.move(d.x + 20, d.y - 150, { steps: 12 }); await page.mouse.up(); await settle(page);
  await expect(shell(page)).toHaveAttribute('data-detent', 'detail');
  await page.getByRole('button', { name: 'Resize road sheet' }).focus(); await page.keyboard.press('ArrowUp');
  await expect(shell(page)).toHaveAttribute('data-detent', 'full');
  await expect(page.locator('.serpe-readout-band')).toBeHidden(); await expect(page.locator('.serpe-heading-marker')).toBeHidden();
});

test('accessibility: ribbon slider and readout pass axe (WCAG 2 A/AA)', async ({ page }, info) => {
  await open(page, lookout);
  const slider = page.getByRole('slider', { name: 'Distance along Lookout Mountain Road' });
  await expect(slider).toHaveAttribute('aria-valuemin', '0');
  await expect(slider).toHaveAttribute('aria-valuemax', String(Math.round(lookout.scored_length_m)));
  await slider.focus(); await page.keyboard.press('End'); await settle(page);
  await expect(slider).toHaveAttribute('aria-valuetext', /^Mile 6\.2 · \w[\w ]* along Lookout Mountain Road$/);
  const results = await new AxeBuilder({ page }).include('.browse-detail-body').include('.serpe-readout-band')
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
  info.attachments.push({ name: 'axe.json', contentType: 'application/json', body: Buffer.from(JSON.stringify({ violations: results.violations, passes: results.passes.map(p => p.id) }, null, 2)) });
  expect(results.violations.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(' ')).join(', ')}`)).toEqual([]);
});

test('negative control: the occlusion check catches a readout moved onto the road', async ({ page }) => {
  await open(page, lookout);
  const slider = page.getByRole('slider'); await slider.focus(); await page.keyboard.press('End'); await settle(page);
  expect((await occlusion(page, lookout)).violations).toEqual([]);
  await page.evaluate(() => { // put the band over the chevron (on the road), as the pre-1.4 floating chip did
    const mark = document.querySelector('.serpe-heading-marker').getBoundingClientRect(), shellTop = document.querySelector('.browse-shell').getBoundingClientRect().top;
    document.querySelector('.serpe-readout-band').style.top = `${mark.top - shellTop - 6}px`;
  });
  const result = await occlusion(page, lookout);
  expect(result.violations).toContain('readout-road');
  // S18: on a phone the moved band is the whole top row; the chevron may land under its toggle rather than the readout.
  expect(result.violations.filter(v => v === 'readout-chevron' || v === 'chevron-under-chrome')).not.toEqual([]);
});

test('S18 top-row toggle: fitted -> best -> whole, and a manual pan offers the whole road', async ({ page }, info) => {
  test.skip(info.project.name === 'desktop', 'The desktop rail keeps its Whole road pill');
  await open(page, lookout);
  await expect(shell(page)).toHaveAttribute('data-detent', 'scrub');
  // At Scrub the best stretch is plain text, not a button (Design a231f62).
  const line = page.locator('.browse-card-current .browse-best-line');
  await expect(line).toBeVisible(); await expect(line).toHaveText('Best 2 mi · 3.6–5.6 mi · 6.2 mi');
  expect(await line.evaluate(el => el.closest('button,[role=button]'))).toBeNull();
  await expect(page.locator('.browse-card-current .browse-best')).toBeHidden();
  const toggle = page.locator('.serpe-top-row .serpe-top-button[data-toggle]');
  await expect(toggle).toHaveAttribute('aria-label', 'Show best 2 miles');
  const box = await toggle.boundingBox(), row = await page.locator('.serpe-top-row').boundingBox();
  expect([Math.round(box.width), Math.round(box.height)]).toEqual([44, 44]);
  expect(box.y).toBeGreaterThanOrEqual(row.y); expect(box.y + box.height).toBeLessThanOrEqual(row.y + row.height + .5);
  expect((await occlusion(page, lookout)).violations).toEqual([]); // the road is clipped below the top row
  await toggle.click();
  await expect(shell(page)).toHaveAttribute('data-map-mode', 'best'); await page.waitForTimeout(900);
  await expect(toggle).toHaveAttribute('aria-label', 'Show whole road');
  await toggle.click();
  await expect(shell(page)).toHaveAttribute('data-map-mode', 'whole'); await page.waitForTimeout(900);
  await expect(toggle).toHaveAttribute('aria-label', 'Show best 2 miles');
  // A manual pan (drag on the map) leaves the fitted view: the toggle offers the whole road again.
  const map = await page.locator('.leaflet-container').boundingBox();
  await page.mouse.move(map.x + map.width / 2, map.y + 200); await page.mouse.down();
  await page.mouse.move(map.x + map.width / 2 + 60, map.y + 260, { steps: 8 }); await page.mouse.up();
  await expect(shell(page)).toHaveAttribute('data-map-mode', 'free');
  await expect(toggle).toHaveAttribute('aria-label', 'Show whole road');
  await page.screenshot({ path: info.outputPath('toggle-after-pan.png') });
  await toggle.click();
  await expect(shell(page)).toHaveAttribute('data-map-mode', 'whole'); await page.waitForTimeout(900);
  await expect(toggle).toHaveAttribute('aria-label', 'Show best 2 miles');
  // ...and so does a zoom by hand.
  await page.mouse.move(map.x + map.width / 2, map.y + 250); await page.mouse.wheel(0, -300);
  await expect(toggle).toHaveAttribute('aria-label', 'Show whole road');
});

test('S18 top-row toggle: tapping Whole road while a manual pan still animates fits the whole road (test-hygiene 01)', async ({ page }, info) => {
  test.skip(info.project.name === 'desktop', 'The desktop rail keeps its Whole road pill');
  // The S18 flake's root cause: the fit's map.stop() fired movestart before the fit window opened, so a tap while
  // a pan still animated (a fling's glide, in the flaky test) fitted the whole road but left the view "free".
  // A keyboard pan is the same animated panBy, with no timing window to miss: a fling glides only if the release
  // comes within 50 ms of the last move, which a busy machine's input round trips can miss.
  await open(page, lookout);
  const toggle = page.locator('.serpe-top-row .serpe-top-button[data-toggle]');
  await expect(toggle).toHaveAttribute('aria-label', 'Show best 2 miles');
  // Tap in the page on the first frame of the pan once the toggle offers the whole road; Playwright's own click
  // would race the 250 ms pan's end.
  await page.evaluate(() => {
    window.tapMidPan = new Promise(resolve => {
      const until = performance.now() + 5000;
      const check = () => {
        const button = document.querySelector('.serpe-top-row .serpe-top-button[data-toggle]');
        const panning = !!document.querySelector('.leaflet-map-pane.leaflet-pan-anim'), label = button.getAttribute('aria-label');
        if (panning && label === 'Show whole road') { button.click(); return resolve({ panning, label }); }
        if (performance.now() > until) return resolve({ panning, label });
        requestAnimationFrame(check);
      };
      requestAnimationFrame(check);
    });
  });
  await page.locator('.leaflet-container').focus();
  await page.keyboard.press('ArrowRight');
  expect(await page.evaluate(() => window.tapMidPan)).toEqual({ panning: true, label: 'Show whole road' });
  await expect(shell(page)).toHaveAttribute('data-map-mode', 'whole');
  await page.waitForTimeout(900); // the fit's own movestart and moveend have passed
  await expect(shell(page)).toHaveAttribute('data-map-mode', 'whole');
  await expect(toggle).toHaveAttribute('aria-label', 'Show best 2 miles');
});
