import React, { lazy, Suspense, useEffect, useState } from 'react';
import LegacyApp from './LegacyApp';
import { getCoverage } from './services/api';
import { registerServiceWorker } from './pwa';

const BrowseShell = lazy(() => import('./components/browse/BrowseShell'));
const Privacy = lazy(() => import('./components/Privacy'));

/** F6: a new deploy's shell waits for this tap (or the next launch); it never replaces a page mid-use. */
function UpdatePrompt() {
  const [reload, setReload] = useState(null);
  // v1 polish (F6 QA N3): the pill can be dismissed for this session; the new build still
  // takes over on a later launch, and the pill returns in the next session.
  const [dismissed, setDismissed] = useState(() => { try { return sessionStorage.getItem('serpe.updateDismissed') === '1'; } catch { return false; } });
  useEffect(() => registerServiceWorker(apply => setReload(() => apply)) && undefined, []);
  if (!reload || dismissed) return null;
  const dismiss = () => { setDismissed(true); try { sessionStorage.setItem('serpe.updateDismissed', '1'); } catch { /* private mode: dismiss for this page */ } };
  return <div role="status" aria-live="polite" className="serpe-update-prompt" style={{ position:'fixed', zIndex:1000, left:'50%', transform:'translateX(-50%)',
    bottom:'calc(16px + env(safe-area-inset-bottom))', display:'flex', alignItems:'center', gap:12, padding:'8px 8px 8px 16px', borderRadius:999,
    background:'#111114', color:'#fff', font:'600 15px/20px -apple-system,system-ui,sans-serif', boxShadow:'0 6px 24px #0004', whiteSpace:'nowrap' }}>
    New version<button onClick={reload} style={{ minHeight:44, padding:'0 16px', border:0, borderRadius:999, background:'#14532D', color:'#fff', font:'inherit' }}>Reload</button>
    <button onClick={dismiss} aria-label="Dismiss update" style={{ minHeight:44, minWidth:44, border:0, borderRadius:999, background:'transparent', color:'#fff', font:'400 22px/1 -apple-system,system-ui,sans-serif' }}>×</button>
  </div>;
}

/**
 * v1 polish (F6 QA N2): an installed app launched without a network must not drop to the
 * legacy app (which also needs the network). Only a network failure lands here; an API
 * that answers "not ready" still opens the legacy app (the F1 rollout gate).
 */
function Offline({ onRetry }) {
  useEffect(() => { window.addEventListener('online', onRetry); return () => window.removeEventListener('online', onRetry); }, [onRetry]);
  return <main role="main" aria-label="Serpe offline" style={{ minHeight:'100dvh', display:'grid', placeItems:'center', padding:'24px', background:'#FAF9F6', color:'#111114',
    font:'17px/22px -apple-system,"SF Pro Text",system-ui,sans-serif', textAlign:'center' }}>
    <div style={{ maxWidth:320 }}>
      <svg aria-hidden="true" width="36" height="52" viewBox="0 0 24 32" fill="none" style={{ color:'#14532D', display:'block', margin:'0 auto' }}><path d="M20 4C3-1 1 12 12 15S25 31 4 27" stroke="currentColor" strokeWidth="5" strokeLinecap="round" /><path d="M20 4C3-1 1 12 12 15S25 31 4 27" stroke="#fff" strokeWidth="1" strokeDasharray="3 4" /></svg>
      <h1 style={{ margin:'12px 0 8px', font:'600 24px/28px "Barlow Semi Condensed",system-ui,sans-serif' }}>You're offline</h1>
      <p style={{ margin:'0 0 16px', color:'#62666B', fontSize:15, lineHeight:'20px' }}>Serpe needs a connection for roads.</p>
      <button onClick={onRetry} style={{ minHeight:44, padding:'0 20px', border:0, borderRadius:999, background:'#14532D', color:'#fff', font:'600 15px/20px inherit' }}>Try again</button>
    </div>
  </main>;
}

export default function App() {
  // A04: /privacy is a plain page that never waits on the road data (Google's branding page links to it).
  if (window.location.pathname.replace(/\/$/, '') === '/privacy') return <Suspense fallback={null}><Privacy /></Suspense>;
  return <><Shell /><UpdatePrompt /></>;
}

function Shell() {
  const [capability, setCapability] = useState(null), [attempt, setAttempt] = useState(0);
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
    }).catch(error => {
      if (controller.signal.aborted) return;
      const network = (typeof navigator !== 'undefined' && navigator.onLine === false) || error?.code === 'ERR_NETWORK';
      setCapability(network ? 'offline' : false);
    });
    return () => controller.abort();
  }, [attempt]);
  if (capability === null) return <div role="status" className="p-6">Opening Serpe…</div>;
  if (capability === 'offline') return <Offline onRetry={() => { setCapability(null); setAttempt(n => n + 1); }} />;
  if (!capability) return <LegacyApp />;
  return <Suspense fallback={<div role="status" className="p-6">Opening map…</div>}><BrowseShell coverage={capability} /></Suspense>;
}
