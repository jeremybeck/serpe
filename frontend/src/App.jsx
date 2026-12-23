import React, { lazy, Suspense, useEffect, useState } from 'react';
import LegacyApp from './LegacyApp';
import { getCoverage } from './services/api';
import { registerServiceWorker } from './pwa';

const BrowseShell = lazy(() => import('./components/browse/BrowseShell'));

/** F6: a new deploy's shell waits for this tap (or the next launch); it never replaces a page mid-use. */
function UpdatePrompt() {
  const [reload, setReload] = useState(null);
  useEffect(() => registerServiceWorker(apply => setReload(() => apply)) && undefined, []);
  if (!reload) return null;
  return <div role="status" aria-live="polite" className="serpe-update-prompt" style={{ position:'fixed', zIndex:1000, left:'50%', transform:'translateX(-50%)',
    bottom:'calc(16px + env(safe-area-inset-bottom))', display:'flex', alignItems:'center', gap:12, padding:'8px 8px 8px 16px', borderRadius:999,
    background:'#111114', color:'#fff', font:'600 15px/20px -apple-system,system-ui,sans-serif', boxShadow:'0 6px 24px #0004', whiteSpace:'nowrap' }}>
    New version<button onClick={reload} style={{ minHeight:44, padding:'0 16px', border:0, borderRadius:999, background:'#14532D', color:'#fff', font:'inherit' }}>Reload</button>
  </div>;
}

export default function App() {
  return <><Shell /><UpdatePrompt /></>;
}

function Shell() {
  const [capability, setCapability] = useState(null);
  useEffect(()=>{
    // Only the new shell owns safe-area layout. Preserve the legacy viewport
    // contract on phones whose notch would otherwise cover its fixed controls.
    document.querySelector('meta[name="viewport"]')?.setAttribute('content',
      `width=device-width, initial-scale=1${capability?', viewport-fit=cover':''}`);
  },[capability]);
  useEffect(() => {
    const controller = new AbortController();
    getCoverage(controller.signal).then(coverage => {
      setCapability(coverage?.available === true && coverage.type === 'FeatureCollection'
        && Array.isArray(coverage.features) ? coverage : false);
    }).catch(() => { if (!controller.signal.aborted) setCapability(false); });
    return () => controller.abort();
  }, []);
  if (capability === null) return <div role="status" className="p-6">Opening Serpe…</div>;
  if (!capability) return <LegacyApp />;
  return <Suspense fallback={<div role="status" className="p-6">Opening map…</div>}><BrowseShell coverage={capability} /></Suspense>;
}
