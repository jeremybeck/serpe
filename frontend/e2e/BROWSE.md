# F1 viewport browse checks

Run from `frontend/`:

```sh
npm run test:e2e -- --config playwright.browse.config.mjs
```

This starts **this checkout** on 3116 with reuse disabled. Five browser scenarios
run at 390×844, 360×740 and 430×932: the available API shell, actual canvas paint
colours/surface encodings, retained roads during refresh and Retry, multi-state
zoom/empty states, outside coverage and return, and the 503 Load Roads fallback.
API responses are deterministic fixtures; the vector basemap is OpenFreeMap.
The normal `npm run test:e2e` also runs these checks alongside the existing real
PostGIS discovery smoke. Its database setup remains in [README.md](README.md).

## Real Colorado comparison and performance

The implementer owns a retained full Colorado database on port **55475**, named
`serpe_a1_colorado`, in `serpe-postgis-a1-int74`. `serve_browse_api.py` reads that
fixed local target, never loads/migrates it, removes inherited PG connection
overrides, and serves this checkout's Flask code on **5056**. Do not substitute
an owner or production database. With that fixture available, use separate terminals:

```sh
python frontend/e2e/serve_browse_api.py
```

```sh
cd frontend
npm run build
npm run preview -- --host 127.0.0.1 --port 3117 --strictPort
```

Run the **exact approved prototype 72479f3** in a separate detached checkout,
from its `prototypes/road-browse/` directory, using `npm ci` and
`npm run storybook -- --port 6016`. Then, in the delivery frontend:

```sh
node scripts/browse-proof.mjs
```

The optional sole argument changes the output directory. The script captures
both screens at all three sizes, creates a side-by-side `comparison.html`, and
writes `metrics.json`. Browser API requests are forwarded to the local Flask
server; road data comes from PostGIS, not a browser mock. OpenFreeMap remains live.
At z9, Chromium CDP applies **4× CPU throttling** during a pan and subsequent
viewport refresh. rAF intervals, API refresh count, roads, polyline layers and
vertices are recorded. A frame over 200 ms, a page exception, or a basemap error
fails the capture. This is a bounded desktop emulation sample, not a physical
device latency claim. Cold startup and network throughput are not that measurement.

The prototype also includes the later F2 sheet and F5 search/filter controls;
compare the F1 brand, type, glass controls, basemap and palette. Device status
chrome is only in the reference. The F1 capsule labels the working viewport
browse; search is implemented in F5. Its summary will be replaced by the F2 sheet.

## Assets and configuration

- `VITE_BASEMAP_STYLE`: absolute MapLibre style URL; defaults to OpenFreeMap
  Positron. Keep the required attribution when changing providers.
- Barlow Semi Condensed 600/700 is self-hosted in the Vite output through
  `@fontsource/barlow-semi-condensed` (SIL Open Font License, package LICENSE).
- S-road mark and switchback SVG paths are copied exactly from approved
  `72479f3:prototypes/road-browse/src/SerpeRestyle.jsx`.
- Palette/weights are from that revision's `src/model.js`.
- `READOUT_BAND_HEIGHT` is 44 px and exported for F3/F4 fits. Browse chips occupy
  that space only in browse mode; the later detail mode replaces them with readout.
- `/api/coverage` validates section/data readiness before enabling browse.
  An unavailable, old, failed or timed-out capability probe opens the unchanged
  legacy app. It does not load the MapLibre chunk on that path.
