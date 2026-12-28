import { describe, expect, it } from 'vitest';
import { MAX_MERGE, cleanForMerge, displayEntry, firstName, initials, sortSaved } from './savedModel';

describe('cleanForMerge (A03 review N2: the merge is all-or-nothing, so the device list is cleaned first)', () => {
  it('sends one entry per road, keeping the earliest date and filling gaps', () => {
    const { batches, dropped } = cleanForMerge([
      { id: 'a', name: 'A', saved_at: '2026-05-01T00:00:00Z' },
      { id: 'a', subtitle: 'sub', center: [-105, 39], saved_at: '2026-04-01T00:00:00Z' },
      { id: 'b', name: 'B', saved_at: '2026-06-01T00:00:00Z', path: '/road/b' },
    ]);
    expect(dropped).toBe(0);
    expect(batches).toEqual([[
      { id: 'b', name: 'B', subtitle: null, center: null, saved_at: '2026-06-01T00:00:00.000Z' },
      { id: 'a', name: 'A', subtitle: 'sub', center: [-105, 39], saved_at: '2026-04-01T00:00:00.000Z' },
    ]]);
  });

  it('drops what the server would reject instead of failing the whole merge', () => {
    const { batches, dropped } = cleanForMerge([
      null, 'x', { id: '' }, { id: 7 }, { id: 'x'.repeat(201) }, { id: 'bell\u0007' }, { id: 'nbsp id' }, { id: 'line ' },
      { id: 'ok', name: 5, subtitle: 'y'.repeat(400), center: [200, 0], saved_at: 'yesterday' },
      { id: 'spaces are fine' },
    ]);
    expect(dropped).toBe(8);
    expect(batches[0]).toEqual([{ id: 'ok', name: null, subtitle: 'y'.repeat(300), center: null }, { id: 'spaces are fine', name: null, subtitle: null, center: null }]);
  });

  it('splits more than the server limit into batches instead of cutting any off', () => {
    const list = Array.from({ length: MAX_MERGE + 5 }, (_, i) => ({ id: `r${i}`, saved_at: new Date(Date.UTC(2026, 0, 1, 0, 0, i)).toISOString() }));
    const { batches } = cleanForMerge(list);
    expect(batches.map(batch => batch.length)).toEqual([MAX_MERGE, 5]);
    expect(new Set(batches.flat().map(road => road.id)).size).toBe(MAX_MERGE + 5);
  });

  it('drops dates outside years 0001-9999, which the server would reject (QA D3)', () => {
    const dates = ['0000-01-01', '0000-01-01T00:00:00Z', '-000001-01-01T00:00:00.000Z', '+275760-09-13T00:00:00.000Z', '0001-01-01T00:00:00Z', '9999-12-31T23:59:59Z'];
    const { batches } = cleanForMerge(dates.map((saved_at, i) => ({ id: `d${i}`, saved_at })));
    const kept = Object.fromEntries(batches[0].map(road => [road.id, road.saved_at]));
    expect(kept).toEqual({ d0: undefined, d1: undefined, d2: undefined, d3: undefined, d4: '0001-01-01T00:00:00.000Z', d5: '9999-12-31T23:59:59.000Z' });
    for (const value of Object.values(kept).filter(Boolean)) expect(value).toMatch(/^\d{4}-\d{2}-\d{2}T/);
  });

  it('handles an empty or corrupt list', () => {
    expect(cleanForMerge([])).toEqual({ batches: [], dropped: 0 });
    expect(cleanForMerge(null)).toEqual({ batches: [], dropped: 0 });
  });
});

describe('Saved list helpers', () => {
  const items = [{ id: 'a', name: 'beta', saved_at: '2026-01-01' }, { id: 'b', name: 'Alpha', saved_at: '2026-03-01' }, { id: 'c', name: 'gamma', saved_at: '2026-02-01' }];
  it('sorts Recent, Name and Twistiest', () => {
    expect(sortSaved(items, 'recent').map(i => i.id)).toEqual(['b', 'c', 'a']);
    expect(sortSaved(items, 'name').map(i => i.id)).toEqual(['b', 'a', 'c']);
    expect(sortSaved(items, 'twistiest', new Map([['a', { peak_density: 900 }], ['c', { peak_density: 1500 }]])).map(i => i.id)).toEqual(['c', 'a', 'b']);
  });
  it('names and initials for the account control', () => {
    expect(initials({ name: 'Alex Rivera' })).toBe('AR');
    expect(initials({ email: 'sam@example.com' })).toBe('SE');
    expect(initials({})).toBe('?');
    expect(firstName({ name: 'Alex Rivera' })).toBe('Alex');
    expect(firstName({ email: 'sam@example.com' })).toBe('sam@example.com');
  });
});

describe('displayEntry (A04 review item 2)', () => {
  it('turns a malformed name or subtitle into a string or null, so the Saved list renders and sorts', () => {
    expect(displayEntry({ id: 'a', name: { x: 1 }, subtitle: 5 })).toEqual({ id: 'a', name: null, subtitle: '5' });
    expect(displayEntry({ id: 'b', name: ['n'], subtitle: true })).toEqual({ id: 'b', name: null, subtitle: null });
    expect(displayEntry({ id: 'c', name: 'Road', subtitle: 'Sub', path: '/road/c' })).toEqual({ id: 'c', name: 'Road', subtitle: 'Sub', path: '/road/c' });
    const list = [{ id: 'a', name: { x: 1 } }, { id: 'b', name: 'Beta' }].map(displayEntry);
    expect(sortSaved(list, 'name').map(i => i.id)).toEqual(['a', 'b']);
  });
});
