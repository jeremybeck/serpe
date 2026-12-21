// Approved restyle 1.5, 72479f3: prototypes/road-browse/src/model.js.
export const SCALE = [
  { label: 'Relaxed', color: '#9AA0A6', weight: 2 },
  { label: 'Flowing', color: '#FAD33D', weight: 3 },
  { label: 'Twisty', color: '#D9600B', weight: 4 },
  { label: 'Very twisty', color: '#A01040', weight: 5 },
  { label: 'Technical', color: '#3A0E60', weight: 5 },
];
export const READOUT_BAND_HEIGHT = 44;
export const FRONT_RANGE = [39.83, -105.40];
export function roadStyle(road) {
  const style = SCALE[road.label_step - 1];
  if (!style) return null;
  return { ...style, opacity: ['unpaved', 'mixed'].includes(road.surface_class) ? .45 : 1,
    dashArray: road.surface_class === 'unknown' ? '8 6' : undefined };
}
export function roadPositions(geometry) {
  if (!geometry || !['LineString', 'MultiLineString'].includes(geometry.type)) return [];
  const lines = geometry.type === 'LineString' ? [geometry.coordinates] : geometry.coordinates;
  return lines.map(line => line.map(([lon, lat]) => [lat, lon]));
}
