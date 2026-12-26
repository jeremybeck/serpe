import React, { lazy, Suspense, useEffect, useState } from 'react';
import LegacyApp from './LegacyApp';
import { getCoverage } from './services/api';

const BrowseShell = lazy(() => import('./components/browse/BrowseShell'));
export default function App() {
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
