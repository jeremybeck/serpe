# Render Deployment Runbook

This runbook deploys Serpe on Render as a PostGIS-backed Flask API, React static site, and managed Postgres database. Do not commit Render credentials or database URLs.

For the P1–P3 scored section dataset and Road Browse switch-on, use
[the production data-load runbook](road-browse-production-load.md). It supersedes
the incremental upsert/failed-load guidance below for that rollout and requires
backup, durable staging, atomic replacement and tested recovery. Production
loads, merges and deployments are owner-operated.

## Topology

`render.yaml` defines:

- `serpe-api`: Python web service.
- `serpe`: React static site.
- `serpe-postgis`: Render Postgres with PostGIS enabled by migration.

The API uses Render's internal Postgres connection string through `DATABASE_URL`. For local migration and data-load commands, set `DATABASE_URL` to the Render external database URL in your shell.

## Create Or Sync The Blueprint

1. In Render, create or sync a Blueprint from this repository.
2. Confirm the generated services are named `serpe-api`, `serpe`, and `serpe-postgis`.
3. Confirm the API environment contains:

```text
DATABASE_URL=<managed by Render from serpe-postgis>
SERPE_DATA_SOURCE=postgis
SERPE_ENABLE_PARQUET_FALLBACK=false
SERPE_CORS_ORIGINS=https://serpe.onrender.com
SERPE_GEOCODER_PROVIDER=openrouteservice
SERPE_GEOCODE_FALLBACK_RADIUS_KM=50
SERPE_GEOCODE_MIN_BOUNDS_RADIUS_KM=50
OPENROUTESERVICE_API_KEY=<set in Render, do not commit>
FLASK_ENV=production
PYTHON_VERSION=3.11.9
```

4. Confirm the frontend environment contains:

```text
VITE_API_URL=https://serpe-api.onrender.com/api
NODE_VERSION=24.3.0
```

If Render assigns different public hostnames, update `SERPE_CORS_ORIGINS` and `VITE_API_URL` before the final deploy.

Create a free OpenRouteService API key from the ORS dashboard and set it on the `serpe-api` service as `OPENROUTESERVICE_API_KEY`. The backend uses ORS geocoding for `POST /api/load-roads`; this avoids relying on public Nominatim, whose 429 responses indicate upstream geocoder throttling rather than PostGIS migration or database throttling.

## Migrate Render Postgres

Migrations run automatically. `serpe-api`'s `preDeployCommand` runs `cd backend && python migrate.py` before each deploy. It applies any numbered `backend/migrations/NNN_*.sql` not yet recorded in `schema_migrations`, and a failed migration stops the deploy. On the first run against a database migrated by hand (001–011, no tracking table), the runner adopts those files without re-running them. See [backend/migrations/README.md](../backend/migrations/README.md) for how to add a migration and how to check what ran:

```bash
export DATABASE_URL="<render-external-postgres-url>"
python backend/migrate.py --status
```

A database the runner migrated already has the current (post-011) schema and indexes. Load into it as it is. Don't run `drop_road_indexes_for_bulk_load.sql` or the hand `003`/`004` steps below: they predate 010, and on the current schema 003 fails (`bbox` is now `box2d`) and 004 fails (`road_search` is now a view), leaving indexes half-dropped. Full-dataset loads follow [the production data-load runbook](road-browse-production-load.md).

Verify the core extensions and tables:

```bash
psql "$DATABASE_URL" -c "select extname from pg_extension where extname in ('postgis', 'pgcrypto');"
psql "$DATABASE_URL" -c "select table_name from information_schema.tables where table_schema = 'public' and table_name in ('pipeline_runs', 'roads', 'road_details', 'road_search', 'road_segments') order by table_name;"
```

**Pre-010 databases only** (migrated by hand before 010; not a database the runner migrated): if `003_create_road_indexes.sql` was already run before the initial load, drop only those secondary indexes before retrying. Keep primary keys and the `roads.stable_id` unique constraint in place because the loader depends on them for idempotent upserts.

```bash
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/drop_road_indexes_for_bulk_load.sql
```

### Migration 013: states in road_browse (state filter)

013 rebuilds `road_browse` with each road's states (`state_mask`), so the state filter stays index-only. It's the slowest migration the runner has applied on a populated database, so know these numbers before deploying it.

**Measured** on a copy of the full-US practice load (1,700,872 roads), capped like Render at 1 GiB and 0.5 CPU, through `python backend/migrate.py` (it adopted 001–011 and applied 012 and 013):
- 013 took 8 min 49 s. Render allows a pre-deploy command 30 minutes.
- `road_browse` grows by 41 MB, from 1,421 to 1,462 MB.
- Readers keep the old table until 013 commits. The final swap waits at most 10 s for a lock (`lock_timeout`). If it can't get one, 013 fails and nothing changes; deploy again.
- About 2 minutes after the commit, autovacuum marks the table all-visible, which keeps low-zoom browse index-only. You don't need to run anything.

**Recommended: let the deploy run it.** Deploy `serpe-api` as usual. The deploy log shows `applying 013_browse_states.sql` and, about 9 minutes later, `applied 013_browse_states.sql`. If the pre-deploy step fails or times out, Render keeps serving the previous version. 013 runs in one transaction, so a failure changes nothing.

**Fallback, if the deploy times out:** run the same runner from a trusted machine, where it has no time limit, and then redeploy. Expect it to take about the same time as above, plus network latency.

```bash
export DATABASE_URL="<render-external-postgres-url>"
python backend/migrate.py           # applies 013 (and anything else pending)
python backend/migrate.py --status  # 013_browse_states.sql: applied
```

**Until 013 is applied**, the app shows no state filter anywhere: `/api/coverage` reports `states_available: false`, or older APIs omit the field. Everything else works as before.

After 013, each publication (`pipeline/dataset_census.py`) fills `state_mask` and records serving version 13. A publication run by pre-013 code would leave it empty. The census then says version 11, and the filter hides itself until the next 013-aware publication.

Check the result:

```bash
psql "$DATABASE_URL" -c "select payload->'browse_serving' from road_dataset_census;"   # {"rows": …, "version": 13}
curl -s https://serpe-api.onrender.com/api/coverage | python3 -c "import json,sys; print(json.load(sys.stdin)['states_available'])"  # True
```

## Load Road Data

Load the existing processed Parquet artifact from a trusted local/dev machine. Do not run raw PBF or GeoJSONSeq processing inside the API service; those steps are CPU, memory, disk, and time intensive.

```bash
export DATABASE_URL="<render-external-postgres-url>"

cd backend
python pipeline/load_roads_to_postgis.py \
  --database-url "$DATABASE_URL" \
  --input data/precomputed_roads.parquet \
  --region CO \
  --batch-size 1000 \
  --progress-interval 5000
```

P1 identity artifacts require migration `005_road_identity_attributes.sql` and rebuilt way/node-aware input; see [the pipeline guide](../backend/pipeline/README.md). Old geometry-hash and new path IDs must not be mixed in a live upsert: the run-scoped dataset replacement belongs to P4.

The loader is idempotent by `stable_id`, commits each batch, logs progress, and writes a `pipeline_runs` row for each attempt. During a running load, `select count(*) from roads;` should increase as batches commit.

After loading, on a **pre-010 database only**, create serving indexes. On a runner-migrated database the indexes already exist; skip this step:

```bash
cd ..
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/003_create_road_indexes.sql
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/004_create_road_search.sql
```

The loader refreshes the narrow `road_search` serving table by default after loading and analyzing `roads`/`road_details`. If roads are already loaded and you are applying this optimization to an existing database, refresh the serving table without reloading Parquet:

```bash
cd backend
python pipeline/load_roads_to_postgis.py \
  --database-url "$DATABASE_URL" \
  --refresh-road-search-only
```

If you intentionally skip that refresh during a load with `--skip-road-search-refresh`, run the same command before deploying the API.

Run a final maintenance pass after full-US loads:

```bash
psql "$DATABASE_URL" -c "vacuum (analyze) roads;"
psql "$DATABASE_URL" -c "vacuum (analyze) road_details;"
psql "$DATABASE_URL" -c "vacuum (analyze) road_search;"
```

Profile the serving query path without exposing credentials:

```bash
cd backend
python pipeline/profile_postgis_discovery.py \
  --database-url "$DATABASE_URL" \
  --max-roads 1000
```

The profiler reports table/index sizes, stats freshness, and bounded `EXPLAIN ANALYZE` timings for Golden and Los Angeles city-sized bboxes. Use it before and after query/index changes so improvements are measured, not wished into existence.

## Validate The Database

Run the validation command after loading:

```bash
cd backend
python pipeline/validate_postgis_roads.py \
  --database-url "$DATABASE_URL" \
  --known-road "CO 92"
```

The validation checks road count, invalid geometries, SRID distribution, missing names, missing scores, a known Colorado bbox, the known road, top-ranked roads, and the latest pipeline run.

Useful manual SQL spot checks:

```bash
psql "$DATABASE_URL" -c "select count(*) from roads;"
psql "$DATABASE_URL" -c "select count(*) from road_search;"
psql "$DATABASE_URL" -c "select ST_SRID(geom) as srid, count(*) from roads group by ST_SRID(geom) order by srid;"
psql "$DATABASE_URL" -c "select count(*) from roads where geom is not null and not ST_IsValid(geom);"
psql "$DATABASE_URL" -c "select road_name, highway, length_mi, score from roads where road_name ilike '%CO 92%' order by score desc nulls last limit 5;"
psql "$DATABASE_URL" -c "select id, status, road_count, started_at, finished_at from pipeline_runs order by started_at desc limit 5;"
```

## Deploy And Smoke Test

Deploy or restart `serpe-api` and `serpe` after migrations and data load.

Check API status:

```bash
curl -fsS https://serpe-api.onrender.com/api/status
```

Expected fields include:

```json
{
  "data_source": "postgis",
  "postgis": {
    "enabled": true,
    "configured": true,
    "available": true
  }
}
```

Check discovery with a known Colorado bbox:

```bash
curl -fsS https://serpe-api.onrender.com/api/discover-roads \
  -H "Content-Type: application/json" \
  -d '{"bbox":[-109.1,36.9,-102.0,41.1],"min_len":0,"min_speed":0,"max_roads":10}'
```

The response should include non-empty `roads` and `source: "postgis"`.

Check road details using a returned road:

```bash
curl -fsS https://serpe-api.onrender.com/api/road-details \
  -H "Content-Type: application/json" \
  -d '{"road_name":"CO 92"}'
```

The response should include `geometry`, `metrics`, and `source: "postgis"`.

Finally, open `https://serpe.onrender.com` and verify the map can load and display roads through `VITE_API_URL`.

## Rollback And Failed Loads

- If migrations fail, stop and fix the migration error before loading data. The commands use `ON_ERROR_STOP=1` so later migrations should not continue after a failure.
- If a load is canceled, mark the abandoned run failed:
  ```bash
  psql "$DATABASE_URL" -c "update pipeline_runs set status = 'failed', finished_at = now(), notes = 'Canceled load retry' where status = 'running';"
  ```
- If a load fails, inspect the latest `pipeline_runs` rows and keep the failed run as diagnostic history. Failed batch loads record the committed row count where possible.
- Pre-010 databases only: before retrying a first load, confirm the secondary indexes from `003_create_road_indexes.sql` are absent or drop them using the command above. A runner-migrated database keeps its indexes.
- If the input and schema are correct, rerun the loader; existing roads are upserted by stable ID.
- If bad production data was loaded, prefer restoring from a Render backup. For small, well-understood corrections, use manual SQL cleanup against affected `stable_id`, `pipeline_run_id`, or region values.
- Re-run `pipeline/validate_postgis_roads.py` and the API/frontend smoke tests after any rollback or reload.
