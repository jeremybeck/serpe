# Local PostGIS smoke

From the repository root, with backend requirements installed and Docker running:

```sh
docker compose -f frontend/e2e/docker-compose.yml up -d --wait
DATABASE_URL=postgresql://serpe:serpe_dev_password@localhost:55469/serpe python frontend/e2e/serve_api.py
```

In another terminal:

```sh
cd frontend
npm ci
npx playwright install chromium
npm run test:e2e
```

Playwright starts this checkout's Vite on `127.0.0.1:3100` and always disables
server reuse, including locally. A regular dev server can keep running on 3000;
if 3100 is occupied, the smoke command fails instead of testing that listener.
The Flask helper runs on 5050. The tests exercise the current mobile flow at 390×844,
360×740 and 430×932; they assert PostGIS responses, road geometry and the list.
The fixture has three Golden-area OSM geometries from the approved prototype
`72479f3`, with synthetic serving metrics for reproducible toolchain testing.
It is not a score-calibration fixture. Attribution and timestamp are in the
GeoJSON (ODbL 1.0). The helper creates the small Parquet temporarily and loads it
through the unchanged production loader. Geocoding alone is seeded to fixed
Golden bounds, so this suite does not verify ORS/Nominatim availability.

The helper refuses databases outside localhost:55469. The compose file uses its
own container and named volume; it does not change the normal developer database.
After stopping the helper, stop this test database with:

```sh
docker compose -f frontend/e2e/docker-compose.yml down
```

The volume is retained for reuse. Test screenshots and failure traces go to
`frontend/test-results/` (ignored by Git). `npm test` runs Vitest once;
`npm run test:watch` watches unit tests.
