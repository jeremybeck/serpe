// F4b: port of the approved prototype's carousel check (72479f3 scripts/serpe15-check.mjs,
// 17 outcomes) to the delivered app, with mouse, CDP touch and trackpad wheel.
import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';
const fixture = name => JSON.parse(readFileSync(`e2e/fixtures/f3/${name}.json`, 'utf8')); // run from frontend/
const list = fixture('golden-z10');
// Real detail payloads for the first seven roads of the Golden z10 list (Lookout first).
const trail = fixture('trail-ridge-1'); // not in the Golden list
const DETAILS = Object.fromEntries([fixture('lookout'), ...[1, 2, 3, 4, 5, 6].map(i => fixture(`golden-${i}`)), trail].map(road => [road.id, road]));
const coverage = { available: true, type: 'FeatureCollection', features: [{ type: 'Feature', properties: { name: 'US' },
  geometry: { type: 'Polygon', coordinates: [[[-125, 24], [-66, 24], [-66, 50], [-125, 50], [-125, 24]]] } }] };

async function routes(page, { listDelayMs = 0 } = {}) {
  await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (ok, fail) => fail({ code: 1 }); });
  await page.route('**/api/coverage', route => route.fulfill({ json: coverage }));
  await page.route('**/api/roads?*', async route => { if (listDelayMs) await new Promise(done => setTimeout(done, listDelayMs)); return route.fulfill({ json: list }); });
  await page.route('**/api/roads/*', route => {
    const id = decodeURIComponent(new URL(route.request().url()).pathname.split('/').pop());
    return DETAILS[id] ? route.fulfill({ json: DETAILS[id] }) : route.fulfill({ status: 404, json: { error: 'road_not_found', hint: null } });
  });
}
async function open(page, { reduced = false } = {}) {
  if (reduced) await page.emulateMedia({ reducedMotion: 'reduce' });
  await routes(page);
  await page.goto('/');
  await page.getByRole('button', { name: 'Lookout Mountain Road, Technical' }).click();
  await settled(page, list.roads[0].id);
  await expect(page.locator('.browse-card-neighbor[data-road-id]')).toHaveCount(1); // the real next card is in
  await page.waitForTimeout(300);
}
const state = page => page.evaluate(() => {
  const root = document.querySelector('.browse-shell'), track = root.querySelector('.browse-track');
  const cur = root.querySelector('.browse-card-current'), nb = [...root.querySelectorAll('.browse-card-neighbor')];
  return { selected: root.dataset.selected, counter: root.querySelector('.browse-counter')?.textContent, offset: Number(track.dataset.offset),
    curX: cur.getBoundingClientRect().x, prevX: nb[0]?.getBoundingClientRect().x, nextX: nb[1]?.getBoundingClientRect().x,
    distance: Number(root.querySelector('[role=slider]')?.getAttribute('aria-valuenow')), settling: track.dataset.settling,
    url: location.pathname, nextTitle: nb[1]?.querySelector('h1')?.textContent, curTitle: cur.querySelector('h1')?.textContent };
});
/** Track at rest and the selected road's own arrival finished. */
async function settled(page, id) {
  await page.waitForFunction(id => {
    const root = document.querySelector('.browse-shell'), track = root?.querySelector('.browse-track');
    return track?.dataset.settling === 'false' && root.dataset.arrived && root.dataset.arrived === root.dataset.selected && (!id || root.dataset.selected === id);
  }, id, { timeout: 10000 });
}
async function titlePoint(page) { const b = await page.locator('.browse-card-current h1').boundingBox(); return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; }
async function mouseDrag(page, dx, { steps = 15, holdMs = 0, dy = 0 } = {}) {
  const p = await titlePoint(page), before = await state(page), samples = [];
  await page.mouse.move(p.x, p.y); await page.mouse.down();
  for (let i = 1; i <= steps; i++) {
    await page.mouse.move(p.x + dx * i / steps, p.y + dy * i / steps);
    const s = await state(page); samples.push({ dx: dx * i / steps, offset: s.offset, curShift: s.curX - before.curX, nextShift: s.nextX - before.nextX });
  }
  if (holdMs) await page.waitForTimeout(holdMs);
  await page.mouse.up();
  return { before, samples };
}
async function touchDrag(page, dx, steps = 15, holdMs = 250) {
  const cdp = await page.context().newCDPSession(page), p = await titlePoint(page), samples = [], before = await state(page);
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: p.x, y: p.y }] });
  for (let i = 1; i <= steps; i++) {
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: p.x + dx * i / steps, y: p.y }] });
    const s = await state(page); samples.push({ dx: dx * i / steps, offset: s.offset, curShift: s.curX - before.curX });
  }
  await page.waitForTimeout(holdMs);
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  return { before, samples };
}
const tracked = samples => samples.filter(s => Math.abs(s.dx) > 10).every(s => Math.abs(s.offset - s.dx) <= 1 && Math.abs(s.curShift - s.dx) <= 1.5);

test('mouse: 1:1 tracking, commit past 25%, spring back, flicks, ribbon isolation, vertical drag, wheel, keys, chevrons', async ({ page }, info) => {
  test.setTimeout(120000);
  await open(page);
  const start = await state(page);
  // 1. Starts at the first road, with an empty previous slot.
  expect(start.counter).toBe('1 of 24'); expect(start.prevX).toBeDefined();
  await expect(page.getByRole('button', { name: 'Previous road' })).toBeDisabled();
  // 2–3. Slow drag tracks 1:1 (card and the real neighbour); past 25% it commits to the next road.
  let r = await mouseDrag(page, -160, { steps: 16, holdMs: 250 });
  expect(tracked(r.samples), JSON.stringify(r.samples.slice(-3))).toBe(true);
  expect(r.samples.filter(x => Math.abs(x.dx) > 10).every(x => Math.abs(x.nextShift - x.dx) <= 1.5)).toBe(true);
  expect(r.before.nextTitle).toBe(list.roads[1].title);
  await settled(page, list.roads[1].id); let s = await state(page);
  expect(s.counter).toBe('2 of 24'); expect(s.offset).toBe(0); expect(s.curTitle).toBe(list.roads[1].title);
  expect(s.url).toBe(`/road/${list.roads[1].id}`);
  // 4. A short slow drag springs back; the index is unchanged.
  r = await mouseDrag(page, -50, { steps: 10, holdMs: 250 }); await settled(page); s = await state(page);
  expect(s.selected).toBe(list.roads[1].id); expect(s.offset).toBe(0);
  // 5. A fast 60 px flick commits.
  let p = await titlePoint(page); await page.mouse.move(p.x, p.y); await page.mouse.down();
  for (const d of [-20, -40, -60]) await page.mouse.move(p.x + d, p.y);
  await page.mouse.up(); await settled(page, list.roads[2].id); expect((await state(page)).counter).toBe('3 of 24');
  // 6. A flick right goes back.
  p = await titlePoint(page); await page.mouse.move(p.x, p.y); await page.mouse.down();
  for (const d of [20, 40, 60]) await page.mouse.move(p.x + d, p.y);
  await page.mouse.up(); await settled(page, list.roads[1].id); expect((await state(page)).counter).toBe('2 of 24');
  // 7. A ribbon drag scrubs and never moves the track.
  {
    const before = await state(page), b = await page.locator('.browse-card-current .browse-ribbon').boundingBox();
    await page.mouse.move(b.x + 10, b.y + 28); await page.mouse.down();
    for (let i = 1; i <= 10; i++) await page.mouse.move(b.x + 10 + i * 20, b.y + 28);
    const during = await state(page); await page.mouse.up(); await page.waitForTimeout(400); s = await state(page);
    expect(during.offset).toBe(0); expect(s.selected).toBe(before.selected); expect(s.distance).toBeGreaterThan(before.distance);
  }
  // 8. A vertical drag on the card does not page.
  {
    const before = await state(page);
    r = await mouseDrag(page, 6, { steps: 8, dy: -120, holdMs: 100 }); await page.waitForTimeout(400); s = await state(page);
    expect(s.selected).toBe(before.selected); expect(Math.max(...r.samples.map(x => Math.abs(x.offset)))).toBe(0);
  }
  // 9. A horizontal trackpad swipe tracks, then pages 120 ms after the wheel goes quiet.
  {
    const before = await state(page); p = await titlePoint(page); await page.mouse.move(p.x, p.y);
    const offsets = [];
    for (let i = 0; i < 8; i++) { await page.mouse.wheel(18, 0); await page.waitForTimeout(16); offsets.push((await state(page)).offset); }
    await page.waitForTimeout(160); await settled(page); s = await state(page);
    expect(offsets.some(o => o < -50), JSON.stringify(offsets)).toBe(true); expect(s.selected).not.toBe(before.selected); expect(s.counter).toBe('3 of 24');
  }
  // 10. ArrowLeft on the carousel slides to the previous road.
  {
    await page.locator('.browse-carousel').focus(); await page.keyboard.press('ArrowLeft');
    await settled(page, list.roads[1].id); expect((await state(page)).counter).toBe('2 of 24');
  }
  // 11. The Next chevron animates a slide (intermediate offsets).
  {
    await page.getByRole('button', { name: 'Next road' }).click();
    const frames = [];
    for (let i = 0; i < 6; i++) { await page.waitForTimeout(30); frames.push((await state(page)).offset); }
    await settled(page, list.roads[2].id);
    expect(frames.some(f => f < -10 && f > -400), JSON.stringify(frames)).toBe(true);
  }
  // Swipes replace history: Back returns to the list, not the previous card.
  await page.goBack(); await expect(page.getByRole('heading', { name: '24 roads in view' })).toBeVisible();
  await page.screenshot({ path: info.outputPath('after-mouse.png') });
});

test('ends: dragging past the first road rubber-bands ×0.35 and never wraps; Previous is disabled', async ({ page }) => {
  await open(page);
  const before = await state(page);
  const r = await mouseDrag(page, 150, { steps: 15, holdMs: 250 });
  await settled(page); const s = await state(page), last = r.samples.at(-1);
  expect(Math.abs(last.offset - 150 * .35), JSON.stringify(last)).toBeLessThanOrEqual(1.5);
  expect(s.selected).toBe(before.selected); expect(s.offset).toBe(0); expect(s.counter).toBe('1 of 24');
  await expect(page.getByRole('button', { name: 'Previous road' })).toBeDisabled();
});

test.describe('touch', () => {
  test.use({ hasTouch: true });
  test('touch: slow drag tracks 1:1 and commits; a short drag springs back', async ({ page }) => {
    await open(page);
    const before = await state(page);
    let r = await touchDrag(page, -160); await settled(page, list.roads[1].id); let s = await state(page);
    expect(tracked(r.samples), JSON.stringify(r.samples.slice(-2))).toBe(true); expect(s.selected).not.toBe(before.selected);
    const mid = s;
    r = await touchDrag(page, -40, 8); await settled(page); s = await state(page);
    expect(s.selected).toBe(mid.selected); expect(s.offset).toBe(0);
  });
});

test('reduced motion: commits immediately with a 150 ms crossfade, no spring', async ({ page }) => {
  await open(page, { reduced: true });
  const before = await state(page);
  await mouseDrag(page, -160, { steps: 16, holdMs: 250 });
  const after = await state(page);
  const anim = await page.evaluate(() => getComputedStyle(document.querySelector('.browse-card-current')).animationName);
  expect(after.selected).not.toBe(before.selected); expect(after.offset).toBe(0); expect(anim).toBe('browse-fade');
});

test('after a swipe the map re-fits and plays a 400 ms draw-in once the card settles', async ({ page }) => {
  await open(page);
  await page.evaluate(() => {
    window.arrivals = [];
    new MutationObserver(() => { const d = document.querySelector('.browse-shell').dataset;
      if (window.arrivals.at(-1)?.value !== d.arrival) window.arrivals.push({ value: d.arrival, at: performance.now(), settling: document.querySelector('.browse-track').dataset.settling }); })
      .observe(document.querySelector('.browse-shell'), { attributes: true, attributeFilter: ['data-arrival'] });
  });
  await page.getByRole('button', { name: 'Next road' }).click();
  await settled(page, list.roads[1].id);
  const arrivals = await page.evaluate(() => window.arrivals);
  expect(arrivals.map(a => a.value)).toEqual(['fitting', 'drawing', 'ready']);
  expect(arrivals[0].settling).toBe('false'); // the re-fit starts after the card has settled
  const drawMs = arrivals[2].at - arrivals[1].at;
  expect(drawMs).toBeGreaterThan(350); expect(drawMs).toBeLessThan(700);
});

test('no page errors through a full swipe session', async ({ page }) => {
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  await open(page);
  for (let i = 0; i < 3; i++) { await page.getByRole('button', { name: 'Next road' }).click(); await settled(page, list.roads[i + 1].id); }
  await mouseDrag(page, 150, { steps: 10, holdMs: 100 }); await settled(page);
  expect(errors).toEqual([]);
});

// F4b QA D1: a cold shared/deep link gets its detail before the area list arrives.
for (const [name, road, counter, nextId] of [
  ['a road in the area list walks that list from its own place', fixture('lookout'), '1 of 24', list.roads[1].id],
  ['a road outside the list joins its front', trail, '1 of 25', list.roads[0].id]]) {
  test(`deep link, list arriving after the detail: ${name}`, async ({ page }) => {
    await routes(page, { listDelayMs: 1800 });
    await page.goto(`/road/${road.id}`);
    await settled(page, road.id);
    await expect(page.locator('.browse-counter')).toHaveText(counter, { timeout: 10000 });
    await expect(page.locator(`.browse-card-neighbor[data-road-id="${nextId}"]`)).toHaveCount(1);
    await page.getByRole('button', { name: 'Next road' }).click();
    await settled(page, nextId);
    await expect(page.locator('.browse-counter')).toHaveText(counter.replace(/^1/, '2'));
  });
}

test('neighbour cards are inert, with no React attribute warnings (F4b QA D2)', async ({ page }) => {
  const errors = []; page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  await open(page);
  const neighbours = page.locator('.browse-card-neighbor[data-road-id]');
  await expect(neighbours).toHaveCount(1);
  expect(await neighbours.evaluateAll(cards => cards.map(card => card.inert))).toEqual([true]);
  expect(errors.filter(text => /inert|boolean attribute/i.test(text))).toEqual([]);
});
