// State filter (state-filter slice 02): the eight ruled screens from the running app, at 390x844 and 375x667.
// Usage: node scripts/state-filter-screens.mjs <app url> <output dir>. The app needs an API that serves states.
import { chromium } from '@playwright/test';
const [base = 'http://127.0.0.1:3193', out = 'state-filter-screens'] = process.argv.slice(2);
const SIZES = [[390, 844], [375, 667]];
const browser = await chromium.launch();
for (const [width, height] of SIZES) {
  const context = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 2, hasTouch: true, isMobile: true, serviceWorkers: 'block' });
  const page = await context.newPage();
  await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (ok, fail) => fail({ code: 1 }); });
  const idle = async () => {
    await page.waitForTimeout(700);
    await page.waitForFunction(() => document.querySelector('.browse-shell')?.getAttribute('aria-busy') === 'false', null, { timeout: 30000 });
    await page.waitForFunction(() => window.__serpeGl && window.__serpeGl.loaded() && window.__serpeGl.areTilesLoaded(), null, { timeout: 30000 });
    await page.waitForTimeout(500);
  };
  // Centre the point in the visible band (below the chips, above the half sheet), as the mockups do.
  const view = async (lon, lat, zoom) => {
    await page.evaluate(([lon, lat, zoom]) => {
      const map = window.__serpeMap, size = map.getSize(), shell = document.querySelector('.browse-shell').getBoundingClientRect();
      const top = document.querySelector('.browse-chips').getBoundingClientRect().bottom - shell.top, bottom = Math.round(window.innerHeight * .45);
      const shift = (top + size.y - bottom) / 2 - size.y / 2;
      map.setView(map.unproject(map.project([lat, lon], zoom).subtract([0, shift]), zoom), zoom, { animate: false });
    }, [lon, lat, zoom]);
    await idle();
  };
  const shot = async name => { await page.screenshot({ path: `${out}/${name}-${width}x${height}.png` }); console.log(name, width, height); };
  const pick = async name => {
    await page.getByRole('button', { name: /^More filters/ }).click();
    await page.locator('.browse-state-open').click();
    await page.locator('.browse-state-row', { hasText: new RegExp(`^${name === 'All states' ? '' : ''}`) }).first().waitFor();
    await page.locator('.browse-state-list > .browse-state-row').filter({ has: page.locator('.browse-state-name', { hasText: new RegExp(`^${name}$`) }) }).last().click();
    await page.waitForTimeout(900); await idle();
  };
  await page.goto(base);
  await idle();
  await view(-106.5, 40.2, 5); await shot('lines-z5');
  await view(-109.56, 44.99, 9.6); await shot('lines-z9');
  await view(-109.05, 38.28, 9);
  await page.getByRole('button', { name: /^More filters/ }).click(); await page.waitForTimeout(600); await shot('more');
  await page.locator('.browse-state-open').click(); await page.waitForTimeout(900); await shot('picker');
  await page.getByRole('searchbox', { name: 'Search states' }).fill('ne'); await page.waitForTimeout(300); await shot('picker-search');
  await page.keyboard.press('Escape'); await page.waitForTimeout(600);
  await pick('Colorado'); await shot('state-fit');
  await pick('Wyoming'); await view(-109.56, 44.99, 9.6); await shot('state-border');
  await pick('Colorado'); await view(-110.2, 38.75, 9); await shot('state-away');
  await context.close();
}
await browser.close();
