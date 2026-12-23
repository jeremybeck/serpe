# F4a hero scrub verification

At the Detail detent, the ribbon is a 48 px slider zone isolated from sheet
gestures (`data-base-ui-swipe-ignore` plus `stopPropagation`). It has a 16 px
paint band built from the API's display runs, the best-stretch bracket, a 2 px
accent thumb line with a 20 px knob, and a "x.x mi" thumb label. You can drag
it, tap to jump, step 100 m with the arrow keys, or press Home and End.

**While you scrub, the camera stays still.** The scrubbed point glides over
160 ms, and these follow it:
- **Heading chevron:** an accent arrow that turns with the road's bearing. The
  stretch under it (the current display run) is brightened, with a white casing.
- **Readout:** "Mile 4.2 · [4] Very twisty", inside the reserved 44 px band under
  the search capsule. It follows the chevron's x through a critically damped
  spring (at most 24 px per frame) and never moves vertically.
- **Step tick:** at each step change the tile ticks 1 → 1.15 → 1 and calls
  `navigator.vibrate(10)`.

Reduced motion jumps straight to the end state, with no tick and no vibration.

**Best stretch.** "⌜ Best 2 mi · a–b mi ↗" glides the camera to the best window
and lays an accent wash under the road colours. A "Whole road" pill brings back
the whole-road fit.

The selected road's SVG is clipped to the visible map: from the bottom of the
band to the top of the sheet. Off-window parts never pass under the readout.

**Start and End pills.** The 72479f3 placement is perpendicular to the road
ends with 26 px of road clearance. If no such spot fits (F3 QA N2: 2 of 96
roads), a last resort tries rings around the end in 16 directions, from 48 px
out, with 21 px of road clearance. 21 px is above the 12 px occlusion buffer and
the rotated chevron's ~20 px half-extent. Pills placed this way carry
`data-fallback`.

```sh
npm test
npm run test:e2e -- --config playwright.detail.config.mjs   # detail.spec.js + hero.spec.js
```

`hero.spec.js` runs at 390×844, 360×740, 430×932 and desktop. It uses the
real full-US fixtures in `fixtures/f3/`.
- **B7:** at six distances, the chevron sits within 2 px of the road segment
  that contains that distance. The test measures this with its own haversine
  model. The readout text and the slider's `aria-valuetext` match the display run,
  and the camera doesn't move.
- **Occlusion:** a port of the prototype's 1.4 check (`heroChecks.mjs`). For each
  of the 4 fixture roads it sweeps 122 positions in the whole-road view and 122
  in the best-stretch view. The readout and the Start/End pills never touch the
  painted road (12 px buffer, the road clipped to the real SVG viewport) or the
  chevron. In the whole-road view there are always 2 pills and a visible chevron.
  The readout's top never changes, and it moves at most 24 px per frame.
- **Negative control:** the same check flags a readout moved onto the road.
- **Best stretch:** the accent wash is drawn, the best window is fully on screen,
  and "Whole road" returns.
- **Step tick and vibration;** reduced motion; rapid key presses add up;
  ribbon isolation (a diagonal drag on the ribbon scrubs and never resizes the
  sheet; Full hides the band and chevron).
- **Accessibility:** axe (WCAG 2.0/2.1 A and AA) on the detail sheet and the
  readout band. The test also asserts the slider's name, range and value text.

Evidence scripts (local only; dev server on 3121 → API on 5081, both reading the
capped full-US DB):
- `scripts/hero-occlusion-real.mjs`: the same occlusion check on the top roads
  of ten US regions.
- `scripts/hero-frames.mjs`: frame timing while scrubbing.
  - Runs on a production `vite preview` (3122), in Pixel 7 emulation, with
    Chromium CPU throttling at 4× and 6× and trusted touch input.
  - Frames over 50 ms are counted. This stands in for a mid-range Android; it is
    not a physical device.
- `scripts/hero-proof.mjs`: the approved 72479f3 scrubbing and best-stretch
  stories next to the delivered screens.

## Two-minute owner device check — owner device check pending

> **One combined check now covers this slice, F2's sheet, F4a's scrub and F4b's swipe: see [OWNER-CHECK.md](OWNER-CHECK.md).** The steps below still apply.

**Setup.** Use an iPhone with Safari and an Android phone with Chrome, on the
Mac's Wi-Fi. This checks feel, the haptic tick and the screen reader only; it
doesn't authorize a merge or deploy.

The Mac's address was 192.168.4.30. Recheck it with `ipconfig getifaddr en0`
and use the current address below. Add this line to
`frontend/.env.development.local`, keeping any existing lines:

```dotenv
VITE_API_URL=http://192.168.4.30:5058/api
```

From the repository root, start the read-only API (`serve_sheet_api.py`, as F2),
then start the frontend in a second terminal:

```sh
python frontend/e2e/serve_sheet_api.py --host 0.0.0.0 --frontend-origin http://192.168.4.30:3118
npm run dev -- --host 0.0.0.0 --port 3118
```

**What to do (about one minute per phone).** Open
http://192.168.4.30:3118/, tap a Technical road, then:
1. Wait for it to draw in.
2. Drag your thumb slowly along the coloured ribbon, then quickly.

**Look for:**
- The map doesn't move.
- The chevron rides the road and turns through the hairpins.
- The white readout pill slides sideways only, and never covers the road or
  the chevron.
- The ribbon's thumb stays under your finger.
- The sheet never resizes while you scrub.

**Then:**
1. Tap "Best 2 mi". The map should glide in, with a green wash under the road.
2. Tap "Whole road" to return.

**Listen and feel.** On Android you should feel a short tick as the step
changes. iOS Safari has no vibration API, so there's only the visual tick. With
VoiceOver or TalkBack on, swipe to the ribbon: it should read "Distance along
<road>" and then "Mile x.x · <step name> along <road>". Swipe up or down to
adjust it.

**Record** the device and browser, and anything that lags, jumps, covers the
road, or reads badly. The result stays "owner device check pending" until the
owner does this. Engineering doesn't claim it.

Afterwards, stop both servers and remove only the line you added to the env
file.
