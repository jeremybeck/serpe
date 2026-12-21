# County sections and coverage (P3)

Sections nest under P1 **paths**, retaining `stretch_id`/`path_id`. Unsplit paths
keep their existing identity. Splits use `<path_id>-<county FIPS>`; a repeated
dominant county receives `-2`, `-3`, etc. Links stay inside the path in traversal
order. County arrays contain FIPS codes; state arrays contain postal codes.

`core/section_config.py` names the policy: never split below25 physical miles;
otherwise propose county-line cuts, move to the nearest bucket1/2 display run
within two miles (earliest wins ties), suppress when none exists, and merge
sections below2 miles. A short interior section joins its longer neighbour
(left wins ties). Removing a boundary never creates a cut inside a twisty run.
County assignment after movement uses majority length, with lowest FIPS on ties.
Subtitle uses a national/state route ahead of county aliases; original refs are
retained, e.g. `CR 70;CO 46` displays `CO-46 · Jefferson Co., CO`.

TIGER overlay measures each path in P2's physical tangent plane. Retraced paths
are overlaid one segment at a time so repeated traversals retain their distance.
Source-way boundaries are mapped from the original Mercator lengths to this
physical measure. Tags and clipped lengths are passed to the existing P1b surface
classifier (tertiary prior, rule5 and inheritance remain off). Zero-length
connectors retain provenance. Source-boundary roundoff below1e-7m is snapped.
P2's scorer then recomputes density, bracket, label, hidden events, display runs
and **section-dataset** percentile. The P2 scorer accepts section identity as its
ranking key; there is no fork of scoring/surface rules. Split paths also recompute
legacy FD/curvature metrics; unsplit paths retain those secondary values.

## Public source inputs

Downloaded2026-12-21, raw files ignored:

| Input | Pinned URL | SHA-256 |
| --- | --- | --- |
| TIGER2024 full-resolution counties | https://www2.census.gov/geo/tiger/TIGER2024/COUNTY/tl_2024_us_county.zip | 04e668d3502757c837c13444730547cd967f28a2c49aeffb873d1792ab2cb97b |
| Geofabrik Colorado poly | https://download.geofabrik.de/north-america/us/colorado.poly | c4c84e42a59d2322b4f711a6da3426c0763f918543e53520cd8ae85f3d032f76 |

TIGER is US Census public geography. Road/coverage sources are © OpenStreetMap
contributors, ODbL; Geofabrik supplies the extract polygon. The `.poly` URL can
change, so reproduce against the recorded hash or explicitly record a new build.

## Reproduce

Use a P2 scored artifact and the matching full drivable junction index. Outputs
must use a fresh basename, preserving earlier evidence.

```sh
python backend/pipeline/build_sections.py --input backend/data/p2/colorado-scored.parquet --output backend/data/p3/colorado-sections.parquet --counties backend/data/p3/tl_2024_us_county.zip --poly backend/data/p3/colorado.poly --junction-index backend/data/p2/colorado-junctions.sqlite
python backend/pipeline/eval_sections.py --input backend/data/p3/colorado-sections.parquet --parents backend/data/p2/colorado-scored.parquet --build-report backend/data/p3/colorado-sections.report.json --counties backend/data/p3/tl_2024_us_county.zip --coverage backend/data/p3/coverage.geojson --output backend/pipeline/reports/sections-validation.json
python -m pytest backend/test_sections.py
```

The report covers all-path conservation, IDs/links, safe cuts, minimums, source
way membership, surface reclassification, valid P2 scores/display runs, CO46,
US550 and Denver/Chicago coverage. `coverage.geojson` is simplified at0.001°
with topology preserved. Local final artifacts and full command evidence are
linked from the OpenRig P3 slice proof.

## Storage and compatibility

Apply forward migrations001–008 to an isolated local PostGIS database. The loader
accepts `--coverage backend/data/p3/coverage.geojson` with the section Parquet;
it writes `coverage_areas` and ties it to the run. Each road stable_id is its
section_id. Nullable fields preserve old rows. Default loading is upsert-only;
P4's explicit `--replace` mode publishes a complete scored section dataset
atomically. Follow the [owner runbook](../../docs/road-browse-production-load.md);
do not mix sections into an old production dataset with the default upsert.

Discovery/details probe both tables before selecting section columns. Missing
008 and NULL/incomplete section fields retain today's response shape; P2's
independent legacy-score fallback remains intact. Complete section fields are
additive. `/api/coverage` returns a FeatureCollection with `available:false` when
the table is missing/empty or PostGIS is disabled; populated coverage is served
from PostGIS, requiring no Render-side artifact file. No migration is run by
API startup, and Render has no migration hook.

`verify_section_compatibility.py --output <local.json>` exercises Flask against
fixed isolated databases onlocalhost55474: schema001–005, schema001–007,
schema008 withNULL section fields, then a full section build. It expects P2's
three transport fixture rows in the first three (old loader07d8bd4 for001–005,
P2 loader613ab6d for007; current loader for008). It verifies legacy/scored order,
heatmaps, optional fields, actual CO46 detail and Denver/Chicago coverage.

## Observed limits

The three shifted county-line events in Colorado coalesce to **two distinct
final cut positions**: Buzzard Divide, and two Marshall Pass crossings only3m
apart. Reports retain all three events and do not claim three distinct cuts.
The actual Red Mountain TIGER crossing is retained P2 display bucket1, contrary
to the plan's Twisty+ assumption. Its22.53mi path remains whole under25mi; no
special-case geography or score override is used. Synthetic tests prove both
movement out of bucket4 and suppression in an uninterrupted twisty run.

Hairpin counts/floor remain disabled under P2's failed precision gate. Local
Colorado evidence is not a production data refresh or nationwide coverage proof.
