# Owner device check: sheet, scrub, swipe and install (F2 + F4a + F4b + F6 + S18)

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
   - Tap a Technical road and wait for it to draw in. **S18:** it opens at the compact Scrub sheet. The search bar gives way to one top row (⌄ Back, the readout, and ⤢ Whole road when you're zoomed in). The road should fill most of the screen.
   - Drag your thumb slowly along the coloured ribbon, then quickly. The map must not move. The green chevron should ride the road and turn through the hairpins. The readout in the top row updates in place and never covers the road. The sheet must not resize.
   - **S18, the two things only a phone can tell:** (a) does the thin grabber, with its touch area reaching a little above the sheet, feel easy to grab and drag up to Detail and Full? (b) is the one-line title, with its step tile and score, enough at a glance?
   - Tap "Best 2 mi"; the map should glide in with a green wash. Then tap ⤢ Whole road at the top right.
   - On Android you should feel a short tick at step changes. iOS has no vibration API.
3. **Swipe (F4b).**
   - Drag the road card (its title area) left, slowly. The next road's real card should slide in under your finger.
   - Let go past about a quarter of the card's width and it should settle on the next road. The header shows the next road (the "2 of n" counter is at Detail), then the map glides to it and the road draws in.
   - Drag a little and let go: the card should spring back.
   - Flick quickly: it should page even on a short flick.
   - On the first road, a right drag should resist and spring back, never wrapping round.
   - **The key check:** scrub the ribbon again. It must never change the road.
4. **Screen reader (optional, about 30 s).**
   - With VoiceOver or TalkBack on, swipe to the ribbon. It should read "Distance along <road>", then "Mile x.x · <step> along <road>". Swipe up or down to adjust it.
   - "Previous road" and "Next road" are the ‹ › buttons in the card's header row (beside the counter at Detail).

5. **Install (F6), about 1 minute per phone.** This needs the **production build**; the
   dev server has the service worker switched off. Stop `npm run dev` and, from `frontend/`, run:

   ```sh
   VITE_API_URL=http://192.168.4.30:5058/api npm run build
   npm run preview -- --host 0.0.0.0 --port 3118 --strictPort
   ```

   - **Android Chrome.** A service worker needs HTTPS or localhost. For this LAN check,
     open `chrome://flags/#unsafely-treat-insecure-origin-as-secure`, add
     `http://192.168.4.30:3118`, enable it, then relaunch Chrome.
     - Then: open the app, then ⋮ → **Install app** (or "Add to Home screen").
     - Launch it from the home-screen icon. Check: no browser bar, the Racing green S
       icon and splash, and the search capsule and sheet clear of the status bar and
       gesture bar.
   - **iPhone Safari.** Share → **Add to Home Screen**, then launch it from the icon.
     Check: no Safari bars, the green S icon, and nothing under the notch or home
     indicator. Over plain HTTP iOS registers no service worker, so the update prompt
     can't be checked here (see the next point).
   - **Update prompt (Android here; iPhone at release prep over HTTPS).** With the app
     installed and open, run `npm run build` again with the same `VITE_API_URL` (a new
     deploy), then bring the app back to the foreground. A dark "New version · Reload"
     pill should appear, and tapping Reload loads the new build. It should never reload
     on its own while you're using it.

**Record** the device and browser, plus anything that lags, jumps, covers the
road, pages by accident, or reads badly.

Afterwards, stop both servers and remove only the line you added to the env
file. That file isn't used by production builds and isn't committed.
