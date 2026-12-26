# P4 local delivery evidence — INT-74

The completed proof region is Colorado, using the dispatch-authorized fallback.
The candidate adds a resumable full-dataset replacement and an
[owner production-load runbook](../../../docs/road-browse-production-load.md).
No Render connection, production load, merge, deployment or paid-plan change was made.
Independent QA and review remain required on the candidate SHA.

## Current D1 remediation: publish-time census

QA rejected the TTL attempt below at1,390,550 synthetic roads: cold status took
4.0–4.4seconds and blocked a viewport for3.95seconds. The API no longer computes
the census at all. Loader publication writes `road_dataset_census` in its swap
transaction; status reads that singleton only, including on first call/reset.
The exact payload includes road/detail/search/routing/coverage counts, active
road run, mixed/untracked state, regions and coverage run IDs. There is no TTL.

Ordinary loads also compute the census offline. Statement triggers invalidate
it on subsequent serving writes without counting anything. Status reports
`dataset:null` with `census_refresh_required` rather than a stale run. Missing
table/row also returns unknown, with connectivity still healthy; no request
creates schema or falls back to a scan. The explicit operator census command
creates the table/triggers if needed and refreshes under writer locks.
That lock prevents a concurrent writer from leaving a valid stale census;
transaction rollback restores the previous payload and validity.

On the real145,039-row local database, SQL tracing of first/warm/reset HTTP
status requests found only `select1`, the census-table existence probe and the
singleton read: zero serving-row queries. The previous candidate fails that
guard. First request54.60ms, warm30-call p952.18ms,30engine-reset p95204.75ms.
New connections are included in reset timing. An initial stricter100ms reset
guard failed (first130.83ms/resetp95285.78ms) despite zero serving queries;
the explicit regression bounds are now1second cold/reset and100ms warm,
not product SLAs. Those initial observations are retained with the measurements.
Fresh one-worker HTTP profile: statusp953.63ms, z8p95460.69ms,
concurrency4p95595.00ms, sampled API RSS380.5MiB; gzip27,892bytes.
These are local Colorado results, not fresh West-scale proof or a Render SLA.

Updated runbook rehearsal passed28commands (including offline census setup),
all API contracts and exact backup/restore content. Restored001–005 has no census
table: status remains healthy and explicitly unknown; the read-only precheck
verifies its old run. All replacement/invalidation/cold-path/mixed-state tests
pass, including concurrent-writer exclusion. Independent delta QA/review remain
pending. The original data-build/replacement evidence and projections still apply.

## Historical TTL attempt — rejected at West scale

Independent QA passed replacement, real SIGKILL/resume, runbook and data
integrity, but blocked the original candidate because status scanned all roads
on every request. Builder reproduction read66,093 buffers from disk and spilled
a10MB sort, taking1735.5ms. This was a real public-endpoint regression.

The exact dataset census is now cached per Engine/process for60seconds, using
the same bounded-freshness approach as capability detection. Every request still
probes the connection. A lightweight coverage name/run/xmin token invalidates
the cache immediately when an atomic replacement publishes; manual/legacy edits
without a coverage update appear within60seconds. `observed_at` (Unix timestamp)
and `cache_ttl_seconds` expose that bound. Engine reset clears the cache.
Cold/expired requests still scan roads, and a process restart has a cold census;
this change limits repeated scans, not the cost of a cold inventory.

The new regression failed before the fix and now passes. It verifies no roads
query across repeated cached calls, a live connection probe even with cached
data, immediate publication invalidation, TTL refresh of mixed/untracked rows
and cache reset. All nine original PostGIS tests also pass (ten total).

On the actual145,039-row Colorado database, a30-call read-only guard recorded
zero roads queries and cached p952.89ms (asserted below100ms); the first census
was437.39ms. A fresh one-worker HTTP profile recorded status p952.61ms,
concurrency4 p95571.31ms and sampled API RSS376.7MiB. Front Range p95901.70ms
in that run is also retained: small integration tests overlapped part of the
profile on the shared container, so it is not evidence of a browse speedup.
All original raw measurements below remain unchanged. The new advisory-lock
inspection command in the runbook was executed against local PostGIS.
Final backend suite:176 passed,1 existing opt-in skip; PostGIS10 passed.
Fresh independent delta QA and review remain pending.

## Fresh regional artifact

Pinned Geofabrik 261220 Colorado (replication timestamp2026-12-20T21:21:20Z),
TIGER2024 counties SHA25604e668d3502757c837c13444730547cd967f28a2c49aeffb873d1792ab2cb97b.
144,910 connected paths became145,039 sections;86 paths split. Processing took
897.08s excluding download: merge8.07, ingest9.37, paths566.15,
topology54.56, score90.63, sections168.30s.
Artifact191,925,659bytes, SHA256
`e098262aaf7d801b0455e5bf67d2c9ec4ef64164f4cdea85dacde634a0df9216`.

Score calibration passed the frozen25-road set (Spearman0.99450549); all145,039
score invariants passed. Section checks passed conservation, reciprocal links,
county labels, safe cuts and coverage (Denver covered; Chicago outside).
There were two distinct moved cuts/three events; this retains the documented P3
calibration limitation, not fresh human validation of every road.
The full PostGIS validator found zero invalid/missing-score rows, correct4326
geometry and three Lookout Mountain Road matches.

## Durable replace and recovery effect

The old live run `0cf2a8e1-23f6-4abf-8e54-7034f54a0f17` contained145,044 roads,
details and search rows, including a deliberately obsolete geometry-hash ID.
An injected exception after73,000 committed staging rows left all old serving
content intact. Resuming the same manifest/run published145,039 rows in each
serving table, zero routing segments and one coverage area. The stale ID is gone.
Published run: `0154cd5b-7588-486f-8e65-6375f9b01fd3`.
Staging including failure/resume195.20s; publication including revalidation283.80s.
An independent reader observed128 complete old states,3 complete new states,
zero mixed states and zero errors. Snapshot reads prove atomic database visibility;
separate HTTP calls can naturally straddle a commit.

Nine real PostGIS tests also cover rollback after live writes, checksum/option
binding, changed batch size on resume, incomplete/duplicate inputs, broken links,
concurrent loaders, stale base runs, completed-run rejection and truthful empty,
mixed or untracked status. Replacement uses an advisory lock plus writer table
locks; ordinary readers remain available. The legacy fixture upsert remains.

The001–005 runbook rehearsal executed27 native CLI commands: dump/list/hash,
restore rehearsal,006–009, stage-only/inspect/publish, validate/profile,
prune/vacuum and restore into an empty recovery database. Restored application
content matched its pre-backup digest exactly. Legacy contracts worked after
rollback; coverage correctly returned503, allowing the reloaded F1 app to fall back.
Render dashboard snapshot/PITR and public site checks remain owner-only steps.

Actual local HTTP checks returned200 with content assertions for status,
coverage, viewport, search, section detail and all three legacy contracts.
Golden geocoding was cached locally. Chromium loaded this checkout's production
frontend against the published real database: nonempty roads, pan refresh,
five-step Scale, attribution and no page exceptions passed at390×844.
The canonical proof includes the screenshot and dataset/run assertion JSON.
Backend verification:176 passed/1 existing opt-in skip; PostGIS9 passed.
Frontend production build passed (2166 modules; existing chunk-size warning).

## Local resource and query measurements

PostGIS17.5/3.5.2 in a dedicated local container:1GiB memory,0.5CPU,
100connections,128MB shared_buffers,4MB work_mem,64MB maintenance_work_mem.
The full swap and after measurements had no swap allowance. Before-profile
swap usage was zero. Database runs under amd64 emulation on macOS.
The API uses native macOS Gunicorn master + one worker; its CPU is not throttled.
This compares the public Render basic-1gb and starter budgets, not an exact Render
environment or internet SLA. RSS is a50ms sampled peak, not a mathematical bound.

Each HTTP result uses3 warmups plus30 calls. Concurrency4 means80 requests
across viewport/detail/search/status, one API worker. Sizes use decimalGB.

| State | DB GB | z8 p95 ms | detail | search | status | concurrency4 p95 | API peak MiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| Before | 1.223 | 516.14 | 23.14 | 14.04 | 584.11 | 1006.86 | 377.6 |
| Immediate after | 2.468 | 696.20 | 14.87 | 7.89 | 703.81 | 1249.65 | 391.4 |
| After prune/vacuum | 1.993 | 496.07 | 15.71 | 14.95 | 805.34 | 1041.87 | 395.0 |

The maintained Front Range response contains74 roads,27,892 gzip wire bytes,
below A1's2MiB target. The selected A1 plan requires measured p95, without a
numeric query-latency pass threshold. API sampled RSS stayed below512MiB in this
one-worker test; more workers, live geocoding and full US requests are unproven.
Immediate direct DB/DTO Front Range p95 was2000.92ms during post-switch activity;
after maintenance it was577.46ms (Golden49.84ms; LA3.38ms/zero rows outside CO).
Both samples are retained; warm local variability and post-load work matter.

Peak sampled main DB allocation was2,467,458,195bytes versus1,222,667,411 before.
Whole container data volume peaked3,820,397,659bytes, including WAL and retained
walkthrough databases. It is not a clean regional footprint. Container memory
peak1,074,286,592bytes was just above the1,073,741,824 limit in the kernel's
sampled accounting; reclaim/max events occurred, but oom/oom_kill were both0.
No claim of generous memory headroom follows. Published staging was pruned and
ordinary VACUUM/ANALYZE run; run/manifest history remains. Do not budget only the
maintained size: old+staged+new/indexes, WAL, backups and margin need storage.

## US West and full US planning proxies — unbuilt

All13 Census West state snapshots were downloaded (3,602,730,486bytes),
timestamp-checked and deduplicated; merge64.2s/ingest55.9s. West has2,684,265
retained ways/593,064 names versus Colorado259,141/66,353. The West path job was
stopped after300,000 rows/876s because the remaining topology/scoring/section
work implied several hours. Its partial artifact is explicitly named
`paths-INCOMPLETE.parquet` and forbidden for serving. No West sections artifact
or load exists. Full US uses only pinned snapshot HEAD size12,341,389,968bytes.

Linear scaling uses Colorado as one observation; these are planning proxies,
not confidence intervals, guarantees or proof of fit. PBF bytes, retained ways
and name groups differ with geography and geometry complexity. Network/download
time is excluded. DecimalGB, rounded outputs:

| Proxy | Ratio | Sections | artifact GB | processing hours | baseline DB GB | replace peak DB GB |
|---|---:|---:|---:|---:|---:|---:|
| west_pbf_bytes | 9.21 | 1,335,754 | 1.77 | 2.29 | 11.26 | 22.72 |
| west_retained_ways | 10.36 | 1,502,360 | 1.99 | 2.58 | 12.66 | 25.56 |
| west_names | 8.94 | 1,296,361 | 1.72 | 2.23 | 10.93 | 22.05 |
| us_pbf_bytes | 31.55 | 4,575,713 | 6.05 | 7.86 | 38.57 | 77.84 |

The operational peak estimates exclude additional WAL/backups and free margin.
Do not scale the whole-container footprint or RAM linearly. Colorado completed
within the1GiB cap without OOM, but West/full-US compute fit remains unproven.
Current Render configured storage, coverage and private settings are unknown.
These measurements establish neither clear West impossibility nor readiness to
load production. The owner must preserve D9 coverage and validate storage/compute
against a completed candidate region before a production load.

## Reproduce and inspect

Use the runbook for operator commands. Local-only helpers:

```sh
docker compose -f backend/pipeline/p4-local.compose.yml up -d
python backend/pipeline/run_p4_integration.py
python backend/pipeline/verify_p4_runbook.py --help
python backend/pipeline/verify_p4_region_replace.py --help
python backend/pipeline/profile_p4_capacity.py --help
python -m pytest backend -m 'not postgis' -q
npm --prefix frontend run build
```

Integration deliberately resets only the fixed dedicated `serpe_p4_test` database.
Runbook helper creates fresh fixed-prefix local databases. Region-replace helper
requires the deliberately seeded full old Colorado run; it must not be rerun
blindly against the already completed replacement. Raw sources, geometry, dumps,
logs and memory samples remain ignored under `backend/data/p4/`.
Bounded [measurement JSON](p4-local-measurements.json) retains the source hashes,
commands, timings, old/new inventories, three capacity samples and projections.
Canonical slice proof additionally holds validators, HTTP summaries and map media.
Live ORS, Render endpoints, snapshots and production rollback were not exercised.
