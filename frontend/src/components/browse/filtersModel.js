// F5 filters: chips (Paved, Twistiness, Length, Drive time) and the More sheet
// (road type, lanes 2+, hide urban), as README "Search and filter model" and the
// approved prototype (72479f3). One object in the shell, mapped to /api/roads params.

export const TWISTINESS = ['Any twistiness', 'Flowing+', 'Twisty+', 'Very twisty+', 'Technical'];
// README Length chip: 2 / 5 / 10 / 20 mi (5, the API default, is the app default). No "Any":
// under the P4b cap a z5-7 view with no length floor walks all 1.7M roads (1-2.6 s p95).
export const LENGTHS = [2, 5, 10, 20];
export const DRIVE_TIMES = [0, 30, 60, 120];        // minutes; straight-line estimate at 45 mph ("est.")
export const ROAD_TYPES = {
  any: { label: 'Any road type', classes: null },
  state: { label: 'State highways', classes: ['trunk', 'primary', 'secondary'] },
  county: { label: 'County roads', classes: ['tertiary', 'unclassified'] },
};
const ALL_CLASSES = ['motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'unclassified', 'residential'];
// state (state-filter slice 02): a postal code from statesData, or null for all states.
export const DEFAULT_FILTERS = Object.freeze({ paved: true, minimum: 2, minLen: 5, driveMin: 0, roadType: 'any', lanes2: false, hideUrban: false, state: null });

export const lengthLabel = miles => `${miles} mi+`;
export const driveLabel = minutes => (!minutes ? 'Drive time' : minutes < 60 ? `≤ ${minutes} min` : `≤ ${minutes / 60} h`);

/** Road classes for the API; "Hide urban" removes residential (plan D10). Null means any. */
export function roadClasses(filters) {
  const base = ROAD_TYPES[filters.roadType]?.classes || (filters.hideUrban ? ALL_CLASSES : null);
  if (!base) return null;
  return filters.hideUrban ? base.filter(c => c !== 'residential') : base;
}

/** /api/roads parameters for a filter state; origin is [lon, lat] when location is known. */
export function filterParams(filters, origin) {
  const params = { min_step: filters.minimum, paved_only: Number(filters.paved), min_len_mi: filters.minLen };
  const classes = roadClasses(filters);
  if (classes) params.road_type = classes.join(',');
  if (filters.lanes2) params.lanes_2plus = 1;
  if (filters.state) params.state = filters.state;
  // Privacy (orch decision): the drive-time origin leaves the device rounded to 2 decimals (~1 km).
  if (filters.driveMin && origin) { params.max_away_min = filters.driveMin; params.origin = origin.map(v => v.toFixed(2)).join(','); }
  return params;
}

/**
 * The filter badge (Design ruling 2026-12-23, README §0 at 6499101): count only filters
 * changed from the defaults (Paved on, Flowing+, nothing else set); no badge at the
 * defaults; each control counts once; Hide urban isn't counted when Road type is County
 * or State highways, where it can't change the result.
 */
export function activeFilterCount(filters) {
  return Number(!filters.paved) + Number(filters.minimum !== DEFAULT_FILTERS.minimum) + Number(filters.minLen !== DEFAULT_FILTERS.minLen)
    + Number(filters.driveMin > 0) + Number(filters.roadType !== 'any') + Number(filters.lanes2) + Number(filters.hideUrban && filters.roadType === 'any')
    + Number(!!filters.state); // state-filter ruling §4: the state lives in the More sheet, so it counts once
}
export const moreFilterCount = filters => Number(filters.roadType !== 'any') + Number(filters.lanes2) + Number(filters.hideUrban) + Number(!!filters.state);

/** Applies an API zero-result suggestion ({filter, value}) as a one-tap fix (S5). */
export function applySuggestion(filters, suggestion) {
  switch (suggestion?.filter) {
    case 'min_len_mi': return { ...filters, minLen: Math.max(2, Number(suggestion.value) || 2) };
    case 'min_step': return { ...filters, minimum: Number(suggestion.value) || 1 };
    case 'paved_only': return { ...filters, paved: Boolean(suggestion.value) };
    case 'lanes_2plus': return { ...filters, lanes2: Boolean(suggestion.value) };
    case 'road_types': return { ...filters, roadType: 'any', hideUrban: false };
    case 'max_away_min': return { ...filters, driveMin: 0 };
    default: return filters;
  }
}
