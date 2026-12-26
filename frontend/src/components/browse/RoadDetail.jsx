import React, { useEffect, useState } from 'react';
import { Drawer } from '@base-ui/react/drawer';
import { Navigation, Share, Heart, ChevronDown, ChevronLeft, ChevronRight } from 'lucide-react';
import { SCALE } from './roadStyle';
import { attributeLine, bestStretch, navigationLinks, readSaved, ribbonGradient, roadPath, toggleSaved } from './detailModel';

const storage = () => { try { return window.localStorage; } catch { return null; } };
const score = value => Number.isFinite(value) ? Math.round(value).toLocaleString('en-US') : '—';

export function Step({ step, small }) {
  const scale = SCALE[step - 1];
  if (!scale) return null;
  return <span className={`browse-step${small ? ' browse-step-small' : ''}`} data-step={step} style={{ background: scale.color, color: step < 3 ? '#111114' : '#fff' }}>{step}</span>;
}

/** Static F3 ribbon: display runs, the best-stretch bracket and its label. Scrubbing is F4a. */
function Ribbon({ road }) {
  const best = bestStretch(road);
  return <div className="browse-ribbon-block">
    <div className="browse-ribbon" role="img" aria-label={`Twistiness along ${road.title}${best ? `; ${best.label} mi` : ''}`}>
      <div className="browse-ribbon-paint" style={{ background: ribbonGradient(road) }} />
      {best && <i className="browse-best-bracket" aria-hidden="true" style={{ left: `${best.left}%`, width: `${best.width}%` }} />}
    </div>
    {best && <p className="browse-best-label"><span aria-hidden="true">⌜ </span>{best.label} mi</p>}
  </div>;
}

function Continues({ continues, onOpen }) {
  const links = [['prev', continues?.prev], ['next', continues?.next]].filter(([, item]) => item);
  if (!links.length) return null;
  return <nav className="browse-continues" aria-label="Road continues">
    {links.map(([direction, item]) => <button key={direction} data-direction={direction} onClick={() => onOpen(item)}>
      {direction === 'prev' && <ChevronLeft size={18} aria-hidden="true" />}
      <span><small>{direction === 'prev' ? 'Continues from' : 'Continues into'}</small><b>{item.title}</b><small>{item.subtitle}</small></span>
      {direction === 'next' && <ChevronRight size={18} aria-hidden="true" />}
    </button>)}
  </nav>;
}

function WhyScore({ road }) {
  const best = bestStretch(road), step = SCALE[road.label_step - 1];
  return <details className="browse-why">
    <summary>Why this score?</summary>
    <p>The score, {score(road.peak_density)}, measures how tightly the road curves over its twistiest stretch{best ? ` (mile ${best.label.split(' · ')[1]})` : ''}. That places it at step {road.label_step}, {step?.label}.
      {Number.isFinite(road.twisty_plus_share) ? ` ${Math.round(road.twisty_plus_share * 100)}% of the road is Twisty or more.` : ''}</p>
    <p>Est. time uses typical speeds for this kind of road. Surface{road.attributes?.surface_assumed ? ' is assumed from the road type (*) and' : ''} and access come from OpenStreetMap and can be out of date.</p>
  </details>;
}

function Missing({ missing, onOpen, onBack }) {
  const hint = missing.hint;
  return <div className="browse-detail-missing" role="status">
    <h1>Road not found</h1>
    {hint ? <>
      <p>Serpe's road data has changed since this link was made. The closest road with the same name is:</p>
      <button className="browse-detail-hint" onClick={() => onOpen(hint)}><b>{hint.name}</b><small>{hint.subtitle}</small></button>
    </> : <p>This road isn't in Serpe's current road data.</p>}
    <button className="browse-detail-secondary" onClick={onBack}>Back to roads</button>
  </div>;
}

/**
 * The detail face: header (title, subtitle, score row, ribbon) above the fold,
 * stats, attributes, Continues and "Why this score" below it.
 */
export function RoadDetailBody({ selection, onBack, onOpen, onRetry }) {
  const { road, summary, status, missing } = selection;
  const face = road || summary;
  return <div className="browse-detail" data-status={status}>
    <div className="browse-detail-nav">
      <button className="browse-list-button" aria-label="Back to road list" onClick={onBack}><ChevronDown size={18} aria-hidden="true" />List</button>
    </div>
    {status === 'missing' ? <Missing missing={missing} onOpen={onOpen} onBack={onBack} /> :
    <article className="browse-detail-card" data-road-id={face?.id} aria-busy={status === 'loading'}>
      <h1 title={face?.title}>{face?.title || (status === 'loading' ? 'Loading road…' : 'Unnamed road')}</h1>
      <p className="browse-detail-sub" title={face?.subtitle}>{face?.subtitle || ' '}</p>
      <div className="browse-score-row">
        {face && <Step step={face.label_step} />}
        <span>{SCALE[face?.label_step - 1]?.label || ''}</span>
        <b className="browse-big-score">{score(face?.peak_density)}</b>
      </div>
      {road ? <Ribbon road={road} /> : <div className="browse-ribbon-block browse-ribbon-pending" aria-hidden="true" />}
      {status === 'error' && <p className="browse-notice-inline" role="alert">Road details could not be loaded. <button onClick={onRetry}>Retry</button></p>}
      {road && <div className="browse-detail-more">
        <div className="browse-stats">
          <div><b>{road.length_mi.toFixed(1)} mi</b><small>length</small></div>
          <div><b>{Number.isFinite(road.estimated_drive_time_min) ? `~${Math.round(road.estimated_drive_time_min)} min` : '—'}</b><small>est. time</small></div>
          <div><b>{Number.isFinite(road.twisty_plus_share) ? `${Math.round(road.twisty_plus_share * 100)}%` : '—'}</b><small>twisty+</small></div>
          {Number.isFinite(road.hairpin_count) && <div><b>{road.hairpin_count}</b><small>hairpins</small></div>}
        </div>
        {attributeLine(road) && <p className="browse-attributes">{attributeLine(road)}</p>}
        {!!road.attributes?.seasonal_notes?.length && <p className="browse-attributes">Seasonal: {road.attributes.seasonal_notes.join('; ')}</p>}
        <Continues continues={road.continues} onOpen={onOpen} />
        <WhyScore road={road} />
      </div>}
    </article>}
  </div>;
}

/** Sticky footer: Open in Maps (app chooser), Save (local) and Share. */
export function RoadDetailActions({ road, container }) {
  const [saved, setSaved] = useState(false), [notice, setNotice] = useState(''), [chooser, setChooser] = useState(false);
  useEffect(() => { setSaved(!!road && readSaved(storage()).some(item => item.id === road.id)); setNotice(''); }, [road?.id]);
  useEffect(() => { if (!notice) return; const timer = setTimeout(() => setNotice(''), 4000); return () => clearTimeout(timer); }, [notice]);
  if (!road) return null;
  const links = navigationLinks(road);
  async function share() {
    const url = new URL(roadPath(road), window.location.origin).toString();
    try {
      if (navigator.share) { await navigator.share({ title: road.title, text: `${road.title} on Serpe`, url }); return; }
      await navigator.clipboard.writeText(url); setNotice('Link copied.');
    } catch (error) {
      if (error?.name !== 'AbortError') setNotice(`Copy this link: ${url}`);
    }
  }
  function save() {
    const result = toggleSaved(storage(), road);
    setSaved(result.saved);
    setNotice(result.stored ? (result.saved ? 'Saved on this device.' : 'Removed from saved roads.') : 'Saving is unavailable in this browser.');
  }
  return <footer className="browse-detail-actions" data-base-ui-swipe-ignore="">
    <div className="browse-actions">
      <button className="browse-primary" disabled={!links.length} onClick={() => setChooser(true)}><Navigation size={20} aria-hidden="true" />Open in Maps</button>
      <button aria-label={saved ? 'Remove from saved roads' : 'Save road'} aria-pressed={saved} onClick={save}><Heart size={22} aria-hidden="true" fill={saved ? 'currentColor' : 'none'} /></button>
      <button aria-label="Share road" onClick={share}><Share size={21} aria-hidden="true" /></button>
    </div>
    {notice && <p className="browse-footer-notice" role="status">{notice}</p>}
    <Drawer.Root open={chooser} onOpenChange={setChooser}>
      {container && <Drawer.Portal container={container}>
        <Drawer.Backdrop className="browse-picker-backdrop" />
        <Drawer.Viewport className="browse-picker-viewport"><Drawer.Popup className="browse-sort-picker browse-maps-picker">
          <Drawer.Title>Directions to the start</Drawer.Title>
          <Drawer.Description className="browse-maps-description">{road.title} · opens in another app</Drawer.Description>
          <ul>{links.map(link => <li key={link.app}><a href={link.href} target="_blank" rel="noreferrer" data-app={link.app} onClick={() => setChooser(false)}>{link.app}<ChevronRight size={18} aria-hidden="true" /></a></li>)}</ul>
          <Drawer.Close>Cancel</Drawer.Close>
        </Drawer.Popup></Drawer.Viewport>
      </Drawer.Portal>}
    </Drawer.Root>
  </footer>;
}
