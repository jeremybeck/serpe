# F6 installable PWA verification

**Manifest** (`vite-plugin-pwa`, written to `manifest.webmanifest`):
- `name` and `short_name` "Serpe", `display: standalone`, `start_url`/`scope` `/`;
- `theme_color` `#14532D`, `background_color` `#FAF9F6`;
- Design's icons (design 4677c57: `design/road-browse/icons/`): 192, 512, maskable 512, an opaque 180 apple-touch icon, and an SVG plus 32 px favicon;
- iOS meta: `apple-mobile-web-app-capable`, status bar `default` (opaque, so nothing sits under it), and title.

**Service worker** (Workbox, `registerType: 'prompt'`):
- It precaches the app shell only: the built JS, CSS, HTML, icons and fonts.
- It has no runtime caching, so `/api` and the basemap tiles always go to the network and keep their own HTTP caching.
- Navigations fall back to `index.html`, except `/api/…`.
- A new deploy installs in the background and waits. The page shows "New version · Reload", and the new build also takes over on the next launch.
- It registers in production builds only, never in `npm run dev`.

The legacy app is served by the same shell. `LegacyApp.jsx` is byte-identical, and its API calls aren't intercepted.

```sh
npm run test:e2e -- --config playwright.pwa.config.mjs
```

`pwa.spec.js` builds the app twice (build ids A and B), serves each build with a small static server whose root the test switches, and checks:
- **Manifest, icons and meta:** the manifest fields, the icon pixel sizes and the iOS meta tags. Chrome's own installability check (`Page.getInstallabilityErrors`, the check Lighthouse used before v12 dropped its PWA category) returns no errors.
- **What gets cached:** an active service worker with scope `/`. Cache Storage holds only same-origin shell files, with no `/api` and no tiles.
- **Fresh API data:** `/api/roads` is never served from the worker. A backend change shows on the next request, and every `/api` response has `fromServiceWorker() === false`.
- **Legacy fallback:** with the worker controlling the page, a 503 from `/api/coverage` still opens the legacy app, with the legacy viewport.
- **Updates:** a deploy (root A → B) leaves the page on A until "Reload" is tapped, then serves B.
- **Safe areas:** notch and home-bar insets (47/34 px, as on an iPhone in standalone) clear the capsule and the sheet header. Chromium can't emulate `display-mode`; the layout depends only on the insets.

Physical installs on iOS Safari and Android Chrome are part of the combined owner check: [OWNER-CHECK.md](OWNER-CHECK.md), step 5. A service worker needs HTTPS, so the iOS update prompt waits for the release-prep deploy.
