// State lines and the picked state's emphasis as MapLibre layers in the basemap (design ruling §5).
// They sit under the place labels and, being basemap, under every Leaflet road overlay.
// MapLibre zoom = app zoom - 1 under maplibre-gl-leaflet: the ruling's widths are in app zoom.

const NOT_MARITIME = ['!=', ['get', 'maritime'], 1];
// 0.8 px at app z4, 1.2 at z7, 1.6 at z10, 2 from z14.
export const STATE_LINE_WIDTH = ['interpolate', ['linear'], ['zoom'], 3, 0.8, 6, 1.2, 9, 1.6, 13, 2];
// The picked state's outline: 2 px up to app z7, 3 px from z10.
export const SELECTED_WIDTH = ['interpolate', ['linear'], ['zoom'], 6, 2, 9, 3];
const firstSymbol = gl => gl.getStyle()?.layers?.find(layer => layer.type === 'symbol')?.id;

/**
 * Positron draws state lines only from app z9, dotted like county lines. Take admin level 4 out of that
 * layer (county lines stay dotted) and draw states solid, warm grey #8C877E, from the minimum zoom.
 * Returns false, changing nothing, for a style without positron's boundary layer (tests, an override).
 */
export function addStateLines(gl) {
  const layers = gl.getStyle()?.layers || [], boundary = layers.find(layer => layer['source-layer'] === 'boundary');
  if (!boundary || gl.getLayer('serpe-state-lines')) return false;
  if (gl.getLayer('boundary_3')) {
    gl.setFilter('boundary_3', ['all', ['==', ['typeof', ['get', 'admin_level']], 'number'], ['>=', ['get', 'admin_level'], 5],
      ['<=', ['get', 'admin_level'], 6], NOT_MARITIME, ['!=', ['get', 'disputed'], 1], ['!', ['has', 'claimed_by']]]);
  }
  gl.addLayer({ id: 'serpe-state-lines', type: 'line', source: boundary.source, 'source-layer': 'boundary',
    filter: ['all', ['==', ['get', 'admin_level'], 4], NOT_MARITIME], layout: { 'line-join': 'round', 'line-cap': 'round' },
    paint: { 'line-color': '#8C877E', 'line-width': STATE_LINE_WIDTH } }, firstSymbol(gl));
  return true;
}

const signedArea = ring => ring.reduce((sum, [x, y], i) => { const [x2, y2] = ring[(i + 1) % ring.length]; return sum + x * y2 - x2 * y; }, 0) / 2;
const wound = (ring, ccw) => (signedArea(ring) > 0) === ccw ? ring : [...ring].reverse();

/** The faint wash: the world with the state's polygons cut out (outer ring counter-clockwise, holes clockwise). */
export function outsideOf(outline) {
  const parts = outline.geometry.type === 'Polygon' ? [outline.geometry.coordinates] : outline.geometry.coordinates;
  const world = [[-180, -85], [180, -85], [180, 85], [-180, 85], [-180, -85]];
  return { type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [world, ...parts.map(([outer]) => wound(outer, false))] } };
}

/** Racing green outline (#14532D at 70%) and ink at 7% outside the picked state; both removed with null. */
export function setStateEmphasis(gl, outline) {
  for (const id of ['serpe-state-selected', 'serpe-state-wash']) if (gl.getLayer(id)) gl.removeLayer(id);
  for (const id of ['serpe-state-selected', 'serpe-state-outside']) if (gl.getSource(id)) gl.removeSource(id);
  if (!outline) return;
  const before = firstSymbol(gl), lines = gl.getLayer('serpe-state-lines') ? 'serpe-state-lines' : before;
  gl.addSource('serpe-state-outside', { type: 'geojson', data: outsideOf(outline) });
  gl.addLayer({ id: 'serpe-state-wash', type: 'fill', source: 'serpe-state-outside', paint: { 'fill-color': '#111114', 'fill-opacity': 0.07 } }, lines);
  gl.addSource('serpe-state-selected', { type: 'geojson', data: outline });
  gl.addLayer({ id: 'serpe-state-selected', type: 'line', source: 'serpe-state-selected', layout: { 'line-join': 'round' },
    paint: { 'line-color': '#14532D', 'line-opacity': 0.7, 'line-width': SELECTED_WIDTH } }, before);
}
