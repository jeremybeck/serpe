import React, { useEffect, useRef, useState } from 'react';
import { Drawer } from '@base-ui/react/drawer';
import { Navigation, Share, Heart, ChevronDown, ChevronLeft, ChevronRight } from 'lucide-react';
import { SCALE } from './roadStyle';
import { useCardCarousel } from './carousel';
import { useReducedMotion } from './heroMotion';
import { attributeLine, bestStretch, navigationLinks, readSaved, ribbonGradient, roadPath, toggleSaved } from './detailModel';

const storage = () => { try { return window.localStorage; } catch { return null; } };
const score = value => Number.isFinite(value) ? Math.round(value).toLocaleString('en-US') : '—';

export function Step({ step, small }) {
  const scale = SCALE[step - 1];
  if (!scale) return null;
  return <span className={`browse-step${small ? ' browse-step-small' : ''}`} data-step={step} style={{ background: scale.color, color: step < 3 ? '#111114' : '#fff' }}>{step}</span>;
}

/**
 * F4a ribbon: display runs over the scored length, the best-stretch bracket and a
 * scrub thumb. A 48 px zone isolated from sheet gestures (data-base-ui-swipe-ignore
 * plus stopPropagation); drag, tap-to-jump, arrows (100 m), Home and End.
 */
function Ribbon({ road, scrub }) {
  const best = bestStretch(road), dragging = useRef(false);
  const length = scrub?.track?.length || road.scored_length_m || 0, distance = scrub?.distance ?? 0;
  const pct = length ? distance / length * 100 : 0;
  function update(event) {
    const box = event.currentTarget.getBoundingClientRect();
    scrub?.change(Math.max(0, Math.min(1, (event.clientX - box.left) / box.width)) * length);
  }
  return <div className="browse-ribbon-block" data-base-ui-swipe-ignore="" data-ribbon="true">
    <div className="browse-ribbon" role="slider" tabIndex={0} aria-label={`Distance along ${road.title}`}
      aria-valuemin={0} aria-valuemax={Math.round(length)} aria-valuenow={Math.round(distance)}
      aria-valuetext={`${scrub?.readout || ''} along ${road.title}`}
      onPointerDown={event => { event.stopPropagation(); dragging.current = true; event.currentTarget.setPointerCapture?.(event.pointerId); update(event); }}
      onPointerMove={event => { if (dragging.current) { event.stopPropagation(); update(event); } }}
      onPointerUp={event => { dragging.current = false; event.stopPropagation(); }}
      onPointerCancel={() => { dragging.current = false; }}
      onKeyDown={event => {
        const delta = { ArrowRight: 100, ArrowUp: 100, ArrowLeft: -100, ArrowDown: -100 }[event.key];
        if (delta === undefined && event.key !== 'Home' && event.key !== 'End') return;
        event.preventDefault(); event.stopPropagation();
        // Step from the target, not the gliding display value, so held or repeated keys add up.
        const target = scrub?.target ?? distance;
        scrub?.change(event.key === 'Home' ? 0 : event.key === 'End' ? length : Math.max(0, Math.min(length, target + delta)));
      }}>
      <div className="browse-ribbon-paint" style={{ background: ribbonGradient(road) }} />
      {best && <i className="browse-best-bracket" aria-hidden="true" style={{ left: `${best.left}%`, width: `${best.width}%` }} />}
      <i className="browse-ribbon-cursor" aria-hidden="true" style={{ left: `${pct}%` }} />
      <span className="browse-thumb-label" aria-hidden="true" style={{ left: `clamp(24px,${pct}%,calc(100% - 24px))` }}>{(distance / 1609.344).toFixed(1)} mi</span>
    </div>
    {best && <button className="browse-best" data-base-ui-swipe-ignore="" aria-pressed={scrub?.bestView || false} onClick={() => scrub?.onBest()}>
      <span className="browse-best-label"><span className="browse-best-mark" aria-hidden="true">⌜ </span>{best.label} mi</span>
      <span className="browse-best-arrow" aria-hidden="true">↗</span>
    </button>}
    {/* S18 follow-up (Design, a231f62): at Scrub the best stretch is one line of plain text; its action is
        the top row's 44 px toggle. The button above is for Detail and Full. */}
    {best && <p className="browse-best-line">{best.label} mi{Number.isFinite(road.length_mi) ? ` · ${road.length_mi.toFixed(1)} mi` : ''}</p>}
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
/** A neighbour's real road face, read-only, so the card that slides in is the actual next road. */
function NeighborCard({ road }) {
  if (!road) return <article className="browse-detail-card browse-card-neighbor browse-card-empty" aria-hidden="true" />;
  const best = road.display_runs ? bestStretch(road) : null;
  return <article className="browse-detail-card browse-card-neighbor" aria-hidden="true" inert data-road-id={road.id}>
    <div className="browse-card-head"><span className="browse-head-chevron" /><Step step={road.label_step} small />
      <h1 title={road.title}>{road.title || 'Unnamed road'}</h1><b className="browse-head-score">{score(road.peak_density)}</b><span className="browse-head-chevron" /></div>
    <p className="browse-detail-sub">{road.subtitle || '\u00a0'}</p>
    <div className="browse-score-row"><Step step={road.label_step} /><span>{SCALE[road.label_step - 1]?.label || ''}</span><b className="browse-big-score">{score(road.peak_density)}</b></div>
    <div className="browse-ribbon-block"><div className="browse-ribbon browse-ribbon-static">
      {road.display_runs ? <div className="browse-ribbon-paint" style={{ background: ribbonGradient(road) }} /> : <div className="browse-ribbon-paint browse-ribbon-pending" />}
      {best && <i className="browse-best-bracket" style={{ left: `${best.left}%`, width: `${best.width}%` }} />}
    </div>{best && <p className="browse-best-static">⌜ {best.label} mi</p>}</div>
  </article>;
}

export function RoadDetailBody({ selection, onBack, onOpen, onRetry, scrub, carousel }) {
  const { road, summary, status, missing } = selection;
  const face = road || summary;
  const reduced = useReducedMotion(), trackRef = useRef(null), carouselRef = useRef(null);
  const nav = carousel || { index: -1, total: 0, prev: null, next: null, onCommit: () => {} };
  const canPrev = !!nav.prev, canNext = !!nav.next;
  const motion = useCardCarousel({ trackRef, carouselRef, canPrev, canNext, reduced, onCommit: nav.onCommit, resetKey: selection.id });
  function carouselKey(event) {
    if (event.target.closest('[data-ribbon]')) return;
    if (event.key === 'ArrowLeft') { event.preventDefault(); motion.page(-1); }
    if (event.key === 'ArrowRight') { event.preventDefault(); motion.page(1); }
  }
  return <div className="browse-detail" data-status={status}>
    <div className="browse-detail-nav">
      <button className="browse-list-button" aria-label="Back to road list" onClick={onBack}><ChevronDown size={18} aria-hidden="true" />List</button>
      {nav.total > 1 && nav.index >= 0 && <div className="browse-paging">
        <button aria-label="Previous road" disabled={!canPrev} onClick={() => motion.page(-1)}><ChevronLeft size={22} aria-hidden="true" /></button>
        <span className="browse-counter">{nav.index + 1} of {nav.total}</span>
        <button aria-label="Next road" disabled={!canNext} onClick={() => motion.page(1)}><ChevronRight size={22} aria-hidden="true" /></button>
      </div>}
    </div>
    {status === 'missing' ? <Missing missing={missing} onOpen={onOpen} onBack={onBack} /> :
    <div className="browse-carousel" ref={carouselRef} data-base-ui-swipe-ignore="" data-dragging="false" tabIndex={-1}
      aria-roledescription="carousel" aria-label="Roads" onKeyDown={carouselKey}
      onPointerDown={motion.onPointerDown} onPointerMove={motion.onPointerMove} onPointerUp={motion.onPointerUp} onPointerCancel={motion.onPointerCancel}>
      <div className="browse-track" ref={trackRef} data-settling="false" data-offset="0">
        <NeighborCard road={nav.prev} />
        <article key={selection.id} className="browse-detail-card browse-card-current" data-road-id={face?.id} aria-busy={status === 'loading'}
          aria-roledescription="slide" aria-label={nav.index >= 0 ? `${nav.index + 1} of ${nav.total}` : face?.title}>
          {/* S18: at Scrub this is the one header row (‹ step title score ›) and the card's swipe zone;
              at Detail only the title shows and the pager row above keeps the chevrons. */}
          <div className="browse-card-head">
            <button className="browse-head-chevron" aria-label="Previous road" disabled={!canPrev} onClick={() => motion.page(-1)}><ChevronLeft size={24} aria-hidden="true" /></button>
            {face && <Step step={face.label_step} small />}
            <h1 title={face?.title}>{face?.title || (status === 'loading' ? 'Loading road…' : 'Unnamed road')}</h1>
            <b className="browse-head-score">{score(face?.peak_density)}</b>
            <button className="browse-head-chevron" aria-label="Next road" disabled={!canNext} onClick={() => motion.page(1)}><ChevronRight size={24} aria-hidden="true" /></button>
          </div>
          <p className="browse-detail-sub" title={face?.subtitle}>{face?.subtitle || '\u00a0'}</p>
          <div className="browse-score-row">
            {face && <Step step={face.label_step} />}
            <span>{SCALE[face?.label_step - 1]?.label || ''}</span>
            <b className="browse-big-score">{score(face?.peak_density)}</b>
          </div>
          {road ? <Ribbon road={road} scrub={scrub} /> : <div className="browse-ribbon-block browse-ribbon-pending" aria-hidden="true" />}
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
        </article>
        <NeighborCard road={nav.next} />
      </div>
    </div>}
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
