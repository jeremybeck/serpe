import { test, expect } from '@playwright/test';
import { readFileSync, mkdirSync } from 'node:fs';
import { WITHOUT_CLIENT } from '../playwright.accounts.config.mjs';

// A04 (accounts-v1 slice 04): sign-in, Saved roads, account menu and /privacy, built to
// design/accounts/README.md @ 8f4f2cc. Google Identity Services is a stub (no Client ID exists yet),
// the account API is a stateful fake with the contract and CSRF rule of docs/accounts-api.md, and
// browse serves the real captured /api payloads.
const fixture = name => JSON.parse(readFileSync(`e2e/fixtures/f3/${name}.json`, 'utf8'));
const list = fixture('golden-z10'), lookout = fixture('lookout'), million = fixture('million-dollar'), trail = fixture('trail-ridge-1');
const DETAILS = Object.fromEntries([lookout, million, trail].map(road => [road.id, road]));
const coverage = { available: true, type: 'FeatureCollection', features: [{ type: 'Feature', properties: { name: 'US' },
  geometry: { type: 'Polygon', coordinates: [[[-125, 24], [-66, 24], [-66, 50], [-125, 50], [-125, 24]]] } }] };
const SHOTS = process.env.A04_SHOTS; // directory for the ruling-comparison screenshots
const CSRF = 'c'.repeat(64);
const ALEX = { email: 'alex.rivera@example.com', name: 'Alex Rivera', picture: null };
const device = (road, saved_at) => ({ id: road.id, name: road.title, subtitle: road.subtitle, center: road.center, path: `/road/${road.id}`, saved_at });
const GONE = { id: 'gone-road-1', name: 'Old Pass Road', subtitle: 'CR-1 · Nowhere Co., CO', center: [-106, 39], saved_at: '2026-03-01T00:00:00.000Z' };

// The GIS script, stubbed: records initialize/renderButton/prompt/revoke/disableAutoSelect.
const GIS_STUB = `window.google = { accounts: { id: {
  initialize(config) { window.__gis = Object.assign(window.__gis || { revoked: [], rendered: [], prompted: 0, disabled: 0 }, { config }); },
  renderButton(el, options) { window.__gis.rendered.push(options); el.innerHTML = '';
    const b = document.createElement('button'); b.type = 'button'; b.className = 'gis-stub'; b.textContent = 'Sign in with Google';
    b.onclick = () => window.__gis.config.callback({ credential: 'stub-credential' }); el.appendChild(b); },
  prompt() { window.__gis.prompted += 1; },
  revoke(hint, done) { window.__gis.revoked.push(hint); done && done({ successful: true }); },
  disableAutoSelect() { window.__gis.disabled += 1; },
} } };`;

/** A stateful stand-in for backend/api/accounts.py (same JSON, same CSRF rule). */
function fakeAccounts({ signedIn = false, saved = [] } = {}) {
  const state = { signedIn, saved: [...saved], log: [], fail: {} };
  const json = (route, status, body) => route.fulfill({ status, json: body, headers: { 'Cache-Control': 'no-store' } });
  const sorted = () => [...state.saved].sort((a, b) => b.saved_at.localeCompare(a.saved_at));
  state.handle = async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname.replace(/^\/api/, ''), method = request.method();
    const body = request.postDataJSON?.() ?? null;
    state.log.push({ method, path, body, csrf: request.headers()['x-csrf-token'] || null });
    const key = `${method} ${path.startsWith('/me/saved/') ? '/me/saved/:id' : path}`;
    if (state.delay?.[key]) { const ms = state.delay[key]; delete state.delay[key]; state.inFlight = key; await new Promise(r => setTimeout(r, ms)); state.inFlight = null; }
    if (state.fail[key]) { state.fail[key] -= 1; return json(route, 500, { error: 'boom' }); }
    if (method === 'POST' && path === '/auth/google') {
      if (body?.credential !== 'stub-credential') return json(route, 401, { error: 'Google sign-in failed' });
      state.signedIn = true; return json(route, 200, { user: ALEX, csrf_token: CSRF });
    }
    if (!state.signedIn) return path === '/auth/logout' ? route.fulfill({ status: 204 }) : json(route, 401, { error: 'Sign in required' });
    if (method !== 'GET' && request.headers()['x-csrf-token'] !== CSRF) return json(route, 403, { error: 'CSRF check failed' });
    if (method === 'GET' && path === '/me') return json(route, 200, { user: ALEX, saved_count: state.saved.length, csrf_token: CSRF });
    if (method === 'POST' && path === '/auth/logout') { state.signedIn = false; return route.fulfill({ status: 204 }); }
    if (method === 'DELETE' && path === '/me') { state.signedIn = false; state.saved = []; state.deleted = true; return route.fulfill({ status: 204 }); }
    if (method === 'GET' && path === '/me/saved') return json(route, 200, { roads: sorted() });
    if (method === 'POST' && path === '/me/saved:merge') {
      let added = 0;
      for (const road of body.roads) {
        const at = road.saved_at || new Date().toISOString(), seen = state.saved.find(item => item.id === road.id);
        if (!seen) { added += 1; state.saved.push({ id: road.id, name: road.name ?? null, subtitle: road.subtitle ?? null, center: road.center ?? null, saved_at: at }); }
        else if (at < seen.saved_at) seen.saved_at = at;
      }
      return json(route, 200, { added, roads: sorted() });
    }
    const id = decodeURIComponent(path.slice('/me/saved/'.length));
    if (method === 'PUT') {
      const seen = state.saved.find(item => item.id === id);
      const road = seen ? Object.assign(seen, { name: body.name ?? seen.name }) : { id, name: body.name, subtitle: body.subtitle, center: body.center, saved_at: new Date().toISOString() };
      if (!seen) state.saved.push(road);
      return json(route, seen ? 200 : 201, { road });
    }
    if (method === 'DELETE') { state.saved = state.saved.filter(item => item.id !== id); return route.fulfill({ status: 204 }); }
    return json(route, 404, { error: 'not found' });
  };
  return state;
}

async function setup(page, { accounts = fakeAccounts(), deviceSaves = null, flags = {} } = {}) {
  await page.addInitScript(({ deviceSaves, flags }) => {
    navigator.geolocation.getCurrentPosition = (ok, fail) => fail({ code: 1 });
    if (!sessionStorage.getItem('a04-seeded')) {
      sessionStorage.setItem('a04-seeded', '1');
      if (deviceSaves) localStorage.setItem('serpe.savedRoads.v1', JSON.stringify(deviceSaves));
      for (const [key, value] of Object.entries(flags)) localStorage.setItem(key, value);
    }
  }, { deviceSaves, flags });
  await page.route('https://accounts.google.com/gsi/client', route => route.fulfill({ contentType: 'text/javascript', body: GIS_STUB }));
  await page.route('**/api/coverage', route => route.fulfill({ json: coverage }));
  await page.route('**/api/roads?*', route => route.fulfill({ json: list }));
  await page.route('**/api/roads/*', route => {
    const url = new URL(route.request().url()), id = decodeURIComponent(url.pathname.split('/').pop());
    return DETAILS[id] ? route.fulfill({ json: DETAILS[id] }) : route.fulfill({ status: 404, json: { error: 'road_not_found', hint: null, reason: 'nearest_same_name_match' } });
  });
  await page.route(/\/api\/(auth|me)(\/|:|$|\?)/, accounts.handle);
  return accounts;
}

const shell = page => page.locator('.browse-shell');
const toast = page => page.locator('.account-toast');
const deviceList = page => page.evaluate(() => JSON.parse(localStorage.getItem('serpe.savedRoads.v1') || '[]'));
const phone = info => info.project.name !== 'desktop';
async function shot(page, info, name) {
  if (!SHOTS || !phone(info)) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.waitForTimeout(450);
  await page.screenshot({ path: `${SHOTS}/${name}-${info.project.name}.png` });
}
async function openRoad(page, road) {
  await page.goto(`/road/${road.id}`);
  await expect(shell(page)).toHaveAttribute('data-detail-status', 'ready', { timeout: 15000 });
}
const heart = page => page.locator('.browse-detail-actions').getByRole('button', { name: /^(Save road|Remove from saved roads)$/ });

test('signed out: the heart saves on this phone; the first save offers sign-in once; Undo restores', async ({ page }, info) => {
  await setup(page);
  await openRoad(page, lookout);
  await expect(shell(page)).toHaveAttribute('data-account', 'out');
  await heart(page).click();
  await expect(toast(page)).toContainText('Saved on this phone. Sign in to keep it on all your devices.');
  await expect(toast(page).getByRole('button', { name: 'Sign in' })).toBeVisible();
  await expect(toast(page)).toHaveAttribute('role', 'status');
  await shot(page, info, 'first-save');
  expect(await deviceList(page)).toEqual([expect.objectContaining({ id: lookout.id, name: lookout.title, center: lookout.center })]);
  await expect(heart(page)).toHaveAttribute('aria-pressed', 'true');
  // Unsave → Undo.
  await heart(page).click();
  await expect(toast(page)).toContainText('Removed from saved roads.');
  expect(await deviceList(page)).toEqual([]);
  await toast(page).getByRole('button', { name: 'Undo' }).click();
  expect(await deviceList(page)).toEqual([expect.objectContaining({ id: lookout.id })]);
  await expect(heart(page)).toHaveAttribute('aria-pressed', 'true');
  // The offer is once per device: the next save is plain.
  await openRoad(page, million);
  await heart(page).click();
  await expect(toast(page)).toHaveText('Saved on this phone.');
  // Like the search capsule, the account control is hidden while a road is open on a phone (S18), shown on desktop.
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toHaveCount(phone(info) ? 0 : 1);
});

test('Saved mode lists every saved road, fits the map, offers sign-in once, and greys a road gone from the data', async ({ page }, info) => {
  await setup(page, { deviceSaves: [device(lookout, '2026-05-01T00:00:00.000Z'), device(million, '2026-06-01T00:00:00.000Z'), GONE] });
  await page.goto('/');
  await expect(shell(page)).toHaveAttribute('data-account', 'out');
  await shot(page, info, 'browse');
  const chip = page.getByRole('button', { name: 'Saved', exact: true });
  await expect(chip).toHaveAttribute('aria-pressed', 'false');
  await chip.click();
  await expect(shell(page)).toHaveAttribute('data-saved-mode', 'true');
  await expect(chip).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('heading', { name: 'Saved roads · 3' })).toBeVisible();
  const rows = page.locator('.account-saved-list > li');
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toHaveAttribute('data-road-id', million.id);        // Recent: newest first
  await expect(rows.nth(0)).toHaveAttribute('data-status', 'ready', { timeout: 10000 });
  await expect(rows.nth(1)).toHaveAttribute('data-road-id', lookout.id);
  await expect(rows.nth(2)).toHaveAttribute('data-status', 'missing');
  await expect(rows.nth(2)).toContainText("No longer in Serpe's road data");
  await expect(rows.nth(2).getByRole('button', { name: /Remove Old Pass Road/ })).toBeVisible();
  // The map draws only the saved roads that still exist, ignoring the viewport list.
  await expect(shell(page)).toHaveAttribute('data-road-count', '2');
  // Prompt 2: the tinted card with Google's button (rendered by GIS, not drawn by Serpe).
  const card = page.locator('.account-card');
  await expect(card).toContainText('Saved on this phone only. Sign in to keep your saved roads on all your devices.');
  await expect(card.locator('.gis-stub')).toBeVisible();
  await shot(page, info, 'saved-device');
  // Sort: Twistiest puts the higher peak density first.
  await page.getByRole('button', { name: 'Sort saved roads' }).click();
  await page.getByRole('radio', { name: 'Name' }).check();
  await page.getByRole('button', { name: 'Apply sort' }).click();
  await expect(rows.nth(0)).toHaveAttribute('data-road-id', lookout.id);
  // ✕ collapses the card to a link at the end of the list.
  await card.getByRole('button', { name: 'Hide for now' }).click();
  await expect(card).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Sign in to sync' })).toBeVisible();
  // Remove the missing road; Undo is offered.
  await rows.nth(2).getByRole('button', { name: /Remove Old Pass Road/ }).click();
  await expect(toast(page)).toContainText('Removed from saved roads.');
  await expect(rows).toHaveCount(2);
  // Opening a saved road; Back returns to the Saved list.
  await rows.filter({ hasText: lookout.title }).locator('.browse-row-button').click();
  await expect(shell(page)).toHaveAttribute('data-selected', lookout.id);
  if (phone(info)) await expect(shell(page)).toHaveAttribute('data-detent', 'scrub');
  await page.getByRole('button', { name: /^Back to (road )?list$/ }).click();
  await expect(page.getByRole('heading', { name: 'Saved roads · 2' })).toBeVisible();
  // Chip off: browse again.
  await page.getByRole('button', { name: 'Saved', exact: true }).click();
  await expect(shell(page)).toHaveAttribute('data-saved-mode', 'false');
  await expect(page.getByRole('heading', { name: /roads? in view/ })).toBeVisible();
});

test('empty Saved list: the ruled empty state with sign-in', async ({ page }, info) => {
  await setup(page);
  await page.goto('/');
  await page.getByRole('button', { name: 'Saved', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'No saved roads yet' })).toBeVisible();
  await expect(page.getByText('Tap ♡ on any road to keep it here.')).toBeVisible();
  await expect(page.getByText('Saving on another device?')).toBeVisible();
  await expect(page.locator('.account-empty .gis-stub')).toBeVisible();
  await shot(page, info, 'saved-empty');
});

test('first sign-in merges device saves (cleaned, union, earliest date), clears the device copy, never uses One Tap', async ({ page }, info) => {
  const accounts = fakeAccounts({ saved: [{ ...device(lookout, '2026-07-01T00:00:00.000Z'), path: undefined }] });
  await setup(page, { accounts, deviceSaves: [
    device(lookout, '2026-02-01T00:00:00.000Z'),                     // also in the account: the earlier date wins
    device(million, '2026-04-01T00:00:00.000Z'),
    device(million, '2026-03-01T00:00:00.000Z'),                     // duplicate on the device: earlier kept, sent once
    { id: '', name: 'broken' }, { id: 'bad\u0007id', name: 'control char' }, // unusable ids: dropped, not sent
    { ...device(trail, 'not a date'), center: [999, 0] },            // bad date and centre: sent without them
  ] });
  await page.goto('/');
  await expect(shell(page)).toHaveAttribute('data-account', 'out');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  const sheet = page.locator('.account-signin');
  await expect(sheet.getByRole('heading', { name: 'Sign in to Serpe' })).toBeVisible();
  await expect(sheet).toContainText('Serpe gets only your name, email address and profile picture from Google.');
  await expect(sheet.getByRole('link', { name: 'Privacy' })).toHaveAttribute('href', '/privacy');
  await expect(sheet.getByRole('button', { name: 'Not now' })).toBeVisible();
  await shot(page, info, 'account-out');
  // Ruling §5: Google's button options; One Tap never prompted.
  const gis = await page.evaluate(() => window.__gis);
  expect(gis.rendered.at(-1)).toMatchObject({ theme: 'outline', size: 'large', shape: 'pill', text: 'signin_with', logo_alignment: 'left' });
  expect(gis.rendered.at(-1).width).toBeLessThanOrEqual(400);
  expect(gis.config).toMatchObject({ client_id: 'test-client.apps.googleusercontent.com', ux_mode: 'popup', auto_select: false });
  await sheet.locator('.gis-stub').click();
  await expect(toast(page)).toHaveText('Signed in. 2 roads from this phone were added to your saved roads.');
  await expect(shell(page)).toHaveAttribute('data-account', 'in');
  const merge = accounts.log.find(entry => entry.path === '/me/saved:merge');
  expect(merge.csrf).toBe(CSRF);
  expect(merge.body.roads.map(road => road.id).sort()).toEqual([lookout.id, million.id, trail.id].sort());
  expect(merge.body.roads.find(road => road.id === million.id).saved_at).toBe('2026-03-01T00:00:00.000Z');
  expect(merge.body.roads.find(road => road.id === trail.id)).toEqual({ id: trail.id, name: trail.title, subtitle: trail.subtitle, center: null });
  expect(accounts.saved.find(road => road.id === lookout.id).saved_at).toBe('2026-02-01T00:00:00.000Z');
  expect(await deviceList(page)).toEqual([]);                        // cleared after the server confirmed
  await expect(page.getByRole('button', { name: 'Account: Alex Rivera' })).toContainText('AR');
  expect(await page.evaluate(() => window.__gis.prompted)).toBe(0);
  await page.getByRole('button', { name: 'Saved', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Saved roads · 3' })).toBeVisible();
  await expect(page.locator('.account-card')).toHaveCount(0);        // no sign-in card when signed in
  await shot(page, info, 'signed-in');
});

test('a failed merge keeps the device saves and retries on the next launch', async ({ page }) => {
  const accounts = fakeAccounts();
  accounts.fail['POST /me/saved:merge'] = 1;
  await setup(page, { accounts, deviceSaves: [device(lookout, '2026-02-01T00:00:00.000Z')] });
  await page.goto('/');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.locator('.account-signin .gis-stub').click();
  // These toasts wait on /me, the merge and the list load: allow a slow dev server (one 8 s run timed out at 5 s).
  await expect(toast(page)).toHaveText('Signed in as Alex.', { timeout: 10000 });
  expect(await deviceList(page)).toHaveLength(1);                    // nothing lost
  await page.reload();
  await expect(toast(page)).toHaveText('1 road from this phone was added to your saved roads.', { timeout: 10000 });
  expect(await deviceList(page)).toEqual([]);
  expect(accounts.saved.map(road => road.id)).toEqual([lookout.id]);
});

test('QA D1: device saves a failed merge left behind survive sign-out (retried first, kept if still unmerged)', async ({ page }) => {
  const accounts = fakeAccounts();
  accounts.fail['POST /me/saved:merge'] = 2;                        // fails at sign-in and again at the sign-out retry
  await setup(page, { accounts, deviceSaves: [device(lookout, '2026-02-01T00:00:00.000Z'), device(million, '2026-03-01T00:00:00.000Z')] });
  await page.goto('/');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.locator('.account-signin .gis-stub').click();
  await expect(toast(page)).toHaveText('Signed in as Alex.', { timeout: 10000 });
  await page.getByRole('button', { name: 'Account: Alex Rivera' }).click();
  await page.locator('.account-menu').getByRole('button', { name: 'Sign out' }).click();
  await expect(toast(page)).toHaveText("Signed out. 2 roads saved on this phone couldn't be added to your account yet, so they stay here.");
  expect((await deviceList(page)).map(road => road.id).sort()).toEqual([lookout.id, million.id].sort());
  expect(accounts.saved).toEqual([]);
  // Signed out again, they are still the Saved list on this phone.
  await page.getByRole('button', { name: 'Saved', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Saved roads · 2' })).toBeVisible();
});

test('QA D1: when the sign-out retry succeeds, the roads reach the account and the phone keeps nothing', async ({ page }) => {
  const accounts = fakeAccounts();
  accounts.fail['POST /me/saved:merge'] = 1;                        // fails at sign-in only
  await setup(page, { accounts, deviceSaves: [device(lookout, '2026-02-01T00:00:00.000Z')] });
  await page.goto('/');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.locator('.account-signin .gis-stub').click();
  await expect(toast(page)).toHaveText('Signed in as Alex.', { timeout: 10000 });
  await page.getByRole('button', { name: 'Account: Alex Rivera' }).click();
  await page.locator('.account-menu').getByRole('button', { name: 'Sign out' }).click();
  await expect(toast(page)).toHaveText('Signed out. Your saved roads are still in your account.');
  expect(await deviceList(page)).toEqual([]);
  expect(accounts.saved.map(road => road.id)).toEqual([lookout.id]);
  const order = accounts.log.filter(e => ['/me/saved:merge', '/auth/logout'].includes(e.path)).map(e => e.path);
  expect(order.slice(-2)).toEqual(['/me/saved:merge', '/auth/logout']); // merged while the session still existed
});

test('QA D2: a save made while the merge is in flight is not erased', async ({ page }) => {
  const accounts = fakeAccounts();
  accounts.delay = { 'POST /me/saved:merge': 1500 };
  await setup(page, { accounts, deviceSaves: [device(lookout, '2026-02-01T00:00:00.000Z')] });
  await page.goto('/');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.locator('.account-signin .gis-stub').click();
  await expect.poll(() => accounts.inFlight).toBe('POST /me/saved:merge');
  // Another tab (signed out view) saves a road during the merge.
  await page.evaluate(road => { const list = JSON.parse(localStorage.getItem('serpe.savedRoads.v1')); list.push(road); localStorage.setItem('serpe.savedRoads.v1', JSON.stringify(list)); },
    device(million, '2026-05-01T00:00:00.000Z'));
  await expect(toast(page)).toContainText('Signed in. 1 road from this phone was added', { timeout: 10000 });
  expect((await deviceList(page)).map(road => road.id)).toEqual([million.id]); // only the merged road left the device
  await page.reload();                                                         // and the next launch merges it
  await expect(toast(page)).toHaveText('1 road from this phone was added to your saved roads.', { timeout: 10000 });
  expect(accounts.saved.map(road => road.id).sort()).toEqual([lookout.id, million.id].sort());
});

test('QA D4: a corrupt entry in the device list does not blank the app', async ({ page }) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await setup(page, { deviceSaves: [null, 'junk', device(lookout, '2026-02-01T00:00:00.000Z'),
    { id: 'gone-odd', name: { evil: true }, subtitle: 42, saved_at: '2026-01-01T00:00:00.000Z' }] }); // review item 2
  await page.goto('/');
  await page.getByRole('button', { name: 'Saved', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Saved roads · 2' })).toBeVisible();
  await expect(page.locator('.account-saved-list > li[data-road-id="gone-odd"]')).toContainText('Saved road');
  await page.getByRole('button', { name: 'Sort saved roads' }).click();
  await page.getByRole('radio', { name: 'Name' }).check();
  await page.getByRole('button', { name: 'Apply sort' }).click();
  await expect(page.locator('.account-saved-list > li')).toHaveCount(2);
  expect(errors).toEqual([]);
});

test('signed in: the heart saves to the account optimistically and reverts with Retry on failure', async ({ page }) => {
  const accounts = await setup(page, { accounts: fakeAccounts({ signedIn: true }) });
  await openRoad(page, lookout);
  await expect(shell(page)).toHaveAttribute('data-account', 'in');
  accounts.fail['PUT /me/saved/:id'] = 1;
  await heart(page).click();
  await expect(toast(page)).toContainText("Couldn't save. Check your connection.");
  await expect(heart(page)).toHaveAttribute('aria-pressed', 'false');  // reverted
  await toast(page).getByRole('button', { name: 'Retry' }).click();
  await expect(toast(page)).toHaveText('Saved.');
  await expect(heart(page)).toHaveAttribute('aria-pressed', 'true');
  await expect.poll(() => accounts.saved.map(road => road.id)).toEqual([lookout.id]);
  expect(accounts.log.filter(entry => entry.method === 'PUT').every(entry => entry.csrf === CSRF)).toBe(true);
  expect(await deviceList(page)).toEqual([]);                        // signed in: nothing on the device
  // Remove → Undo restores the original date through merge.
  const firstDate = accounts.saved[0].saved_at;
  await heart(page).click();
  await expect(toast(page)).toContainText('Removed from saved roads.');
  await expect.poll(() => accounts.saved.length).toBe(0);
  await toast(page).getByRole('button', { name: 'Undo' }).click();
  await expect.poll(() => accounts.saved.map(road => road.saved_at)).toEqual([firstDate]);
  await expect(heart(page)).toHaveAttribute('aria-pressed', 'true');
});

test('account menu: sign out clears this phone; delete revokes the Google grant', async ({ page }, info) => {
  const accounts = await setup(page, { accounts: fakeAccounts({ signedIn: true, saved: [
    { ...device(lookout, '2026-02-01T00:00:00.000Z') }, { ...device(million, '2026-03-01T00:00:00.000Z') }] }) });
  await page.goto('/');
  await page.getByRole('button', { name: 'Account: Alex Rivera' }).click();
  const menu = page.locator('.account-menu');
  await expect(menu.getByRole('heading', { name: 'Alex Rivera' })).toBeVisible();
  await expect(menu).toContainText('alex.rivera@example.com');
  await expect(menu).toContainText('Signed in with Google');
  await expect(menu.getByRole('button', { name: /Saved roads/ })).toContainText('2');
  await shot(page, info, 'account-in');
  await menu.getByRole('button', { name: 'Delete account…' }).click();
  const dialog = page.getByRole('alertdialog');
  await expect(dialog.getByRole('heading', { name: 'Delete your Serpe account?' })).toBeVisible();
  await expect(dialog).toContainText('This permanently deletes your 2 saved roads and your name, email and picture from Serpe.');
  await expect(dialog).toContainText("Your Google account isn't affected. Roads saved on this phone are removed too.");
  await shot(page, info, 'delete');
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  // Sign out (from the menu that Cancel returned to).
  await expect(menu.getByRole('button', { name: 'Sign out' })).toBeVisible();
  await page.evaluate(() => localStorage.setItem('serpe.savedRoads.v1', JSON.stringify([{ id: 'leftover' }])));
  await menu.getByRole('button', { name: 'Sign out' }).click();
  await expect(toast(page)).toHaveText('Signed out. Your saved roads are still in your account.');
  await expect(shell(page)).toHaveAttribute('data-account', 'out');
  expect(await deviceList(page)).toEqual([]);
  expect(accounts.log.find(entry => entry.path === '/auth/logout').csrf).toBe(CSRF);
  // Sign back in, then delete.
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.locator('.account-signin .gis-stub').click();
  await expect(shell(page)).toHaveAttribute('data-account', 'in');
  await page.getByRole('button', { name: 'Account: Alex Rivera' }).click();
  await menu.getByRole('button', { name: 'Delete account…' }).click();
  await page.getByRole('alertdialog').getByRole('button', { name: 'Delete account' }).click();
  await expect(toast(page)).toHaveText('Your Serpe account was deleted.');
  expect(accounts.deleted).toBe(true);
  await expect.poll(() => page.evaluate(() => window.__gis.revoked)).toEqual(['alex.rivera@example.com']);
  await expect(shell(page)).toHaveAttribute('data-account', 'out');
});

test('GIS redirect mode lands back signed in and cleans the URL', async ({ page }) => {
  await setup(page, { accounts: fakeAccounts({ signedIn: true }) });
  await page.goto('/?signin=ok');
  await expect(toast(page)).toHaveText('Signed in as Alex.');
  await expect(page).toHaveURL(/\/$/);
});

test('without a Client ID there is no sign-in UI anywhere, and saving still works on the device', async ({ page }) => {
  const accounts = await setup(page);
  await page.goto(`${WITHOUT_CLIENT}/road/${lookout.id}`);
  await expect(shell(page)).toHaveAttribute('data-detail-status', 'ready', { timeout: 15000 });
  await heart(page).click();
  await expect(toast(page)).toHaveText('Saved on this phone.');      // no sign-in offer
  await page.goto(`${WITHOUT_CLIENT}/`);
  await expect(page.locator('.account-control')).toHaveCount(0);
  await page.getByRole('button', { name: 'Saved', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Saved roads · 1' })).toBeVisible();
  await expect(page.locator('.account-card, .account-sync-link, .gis-stub')).toHaveCount(0);
  expect(accounts.log).toEqual([]);                                  // no account calls at all
  expect(await page.evaluate(() => !!document.querySelector('script[src*="accounts.google.com"]'))).toBe(false);
});

test('QA D5: Locate me reveals no more than the ~1 km cell: two fixes in one cell send identical road requests', async ({ browser }) => {
  // Two exact fixes ~300 m apart that round to the same 2-decimal point (39.74, -104.99).
  async function launch(fix) {
    const page = await browser.newPage();
    await page.addInitScript(pos => {
      // Asynchronous, like a real fix: the map exists by the time it arrives. setView is recorded.
      navigator.geolocation.getCurrentPosition = ok => setTimeout(() => {
        const map = window.__serpeMap, original = map.setView.bind(map);
        window.__setViews = [];
        map.setView = (center, zoom, options) => { window.__setViews.push([...[].concat(center.lat ?? center[0], center.lng ?? center[1])]); return original(center, zoom, options); };
        ok({ coords: { ...pos, accuracy: 5 }, timestamp: Date.now() });
      }, 800);
    }, fix);
    const bboxes = [];
    await page.route('https://accounts.google.com/gsi/client', route => route.fulfill({ contentType: 'text/javascript', body: GIS_STUB }));
    await page.route('**/api/coverage', route => route.fulfill({ json: coverage }));
    await page.route('**/api/roads?*', route => { bboxes.push(new URL(route.request().url()).searchParams.get('bbox')); return route.fulfill({ json: list }); });
    await page.route(/\/api\/(auth|me)(\/|:|$|\?)/, fakeAccounts().handle);
    await page.goto('/');
    await expect(page.getByText('Showing roads near you.')).toBeVisible();
    await expect.poll(() => page.evaluate(() => window.__setViews?.length || 0)).toBeGreaterThan(0);
    const setViews = await page.evaluate(() => window.__setViews);
    await page.waitForTimeout(1500); // the animated pan and the 400 ms query debounce
    const last = bboxes.at(-1);
    await page.close();
    return { setViews, last };
  }
  const a = await launch({ latitude: 39.7392358, longitude: -104.9902510 });  // QA's fix
  const b = await launch({ latitude: 39.7418000, longitude: -104.9881000 });  // ~300 m away, same cell
  expect(a.setViews[0]).toEqual([39.74, -104.99]);                            // the camera gets the rounded point
  expect(b.setViews[0]).toEqual([39.74, -104.99]);
  expect(a.last).toBeTruthy();
  expect(b.last).toBe(a.last);                                                // Serpe can't tell the two apart
});

test('/privacy is a plain page from the approved outline', async ({ page }) => {
  await page.goto('/privacy');
  await expect(page.getByRole('heading', { name: 'Privacy', level: 1 })).toBeVisible();
  for (const heading of ['What Serpe is', 'Without an account', 'With Google sign-in: what we store', "What we don't do", 'Cookies', 'Deleting your data', "Where it's stored", 'Contact', 'Changes'])
    await expect(page.getByRole('heading', { name: heading, level: 2 })).toBeVisible();
  await expect(page.getByRole('link', { name: 'jbeck22@gmail.com' })).toHaveAttribute('href', 'mailto:jbeck22@gmail.com');
  await expect(page.getByRole('link', { name: '← Back to Serpe' })).toHaveAttribute('href', '/');
  // Reviewer finding: Drive time does send an approximate position; backup retention isn't claimed precisely.
  // QA D5: the map area itself is sent (centred on you after Locate me), so the page says so.
  await expect(page.getByText("To load roads, the app sends Serpe the area of the map you're looking at.")).toBeVisible();
  await expect(page.getByText('it centres the map on a point rounded to about 1 km, not your exact position')).toBeVisible();
  await expect(page.getByText('that rounded position is sent too')).toBeVisible();
  await expect(page.getByText("Serpe doesn't save any of this or link it to your account. Our hosting provider's request logs may briefly keep it.")).toBeVisible();
  await expect(page.locator('main')).not.toContainText('stays on your phone');
  await expect(page.getByText("Deleted data can remain in Render's encrypted backups for a limited time before it ages out.")).toBeVisible();
  await expect(page.locator('main')).not.toContainText('never sent to Serpe');
  await expect(page.locator('main')).not.toContainText('7 days');
});
