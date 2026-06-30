# Serpe Data Pipeline And PostGIS Storage Spec

## Purpose

Move Serpe from request-time OSM graph loading and in-memory precomputed Parquet reads to a durable geospatial data store that supports:

- Area-based road discovery.
- Fast road detail lookups.
- Future route planning through high-scoring roads.
- Repeatable processing from Geofabrik/OSM extracts.

The recommended storage backend is PostgreSQL with PostGIS.

## Current Assets

Current exploration artifacts live under `exploration/`.

- `exploration/osmium_ingest.sh`: shell pipeline for filtering raw OSM PBF data.
- `exploration/geofabrik_migration.ipynb`: notebook that loads GeoJSONSeq, filters scenic roads, merges named roads, computes metrics, and writes Parquet.
- `exploration/osm_pipeline/roads_clean.pbf`: filtered drivable road PBF, 323,982,134 bytes, about 309 MiB.
- `exploration/osm_pipeline/roads.geojsonseq`: exported GeoJSONSeq, 1,795,804,290 bytes, about 1.7 GiB.
- `backend/data/precomputed_roads.parquet`: processed named road table, 86,887,826 bytes, about 83 MiB.

The notebook currently outputs about 67,899 named road records.

## Goals

- Keep raw OSM processing reproducible.
- Store precomputed road metrics and geometry in PostGIS.
- Avoid loading all precomputed roads into backend process memory.
- Support bounding-box and polygon search.
- Preserve current frontend API contracts during migration where possible.
- Create a path toward route planning without redesigning the road discovery dataset.

## Non-Goals

- Real-time OSM updates.
- Full turn-by-turn navigation in the first phase.
- Replacing all existing OSMnx logic immediately.
- Building a public data editing workflow.

## Proposed Architecture

```text
Geofabrik PBF
  -> osmium filters
  -> roads_clean.pbf
  -> roads.geojsonseq
  -> processed road metrics Parquet
  -> PostGIS tables
  -> Flask API queries
  -> React map/discovery UI
```

The Parquet file remains the canonical batch artifact for inspection and repeatable loading. PostGIS becomes the serving store used by the Flask API.

## Render Deployment Target

The production target is Render:

- Render Web Service for the Flask API.
- Render Static Site or separate frontend service for the React app.
- Render Postgres with PostGIS enabled for serving precomputed roads.
- Optional Render Cron Job or manual one-off job for database maintenance tasks.

PostGIS is supported on Render Postgres for current PostgreSQL versions. The database bootstrap migration must run:

```sql
create extension if not exists postgis;
create extension if not exists pgcrypto;
```

Avoid legacy PostgreSQL 12 Starter-style deployments for this workload. Use a current Render Postgres version and choose a plan with enough storage for:

- PostGIS tables and indexes.
- Future `road_segments` data.
- Pipeline reload staging tables.
- Backups.

### Render Service Topology

Recommended first production topology:

```text
serpe-api               Render Web Service, Python
serpe                   Render Static Site
serpe-postgis           Render Postgres
```

Optional later topology:

```text
serpe-pipeline-worker   Render Background Worker or one-off job
serpe-pipeline-cron     Render Cron Job for scheduled refresh/checks
```

Do not run the full raw PBF/GeoJSONSeq processing pipeline inside the API web service. OSM filtering and metric generation are CPU, memory, disk, and time intensive. Run those steps locally, in a dedicated worker, or in an external batch environment, then load the resulting Parquet into Render Postgres.

### Render API Service

Recommended backend build command:

```bash
cd backend && pip install -r requirements.txt
```

Recommended backend start command:

```bash
cd backend && gunicorn wsgi:app --bind 0.0.0.0:$PORT
```

The existing `backend/wsgi.py` already reads `PORT`, which matches Render's runtime model.

Required environment variables:

```text
DATABASE_URL=<Render internal Postgres connection string>
SERPE_DATA_SOURCE=postgis
FLASK_ENV=production
PYTHON_VERSION=3.11.9
```

Optional environment variables:

```text
SERPE_ENABLE_PARQUET_FALLBACK=false
SERPE_DEFAULT_REGION=CO
SERPE_QUERY_TIMEOUT_SECONDS=30
SERPE_MAX_DISCOVERY_ROADS=100
SERPE_GEOMETRY_SIMPLIFY_TOLERANCE=0.0001
```

Use Render's internal Postgres connection string for the API service. Do not commit database credentials.

### Render Frontend Service

Recommended frontend build command:

```bash
cd frontend && npm ci && npm run build
```

Recommended publish directory:

```text
frontend/build
```

Required frontend environment variable:

```text
REACT_APP_API_URL=https://serpe-api.onrender.com/api
```

### Blueprint Example

This is a starting point for a future repo-root `render.yaml`.

```yaml
services:
  - type: web
    name: serpe-api
    runtime: python
    plan: starter
    buildCommand: cd backend && pip install -r requirements.txt
    startCommand: cd backend && gunicorn wsgi:app --bind 0.0.0.0:$PORT
    envVars:
      - key: DATABASE_URL
        fromDatabase:
          name: serpe-postgis
          property: connectionString
      - key: SERPE_DATA_SOURCE
        value: postgis
      - key: SERPE_ENABLE_PARQUET_FALLBACK
        value: "false"
      - key: SERPE_CORS_ORIGINS
        value: https://serpe.onrender.com
      - key: FLASK_ENV
        value: production
      - key: PYTHON_VERSION
        value: 3.11.9

  - type: web
    name: serpe
    runtime: static
    buildCommand: cd frontend && npm ci && npm run build
    staticPublishPath: frontend/build
    envVars:
      - key: REACT_APP_API_URL
        value: https://serpe-api.onrender.com/api

databases:
  - name: serpe-postgis
    plan: starter
    databaseName: serpe
    postgresMajorVersion: "17"
```

Before using this blueprint, confirm service names, plan sizes, region, and frontend API URL.

### Render Deployment Constraints

- Render service filesystems are not the right place for canonical OSM artifacts.
- The current `roads.geojsonseq` is about 1.7 GiB, so avoid committing or deploying it.
- The current Parquet artifact is about 83 MiB; it is acceptable for local build/load workflows, but PostGIS should be the serving source in production.
- Long-running ingestion should not block web deploys.
- Database migrations should be explicit and repeatable, not hidden inside Flask startup.
- Use staging tables for production reloads so partially loaded road data is not served.

## Local Deployment Target

Local development should support the same PostGIS-backed app behavior without requiring Render. Use Docker Compose to run a local PostgreSQL/PostGIS instance, then run the Flask API and React frontend against it.

Recommended local topology:

```text
serpe-postgis-local     Docker container, Postgres + PostGIS
serpe-api-local         local Python process
serpe-frontend-local    local React dev server
```

Optional later topology:

```text
serpe-api-local         Docker container
serpe-frontend-local    Docker container
```

Keep the first local iteration simple: containerize PostGIS only. Running the API and frontend directly on the host keeps debugging, notebooks, and pipeline scripts easier while database behavior matches production.

### Local Docker Compose

Add a repo-root `docker-compose.yml`:

```yaml
services:
  postgis:
    image: postgis/postgis:17-3.5
    container_name: serpe-postgis-local
    restart: unless-stopped
    ports:
      - "5432:5432"
    environment:
      POSTGRES_DB: serpe
      POSTGRES_USER: serpe
      POSTGRES_PASSWORD: serpe_dev_password
    volumes:
      - serpe-postgis-data:/var/lib/postgresql/data
      - ./backend/migrations:/docker-entrypoint-initdb.d:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U serpe -d serpe"]
      interval: 5s
      timeout: 5s
      retries: 10

volumes:
  serpe-postgis-data:
```

The `docker-entrypoint-initdb.d` mount runs SQL files only when the database volume is first created. For existing volumes, run migrations manually.

Local database URL:

```text
postgresql://serpe:serpe_dev_password@localhost:5432/serpe
```

Local API environment:

```text
DATABASE_URL=postgresql://serpe:serpe_dev_password@localhost:5432/serpe
SERPE_DATA_SOURCE=postgis
SERPE_ENABLE_PARQUET_FALLBACK=false
```

Recommended local `.env` file:

```text
DATABASE_URL=postgresql://serpe:serpe_dev_password@localhost:5432/serpe
SERPE_DATA_SOURCE=postgis
SERPE_ENABLE_PARQUET_FALLBACK=false
SERPE_DEFAULT_REGION=CO
SERPE_QUERY_TIMEOUT_SECONDS=30
SERPE_MAX_DISCOVERY_ROADS=100
```

Do not reuse the local password in production.

### Local Startup Commands

Start PostGIS:

```bash
docker compose up -d postgis
```

Check database health:

```bash
docker compose exec postgis pg_isready -U serpe -d serpe
```

Run migrations manually against an existing local volume:

```bash
psql "$DATABASE_URL" -f backend/migrations/001_enable_postgis.sql
psql "$DATABASE_URL" -f backend/migrations/002_create_road_tables.sql
psql "$DATABASE_URL" -f backend/migrations/003_create_road_indexes.sql
```

Load local processed roads:

```bash
cd backend
python pipeline/load_roads_to_postgis.py \
  --database-url "$DATABASE_URL" \
  --input data/precomputed_roads.parquet \
  --region CO
```

Run the full app with the default local PostGIS settings:

```bash
./start.sh
```

Or run the API manually:

```bash
cd backend
DATABASE_URL="postgresql://serpe:serpe_dev_password@localhost:5432/serpe" \
SERPE_DATA_SOURCE=postgis \
SERPE_ENABLE_PARQUET_FALLBACK=false \
python api/main.py
```

Run the frontend:

```bash
cd frontend
npm start
```

### Local Reset Workflow

To reset local PostGIS data:

```bash
docker compose down
docker volume rm serpe_serpe-postgis-data
docker compose up -d postgis
```

Then rerun migrations and the PostGIS loader.

Only remove the local database volume when you intentionally want to discard local data.

### Local vs Render Differences

Keep these differences explicit:

| Concern | Local | Render |
| --- | --- | --- |
| Database host | Docker container on `localhost:5432` | Render managed Postgres internal URL |
| Credentials | local `.env` or shell exports | Render environment variables |
| Raw processing | allowed locally | avoid in web service |
| Parquet fallback | allowed during development | disabled in production |
| Migrations | manual or init scripts | explicit migration command before deploy/load |
| Data reload | direct local load | staging/upsert workflow |

The API code should not need separate local and production query implementations. It should switch behavior through `DATABASE_URL`, `SERPE_DATA_SOURCE`, and `SERPE_ENABLE_PARQUET_FALLBACK`.

## Processing Pipeline

### Stage 1: Raw OSM Filtering

Source: `exploration/osmium_ingest.sh`

Input:

- Raw regional Geofabrik/OSM PBF, currently configured as `/Users/jmbeck/Desktop/us-west-260426.osm.pbf`.

Outputs:

- `roads_drivable.pbf`
- `roads_no_tracks.pbf`
- `roads_clean.pbf`
- optional regional clip, currently `colorado_roads.pbf`
- `roads.geojsonseq`

Required changes:

- Move this script into a versioned pipeline location such as `backend/pipeline/osmium_ingest.sh`.
- Parameterize input PBF, output directory, bbox, and highway classes.
- Fix the current `FINAL_PBF="$CLEAN_PBF"` behavior if the clipped PBF should be used for regional loads.
- Keep GeoJSONSeq as an intermediate stream format, not as the app-serving format.

### Stage 2: Road Metric Generation

Source: logic currently in `exploration/geofabrik_migration.ipynb`

Create a Python script:

```text
backend/pipeline/build_precomputed_roads.py
```

Responsibilities:

- Stream/read GeoJSONSeq.
- Filter to target highway classes.
- Normalize road names using `name`, falling back to `ref`.
- Project to EPSG:3857 for metric calculations.
- Merge line segments by `road_name` and `highway`.
- Compute:
  - `length_m`
  - `length_mi`
  - `avg_speed_kph`
  - `fd_overall`
  - `fd_peak`
  - `curvature_avg`
  - `curvature_peak`
  - `score`
- Reproject output geometry to EPSG:4326.
- Write `backend/data/precomputed_roads.parquet`.

Initial score formula:

```text
score = fd_peak
```

This can later become a weighted score combining peak fractal dimension, curvature peak, length, and speed.

### Stage 3: PostGIS Load

Create a loader:

```text
backend/pipeline/load_roads_to_postgis.py
```

Responsibilities:

- Read `backend/data/precomputed_roads.parquet`.
- Generate stable IDs.
- Compute bbox, center point, and simplified geometry.
- Upsert records into PostGIS.
- Record pipeline metadata.

Stable ID recommendation:

```text
sha256(region + road_name + highway + rounded_geometry_hash)
```

This allows idempotent reloads while still detecting geometry changes.

For Render, the loader should run from a trusted machine or dedicated job with `DATABASE_URL` pointed at Render Postgres. The loader should not require the raw PBF to exist on Render.

## Database Schema

Enable extensions:

```sql
create extension if not exists postgis;
create extension if not exists pgcrypto;
```

### `pipeline_runs`

Tracks source data and processing versions.

```sql
create table pipeline_runs (
  id uuid primary key default gen_random_uuid(),
  source_name text not null,
  source_pbf_path text,
  source_pbf_bytes bigint,
  region text,
  bbox geometry(Polygon, 4326),
  highway_classes text[] not null,
  pipeline_version text not null,
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  status text not null default 'running',
  road_count integer,
  notes text
);
```

### `roads`

User-facing scenic/named road records.

```sql
create table roads (
  id uuid primary key default gen_random_uuid(),
  stable_id text not null unique,
  pipeline_run_id uuid references pipeline_runs(id),

  road_name text not null,
  highway text,
  region text,

  length_m double precision,
  length_mi double precision,
  avg_speed_kph double precision,

  fd_overall double precision,
  fd_peak double precision,
  curvature_avg double precision,
  curvature_peak double precision,
  score double precision,

  center geometry(Point, 4326),
  bbox geometry(Polygon, 4326),
  geom geometry(LineString, 4326),
  geom_simplified geometry(LineString, 4326),

  properties jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
```

Indexes:

```sql
create index roads_geom_gix on roads using gist (geom);
create index roads_simplified_geom_gix on roads using gist (geom_simplified);
create index roads_bbox_gix on roads using gist (bbox);
create index roads_center_gix on roads using gist (center);
create index roads_score_idx on roads (score desc);
create index roads_rank_idx on roads (fd_peak desc, fd_overall desc);
create index roads_region_highway_idx on roads (region, highway);
create index roads_filters_idx on roads (length_mi, avg_speed_kph);
create index roads_name_idx on roads (road_name);
```

### `road_details`

Optional detail table for payloads that should not be loaded during discovery.

```sql
create table road_details (
  road_id uuid primary key references roads(id) on delete cascade,
  full_geom geometry(LineString, 4326),
  sampled_points jsonb,
  heatmap_segments jsonb,
  metrics jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);
```

Use this table when dense geometry, sampled coordinates, or heatmap data becomes too heavy for the primary `roads` table.

### `road_segments`

Future route-planning table. This should be populated from original OSM segments rather than merged named-road geometries.

```sql
create table road_segments (
  id uuid primary key default gen_random_uuid(),
  stable_id text not null unique,
  road_id uuid references roads(id),
  pipeline_run_id uuid references pipeline_runs(id),

  osm_id bigint,
  road_name text,
  highway text,
  region text,

  length_m double precision,
  speed_kph double precision,
  travel_time_s double precision,
  fun_score double precision,

  source_node bigint,
  target_node bigint,
  geom geometry(LineString, 4326),

  properties jsonb not null default '{}'::jsonb
);
```

Indexes:

```sql
create index road_segments_geom_gix on road_segments using gist (geom);
create index road_segments_nodes_idx on road_segments (source_node, target_node);
create index road_segments_fun_idx on road_segments (fun_score desc);
create index road_segments_road_id_idx on road_segments (road_id);
```

This table prepares the app for pgRouting or another graph-routing layer.

## Query Patterns

### Area Discovery

Used by `/api/discover-roads`.

```sql
with area as (
  select ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326) as geom
)
select
  id,
  road_name,
  highway,
  length_mi,
  avg_speed_kph,
  fd_overall,
  fd_peak,
  curvature_avg,
  curvature_peak,
  score,
  ST_AsGeoJSON(geom_simplified)::json as geometry
from roads, area
where roads.geom && area.geom
  and ST_Intersects(roads.geom, area.geom)
  and length_mi >= :min_length_mi
  and avg_speed_kph >= :min_speed_kph
order by score desc, fd_peak desc, fd_overall desc
limit :max_roads;
```

### Road Details

Used by `/api/road-details`.

```sql
select
  r.*,
  ST_AsGeoJSON(coalesce(d.full_geom, r.geom))::json as geometry,
  d.sampled_points,
  d.heatmap_segments,
  d.metrics
from roads r
left join road_details d on d.road_id = r.id
where r.id = :road_id
   or r.road_name = :road_name
order by r.score desc
limit 1;
```

### Nearby Roads

Useful for future search and route planning.

```sql
select
  id,
  road_name,
  score,
  ST_Distance(
    geom::geography,
    ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography
  ) as distance_m
from roads
where ST_DWithin(
  geom::geography,
  ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
  :radius_m
)
order by score desc, distance_m asc
limit :max_roads;
```

## Backend Integration Plan

### Phase 1: Add PostGIS Repository

Create:

```text
backend/core/road_repository.py
```

Responsibilities:

- Create database connection/session.
- Query roads by bbox and filters.
- Query road details by ID or name.
- Convert PostGIS rows to the same response shape currently returned by `_serialize_roads`.

Configuration:

- `DATABASE_URL`
- optional `SERPE_DATA_SOURCE=postgis|parquet`; defaults to `postgis`
- optional `SERPE_ENABLE_PARQUET_FALLBACK=true|false`; defaults to `false`

Production behavior on Render:

- `SERPE_DATA_SOURCE=postgis`
- `SERPE_ENABLE_PARQUET_FALLBACK=false`
- fail fast on API startup if PostGIS is configured but `DATABASE_URL` is missing
- expose a lightweight `/api/status` database health check

### Phase 2: Replace In-Memory Precomputed Reads

Legacy behavior:

- `backend/core/precomputed.py` reads the whole Parquet into a module-level `_cache`.

Current behavior:

- `query_precomputed(...)` delegates to PostGIS by default.
- Parquet serving is an explicit override via `SERPE_DATA_SOURCE=parquet` or fallback via `SERPE_ENABLE_PARQUET_FALLBACK=true`.

### Phase 3: API Compatibility

Keep the current frontend response fields:

- `road_name`
- `length_mi`
- `avg_speed_kph`
- `fd_overall`
- `fd_peak`
- `curvature_avg`
- `curvature_peak`
- `geometry.coordinates`
- `geometry.center`

Add stable IDs without breaking the frontend:

- `id`
- `source`
- `score`

### Phase 4: Route Planning Foundation

Populate `road_segments` with segment-level data and topology fields.

Later routing options:

- pgRouting inside PostGIS.
- NetworkX/OSMnx graph built from DB-selected regional segments.
- External routing service with Serpe scoring layered on top.

## Data Loading Strategy

Recommended first loader approach:

1. Use GeoPandas to read Parquet.
2. Ensure CRS is EPSG:4326.
3. Add `stable_id`, `bbox`, `center`, `geom_simplified`, and `score`.
4. Load with SQLAlchemy/GeoAlchemy2 or `ogr2ogr`.
5. Upsert on `stable_id`.
6. Run `analyze roads`.

For large reloads:

- Load into staging tables.
- Validate counts and geometry.
- Swap or upsert into production tables inside a transaction.

### Render Loading Workflow

Recommended first Render workflow:

1. Run `backend/pipeline/build_precomputed_roads.py` locally or in a batch environment.
2. Produce `backend/data/precomputed_roads.parquet`.
3. Connect to Render Postgres using the external database URL from the Render dashboard.
4. Run schema migrations.
5. Run `backend/pipeline/load_roads_to_postgis.py`.
6. Validate row counts and spatial queries.
7. Deploy or restart `serpe-api` with `SERPE_DATA_SOURCE=postgis`.

For repeatable production refreshes:

1. Load into `roads_staging` and `road_details_staging`.
2. Validate staging counts, SRIDs, geometry validity, and known-road spot checks.
3. Swap staging into production inside a transaction, or upsert by `stable_id`.
4. Run `analyze roads`.
5. Record the finished `pipeline_runs` row.

Do not run `osmium` or notebook-derived metric generation during normal Render API deploys.

## Migration Files

Add explicit SQL migration files:

```text
backend/migrations/001_enable_postgis.sql
backend/migrations/002_create_road_tables.sql
backend/migrations/003_create_road_indexes.sql
```

Recommended migration command:

```bash
psql "$DATABASE_URL" -f backend/migrations/001_enable_postgis.sql
psql "$DATABASE_URL" -f backend/migrations/002_create_road_tables.sql
psql "$DATABASE_URL" -f backend/migrations/003_create_road_indexes.sql
```

If an Alembic stack is added later, keep PostGIS extension creation in an explicit migration and keep geometry/index DDL reviewable.

Local Docker Compose can mount these files into `/docker-entrypoint-initdb.d` for first-time database initialization. That mechanism is convenient for new local volumes, but it is not a substitute for explicit migration commands against existing local databases or Render Postgres.

## Dependency Changes

Add backend dependencies for PostGIS access:

```text
SQLAlchemy
psycopg[binary]
GeoAlchemy2
shapely
```

Optional migration dependency:

```text
alembic
```

Optional bulk-load helpers:

```text
pyarrow
geoalchemy2
```

Keep `gunicorn` in `backend/requirements.txt` for Render web service startup.

## Validation Checklist

After every pipeline run:

- Confirm source file size and checksum.
- Confirm road count.
- Confirm all geometries are valid.
- Confirm all geometries have SRID 4326.
- Confirm no null `road_name` values in `roads`.
- Confirm score/rank columns are populated.
- Spot-check known roads such as `CO 92`.
- Compare top-ranked roads against previous run.
- Run one bbox query for a known area.
- Run `/api/discover-roads` and `/api/road-details` against PostGIS.
- Run the Render API `/api/status` endpoint and confirm database connectivity.

Useful SQL:

```sql
select count(*) from roads;
select count(*) from roads where not ST_IsValid(geom);
select ST_SRID(geom), count(*) from roads group by ST_SRID(geom);
select road_name, highway, length_mi, fd_peak, score
from roads
order by score desc
limit 20;
```

## Open Decisions

- Whether `roads_clean.pbf` should remain western-US-wide or be clipped by region before metric generation.
- Whether highway classes should include `residential` for discovery or only `primary`, `secondary`, and `tertiary`.
- Whether the score should remain `fd_peak` or become a weighted composite.
- Whether full heatmap segments should be precomputed into `road_details` or generated on demand.
- Whether route planning should use pgRouting or an application-level graph.
- Whether the production Render database should be managed only by manual migrations or by Alembic.
- Whether pipeline loading should run locally against Render Postgres or via a dedicated Render worker.

## Recommended Next Steps

1. Convert the notebook processing code into `backend/pipeline/build_precomputed_roads.py`.
2. Add SQL migration files for the PostGIS schema.
3. Add `backend/pipeline/load_roads_to_postgis.py`.
4. Add `backend/core/road_repository.py`.
5. Switch `query_precomputed` to use PostGIS behind a feature flag.
6. Validate the existing React app against unchanged API response shapes.
7. Add a repo-root `render.yaml` after confirming service names, plans, and Render region.
8. Deploy `serpe-postgis`, run migrations, load data, then deploy `serpe-api`.

## Render References

- Render Postgres supports PostGIS through standard `CREATE EXTENSION` usage on supported PostgreSQL versions.
- Render Blueprints use a repo-root `render.yaml` and can reference a Postgres database connection string with `fromDatabase`.
- Render services should receive secrets and database URLs through environment variables rather than committed files.
