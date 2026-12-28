import { useEffect, useRef, useState } from 'react';
import { useMap } from 'react-leaflet';
import { maplibreGL } from '@maplibre/maplibre-gl-leaflet';
import { setWorkerUrl } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import 'maplibre-gl/dist/maplibre-gl.css';
import { addStateLines, setStateEmphasis } from './stateLayers';
setWorkerUrl(workerUrl);

/** The positron basemap, with state lines at every zoom and the picked state's emphasis (state-filter slice 02). */
export default function VectorBasemap({ onError, selectedOutline = null }) {
  const map = useMap(), glRef = useRef(null), [ready, setReady] = useState(false);
  useEffect(() => {
    const layer = maplibreGL({
      style: import.meta.env.VITE_BASEMAP_STYLE || 'https://tiles.openfreemap.org/styles/positron',
      attributionControl: false,
    }).addTo(map);
    const gl = layer.getMaplibreMap();
    glRef.current = gl;
    const error = () => onError(true), loaded = () => { addStateLines(gl); setReady(true); onError(false); };
    gl.on('error', error); gl.on('load', loaded);
    if (import.meta.env.DEV) window.__serpeGl = gl; // e2e layer checks only
    return () => { gl.off('error', error); gl.off('load', loaded); glRef.current = null; setReady(false); map.removeLayer(layer); };
  }, [map, onError]);
  useEffect(() => { if (ready && glRef.current) setStateEmphasis(glRef.current, selectedOutline); }, [ready, selectedOutline]);
  return null;
}
