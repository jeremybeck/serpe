# Connected-stretch pipeline (P1 / INT-70)

P1b adds conservative surface columns via migration 006; see [surface policy
and evaluation](SURFACE.md). Apply forward migrations before loading new paths.
P2 adds turn-radius scores and stored display runs via migration 007; see
[scoring, calibration, audit and compatibility proof](SCORING.md).
P3 adds county sections and coverage via migration008; see [section policy,
sources and reproduction](SECTIONS.md). Current loader requires001–008.
A1 adds the section browse API and optional trigram migration009; see
[API contract, compatibility and local verification](BROWSE_API.md).
P4 adds explicit atomic dataset replacement and the owner-operated
[production load runbook](../../docs/road-browse-production-load.md). Default
upserts remain available for local fixtures; new production section datasets
must use `--replace`, never an incremental upsert over old identities.

Regenerate the input with `osmium_ingest.sh`: exports now include original way
IDs (`--add-unique-id=type_id`) and OSM node IDs (`--attributes=way_nodes`).
The defaults keep motorway, trunk, primary, secondary, tertiary, residential,
and unclassified. Tracks and private-access ways are excluded by both ingest
and builder. Unnamed ways with no ref are still skipped.

```sh
backend/pipeline/osmium_ingest.sh --input /path/to/colorado.osm.pbf --output-dir backend/data/colorado
python backend/pipeline/build_precomputed_roads.py --input backend/data/colorado/roads.geojsonseq --output backend/data/colorado.parquet --region CO
```

The SQLite stage remains disk-backed and only one normalized-name group is held
in memory. Name normalization is Unicode NFKC, casefolding, and collapsed
whitespace, with ref as fallback; spelling abbreviations are not inferred.
Shared **OSM node IDs** define connected stretches, ignoring highway class.
Geometric crossings alone do not connect roads.

Paths merge whole ways only through shared endpoint node IDs of degree two.
Interior shared nodes connect the parent stretch without splitting the
through-way. Coincident coordinates, geometric overlaps, or moving a vertex
do not affect path membership. Contributor IDs and raw-tag lengths are carried
from those traversed ways, rather than inferred from spatial intersections.
Cycles are retained as closed LineStrings. Zero-length ways remain in the
node graph and ID/provenance lists, including connectors whose distinct nodes
currently share coordinates. They have zero aggregate attribute weight.
A wholly zero-length path cannot produce a valid road row: it is explicitly
reported with its logical path/stretch IDs and source way IDs, rather than
emitting invalid geometry. Its topology still participates in the parent
component; positive-length paths retain their IDs when a connector moves.

A stretch can own multiple LineString path rows (Director amendment,
2026-12-20). `stretch_id` hashes the normalized name and sorted component way
IDs. `path_id` hashes the same name and sorted contributing path way IDs.
A single-path stretch has identical IDs. Paths are ordered by descending length,
then lowest contributing way ID, with the ID as a final deterministic tiebreak.
The builder checks ID uniqueness within each stretch and length conservation
within one metre. It fails rather than silently dropping a path. No short spur
filtering is applied. IDs survive vertex edits when the way membership and
connectivity remain unchanged; renames, OSM way splits/merges and connectivity
changes can change identity.

Typed fields include ref, dominant highway (length-weighted), way IDs, lane
bounds, maxspeed in mph (length-weighted over known numeric speeds), parent ID,
and path index/count. Numeric speeds without a unit are interpreted as km/h;
`mph`, `km/h`, and `kph` are accepted. Non-numeric speed rules stay raw rather
than being guessed. `properties.way_attributes` retains per-way surface,
tracktype, smoothness, lanes, maxspeed, ref, highway, seasonal and conditional
tags with length/share; highway class length shares are retained separately.
The center is the geometry centroid. Existing FD/curvature calculations remain.

Apply migrations 001–008 to a **local** database before using the current loader. Then:

```sh
DATABASE_URL=postgresql://serpe:serpe_dev_password@localhost:55470/serpe python backend/pipeline/load_roads_to_postgis.py --input backend/data/colorado.parquet --region CO
DATABASE_URL=postgresql://serpe:serpe_dev_password@localhost:55470/serpe python backend/pipeline/validate_postgis_roads.py
```

The loader uses section_id (future P3), path_id, stretch_id or an explicit
stable_id from the artifact, in that order. It never invents a geometry hash.
Old artifacts without identity must be rebuilt. Multipart rows fail loudly;
every path must already be a LineString. The serving table receives the same
identity and typed attributes as roads; raw attributes remain in roads.properties.

Migration 005 adds nullable columns for existing rows; it does not backfill or
replace the old dataset. Mixing a newly identified artifact with an old geometry
hash dataset leaves old rows behind under the existing upsert-only loader.
Use P4's run-scoped replacement for a complete, scored section artifact with
matching coverage. It stages durably, validates, and publishes roads, details,
search, coverage and run status in one transaction. `--stage-only` leaves the
old data live; `--resume-run <uuid>` requires identical input/options and the
same base dataset. See the runbook for backup, inspection, recovery and pruning.
Do not load a P1 artifact into a live database as an incremental refresh.
Merge/deployment and production data changes remain owner-controlled.
