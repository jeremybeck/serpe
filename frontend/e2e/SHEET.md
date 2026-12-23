# F2 bottom sheet verification

The browse shell uses Base UI Drawer1.10 with non-modal peek64px plus the bottom
safe-area inset/half45%/full
detents. Only the grabber resizes it; its button and arrow keys are alternatives.
Content scrolls independently. Peek/half fetch the current viewport, full pauses
requests and results, and collapsing fetches the latest bounds. Explicit sorting
at full fetches the frozen viewport rather than a background pan. Desktop uses the
same list in a400px rail that always follows the map.

Rows show the API's numbered step/colour, title, ref, length, estimated drive
time, peak-density score and label. Sort is requested from the API, so Longest
covers the full viewport even when only the top150roads are returned. API order
is preserved, the header shows the total count, and partial results are labeled
"Showing150of158roads".
At z≤7 (A2, Designer ruling 2026-12-22) the API returns only the top-ranked
roads with `count_exact:false`; the header then reads "Twistiest {n} in view"
(n = roads shown), the last list row is a muted, non-interactive "Zoom in to see
every road", and sort re-orders those same roads. An uncapped low-zoom result
keeps "{n} roads in view" ("1 road in view"). The browse map's minimum zoom is 4.
The `A2` tests save 390×844 screenshots of each state.
No fake road detail or selection state is added before F3. Missing score/time
is not fabricated. A long ref can ellipsize while length/time remain visible.

```sh
npm test
npm run build
npm run test:e2e -- --config playwright.sheet.config.mjs
npm run test:e2e -- --config playwright.browse.config.mjs
```

Sheet projects:390×844,360×740,430×932,desktop1280×900,iPhone13 andPixel7.
The phone projects use Chromium's trusted CDP touch input with device metrics
and user agents; they do not prove physical Safari/Chrome feel. Tests measure
finger-to-popup displacement at each delivered animation frame, comparing with
the approved72479f3 prototype's fixed pickup offset. A fixed pickup dead zone
is reported separately from growing trailing error. Touching list content must
scroll it without resizing. Pixel/iPhone traces are in `touch-drag.json` outputs.

Peek regressions use real clicks and hit testing at0/34px bottom insets, including
trusted touch drags from the grabber. Attribution sits above the sheet at peek/
half and in a reserved footer at full/desktop, never over interactive rows.

The landscape test uses844×390 and emulated safe insets47px left/right,21px
bottom. Cover mode is enabled only after the new API capability succeeds;
the legacy fallback retains its original viewport mode. `LegacyApp.jsx` remains
byte-identical. Native Safari letterboxing/physical notch behavior is still part
of the owner check below.

## Two-minute owner check — owner device check pending

> **One combined check now covers this slice, F2's sheet, F4a's scrub and F4b's swipe: see [OWNER-CHECK.md](OWNER-CHECK.md).** The steps below still apply.

Use an iPhone with Safari and an Android phone with Chrome on the Mac's Wi-Fi.
This checks physical feel only; it does not authorize a merge or deployment.
Use this feature checkout and the retained local PostGIS container
`serpe-postgis-p4-int74:55476/serpe_p4`. The helper only reads it.

The Mac's observed Wi-Fi address was192.168.4.30. Recheck with
`ipconfig getifaddr en0` if it changes. Use the current address in all three places.
In `frontend/.env.development.local`, add the following line (keep this local;
preserve any existing file rather than overwriting it):

```dotenv
VITE_API_URL=http://192.168.4.30:5058/api
```

Start the API from the repository root, then the frontend in a second terminal:

```sh
python frontend/e2e/serve_sheet_api.py --host 0.0.0.0 --frontend-origin http://192.168.4.30:3118
```

```sh
npm run dev -- --host 0.0.0.0 --port 3118
```

Open **http://192.168.4.30:3118/** on each phone. LAN HTTP may disable location;
the Front Range fallback is expected. Spend about30seconds per phone dragging
only the green grabber slowly and quickly between peek/half/full. After pickup,
the sheet should stay with the finger rather than steadily falling behind.
Scroll the rows: the sheet must stay at its detent. Pan at half and confirm the
list changes; at full it stays fixed, then refreshes when collapsed. Rotate once:
the count/sort, map controls and attribution should clear the notch/home bar.
Try Longest and return to Twistiest. Record device/browser and whether pickup,
tracking, content scroll or rotation feels wrong. Physical result remains
pending until the owner performs this check; engineering does not claim it.

Stop the two local servers afterward. Remove only the development env line
added for this check; the file is not used by production builds or committed.
Raw screenshot comparisons and local API provenance live in the slice proof,
including `compare.html`; content differs from the prototype's fixture snapshot.
