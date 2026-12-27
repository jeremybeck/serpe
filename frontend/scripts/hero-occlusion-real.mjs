// F4a occlusion on real roads beyond the e2e fixtures (F3 QA N2 sampled 96 roads).
// Dev server on 3121 (needs window.__serpeMap) with VITE_API_URL pointing at a
// local API on 5081. Takes the top roads of ten US regions at z10, opens each
// one at 390×844, and sweeps the ribbon in whole-road and best-stretch views.
// Usage: node scripts/hero-occlusion-real.mjs <out-dir> [roads-per-region] [steps]
import { chromium } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { occlusionInPage } from '../e2e/heroChecks.mjs';

const out = resolve(process.argv[2] || 'test-results/hero-occlusion-real'), perRegion = Number(process.argv[3] || 10), steps = Number(process.argv[4] || 24);
const [VW, VH] = (process.env.VIEWPORT || '390x844').split('x').map(Number);
await mkdir(out, { recursive: true });
const API = process.env.API || 'http://127.0.0.1:5081/api', APP = process.env.APP || 'http://127.0.0.1:3121';
const REGIONS = { 'Front Range CO': '-105.7,39.5,-105.1,40.1', 'Smokies TN/NC': '-84.2,35.3,-83.6,35.8', 'Santa Cruz Mtns CA': '-122.3,37.0,-121.7,37.5',
  'San Gabriel Mtns CA': '-118.3,34.2,-117.7,34.6', 'Ozarks AR': '-93.6,35.7,-93.0,36.2', 'Blue Ridge VA': '-80.2,36.8,-79.6,37.3',
  'Green Mtns VT': '-73.1,43.8,-72.5,44.3', 'Black Hills SD': '-103.8,43.7,-103.2,44.2', 'Cascades WA': '-121.9,47.6,-121.3,48.1', 'Sedona AZ': '-112.0,34.7,-111.4,35.2' };
const results = { timestamp: new Date().toISOString(), viewport: `${VW}x${VH}`, stepsPerView: steps + 2, roads: [], errors: [] };
const browser = await chromium.launch(), page = await browser.newPage({ viewport: { width: VW, height: VH } });
page.on('pageerror', error => results.errors.push(error.message));
await page.addInitScript(() => { navigator.geolocation.getCurrentPosition = (_ok, fail) => fail({ code: 1 }); });
async function sweep(coords) {
  const slider = page.getByRole('slider'); await slider.focus(); await page.keyboard.press('Home'); await page.waitForTimeout(400);
  const b = await slider.boundingBox(), samples = [];
  await page.mouse.move(b.x + 1, b.y + 28); await page.mouse.down();
  for (let i = 0; i <= steps; i++) { await page.mouse.move(b.x + 1 + (b.width - 2) * i / steps, b.y + 28); await page.waitForTimeout(40); samples.push(await page.evaluate(occlusionInPage, coords)); }
  await page.mouse.up(); await slider.focus(); await page.keyboard.press('End'); await page.waitForTimeout(400); samples.push(await page.evaluate(occlusionInPage, coords));
  return samples;
}
try {
  for (const [region, bbox] of Object.entries(REGIONS).filter(([name]) => !process.env.REGION || name.includes(process.env.REGION))) {
    const listing = await (await fetch(`${API}/roads?bbox=${bbox}&zoom=10`)).json();
    for (const summary of listing.roads.slice(0, perRegion)) {
      const road = await (await fetch(`${API}/roads/${summary.id}`)).json();
      const coords = road.geometry.type === 'LineString' ? road.geometry.coordinates : road.geometry.coordinates.flat();
      await page.goto(`${APP}/road/${road.id}`);
      await page.waitForFunction(id => document.querySelector('.browse-shell')?.dataset.arrived === id, road.id, { timeout: 30000 });
      const whole = await sweep(coords);
      await page.getByRole('button', { name: /^(Best (2 mi|stretch)|Show best)/ }).click(); await page.waitForTimeout(1000); // S18: the top-row toggle at Scrub
      const best = await sweep(coords);
      const wholeViolations = whole.flatMap(s => [...s.violations, ...(s.markerVisible ? [] : ['missing-whole-road-chevron']), ...(s.pills === 2 ? [] : [`whole-road-pills-${s.pills}`])]);
      const row = { region, id: road.id, title: road.title, subtitle: road.subtitle, vertices: coords.length, lengthMi: Number(road.length_mi.toFixed(1)),
        samples: whole.length + best.length, wholeViolations: [...new Set(wholeViolations)], bestViolations: [...new Set(best.flatMap(s => s.violations))],
        pillsWhole: Math.min(...whole.map(s => s.pills)), fallbackPills: Math.max(...whole.map(s => s.fallbackPills)), overlapPills: Math.max(...whole.map(s => s.overlapPills || 0)), readoutTops: [...new Set([...whole, ...best].map(s => Math.round(s.readoutTop)))] };
      results.roads.push(row); console.log(JSON.stringify(row));
      if (row.wholeViolations.length || row.bestViolations.length) await page.screenshot({ path: `${out}/violation-${road.id.slice(0, 10)}.png` });
    }
  }
  const failed = results.roads.filter(r => r.wholeViolations.length || r.bestViolations.length);
  results.summary = { roads: results.roads.length, samples: results.roads.reduce((n, r) => n + r.samples, 0), roadsWithViolations: failed.length,
    roadsUsingFallbackPill: results.roads.filter(r => r.fallbackPills).length, roadsUsingOverlapPill: results.roads.filter(r => r.overlapPills).length, roadsMissingAPill: results.roads.filter(r => r.pillsWhole < 2).length };
  await writeFile(`${out}/occlusion-real.json`, JSON.stringify(results, null, 2));
  console.log('SUMMARY', JSON.stringify(results.summary));
  if (failed.length || results.errors.length) process.exitCode = 1;
} finally { await browser.close(); }
