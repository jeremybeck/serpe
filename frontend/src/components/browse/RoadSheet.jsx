import React, { useMemo, useState } from 'react';
import { Drawer } from '@base-ui/react/drawer';
import { SCALE } from './roadStyle';
import { RoadDetailActions, RoadDetailBody } from './RoadDetail';
import { SCRUB_PX } from './detailModel';


export function RoadList({ roads, loading, capped, onSelect, lastSelected }) {
  return <ul className="browse-road-list" aria-label="Roads in view" aria-busy={loading}>
    {roads.map(road => {
      const step = SCALE[road.label_step - 1];
      if (!step) return null;
      const metadata = [road.ref, Number.isFinite(road.length_mi) ? `${road.length_mi.toFixed(1)} mi` : null,
        Number.isFinite(road.estimated_drive_time_min) ? `~${Math.round(road.estimated_drive_time_min)} min` : null].filter(Boolean);
      return <li className="browse-road-row" key={road.id} data-road-id={road.id} data-step={road.label_step} data-last-selected={road.id===lastSelected||undefined}>
        <button className="browse-row-button" onClick={()=>onSelect?.(road)} aria-label={`${road.title || road.road_name || road.ref || 'Unnamed road'}, ${step.label}`}>
        <span className="browse-step" style={{ background:step.color, color:road.label_step < 3 ? '#111114' : '#fff' }}>{road.label_step}</span>
        <span className="browse-row-main"><strong title={road.title}>{road.title || road.road_name || road.ref || 'Unnamed road'}</strong><small title={metadata.join(' · ')}>{metadata.map((part,i)=><React.Fragment key={i}>{i>0?' · ':null}<span className={i===0&&road.ref?'browse-row-ref':undefined}>{part}</span></React.Fragment>)}</small></span>
        <span className="browse-row-score"><b>{Number.isFinite(road.peak_density) ? Math.round(road.peak_density).toLocaleString() : '—'}</b><small>{step.label}</small></span>
        </button>
      </li>;
    })}
    {capped && !!roads.length && <li className="browse-road-row browse-row-zoom" aria-disabled="true">Zoom in to see every road</li>}
    {loading && !roads.length && Array.from({length:6},(_,i)=><li key={i} className="browse-road-row browse-row-skeleton" aria-hidden="true"><i/><span/><b/></li>)}
  </ul>;
}

const inView = n => `${n.toLocaleString()} ${n===1?'road':'roads'} in view`;

export default function RoadSheet({ container, desktop, snap, onSnap, bottomInset, detailPx, roads, count, capped, sort, onSort, loading, error, locationNote, empty, attributionFooter, selection, onSelect, onBack, onOpen, onRetryDetail, lastSelected, scrub, carousel }) {
  const [picker, setPicker] = useState(false), [draft, setDraft] = useState(sort);
  // S18: with a road open, Scrub (192 + safe bottom) takes Peek's place: Scrub → Detail → Full.
  const detents=selection?['scrub','detail',1]:['peek',.45,1];
  const points=useMemo(()=>[selection?`${SCRUB_PX+bottomInset}px`:`${64+bottomInset}px`,selection?`${detailPx}px`:.45,1],[bottomInset,selection,detailPx]);
  const detailBody = selection && <div className="browse-sheet-body browse-detail-body" data-base-ui-swipe-ignore="">
    <div className="browse-sheet-scroll" data-base-ui-swipe-ignore=""><RoadDetailBody selection={selection} onBack={onBack} onOpen={onOpen} onRetry={onRetryDetail} scrub={scrub} carousel={carousel}/></div>
    <RoadDetailActions road={selection.road} container={container}/>
  </div>;
  const body = detailBody || <div className="browse-sheet-body" data-base-ui-swipe-ignore="">
    <div className="browse-sheet-heading">
      <h1 aria-live="polite">{loading && !roads.length ? 'Finding roads…' : capped ? `Twistiest ${roads.length.toLocaleString()} in view` : inView(count)}</h1>
      <button aria-label="Sort roads" onClick={()=>{setDraft(sort);setPicker(true);}}>↕ {sort==='longest'?'Longest':'Twistiest'}</button>
    </div>
    {locationNote && <p className="browse-location">{locationNote}</p>}
    {!capped && count>roads.length && <p className="browse-list-update">Showing {roads.length.toLocaleString()} of {count.toLocaleString()} roads</p>}
    {loading && !!roads.length && <p className="browse-list-update" role="status">Updating roads…</p>}
    <div className="browse-sheet-scroll" data-base-ui-swipe-ignore="">
      {!loading && !error && !roads.length ? empty : <RoadList roads={roads} loading={loading} capped={capped} onSelect={onSelect} lastSelected={lastSelected}/>}
    </div>
    {attributionFooter && <footer className="browse-sheet-attribution" data-base-ui-swipe-ignore="">{attributionFooter}</footer>}
  </div>;
  const sortPicker = <Drawer.Root open={picker} onOpenChange={setPicker}>
    {container && <Drawer.Portal container={container}>
      <Drawer.Backdrop className="browse-picker-backdrop"/>
      <Drawer.Viewport className="browse-picker-viewport"><Drawer.Popup className="browse-sort-picker">
        <Drawer.Title>Sort roads</Drawer.Title><Drawer.Description className="browse-sr">Choose how to rank the roads in view.</Drawer.Description>
        <fieldset><legend className="browse-sr">Road order</legend>{['twistiest','longest'].map(value=><label key={value}>
          <span>{value==='twistiest'?'Twistiest':'Longest'}</span><input type="radio" name="road-sort" value={value} checked={draft===value} onChange={()=>setDraft(value)}/>
        </label>)}</fieldset>
        <button className="browse-sort-apply" onClick={()=>{onSort(draft);setPicker(false);}}>Apply sort</button>
        <Drawer.Close>Cancel</Drawer.Close>
      </Drawer.Popup></Drawer.Viewport>
    </Drawer.Portal>}
  </Drawer.Root>;
  if (desktop) return <aside className="browse-rail" aria-label={selection?'Road detail':'Road list'}>{body}{sortPicker}</aside>;
  return <Drawer.Root open modal={false} disablePointerDismissal snapPoints={points} snapPoint={points[Math.max(0,detents.indexOf(snap))]}
    onSnapPointChange={value=>{const i=points.indexOf(value);onSnap(i<0?detents[0]:detents[i]);}} onOpenChange={open=>{if(!open)onSnap(detents[0]);}}>
    {container && <Drawer.Portal container={container}><Drawer.Viewport className="browse-sheet-viewport">
      <Drawer.Popup className="browse-sheet" initialFocus={false} finalFocus={false}>
        <Drawer.Title className="browse-sr">{selection?'Road detail':'Road list'}</Drawer.Title>
        <Drawer.Description className="browse-sr">{selection?'Drag the handle or use its arrow keys to resize. Detail shows the whole road on the map above.':'Drag the handle or use its arrow keys to resize. Scroll the list to browse roads.'}</Drawer.Description>
        <button className="browse-grabber" aria-label="Resize road sheet" title={snap===1?'Full height':snap==='peek'?'Peek height':snap==='scrub'?'Scrub height':snap==='detail'?'Detail height':'Half height'}
          onClick={()=>onSnap(detents[(detents.indexOf(snap)+1)%3])}
          onKeyDown={event=>{if(['ArrowUp','ArrowDown'].includes(event.key)){event.preventDefault();onSnap(detents[Math.max(0,Math.min(2,detents.indexOf(snap)+(event.key==='ArrowUp'?1:-1)))]);}}}><i/></button>
        {body}
      </Drawer.Popup>
    </Drawer.Viewport></Drawer.Portal>}
    {sortPicker}
  </Drawer.Root>;
}
