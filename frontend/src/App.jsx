import React, { lazy, Suspense, useEffect, useState } from 'react';
import LegacyApp from './LegacyApp';
import { getCoverage } from './services/api';

const BrowseShell = lazy(() => import('./components/browse/BrowseShell'));
export default function App() {
  const [capability, setCapability] = useState(null);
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
