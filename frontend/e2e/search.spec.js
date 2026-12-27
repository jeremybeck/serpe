// F5 search and filters: S1–S5, S7 and split-road grouping. Road search results are
// real /api/search payloads from the capped full-US DB; places (the geocoder) are stubbed.
import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';
const fixture = path => JSON.parse(readFileSync(`e2e/fixtures/${path}.json`, 'utf8')); // run from frontend/
const list = fixture('f3/golden-z10');
const DETAILS = Object.fromEntries(['f3/lookout', 'f3/trail-ridge-1', 'f3/trail-ridge-2', 'f3/million-dollar'].map(f => fixture(f)).map(r => [r.id, r]));
const SEARCH = { trail: fixture('f5/search-trail-ridge'), million: fixture('f5/search-million-dollar') };
const OURAY = { id: 'whosonfirst:locality:ouray', label: 'Ouray, CO, USA', center: [-107.6714, 38.0228], bbox: [-107.69, 38.01, -107.65, 38.04] };
const coverage = { available: true, type: 'FeatureCollection', features: [{ type: 'Feature', properties: { name: 'US' },
  geometry: { type: 'Polygon', coordinates: [[[-125, 24], [-66, 24], [-66, 50], [-125, 50], [-125, 24]]] } }] };

/** The list server applies the filters it can see, so drawn/listed roads reflect the request. */
async function setup(page, { location = 'denied', empty = false } = {}) {
  await page.addInitScript(mode => {
    navigator.geolocation.getCurrentPosition = (ok, fail) => mode === 'near' ? ok({ coords: { latitude: 39.78, longitude: -105.35 } }) : fail({ code: 1 });
  }, location);
  const requests = [];
  await page.route('**/api/coverage', route => route.fulfill({ json: coverage }));
  await page.route('**/api/roads?*', route => {
    const q = new URL(route.request().url()).searchParams; requests.push(Object.fromEntries(q));
    const minStep = Number(q.get('min_step') ?? 2), minLen = Number(q.get('min_len_mi') ?? 5), paved = q.get('paved_only') !== '0';
    let roads = list.roads.filter(r => r.label_step >= minStep && r.length_mi >= minLen && (!paved || ['paved', 'mostly_paved'].includes(r.surface_class)));
    if (empty && minLen >= 20) return route.fulfill({ json: { roads: [], count: 0, count_exact: true, truncated: false,
      suggestion: { filter: 'min_len_mi', value: 2, count: 7, label: '2 mi or longer' } } });
    if (q.get('count_only') === '1') return route.fulfill({ json: { roads: [], count: roads.length, count_exact: true, truncated: false } });
    return route.fulfill({ json: { roads, count: roads.length, count_exact: true, truncated: false, suggestion: null } });
  });
  await page.route('**/api/roads/*', route => {
    const id = decodeURIComponent(new URL(route.request().url()).pathname.split('/').pop());
    return DETAILS[id] ? route.fulfill({ json: DETAILS[id] }) : route.fulfill({ status: 404, json: { error: 'road_not_found', hint: null } });
  });
  await page.route('**/api/search?*', route => {
    const q = new URL(route.request().url()).searchParams.get('q').toLowerCase();
    if (q.includes('trail')) return route.fulfill({ json: { ...SEARCH.trail, places: [], places_available: true } });
    if (q.includes('million')) return route.fulfill({ json: { ...SEARCH.million, places: [], places_available: true } });
    if (q.includes('ouray')) return route.fulfill({ json: { roads: [], places: [OURAY], places_available: true } });
    return route.fulfill({ json: { roads: [], places: [], places_available: true } });
  });
  await page.goto('/');
  await expect(page.locator('.browse-shell')).toHaveAttribute('aria-busy', 'false');
  return requests;
}
const shell = page => page.locator('.browse-shell');
const last = requests => requests.filter(r => r.count_only !== '1').at(-1);
async function arrived(page, id) { await expect(shell(page)).toHaveAttribute('data-arrived', id, { timeout: 10000 }); }
async function choose(page, chip, option) {
  await page.getByRole('button', { name: chip }).click();
  await page.getByRole('radio', { name: option, exact: true }).check();
  await page.getByRole('button', { name: /^Show / }).click();
}

test('S1 a place result flies the map there and the list follows that view (geocoder stubbed)', async ({ page }, info) => {
  const requests = await setup(page);
  await page.getByRole('searchbox', { name: 'Search places or roads' }).fill('Ouray, CO');
  const place = page.getByRole('button', { name: 'Ouray, CO, USA' });
  await expect(place).toBeVisible();
  // Places lead when no road name or ref matches exactly.
  await expect(page.locator('.browse-search-results h2').first()).toHaveText('Places');
  await page.screenshot({ path: info.outputPath('search-place.png') });
  await place.click();
  await expect.poll(() => page.evaluate(() => { const c = window.__serpeMap.getCenter(); return [c.lng, c.lat]; }), { timeout: 10000 })
    .toEqual([expect.closeTo(-107.67, 1), expect.closeTo(38.025, 1)]);
  await expect.poll(() => { const r = last(requests); if (!r) return false; const [w, s, e, n] = r.bbox.split(',').map(Number);
    return w < OURAY.center[0] && e > OURAY.center[0] && s < OURAY.center[1] && n > OURAY.center[1]; }, { timeout: 10000 }).toBe(true);
  await expect(page.getByRole('region', { name: 'Search results' })).toHaveCount(0);
});

test('S2 a road result opens its detail and the map shows the whole road', async ({ page }) => {
  await setup(page);
  await page.getByRole('searchbox', { name: 'Search places or roads' }).fill('Million Dollar Highway');
  const first = SEARCH.million.roads[0];
  expect(first.sections).toHaveLength(1);
  await page.getByRole('button', { name: /Million Dollar Highway/ }).first().click();
  await arrived(page, first.sections[0].id);
  await expect(page.locator('.browse-card-current h1')).toHaveText('Million Dollar Highway');
  const outside = await page.evaluate(coords => {
    const map = window.__serpeMap, box = map.getContainer().getBoundingClientRect(), top = (document.querySelector('.serpe-top-row') || document.querySelector('.browse-readout-band')).getBoundingClientRect().bottom;
    const bottom = document.querySelector('.browse-sheet')?.getBoundingClientRect().top ?? box.bottom;
    return coords.filter(([lon, lat]) => { const p = map.latLngToContainerPoint([lat, lon]); return p.y + box.top < top || p.y + box.top > bottom || p.x < 0 || p.x > box.width; }).length;
  }, DETAILS[first.sections[0].id].geometry.coordinates);
  expect(outside).toBe(0);
});

test('a split road is one grouped result with its sections in road order; the second section opens', async ({ page }, info) => {
  await setup(page);
  await page.getByRole('searchbox', { name: 'Search places or roads' }).fill('Trail Ridge Road');
  const raw = SEARCH.trail.roads[0], shown = raw.sections.filter(section => section.length_mi >= 0.05); // v1 polish: no 0.0 mi rows
  expect(shown.length).toBeLessThan(raw.sections.length);
  const group = { ...raw, sections: shown };
  const result = page.getByRole('listitem', { name: `Trail Ridge Road, ${group.sections.length} sections` });
  await expect(result).toBeVisible();
  const sections = result.locator('.browse-search-section');
  await expect(sections).toHaveCount(group.sections.length);
  await expect(sections.filter({ hasText: /^.*0\.0 mi$/ })).toHaveCount(0);
  // v1 polish (F5 QA N4): the panel is opaque and the chips don't show through it.
  await expect(page.locator('.browse-chips')).toBeHidden();
  expect(await page.locator('.browse-search-results').evaluate(el => getComputedStyle(el).backgroundColor)).toBe('rgb(255, 255, 255)');
  await expect(sections.nth(0)).toContainText('US-34 · Larimer Co., CO');
  await expect(sections.nth(1)).toContainText('· Grand Co., CO');
  await page.screenshot({ path: info.outputPath('search-split.png') });
  await sections.nth(1).click();
  await arrived(page, group.sections[1].id);
  await expect(page.locator('.browse-card-current .browse-detail-sub')).toHaveText('US-34 · Grand Co., CO');
});

test('S3 sensible defaults: Paved on, Flowing+; Any twistiness shows Relaxed roads', async ({ page }) => {
  const requests = await setup(page);
  await expect(page.getByRole('button', { name: 'Paved ✓' })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('button', { name: 'Choose twistiness' })).toHaveText('Flowing+ ⌄');
  expect(last(requests)).toMatchObject({ paved_only: '1', min_step: '2', min_len_mi: '5' });
  await expect(page.getByRole('button', { name: 'More filters', exact: true })).toBeVisible(); // no badge at defaults (ruling 6499101)
  await expect(page.locator('.browse-filter-button b')).toHaveCount(0);
  await choose(page, 'Choose twistiness', 'Any twistiness');
  await expect.poll(() => last(requests).min_step).toBe('1');
  await expect(page.getByRole('button', { name: 'Choose twistiness' })).toHaveText('Any twistiness ⌄');
});

test('S4 Very twisty+ and 10 mi+: only roads meeting both are drawn and listed; the badge counts them', async ({ page }, info) => {
  const requests = await setup(page);
  await choose(page, 'Choose twistiness', 'Very twisty+');
  await choose(page, 'Choose minimum length', '10 miles or longer');
  await expect.poll(() => last(requests)).toMatchObject({ min_step: '4', min_len_mi: '10' });
  const expected = list.roads.filter(r => r.label_step >= 4 && r.length_mi >= 10 && ['paved', 'mostly_paved'].includes(r.surface_class));
  await expect(page.locator('.browse-road-row[data-road-id]')).toHaveCount(expected.length);
  for (const row of await page.locator('.browse-road-row[data-road-id]').all()) expect(Number(await row.getAttribute('data-step'))).toBeGreaterThanOrEqual(4);
  await expect(shell(page)).toHaveAttribute('data-road-count', String(expected.length)); // drawn = listed
  await expect(page.getByRole('button', { name: 'More filters, 2 changed' })).toBeVisible(); // ruling: S4 reads 2
  await page.screenshot({ path: info.outputPath('filters-s4.png') });
});

test('More sheet: road type, lanes 2+ and hide urban, with a live count and the badge', async ({ page }, info) => {
  const requests = await setup(page);
  await page.getByRole('button', { name: /More filters/ }).click();
  await page.getByRole('radio', { name: 'County roads' }).check();
  await page.getByRole('switch', { name: /Two lanes or more/ }).check();
  await page.getByRole('switch', { name: /Hide urban roads/ }).check();
  await expect(page.getByRole('button', { name: /^Show \d+ roads?$/ })).toBeVisible();
  const counted = requests.filter(r => r.count_only === '1').at(-1);
  expect(counted).toMatchObject({ road_type: 'tertiary,unclassified', lanes_2plus: '1' });
  await page.screenshot({ path: info.outputPath('more-sheet.png') });
  await page.getByRole('button', { name: /^Show \d+ roads?$/ }).click();
  await expect.poll(() => last(requests)).toMatchObject({ road_type: 'tertiary,unclassified', lanes_2plus: '1' });
  await expect(page.getByRole('button', { name: 'More filters, 2 changed' })).toBeVisible(); // County + lanes; Hide urban is a no-op with County
});

test('S5 no roads match: the message and a single one-tap fix', async ({ page }, info) => {
  const requests = await setup(page, { empty: true });
  await choose(page, 'Choose minimum length', '20 miles or longer');
  await expect(page.getByRole('heading', { name: 'No roads match these filters' })).toBeVisible();
  const fix = page.getByRole('button', { name: '2 mi or longer · show 7 roads' });
  await expect(fix).toBeVisible();
  await page.screenshot({ path: info.outputPath('no-match.png') });
  await fix.click();
  await expect.poll(() => last(requests).min_len_mi).toBe('2');
  await expect(page.getByRole('button', { name: 'Choose minimum length' })).toHaveText('2 mi+ ⌄');
});

test('S7 location denied: Drive time is locked and explains; with location it filters by drive time', async ({ page }) => {
  await setup(page);
  const locked = page.getByRole('button', { name: 'Drive time needs your location' });
  await expect(locked).toHaveAttribute('data-locked', 'true');
  await locked.click();
  await expect(page.getByRole('status').filter({ hasText: 'Allow location for this site' })).toBeVisible();
  // Everything else works without location.
  await expect(page.getByRole('button', { name: 'Paved ✓' })).toBeEnabled();
});

test('drive time from me: with location, 1 h sends max_away_min and the origin', async ({ page }) => {
  const requests = await setup(page, { location: 'near' });
  await choose(page, 'Choose drive time', 'Within 1 h');
  await expect.poll(() => last(requests)).toMatchObject({ max_away_min: '60', origin: '-105.35,39.78' });
  await expect(page.getByRole('button', { name: 'Choose drive time' })).toHaveText('≤ 1 h ⌄');
});

test('S5 on a cold cache: a suggestion without a count still offers its one-tap fix', async ({ page }) => {
  const requests = await setup(page);
  await page.unroute('**/api/roads?*');
  await page.route('**/api/roads?*', route => {
    const q = new URL(route.request().url()).searchParams; requests.push(Object.fromEntries(q));
    if (q.get('min_step') === '5') return route.fulfill({ json: { roads: [], count: 0, count_exact: true, truncated: false,
      suggestion: { filter: 'min_step', value: 1, count: null, label: 'Any twistiness' } } });
    return route.fulfill({ json: { roads: list.roads, count: list.roads.length, count_exact: true, truncated: false, suggestion: null } });
  });
  await choose(page, 'Choose twistiness', 'Technical');
  await expect(page.getByRole('heading', { name: 'No roads match these filters' })).toBeVisible();
  await page.getByRole('button', { name: 'Any twistiness', exact: true }).click();
  await expect.poll(() => last(requests).min_step).toBe('1');
});
