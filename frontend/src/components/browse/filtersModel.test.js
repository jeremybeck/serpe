import { describe, it, expect } from 'vitest';
import { DEFAULT_FILTERS, LENGTHS, activeFilterCount, applySuggestion, filterParams, roadClasses } from './filtersModel';

describe('F5 filters model', () => {
  it('defaults: paved, Flowing+, 5 mi; no badge at the defaults (ruling 6499101)', () => {
    expect(filterParams(DEFAULT_FILTERS)).toEqual({ min_step: 2, paved_only: 1, min_len_mi: 5 });
    expect(activeFilterCount(DEFAULT_FILTERS)).toBe(0);
  });
  it('length never goes below 2 mi (no "Any length" in the app)', () => {
    expect(LENGTHS).toEqual([2, 5, 10, 20]);
    expect(applySuggestion(DEFAULT_FILTERS, { filter: 'min_len_mi', value: 0 }).minLen).toBe(2);
    expect(applySuggestion(DEFAULT_FILTERS, { filter: 'min_len_mi', value: 2 }).minLen).toBe(2);
  });
  it('road type and hide urban map to API road classes (hide urban drops residential)', () => {
    expect(roadClasses(DEFAULT_FILTERS)).toBeNull();
    expect(roadClasses({ ...DEFAULT_FILTERS, roadType: 'state' })).toEqual(['trunk', 'primary', 'secondary']);
    expect(roadClasses({ ...DEFAULT_FILTERS, roadType: 'county', hideUrban: true })).toEqual(['tertiary', 'unclassified']);
    expect(roadClasses({ ...DEFAULT_FILTERS, hideUrban: true })).toEqual(['motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'unclassified']);
    expect(filterParams({ ...DEFAULT_FILTERS, roadType: 'state', lanes2: true })).toMatchObject({ road_type: 'trunk,primary,secondary', lanes_2plus: 1 });
  });
  it('drive time needs an origin and sends it as lon,lat', () => {
    expect(filterParams({ ...DEFAULT_FILTERS, driveMin: 60 })).not.toHaveProperty('max_away_min');
    // Privacy: ~1 km (2 decimals) leaves the device.
    expect(filterParams({ ...DEFAULT_FILTERS, driveMin: 60 }, [-105.221104, 39.755512])).toMatchObject({ max_away_min: 60, origin: '-105.22,39.76' });
  });
  it('badge: the Design ruling worked examples (README §0 at 6499101)', () => {
    expect(activeFilterCount(DEFAULT_FILTERS)).toBe(0);                                     // no badge at the defaults
    expect(activeFilterCount({ ...DEFAULT_FILTERS, minimum: 4, minLen: 10 })).toBe(2);       // S4 reads 2
    expect(activeFilterCount({ ...DEFAULT_FILTERS, minimum: 1 })).toBe(1);                   // Any twistiness counts
    expect(activeFilterCount({ ...DEFAULT_FILTERS, paved: false })).toBe(1);                 // Paved turned off counts
    expect(activeFilterCount({ ...DEFAULT_FILTERS, driveMin: 30, lanes2: true })).toBe(2);   // each control once
    expect(activeFilterCount({ ...DEFAULT_FILTERS, hideUrban: true })).toBe(1);              // Hide urban with Any road type counts
    expect(activeFilterCount({ ...DEFAULT_FILTERS, roadType: 'county', hideUrban: true })).toBe(1); // ...but not with County
    expect(activeFilterCount({ ...DEFAULT_FILTERS, roadType: 'state', hideUrban: true })).toBe(1);  // ...or State highways
  });
  it('applies each zero-result suggestion as a one-tap fix', () => {
    expect(applySuggestion({ ...DEFAULT_FILTERS, minimum: 5 }, { filter: 'min_step', value: 1 }).minimum).toBe(1);
    expect(applySuggestion(DEFAULT_FILTERS, { filter: 'paved_only', value: false }).paved).toBe(false);
    expect(applySuggestion({ ...DEFAULT_FILTERS, roadType: 'state', hideUrban: true }, { filter: 'road_types', value: [] })).toMatchObject({ roadType: 'any', hideUrban: false });
    expect(applySuggestion({ ...DEFAULT_FILTERS, driveMin: 30 }, { filter: 'max_away_min', value: 0 }).driveMin).toBe(0);
  });
});
