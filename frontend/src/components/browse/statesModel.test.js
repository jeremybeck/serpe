import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { STATES, STATE_BY_CODE, containsPoint, matchStates, snapZoom, stateInView, statesOnMap, viewShare } from './statesModel';
import { outsideOf } from './stateLayers';
import { DEFAULT_FILTERS, activeFilterCount, filterParams, moreFilterCount } from './filtersModel';

// Run from frontend/ (vitest's root).
const outlines = JSON.parse(readFileSync('public/states/us-states-20m.json', 'utf8'));
const BY = Object.fromEntries(outlines.features.map(feature => [feature.properties.code, feature]));
// The visible map at 390x844 below the chip row (112 px) and above the half sheet (45%).
const PHONE = { width: 390, height: 844, top: 112, bottom: Math.round(844 * .45) };

describe('static state data (Census 1:20m)', () => {
  it('has the 50 states plus DC, A-Z, each with an outline that contains its label point', () => {
    expect(STATES).toHaveLength(51);
    expect(STATES.map(s => s.name)).toEqual([...STATES.map(s => s.name)].sort());
    expect(Object.keys(BY).sort()).toEqual(STATES.map(s => s.code).sort());
    for (const state of STATES) expect(containsPoint(state.code, state.label, BY[state.code]), state.code).toBe(true);
    expect(outlines.source).toMatch(/Census.*public domain/);
  });
  it('fits Alaska to its mainland and Hawaii to its main islands', () => {
    expect(STATE_BY_CODE.AK.bounds[0]).toBeGreaterThan(-170); // no Aleutians across the date line
    expect(STATE_BY_CODE.HI.bounds[0]).toBeGreaterThan(-161);
  });
});

describe('State list search (ruling §1)', () => {
  const names = query => matchStates(query).map(s => s.name);
  it('matches any word start, or the postal code', () => {
    expect(names('ne')).toEqual(['Nebraska', 'Nevada', 'New Hampshire', 'New Jersey', 'New Mexico', 'New York']);
    expect(names('co')).toEqual(['Colorado', 'Connecticut', 'District of Columbia']); // "Columbia" starts with "co"
    expect(names('ri')).toEqual(['Rhode Island']);
    expect(names('WY')).toEqual(['Wyoming']);
    expect(names('dakota')).toEqual(['North Dakota', 'South Dakota']);
    expect(names('  ')).toHaveLength(51);
    expect(names('xq')).toEqual([]);
  });
});

describe('snap zoom (ruling §2)', () => {
  it('fits the whole state around its centre, clamped to app zoom 5-10', () => {
    expect(snapZoom(STATE_BY_CODE.CO, PHONE)).toBeGreaterThan(5.5); // "Colorado lands at about zoom 6"
    expect(snapZoom(STATE_BY_CODE.CO, PHONE)).toBeLessThan(6.6);
    expect(snapZoom(STATE_BY_CODE.TX, PHONE)).toBe(5);              // Texas and Montana land at about 5
    expect(snapZoom(STATE_BY_CODE.MT, PHONE)).toBeLessThan(5.6);
    // The ruling expects Rhode Island to stop at 10 too, but by its own fit rule the whole state fits at ~8.2.
    expect(snapZoom(STATE_BY_CODE.RI, PHONE)).toBeGreaterThan(7.8); expect(snapZoom(STATE_BY_CODE.RI, PHONE)).toBeLessThan(8.6);
    expect(snapZoom(STATE_BY_CODE.DC, PHONE)).toBe(10);              // DC stops at 10
    expect(snapZoom(STATE_BY_CODE.CO, { width: 375, height: 667, top: 112, bottom: 300 })).toBeGreaterThanOrEqual(5);
  });
});

describe('On the map now, and where the view is (ruling §1, §4)', () => {
  const utahColorado = [-110.369, 36.457, -108.226, 40.095]; // mostly Utah, Colorado east of -109.05, a corner of AZ/NM
  it('lists the states covering the view, largest share first, at most 3', () => {
    expect(viewShare(BY.UT, utahColorado)).toBeGreaterThan(viewShare(BY.CO, utahColorado));
    expect(statesOnMap(BY, utahColorado).map(s => s.code).slice(0, 2)).toEqual(['UT', 'CO']);
    expect(statesOnMap(BY, utahColorado).length).toBeLessThanOrEqual(3);
    expect(viewShare(BY.CO, [-106, 39, -105, 40])).toBeCloseTo(1, 5); // inside Colorado
  });
  it('knows when the picked state is out of view, and where a place is', () => {
    expect(stateInView('CO', [-111.5, 38.2, -110.3, 39.3], BY.CO)).toBe(false); // Utah only
    expect(stateInView('CO', [-109.5, 38.2, -108.5, 39.3], BY.CO)).toBe(true);
    expect(containsPoint('CO', [-105.27, 40.01], BY.CO)).toBe(true);   // Boulder
    expect(containsPoint('CO', [-109.55, 38.57], BY.CO)).toBe(false);  // Moab
    expect(containsPoint('MI', [-84.5, 46.3], BY.MI)).toBe(true);      // the Upper Peninsula
  });
});

describe('outside wash', () => {
  it('cuts every part of the state out of the world, holes wound opposite to the outer ring', () => {
    const wash = outsideOf(BY.MI), [world, ...holes] = wash.geometry.coordinates;
    const signed = ring => ring.reduce((sum, [x, y], i) => { const [x2, y2] = ring[(i + 1) % ring.length]; return sum + x * y2 - x2 * y; }, 0);
    expect(holes.length).toBe(BY.MI.geometry.coordinates.length);
    expect(signed(world)).toBeGreaterThan(0);
    for (const hole of holes) expect(signed(hole)).toBeLessThan(0);
  });
});

describe('filters', () => {
  it('sends the state and counts it once in the badge and the More sheet', () => {
    expect(filterParams(DEFAULT_FILTERS).state).toBeUndefined();
    expect(filterParams({ ...DEFAULT_FILTERS, state: 'CO' }).state).toBe('CO');
    expect(activeFilterCount(DEFAULT_FILTERS)).toBe(0);
    expect(activeFilterCount({ ...DEFAULT_FILTERS, state: 'CO' })).toBe(1);
    expect(moreFilterCount({ ...DEFAULT_FILTERS, state: 'CO', lanes2: true })).toBe(2);
  });
});
