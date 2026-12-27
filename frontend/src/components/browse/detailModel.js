// F3 road detail helpers. Geometry and layout logic is ported from the approved
// prototype (72479f3: src/model.js, serpe12-model.js, serpe14-layout.js) and
// adapted to the /api/roads/<id> payload.
import { SCALE } from './roadStyle';

export const DETAIL_FRACTION = .445; // 376 px at 844 (VISUAL.md §7, restyle 1.2)
export const DETAIL_MIN_PX = 376;    // the prototype's fixed Detail height; keeps the carousel card's ribbon, bracket and Best row above the footer at 360×740
export const SHEET_FOOTER = 80;
export const TOOL_CLEARANCE = 64 + 16; // locate/scale controls and Start/End pill clearance (prototype fit)
// S18 (design README §12): a road opens at the compact Scrub detent. Grabber 24 + header 44 + ribbon 64 + actions 60,
// plus the bottom safe area. At Scrub the camera fits the map between the top row and the sheet with 24 px top and
// bottom and 16 px sides; the map tools are hidden there, so TOOL_CLEARANCE doesn't apply.
export const SCRUB_PX = 192;
export const SCRUB_FIT = { side: 16, top: 24, bottom: 24 };
export const GRABBER_OVERHANG = 20; // the Scrub grabber's 44 px hit area overhangs the map by 20 px
export const detailHeight = viewport => Math.round(Math.max(DETAIL_MIN_PX, viewport * DETAIL_FRACTION));
const METERS_PER_MILE = 1609.344;
export const miles = meters => (meters / METERS_PER_MILE).toFixed(1);

/** The road's vertices as Leaflet [lat, lng] lines; a MultiLineString keeps its parts. */
export function detailLines(geometry) {
  if (!geometry) return [];
  const lines = geometry.type === 'LineString' ? [geometry.coordinates] : geometry.type === 'MultiLineString' ? geometry.coordinates : [];
  return lines.filter(line => line.length).map(line => line.map(([lon, lat]) => [lat, lon]));
}

/** Coloured map runs, one per display-run bucket change, from the API's heatmap segments. */
export function detailRuns(road) {
  return (road?.heatmap_segments || []).filter(run => SCALE[run.bucket - 1] && run.coordinates?.length > 1)
    .map(run => ({ step: run.bucket, points: run.coordinates }));
}

/** Where the road starts, for navigation hand-off ([lat, lng]). */
export function startPoint(road) {
  const lines = detailLines(road?.geometry);
  return lines[0]?.[0] || null;
}

/** CSS gradient for the ribbon: display runs over the scored length, in palette v2. */
export function ribbonGradient(road) {
  const total = road?.scored_length_m;
  const runs = (road?.display_runs || []).filter(([a, b, bucket]) => b > a && SCALE[bucket - 1]);
  if (!total || !runs.length) return 'none';
  const merged = [];
  for (const [start, end, bucket] of runs) {
    const last = merged[merged.length - 1];
    if (last && last.bucket === bucket && Math.abs(last.end - start) < 1e-6) last.end = end;
    else merged.push({ start, end, bucket });
  }
  const pct = value => `${Math.max(0, Math.min(100, value / total * 100)).toFixed(3)}%`;
  return `linear-gradient(90deg,${merged.map(run => `${SCALE[run.bucket - 1].color} ${pct(run.start)} ${pct(run.end)}`).join(',')})`;
}

/** The best-stretch window on the ribbon, as left/width percentages and a label. */
export function bestStretch(road) {
  const total = road?.scored_length_m, start = road?.best_stretch?.start_m, end = road?.best_stretch?.end_m;
  if (!total || !Number.isFinite(start) || !Number.isFinite(end) || end <= start) return null;
  const left = Math.max(0, start / total * 100), width = Math.min(100 - left, (end - start) / total * 100);
  return { left, width, label: `Best ${total < 2 * METERS_PER_MILE ? 'stretch' : '2 mi'} · ${miles(start)}–${miles(end)}` };
}

const SURFACE = { paved: 'Paved', mostly_paved: 'Mostly paved', mixed: 'Mixed surface', unpaved: 'Unpaved', unknown: 'Surface unknown' };
/** "2 lanes · Paved · ~25 mph limit"; missing values are left out, never invented. */
export function attributeLine(road) {
  const a = road?.attributes || road || {};
  const lanes = a.lanes_min && a.lanes_max && a.lanes_min !== a.lanes_max ? `${a.lanes_min}–${a.lanes_max} lanes`
    : a.lanes_min ? `${a.lanes_min} ${a.lanes_min === 1 ? 'lane' : 'lanes'}` : null;
  const surface = SURFACE[a.surface_class] ? SURFACE[a.surface_class] + (a.surface_assumed ? '*' : '') : null;
  const limit = Number.isFinite(a.maxspeed_mph) && a.maxspeed_mph > 0 ? `~${Math.max(5, Math.round(a.maxspeed_mph / 5) * 5)} mph limit` : null;
  return [lanes, surface, limit].filter(Boolean).join(' · ');
}

/** Directions to the start of the road in each supported navigation app (README Q6). */
export function navigationLinks(road) {
  const start = startPoint(road);
  if (!start) return [];
  const [lat, lng] = start.map(value => Number(value.toFixed(6)));
  return [
    { app: 'Google Maps', href: `https://www.google.com/maps/dir/?api=1&destination=${lat},${lng}&travelmode=driving` },
    { app: 'Apple Maps', href: `https://maps.apple.com/?daddr=${lat},${lng}&dirflg=d` },
    { app: 'Waze', href: `https://waze.com/ul?ll=${lat},${lng}&navigate=yes` },
  ];
}

/** /road/<id>?name=…&center=lon,lat. The name and center let a link outlive a reload (A1 stale-id ruling). */
export function roadPath(road) {
  const params = new URLSearchParams();
  const name = road?.title || road?.road_name || road?.ref;
  if (name) params.set('name', name);
  if (Array.isArray(road?.center) && road.center.length === 2) params.set('center', road.center.map(v => Number(v).toFixed(5)).join(','));
  const query = params.toString();
  return `/road/${encodeURIComponent(road.id)}${query ? `?${query}` : ''}`;
}

/** Reads a road deep link; null when the location is not one. */
export function parseRoadLocation(location) {
  const match = /^\/road\/([^/]+)\/?$/.exec(location.pathname || '');
  if (!match) return null;
  const params = new URLSearchParams(location.search || '');
  const center = (params.get('center') || '').split(',').map(Number);
  return { id: decodeURIComponent(match[1]), name: params.get('name') || null,
    center: center.length === 2 && center.every(Number.isFinite) ? center : null };
}

export const SAVED_KEY = 'serpe.savedRoads.v1';
export function readSaved(storage) {
  // QA D4: only object entries; a null or a string in the stored list must not blank the app on launch.
  try { const value = JSON.parse(storage?.getItem(SAVED_KEY) || '[]'); return Array.isArray(value) ? value.filter(item => item && typeof item === 'object' && !Array.isArray(item)) : []; }
  catch { return []; }
}
/** Replaces the device list; false when storage is blocked (private mode). */
export function writeSaved(storage, list) {
  try { if (!storage) return false; storage.setItem(SAVED_KEY, JSON.stringify(list)); return true; } catch { return false; }
}
/** Saves or removes a road locally with the name and center needed to find it again. */
export function toggleSaved(storage, road) {
  const saved = readSaved(storage), exists = saved.some(item => item.id === road.id);
  const next = exists ? saved.filter(item => item.id !== road.id)
    : [...saved, { id: road.id, name: road.title, subtitle: road.subtitle, center: road.center, path: roadPath(road), saved_at: new Date().toISOString() }];
  try { storage?.setItem(SAVED_KEY, JSON.stringify(next)); } catch { return { saved: exists, stored: false }; }
  return { saved: !exists, stored: true };
}

// Liang–Barsky clipping: a segment crossing the rectangle counts even when both endpoints are outside.
export function intersectsRect(a, b, rect) {
  let low = 0, high = 1;
  const dx = b.x - a.x, dy = b.y - a.y, p = [-dx, dx, -dy, dy], q = [a.x - rect.left, rect.right - a.x, a.y - rect.top, rect.bottom - a.y];
  for (let i = 0; i < 4; i++) {
    if (p[i] === 0) { if (q[i] < 0) return false; }
    else { const ratio = q[i] / p[i]; if (p[i] < 0) low = Math.max(low, ratio); else high = Math.min(high, ratio); if (low > high) return false; }
  }
  return true;
}
export function distanceToSegment(p, a, b) {
  const length = (b.x - a.x) ** 2 + (b.y - a.y) ** 2;
  const t = length ? Math.max(0, Math.min(1, ((p.x - a.x) * (b.x - a.x) + (p.y - a.y) * (b.y - a.y)) / length)) : 0;
  return Math.hypot(p.x - a.x - t * (b.x - a.x), p.y - a.y - t * (b.y - a.y));
}
/** Roads whose painted line passes within `radius` px of a tap, nearest first. */
export function roadsNear(roads, point, project, radius = 16) {
  return roads.map(road => {
    let best = Infinity;
    for (const line of detailLines(road.geometry)) {
      const p = line.map(project);
      for (let i = 1; i < p.length; i++) best = Math.min(best, distanceToSegment(point, p[i - 1], p[i]));
      if (p.length === 1) best = Math.min(best, Math.hypot(point.x - p[0].x, point.y - p[0].y));
    }
    return { road, distance: best };
  }).filter(item => item.distance <= radius).sort((a, b) => a.distance - b.distance).map(item => item.road);
}

function overlaps(a, b, padding = 0) { return a.left < b.right + padding && a.right > b.left - padding && a.top < b.bottom + padding && a.bottom > b.top - padding; }
function hitsRoad(points, rect, buffer) {
  const e = { left: rect.left - buffer, right: rect.right + buffer, top: rect.top - buffer, bottom: rect.bottom + buffer };
  return points.some((point, i) => {
    if (!i) return false;
    const a = points[i - 1];
    if (Math.max(a.x, point.x) < e.left || Math.min(a.x, point.x) > e.right || Math.max(a.y, point.y) < e.top || Math.min(a.y, point.y) > e.bottom) return false;
    return intersectsRect(a, point, e);
  });
}
/** Start/End pills offset perpendicular to the road ends, never over the road (prototype serpe14-layout). */
export function placeEndPills(points, area) {
  const labels = [];
  if (points.length < 2) return labels;
  for (const end of [false, true]) {
    const index = end ? points.length - 1 : 0, p = points[index];
    if (p.x < 0 || p.x > area.right + 12 || p.y < area.top - 8 || p.y > area.bottom + 50) continue;
    const tangents = [];
    for (const span of [8, 4, 2, 1, 0]) {
      let near = end ? index - 1 : 1;
      if (span === 0) near = end ? Math.max(0, index - 5) : Math.min(points.length - 1, 5);
      else while (near > 0 && near < points.length - 1 && Math.hypot(points[near].x - p.x, points[near].y - p.y) < span) near += end ? -1 : 1;
      const q = points[near], dx = end ? p.x - q.x : q.x - p.x, dy = end ? p.y - q.y : q.y - p.y, length = Math.hypot(dx, dy) || 1;
      tangents.push({ x: -dy / length, y: dx / length });
    }
    let chosen;
    search: for (const normal of tangents) {
      for (const distance of [...Array.from({ length: 33 }, (_, i) => 36 + i * 2), 112, 128, 144, 160, 176, 192, 208]) {
        for (const sign of [1, -1]) {
          const center = { x: p.x + normal.x * distance * sign, y: p.y + normal.y * distance * sign };
          for (const [x, y] of [[-26, -12], [0, -12], [-52, -12], [-26, 0], [-26, -24], [0, 0], [-52, 0], [0, -24], [-52, -24]]) {
            const rect = { left: center.x + x, right: center.x + x + 52, top: center.y + y, bottom: center.y + y + 24 };
            if (rect.left < area.left || rect.right > area.right || rect.top < area.top || rect.bottom > area.bottom) continue;
            if (hitsRoad(points, rect, 26) || labels.some(label => overlaps(label.rect, rect, 4))) continue;
            chosen = { text: end ? 'End' : 'Start', rect, offset: distance * sign };
            break search;
          }
        }
      }
    }
    // Last resort (F3 QA N2: the perpendicular search found no room on 2 of 96 real roads):
    // keep the no-overlap rule but relax the road clearance from 26 px to 21 px (above the
    // 12 px occlusion buffer and the rotated 28 px chevron's ~20 px half-extent, since the
    // chevron rides the road), then try rings around the end in 16 directions.
    if (!chosen) chosen = ringPlacement(points, p, area, labels, end);
    // v1 polish (F3/F4a QA): never fail. As the very last resort the pill may overlap the
    // road casing (e.g. a loop whose ends are 14 px apart at 360x740): 40 px along the
    // normal, clamped into the area, nudged off the other pill.
    if (!chosen) chosen = overlapPlacement(p, tangents[0], area, labels, end);
    if (chosen) labels.push(chosen);
  }
  return labels;
}
function overlapPlacement(p, normal, area, labels, end) {
  if (p.x < area.left - 52 || p.x > area.right + 52 || p.y < area.top - 24 || p.y > area.bottom + 24) return null;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  for (const distance of [40, -40, 64, -64, 88, -88]) {
    const cx = clamp(p.x + normal.x * distance, area.left + 26, area.right - 26), cy = clamp(p.y + normal.y * distance, area.top + 12, area.bottom - 12);
    const rect = { left: cx - 26, right: cx + 26, top: cy - 12, bottom: cy + 12 };
    if (!labels.some(label => overlaps(label.rect, rect, 4))) return { text: end ? 'End' : 'Start', rect, offset: distance, fallback: 'overlap' };
  }
  return null;
}
function ringPlacement(points, p, area, labels, end) {
  for (let radius = 48; radius <= 320; radius += 8) { // 48: clear of the rotated chevron at the road end
    for (let k = 0; k < 16; k++) {
      const angle = k * Math.PI / 8, cx = p.x + Math.cos(angle) * radius, cy = p.y + Math.sin(angle) * radius;
      const rect = { left: cx - 26, right: cx + 26, top: cy - 12, bottom: cy + 12 };
      if (rect.left < area.left || rect.right > area.right || rect.top < area.top || rect.bottom > area.bottom) continue;
      if (hitsRoad(points, rect, 21) || labels.some(label => overlaps(label.rect, rect, 4))) continue;
      return { text: end ? 'End' : 'Start', rect, offset: Math.round(radius), fallback: true };
    }
  }
  return null;
}

// SVG dash offsets reveal consecutive coloured runs in one continuous timeline;
// the ribbon reads the same progress through --serpe-reveal (prototype serpe13-motion).
export function drawRoad(container, duration, done) {
  const casing = container.querySelector('.serpe-draw-casing');
  const runs = [...container.querySelectorAll('.serpe-draw-run')].map(path => ({ path, length: path.getTotalLength() }));
  const total = runs.reduce((sum, run) => sum + run.length, 0);
  let frame, start;
  const clean = () => {
    cancelAnimationFrame(frame);
    for (const path of [casing, ...runs.map(run => run.path)].filter(Boolean)) { path.style.removeProperty('stroke-dasharray'); path.style.removeProperty('stroke-dashoffset'); }
    container.style.setProperty('--serpe-reveal', '100%'); container.dataset.reveal = '1';
  };
  function step(now) {
    start ??= now;
    const progress = Math.min(1, (now - start) / duration);
    let offset = 0;
    for (const { path, length } of runs) {
      path.style.strokeDasharray = `${length} ${length}`;
      path.style.strokeDashoffset = String(Math.max(0, length - Math.max(0, progress * total - offset)));
      offset += length;
    }
    if (casing) { const length = casing.getTotalLength(); casing.style.strokeDasharray = `${length} ${length}`; casing.style.strokeDashoffset = String(length * (1 - progress)); }
    container.style.setProperty('--serpe-reveal', `${progress * 100}%`); container.dataset.reveal = String(progress);
    if (progress < 1) frame = requestAnimationFrame(step); else { clean(); done(); }
  }
  container.style.setProperty('--serpe-reveal', '0%'); container.dataset.reveal = '0';
  frame = requestAnimationFrame(step);
  return clean;
}

// ----- F4a: scrubbing along the road (prototype model.js / serpe12-model.js / serpe13-motion.js) -----
const RAD = Math.PI / 180;
function haversine([lat1, lng1], [lat2, lng2]) {
  const a = Math.sin((lat2 - lat1) * RAD / 2) ** 2 + Math.cos(lat1 * RAD) * Math.cos(lat2 * RAD) * Math.sin((lng2 - lng1) * RAD / 2) ** 2;
  return 2 * 6371008.8 * Math.asin(Math.min(1, Math.sqrt(a)));
}
/**
 * The road as one polyline with cumulative distances in the API's metres
 * (display runs and the best stretch are measured along scored_length_m), so a
 * ribbon position and a map position always agree.
 */
export function roadTrack(road) {
  const points = detailLines(road?.geometry).flat();
  if (points.length < 2) return null;
  const raw = [0];
  for (let i = 1; i < points.length; i++) raw.push(raw[i - 1] + haversine(points[i - 1], points[i]));
  const total = raw.at(-1) || 1, length = road.scored_length_m || total;
  const runs = (road.display_runs || []).filter(([a, b, bucket]) => b > a && SCALE[bucket - 1]).map(([start, end, step], i) => ({ start, end, step,
    points: road.heatmap_segments?.[i]?.bucket === step && road.heatmap_segments[i].coordinates?.length > 1 ? road.heatmap_segments[i].coordinates : null }));
  return { points, distances: raw.map(d => d / total * length), length, runs };
}
function vertexBefore(track, distance) {
  let lo = 0, hi = track.distances.length - 1;
  while (lo + 1 < hi) { const mid = (lo + hi) >> 1; if (track.distances[mid] <= distance) lo = mid; else hi = mid; }
  return [lo, hi];
}
export function pointAt(track, distance) {
  const value = Math.max(0, Math.min(distance, track.length)), [lo, hi] = vertexBefore(track, value);
  const span = track.distances[hi] - track.distances[lo], ratio = span ? (value - track.distances[lo]) / span : 0;
  return track.points[lo].map((v, i) => v + (track.points[hi][i] - v) * ratio);
}
/** Compass bearing (degrees) of the road at a distance, from points 20 m either side. */
export function headingAt(track, distance) {
  const [lat1, lng1] = pointAt(track, Math.max(0, distance - 20)), [lat2, lng2] = pointAt(track, Math.min(track.length, distance + 20));
  const delta = (lng2 - lng1) * RAD, a = lat1 * RAD, b = lat2 * RAD;
  return (Math.atan2(Math.sin(delta) * Math.cos(b), Math.cos(a) * Math.sin(b) - Math.sin(a) * Math.cos(b) * Math.cos(delta)) / RAD + 360) % 360;
}
/** The display run under a distance: its step and the map points to brighten. */
export function segmentAt(track, distance) {
  const value = Math.max(0, Math.min(distance, track.length));
  let index = track.runs.findIndex(run => value >= run.start && value < run.end);
  if (index < 0) index = value >= track.length ? track.runs.length - 1 : 0;
  const run = track.runs[index];
  if (!run) return null;
  const points = run.points || [pointAt(track, run.start), ...track.points.filter((_, i) => track.distances[i] > run.start && track.distances[i] < run.end), pointAt(track, run.end)];
  return { index, step: run.step, points };
}
export function bestStretchPoints(track, road) {
  const start = road?.best_stretch?.start_m, end = road?.best_stretch?.end_m;
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return track.points;
  return [pointAt(track, start), ...track.points.filter((_, i) => track.distances[i] > start && track.distances[i] < end), pointAt(track, end)];
}
export const readoutText = (track, distance) => {
  const segment = segmentAt(track, distance);
  return segment ? `Mile ${miles(distance)} · ${SCALE[segment.step - 1].label}` : `Mile ${miles(distance)}`;
};
