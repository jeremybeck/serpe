import React, { useEffect, useRef, useState } from 'react';
import { MapPin, X } from 'lucide-react';
import { searchRoadsAndPlaces } from '../../services/api';
import { Step } from './RoadDetail';

/**
 * F5 "Search places or roads". Roads come grouped by stretch; a split road is
 * one result with its sections in road order, each opening that section. A place
 * flies the map there. Typing is debounced 250 ms; at least 2 characters.
 */
export default function SearchBox({ onRoad, onPlace, onOpenChange }) {
  const [query, setQuery] = useState(''), [result, setResult] = useState(null), [loading, setLoading] = useState(false), [error, setError] = useState('');
  const input = useRef(null), open = query.trim().length >= 2;
  useEffect(() => { onOpenChange?.(open); }, [open, onOpenChange]);
  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) { setResult(null); setLoading(false); setError(''); return undefined; }
    const controller = new AbortController();
    setLoading(true);
    const timer = setTimeout(() => {
      searchRoadsAndPlaces(q, controller.signal).then(data => { if (!controller.signal.aborted) { setResult({ q, ...data }); setError(''); } })
        .catch(() => { if (!controller.signal.aborted) setError('Search is unavailable right now.'); })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query]);
  const close = () => { setQuery(''); setResult(null); input.current?.blur(); };
  // v1 polish (F5 QA N2): sections that round to 0.0 mi are noise in a group; hide them,
  // keeping road order (a group never loses all its sections).
  const roads = (result?.roads || []).map(group => {
    const kept = group.sections.filter(section => !(section.length_mi < 0.05));
    return { ...group, sections: kept.length ? kept : group.sections.slice(0, 1) };
  }), places = result?.places || [];
  // Places lead unless a road name or route ref matches the query exactly ("Million Dollar
  // Highway", "CO-72"): for "Ouray, CO" the town must not sit under ten fuzzy road names.
  const compact = value => (value || '').toLowerCase().replace(/[\s-]/g, '');
  const exactRoad = roads.some(group => compact(group.title) === compact(result?.q)
    || group.sections.some(section => (section.ref || '').split(';').some(ref => compact(ref) === compact(result?.q))));
  const roadsFirst = exactRoad || !places.length;
  const placeList = !!places.length && <><h2>Places</h2><ul>{places.map(place => <li key={place.id}><button className="browse-search-place" onClick={() => { onPlace(place); close(); }}>
    <MapPin size={18} aria-hidden="true" /><span><b>{place.label}</b></span></button></li>)}</ul></>;
  return <>
    <input ref={input} className="browse-search-input" type="search" aria-label="Search places or roads" placeholder="Search places or roads"
      value={query} onChange={event => setQuery(event.target.value)} onKeyDown={event => { if (event.key === 'Escape') close(); }}
      autoComplete="off" spellCheck={false} enterKeyHint="search" />
    {query && <button className="browse-search-clear" aria-label="Clear search" onClick={close}><X size={18} aria-hidden="true" /></button>}
    {open && <section className="browse-search-results browse-glass" aria-label="Search results" aria-busy={loading}>
      {error && <p className="browse-search-note" role="alert">{error}</p>}
      {!roadsFirst && placeList}
      {!!roads.length && <><h2>Roads</h2><ul>{roads.map(group => group.sections.length === 1
        ? <li key={group.id}><button className="browse-search-road" onClick={() => { onRoad(group.sections[0], group); close(); }}>
            <Step step={group.sections[0].label_step} small /><span><b>{group.title}</b><small>{group.sections[0].subtitle} · {group.sections[0].length_mi.toFixed(1)} mi</small></span>
          </button></li>
        : <li key={group.id} className="browse-search-group" aria-label={`${group.title}, ${group.sections.length} sections`}>
            <p className="browse-search-group-title"><b>{group.title}</b><small>{group.sections.length} sections</small></p>
            <ul>{group.sections.map((section, i) => <li key={section.id}><button className="browse-search-road browse-search-section" data-section-index={i}
              onClick={() => { onRoad(section, group); close(); }}>
              <Step step={section.label_step} small /><span><b>{i === 0 ? section.subtitle : `· ${section.subtitle.split(' · ').at(-1)}`}</b><small>{section.length_mi.toFixed(1)} mi</small></span>
            </button></li>)}</ul>
          </li>)}</ul></>}
      {roadsFirst && placeList}
      {result && !loading && !roads.length && !places.length && <p className="browse-search-note">No roads or places match “{result.q}”.</p>}
      {result && result.places_available === false && <p className="browse-search-note">Place search is unavailable right now; road names still work.</p>}
    </section>}
  </>;
}
