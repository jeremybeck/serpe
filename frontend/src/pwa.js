// F6: register the service worker in production builds and surface "New version, reload".
// The worker precaches the app shell only (vite.config.mjs); it never caches /api or tiles.
// Build identity, so a test (or a support question) can tell which deploy a page runs.
export const BUILD_ID = import.meta.env.VITE_BUILD_ID || '';
if (typeof document !== 'undefined' && BUILD_ID) document.documentElement.dataset.build = BUILD_ID;

export function registerServiceWorker(onNeedRefresh) {
  if (!import.meta.env.PROD || typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return () => {};
  let update = () => {};
  import('virtual:pwa-register').then(({ registerSW }) => {
    update = registerSW({
      immediate: true,
      onNeedRefresh() { onNeedRefresh(() => update(true)); },
      onRegisteredSW(url, registration) {
        // Look for a new deploy when the app comes back to the foreground, and hourly.
        if (!registration) return;
        const check = () => { if (document.visibilityState === 'visible') registration.update().catch(() => {}); };
        document.addEventListener('visibilitychange', check);
        setInterval(check, 60 * 60 * 1000);
      },
    });
  }).catch(() => {});
  return () => update(true);
}
