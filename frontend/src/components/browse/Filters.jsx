import React, { useEffect, useState } from 'react';
import { Drawer } from '@base-ui/react/drawer';
import { Heart, Lock, SlidersHorizontal } from 'lucide-react';
import { DRIVE_TIMES, LENGTHS, ROAD_TYPES, TWISTINESS, activeFilterCount, driveLabel, lengthLabel } from './filtersModel';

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

function Sheet({ container, open, onClose, title, description, children }) {
  return <Drawer.Root open={open} onOpenChange={next => { if (!next) onClose(); }}>
    {container && <Drawer.Portal container={container}>
      <Drawer.Backdrop className="browse-picker-backdrop" />
      <Drawer.Viewport className="browse-picker-viewport"><Drawer.Popup className="browse-sort-picker browse-filter-picker">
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

/** The More sheet: road type, lanes 2+ and hide urban, with a live count. */
function MoreSheet({ container, open, filters, onApply, onClose, countFor }) {
  const [draft, setDraft] = useState(filters);
  useEffect(() => { if (open) setDraft(filters); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const count = useLiveCount(open, draft, countFor);
  return <Sheet container={container} open={open} onClose={onClose} title="More filters">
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
  return <div className="browse-chips" aria-label="Road filters">
    {/* A04 (ruling §1): the Saved chip leads the row. */}
    {onSaved && <button className="browse-chip-saved" aria-pressed={!!savedMode} onClick={onSaved}><Heart size={14} aria-hidden="true" fill={savedMode ? 'currentColor' : 'none'} />Saved</button>}
    <button aria-pressed={filters.paved} onClick={() => onChange({ ...filters, paved: !filters.paved })}>{filters.paved ? 'Paved ✓' : 'Any surface'}</button>
    <button aria-pressed={filters.minimum > 1} aria-label="Choose twistiness" onClick={() => onPicker('twist')}>{TWISTINESS[filters.minimum - 1]} ⌄</button>
    <button aria-pressed={filters.minLen !== 5} aria-label="Choose minimum length" onClick={() => onPicker('length')}>{lengthLabel(filters.minLen)} ⌄</button>
    {locationKnown
      ? <button aria-pressed={filters.driveMin > 0} aria-label="Choose drive time" onClick={() => onPicker('drive')}>{driveLabel(filters.driveMin)} ⌄</button>
      : <button data-locked="true" className="browse-chip-locked" aria-label="Drive time needs your location" onClick={onLocked}><Lock size={13} aria-hidden="true" /> Drive time</button>}
  </div>;
}

export function FilterSheets({ container, picker, filters, onApply, onClose, countFor }) {
  return <>
    <ChipPicker container={container} picker={picker === 'more' ? null : picker} filters={filters} onApply={onApply} onClose={onClose} countFor={countFor} />
    <MoreSheet container={container} open={picker === 'more'} filters={filters} onApply={onApply} onClose={onClose} countFor={countFor} />
  </>;
}
