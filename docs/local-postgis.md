# Local PostGIS Development

This guide starts a local PostGIS database for Serpe backend and pipeline development. PostGIS is the default serving source for local app startup and mirrors the production storage target closely enough for local work while keeping the API and frontend running directly on your machine.

The local credentials below are for development only. Do not reuse them in Render or any production environment.

The Compose service uses the official `postgis/postgis:17-3.5` image pinned to `linux/amd64` because that tag does not publish a native Apple Silicon image. Docker Desktop runs it through emulation on Apple Silicon.

## Start PostGIS

From the repo root:

```bash
docker compose up -d postgis
```

Check the database health:

```bash
docker compose exec postgis pg_isready -U serpe -d serpe
```

Local connection string:

```text
postgresql://serpe:serpe_dev_password@localhost:5432/serpe
```

## Local API Defaults

`./start.sh` defaults to these local PostGIS values when they are not already set:

```text
DATABASE_URL=postgresql://serpe:serpe_dev_password@localhost:5432/serpe
SERPE_DATA_SOURCE=postgis
SERPE_ENABLE_PARQUET_FALLBACK=false
```

This means the normal local workflow is PostGIS-first and fails clearly if the database is unavailable or missing data. To explicitly use the old local Parquet fallback path for debugging, start the app with:

```bash
SERPE_DATA_SOURCE=parquet ./start.sh
```

To keep PostGIS primary but allow fallback to `backend/data/precomputed_roads.parquet` if a PostGIS query fails:

```bash
SERPE_ENABLE_PARQUET_FALLBACK=true ./start.sh
```

In PostGIS mode, `POST /api/load-roads` geocodes the place to a bounding box and queries PostGIS. It does not download or build a live OSMnx road graph.

## Migrations

`docker-compose.yml` mounts `backend/migrations` into `/docker-entrypoint-initdb.d` inside the PostGIS container. Docker runs scripts from that directory only when the database volume is created for the first time.

Fresh database volumes run these files automatically on first startup. For an existing local volume, run them manually:

```bash
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/001_enable_postgis.sql
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/002_create_road_tables.sql
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/003_create_road_indexes.sql
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/004_create_road_search.sql
```

## Build And Load Road Data

To build the processed Parquet from a raw OSM PBF, run the ingest and metric pipeline:

```bash
backend/pipeline/osmium_ingest.sh \
  --input /path/to/source.osm.pbf \
  --output-dir backend/data/osm_pipeline \
  --bbox=-109.1,36.9,-102.0,41.1

python backend/pipeline/build_precomputed_roads.py \
  --input backend/data/osm_pipeline/roads.geojsonseq \
  --output backend/data/precomputed_roads.parquet \
  --region CO
```

If `backend/data/precomputed_roads.parquet` already exists, load it directly into PostGIS:

```bash
cd backend
python pipeline/load_roads_to_postgis.py \
  --database-url "$DATABASE_URL" \
  --input data/precomputed_roads.parquet \
  --region CO
```

The loader refreshes `road_search`, the narrow serving table used by discovery queries, unless you pass `--skip-road-search-refresh`. To refresh it from already-loaded roads without reloading Parquet:

```bash
cd backend
python pipeline/load_roads_to_postgis.py \
  --database-url "$DATABASE_URL" \
  --refresh-road-search-only
```

Profile local or Render-style discovery performance:

```bash
cd backend
python pipeline/profile_postgis_discovery.py \
  --database-url "$DATABASE_URL" \
  --max-roads 1000
```

Validate the loaded data:

```bash
cd backend
python pipeline/validate_postgis_roads.py \
  --database-url "$DATABASE_URL" \
  --known-road "CO 92"
```

## Run The App

Start PostGIS, then start the full app from the repo root:

```bash
docker compose up -d postgis
./start.sh
```

The app runs at:

- Frontend: http://localhost:3000
- Backend API: http://localhost:5050

Confirm the API is using PostGIS:

```bash
curl http://localhost:5050/api/status
```

You should see:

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

## Reset Local Data

Stop the container:

```bash
docker compose down
```

Remove the local database volume only when you intentionally want to discard local PostGIS data:

```bash
docker volume rm serpe_serpe-postgis-data
```

Then recreate the database:

```bash
docker compose up -d postgis
```

After a reset, rerun migrations and load data as needed.

## Local vs Render

| Concern | Local | Render |
| --- | --- | --- |
| Database host | Docker container on `localhost:5432` | Render managed Postgres internal URL |
| Credentials | Development-only password in Compose or local env | Render environment variables |
| Raw processing | Allowed locally | Avoid in the API web service |
| Parquet fallback | Allowed during development | Disabled in production |
| Migrations | Init scripts for fresh volumes or manual `psql` commands | Explicit migration command before deploy/load |
| Data reload | Direct local load | Staging/upsert workflow |
