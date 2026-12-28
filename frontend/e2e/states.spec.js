import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';
// State filter (state-filter slice 02; design ruling design/state-filter/README.md at 15bac31).
// Real /api payloads (all Colorado roads); the stub filters them by state and by the requested box, as the API does.
const list = JSON.parse(readFileSync('e2e/fixtures/f3/golden-z10.json', 'utf8'));
const coverage = { available: true, type: 'FeatureCollection', features: [{ type: 'Feature', properties: { name: 'US' },
  geometry: { type: 'Polygon', coordinates: [[[-125, 24], [-66, 24], [-66, 50], [-125, 50], [-125, 24]]] } }] };
const COLORADO = { label: [-105.548, 38.998] };

async function setup(page, { statesAvailable = true } = {}) {
  const requests = [];
  await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (ok, fail) => fail({ code: 1 }); });
  await page.route('**/api/coverage', route => route.fulfill({ json: { ...coverage, ...(statesAvailable ? { states_available: true } : {}) } }));
  await page.route('**/api/roads?*', route => {
    const url = new URL(route.request().url()), params = Object.fromEntries(url.searchParams);
    requests.push(params);
    const [w, s, e, n] = params.bbox.split(',').map(Number), state = params.state;
    const roads = list.roads.filter(road => (!state || road.states.includes(state))
      && road.center[0] >= w && road.center[0] <= e && road.center[1] >= s && road.center[1] <= n);
    return route.fulfill({ json: { ...list, roads: params.count_only === '1' ? [] : roads, count: roads.length, truncated: false, count_exact: true } });
  });
  await page.route('**/api/search?*', route => route.fulfill({ json: { roads: [], places_available: true,
    places: [{ id: 'moab', label: 'Moab, Utah', center: [-109.55, 38.57] }, { id: 'boulder', label: 'Boulder, Colorado', center: [-105.27, 40.01] }] } }));
  await page.goto('/');
  await expect(page.locator('.browse-shell')).toHaveAttribute('aria-busy', 'false', { timeout: 15000 });
  return requests;
}
const shell = page => page.locator('.browse-shell');
const camera = page => page.evaluate(() => { const map = window.__serpeMap, c = map.getCenter(); return { lat: c.lat, lon: c.lng, zoom: map.getZoom() }; });
const openStates = async page => {
  await page.getByRole('button', { name: /^More filters/ }).click();
  await page.locator('.browse-state-open').click();
  await expect(page.getByRole('heading', { name: 'State', exact: true })).toBeVisible();
};
const row = (page, name) => page.locator('.browse-state-list > .browse-state-row').filter({ has: page.locator('.browse-state-name', { hasText: new RegExp(`^${name}$`) }) }).last();
const lastRoads = requests => requests.filter(r => r.count_only !== '1').at(-1);
const settled = async (page, requests, test) => expect.poll(() => { const r = lastRoads(requests); return r && test(r); }, { timeout: 8000 }).toBe(true);

test('no state filter anywhere while the API can\'t serve it (older API or a pre-013 publication)', async ({ page }) => {
  await setup(page, { statesAvailable: false });
  await page.getByRole('button', { name: /^More filters/ }).click();
  await expect(page.getByRole('heading', { name: 'More filters', exact: true })).toBeVisible();
  await expect(page.locator('.browse-state-open')).toHaveCount(0);
  await expect(page.getByText('Road type', { exact: true })).toBeVisible();
});

test('the State list: All states, A-Z with codes, and search by word start or postal code', async ({ page }) => {
  await setup(page);
  await page.getByRole('button', { name: /^More filters/ }).click();
  await expect(page.locator('.browse-filter-picker fieldset').first().locator('legend')).toHaveText('State'); // on top
  await expect(page.locator('.browse-state-open')).toContainText('All states');
  await page.locator('.browse-state-open').click();
  await expect(page.getByRole('searchbox', { name: 'Search states' })).not.toBeFocused(); // the keyboard doesn't cover the list
  await expect(page.locator('.browse-state-row[aria-current=true]')).toHaveText(/All states/);
  const az = page.locator('.browse-state-list > .browse-state-row');
  expect(await az.count()).toBeGreaterThanOrEqual(52); // All states + 51 (+ "On the map now")
  await expect(row(page, 'District of Columbia')).toContainText('DC');
  await page.getByRole('searchbox', { name: 'Search states' }).fill('ne');
  await expect(page.locator('.browse-state-name')).toHaveText(['Nebraska', 'Nevada', 'New Hampshire', 'New Jersey', 'New Mexico', 'New York']);
  await page.getByRole('searchbox', { name: 'Search states' }).fill('wy');
  await expect(page.locator('.browse-state-name')).toHaveText(['Wyoming']);
  await page.getByRole('searchbox', { name: 'Search states' }).fill('carolina');
  await expect(page.locator('.browse-state-name')).toHaveText(['North Carolina', 'South Carolina']);
  await page.getByRole('searchbox', { name: 'Search states' }).fill('zz');
  await expect(page.getByText('No state matches “zz”.')).toBeVisible();
  await page.getByRole('button', { name: 'More filters' }).last().click(); // ‹ More filters
  await expect(page.getByRole('heading', { name: 'More filters', exact: true })).toBeVisible();
});

test('"On the map now" lists the states covering the view, largest share first', async ({ page }) => {
  await setup(page);
  await page.evaluate(() => { window.__serpeMap.setView([38.3, -109.3], 8, { animate: false }); }); // mostly Utah, some Colorado
  await openStates(page);
  await expect(page.getByRole('heading', { name: 'On the map now' })).toBeVisible();
  const names = await page.locator('.browse-state-list').evaluate(list => {
    const out = []; let on = false;
    for (const el of list.children) { if (el.tagName === 'H3') { on = el.textContent === 'On the map now'; continue; } if (on) out.push(el.querySelector('.browse-state-name').textContent); }
    return out;
  });
  // The view is mostly Utah with some Colorado; at some sizes a corner of a third state shows too.
  expect(names[0]).toBe('Utah'); expect(names).toContain('Colorado'); expect(names.length).toBeLessThanOrEqual(3);
  expect(names.every(name => ['Utah', 'Colorado', 'Arizona', 'New Mexico', 'Wyoming'].includes(name))).toBe(true);
});

test('picking a state applies at once with the sheet\'s other changes, snaps to its centre and shows the chip', async ({ page }, info) => {
  const requests = await setup(page);
  await page.getByRole('button', { name: /^More filters/ }).click();
  await page.getByRole('switch', { name: /Two lanes or more/ }).check();
  await page.locator('.browse-state-open').click();
  await row(page, 'Colorado').click();
  await expect(page.locator('.browse-filter-picker')).toHaveCount(0); // closed: no "Show roads" step
  await expect(shell(page)).toHaveAttribute('data-state', 'CO');
  await settled(page, requests, r => r.state === 'CO' && r.lanes_2plus === '1');
  await expect(page.getByRole('button', { name: /^More filters, 2 changed/ })).toBeVisible(); // state counts once in the badge
  const chip = page.locator('.browse-chip-state');
  await expect(chip).toContainText('Colorado');
  const saved = await page.locator('.browse-chip-saved').boundingBox(), box = await chip.boundingBox();
  expect(box.x).toBeGreaterThan(saved.x); // right after Saved
  await page.waitForTimeout(900);
  const cam = await camera(page);
  expect(cam.zoom).toBeGreaterThanOrEqual(5); expect(cam.zoom).toBeLessThanOrEqual(10);
  if (info.project.name !== 'desktop') {
    await expect(shell(page)).toHaveAttribute('data-detent', 'half');
    expect(cam.zoom).toBeGreaterThan(5.5); expect(cam.zoom).toBeLessThan(6.6); // ruling: Colorado lands at about zoom 6 on phones
  }
  // The state's centre sits mid-way between the chip row and the sheet (map centre shifted to that band).
  const point = await page.evaluate(([lon, lat]) => { const p = window.__serpeMap.latLngToContainerPoint([lat, lon]); return { x: p.x, y: p.y }; }, COLORADO.label);
  const chips = await page.locator('.browse-chips').boundingBox(), size = await page.evaluate(() => window.__serpeMap.getSize());
  const bottom = info.project.name === 'desktop' ? 0 : Math.round(page.viewportSize().height * .45);
  expect(Math.abs(point.y - (chips.y + chips.height + size.y - bottom) / 2)).toBeLessThan(3);
  expect(Math.abs(point.x - size.x / 2)).toBeLessThan(3);
});

test('the chip: its name opens the State list, ✕ clears the filter without moving the map', async ({ page }) => {
  const requests = await setup(page);
  await openStates(page); await row(page, 'Colorado').click();
  await settled(page, requests, r => r.state === 'CO');
  await page.waitForTimeout(900);
  await page.getByRole('button', { name: 'State: Colorado. Change state' }).click();
  await expect(page.getByRole('heading', { name: 'State', exact: true })).toBeVisible();
  await expect(page.locator('.browse-state-row[aria-current=true]').first()).toContainText('Colorado');
  await page.keyboard.press('Escape');
  const before = await camera(page);
  const clear = page.getByRole('button', { name: 'Clear state filter (Colorado)' });
  const tap = await clear.evaluate(button => { const r = button.getBoundingClientRect(), s = getComputedStyle(button, '::before'); return { w: parseFloat(s.width), h: parseFloat(s.height), visual: r.width }; });
  expect(tap.w).toBeGreaterThanOrEqual(44); expect(tap.h).toBeGreaterThanOrEqual(44); // 28 px circle in a 44 px tap area
  await clear.click();
  await expect(page.locator('.browse-chip-state')).toHaveCount(0);
  await settled(page, requests, r => !('state' in r));
  await expect(page.getByRole('button', { name: /^More filters$/ })).toBeVisible(); // no badge
  expect(await camera(page)).toEqual(before);
});

test('"All states" clears the filter and leaves the map where it is', async ({ page }) => {
  const requests = await setup(page);
  await openStates(page); await row(page, 'Colorado').click();
  await settled(page, requests, r => r.state === 'CO'); await page.waitForTimeout(900);
  const before = await camera(page);
  await openStates(page); await page.locator('.browse-state-list > .browse-state-row').first().click();
  await settled(page, requests, r => !('state' in r));
  expect(await camera(page)).toEqual(before);
});

test('panned away from the state: "No Colorado roads here", Back to Colorado and Show all states', async ({ page }) => {
  const requests = await setup(page);
  await openStates(page); await row(page, 'Colorado').click();
  await settled(page, requests, r => r.state === 'CO'); await page.waitForTimeout(900);
  const home = await camera(page);
  await page.evaluate(() => { window.__serpeMap.setView([38.75, -110.9], 9, { animate: false }); }); // Utah, no part of Colorado in view
  await expect(page.getByRole('heading', { name: 'No Colorado roads here' })).toBeVisible();
  await expect(page.getByText("You're outside Colorado, and the state filter is on.")).toBeVisible();
  await page.getByRole('button', { name: 'Back to Colorado' }).click();
  await page.waitForTimeout(900);
  const back = await camera(page);
  expect(Math.abs(back.lat - home.lat) + Math.abs(back.lon - home.lon)).toBeLessThan(.01); expect(back.zoom).toBeCloseTo(home.zoom, 5);
  await page.evaluate(() => { window.__serpeMap.setView([38.75, -110.9], 9, { animate: false }); });
  await page.getByRole('button', { name: 'Show all states' }).click();
  await expect(page.locator('.browse-chip-state')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'No Colorado roads here' })).toHaveCount(0);
  const here = await camera(page);
  expect(here.lon).toBeCloseTo(-110.9, 1); // the map stays where it is
});

test('inside the state but filtered out: the usual empty state, not the panned-away one', async ({ page }) => {
  const requests = await setup(page);
  await openStates(page); await row(page, 'Colorado').click();
  await settled(page, requests, r => r.state === 'CO'); await page.waitForTimeout(900);
  await page.evaluate(() => { window.__serpeMap.setView([37.5, -103.0], 10, { animate: false }); }); // SE Colorado: no fixture roads
  await expect(page.getByRole('heading', { name: 'No roads in this view' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'No Colorado roads here' })).toHaveCount(0);
});

test('a place search outside the picked state clears the filter; one inside keeps it', async ({ page }) => {
  const requests = await setup(page);
  await openStates(page); await row(page, 'Colorado').click();
  await settled(page, requests, r => r.state === 'CO'); await page.waitForTimeout(900);
  const search = page.getByRole('searchbox', { name: 'Search places or roads' });
  await search.click(); await search.fill('boulder');
  await page.locator('.browse-search-place', { hasText: 'Boulder, Colorado' }).click();
  await expect(shell(page)).toHaveAttribute('data-state', 'CO');
  await search.click(); await search.fill('moab');
  await page.locator('.browse-search-place', { hasText: 'Moab, Utah' }).click();
  await expect(shell(page)).toHaveAttribute('data-state', '');
  await expect(page.getByText('Showing all states.')).toBeVisible();
});

test('Saved mode ignores the state filter: the chip hides and returns with browse', async ({ page }) => {
  const requests = await setup(page);
  await openStates(page); await row(page, 'Colorado').click();
  await settled(page, requests, r => r.state === 'CO'); await page.waitForTimeout(900);
  await page.locator('.browse-chip-saved').click();
  await expect(shell(page)).toHaveAttribute('data-saved-mode', 'true');
  await expect(page.locator('.browse-chip-state')).toHaveCount(0);
  await page.locator('.browse-chip-saved').click();
  await expect(page.locator('.browse-chip-state')).toContainText('Colorado');
});

test('basemap: solid state lines from the minimum zoom, the picked state\'s green outline and outside wash', async ({ page }) => {
  await setup(page);
  await page.waitForFunction(() => window.__serpeGl?.getLayer('serpe-state-lines'), null, { timeout: 20000 });
  const lines = await page.evaluate(() => {
    const gl = window.__serpeGl, layer = gl.getLayer('serpe-state-lines'), order = gl.getStyle().layers.map(l => l.id);
    return { color: gl.getPaintProperty('serpe-state-lines', 'line-color'), dash: gl.getPaintProperty('serpe-state-lines', 'line-dasharray') ?? null,
      minzoom: layer.minzoom, filter: JSON.stringify(gl.getFilter('serpe-state-lines')), boundary3: JSON.stringify(gl.getFilter('boundary_3')),
      beforeSymbols: order.indexOf('serpe-state-lines') < order.indexOf(gl.getStyle().layers.find(l => l.type === 'symbol').id) };
  });
  expect(lines).toMatchObject({ color: '#8C877E', dash: null, beforeSymbols: true });
  expect(lines.minzoom ?? 0).toBe(0);
  expect(lines.filter).toContain('"admin_level"],4]');
  expect(lines.boundary3).toContain('"admin_level"],5]'); // county lines only in positron's dotted layer
  await openStates(page); await row(page, 'Colorado').click();
  await page.waitForFunction(() => window.__serpeGl.getLayer('serpe-state-selected') && window.__serpeGl.getLayer('serpe-state-wash'));
  const emphasis = await page.evaluate(() => {
    const gl = window.__serpeGl, order = gl.getStyle().layers.map(l => l.id);
    return { outline: gl.getPaintProperty('serpe-state-selected', 'line-color'), opacity: gl.getPaintProperty('serpe-state-selected', 'line-opacity'),
      wash: gl.getPaintProperty('serpe-state-wash', 'fill-opacity'), washUnderLines: order.indexOf('serpe-state-wash') < order.indexOf('serpe-state-lines') };
  });
  expect(emphasis).toEqual({ outline: '#14532D', opacity: .7, wash: .07, washUnderLines: true });
  await page.getByRole('button', { name: 'Clear state filter (Colorado)' }).click();
  await page.waitForFunction(() => !window.__serpeGl.getLayer('serpe-state-selected') && !window.__serpeGl.getLayer('serpe-state-wash'));
});
