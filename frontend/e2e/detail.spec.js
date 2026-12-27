import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';
// Real /api payloads captured from the capped full-US practice DB (serpe_p4b_us_1797986995, A2 05a4c78).
const fixture = name => JSON.parse(readFileSync(`e2e/fixtures/f3/${name}.json`, "utf8")); // run from frontend/
const list = fixture('golden-z10'), lookout = fixture('lookout'), stale = fixture('stale');
const trail1 = fixture('trail-ridge-1'), trail2 = fixture('trail-ridge-2'), million = fixture('million-dollar');
const DETAILS = Object.fromEntries([lookout, trail1, trail2, million].map(road => [road.id, road]));
const coverage = { available: true, type: 'FeatureCollection', features: [{ type: 'Feature', properties: { name: 'US' },
  geometry: { type: 'Polygon', coordinates: [[[-125, 24], [-66, 24], [-66, 50], [-125, 50], [-125, 24]]] } }] };
const path = road => `/road/${road.id}`;

async function setup(page, { roads = list, details = DETAILS } = {}) {
  await page.addInitScript(() => {
    navigator.geolocation.getCurrentPosition = (ok, fail) => fail({ code: 1 });
    window.arrivals = [];
    new MutationObserver(() => {
      const value = document.querySelector('.browse-shell')?.dataset.arrival;
      if (value && window.arrivals.at(-1)?.value !== value) window.arrivals.push({ value, at: performance.now() });
    }).observe(document, { attributes: true, subtree: true, attributeFilter: ['data-arrival'] });
  });
  await page.route('**/api/coverage', route => route.fulfill({ json: coverage }));
  await page.route('**/api/roads?*', route => route.fulfill({ json: roads }));
  await page.route('**/api/roads/*', route => {
    const url = new URL(route.request().url()), id = decodeURIComponent(url.pathname.split('/').pop());
    if (details[id]) return route.fulfill({ json: details[id] });
    const hinted = url.searchParams.get('name') && url.searchParams.get('center');
    return route.fulfill({ status: 404, json: hinted ? stale : { error: 'road_not_found', hint: null, reason: 'supply_saved_name_and_center' } });
  });
}
const shell = page => page.locator('.browse-shell');
/** Waits for this road's own fit and draw-in (F3 QA N1: never the previous road's ready state). */
async function arrived(page, road) {
  await expect(shell(page)).toHaveAttribute('data-arrived', road.id, { timeout: 10000 });
  await expect(shell(page)).toHaveAttribute('data-detail-status', 'ready');
  await expect(shell(page)).toHaveAttribute('data-arrival', 'ready', { timeout: 10000 });
  await expect(shell(page)).toHaveAttribute('data-reveal', '1');
}
/** Port of the prototype's whole-road check: every vertex inside the visible map rectangle. */
async function vertexReport(page, road) {
  const coords = road.geometry.type === 'LineString' ? road.geometry.coordinates : road.geometry.coordinates.flat();
  return page.evaluate(coords => {
    const map = window.__serpeMap, box = map.getContainer().getBoundingClientRect();
    const band = (document.querySelector('.serpe-top-row') || document.querySelector('.browse-readout-band')).getBoundingClientRect(); // S18: the phone's top row
    const sheet = document.querySelector('.browse-sheet');
    const rect = { left: box.left, right: box.right, top: band.bottom, bottom: sheet ? sheet.getBoundingClientRect().top : box.bottom };
    const outside = coords.filter(([lon, lat]) => {
      const p = map.latLngToContainerPoint([lat, lon]), x = p.x + box.left, y = p.y + box.top;
      return !(x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom);
    });
    return { vertices: coords.length, outside: outside.length, rect };
  }, coords);
}

test('B5 selecting from the list opens Detail with the whole road, ribbon bracket and URL', async ({ page }, info) => {
  await setup(page); await page.goto('/');
  await expect(page.getByRole('heading', { name: '24 roads in view' })).toBeVisible();
  await page.getByRole('button', { name: 'Lookout Mountain Road, Technical' }).click();
  await arrived(page, lookout);
  const url = new URL(page.url());
  expect(url.pathname).toBe(path(lookout));
  expect(url.searchParams.get('name')).toBe('Lookout Mountain Road');
  expect(url.searchParams.get('center')).toBe('-105.24146,39.73678');
  const card = page.locator('.browse-card-current');
  await expect(card.getByRole('heading', { name: 'Lookout Mountain Road' })).toBeVisible();
  await expect(card.locator('.browse-detail-sub')).toHaveText('CR-68 · Jefferson Co., CO');
  await expect(card.locator('.browse-score-row .browse-step')).toHaveText('5');
  await expect(card.locator('.browse-big-score')).toHaveText('1,490');
  await expect(card.locator('.browse-best-label')).toHaveText('⌜ Best 2 mi · 3.6–5.6 mi');
  await expect(shell(page)).toHaveAttribute('data-focus', 'true');
  if (info.project.name !== 'desktop') {
    // S18: a road opens at Scrub, 192 px: header row, ribbon and a slim Open in Maps row. Open in Maps stays one tap.
    await expect(shell(page)).toHaveAttribute('data-detent', 'scrub');
    const scrubTop = (await page.locator('.browse-sheet').boundingBox()).y;
    expect(Math.round(page.viewportSize().height - scrubTop)).toBe(192);
    expect((await page.getByRole('button', { name: 'Open in Maps' }).boundingBox()).height).toBe(44);
    await expect(card.locator('.browse-card-head .browse-step')).toHaveText('5');
    await expect(card.locator('.browse-head-score')).toHaveText('1,490');
    await expect(card.locator('.browse-best-line')).toHaveText('Best 2 mi · 3.6–5.6 mi · 6.2 mi'); // plain text at Scrub
    await expect(card.locator('.browse-best')).toBeHidden();
    await expect(card.locator('.browse-detail-sub')).toBeHidden(); await expect(page.locator('.browse-counter')).toBeHidden();
    await expect(page.locator('.browse-capsule')).toBeHidden(); await expect(page.getByRole('button', { name: 'Locate me' })).toBeHidden();
    await expect(page.getByRole('button', { name: 'Back to list' })).toBeVisible();
    expect((await vertexReport(page, lookout)).outside).toBe(0);
    await page.screenshot({ path: info.outputPath('scrub.png') });
    await page.getByRole('button', { name: 'Resize road sheet' }).focus(); await page.keyboard.press('ArrowUp');
    await expect(shell(page)).toHaveAttribute('data-detent', 'detail');
    await expect(card.locator('.browse-detail-sub')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Locate me' })).toBeVisible();
    await expect(shell(page)).toHaveAttribute('data-arrived', lookout.id); // the camera re-fits on the detent change
    const sheetTop = (await page.locator('.browse-sheet').boundingBox()).y;
    expect(Math.round(page.viewportSize().height - sheetTop)).toBe(Math.round(Math.max(376, page.viewportSize().height * .445)));
    // VISUAL.md §7 follow-up: the best-stretch bracket and its label are visible at Detail without dragging.
    const footer = await page.locator('.browse-detail-actions').boundingBox();
    for (const selector of ['.browse-card-current .browse-best-bracket', '.browse-card-current .browse-best-label', '.browse-card-current .browse-ribbon-paint']) {
      const box = await page.locator(selector).boundingBox();
      expect(box.y).toBeGreaterThan(sheetTop); expect(box.y + box.height).toBeLessThanOrEqual(footer.y);
    }
  }
  const open = await page.getByRole('button', { name: 'Open in Maps' }).boundingBox();
  expect(open.height).toBe(52); // Detail (and the desktop rail) keep the 52 px footer
  expect(await page.getByRole('button', { name: 'Open in Maps' }).evaluate(el => getComputedStyle(el).backgroundColor)).toBe('rgb(20, 83, 45)');
  const report = await vertexReport(page, lookout);
  expect(report.outside, JSON.stringify(report)).toBe(0);
  const pills = page.locator('.serpe-end-pill');
  await expect(pills).toHaveCount(2);
  await page.screenshot({ path: info.outputPath('detail.png') });
  if (info.project.name !== 'desktop') {
    await page.getByRole('button', { name: 'Resize road sheet' }).focus();
    await page.keyboard.press('ArrowUp'); await expect(shell(page)).toHaveAttribute('data-detent', 'full');
    await expect(page.locator('.browse-stats')).toContainText('6.2 mi'); await expect(page.locator('.browse-stats')).toContainText('~12 min');
    await expect(page.locator('.browse-stats')).toContainText('34%'); await expect(page.locator('.browse-attributes').first()).toHaveText('2 lanes · Paved · ~25 mph limit');
    await page.getByText('Why this score?').click();
    await expect(page.locator('.browse-why p').first()).toContainText('The score, 1,490');
    await page.screenshot({ path: info.outputPath('detail-full.png') });
  }
});

async function lookoutVertex(page) {
  // Put Lookout's centre in the open map above the half sheet, then pick a vertex there.
  await page.evaluate(center => {
    const map = window.__serpeMap, sheet = document.querySelector('.browse-sheet')?.getBoundingClientRect().top ?? innerHeight;
    map.setView([center[1], center[0]], 13, { animate: false });
    map.panBy([0, (innerHeight - sheet) / 2], { animate: false });
  }, list.roads[0].center);
  await page.waitForTimeout(700); await expect(shell(page)).toHaveAttribute('aria-busy', 'false');
  return page.evaluate(coords => {
    const map = window.__serpeMap, box = map.getContainer().getBoundingClientRect();
    const sheet = document.querySelector('.browse-sheet')?.getBoundingClientRect().top ?? innerHeight;
    const points = coords.map(([lon, lat]) => { const p = map.latLngToContainerPoint([lat, lon]); return { x: p.x + box.left, y: p.y + box.top }; })
      .filter(p => p.x > box.left + 60 && p.x < box.right - 60 && p.y > 150 && p.y < sheet - 90);
    return points[Math.floor(points.length / 2)] || null;
  }, list.roads[0].geometry.coordinates);
}

test('B6 tapping a road line opens it; overlapping lines ask "Which road?"', async ({ page }, info) => {
  const twin = { ...list.roads[0], id: 'twin-of-lookout', title: 'Lookout Twin Road', subtitle: 'Test twin' };
  await setup(page, { roads: { ...list, roads: [list.roads[0], twin, ...list.roads.slice(1)], count: list.count + 1 } });
  await page.goto('/'); await expect(shell(page)).toHaveAttribute('aria-busy', 'false');
  let vertex = await lookoutVertex(page);
  expect(vertex).not.toBeNull();
  await page.mouse.click(vertex.x, vertex.y);
  const chooser = page.getByRole('dialog', { name: 'Which road?' });
  await expect(chooser).toBeVisible();
  await expect(chooser.getByRole('button')).toHaveCount(3); // the two roads + Cancel
  await page.screenshot({ path: info.outputPath('which-road.png') });
  await chooser.getByRole('button', { name: /Lookout Mountain Road/ }).click();
  await arrived(page, lookout);
  await expect(page.locator('.browse-card-current h1')).toHaveText('Lookout Mountain Road');
  // A single road under the finger opens directly, without the chooser.
  await page.unroute('**/api/roads?*'); await page.route('**/api/roads?*', route => route.fulfill({ json: list }));
  await page.goto('/'); await expect(shell(page)).toHaveAttribute('aria-busy', 'false');
  vertex = await lookoutVertex(page);
  await page.mouse.click(vertex.x, vertex.y);
  await arrived(page, lookout);
  await expect(page.getByRole('dialog', { name: 'Which road?' })).toHaveCount(0);
  expect(new URL(page.url()).pathname).toBe(path(lookout));
});

test('B8 Open in Maps offers Google, Apple and Waze directions to the start of the road', async ({ page }) => {
  await setup(page); await page.goto(path(lookout)); await arrived(page, lookout);
  await page.getByRole('button', { name: 'Open in Maps' }).click();
  const picker = page.getByRole('dialog', { name: 'Directions to the start' });
  await expect(picker).toBeVisible();
  const [lon, lat] = lookout.geometry.coordinates[0].map(v => Number(v.toFixed(6)));
  const links = picker.getByRole('link');
  await expect(links).toHaveCount(3);
  expect(await links.evaluateAll(as => as.map(a => [a.textContent, a.getAttribute('href'), a.target]))).toEqual([
    ['Google Maps', `https://www.google.com/maps/dir/?api=1&destination=${lat},${lon}&travelmode=driving`, '_blank'],
    ['Apple Maps', `https://maps.apple.com/?daddr=${lat},${lon}&dirflg=d`, '_blank'],
    ['Waze', `https://waze.com/ul?ll=${lat},${lon}&navigate=yes`, '_blank'],
  ]);
});

test('B8 Save is local and Share carries name and center', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await setup(page); await page.addInitScript(() => { delete Navigator.prototype.share; });
  await page.goto(path(lookout)); await arrived(page, lookout);
  const save = page.getByRole('button', { name: 'Save road' });
  await save.click();
  await expect(page.getByRole('button', { name: 'Remove from saved roads' })).toHaveAttribute('aria-pressed', 'true');
  const saved = await page.evaluate(() => JSON.parse(localStorage.getItem('serpe.savedRoads.v1')));
  expect(saved).toEqual([expect.objectContaining({ id: lookout.id, name: 'Lookout Mountain Road', center: lookout.center })]);
  await page.reload(); await arrived(page, lookout);
  await expect(page.getByRole('button', { name: 'Remove from saved roads' })).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', { name: 'Share road' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Link copied.' })).toBeVisible();
  const copied = new URL(await page.evaluate(() => navigator.clipboard.readText()));
  expect(copied.pathname).toBe(path(lookout));
  expect(Object.fromEntries(copied.searchParams)).toEqual({ name: 'Lookout Mountain Road', center: '-105.24146,39.73678' });
});

test('deep link round trip: open, reload, back to the list and forward again', async ({ page }, info) => {
  await setup(page);
  await page.goto(`${path(lookout)}?name=Lookout%20Mountain%20Road&center=-105.24146,39.73678`); await arrived(page, lookout);
  await page.reload(); await arrived(page, lookout);
  await expect(page.locator('.browse-card-current h1')).toHaveText('Lookout Mountain Road');
  await page.getByRole('button', { name: info.project.name === 'desktop' ? 'Back to road list' : 'Back to list' }).click(); // S18: the phone's top row
  expect(new URL(page.url()).pathname).toBe('/');
  await expect(page.getByRole('heading', { name: '24 roads in view' })).toBeVisible();
  await expect(page.locator(`.browse-road-row[data-road-id="${lookout.id}"]`)).toHaveAttribute('data-last-selected', 'true');
  await page.goBack(); await arrived(page, lookout);
  await expect(page.locator('.browse-card-current h1')).toHaveText('Lookout Mountain Road');
  await page.goForward(); await expect(page.getByRole('heading', { name: '24 roads in view' })).toBeVisible();
});

test('Continues links walk the split Trail Ridge Road (Larimer ↔ Grand)', async ({ page }, info) => {
  await setup(page); await page.goto(path(trail1)); await arrived(page, trail1);
  await expect(page.locator('.browse-card-current .browse-detail-sub')).toHaveText('US-34 · Larimer Co., CO');
  if (info.project.name !== 'desktop') { await page.getByRole('button', { name: 'Resize road sheet' }).focus(); await page.keyboard.press('ArrowUp'); await page.keyboard.press('ArrowUp'); await expect(shell(page)).toHaveAttribute('data-detent', 'full'); }
  await expect(page.locator('.browse-continues button')).toHaveCount(1);
  await page.getByRole('button', { name: /Continues into.*Grand Co\., CO/ }).click();
  await arrived(page, trail2);
  expect(new URL(page.url()).pathname).toBe(path(trail2));
  await expect(page.locator('.browse-card-current .browse-detail-sub')).toHaveText('US-34 · Grand Co., CO');
  if (info.project.name !== 'desktop') { await page.getByRole('button', { name: 'Resize road sheet' }).focus(); await page.keyboard.press('ArrowUp'); await page.keyboard.press('ArrowUp'); }
  await page.getByRole('button', { name: /Continues from.*Larimer Co\., CO/ }).click();
  await arrived(page, trail1);
  expect(new URL(page.url()).pathname).toBe(path(trail1));
});

for (const road of [lookout, trail1, trail2, million]) {
  test(`whole-road visibility: every vertex of ${road.title} (${road.subtitle}) is on screen`, async ({ page }, info) => {
    await setup(page); await page.goto(path(road)); await arrived(page, road);
    const report = await vertexReport(page, road);
    expect(report.vertices).toBeGreaterThan(100);
    expect(report.outside, JSON.stringify(report)).toBe(0);
    await page.screenshot({ path: info.outputPath(`whole-${road.id.slice(0, 8)}.png`) });
  });
}

test('arrival: fit, then a 700 ms draw-in with the ribbon in sync', async ({ page }) => {
  await setup(page); await page.goto('/');
  await page.getByRole('button', { name: 'Lookout Mountain Road, Technical' }).click();
  await arrived(page, lookout);
  const arrivals = await page.evaluate(() => window.arrivals.map(a => a.value));
  expect(arrivals.slice(-3)).toEqual(['fitting', 'drawing', 'ready']);
  const times = await page.evaluate(() => window.arrivals.slice(-2).map(a => a.at));
  expect(times[1] - times[0]).toBeGreaterThan(650); expect(times[1] - times[0]).toBeLessThan(1100);
});

test('reduced motion shows the end state instantly', async ({ page }, info) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await setup(page); await page.goto('/');
  await page.getByRole('button', { name: 'Lookout Mountain Road, Technical' }).click();
  await arrived(page, lookout);
  const arrivals = await page.evaluate(() => window.arrivals.map(a => a.value));
  expect(arrivals).not.toContain('fitting'); expect(arrivals).not.toContain('drawing');
  expect(await page.locator('.browse-card-current .browse-ribbon-paint').evaluate(el => getComputedStyle(el).clipPath)).toBe('none');
  expect((await vertexReport(page, lookout)).outside).toBe(0);
  await page.screenshot({ path: info.outputPath('reduced-motion.png') });
});

test('stale links use the nearest same-name hint (A1 ruling)', async ({ page }, info) => {
  await setup(page);
  await page.goto('/road/retired-section?name=Lookout%20Mountain%20Road&center=-105.24,39.73');
  await expect(shell(page)).toHaveAttribute('data-detail-status', 'missing');
  await expect(page.getByRole('heading', { name: 'Road not found' })).toBeVisible();
  await page.screenshot({ path: info.outputPath('stale-hint.png') });
  await page.getByRole('button', { name: /Lookout Mountain Road.*Jefferson Co\., CO/ }).click();
  await arrived(page, lookout);
  expect(new URL(page.url()).pathname).toBe(path(lookout));
  await page.goto('/road/retired-section');
  await expect(page.getByText("This road isn't in Serpe's current road data.")).toBeVisible();
  await page.getByRole('button', { name: 'Back to roads' }).click();
  await expect(page.getByRole('heading', { name: '24 roads in view' })).toBeVisible();
});
