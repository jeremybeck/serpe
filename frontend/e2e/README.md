# Local PostGIS smoke

From the repository root, with backend requirements installed and Docker running:

```sh
bash frontend/e2e/setup_db.sh
DATABASE_URL=postgresql://serpe:serpe_dev_password@localhost:55469/serpe_smoke_p1 python frontend/e2e/serve_api.py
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

The setup script starts the isolated Compose container, creates `serpe_smoke_p1`
if absent, and applies numbered forward migrations to that database on every run.
First-volume initialization also mounts only those forward migrations; the
bulk-load index-removal helper is excluded from both paths.
It works with a retained F0 volume: the old `serpe` database and its three legacy
fixture rows remain untouched. Docker's first-volume initialization alone does
not apply new migrations to retained volumes. Using a separate database also
prevents the old geometry-based fixture IDs from duplicating the new path IDs.
Setup and seeding can be repeated; the loader upserts the same three fixture IDs.
Do not load other datasets into `serpe_smoke_p1`.

The helper accepts only the documented URL (or `127.0.0.1` in place of
`localhost`), with the fixture credentials, no query options or fragments. It
uses a canonical connection URL and removes inherited `PG*` connection settings
inside its own process before starting the loader or API. The compose file uses its
own container and named volume; it does not change the normal developer database.
After stopping the helper, stop this test database with:

```sh
docker compose -f frontend/e2e/docker-compose.yml down
```

The volume is retained for reuse. Test screenshots and failure traces go to
`frontend/test-results/` (ignored by Git). `npm test` runs Vitest once;
`npm run test:watch` watches unit tests.
