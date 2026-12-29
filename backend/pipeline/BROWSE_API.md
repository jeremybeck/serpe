# Section browse API (A1 / INT-75)

P4 adds `/api/status.postgis.dataset`: active road count, pipeline_run_id when
exactly one tracked run owns every live road, mixed_runs, untracked_roads and
regions. It derives these from serving rows, not the newest staging/failed
attempt. Atomic replacement publishes run status with roads/details/search and
coverage; the production load remains owner-controlled.
Status reads only the singleton `road_dataset_census`, written by the loader
with publication. No cold, warm or restarted request queries serving rows.
The connectivity probe remains live. `observed_at` is the census Unix timestamp;
`row_counts` and `coverage_run_ids` record the publication inventory.
Ordinary loads refresh the exact census too, including mixed/untracked states.
Statement triggers invalidate it on external serving-table writes; status then
returns `dataset:null, dataset_reason:"census_refresh_required"` rather than a
stale run. Missing table returns `census_not_available` with healthy connectivity.
Only the offline loader/operator creates or refreshes census schema/data; the API
never migrates or scans to fill a missing row. There is no census TTL/cache.

These GET endpoints are independent of the old Load Roads UI. They require
PostGIS and complete P1–P3 section data. Missing columns/data return503 with
`{"error":"not_available","reason":"..."}`; invalid input returns400.
No startup migration runs. The legacy POST endpoints remain available.

## Viewport

`GET /api/roads?bbox=west,south,east,north&zoom=8`

| Parameter | Default / contract |
| --- | --- |
| bbox | Required longitude/latitude bounds; no antimeridian wrapping |
| zoom | 8, range0–22; fractional zoom accepted |
| min_step | 2 (Flowing+),1–5;1 includes Relaxed, never unscored rows |
| min_len_mi | 5 physical miles; nonnegative |
| paved_only | 1; accepted1/0/true/false |
| lanes_2plus | 0; when on, unknown lane counts do not match |
| road_type | all, or comma-separated OSM highway classes (motorway/trunk/primary/secondary/tertiary/residential/unclassified and links) |
| sort | twistiest / longest / closest; closest requires origin; hairpins unavailable while SHOW_HAIRPINS=False |
| origin | Optional lon,lat; geodesic straight-line distance to section centroid |
| count_only | 0;1 returns count/suggestion without road geometry |
| limit | 500, max1000; zoom≤7 always uses150 |
| state | Optional postal code of one of the 50 states or DC (any case). Only roads whose `states` include it; a road across a state line is listed under both. `400 Invalid state` otherwise (the pipeline's unassigned `US` is not a state). `503 state_filter_not_available` while the server can't serve it (see coverage) |

Response: `{roads:[], count, truncated, suggestion, count_only}`. The count is
the complete number matching the same spatial/filter predicates. At zoom≤7,
`truncated:true` is always returned with at most150 roads. At higher zoom it
means the count exceeds the returned rows. Geometry is coarsened at low zoom.
Zero matches may return exactly one suggestion: drop the single chip that yields
the largest count (length/twistiness win ties ahead of surface). Nothing changes
automatically. A viewport with no recoverable matches returns `suggestion:null`.

Each summary includes canonical section `id`, legacy `uuid_id`, path/parent IDs,
title/subtitle, refs/counties/states, physical length, score/label/density, bounded
complexity, surface shares/assumption, lanes/posted limit, geometry and center.
GeoJSON geometry and `center` use **longitude,latitude**. Distance is physical
geodesic miles; `estimated_time_away_min` assumes45mph along that straight-line
distance, not a routed ETA. `estimated_drive_time_min` uses the pipeline's class
speed estimate and physical length. Clients must label both times **est.**

JSON bodies over1KB negotiate gzip through Accept-Encoding; Vary is set.

## Selected section

`GET /api/roads/<section-id>` also accepts database UUIDs, path IDs and bare
stretch IDs. A bare parent resolves to path1/section1. An existing incomplete
target returns503; it is not treated as stale or skipped in favour of a later
section. Legacy `/api/road-details` now resolves these text IDs too.

Detail adds full geometry, `display_runs:[start_m,end_m,bucket][]`,
`heatmap_segments`, `best_stretch:{start_m,end_m}`, and
`continues:{prev:{id,title,subtitle}|null,next:...}`. Distances are relative to
the selected section. Heatmap segment `coordinates` retain the existing
**latitude,longitude** Leaflet contract; the full GeoJSON is lon,lat. The ribbon
uses only stored display runs. `twisty_plus_share` is the display-run length in
steps3–5 divided by physical scored length. Attributes include lanes, posted
limit, surface/assumption and source seasonal/conditional notes. Raw pipeline
metadata and hidden hairpin counts are not served.

Stale recovery ruling: Director confirmed qitem-20261221081446-4e580ea54fa55928.
Save/Share clients retain `name` and `center=lon,lat` in links. A missing ID
returns404 with a nearest same-name/ref `hint` when both are supplied. Without
them it returns404 with `hint:null`, reason `supply_saved_name_and_center`.
No same-name match yields `no_same_name_match`. The hint does not redirect or
silently select a different road. No retired-ID history is added.

Interstate aliases are formatted as I-70; national/state routes precede county
aliases. This also fixes subtitles when serving older P3 artifacts.

## Search and coverage

`GET /api/search?q=Golden` returns `{roads, places, places_available,
road_search_mode}`. Roads group sections under `parent_stretch_id`; each group
has title, center and ordered section summaries. Query length2–200. Name/ref
exact name/ref, prefix and substring matches rank before the20-group limit.
Fuzzy matching runs only when there are no literal matches, and orders groups
by similarity before the title tie-break. The extension and required GIN
indexes (name,ref,compact-ref) enable that fallback; otherwise ILIKE remains
functional, including normalized route punctuation. Ref normalization in the
predicate runs only for route-like queries, so ordinary names can use GIN.
Search is independent of viewport filters so it can find a Relaxed section.

Places use HeiGIT Pelias `/pelias/v1/autocomplete`, the existing ORS key in an
Authorization header, and a5-second timeout. Coverage biases the focus, not a
hard exclusion, allowing the UI to explain outside-coverage destinations. Cache
keys include normalized query/coverage; TTL300s, max256. F5 clients debounce
typing by300ms and cancel obsolete requests. The server does not sleep requests
or mix different users' query streams. Missing key/quota/upstream errors retain
road results with `places_available:false`; no key or upstream error URL is
returned. Tests and JSON place samples mock Pelias; no live quota was consumed.

`GET /api/coverage` returns the stored GeoJSON FeatureCollection. Missing/empty
coverage returns503 instead of implying the entire world is covered.
It also carries `states_available` (state-filter slice 02): `true` when `state` can be
served. With the serving table that means road_browse carries `state_mask` and the census
records serving version 13 (migration 013, or a publication by 013-aware code); without it
the 010 view reads `roads.states` directly. The app hides the state filter when it's false
or absent (an older API).

## Migration and compatibility

Apply forward001–009 to a new local database and load the P3 artifact.009 catches
unavailable extension privileges/files and unavailable indexes; the API uses
ILIKE in that state. Release prep still checks Render's documented pg_trgm
support; A1 never connects to Render. Column probes and search capability checks
cache per engine for60s. Coverage focus bounds also cache60s without unioning
the coverage polygon for each search. Engine reset invalidates columns; a migration may take
up to60s to become visible without restart. No fields are selected prematurely.

Legacy schemas005/006 retain legacy order/filter/heatmap. Schema007 and008 with
NULL section fields retain P2 behavior. Legacy explicit min_step excludes
unscored rows in partially scored data; omitted min_step retains its old fallback.
No defaults change in the existing frontend caller. New API defaults to5mi.

## Verification and reproduction

- `python -m pytest backend`: ordinary tests, PostGIS tests skip when the dedicated fixture is not selected.
- `python backend/pipeline/browse_api_fixture.py --output backend/data/a1/fixture.parquet`:401 synthetic transport rows (not score calibration).
- Load fixture with current loader into own local `serpe_a1_test` on55475,
  migrations001–009 and P3 coverage. Then `python backend/pipeline/run_browse_integration.py`.
- `python backend/pipeline/run_browse_integration.py --colorado` verifies16
  flagship-road searches, exact/typo ranking and every split Interstate's
  continues/hint subtitle against the full local Colorado build. Reapply009
  after updating an older A1 fixture to add its optional compact-ref index.
- `test_browse_postgis.py` is marked `postgis`, reads DATABASE_URL and performs no
  DB writes/HTTP requests. Its guard never connects to another environment.
- `verify_browse_api.py --output-dir backend/data/a1/proof` checks fixed own
  schema5/6/7/null8, extension-absent/index-absent and full Colorado states,
  then captures all four endpoint samples and actual gzip wire bytes.
- `profile_postgis_discovery.py --database-url <own-local-url> --measure-only
  --iterations 30 --output <local.json>` measures the actual repository call
  after3 warmups. `--baseline-ref <full-trusted-sha>` loads the selected prior
  repository implementation; `--mode browse` measures the new default contract.

Local results and source boundaries are in [reports/a1-api.md](reports/a1-api.md).
Own compose/preparation scripts are retained under /private/tmp/serpe-a1-*.
All datasets/containers are isolated; no production migration/load occurred.
