# F3 road detail verification

Tapping a list row or a road line opens the road in the same sheet at the
**Detail** detent. The Detail detent is 44.5% of the screen height: 376 px at 844, never less than 376 px (the prototype's fixed height).
The whole road is fitted above the sheet. The top padding covers the search
capsule plus the reserved 44 px readout band; the bottom padding clears the map
controls and the Start/End pills. A 700 ms draw-in follows, with the ribbon filling
in sync. Other roads drop to 20%, and the basemap is desaturated. Reduced motion
shows the end state at once. When more than one line is within 16 px of a tap,
a "Which road?" chooser appears.

Above the fold: title, "ref · County Co., ST", step tile, label and score. Below
those, the static ribbon with the best-stretch bracket and its "Best 2 mi" label.
The bracket stays visible without dragging at all three phone sizes (VISUAL.md §7
follow-up). Below the fold: length, est. time and twisty+ tiles; hairpins appear
only when the API sends them (`SHOW_HAIRPINS`). Then the lanes · surface · limit
line, seasonal notes, Continues links and "Why this score?".

The sticky footer has three controls:
- **Open in Maps** (52 px accent pill): a chooser with Google Maps, Apple Maps and Waze
  directions to the road's first vertex.
- **♡ Save:** stores the road on this device, in `localStorage`, with its name and center.
- **Share:** uses the system share sheet when there is one, and otherwise copies the link.

Every link is `/road/<id>?name=…&center=lon,lat`. Selecting a road pushes that
URL and "⌄ List" pushes `/`, so Back and Forward work. A deep link opens the road
directly and skips geolocation. A stale id shows the API's nearest same-name hint
(the A1 ruling), or "This road isn't in Serpe's current road data". Render serves
`/road/*` through the SPA rewrite in `render.yaml`.

Scrubbing, the heading chevron and the readout (F4a) are out of F3, and so are the
card carousel and pager (F4b).

```sh
npm test
npm run test:e2e -- --config playwright.detail.config.mjs
```

The 13 scenarios run at 390×844, 360×740, 430×932 and a 1280×900 desktop rail.
They use real `/api/roads` payloads captured from the capped full-US practice DB
and stored in `fixtures/f3/`:
- Lookout Mountain Road;
- Trail Ridge Road, split Larimer ↔ Grand;
- Million Dollar Highway;
- a Golden z10 list;
- a stale-id 404 hint.

The whole-road check ports the prototype's own: every vertex of each fixture road
must fall inside the visible map rectangle, between the bottom of the readout band
and the top of the sheet, at every size.

`scripts/detail-proof.mjs` captures the approved 72479f3 "Road detail" story next
to the delivered sheet on a live local API. Run the dev server on 3118, with
`VITE_API_URL` pointing at a local API, and the exact 72479f3 Storybook on 6016.
