import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import L from 'leaflet';
import { MapContainer, GeoJSON, Polyline, CircleMarker, useMapEvents } from 'react-leaflet';
import { Navigation, Info, ChevronDown, Maximize2 } from 'lucide-react';
import 'leaflet/dist/leaflet.css';
import '@fontsource/barlow-semi-condensed/600.css';
import '@fontsource/barlow-semi-condensed/700.css';
import { getRoadDetail, getViewportRoads } from '../../services/api';
import VectorBasemap from './VectorBasemap';
import { FRONT_RANGE, READOUT_BAND_HEIGHT, SCALE, roadPositions, roadStyle } from './roadStyle';
import { SerpeMark, Switchback } from './Brand';
import RoadSheet from './RoadSheet';
import { Step } from './RoadDetail';
import SearchBox from './SearchBox';
import { FilterButton, FilterChips, FilterSheets } from './Filters';
import { DEFAULT_FILTERS, applySuggestion, filterParams } from './filtersModel';
import { GRABBER_OVERHANG, SCRUB_FIT, SCRUB_PX, TOOL_CLEARANCE, bestStretch, bestStretchPoints, detailHeight, detailLines, detailRuns, drawRoad, headingAt, miles, parseRoadLocation, placeEndPills,
  pointAt, readoutText, roadPath, roadTrack, roadsNear, segmentAt } from './detailModel';
import { RoadViewport, useGlidingDistance, useReadoutSpring, useReducedMotion } from './heroMotion';
import { AccountControl, AccountPanels, AccountProvider, AccountToast, useAccount } from './Account';
import { sortSaved } from './savedModel';
import { STATE_BY_CODE, containsPoint, loadOutlines, snapZoom, stateInView, stateName } from './statesModel';
import './browse.css';

// The selected road is drawn in SVG so its runs can draw in with dash offsets;
// browse roads stay on the shared canvas.
const svgRenderer = L.svg({ padding: .5 });
const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function Viewport({ onView, mapRef, onTap, onMoveStart }) {
  const map = useMapEvents({ moveend: () => onView(map), movestart: () => onMoveStart?.(), click: event => onTap(map, event.containerPoint) });
  useEffect(() => {
    mapRef.current = map; onView(map);
    if (import.meta.env.DEV) window.__serpeMap = map; // e2e geometry checks only
    return () => { mapRef.current = null; };
  }, [map, mapRef, onView]);
  return null;
}

/** A04: the account layer (sign-in, saves, notices) wraps the whole browse shell. */
export default function BrowseShell(props) {
  return <AccountProvider><Browse {...props} /></AccountProvider>;
}

function Browse({ coverage }) {
  const account = useAccount();
  // A04 Saved mode (ruling §1): the sheet and the map show every saved road, ignoring the viewport and filters.
  const [savedMode,setSavedMode] = useState(false), [savedSort,setSavedSort] = useState('recent');
  const [savedDetails,setSavedDetails] = useState(() => new Map()), savedFitted = useRef(false), savedReturn = useRef(null);
  const mapRef = useRef(null), coverageRef = useRef(null), sequence = useRef(0);
  const locationAnchor = useRef(null), locationSequence = useRef(0), locationTimer = useRef(null);
  const [container,setContainer] = useState(null), [snap,setSnap] = useState(.45);
  const [desktop,setDesktop] = useState(()=>window.matchMedia('(min-width:768px)').matches);
  const [height,setHeight] = useState(window.innerHeight);
  const [bottomInset,setBottomInset] = useState(0);
  // F3 selection: {id, request:{id,name,center}, summary, road, status:'loading'|'ready'|'error'|'missing', missing}.
  const initialLink = useRef(parseRoadLocation(window.location));
  const [selection,setSelection] = useState(null), [chooser,setChooser] = useState(null), [lastSelected,setLastSelected] = useState(null);
  const [arrival,setArrival] = useState('ready'), [viewTick,setViewTick] = useState(0);
  // F4a: scrub position (metres along the scored length), best-stretch focus and the step tick.
  const [distance,setDistance] = useState(0), [bestView,setBestView] = useState(false), [tick,setTick] = useState(0);
  // S18 follow-up: the camera left the fitted view by hand (pan or zoom). Moves our own fits start are ignored.
  const [freeView,setFreeView] = useState(false), fittingUntil = useRef(0);
  const lastStep = useRef(null), reduced = useReducedMotion();
  // F4b: the roads a swipe walks through (the list the road was opened from), and
  // prefetched neighbour details so the card that slides in is the real next road.
  const [nav,setNav] = useState([]), detailCache = useRef(new Map()), [cacheTick,setCacheTick] = useState(0), arrivalMs = useRef(700);
  const capsuleRef = useRef(null), topRowRef = useRef(null), arrivedRoad = useRef(null), drawCleanup = useRef(()=>{}), layout = useRef({});
  useEffect(()=>{
    if(!container)return;
    const probe=document.createElement('div');probe.setAttribute('aria-hidden','true');
    Object.assign(probe.style,{position:'absolute',visibility:'hidden',pointerEvents:'none',width:'0px',height:'env(safe-area-inset-bottom)'});
    container.appendChild(probe);const update=()=>setBottomInset(probe.getBoundingClientRect().height);
    const observer=window.ResizeObserver?new ResizeObserver(update):null;observer?.observe(probe);update();window.addEventListener('resize',update);
    return()=>{observer?.disconnect();window.removeEventListener('resize',update);probe.remove();};
  },[container]);
  const frozen = !desktop && snap===1;
  useEffect(()=>{
    const media=window.matchMedia('(min-width:768px)');
    const resize=()=>{setDesktop(media.matches);setHeight(window.innerHeight);};
    window.addEventListener('resize',resize);media.addEventListener('change',resize);
    return()=>{window.removeEventListener('resize',resize);media.removeEventListener('change',resize);};
  },[]);
  const [view, setView] = useState(null), [roads, setRoads] = useState([]), [count, setCount] = useState(0);
  // Low zoom (A2): the API returns only the top-ranked roads and no total.
  const [capped, setCapped] = useState(false);
  const [sort,setSort] = useState('twistiest'), [displayedView,setDisplayedView] = useState(null);
  const appliedQuery=useRef(null),queryView=frozen?(displayedView||view):view;
  const [loading, setLoading] = useState(true), [error, setError] = useState(''), [retry, setRetry] = useState(0);
  // F5: one filter state for the chips and the More sheet; origin enables "Drive time from me".
  const [filters, setFilters] = useState(DEFAULT_FILTERS), { paved, minimum } = filters;
  const [userLocation, setUserLocation] = useState(null), [picker, setPicker] = useState(null), [suggestion, setSuggestion] = useState(null);
  const [filterNote, setFilterNote] = useState(''), [searchOpen, setSearchOpen] = useState(false);
  const [legend, setLegend] = useState(false), [attribution, setAttribution] = useState(false);
  const [locationNote, setLocationNote] = useState(''), [basemapError, setBasemapError] = useState(false);
  const [outsideCoverage, setOutsideCoverage] = useState(false);
  // State filter (state-filter slice 02): offered only when the API says it can serve it.
  const statesAvailable = coverage?.states_available === true;
  const [outlines, setOutlines] = useState(null);
  useEffect(() => {
    if (!filters.state || outlines) return undefined;
    let live = true;
    loadOutlines().then(byCode => { if (live) setOutlines(byCode); }).catch(() => { /* the filter works without its outline */ });
    return () => { live = false; };
  }, [filters.state, outlines]);
  const moveOptions = () => ({ animate: !reducedMotion() });
  const onView = useCallback(map => {
    setViewTick(value => value + 1);
    const b = map.getBounds();
    const coverageBounds = coverageRef.current?.getBounds();
    if (coverageBounds?.isValid()) setOutsideCoverage(!coverageBounds.intersects(b));
    if (locationAnchor.current) {
      const anchor=locationAnchor.current;
      setLocationNote(map.distance(map.getCenter(),anchor.point)<100 ? anchor.note : 'Showing roads in this area.');
    }
    setView({ bbox: [Math.max(-180, b.getWest()), Math.max(-90, b.getSouth()),
      Math.min(180, b.getEast()), Math.min(90, b.getNorth())].join(','),
      // Fractional zoom (zoomSnap .1, as in the prototype) lets the whole-road fit fill the space; the API
      // and the low-zoom wording keep whole zoom levels, rounded down so a wide view stays on the cheap path.
      zoom: Math.floor(map.getZoom() + 1e-6) });
  }, []);
  useEffect(() => {
    if (!queryView) return;
    const params = filterParams(filters, userLocation), queryKey=`${sort}:${JSON.stringify(params)}`;
    if (frozen && displayedView && appliedQuery.current===queryKey) { setLoading(false);return; }
    const controller = new AbortController(), request = ++sequence.current;
    const timer = setTimeout(async () => {
      setLoading(true); setError('');
      try {
        const result = await getViewportRoads({ ...queryView, sort, ...params }, controller.signal);
        if (!controller.signal.aborted && request === sequence.current) { setRoads(result.roads); setSuggestion(result.suggestion || null); setCount(result.count);setCapped(result.count_exact===false||(queryView.zoom<=7&&!!result.truncated));setDisplayedView(queryView);appliedQuery.current=queryKey; }
      } catch {
        if (!controller.signal.aborted && request === sequence.current) setError('Roads could not be refreshed.');
      } finally {
        if (!controller.signal.aborted && request === sequence.current) setLoading(false);
      }
    }, 400);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [queryView, sort, filters, userLocation, retry, frozen]);

  const locate = useCallback(() => {
    const request=++locationSequence.current;
    clearTimeout(locationTimer.current);
    const settle = (point,note) => {
      if (request!==locationSequence.current) return;
      ++locationSequence.current;clearTimeout(locationTimer.current);
      locationAnchor.current={point,note};setLocationNote(note);
      mapRef.current?.setView(point,10,moveOptions());
    };
    const fallback=()=>settle(FRONT_RANGE,'Location unavailable. Showing Colorado Front Range.');
    if (!navigator.geolocation) return fallback();
    setLocationNote('Finding your location…');
    // Browsers can leave an ignored permission prompt pending indefinitely.
    locationTimer.current=setTimeout(fallback,8000);
    navigator.geolocation.getCurrentPosition(position => {
      setUserLocation([position.coords.longitude,position.coords.latitude]);
      // Privacy (A04 QA D5): the map's area is sent to load roads, so centre it on the position rounded to
      // 2 decimals (~1 km), never the exact fix. At this zoom the offset isn't visible; nothing else uses the fix.
      const coarse = value => Math.round(value*100)/100;
      settle([coarse(position.coords.latitude),coarse(position.coords.longitude)],'Showing roads near you.');
    }, fallback, { timeout: 8000, maximumAge: 60000 });
  }, []);
  useEffect(() => { if(!initialLink.current)locate();return()=>{++locationSequence.current;clearTimeout(locationTimer.current);}; }, [locate]);

  // ----- F3: selection, deep links and the whole-road arrival -----
  const openRoad = useCallback((request, summary=null, history='push', road=null) => {
    setChooser(null);
    setSelection(current => current?.id===request.id&&current.status!=='error' ? current
      : { id:request.id, request, summary, road, status:road ? 'ready' : 'loading' });
    setSnap('scrub'); // S18: a road opens at the compact Scrub detent
    // Re-opening the road already shown (a second tap, the chooser) must not stack a duplicate history entry.
    if (history!=='none' && parseRoadLocation(window.location)?.id!==request.id) window.history[history==='replace'?'replaceState':'pushState']({ serpeRoad:request.id }, '',
      roadPath({ id:request.id, title:request.name, center:request.center }));
  }, []);
  const openSummary = useCallback(road => {
    setNav(layout.current.visible || []); arrivalMs.current = 700;
    openRoad({ id:road.id, name:road.title, center:road.center }, road, 'push', detailCache.current.get(road.id) || null);
  }, [openRoad]);
  const closeRoad = useCallback((history='push') => {
    setSelection(null);setChooser(null);setSnap(.45);
    if (history==='push') window.history.pushState({}, '', '/');
  }, []);
  useEffect(() => {
    if (initialLink.current) openRoad(initialLink.current, null, 'none');
    const pop = () => { const link=parseRoadLocation(window.location); if (link) openRoad(link, null, 'none'); else closeRoad('none'); };
    window.addEventListener('popstate', pop);
    return () => window.removeEventListener('popstate', pop);
  }, [openRoad, closeRoad]);
  useEffect(() => {
    if (!selection || selection.status!=='loading') return;
    const controller = new AbortController(), id = selection.id;
    getRoadDetail(selection.request, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      setSelection(current => current?.id!==id ? current : result.missing ? { ...current, status:'missing', missing:result } : { ...current, status:'ready', road:result.road });
      // S18: Scrub has no room for "Road not found" and its hint, and there is no road to scrub.
      if (result.missing) setSnap(current => current==='scrub' ? 'detail' : current);
      if (result.road) {
        setLastSelected(result.road.id); detailCache.current.set(result.road.id, result.road);
        // A bare stretch id resolves to its first section; keep the link canonical and self-describing.
        if (parseRoadLocation(window.location)?.id===id) window.history.replaceState({ serpeRoad:result.road.id }, '', roadPath(result.road));
      }
    }).catch(() => { if (!controller.signal.aborted) { setSelection(current => current?.id===id ? { ...current, status:'error' } : current); setSnap(current => current==='scrub' ? 'detail' : current); } });
    return () => controller.abort();
  }, [selection?.id, selection?.status]);

  const detailPx = detailHeight(height);
  // The top of the open map. With a road open on a phone (S18) the search capsule gives way to one
  // top row (Back, readout, Whole road): the road is clipped 18 px below it and fitted 24 px below it.
  // Otherwise the reserved readout band sits under the capsule, as before.
  const chromeBottom = useCallback(() => {
    const shell = container?.getBoundingClientRect();
    if (layout.current.roadOpen) { const row = topRowRef.current?.getBoundingClientRect(); return row && shell ? row.bottom - shell.top : 52; }
    const capsule = capsuleRef.current?.getBoundingClientRect();
    return (capsule && shell ? capsule.bottom - shell.top : 68) + READOUT_BAND_HEIGHT;
  }, [container]);
  const mapTop = useCallback(() => chromeBottom() + (layout.current.roadOpen ? SCRUB_FIT.top : 16), [chromeBottom]);
  // The road stays 18 px clear of the readout (as under the v1 band); the fit's 24 px leaves the whole road unclipped.
  const clipTop = useCallback(() => chromeBottom() + (layout.current.roadOpen ? 18 : 12), [chromeBottom]);
  const fitRoad = useCallback((road, after, best=false) => {
    const map = mapRef.current, lines = detailLines(road.geometry);
    setBestView(best); setFreeView(false);
    if (!map || !lines.length) { after?.(); return () => {}; }
    // Open the fit window before stop(): stopping a pan still gliding from a fling fires movestart
    // (Leaflet 1.9 stop() -> setZoom -> setView -> panBy), which would otherwise mark this fit a manual pan.
    fittingUntil.current = performance.now() + 1500; // a fit that doesn't move the map fires no moveend
    map.stop();
    map.once('moveend', () => { fittingUntil.current = 0; });
    let timeout, finished = false;
    const finish = () => { if (finished) return; finished = true; clearTimeout(timeout); map.off('moveend', finish); after?.(); };
    if (after) map.once('moveend', finish);
    const reduced = reducedMotion(), { desktop:wide, sheetPx, scrub } = layout.current;
    // Scrub: the visible map less 16 px sides and 24 px below; the map tools are hidden there (README §12.5).
    const side = scrub ? SCRUB_FIT.side : 24, below = (wide ? 0 : sheetPx) + (scrub ? SCRUB_FIT.bottom : 24 + TOOL_CLEARANCE);
    const options = { paddingTopLeft:[side, mapTop()], paddingBottomRight:[side, below], maxZoom:15, animate:!reduced, duration:.55 };
    const track = best ? roadTrack(road) : null;
    const bounds = L.latLngBounds(track ? bestStretchPoints(track, road) : lines.flat());
    if (reduced) map.fitBounds(bounds, options); else map.flyToBounds(bounds, options);
    if (after) timeout = setTimeout(finish, reduced ? 0 : 900);
    return () => { finished = true; clearTimeout(timeout); map.off('moveend', finish); };
  }, [mapTop]);
  /**
   * State ruling §2: centre the state's centre in the map area between the chip row and the half sheet,
   * at the closest zoom (5-10) that fits the whole state there. The sheet drops to half, as View coverage does.
   */
  const snapToState = useCallback(code => {
    const map = mapRef.current, state = STATE_BY_CODE[code];
    if (!map || !state || !container) return;
    if (!desktop) setSnap(.45);
    const size = map.getSize(), shell = container.getBoundingClientRect();
    const chips = (container.querySelector('.browse-chips') || capsuleRef.current)?.getBoundingClientRect();
    const top = chips ? chips.bottom - shell.top : 112, bottom = desktop ? 0 : Math.round(height * .45);
    const zoom = snapZoom(state, { width:size.x, height:size.y, top, bottom });
    // Leaflet centres the whole map; shift so the state's centre lands mid-way down the visible area.
    const shift = (top + size.y - bottom) / 2 - size.y / 2;
    const centre = map.unproject(map.project(L.latLng(state.label[1], state.label[0]), zoom).subtract([0, shift]), zoom);
    map.setView(centre, zoom, moveOptions());
  }, [container, desktop, height]); // eslint-disable-line react-hooks/exhaustive-deps
  /** Picking applies at once with the rest of the More sheet's draft (ruling §1); "All states" leaves the map where it is. */
  const pickState = useCallback(next => {
    setFilters(next);
    if (!next.state) return;
    if (savedMode) setSavedMode(false); // a state picked from Saved mode means "browse this state"
    if (selection) closeRoad();
    snapToState(next.state);
  }, [savedMode, selection, closeRoad, snapToState]);
  const selectedRoad = selection?.road || null;
  const track = useMemo(() => roadTrack(selectedRoad), [selectedRoad]);
  useEffect(() => { setDistance(0); setBestView(false); }, [selectedRoad?.id]);
  const glidingDistance = useGlidingDistance(distance, selectedRoad?.id, reduced);
  const activeSegment = track ? segmentAt(track, glidingDistance) : null;
  const readout = track ? readoutText(track, glidingDistance) : '';
  useEffect(() => {
    const current = { id:selectedRoad?.id, step:activeSegment?.step };
    if (lastStep.current?.id===current.id && lastStep.current?.step!==current.step && current.step && !reduced) {
      setTick(value => value + 1);
      if (typeof navigator.vibrate==='function') { try { navigator.vibrate(10); } catch { /* optional hardware feedback */ } }
    }
    lastStep.current = current;
  }, [selectedRoad?.id, activeSegment?.step, reduced]);
  useEffect(() => {
    drawCleanup.current();
    // data-arrived names the road whose fit and draw-in have finished (tests and tools wait on it).
    if (container) delete container.dataset.arrived;
    if (!selectedRoad || !container) { arrivedRoad.current = null; setArrival('ready'); return; }
    if (!desktop && snap!=='detail' && snap!=='scrub') { setArrival('ready'); return; }
    const isNew = arrivedRoad.current!==selectedRoad.id; arrivedRoad.current = selectedRoad.id;
    if (!isNew || reducedMotion()) {
      container.style.setProperty('--serpe-reveal','100%'); container.dataset.reveal='1'; setArrival('ready');
      return fitRoad(selectedRoad, () => { container.dataset.arrived = selectedRoad.id; });
    }
    container.style.setProperty('--serpe-reveal','0%'); container.dataset.reveal='0'; setArrival('fitting');
    const duration = arrivalMs.current; arrivalMs.current = 700; // 400 ms after a swipe, 700 ms otherwise
    const cleanup = fitRoad(selectedRoad, () => { setArrival('drawing'); drawCleanup.current = drawRoad(container, duration, () => { setArrival('ready'); container.dataset.arrived = selectedRoad.id; }); });
    return () => { cleanup(); drawCleanup.current(); };
  }, [selectedRoad, snap, desktop, container, fitRoad]);
  const onTap = useCallback((map, point) => {
    const near = roadsNear(layout.current.visible || [], point, latLng => map.latLngToContainerPoint(latLng));
    if (near.length===1) { if (near[0].id!==layout.current.selectedId) openSummary(near[0]); }
    else if (near.length>1) setChooser(near.slice(0, 6));
    else setChooser(null);
  }, [openSummary]);

  const browseVisible = useMemo(()=>roads.filter(road => road.label_step >= minimum && (!paved || ['paved', 'mostly_paved'].includes(road.surface_class))
    && !(Number.isFinite(road.length_mi) && road.length_mi < filters.minLen)),[roads,minimum,paved,filters.minLen]);
  // A04 Saved mode: each saved road's detail (its list face and geometry), fetched four at a time and cached.
  // A stale id is looked up by its saved name and centre; only a road found neither way is "missing".
  const savedKey = account.saved.map(item => item.id).join('\n');
  useEffect(() => {
    if (!savedMode) return undefined;
    const controller = new AbortController(), todo = account.saved.filter(item => !savedDetails.has(item.id));
    const load = async item => {
      const cached = detailCache.current.get(item.id);
      if (cached) return { status:'ready', road:cached };
      try {
        const result = await getRoadDetail({ id:item.id, name:item.name, center:item.center }, controller.signal);
        if (result.road) { detailCache.current.set(result.road.id, result.road); return { status:'ready', road:result.road }; }
        if (result.hint?.id) {
          const hinted = detailCache.current.get(result.hint.id) || (await getRoadDetail({ id:result.hint.id }, controller.signal)).road;
          if (hinted) { detailCache.current.set(hinted.id, hinted); return { status:'ready', road:hinted }; }
        }
        return { status:'missing' };
      } catch { return { status:'error' }; }
    };
    let next = 0;
    const worker = async () => {
      while (next < todo.length && !controller.signal.aborted) {
        const item = todo[next++], result = await load(item);
        if (!controller.signal.aborted) setSavedDetails(map => new Map(map).set(item.id, result));
      }
    };
    Promise.all(Array.from({ length:4 }, worker));
    return () => controller.abort();
  }, [savedMode, savedKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const savedRows = useMemo(() => {
    const roadsById = new Map([...savedDetails].filter(([, d]) => d.road).map(([id, d]) => [id, d.road]));
    return sortSaved(account.saved, savedSort, roadsById).map(item => {
      const detail = savedDetails.get(item.id);
      return { id:item.id, item, name:item.name, subtitle:item.subtitle, status:detail?.status || 'loading', road:detail?.road || null };
    });
  }, [account.saved, savedSort, savedDetails]);
  const visible = useMemo(() => {
    if (!savedMode) return browseVisible;
    const seen = new Set();
    return savedRows.map(row => row.road).filter(road => road?.geometry && !seen.has(road.id) && seen.add(road.id));
  }, [savedMode, browseVisible, savedRows]);
  /** Saved chip on: remember the browse view, fit the map to every saved road. Off: back to that view. */
  const showSaved = useCallback(on => {
    if (on===savedMode) return;
    const map = mapRef.current;
    if (on) {
      savedReturn.current = map ? { center:map.getCenter(), zoom:map.getZoom() } : null;
      savedFitted.current = false;
      if (selection) closeRoad();
      if (!desktop) setSnap(.45);
    } else {
      if (savedReturn.current && map) map.setView(savedReturn.current.center, savedReturn.current.zoom, moveOptions());
      setSavedDetails(details => new Map([...details].filter(([, d]) => d.status!=='error'))); // retry those next time
    }
    setSavedMode(on);
  }, [savedMode, selection, closeRoad, desktop]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!savedMode || savedFitted.current || selection) return;
    const map = mapRef.current, points = visible.flatMap(road => detailLines(road.geometry).flat());
    if (!map || !points.length || savedRows.some(row => row.status==='loading')) return;
    savedFitted.current = true;
    const below = (desktop ? 0 : layout.current.sheetPx) + 24;
    map.fitBounds(L.latLngBounds(points), { paddingTopLeft:[24, mapTop()], paddingBottomRight:[24, below], maxZoom:13, animate:!reducedMotion() });
  }, [savedMode, visible, savedRows, selection, desktop, mapTop]);
  const openSaved = useCallback(row => {
    if (row.road) return openSummary(row.road);
    setNav(layout.current.visible || []);
    return openRoad({ id:row.id, name:row.name, center:row.item.center || null }, null);
  }, [openSummary, openRoad]);
  // State ruling §4: panned away from the picked state (no part of it in view), the empty state offers a way back.
  const stateAway = !!filters.state && !savedMode && !!view && !stateInView(filters.state, view.bbox.split(',').map(Number), outlines?.[filters.state]);
  const pickedName = filters.state ? stateName(filters.state) : '';
  // S5: when the filters exclude every road in view, offer the API's single loosest-chip fix.
  const empty=stateAway ? <div className="browse-empty browse-empty-state"><h2>No {pickedName} roads here</h2>
    <p>You're outside {pickedName}, and the state filter is on.</p>
    <button className="browse-empty-primary" onClick={()=>snapToState(filters.state)}>Back to {pickedName}</button>
    <button className="browse-empty-outline" onClick={()=>setFilters(current=>({ ...current, state:null }))}>Show all states</button>
  </div> : <div className="browse-empty"><Switchback/><h2>{outsideCoverage?'Outside road coverage':suggestion?'No roads match these filters':'No roads in this view'}</h2>
    <p>{outsideCoverage?'Explore the outlined coverage area to find roads.':suggestion?'Open up the filters to find your next stretch.':'Explore another area or show more roads.'}</p>
    {!outsideCoverage&&suggestion&&<button onClick={()=>setFilters(current=>applySuggestion(current,suggestion))}>{suggestion.label}{Number.isFinite(suggestion.count)?` · show ${suggestion.count.toLocaleString()} ${suggestion.count===1?'road':'roads'}`:''}</button>}
    <button onClick={()=>{const bounds=coverageRef.current?.getBounds();if(bounds?.isValid()){if(!desktop)setSnap(.45);mapRef.current?.fitBounds(bounds,moveOptions());}}}>View coverage</button>
  </div>;
  // What a swipe walks. Opening from the list snapshots that list. A road opened from a
  // deep link, Continues or a hint walks the visible list from its own place there, or
  // joins its front when it isn't in view. A walk of one road is rebuilt as soon as more
  // roads are visible: a cold deep link's detail usually arrives before the area list
  // (F4b QA D1).
  useEffect(() => {
    const road = selection?.road;
    if (!road) return;
    const inNav = nav.some(item => item.id===road.id), others = visible.filter(item => item.id!==road.id);
    if (inNav && !(nav.length <= 1 && others.length)) return;
    setNav(visible.some(item => item.id===road.id) ? visible : [road, ...others]);
  }, [selection?.road, visible, nav]);
  const navIndex = selection ? nav.findIndex(item => item.id===selection.id) : -1;
  const neighbour = offset => { const item = navIndex>=0 ? nav[navIndex+offset] : null; return item ? detailCache.current.get(item.id) || item : null; };
  const prevRoad = neighbour(-1), nextRoad = neighbour(1);
  useEffect(() => {
    const controller = new AbortController();
    for (const item of [prevRoad, nextRoad]) {
      if (!item || detailCache.current.has(item.id)) continue;
      getRoadDetail({ id:item.id }, controller.signal).then(result => {
        if (result.road) { detailCache.current.set(item.id, result.road); setCacheTick(value => value + 1); }
      }).catch(() => { /* the neighbour keeps its list face */ });
    }
    return () => controller.abort();
  }, [prevRoad?.id, nextRoad?.id]);
  const commitSwipe = useCallback(direction => {
    const target = nav[navIndex + direction];
    if (!target) return;
    arrivalMs.current = 400;
    // Swiping replaces the history entry: Back still returns to the list.
    openRoad({ id:target.id, name:target.title, center:target.center }, target, 'replace', detailCache.current.get(target.id) || null);
  }, [nav, navIndex, openRoad]);
  const sheetHeight=snap==='peek'?64+bottomInset:snap==='scrub'?SCRUB_PX+bottomInset:snap===1?height-52:snap==='detail'?detailPx:height*.45;
  const roadOpen = !desktop && !!selection, scrubbing = roadOpen && snap==='scrub';
  layout.current={ desktop, sheetPx:sheetHeight, visible, selectedId:selection?.id, roadOpen, scrub:scrubbing };
  const endPills = useMemo(() => {
    const map = mapRef.current;
    if (!selectedRoad || !map || arrival==='fitting' || (!desktop && snap!=='detail' && snap!=='scrub')) return [];
    const points = detailLines(selectedRoad.geometry).flat().map(point => map.latLngToContainerPoint(point));
    const size = map.getSize(), offset = map.getContainer().getBoundingClientRect().left - (container?.getBoundingClientRect().left || 0);
    // Scrub: no map tools to clear, only the grabber's 20 px overhang (plus 8).
    const below = desktop ? 84 : sheetHeight + (scrubbing ? GRABBER_OVERHANG + 8 : 84);
    return placeEndPills(points, { left:12, right:size.x-12, top:roadOpen ? clipTop() : mapTop()-20, bottom:size.y-below })
      .map(label => ({ ...label, rect:{ ...label.rect, left:label.rect.left+offset } }));
  // viewTick: recompute after every settled map move.
  }, [selectedRoad, viewTick, snap, desktop, arrival, sheetHeight, container, mapTop, clipTop, roadOpen, scrubbing]);
  // Heading chevron and readout: the camera stays still; only these follow the scrub.
  const heroVisible = !!(track && mapRef.current && (desktop || snap==='detail' || snap==='scrub'));
  const mapLeft = heroVisible ? mapRef.current.getContainer().getBoundingClientRect().left - (container?.getBoundingClientRect().left || 0) : 0;
  const shellWidth = container?.clientWidth || window.innerWidth;
  const marker = heroVisible ? (() => { const p = mapRef.current.latLngToContainerPoint(pointAt(track, glidingDistance)); return { x:p.x+mapLeft, y:p.y }; })() : null;
  const heading = track ? headingAt(track, glidingDistance) : 0;
  const markerHidden = !marker || marker.y < clipTop()+3 || marker.y > height-(desktop?0:sheetHeight)-(roadOpen?22:20) || marker.x < mapLeft || marker.x > shellWidth;
  const readoutWidth = Math.min(210, shellWidth - mapLeft - 32);
  const readoutTarget = Math.max(mapLeft+16, Math.min(shellWidth-16-readoutWidth, (marker?.x ?? (mapLeft+shellWidth)/2) - readoutWidth/2));
  const readoutRef = useReadoutSpring(readoutTarget, reduced);
  const readoutFace = <>
    <span>Mile {miles(glidingDistance)} ·</span>
    <span key={tick} className="serpe-step-tick" data-tick={tick}>{activeSegment && <Step step={activeSegment.step} small />}</span>
    <span>{activeSegment ? SCALE[activeSegment.step-1].label : ''}</span>
  </>;
  const attributionLinks=<><a href="https://openfreemap.org">OpenFreeMap</a> · <a href="https://openmaptiles.org">OpenMapTiles</a> · © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a></>;
  return <main ref={setContainer} className="browse-shell" aria-label="Serpe road map" data-road-count={visible.length} data-total-count={count}
    data-detent={desktop?'rail':snap===1?'full':snap==='peek'?'peek':snap==='scrub'?'scrub':snap==='detail'?'detail':'half'} data-zoom={view?.zoom} aria-busy={loading}
    data-focus={!!selection} data-selected={selection?.id||''} data-arrival={arrival} data-detail-status={selection?.status||''}
    data-road-open={roadOpen} data-map-mode={bestView?'best':freeView?'free':'whole'} data-search-open={searchOpen} data-distance={Math.round(glidingDistance)}
    data-saved-mode={savedMode} data-state={filters.state||''} data-account={account.checking?'checking':account.user?'in':'out'}
    style={{ '--readout-band-height': `${READOUT_BAND_HEIGHT}px`, '--sheet-visible':`${sheetHeight}px` }}>
    <MapContainer className="browse-map" center={FRONT_RANGE} zoom={10} zoomSnap={.1} minZoom={4} maxZoom={18}
      maxBounds={[[-85,-180],[85,180]]} maxBoundsViscosity={1} zoomControl={false} attributionControl={false} preferCanvas>
      <VectorBasemap onError={setBasemapError} selectedOutline={filters.state && !savedMode ? outlines?.[filters.state] || null : null} />
      <Viewport onView={onView} mapRef={mapRef} onTap={onTap} onMoveStart={() => { if (performance.now() > fittingUntil.current) setFreeView(true); }} />
      <GeoJSON ref={coverageRef} data={coverage} interactive={false} style={{ color: '#62666B', weight: 1.5, dashArray: '6 6', fill: false }} />
      {visible.map(road => {
        const style = roadStyle(road);
        if (!style || road.id===selectedRoad?.id) return null;
        const dim = selection ? .2 : 1;
        return <React.Fragment key={road.id}>
          <Polyline positions={roadPositions(road.geometry)} interactive={false}
            pathOptions={{ ...style, color: '#1F2328', weight: style.weight + 3, opacity: .4 * style.opacity * dim }} />
          <Polyline positions={roadPositions(road.geometry)} interactive={false} pathOptions={{ ...style, opacity: style.opacity * dim }} />
        </React.Fragment>;
      })}
      {selectedRoad && (() => {
        const style = roadStyle(selectedRoad) || {}, lines = detailLines(selectedRoad.geometry);
        const common = { renderer:svgRenderer, dashArray:style.dashArray, opacity:style.opacity ?? 1, lineCap:'butt' };
        return <React.Fragment key={`selected-${selectedRoad.id}`}>
          <Polyline positions={lines} interactive={false} pathOptions={{ ...common, className:'serpe-draw-casing', color:'#1F2328', weight:(style.weight||4)+3, opacity:.4*(style.opacity ?? 1) }} />
          {detailRuns(selectedRoad).map((run, i) => <Polyline key={i} positions={run.points} interactive={false}
            pathOptions={{ ...common, className:'serpe-draw-run', color:SCALE[run.step-1].color, weight:SCALE[run.step-1].weight }} />)}
          {bestView && track && <Polyline positions={bestStretchPoints(track, selectedRoad)} interactive={false} eventHandlers={{ add:event => event.target.bringToBack() }}
            pathOptions={{ renderer:svgRenderer, className:'serpe-best-highlight', color:'#14532D', weight:16, opacity:.22 }} />}
          {activeSegment && <>
            <Polyline positions={activeSegment.points} interactive={false} pathOptions={{ renderer:svgRenderer, className:'serpe-active-run', color:'#fff', weight:SCALE[activeSegment.step-1].weight+5, opacity:.85 }} />
            <Polyline positions={activeSegment.points} interactive={false} pathOptions={{ renderer:svgRenderer, className:'serpe-active-run', color:SCALE[activeSegment.step-1].color, weight:SCALE[activeSegment.step-1].weight, opacity:1 }} />
          </>}
          <CircleMarker center={lines[0][0]} radius={3} interactive={false} pathOptions={{ renderer:svgRenderer, className:'serpe-road-start', color:'#333', weight:1, fillColor:'#fff', fillOpacity:1 }} />
          <CircleMarker center={lines.at(-1).at(-1)} radius={3} interactive={false} pathOptions={{ renderer:svgRenderer, className:'serpe-road-end', color:'#333', weight:1, fillColor:'#fff', fillOpacity:1 }} />
        </React.Fragment>;
      })()}
      <RoadViewport active={!!selectedRoad} top={clipTop()} bottom={height-(desktop?0:sheetHeight)-12} view={viewTick} />
    </MapContainer>
    <header className="browse-top">
      <div className="browse-capsule browse-glass" ref={capsuleRef}>
        <button className="browse-brand" aria-label="Serpe" onClick={() => mapRef.current?.setView(FRONT_RANGE, 10, moveOptions())}><SerpeMark /></button>
        <SearchBox onOpenChange={setSearchOpen} onRoad={(section, group) => { arrivalMs.current = 700; openRoad({ id:section.id, name:group.title, center:group.center },
            { id:section.id, title:section.title||group.title, subtitle:section.subtitle, label_step:section.label_step, length_mi:section.length_mi }); }}
          onPlace={place => { closeRoad(); const map = mapRef.current; if (!map) return;
            // State ruling §4: a place outside the picked state clears the filter, or the map would land empty.
            if (filters.state && place.center && !containsPoint(filters.state, place.center, outlines?.[filters.state])) {
              setFilters(current => ({ ...current, state:null })); setFilterNote('Showing all states.');
            }
            const [w,s2,e,n] = place.bbox || []; if (place.bbox && e > w && n > s2 && (e-w) < 20) map.fitBounds([[s2,w],[n,e]], { ...moveOptions(), maxZoom:11 });
            else map.setView([place.center[1], place.center[0]], 11, moveOptions()); }} />
        <FilterButton filters={filters} onOpen={() => setPicker('more')} />
        <AccountControl />
      </div>
      <div className="browse-readout-band" aria-hidden="true" />
      {!selection && <FilterChips filters={filters} onChange={setFilters} onPicker={setPicker} locationKnown={!!userLocation} savedMode={savedMode} onSaved={() => showSaved(!savedMode)}
        onLocked={() => setFilterNote('Drive time needs your location. Allow location for this site in your browser settings, then tap Locate me.')} />}
    </header>
    <div className="browse-notices" aria-live="polite">
      {error && <p className="browse-notice" role="alert">{error} <button onClick={() => setRetry(value => value + 1)}>Retry</button></p>}
      {basemapError && <p className="browse-notice">Basemap unavailable. Roads are still shown.</p>}
      {filterNote && <p className="browse-notice" role="status">{filterNote} <button onClick={() => setFilterNote('')}>OK</button></p>}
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
    {heroVisible && <>
      <svg className="serpe-heading-marker" aria-hidden="true" data-bearing={heading.toFixed(2)} width="28" height="28" viewBox="0 0 28 28"
        style={{ display:markerHidden?'none':undefined, left:marker.x, top:marker.y, transform:`translate(-50%,-50%) rotate(${heading}deg)` }}>
        <circle cx="14" cy="14" r="12" fill="#14532D" opacity=".15"/><circle cx="14" cy="14" r="9" fill="white" stroke="#14532D" strokeWidth="2"/><path d="m14 7 5 12-5-3-5 3Z" fill="#14532D"/>
      </svg>
      {!roadOpen && <div className="serpe-readout-band" style={{ top:mapTop()-READOUT_BAND_HEIGHT-16 }}>
        <output ref={readoutRef} className="serpe-map-readout" aria-label={readout} style={{ top:6, width:readoutWidth }}>{readoutFace}</output>
      </div>}
      {!roadOpen && bestView && <button className="serpe-whole-pill browse-glass" onClick={() => fitRoad(selectedRoad)}>Whole road</button>}
    </>}
    {/* S18 (README §12.2): with a road open on a phone, one top row replaces the search capsule,
        the chips and the readout band: Back to list, the readout, and Whole road when the camera
        isn't on the whole road. It is the readout band, moved up into this row. */}
    {roadOpen && <div className="serpe-readout-band serpe-top-row" ref={topRowRef}>
      <button className="serpe-top-button browse-glass" aria-label="Back to list" onClick={() => closeRoad()}><ChevronDown size={24} aria-hidden="true" /></button>
      {heroVisible ? <output className="serpe-map-readout browse-glass" aria-label={readout}>{readoutFace}</output> : <span className="serpe-map-readout serpe-readout-empty browse-glass" aria-hidden="true" />}
      {/* S18 follow-up (Design a231f62): one 44 px toggle, always present. Fitted to the whole road it shows the
          best-stretch bracket and glides there; in best view or after a manual pan or zoom it re-fits the whole road. */}
      {selectedRoad && (() => {
        const best = bestStretch(selectedRoad), toBest = !!best && !bestView && !freeView;
        return <button className="serpe-top-button browse-glass" data-toggle={toBest ? 'best' : 'whole'}
          aria-label={toBest ? (best.label.startsWith('Best 2 mi') ? 'Show best 2 miles' : 'Show best stretch') : 'Show whole road'}
          onClick={() => toBest ? fitRoad(selectedRoad, null, true) : fitRoad(selectedRoad)}>
          {toBest ? <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><path d="M3 8v6h16V8" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"/></svg>
            : <Maximize2 size={19} aria-hidden="true" />}
        </button>;
      })()}
    </div>}
    {endPills.map(label => {
      // A last-resort pill may sit on the road casing, but never on the chevron: it steps
      // aside (stays laid out, invisible) while the chevron passes under it.
      const under = label.fallback==='overlap' && marker && !markerHidden && marker.x+20>label.rect.left && marker.x-20<label.rect.left+52
        && marker.y+20>label.rect.top && marker.y-20<label.rect.top+24;
      return <span key={label.text} className="serpe-end-pill" data-end={label.text} data-offset={label.offset} data-fallback={label.fallback===true?'ring':label.fallback||undefined}
        data-yielding={under||undefined} style={{ left:label.rect.left, top:label.rect.top, visibility:under?'hidden':undefined }} aria-hidden="true">{label.text}</span>;
    })}
    {chooser && <div className="browse-chooser" role="dialog" aria-modal="false" aria-labelledby="browse-chooser-title">
      <h2 id="browse-chooser-title">Which road?</h2>
      <ul>{chooser.map(road => <li key={road.id}><button onClick={() => openSummary(road)}><Step step={road.label_step} small />
        <span><b>{road.title || road.road_name || road.ref || 'Unnamed road'}</b><small>{road.subtitle}</small></span></button></li>)}</ul>
      <button className="browse-chooser-cancel" onClick={() => setChooser(null)}>Cancel</button>
    </div>}
    <AccountToast />
    <AccountPanels container={container} onShowSaved={() => showSaved(true)} />
    <FilterSheets container={container} picker={picker} filters={filters} onApply={setFilters} onPickState={pickState} onClose={() => setPicker(null)}
      statesAvailable={statesAvailable} view={view?.bbox.split(',').map(Number)} /* "On the map now": the live view */
      countFor={async (draft, signal) => { const result = await getViewportRoads({ ...(displayedView || view), sort, ...filterParams(draft, userLocation), count_only:1 }, signal);
        return { n:result.count, capped:result.count_exact===false }; }} />
    <RoadSheet container={container} desktop={desktop} snap={snap} onSnap={setSnap} bottomInset={bottomInset}
      roads={visible} count={count} capped={capped} sort={sort} onSort={setSort} attributionFooter={frozen||desktop?attributionLinks:null}
      loading={loading} error={error} locationNote={locationNote} empty={empty} detailPx={detailPx}
      selection={selection} onSelect={openSummary} onBack={() => closeRoad()} lastSelected={lastSelected}
      onOpen={item => openRoad({ id:item.id, name:item.title||item.name, center:item.center||null }, null)}
      onRetryDetail={() => setSelection(current => current && { ...current, status:'loading' })}
      carousel={{ index:navIndex, total:nav.length, prev:prevRoad, next:nextRoad, onCommit:commitSwipe, tick:cacheTick }}
      scrub={track && { track, distance:glidingDistance, target:distance, change:setDistance, readout, bestView, onBest:() => fitRoad(selectedRoad, null, true) }}
      saved={savedMode ? { rows:savedRows, count:account.saved.length, sort:savedSort, onSort:setSavedSort, onOpen:openSaved, onRemove:item => account.remove(item),
        loading:account.savedLoading, error:account.savedError, onRetry:account.reloadSaved } : null}/>
    {/* S18: at Scrub the map tools are hidden and attribution collapses to a chip that expands on tap. */}
    {!frozen&&!desktop&&(scrubbing
      ? <div className="browse-attribution browse-attribution-chip" data-expanded={attribution}>
          {attribution && <span>{attributionLinks}</span>}
          <button aria-expanded={attribution} aria-label={attribution ? 'Hide map attribution' : undefined} onClick={() => setAttribution(value => !value)}>{attribution ? '×' : '© OpenStreetMap'}</button>
        </div>
      : <div className="browse-attribution" data-expanded={attribution}>{attributionLinks}</div>)}
  </main>;
}
