// State filter (state-filter slice 02; design ruling design/state-filter/README.md at 15bac31).
// Pure helpers: the State list's search and "On the map now", the snap camera, and whether a
// point or the view is in the picked state. Outlines load on first use (loadOutlines).
import { STATES } from './statesData';

export { STATES };
export const STATE_BY_CODE = Object.fromEntries(STATES.map(state => [state.code, state]));
export const stateName = code => STATE_BY_CODE[code]?.name || code;

/** Ruling §1: a state matches when any word of its name starts with the text, or the text is its postal code. */
export function matchStates(query) {
  const text = query.trim().toLowerCase();
  if (!text) return STATES;
  return STATES.filter(state => state.code.toLowerCase() === text || state.name.toLowerCase().split(/\s+/).some(word => word.startsWith(text)));
}

// Web Mercator in world units (0..1); Leaflet's zoom z scales them by 256 * 2^z pixels.
const mx = lon => (lon + 180) / 360;
const my = lat => { const r = Math.max(-85, Math.min(85, lat)) * Math.PI / 180; return (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2; };
export const SNAP_ZOOM = { min: 5, max: 10 };

/**
 * Ruling §2: centre on the state's centre (its label point), at the closest zoom at which the whole state
 * (its fit box) fits around that centre in the map area that stays visible: between the chip row and the
 * half sheet, 24 px in from each edge. Clamped to app zoom 5-10, floored to the map's 0.1 zoom snap.
 * area: {width, height, top, bottom} in px of the map container (top: the chip row's bottom; bottom: the sheet's height).
 */
export function snapZoom(state, area, pad = 24) {
  const [w, s, e, n] = state.bounds, [cx, cy] = state.label;
  const halfWidth = area.width / 2 - pad, halfHeight = (area.height - area.top - area.bottom) / 2 - pad;
  const dx = Math.max(mx(cx) - mx(w), mx(e) - mx(cx)), dy = Math.max(my(cy) - my(n), my(s) - my(cy));
  const zoom = Math.log2(Math.min(halfWidth / (dx * 256), halfHeight / (dy * 256)));
  return Math.max(SNAP_ZOOM.min, Math.min(SNAP_ZOOM.max, Math.floor(zoom * 10 + 1e-9) / 10));
}

let outlines = null;
/** The simplified outlines (public/states/us-states-20m.json, ~38 KB gzipped), fetched once. */
export function loadOutlines(fetcher = fetch) {
  if (!outlines) {
    outlines = fetcher('/states/us-states-20m.json').then(response => {
      if (!response.ok) throw new Error(`states ${response.status}`);
      return response.json();
    }).then(data => Object.fromEntries(data.features.map(feature => [feature.properties.code, feature])))
      .catch(error => { outlines = null; throw error; });
  }
  return outlines;
}
export const resetOutlines = () => { outlines = null; };

const polygons = feature => feature.geometry.type === 'Polygon' ? [feature.geometry.coordinates] : feature.geometry.coordinates;

function insideRing(lon, lat, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if ((yi > lat) !== (yj > lat) && lon < (xj - xi) * (lat - yi) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
/** Whether [lon, lat] is in the state: its outline when loaded, else its fit box. */
export function containsPoint(code, [lon, lat], outline) {
  if (!outline) { const [w, s, e, n] = STATE_BY_CODE[code]?.bounds || []; return lon >= w && lon <= e && lat >= s && lat <= n; }
  return polygons(outline).some(([outer, ...holes]) => insideRing(lon, lat, outer) && !holes.some(hole => insideRing(lon, lat, hole)));
}

// Sutherland-Hodgman: a ring clipped to an axis-aligned box, in Mercator units.
function clipRing(ring, [x0, y0, x1, y1]) {
  let points = ring;
  for (const [inside, cut] of [
    [p => p[0] >= x0, (a, b) => [x0, a[1] + (b[1] - a[1]) * (x0 - a[0]) / (b[0] - a[0])]],
    [p => p[0] <= x1, (a, b) => [x1, a[1] + (b[1] - a[1]) * (x1 - a[0]) / (b[0] - a[0])]],
    [p => p[1] >= y0, (a, b) => [a[0] + (b[0] - a[0]) * (y0 - a[1]) / (b[1] - a[1]), y0]],
    [p => p[1] <= y1, (a, b) => [a[0] + (b[0] - a[0]) * (y1 - a[1]) / (b[1] - a[1]), y1]],
  ]) {
    const next = [];
    points.forEach((current, i) => {
      const previous = points[(i + points.length - 1) % points.length];
      if (inside(current)) { if (!inside(previous)) next.push(cut(previous, current)); next.push(current); }
      else if (inside(previous)) next.push(cut(previous, current));
    });
    points = next;
    if (!points.length) break;
  }
  return points;
}
const area = ring => Math.abs(ring.reduce((sum, [x, y], i) => { const [x2, y2] = ring[(i + 1) % ring.length]; return sum + x * y2 - x2 * y; }, 0)) / 2;

/** The share of a view [west, south, east, north] that the state covers (0..1), in screen (Mercator) area. */
export function viewShare(outline, [west, south, east, north]) {
  const box = [mx(west), my(north), mx(east), my(south)], total = (box[2] - box[0]) * (box[3] - box[1]);
  if (!(total > 0)) return 0;
  let covered = 0;
  for (const [outer, ...holes] of polygons(outline)) {
    const project = ring => ring.map(([lon, lat]) => [mx(lon), my(lat)]);
    covered += area(clipRing(project(outer), box)) - holes.reduce((sum, hole) => sum + area(clipRing(project(hole), box)), 0);
  }
  return Math.min(1, covered / total);
}

const overlaps = ([w, s, e, n], [w2, s2, e2, n2]) => w <= e2 && e >= w2 && s <= n2 && n >= s2;
/** Ruling §1 "On the map now": the states covering the view, largest share first, at most 3. */
export function statesOnMap(byCode, view, limit = 3) {
  if (!byCode || !view) return [];
  return STATES.filter(state => byCode[state.code] && overlaps(state.bounds, view) || state.code === 'AK' && byCode.AK && overlaps([-180, 51, -129, 72], view))
    .map(state => ({ state, share: viewShare(byCode[state.code], view) }))
    .filter(entry => entry.share > 0).sort((a, b) => b.share - a.share).slice(0, limit).map(entry => entry.state);
}

/** Whether any part of the state is in the view (the panned-away empty state, ruling §4). */
export const stateInView = (code, view, outline) => outline ? viewShare(outline, view) > 0 : overlaps(STATE_BY_CODE[code]?.bounds || [0, 0, 0, 0], view);
