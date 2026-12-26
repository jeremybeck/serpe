# Road Browse production data load (owner-operated)

**P4b checkpoint:** the delete-first procedure below is being verified for the
owner's 25 GB plan. Full-US measurements and independent acceptance are pending.
Colorado numbers are measured local checkpoints, not production estimates or
authorization to run against Render.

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

## 4. Apply migrations 006–009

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

**Frontend cache headers (F6 installable app).** The service worker, the shell and
the manifest must revalidate, or installed phones keep a stale app and never see
"New version, reload". `render.yaml` asks for this; confirm on the real static site:

```sh
for p in /sw.js /index.html / /road/x /manifest.webmanifest; do
  printf '%s ' "$p"; curl -sI "https://serpe.onrender.com$p" | grep -i '^cache-control'
done   # every line: cache-control: no-cache
curl -sI "https://serpe.onrender.com/assets/$(curl -s https://serpe.onrender.com/ | grep -o 'assets/index-[^"]*\.js' | head -1 | cut -d/ -f2)" | grep -i '^cache-control'
       # hashed assets: public, max-age=31536000, immutable
```

If any of the first five lack `no-cache`, fix the static site's headers before
announcing the app; installed copies would otherwise pin the old shell.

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

## 8. P4b: lower-storage full-US delete-first procedure

**Measured full-US local practice, A2 order (2026-12-23, code 3f2ed31; local, not Render).**
25 GB ext4 hard cap, PostGIS 1 GiB RAM / 0.5 CPU / no swap, starting from a
real 145,039-row Colorado legacy dataset in 001–005 (859 MB database, 214 MB
custom dump). Strict build of the 261220 snapshot: 1,700,872 sections. 006–009
on the legacy rows; 010 and 011 applied by the loader after its TRUNCATE.

| What | A2 (3f2ed31) | P4b (b853f57, 010 before TRUNCATE) |
|---|---|---|
| Peak disk (25 GB minus free bytes; includes WAL, temp, the restore and rollback rehearsal copies, ext4 overhead) | **15.9 GB** (max sample gap 2.6 s) | 14.6 GB |
| Final database | **12.2 GB** (road_browse and its indexes 1.35 GB) | 10.9 GB |
| Downtime, TRUNCATE → API post-checks passing | **46.3 min** (loader 46.0 min) | 39.1 min |
| of which publication transaction (validate, census, road_browse rebuild) | 10.7 min | — |
| Restore rehearsal / rollback restore (859 MB legacy) | 328 s / 263 s | 307 s / 328 s |
| DB OOM kills during practice | 0 | 0 |

The extra ~7 minutes over P4b is the ordered road_browse rebuild (spatial
order, precomputed rank and the long-road indexes), paid once per load. With 010 after the
TRUNCATE, downtime no longer grows with the size of the legacy data; this
practice's legacy set is small, so that saving does not show here.

**Recovery time scales with the production database, not this practice.**
Restore ran at roughly 2.8 MB of database per second here (amd64 emulation,
0.5 CPU). Measure production's size in section 1 and extrapolate; plan the
window on the larger of that and a Render restore-point recovery.

**Latency on that database (p95, local loopback; not an SLA).** Same DB, P4b
code 649b283 → A2 code 3f2ed31:

| Request | Before warm / cold | A2 warm / cold |
|---|---|---|
| Lower-48 z5 browse | 9.4 s / 8.1 s | 28 / 86 ms |
| z5 count_only | 5.4 s | 9 ms |
| West z4 browse | 9.7 s / 8.1 s | 101 / 117 ms |
| Front Range z8 browse | 1.1 s / 1.2 s | 47 / 86 ms |
| 30 random phone viewports per zoom, z4–z12 (worst zoom) | 11.8 s | 122 ms |
| Same, every filter state the UI can reach (worst zoom and state) | 1.2–2.2 s at c25feda | 354 ms |
| `q=Main Street` | 5.5 s / 7.3 s | 111 / 107 ms |
| 30 common names | 6.7 s | 207 ms |
| Detail / literal search / status (warm median, 200 interleaved) | 11.9 / 9.2 / 2.9 ms | 11.8 / 10.8 / 2.8 ms |
| 4-way mixed concurrency | 7.2 s | 172 ms |

API RSS 394 MB. **Go/no-go:** the A2 latency targets (browse z4–12 and
common-name search ≤ 800 ms, concurrency ≤ 1.5 s) pass locally. Real Render
basic-1gb latency is unmeasured; check the section 6 post-checks there before
reopening traffic. See slice 16 PROOF.

The owner accepts downtime and deleting existing roads, with a verified backup;
the 25 GB plan is a hard limit. A measured peak over 20 GB is a stop, preserving
5 GB margin. Return the measurements to the Director; do not relax strict scope.

The strict rule keeps every non-residential path and residential paths with
original unfiltered `score_0_100 >= 50` and **physical** length >= 0.5 mi. The
pre-section P1 `length_mi` is projected, so the predicate uses P2
`scored_length_m / 1609.344`. Apply the predicate before county sections/links.
Per the Director's percentile ruling, never renormalize over the retained set.
Keep `sections.percentiles.parquet`, `sections.report.json` and
`strict-scoped.scope.json` beside `sections.parquet`; the run manifest binds the
reference checksum, scope counts, owner approval, backup and input hashes.

Build locally (raw OSM and generated artifacts stay outside Git):

```sh
python backend/pipeline/build_release_region.py --region us --snapshot 261220 --output-dir backend/data/p4b/us --counties backend/data/p4b/tl_2024_us_county.zip --strict-scope
```

Before downtime, retain the source snapshot/header timestamp and artifact
checksums; compare existing source/coverage with the new manifest for D9. The
loader also refuses a polygon that does not cover existing coverage. On a
legacy 001–005 database (no coverage table) it refuses if **any** served road
fails to intersect the candidate polygon, naming examples; it does not compare
bounding boxes, because a multi-state extent includes Canada/Mexico/ocean
corners that no national polygon covers. Counts may shrink under the approved
residential rule; geographic coverage may not shrink. Rehearse on the exact
final artifact and schema.

Keep the API unavailable to users and stop application writers throughout the
destructive window. First take a Render restore point through the owner's
controls. On the trusted off-box machine, create a custom-format dump and its
manifest; this helper verifies the hash and `pg_restore --list`:

```sh
python backend/pipeline/backup_manifest.py --output backend/data/production-load/before.dump
```

The helper reads the privately configured DATABASE_URL. Keep both the dump and
its `.manifest.json` off the 25 GB database disk. Restore the dump into a fresh
local recovery database using section 7, compare actual contents, and exercise
the legacy app before trusting the backup. A successful listing alone is not
a restore rehearsal. Preserve both backup copies through the retention window.

**Order (A2): only 006–009 touch the legacy rows.** Apply 006–009 once, in order,
using section 3's psql commands. They are cheap (seconds on the Colorado
legacy rehearsal). **Do not run 010 or 011 by hand on a delete-first reload**:
the loader applies them itself right after its committed TRUNCATE, on empty
tables, so 010's geometry/JSON rewrite never touches legacy rows and downtime
and disk headroom do not scale with the size of the legacy dataset.

010 stores full geometry once, compresses small JSON fields, replaces duplicated
search rows/IDs with an indexed view, stores bounds as box2d, and removes unused
indexes. 011 adds `road_browse`, a serving table (READY rows only: filter, rank
and name columns, stored in spatial order with a precomputed twistiest rank and
covering rank indexes, plus long-road indexes for the UI's filter toggles)
that the census refresh rebuilds by build-and-swap in
every publication; the loader then VACUUMs it so low zoom stays index-only.
Readers use it only while that census is valid and fall back to the 010 view
otherwise. Legacy and new HTTP DTOs remain compatible. Do not
replay 004–009's table/index DDL over the new view. 010 and 011 can be
reapplied. Rollback restores the old schema from backup; it does not undo
010/011 in place.

After reviewing full-US peak/downtime/recovery measurements and all go/no-go
checks, the owner may run the explicit mode:

```sh
python backend/pipeline/load_roads_to_postgis.py --delete-first --input backend/data/p4b/us/sections.parquet --coverage backend/data/p4b/us/coverage.geojson --region us --backup-manifest backend/data/production-load/before.dump.manifest.json --owner-approval-ref owner-2026-12-22-strict-delete-first --batch-size 1000 --migrations-after-truncate backend/migrations/010_lean_road_storage.sql backend/migrations/011_browse_serving.sql
```

The migration files' checksums are recorded in the run manifest; a resume must
pass the same files. If a database already has 010 (for example a P4b-era
reload), passing it again is a no-op.

**Not reloading (011 on an already-loaded 010 database):** apply 011 with psql,
then build the serving table offline with the census helper, which takes writer
locks briefly and never runs in the API:

```sh
psql -v ON_ERROR_STOP=1 --single-transaction "$DATABASE_URL" -f backend/migrations/011_browse_serving.sql
python backend/pipeline/dataset_census.py
```

Until that census refresh runs, the API keeps using the 010 view (correct,
slower). On the full-US practice database the refresh (census and rebuild)
took about 7 minutes; readers keep the old state until it commits.

This verifies the archive again and checks database/dataset identity before
TRUNCATE. It TRUNCATEs, applies the given migrations on the empty tables, drops
secondary indexes, COPYs committed batches through temporary staging, recreates
indexes, validates links/counts, ANALYZEs, rebuilds `road_browse` and writes
census/run completion. The existing atomic `--replace`
mode remains available; do not combine the two modes.

If interrupted, users must remain in maintenance. Inspect `road_delete_runs`
and rerun the same command with `--resume-run` and the recorded run UUID. This
mode restarts **from TRUNCATE**, retaining no partially loaded rows. It refuses
changed input/options/backup or a different dataset. Changing scope requires a
new reviewed build, not editing a partial run. If recovery is preferable, restore
the verified off-box dump into a fresh recovery database and switch/restart the
API as in section 7; test the legacy app before reopening traffic. The full-US
practice must measure restore time on a representative legacy dataset; the
400-row checkpoint's seconds are not a production recovery estimate.

Go/no-go before reopening: full-US artifact/source verified; scope and global
reference bound; backup restored successfully; correct local 25 GB hard cap,
1 GiB RAM/0.5 CPU/no swap rehearsal; peak <=20 GB including WAL/temp; completed
run/census/coverage agree; all API post-checks and legacy compatibility pass;
latency/RSS/payload evidence reviewed; measured downtime/restore window accepted
by the owner; independent QA and review judge the exact PR SHA; A2 (slice 16)
is merged, so the flagged full-US browse/search latencies are fixed (local
evidence above), and the owner accepts the ~46 min practice downtime. Until
then, the production action remains **no-go**.

Local capped-disk setup uses only the named P4b Docker resources:

```sh
python backend/pipeline/prepare_p4b_capped_disk.py
docker compose -f backend/pipeline/p4b-capped.compose.yml up -d --wait
```

The helper creates a dedicated 25,000,000,000-byte ext4 image, attaches a loop
device in Docker's Linux VM and mounts it as the entire PGDATA filesystem.
It never formats an existing image or changes Docker's global disk. Reattach
after a Docker VM restart; if a pre-existing volume points at a different device,
stop and inspect it rather than repointing a running database. The profile uses
1 GiB memory, equal memory+swap limit (no swap), and 0.5 CPU. Sample both `df`
filesystem use and `du` PGDATA, including pg_wal and base/pgsql_tmp; keep all
sampler timestamps and gaps. The local practice controller aborts above20GB.

For the final local rehearsal, supply a real legacy payload with
`--legacy-input` (for example the retained full Colorado artifact), rather than
the default400synthetic checkpoint rows. The controller projects it into001–005,
retaining full geometry, properties, metrics and heatmap. Before/after restore
checks compare every stored field through bounded row fingerprints, avoiding a
multi-GB JSON aggregation under1GiB. Sampling starts before schema/seed and runs
through backup, restore rehearsal,006–010, load, post-checks and rollback.
The saved source hash/count and actual backup bytes define what that recovery
measurement represents; compare them with the owner's production inventory.

```sh
python backend/pipeline/verify_p4b_colorado.py --region us --capped --input backend/data/p4b/us/sections.parquet --coverage backend/data/p4b/us/coverage.geojson --legacy-input backend/data/p4/colorado/sections.parquet --output-dir backend/data/p4b/us-practice --pg-bin /path/to/libpq/bin
```
