# Two-minute owner device check: sheet, scrub and swipe (F2 + F4a + F4b)

**Status: owner device check pending.** Engineering can't hold a phone, so this
checks physical feel only. It does not authorize a merge or deploy. The automated
stand-ins are in the slice proofs: Chromium touch emulation, Pixel 7 emulation
with CPU throttling, and axe.

## Setup (once, on the Mac)

Use an iPhone with Safari and an Android phone with Chrome, both on the Mac's
Wi-Fi. The Mac's address was 192.168.4.30. Recheck it with
`ipconfig getifaddr en0` and use the current address in all three places below.

Add this line to `frontend/.env.development.local`, keeping any existing lines:

```dotenv
VITE_API_URL=http://192.168.4.30:5058/api
```

From the repository root, start the read-only local API. It reads the retained
Colorado DB and allow-lists only this origin; it takes about 10 s to start:

```sh
python frontend/e2e/serve_sheet_api.py --host 0.0.0.0 --frontend-origin http://192.168.4.30:3118
```

In a second terminal, from `frontend/`:

```sh
npm run dev -- --host 0.0.0.0 --port 3118
```

Open **http://192.168.4.30:3118/** on each phone. LAN HTTP may turn location
off; the Front Range fallback is expected.

## About 40 seconds per phone for each part

1. **Sheet (F2).**
   - Drag only the green grabber, slowly and then quickly, between peek, half and full. After you pick it up, the sheet should stay with your finger, not fall steadily behind.
   - Scroll the list rows; the sheet must stay at its height.
2. **Scrub (F4a).**
   - Tap a Technical road and wait for it to draw in.
   - Drag your thumb slowly along the coloured ribbon, then quickly. The map must not move. The green chevron should ride the road and turn through the hairpins. The white readout should slide sideways only, never covering the road. The sheet must not resize.
   - Tap "Best 2 mi"; the map should glide in with a green wash. Then tap "Whole road".
   - On Android you should feel a short tick at step changes. iOS has no vibration API.
3. **Swipe (F4b).**
   - Drag the road card (its title area) left, slowly. The next road's real card should slide in under your finger.
   - Let go past about a quarter of the card's width and it should settle on the next road. The counter becomes "2 of n", then the map glides to it and the road draws in.
   - Drag a little and let go: the card should spring back.
   - Flick quickly: it should page even on a short flick.
   - On the first road, a right drag should resist and spring back, never wrapping round.
   - **The key check:** scrub the ribbon again. It must never change the road.
4. **Screen reader (optional, about 30 s).**
   - With VoiceOver or TalkBack on, swipe to the ribbon. It should read "Distance along <road>", then "Mile x.x · <step> along <road>". Swipe up or down to adjust it.
   - "Previous road" and "Next road" are buttons beside the counter.

**Record** the device and browser, plus anything that lags, jumps, covers the
road, pages by accident, or reads badly.

Afterwards, stop both servers and remove only the line you added to the env
file. That file isn't used by production builds and isn't committed.
