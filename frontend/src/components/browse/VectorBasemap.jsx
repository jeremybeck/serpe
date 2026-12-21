import { useEffect } from 'react';
import { useMap } from 'react-leaflet';
import { maplibreGL } from '@maplibre/maplibre-gl-leaflet';
import { setWorkerUrl } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import 'maplibre-gl/dist/maplibre-gl.css';
setWorkerUrl(workerUrl);
export default function VectorBasemap({ onError }) {
  const map = useMap();
  useEffect(() => {
    const layer = maplibreGL({
      style: import.meta.env.VITE_BASEMAP_STYLE || 'https://tiles.openfreemap.org/styles/positron',
      attributionControl: false,
    }).addTo(map);
    const gl = layer.getMaplibreMap();
    const error = () => onError(true), loaded = () => onError(false);
    gl.on('error', error); gl.on('load', loaded);
    return () => { gl.off('error', error); gl.off('load', loaded); map.removeLayer(layer); };
  }, [map, onError]);
  return null;
}
