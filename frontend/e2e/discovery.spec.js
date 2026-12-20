import { test, expect } from '@playwright/test';

test('place → Load Roads → ranked list → PostGIS road details', async ({ page, request }, testInfo) => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const status = await request.get('http://localhost:5050/api/status');
  expect((await status.json()).postgis.available).toBe(true);
  await page.goto('/');
  await expect(page.getByText('Ready to Explore')).toBeVisible();
  // Main's current mobile control has an icon, without an accessible label.
  await page.locator('.fixed.bottom-6 button').first().click();
  await page.getByPlaceholder('e.g., Golden, CO, USA').fill('Golden, CO, USA');
  const load = page.waitForResponse(response => response.url().endsWith('/api/load-roads'));
  await page.getByRole('button', { name: 'Load Roads', exact: true }).click();
  const response = await load;
  expect(response.ok()).toBe(true);
  const body = await response.json();
  expect(body.source).toBe('postgis');
  expect(body.roads).toHaveLength(3);
  const discovered = await request.post('http://localhost:5050/api/discover-roads', {
    data: { bbox: body.bounds, min_len: 5, min_speed: 20, max_roads: 1000 },
  });
  expect(discovered.ok()).toBe(true);
  expect((await discovered.json()).roads).toHaveLength(3);
  await expect(page.getByText('Ranked Roads', { exact: true })).toBeVisible();
  const details = page.waitForResponse(response => response.url().endsWith('/api/road-details'));
  await page.getByRole('button', { name: /1\. .*mi/ }).click();
  const detailResponse = await details;
  expect(detailResponse.ok()).toBe(true);
  const detail = await detailResponse.json();
  expect(detail.road_name).toBe('Lookout Mountain Road');
  expect(detail.geometry.coordinates.length).toBeGreaterThan(1);
  await expect(page.locator('.leaflet-overlay-pane path').first()).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Lookout Mountain Road' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('details.png') });
  expect(errors).toEqual([]);
});
