// A03 evidence: sign-in through the app origin's /api proxy (Vite locally; Render's rewrite in
// production) gives a first-party, httpOnly session cookie that later same-origin calls carry.
// Needs backend/dev/accounts_dev_server.py --mock behind the Vite dev server.
// Usage: node scripts/accounts-proxy-proof.mjs <origin> <out-dir>
//   e.g. node scripts/accounts-proxy-proof.mjs https://localhost:3142 test-results/a03
// Use an https origin: WebKit, like Safari, refuses Secure cookies on plain http://localhost.
import { chromium, webkit } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const [origin = 'http://localhost:3000', outArg = 'test-results/a03'] = process.argv.slice(2);
const out = resolve(outArg);
await mkdir(out, { recursive: true });
const results = [];
let failed = false;

for (const [name, engine] of [['chromium', chromium], ['webkit', webkit]]) {
  const browser = await engine.launch();
  // A local HTTPS dev server uses a self-signed certificate.
  const context = await browser.newContext({ ignoreHTTPSErrors: /^https:\/\/(localhost|127\.0\.0\.1)[:/]/.test(origin) });
  const page = await context.newPage();
  const responses = [];
  page.on('response', r => { if (r.url().includes('/api/auth/')) responses.push({ url: new URL(r.url()).pathname, status: r.status(), setCookie: r.headers()['set-cookie'] || null }); });
  const check = {};
  try {
    await page.goto(`${origin}/api/dev/signin-check`);
    await page.click('#mock');
    await page.waitForFunction(() => window.__signedIn !== undefined, null, { timeout: 15000 });
    const cookie = (await context.cookies()).find(c => c.name.endsWith('serpe_session'));
    check.cookie = cookie && { name: cookie.name, domain: cookie.domain, path: cookie.path, httpOnly: cookie.httpOnly, secure: cookie.secure, sameSite: cookie.sameSite };
    await page.click('#run');
    await page.waitForFunction(() => window.__checksDone, null, { timeout: 15000 });
    await page.click('#logout');
    await page.waitForFunction(() => window.__signedOut, null, { timeout: 15000 });
    check.cookieAfterLogout = (await context.cookies()).some(c => c.name.endsWith('serpe_session'));
    check.log = (await page.textContent('#log')).trim().split('\n');
    await page.screenshot({ path: `${out}/${name}.png`, fullPage: true });
    const has = line => check.log.some(l => l.startsWith(line));
    check.pass = has('POST /api/auth/google: {"status":200') && has('session cookie visible to JS: false')
      && has('GET /api/me: {"status":200') && has('PUT saved: 201') && has('merge: 1')
      && has('GET /api/me/saved: ["check-road-1","check-road-2"]') && has('PUT without CSRF: 403')
      && has('POST /api/auth/logout: 204') && has('GET /api/me after sign-out: 401')
      && check.cookie?.httpOnly && check.cookie?.sameSite === 'Lax' && check.cookieAfterLogout === false;
  } catch (error) {
    check.error = String(error);
    check.log = (await page.textContent('#log').catch(() => '')).trim().split('\n');
    check.pass = false;
  }
  check.authResponses = responses;
  failed ||= !check.pass;
  results.push({ browser: name, version: browser.version(), ...check });
  await browser.close();
}
await writeFile(`${out}/results.json`, JSON.stringify({ origin, results }, null, 1));
console.log(JSON.stringify(results, null, 1));
process.exitCode = failed ? 1 : 0;
