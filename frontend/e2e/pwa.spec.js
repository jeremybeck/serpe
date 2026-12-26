// F6: installable PWA on the production build. Two builds (A and B) are served by a small
// static server whose root the test switches, so a real "new deploy" can be observed.
import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { createServer } from 'node:http';
import { mkdtempSync, readFileSync, existsSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, extname, normalize } from 'node:path';

const fixture = path => JSON.parse(readFileSync(`e2e/fixtures/${path}.json`, 'utf8')); // run from frontend/
const list = fixture('f3/golden-z10');
const coverage = { available: true, type: 'FeatureCollection', features: [{ type: 'Feature', properties: { name: 'US' },
  geometry: { type: 'Polygon', coordinates: [[[-125, 24], [-66, 24], [-66, 50], [-125, 50], [-125, 24]]] } }] };
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.svg': 'image/svg+xml',
  '.webmanifest': 'application/manifest+json', '.woff2': 'font/woff2', '.woff': 'font/woff', '.json': 'application/json', '.mjs': 'text/javascript' };
const out = mkdtempSync(join(tmpdir(), 'serpe-f6-')), builds = {};
let root, server, origin;

test.beforeAll(async () => {
  for (const id of ['A', 'B']) {
    builds[id] = join(out, id);
    execFileSync('npx', ['vite', 'build', '--outDir', builds[id], '--emptyOutDir', '--logLevel', 'error'], { env: { ...process.env, VITE_BUILD_ID: id }, stdio: 'pipe' });
  }
  root = builds.A;
  server = createServer((req, res) => {
    const path = normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)).replace(/^(\.\.[/\\])+/, '');
    let file = join(root, path);
    if (!existsSync(file) || statSync(file).isDirectory()) file = join(root, 'index.html'); // SPA fallback, as Render's rewrite
    res.writeHead(200, { 'content-type': TYPES[extname(file)] || 'application/octet-stream',
      'cache-control': /sw\.js$|index\.html$|webmanifest$/.test(file) ? 'no-cache' : 'public, max-age=31536000, immutable' });
    res.end(readFileSync(file));
  });
  await new Promise(done => server.listen(0, '127.0.0.1', done));
  origin = `http://127.0.0.1:${server.address().port}`;
});
test.afterAll(() => server?.close());

async function api(page, { coverageOk = true, data = list } = {}) {
  await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (_ok, fail) => fail({ code: 1 }); });
  await page.route('**/api/coverage', route => coverageOk ? route.fulfill({ json: coverage }) : route.fulfill({ status: 503, json: { error: 'not_available' } }));
  await page.route('**/api/roads?*', route => route.fulfill({ json: data.current || data }));
}
async function controlled(page) {
  await page.evaluate(() => navigator.serviceWorker.ready);
  if (!(await page.evaluate(() => !!navigator.serviceWorker.controller))) await page.reload(); // first visit installs; the next load is controlled
  await expect.poll(() => page.evaluate(() => !!navigator.serviceWorker.controller)).toBe(true);
}

test('manifest, icons and iOS meta are valid, and Chrome reports the app installable', async ({ page }) => {
  await api(page); await page.goto(origin + '/');
  await expect(page.locator('.browse-shell')).toBeVisible({ timeout: 20000 });
  const manifestUrl = await page.locator('link[rel=manifest]').getAttribute('href');
  const manifest = await (await page.request.get(origin + manifestUrl)).json();
  expect(manifest).toMatchObject({ name: 'Serpe', short_name: 'Serpe', display: 'standalone', start_url: '/', scope: '/',
    theme_color: '#14532D', background_color: '#FAF9F6' });
  expect(manifest.icons.map(i => [i.src, i.sizes, i.purpose])).toEqual([
    ['/icons/icon-192.png', '192x192', 'any'], ['/icons/icon-512.png', '512x512', 'any'], ['/icons/icon-maskable-512.png', '512x512', 'maskable']]);
  const sizes = await page.evaluate(async srcs => Promise.all(srcs.map(async src => {
    const blob = await (await fetch(src)).blob(), bitmap = await createImageBitmap(blob); return [bitmap.width, bitmap.height, blob.type];
  })), [...manifest.icons.map(i => i.src), '/icons/apple-touch-icon.png']);
  expect(sizes).toEqual([[192, 192, 'image/png'], [512, 512, 'image/png'], [512, 512, 'image/png'], [180, 180, 'image/png']]);
  for (const [name, content] of [['theme-color', '#14532D'], ['apple-mobile-web-app-capable', 'yes'], ['apple-mobile-web-app-status-bar-style', 'default'], ['apple-mobile-web-app-title', 'Serpe']])
    await expect(page.locator(`meta[name="${name}"]`)).toHaveAttribute('content', content);
  await expect(page.locator('link[rel=apple-touch-icon]')).toHaveAttribute('href', '/icons/apple-touch-icon.png');
  await controlled(page);
  const cdp = await page.context().newCDPSession(page);
  const { installabilityErrors } = await cdp.send('Page.getInstallabilityErrors');
  expect(installabilityErrors).toEqual([]);
  const { url, errors } = await cdp.send('Page.getAppManifest');
  expect(url).toBe(origin + manifestUrl); expect(errors).toEqual([]);
});

test('an active service worker precaches the shell only: no /api and no basemap tiles', async ({ page }) => {
  await api(page); await page.goto(origin + '/');
  await controlled(page);
  await expect(page.locator('.browse-shell')).toHaveAttribute('aria-busy', 'false', { timeout: 20000 });
  await page.waitForTimeout(1500); // let tiles and API requests happen under the worker
  const sw = await page.evaluate(async () => { const r = await navigator.serviceWorker.getRegistration(); return { scope: r.scope, state: r.active?.state }; });
  expect(sw).toEqual({ scope: origin + '/', state: 'activated' });
  const cached = await page.evaluate(async () => (await Promise.all((await caches.keys()).map(async name => (await (await caches.open(name)).keys()).map(r => r.url)))).flat());
  expect(cached.length).toBeGreaterThan(10);
  expect(cached.filter(u => !u.startsWith(origin))).toEqual([]);           // no tiles, no cross-origin API
  expect(cached.filter(u => /\/api\//.test(u))).toEqual([]);                        // no same-origin API either
  expect(cached).toEqual(expect.arrayContaining([expect.stringContaining('/index.html'), expect.stringContaining('/icons/icon-192.png')]));
  // v1 polish (F6 QA N4): no woff duplicates of the woff2 fonts, no URL cached twice.
  expect(cached.filter(u => /\.woff(\?|$)/.test(u))).toEqual([]);
  const paths = cached.map(u => new URL(u).pathname);
  expect(new Set(paths).size).toBe(paths.length);
});

test('/api/roads is never served from the worker: a backend change shows on the next request', async ({ page }) => {
  const data = { current: { ...list, roads: list.roads.slice(0, 5), count: 5 } };
  const fromWorker = [];
  page.on('response', response => { if (/\/api\//.test(response.url())) fromWorker.push(response.fromServiceWorker()); });
  await api(page, { data }); await page.goto(origin + '/'); await controlled(page);
  await expect(page.locator('.browse-shell')).toHaveAttribute('data-road-count', '5', { timeout: 20000 });
  data.current = { ...list, roads: list.roads.slice(0, 9), count: 9 }; // the backend's dataset changes
  await page.locator('.leaflet-container').focus(); await page.keyboard.press('ArrowRight'); // pan: a fresh /api/roads request
  await expect(page.locator('.browse-shell')).toHaveAttribute('data-road-count', '9', { timeout: 10000 });
  await page.reload(); await expect(page.locator('.browse-shell')).toHaveAttribute('data-road-count', '9', { timeout: 20000 });
  expect(fromWorker.length).toBeGreaterThan(2); expect(fromWorker.every(v => v === false)).toBe(true);
});

test('with the worker installed, a missing new API still falls back to the unchanged legacy app', async ({ page }) => {
  await api(page); await page.goto(origin + '/'); await controlled(page);
  await page.unroute('**/api/coverage');
  await page.route('**/api/coverage', route => route.fulfill({ status: 503, json: { error: 'not_available' } }));
  const legacyRequests = [];
  page.on('response', r => { if (/\/api\/coverage/.test(r.url())) legacyRequests.push(r.fromServiceWorker()); });
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Ready to Explore' })).toBeVisible({ timeout: 20000 }); // the legacy app
  await expect(page.locator('.browse-shell')).toHaveCount(0);
  expect(await page.evaluate(() => !!navigator.serviceWorker.controller)).toBe(true);
  expect(legacyRequests).toEqual([false]);
  expect(await page.locator('meta[name=viewport]').getAttribute('content')).toBe('width=device-width, initial-scale=1'); // legacy viewport kept
});

test('a new deploy waits, prompts "New version · Reload", and the tap loads it', async ({ page }) => {
  root = builds.A;
  await api(page); await page.goto(origin + '/'); await controlled(page);
  await expect(page.locator('html')).toHaveAttribute('data-build', 'A');
  root = builds.B; // deploy
  try {
    await page.evaluate(async () => { const r = await navigator.serviceWorker.getRegistration(); await r.update(); });
    const prompt = page.getByRole('status').filter({ hasText: 'New version' });
    await expect(prompt).toBeVisible({ timeout: 15000 });
    await expect(page.locator('html')).toHaveAttribute('data-build', 'A'); // never swapped under the user
    await page.screenshot({ path: test.info().outputPath('update-prompt.png') });
    await prompt.getByRole('button', { name: 'Reload' }).click();
    await expect(page.locator('html')).toHaveAttribute('data-build', 'B', { timeout: 15000 });
    await expect(page.getByRole('status').filter({ hasText: 'New version' })).toHaveCount(0);
  } finally { root = builds.A; }
});

test('notch and home-bar insets (as in standalone): controls clear the safe areas', async ({ page }) => {
  await api(page);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Emulation.setSafeAreaInsetsOverride', { insets: { top: 47, left: 0, right: 0, bottom: 34 } });
  await page.goto(origin + '/');
  await expect(page.locator('.browse-shell')).toHaveAttribute('aria-busy', 'false', { timeout: 20000 });
  // Chromium can't emulate display-mode; the layout doesn't depend on it, only on the safe-area insets.
  expect(await page.locator('meta[name=viewport]').getAttribute('content')).toContain('viewport-fit=cover');
  expect((await page.locator('.browse-capsule').boundingBox()).y).toBeGreaterThanOrEqual(47);
  await page.getByRole('button', { name: 'Resize road sheet' }).focus(); await page.keyboard.press('ArrowDown');
  await expect(page.locator('.browse-shell')).toHaveAttribute('data-detent', 'peek');
  const heading = await page.locator('.browse-sheet-heading').boundingBox(), vh = page.viewportSize().height;
  expect(heading.y + heading.height).toBeLessThanOrEqual(vh - 34);
  await page.screenshot({ path: test.info().outputPath('standalone-insets.png') });
});

test('offline launch with the worker installed shows the offline state, not the legacy app; back online opens the map', async ({ page, context }) => {
  await api(page); await page.goto(origin + '/'); await controlled(page);
  await expect(page.locator('.browse-shell')).toBeVisible({ timeout: 20000 });
  // Mocked routes would still answer offline, so the API fails as a dropped network does.
  await page.unroute('**/api/coverage'); await page.route('**/api/coverage', route => route.abort('internetdisconnected'));
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByRole('heading', { name: "You're offline" })).toBeVisible({ timeout: 15000 });
  await expect(page.getByText('Serpe needs a connection for roads.')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Ready to Explore' })).toHaveCount(0); // not the legacy app
  await page.screenshot({ path: test.info().outputPath('offline.png') });
  await page.unroute('**/api/coverage'); await page.route('**/api/coverage', route => route.fulfill({ json: coverage }));
  await context.setOffline(false); // the 'online' event retries
  await expect(page.locator('.browse-shell')).toBeVisible({ timeout: 20000 });
});

test('the update pill can be dismissed for the session', async ({ page }) => {
  root = builds.A;
  await api(page); await page.goto(origin + '/'); await controlled(page);
  root = builds.B;
  try {
    await page.evaluate(async () => { const r = await navigator.serviceWorker.getRegistration(); await r.update(); });
    const prompt = page.getByRole('status').filter({ hasText: 'New version' });
    await expect(prompt).toBeVisible({ timeout: 15000 });
    await prompt.getByRole('button', { name: 'Dismiss update' }).click();
    await expect(page.getByRole('status').filter({ hasText: 'New version' })).toHaveCount(0);
    expect(await page.evaluate(() => sessionStorage.getItem('serpe.updateDismissed'))).toBe('1');
    await expect(page.locator('html')).toHaveAttribute('data-build', 'A'); // dismissing doesn't reload
  } finally { root = builds.A; }
});
