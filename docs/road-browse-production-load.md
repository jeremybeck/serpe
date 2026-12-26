# Road Browse production data load (owner-operated)

This replaces the **entire road dataset**, not one region. Run it from a trusted
machine after reviewing the exact P4 candidate. Only the owner performs the
production steps. Engineering tested the sequence against an isolated local
PostGIS17 database; no engineering step connects to Render.

This candidate's completed regional proof is **Colorado**. US West and full US
remain unbuilt/unload-tested; the authorized fallback measurements and planning
projections are in [the P4 report](../backend/pipeline/reports/p4-local-delivery.md).
The US West commands below are the intended owner procedure, not a claim that
the West artifact has already been produced. Keep OSM/ODbL attribution with the
derived data; county geography comes from the US Census Bureau.

The static-site capability check preserves Load Roads until migrations and
complete section data are available. Once `/api/coverage` returns200, F1 enables
the map shell. Keep the API and static-site commits compatible: merge the approved
stack in order13→14→15→16→P4, under the owner's release control.

## 1. Prepare and inspect (read-only)

Have Python/backend requirements, osmium, and PostgreSQL17-or-newer client tools
(`psql`, `pg_dump`, `pg_restore`) available. On macOS libpq may be installed but
absent from PATH; use its actual `bin` path. Do not install or migrate inside the
Render API service. Keep raw sources, backups, reports and credentials outside Git.

In a private terminal, set `DATABASE_URL` to the **external** Render database URL
from its dashboard. Do not paste it into an issue, a PR, a command log, or a file
that gets committed. Clear inherited libpq routing overrides before using it:

```sh
unset PGHOST PGHOSTADDR PGPORT PGDATABASE PGUSER PGPASSWORD PGSERVICE PGSERVICEFILE PGOPTIONS
mkdir -p backend/data/production-load
python backend/pipeline/production_load_precheck.py --output backend/data/production-load/before.json
```

Review `before.json`: schema capabilities001–005 must be true; extension versions
(including pg_trgm if installed), actual row counts/active run IDs, database and
relation sizes, road extent, and optional coverage extent. There is no migration
ledger in this repository: the report identifies capabilities, not proof that a
particular migration file ran. If005 is missing, stop and reconcile the earlier
deployment before applying006. Do not run the bulk-load index-drop helper.

In the dashboard, record the database compute/memory plan, **configured storage**,
free storage, API plan, active code commit, start command and WEB_CONCURRENCY.
The RSS check uses one Gunicorn worker; a larger worker count is not covered by
that measurement. `basic-1gb` is a memory plan, not
a 1GB storage limit. Storage is configured separately. Read Render's current
[database settings](https://render.com/docs/postgresql-creating-connecting).
The public [compute table](https://render.com/docs/compute-plans) maps basic-1gb
to0.5CPU/1GB RAM; the local P4 container uses that cap, no swap allowance,
and100 max connections.
Its128MB shared_buffers/4MB work_mem/64MB maintenance_work_mem are recorded test
settings, not an assertion about the private Render configuration. Compare the
actual dashboard/server settings before relying on the benchmark.

**Coverage gate:** compare the published extent/region with the candidate build.
D9 preserves the current coverage, believed to be US or US West. A Colorado-only
local proof is **not** authorization to shrink production. Extents alone do not
prove equivalent internal coverage; compare the region/source manifest and
state/road counts too. Stop if the build omits currently served regions and ask
the Director to resolve it. Never infer live coverage from this local report.

## 2. Backup and recovery rehearsal

Create and record a fresh Render snapshot/PITR restore point in the dashboard.
Record its identifier/time and verify the backup is available. Also take a
portable logical dump from this machine:

```sh
pg_dump --format=custom --no-owner --no-privileges --file backend/data/production-load/before.dump --dbname "$DATABASE_URL"
pg_restore --list backend/data/production-load/before.dump
shasum -a 256 backend/data/production-load/before.dump
```

Retain `before.json`, the dump hash, the approved code commit and artifact source
manifest privately. Before production loading, restore that dump into a **separate
disposable local database** and verify its row counts and legacy endpoints. A dump
listing is not a restore test. Do not proceed without a tested recovery path.

## 3. Build and validate outside Render

The P4 build uses pinned Geofabrik archives and the existing P1→P3 pipeline.
US West means13 Census western states including Alaska/Hawaii. Every state PBF
must have the same replication timestamp; `osmium merge` deduplicates overlapping
OSM objects. A mismatched snapshot stops the build. County geography is the
TIGER2024 full-resolution source pinned in `backend/pipeline/SECTIONS.md`.

```sh
mkdir -p backend/data/p4
curl -fL --output backend/data/p4/tl_2024_us_county.zip https://www2.census.gov/geo/tiger/TIGER2024/COUNTY/tl_2024_us_county.zip
shasum -a 256 backend/data/p4/tl_2024_us_county.zip
python backend/pipeline/build_release_region.py --region us-west --snapshot 261220 --output-dir backend/data/p4/us-west --counties backend/data/p4/tl_2024_us_county.zip
python backend/pipeline/eval_scores.py --input backend/data/p4/us-west/sections.parquet --output-dir backend/data/production-load/score-check
python backend/pipeline/eval_sections.py --input backend/data/p4/us-west/sections.parquet --parents backend/data/p4/us-west/scored.parquet --build-report backend/data/p4/us-west/sections.report.json --counties backend/data/p4/tl_2024_us_county.zip --coverage backend/data/p4/us-west/coverage.geojson --output backend/data/production-load/section-check.json
```

Replace the example date only deliberately, then record `sources.json`, `steps.json`
and every output hash. The county archive hash must be
`04e668d3502757c837c13444730547cd967f28a2c49aeffb873d1792ab2cb97b`;
use its actual downloaded path in the build/evaluation commands.
Extract polygons are content-hashed alongside their pinned
PBFs. Completed steps are reused only if their command/output hash matches; failed
partial outputs require inspection and a fresh output directory. Validate the
largest practical local region before release. Do not change surface policy,
scoring thresholds, or enable hairpins as part of a load.

The calibration check uses the frozen25-road geometry set; it is not fresh human
ground truth for every road in the built region. Keep that limitation with its report.

## 4. Apply migrations006–009

After backup verification, apply individually with stop-on-error:

```sh
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/006_road_surface.sql
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/007_turn_scores.sql
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/008_sections_coverage.sql
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f backend/migrations/009_browse_search.sql
python backend/pipeline/production_load_precheck.py --output backend/data/production-load/migrated.json
python backend/pipeline/dataset_census.py
```

`ready_for_replace` must be true.009 intentionally permits ILIKE fallback if
pg_trgm cannot be installed; its capability requires the extension **and all three**
trigram indexes. Record any fallback and retest search latency; do not claim
indexed fuzzy search when009 is false. Migrations do not publish new data. Keep
the previous dataset available; do not delete it manually.

The census command is a loader-side, create-if-missing schema step after006–009.
It creates `road_dataset_census` and statement invalidation triggers on serving
tables, then writes an exact inventory under writer locks (30s lock timeout).
Ordinary reads continue. Run from the trusted operator machine, not the API.
The precheck reports `dataset_census.available`, `valid` and its payload. The API
performs no DDL or census scans if that table/row is absent.

## 5. Stage, inspect, then publish

Ensure no other loader/operator is writing the serving tables. Check storage
headroom for old live data + durable staging + new live data/indexes + WAL/backup
retention. Use the measured peak from the P4 report and additional free margin;
do not compare only the final database size with disk capacity.

```sh
python backend/pipeline/load_roads_to_postgis.py --replace --stage-only --input backend/data/p4/us-west/sections.parquet --coverage backend/data/p4/us-west/coverage.geojson --region us-west --batch-size 1000
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -c "select p.id,p.status,p.road_count,x.staged_count,x.manifest from pipeline_runs p join road_replace_runs x on x.run_id=p.id order by p.started_at desc limit 5;"
```

Record the **replacement run UUID** printed by the loader as `P4_RUN_ID` in this
terminal. Inspect the staged count, expected row count, input/coverage hashes and
base run IDs. Stage-only requires complete nonempty sections, valid geometry,
unique IDs, complete scores/display data and reciprocal section links. All
serving tables still show the old dataset. The loader creates only its two durable
staging/manifest tables here; it runs no serving-schema migration.

When the reviewed run and region are correct, publish that exact staged run:

```sh
python backend/pipeline/load_roads_to_postgis.py --replace --resume-run "$P4_RUN_ID" --input backend/data/p4/us-west/sections.parquet --coverage backend/data/p4/us-west/coverage.geojson --region us-west --batch-size 1000
```

The resume binds input bytes, coverage bytes, region, simplification and pipeline
version to the recorded run. A different artifact/options or completed run is
rejected. If the active dataset changed since staging began, publication is
rejected too. A database-scoped advisory lock prevents concurrent replacement
loaders. Publication takes writer locks (30s lock-acquisition timeout) while
ordinary readers continue seeing the prior committed data.

The single transaction upserts new roads/details, removes obsolete roads and
routing rows, refreshes search, replaces coverage, validates counts, analyzes,
marks the run completed, and writes its exact singleton census. Any failure rolls
**all of that** back, including the previous census. Staging
batches never modify serving tables. A killed process may leave status running;
after confirming it is no longer running, resume the identical run. Never mark
all running rows failed indiscriminately. Reuse the command above to resume a
failed staged load; committed staging progress is not reloaded.
Check server sessions too: a killed client can leave its backend holding the
advisory lock until its statement ends. Inspect before retrying; do not terminate
unrelated sessions:

```sh
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -c "select a.pid,a.state,a.query_start,left(a.query,120) from pg_stat_activity a join pg_locks l on l.pid=a.pid where a.datname=current_database() and l.locktype='advisory' and l.objid=739821401 and l.granted;"
```
If the client loses its response after commit, inspect the active run first.
A completed run cannot be resumed; do not start a second replacement blindly.

## 6. Post-checks before declaring the switch-on

```sh
python backend/pipeline/production_load_precheck.py --output backend/data/production-load/after.json
python backend/pipeline/validate_postgis_roads.py --known-road "Lookout Mountain Road"
python backend/pipeline/profile_postgis_discovery.py --mode browse --measure-only --iterations 30 --output backend/data/production-load/browse-profile.json
```

Confirm exactly one active run matches `P4_RUN_ID`; road/detail/search counts equal
the artifact row count, obsolete IDs are absent, and coverage belongs to that run.
The latest attempt may fail independently of the active run: judge active data
from `after.json` and `/api/status.postgis.dataset`, not the latest attempt alone.
Status reads only the stored singleton census, with a live connection probe.
There is no cold scan or TTL. The payload includes `observed_at`, `row_counts`
and `coverage_run_ids`. Ordinary loader writes also refresh it. External writes
to roads/details/search/routing/coverage invalidate it transactionally; status
reports `dataset:null, dataset_reason:census_refresh_required`, not an old run.
After authorized manual maintenance, run `python backend/pipeline/dataset_census.py`
to recompute offline. An old schema/backup without the table reports
`dataset:null, dataset_reason:census_not_available`; compare the old run with the
read-only precheck. Never repair or scan this inventory in the API request path.

With `API_URL` set to the approved API origin, run:

```sh
curl -fsS "$API_URL/api/status"
curl -fsS "$API_URL/api/coverage"
curl -fsS "$API_URL/api/roads?bbox=-106.4,38.5,-104,41.1&zoom=8"
curl -fsS "$API_URL/api/search?q=Lookout%20Mountain"
curl -fsS "$API_URL/api/discover-roads" -H 'Content-Type: application/json' -d '{"bbox":[-106.4,38.5,-104,41.1],"min_len":5,"min_speed":20,"max_roads":10}'
```

New endpoints must return200 and plausible nonempty Colorado data; status must
report the published run. Copy a returned section ID into `ROAD_ID`, then check
both detail contracts:

```sh
curl -fsS "$API_URL/api/roads/$ROAD_ID"
curl -fsS "$API_URL/api/road-details" -H 'Content-Type: application/json' -d "{\"road_id\":\"$ROAD_ID\"}"
```

For `/api/load-roads`, submit Golden from the legacy UI/API if the live geocoder
is available; a local stub does not prove ORS availability. Reload
`https://serpe.onrender.com` and verify the new road map, pan refresh, Scale and
attribution. These production URL checks are owner actions. The engineering
walkthrough substitutes local origins and proves the local path only.

Observe API RSS/latency and DB memory, temp-file/WAL/disk growth and connection
counts under the intended concurrency. Compare with A1's targets and the local
P4 measurement report. A warm local sample is not an internet SLA or proof that
the current unknown Render storage configuration fits.

## 7. Cleanup and rollback

After successful post-checks and retaining the backup/manifest, remove published
staging rows for **only the recorded completed run**:

```sh
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -v run_id="$P4_RUN_ID" -f backend/pipeline/prune_replacement.sql
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -c 'vacuum (analyze) roads;'
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -c 'vacuum (analyze) road_details;'
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -c 'vacuum (analyze) road_search;'
psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -c 'vacuum (analyze) road_replace_staging;'
```

Vacuum makes deleted space reusable but does not guarantee all allocated space
is returned. Budget the recorded peak. Repeat the browse profile and HTTP/RSS
observations after cleanup; retain both immediate and maintained samples.
Keep manifest/run history. Inspect failed staging runs before deliberate pruning.

If staging or publication fails, stop and inspect: the previous dataset remains
live. No database restore is needed for an uncommitted publication. If a **committed**
dataset fails post-checks, the owner chooses rollback immediately. Pause other
writers and arrange the recovery window. Restore the recorded Render restore
point, or restore the **already rehearsed** logical dump into an empty recovery
database selected by the owner. Set `RECOVERY_DATABASE_URL` privately to that
database; confirm it contains no application tables. Do not substitute the active
database. New staging tables created after the dump can prevent an in-place
`pg_restore --clean`, and a partial in-place recovery is unacceptable.

```sh
pg_restore --no-owner --no-privileges --exit-on-error --single-transaction --dbname "$RECOVERY_DATABASE_URL" backend/data/production-load/before.dump
```

This restores the full database represented by the dump, including old schema,
and needs ownership privileges and enough disk/WAL headroom. Inspect the recovery
database with the precheck, compare with `before.json`, then the owner switches
the API's DATABASE_URL and restarts it to discard old connection pools. Recheck
the old run, counts, coverage and legacy API. The new capability endpoint may correctly return503
after restoring001–005. Reload the static app so its startup capability check
returns F1 to Load Roads. Do not blindly rerun migrations
or partially delete newly published rows as a substitute for the recovery plan.
