# Render Deployment Runbook

This runbook deploys Serpe on Render as a PostGIS-backed Flask API, React static site, and managed Postgres database. Do not commit Render credentials or database URLs.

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
FLASK_ENV=production
PYTHON_VERSION=3.11.9
```

4. Confirm the frontend environment contains:

```text
REACT_APP_API_URL=https://serpe-api.onrender.com/api
```

If Render assigns different public hostnames, update `SERPE_CORS_ORIGINS` and `REACT_APP_API_URL` before the final deploy.

## Migrate Render Postgres

Run migrations explicitly from a trusted machine with `psql` installed. Use the Render external database URL for this step:

```bash
export DATABASE_URL="<render-external-postgres-url>"

psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/001_enable_postgis.sql
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/002_create_road_tables.sql
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/003_create_road_indexes.sql
```

Verify the core extensions and tables:

```bash
psql "$DATABASE_URL" -c "select extname from pg_extension where extname in ('postgis', 'pgcrypto');"
psql "$DATABASE_URL" -c "select table_name from information_schema.tables where table_schema = 'public' and table_name in ('pipeline_runs', 'roads', 'road_details', 'road_segments') order by table_name;"
```

## Load Road Data

Load the existing processed Parquet artifact from a trusted local/dev machine. Do not run raw PBF or GeoJSONSeq processing inside the API service; those steps are CPU, memory, disk, and time intensive.

```bash
export DATABASE_URL="<render-external-postgres-url>"

cd backend
python pipeline/load_roads_to_postgis.py \
  --database-url "$DATABASE_URL" \
  --input data/precomputed_roads.parquet \
  --region CO
```

The loader is idempotent by `stable_id` and writes a `pipeline_runs` row for each attempt.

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

Finally, open `https://serpe.onrender.com` and verify the map can load and display roads through `REACT_APP_API_URL`.

## Rollback And Failed Loads

- If migrations fail, stop and fix the migration error before loading data. The commands use `ON_ERROR_STOP=1` so later migrations should not continue after a failure.
- If a load fails, inspect the latest `pipeline_runs` rows and keep the failed run as diagnostic history.
- If the input and schema are correct, rerun the loader; existing roads are upserted by stable ID.
- If bad production data was loaded, prefer restoring from a Render backup. For small, well-understood corrections, use manual SQL cleanup against affected `stable_id`, `pipeline_run_id`, or region values.
- Re-run `pipeline/validate_postgis_roads.py` and the API/frontend smoke tests after any rollback or reload.
