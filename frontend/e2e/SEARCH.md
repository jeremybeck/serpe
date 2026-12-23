# F5 search and filters verification

**Search.** One field, "Search places or roads". Typing at least 2 characters calls
`/api/search` after a 250 ms debounce.

- **Roads** come grouped by stretch. A split road is one result with its sections in
  road order ("US-34 · Larimer Co., CO", "· Grand Co., CO"). Tapping a section opens
  that section's detail. An unsplit road opens directly.
- **Places** come from the ORS geocoder. Picking one fits its bbox, or centres at z11,
  and the list follows the new view.
- **Order:** places lead unless a road name or route ref matches the query exactly
  ("Million Dollar Highway", "CO-72").

**Chips:**
- **Paved:** on by default.
- **Twistiness:** Any, Flowing+ (the default), Twisty+, Very twisty+ or Technical.
- **Length:** 2, 5 (the default), 10 or 20 mi.
- **Drive time:** 30 min, 1 h or 2 h. It's a straight-line estimate at 45 mph from
  your location. With location denied, the chip shows a lock and explains how to
  enable it.

**More sheet** (the filter button in the capsule): road type (Any, State highways
or County roads), Two lanes or more, and Hide urban roads (drops `residential`).
Each picker's apply button shows a live count from `count_only`. The badge counts the
active filters; it shows 2 at the defaults, as in the prototype.

**No roads match:** the API's single loosest-chip suggestion, offered as a one-tap fix.

**No "Any length".** Under the P4b cap, a z5–7 view with no length floor walks all
1.7M roads, at 1–2.6 s p95. So Length starts at 2 mi, as README specifies, and the
zero-result suggestion relaxes to 2 mi.

```sh
npm test
npm run test:e2e -- --config playwright.detail.config.mjs   # includes search.spec.js
```

`search.spec.js` covers S1–S5, S7, drive time, the More sheet and the split-road
group. It uses real `/api/search` payloads from the capped full-US DB in
`fixtures/f5/`, and a stubbed geocoder. The list mock applies step, length and
surface to the real Golden list, so drawn and listed roads reflect the request.
`scripts/search-proof.mjs` captures the screens next to the 72479f3 prototype.
