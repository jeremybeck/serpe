import React, { useEffect, useRef, useState } from 'react';
import { Drawer } from '@base-ui/react/drawer';
import { ChevronLeft, ChevronRight, Heart, Lock, Search, SlidersHorizontal } from 'lucide-react';
import { DRIVE_TIMES, LENGTHS, ROAD_TYPES, TWISTINESS, activeFilterCount, driveLabel, lengthLabel } from './filtersModel';
import { STATES, loadOutlines, matchStates, stateName, statesOnMap } from './statesModel';

/** Live "Show N roads" for a draft filter state (count_only on the current view, debounced). */
function useLiveCount(open, draft, countFor) {
  const [count, setCount] = useState(null);
  useEffect(() => {
    if (!open || !draft) return undefined;
    const controller = new AbortController();
    setCount(null);
    const timer = setTimeout(() => {
      countFor(draft, controller.signal).then(n => { if (!controller.signal.aborted) setCount(n); }).catch(() => {});
    }, 200);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [open, JSON.stringify(draft)]); // eslint-disable-line react-hooks/exhaustive-deps
  return count;
}
const showLabel = count => count === null ? 'Show roads' : count.capped ? `Show top ${count.n} roads` : `Show ${count.n.toLocaleString()} ${count.n === 1 ? 'road' : 'roads'}`;

function Sheet({ container, open, onClose, title, description, children, className = '', initialFocus }) {
  return <Drawer.Root open={open} onOpenChange={next => { if (!next) onClose(); }}>
    {container && <Drawer.Portal container={container}>
      <Drawer.Backdrop className="browse-picker-backdrop" />
      <Drawer.Viewport className="browse-picker-viewport"><Drawer.Popup className={`browse-sort-picker browse-filter-picker ${className}`} initialFocus={initialFocus}>
        <Drawer.Title>{title}</Drawer.Title>
        <Drawer.Description className={description ? 'browse-maps-description' : 'browse-sr'}>{description || 'Choose an option and apply it.'}</Drawer.Description>
        {children}
        <Drawer.Close>Cancel</Drawer.Close>
      </Drawer.Popup></Drawer.Viewport>
    </Drawer.Portal>}
  </Drawer.Root>;
}

/** One chip's picker: large radio rows, applied with a live count. */
function ChipPicker({ container, picker, filters, onApply, onClose, countFor }) {
  const config = {
    twist: { title: 'Twistiness', key: 'minimum', options: TWISTINESS.map((label, i) => ({ value: i + 1, label })) },
    length: { title: 'Road length', key: 'minLen', options: LENGTHS.map(value => ({ value, label: `${value} miles or longer` })) },
    drive: { title: 'Drive time from you', key: 'driveMin', description: 'Straight-line estimate from your location (est.).',
      options: DRIVE_TIMES.map(value => ({ value, label: value ? `Within ${driveLabel(value).replace('≤ ', '')}` : 'Any distance' })) },
  }[picker];
  const [draft, setDraft] = useState(null);
  useEffect(() => { if (config) setDraft(filters[config.key]); }, [picker]); // eslint-disable-line react-hooks/exhaustive-deps
  const draftFilters = config && draft !== null ? { ...filters, [config.key]: draft } : null;
  const count = useLiveCount(!!config, draftFilters, countFor);
  return <Sheet container={container} open={!!config} onClose={onClose} title={config?.title} description={config?.description}>
    {config && <fieldset><legend className="browse-sr">{config.title}</legend>{config.options.map(option => <label key={option.value}>
      <span>{option.label}</span><input type="radio" name={`filter-${picker}`} value={option.value} checked={draft === option.value} onChange={() => setDraft(option.value)} />
    </label>)}</fieldset>}
    <button className="browse-sort-apply" onClick={() => { onApply(draftFilters); onClose(); }}>{showLabel(count)}</button>
  </Sheet>;
}

/** One row of the State list: the whole 52 px row is the tap target (ruling §1). */
function StateRow({ state, selected, onPick }) {
  return <button className="browse-state-row" aria-current={selected ? 'true' : undefined} onClick={() => onPick(state?.code || null)}>
    <span className="browse-state-check" aria-hidden="true">{selected ? '✓' : ''}</span>
    <span className="browse-state-name">{state ? state.name : 'All states'}</span>
    {state && <span className="browse-state-code" aria-hidden="true">{state.code}</span>}
  </button>;
}

/**
 * The State list, a second page inside the More sheet (ruling §1): "All states", "On the map now"
 * (the states covering the view, largest share first, at most 3) and A-Z, with search.
 */
function StatePage({ current, view, onPick }) {
  const [query, setQuery] = useState(''), [onMap, setOnMap] = useState([]);
  useEffect(() => {
    let live = true;
    loadOutlines().then(byCode => { if (live) setOnMap(statesOnMap(byCode, view)); }).catch(() => { /* the list still works without it */ });
    return () => { live = false; };
  }, [view?.join(',')]); // eslint-disable-line react-hooks/exhaustive-deps
  const matches = matchStates(query);
  return <div className="browse-state-page">
    <label className="browse-state-search"><Search size={18} aria-hidden="true" />
      <input type="search" placeholder="Search states" aria-label="Search states" value={query} onChange={event => setQuery(event.target.value)} enterKeyHint="search" autoComplete="off" />
    </label>
    <div className="browse-state-list">
      {query ? (matches.length ? matches.map(state => <StateRow key={state.code} state={state} selected={state.code === current} onPick={onPick} />)
        : <p className="browse-state-none">No state matches “{query.trim()}”.</p>) : <>
        <StateRow state={null} selected={!current} onPick={onPick} />
        {onMap.length > 0 && <><h3 className="browse-filter-legend">On the map now</h3>
          {onMap.map(state => <StateRow key={`map-${state.code}`} state={state} selected={state.code === current} onPick={onPick} />)}</>}
        <h3 className="browse-filter-legend">All states</h3>
        {STATES.map(state => <StateRow key={state.code} state={state} selected={state.code === current} onPick={onPick} />)}
      </>}
    </div>
  </div>;
}

/**
 * The More sheet: State (when the API can serve it), road type, lanes 2+ and hide urban, with a live count.
 * Picking a state applies at once, with anything else changed in the sheet, and closes it (ruling §1).
 */
function MoreSheet({ container, open, startOnState, filters, onApply, onPickState, onClose, countFor, statesAvailable, view }) {
  const [draft, setDraft] = useState(filters), [page, setPage] = useState('main');
  const backRef = useRef(null), stateRowRef = useRef(null);
  useEffect(() => { if (open) { setDraft(filters); setPage(startOnState ? 'state' : 'main'); } }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  // Moving between the pages keeps focus in the sheet: on the back control (never the search field,
  // so the keyboard doesn't cover the list), then back on the State row.
  const moved = useRef(false);
  useEffect(() => { if (!moved.current) return; (page === 'state' ? backRef : stateRowRef).current?.focus(); }, [page]);
  const go = next => { moved.current = true; setPage(next); };
  const count = useLiveCount(open && page === 'main', draft, countFor);
  const pick = code => { onPickState({ ...draft, state: code }); onClose(); };
  if (page === 'state') {
    return <Sheet container={container} open={open} onClose={onClose} title="State" className="browse-state-sheet" initialFocus={backRef}>
      <button ref={backRef} className="browse-state-back" onClick={() => go('main')}><ChevronLeft size={22} aria-hidden="true" />More filters</button>
      <StatePage current={draft.state} view={view} onPick={pick} />
    </Sheet>;
  }
  return <Sheet container={container} open={open} onClose={onClose} title="More filters">
    {statesAvailable && <fieldset><legend className="browse-filter-legend">State</legend>
      <button ref={stateRowRef} className="browse-state-open" onClick={() => go('state')}>
        <span>{draft.state ? stateName(draft.state) : 'All states'}</span><ChevronRight size={20} aria-hidden="true" />
      </button>
    </fieldset>}
    <fieldset><legend className="browse-filter-legend">Road type</legend>{Object.entries(ROAD_TYPES).map(([value, type]) => <label key={value}>
      <span>{type.label}</span><input type="radio" name="filter-road-type" value={value} checked={draft.roadType === value} onChange={() => setDraft({ ...draft, roadType: value })} />
    </label>)}</fieldset>
    <fieldset><legend className="browse-filter-legend">Road</legend>
      <label><span>Two lanes or more<small>For low and wide cars</small></span><input type="checkbox" role="switch" checked={draft.lanes2} onChange={event => setDraft({ ...draft, lanes2: event.target.checked })} /></label>
      <label><span>Hide urban roads<small>Leaves out residential streets</small></span><input type="checkbox" role="switch" checked={draft.hideUrban} onChange={event => setDraft({ ...draft, hideUrban: event.target.checked })} /></label>
    </fieldset>
    <button className="browse-sort-apply" onClick={() => { onApply(draft); onClose(); }}>{showLabel(count)}</button>
  </Sheet>;
}

export function FilterButton({ filters, onOpen }) {
  const changed = activeFilterCount(filters);
  return <button className="browse-filter-button" aria-label={changed ? `More filters, ${changed} changed` : 'More filters'} onClick={onOpen}>
    <SlidersHorizontal size={21} aria-hidden="true" />{changed > 0 && <b aria-hidden="true">{changed}</b>}
  </button>;
}

export function FilterChips({ filters, onChange, onPicker, locationKnown, onLocked, savedMode, onSaved }) {
  const state = filters.state && !savedMode ? stateName(filters.state) : null;
  return <div className="browse-chips" aria-label="Road filters">
    {/* A04 (ruling §1): the Saved chip leads the row. */}
    {onSaved && <button className="browse-chip-saved" aria-pressed={!!savedMode} onClick={onSaved}><Heart size={14} aria-hidden="true" fill={savedMode ? 'currentColor' : 'none'} />Saved</button>}
    {/* State filter (ruling §4): right after Saved, only while a state is picked; hidden in Saved mode, which ignores it.
        Its name opens the State list; ✕ clears it and leaves the map where it is. */}
    {state && <span className="browse-chip-state">
      <button className="browse-chip-state-name" aria-label={`State: ${state}. Change state`} onClick={() => onPicker('state')}>{state}</button>
      <button className="browse-chip-state-clear" aria-label={`Clear state filter (${state})`} onClick={() => onChange({ ...filters, state: null })}><span aria-hidden="true">✕</span></button>
    </span>}
    <button aria-pressed={filters.paved} onClick={() => onChange({ ...filters, paved: !filters.paved })}>{filters.paved ? 'Paved ✓' : 'Any surface'}</button>
    <button aria-pressed={filters.minimum > 1} aria-label="Choose twistiness" onClick={() => onPicker('twist')}>{TWISTINESS[filters.minimum - 1]} ⌄</button>
    <button aria-pressed={filters.minLen !== 5} aria-label="Choose minimum length" onClick={() => onPicker('length')}>{lengthLabel(filters.minLen)} ⌄</button>
    {locationKnown
      ? <button aria-pressed={filters.driveMin > 0} aria-label="Choose drive time" onClick={() => onPicker('drive')}>{driveLabel(filters.driveMin)} ⌄</button>
      : <button data-locked="true" className="browse-chip-locked" aria-label="Drive time needs your location" onClick={onLocked}><Lock size={13} aria-hidden="true" /> Drive time</button>}
  </div>;
}

export function FilterSheets({ container, picker, filters, onApply, onPickState, onClose, countFor, statesAvailable, view }) {
  const more = picker === 'more' || picker === 'state' && statesAvailable;
  return <>
    <ChipPicker container={container} picker={more || picker === 'state' ? null : picker} filters={filters} onApply={onApply} onClose={onClose} countFor={countFor} />
    <MoreSheet container={container} open={more} startOnState={picker === 'state'} filters={filters} onApply={onApply} onPickState={onPickState}
      onClose={onClose} countFor={countFor} statesAvailable={statesAvailable} view={view} />
  </>;
}
