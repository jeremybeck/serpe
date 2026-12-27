import { describe, it, expect } from 'vitest';
import lookout from '../../../e2e/fixtures/f3/lookout.json';
import trail from '../../../e2e/fixtures/f3/trail-ridge-1.json';
import { attributeLine, bestStretch, detailHeight, detailLines, detailRuns, navigationLinks, parseRoadLocation,
  placeEndPills, readSaved, ribbonGradient, roadPath, roadsNear, startPoint, toggleSaved } from './detailModel';

function memoryStorage() { const data = {}; return { getItem: k => data[k] ?? null, setItem: (k, v) => { data[k] = String(v); } }; }

describe('detail payload helpers (real /api/roads/<id> fixtures)', () => {
  it('detail detent is 376 px at 844 and never shorter than the bracket needs', () => {
    expect(detailHeight(844)).toBe(376);
    expect(detailHeight(740)).toBe(376);
    expect(detailHeight(932)).toBe(415);
  });
  it('reads lines as Leaflet lat/lng and starts navigation at the first vertex', () => {
    const lines = detailLines(lookout.geometry);
    expect(lines).toHaveLength(1);
    const [lon, lat] = lookout.geometry.coordinates[0];
    expect(lines[0][0]).toEqual([lat, lon]);
    expect(startPoint(lookout)).toEqual([lat, lon]);
    expect(detailLines({ type: 'MultiLineString', coordinates: [[[1, 2], [3, 4]], [], [[5, 6]]] })).toEqual([[[2, 1], [4, 3]], [[6, 5]]]);
    expect(detailLines(null)).toEqual([]);
  });
  it('map runs follow the API display buckets', () => {
    const runs = detailRuns(lookout);
    expect(runs.length).toBe(lookout.heatmap_segments.length);
    expect(runs.map(run => run.step)).toEqual(lookout.heatmap_segments.map(s => s.bucket));
  });
  it('ribbon gradient covers the scored length with palette v2 colours', () => {
    const gradient = ribbonGradient(lookout);
    expect(gradient.startsWith('linear-gradient(90deg,#9AA0A6 0.000%')).toBe(true);
    expect(gradient).toMatch(/100\.000%\)$/);
    expect(ribbonGradient({ display_runs: [], scored_length_m: 10 })).toBe('none');
  });
  it('best stretch bracket sits at the API window', () => {
    const best = bestStretch(lookout);
    expect(best.left).toBeCloseTo(5780 / lookout.scored_length_m * 100, 6);
    expect(best.width).toBeCloseTo((8998.688 - 5780) / lookout.scored_length_m * 100, 6);
    expect(best.label).toBe('Best 2 mi · 3.6–5.6');
    expect(bestStretch({ ...lookout, scored_length_m: 2000, best_stretch: { start_m: 0, end_m: 2000 } }).label).toBe('Best stretch · 0.0–1.2');
    expect(bestStretch({ ...lookout, best_stretch: { start_m: null, end_m: null } })).toBeNull();
  });
  it('attribute line rounds the averaged limit and never invents values', () => {
    expect(attributeLine(lookout)).toBe('2 lanes · Paved · ~25 mph limit');
    expect(attributeLine({ attributes: { lanes_min: 2, lanes_max: 4, surface_class: 'paved', surface_assumed: true } })).toBe('2–4 lanes · Paved*');
    expect(attributeLine({ attributes: {} })).toBe('');
  });
  it('navigation links go to the start of the road in Google, Apple and Waze', () => {
    const [lat, lng] = startPoint(trail).map(v => Number(v.toFixed(6)));
    const links = navigationLinks(trail);
    expect(links.map(l => l.app)).toEqual(['Google Maps', 'Apple Maps', 'Waze']);
    expect(links[0].href).toBe(`https://www.google.com/maps/dir/?api=1&destination=${lat},${lng}&travelmode=driving`);
    expect(links[1].href).toContain(`daddr=${lat},${lng}`);
    expect(links[2].href).toContain(`ll=${lat},${lng}&navigate=yes`);
  });
  it('share/deep-link paths carry name and center and round-trip', () => {
    const path = roadPath(lookout);
    expect(path).toBe(`/road/${lookout.id}?name=Lookout+Mountain+Road&center=-105.24146%2C39.73678`);
    const url = new URL(path, 'https://serpe.example');
    expect(parseRoadLocation(url)).toEqual({ id: lookout.id, name: 'Lookout Mountain Road', center: [-105.24146, 39.73678] });
    expect(parseRoadLocation(new URL('https://serpe.example/road/abc'))).toEqual({ id: 'abc', name: null, center: null });
    expect(parseRoadLocation(new URL('https://serpe.example/'))).toBeNull();
    expect(parseRoadLocation(new URL('https://serpe.example/road/a/b'))).toBeNull();
  });
  it('saves locally with what a stale id needs, and tolerates broken storage', () => {
    const storage = memoryStorage();
    expect(toggleSaved(storage, lookout)).toEqual({ saved: true, stored: true });
    expect(readSaved(storage)[0]).toMatchObject({ id: lookout.id, name: 'Lookout Mountain Road', center: lookout.center, path: roadPath(lookout) });
    expect(toggleSaved(storage, lookout)).toEqual({ saved: false, stored: true });
    expect(readSaved(storage)).toEqual([]);
    const broken = { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('blocked'); } };
    expect(readSaved(broken)).toEqual([]);
    expect(toggleSaved(broken, lookout)).toEqual({ saved: false, stored: false });
  });
});

describe('map hit testing and end pills', () => {
  const project = ([lat, lng]) => ({ x: lng, y: -lat });
  const a = { id: 'a', geometry: { type: 'LineString', coordinates: [[0, 0], [100, 0]] } };
  const b = { id: 'b', geometry: { type: 'LineString', coordinates: [[0, -10], [100, -10]] } };
  it('returns roads within 16 px of a tap, nearest first', () => {
    expect(roadsNear([a, b], { x: 50, y: 3 }, project).map(r => r.id)).toEqual(['a', 'b']);
    expect(roadsNear([a, b], { x: 50, y: -8 }, project).map(r => r.id)).toEqual(['a']);
    expect(roadsNear([a, b], { x: 50, y: 40 }, project)).toEqual([]);
  });
  it('falls back to a ring placement when no perpendicular spot fits (F3 QA N2)', () => {
    // A vertical road in a strip too narrow for a pill either side: only above the start fits.
    const points = Array.from({ length: 40 }, (_, i) => ({ x: 100, y: 100 + i * 8 }));
    const [start] = placeEndPills(points, { left: 60, right: 170, top: 0, bottom: 500 });
    expect(start).toMatchObject({ text: 'Start', fallback: true });
    const { rect } = start;
    expect(rect.left).toBeGreaterThanOrEqual(60); expect(rect.right).toBeLessThanOrEqual(170); expect(rect.top).toBeGreaterThanOrEqual(0);
    for (const p of points) expect(p.x > rect.left - 21 && p.x < rect.right + 21 && p.y > rect.top - 21 && p.y < rect.bottom + 21).toBe(false);
  });
  it('places Start and End pills inside the area and off the road', () => {
    const points = Array.from({ length: 50 }, (_, i) => ({ x: 100 + i * 4, y: 300 + 40 * Math.sin(i / 5) }));
    const pills = placeEndPills(points, { left: 12, right: 378, top: 100, bottom: 500 });
    expect(pills.map(p => p.text)).toEqual(['Start', 'End']);
    for (const { rect } of pills) {
      expect(rect.left).toBeGreaterThanOrEqual(12); expect(rect.right).toBeLessThanOrEqual(378);
      expect(rect.top).toBeGreaterThanOrEqual(100); expect(rect.bottom).toBeLessThanOrEqual(500);
      for (const p of points) expect(p.x > rect.left - 12 && p.x < rect.right + 12 && p.y > rect.top - 12 && p.y < rect.bottom + 12).toBe(false);
    }
  });
});

describe('end pills never fail (v1 polish)', () => {
  it('places both pills on a loop whose ends nearly touch, overlapping the casing only as a last resort', () => {
    // A tight loop: start and end 14 px apart, road everywhere around them, cramped area.
    const loop = Array.from({ length: 80 }, (_, i) => { const a = i / 79 * 2 * Math.PI * .97; return { x: 180 + 60 * Math.cos(a), y: 200 + 60 * Math.sin(a) }; });
    const pills = placeEndPills(loop, { left: 110, right: 250, top: 130, bottom: 270 });
    expect(pills.map(p => p.text)).toEqual(['Start', 'End']);
    for (const { rect } of pills) { expect(rect.left).toBeGreaterThanOrEqual(110); expect(rect.right).toBeLessThanOrEqual(250); }
    expect(pills[0].rect.left < pills[1].rect.right + 4 && pills[0].rect.right > pills[1].rect.left - 4
      && pills[0].rect.top < pills[1].rect.bottom + 4 && pills[0].rect.bottom > pills[1].rect.top - 4).toBe(false);
  });
});

describe('readSaved (A04 QA D4)', () => {
  const store = value => ({ getItem: () => value });
  it('keeps only object entries, so a corrupt list never blanks the app', () => {
    expect(readSaved(store(JSON.stringify([null, 'x', 3, [], { id: 'a' }, { id: 'b', name: 'B' }])))).toEqual([{ id: 'a' }, { id: 'b', name: 'B' }]);
    expect(readSaved(store('{"not":"a list"}'))).toEqual([]);
    expect(readSaved(store('not json'))).toEqual([]);
    expect(readSaved(null)).toEqual([]);
  });
});
