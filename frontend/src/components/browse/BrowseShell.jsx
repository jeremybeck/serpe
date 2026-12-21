import React, { useCallback, useEffect, useRef, useState } from 'react';
import { MapContainer, GeoJSON, Polyline, useMapEvents } from 'react-leaflet';
import { Navigation, Info } from 'lucide-react';
import 'leaflet/dist/leaflet.css';
import '@fontsource/barlow-semi-condensed/600.css';
import '@fontsource/barlow-semi-condensed/700.css';
import { getViewportRoads } from '../../services/api';
import VectorBasemap from './VectorBasemap';
import { FRONT_RANGE, READOUT_BAND_HEIGHT, SCALE, roadPositions, roadStyle } from './roadStyle';
import { SerpeMark, Switchback } from './Brand';
import './browse.css';

function Viewport({ onView, mapRef }) {
  const map = useMapEvents({ moveend: () => onView(map) });
  useEffect(() => { mapRef.current = map; onView(map); return () => { mapRef.current = null; }; }, [map, mapRef, onView]);
  return null;
}

export default function BrowseShell({ coverage }) {
  const mapRef = useRef(null), coverageRef = useRef(null), sequence = useRef(0);
  const [view, setView] = useState(null), [roads, setRoads] = useState([]), [count, setCount] = useState(0);
  const [loading, setLoading] = useState(true), [error, setError] = useState(''), [retry, setRetry] = useState(0);
  const [paved, setPaved] = useState(true), [minimum, setMinimum] = useState(2);
  const [legend, setLegend] = useState(false), [attribution, setAttribution] = useState(false);
  const [locationNote, setLocationNote] = useState(''), [basemapError, setBasemapError] = useState(false);
  const [outsideCoverage, setOutsideCoverage] = useState(false);
  const moveOptions = () => ({ animate: !window.matchMedia('(prefers-reduced-motion: reduce)').matches });
  const onView = useCallback(map => {
    const b = map.getBounds();
    const coverageBounds = coverageRef.current?.getBounds();
    if (coverageBounds?.isValid()) setOutsideCoverage(!coverageBounds.intersects(b));
    setView({ bbox: [Math.max(-180, b.getWest()), Math.max(-90, b.getSouth()),
      Math.min(180, b.getEast()), Math.min(90, b.getNorth())].join(','), zoom: map.getZoom() });
  }, []);
  useEffect(() => {
    if (!view) return;
    const controller = new AbortController(), request = ++sequence.current;
    const timer = setTimeout(async () => {
      setLoading(true); setError('');
      try {
        const result = await getViewportRoads({ ...view, min_step: minimum, paved_only: Number(paved) }, controller.signal);
        if (!controller.signal.aborted && request === sequence.current) { setRoads(result.roads); setCount(result.count); }
      } catch {
        if (!controller.signal.aborted && request === sequence.current) setError('Roads could not be refreshed.');
      } finally {
        if (!controller.signal.aborted && request === sequence.current) setLoading(false);
      }
    }, 400);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [view, minimum, paved, retry]);

  const locate = useCallback(() => {
    const fallback = () => {
      mapRef.current?.setView(FRONT_RANGE, 10, moveOptions());
      setLocationNote('Location unavailable. Showing Colorado Front Range.');
    };
    if (!navigator.geolocation) return fallback();
    setLocationNote('Finding your location…');
    navigator.geolocation.getCurrentPosition(position => {
      mapRef.current?.setView([position.coords.latitude, position.coords.longitude], 10, moveOptions());
      setLocationNote('Showing roads near you.');
    }, fallback, { timeout: 8000, maximumAge: 60000 });
  }, []);
  useEffect(() => { locate(); }, [locate]);

  const visible = roads.filter(road => road.label_step >= minimum && (!paved || ['paved', 'mostly_paved'].includes(road.surface_class)));
  return <main className="browse-shell" aria-label="Serpe road map" data-road-count={visible.length}
    data-zoom={view?.zoom} aria-busy={loading} style={{ '--readout-band-height': `${READOUT_BAND_HEIGHT}px` }}>
    <MapContainer className="browse-map" center={FRONT_RANGE} zoom={10} minZoom={3} maxZoom={18}
      maxBounds={[[-85,-180],[85,180]]} maxBoundsViscosity={1} zoomControl={false} attributionControl={false} preferCanvas>
      <VectorBasemap onError={setBasemapError} />
      <Viewport onView={onView} mapRef={mapRef} />
      <GeoJSON ref={coverageRef} data={coverage} interactive={false} style={{ color: '#62666B', weight: 1.5, dashArray: '6 6', fill: false }} />
      {visible.map(road => {
        const style = roadStyle(road);
        if (!style) return null;
        return <React.Fragment key={road.id}>
          <Polyline positions={roadPositions(road.geometry)} interactive={false}
            pathOptions={{ ...style, color: '#1F2328', weight: style.weight + 3, opacity: .4 * style.opacity }} />
          <Polyline positions={roadPositions(road.geometry)} interactive={false} pathOptions={style} />
        </React.Fragment>;
      })}
    </MapContainer>
    <header className="browse-top">
      <div className="browse-capsule browse-glass">
        <button className="browse-brand" aria-label="Serpe" onClick={() => mapRef.current?.setView(FRONT_RANGE, 10, moveOptions())}><SerpeMark /></button>
        <span className="browse-placeholder">Roads near you</span>
      </div>
      <div className="browse-readout-band" aria-hidden="true" />
      <div className="browse-chips" aria-label="Road visibility">
        <button aria-pressed={paved} onClick={() => setPaved(value => !value)}>{paved ? 'Paved ✓' : 'Any surface'}</button>
        <button aria-pressed={minimum === 2} onClick={() => setMinimum(value => value === 2 ? 1 : 2)}>{minimum === 2 ? 'Flowing+' : 'Any twistiness'}</button>
      </div>
    </header>
    <div className="browse-notices" aria-live="polite">
      {view?.zoom <= 7 && <p className="browse-notice">Zoom in to see more roads</p>}
      {error && <p className="browse-notice" role="alert">{error} <button onClick={() => setRetry(value => value + 1)}>Retry</button></p>}
      {basemapError && <p className="browse-notice">Basemap unavailable. Roads are still shown.</p>}
    </div>
    {legend && <section className="browse-legend browse-glass" aria-label="Twistiness scale">
      {SCALE.map((step, i) => <div key={step.label}><span className="browse-step" style={{ background: step.color, color: i < 2 ? '#111114' : '#fff' }}>{i + 1}</span>{step.label}</div>)}
    </section>}
    <button className="browse-scale browse-glass" aria-expanded={legend} onClick={() => setLegend(value => !value)}>
      <span className="browse-pips" aria-hidden="true">{SCALE.map(step => <i key={step.label} style={{ background: step.color }} />)}</span>Scale
    </button>
    <div className="browse-tools">
      <button className="browse-glass browse-locate" aria-label="Locate me" onClick={locate}><Navigation size={21} /></button>
      <button className="browse-glass" aria-label="Map attribution" aria-expanded={attribution} onClick={() => setAttribution(value => !value)}><Info size={19} /></button>
    </div>
    <section className="browse-summary" aria-live="polite">
      {!loading && !error && !visible.length ? <div className="browse-empty"><Switchback /><h1>{outsideCoverage ? 'Outside road coverage' : 'No roads in this view'}</h1><p>{outsideCoverage ? 'Explore the outlined coverage area to find roads.' : 'Explore another area or show more roads.'}</p>
        <button onClick={() => { setPaved(false); setMinimum(1); }}>Show all surfaces and steps</button>
        <button onClick={() => { const bounds = coverageRef.current?.getBounds(); if (bounds?.isValid()) mapRef.current?.fitBounds(bounds, moveOptions()); }}>View coverage</button>
      </div> : <h1>{loading ? (visible.length ? `${visible.length} roads · Updating…` : 'Finding roads…') : `${count.toLocaleString()} roads in view`}</h1>}
      {locationNote && <p className="browse-location">{locationNote}</p>}
    </section>
    <div className="browse-attribution" data-expanded={attribution}>
      <a href="https://openfreemap.org">OpenFreeMap</a> · <a href="https://openmaptiles.org">OpenMapTiles</a> · © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>
    </div>
  </main>;
}
