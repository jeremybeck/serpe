# P2 turn-radius scoring

`core/turn_score.py` accepts one connected path in longitude/latitude order,
projects it to physical metres, resamples at 10 m, and estimates circumradius
with 30 m neighbours and a five-sample median. Config lives in
`core/score_config.py`. P3 can reuse it for sections.

The headline integrates raw bucket weights over the exact best continuous two
miles (whole path if shorter); equal windows choose the earliest. Display runs
use a centered 100 m length-weighted mode, high-step ties, then absorb short
runs into the higher neighbour (left on ties). Display smoothing cannot change
the headline or bracket. A whole path under 100 m is the minimum-run exception.
`overall_density` averages the whole path; it can exceed the best fixed-window
average when curves lie at opposite ends of a longer road. Dataset percentile
orders peak density then curvy length. FD is secondary, bounded to [1,5].

Full topology is separate from listing eligibility: unnamed service, residential,
link and track ways contribute node degree. Junctions require a shared node with
at least three distinct edges and two way memberships. Junctions within 30 m,
link transitions and events spanning two oneway way IDs exclude hairpins. The
last test is conservative: contiguous splits of one carriageway may also be
excluded. Per-way spans use retained P1 order and length proportions; a missing
way in the topology index fails the build. **Counts and the floor remain off:**
the [50-event audit](reports/hairpin-audit.md) measured 78% precision.

## Build and evaluate locally

Use a retained local PBF and a P1b surface artifact from the same source snapshot.
Outputs must be fresh paths. Large artifacts/intermediates remain ignored.

```sh
python backend/pipeline/build_junction_index.py --pbf backend/data/colorado.osm.pbf --output backend/data/colorado-junctions.sqlite
python backend/pipeline/score_roads.py --input backend/data/colorado-surface.parquet --output backend/data/colorado-scored.parquet --junction-index backend/data/colorado-junctions.sqlite
python backend/pipeline/eval_scores.py --input backend/data/colorado-scored.parquet --output-dir backend/pipeline/reports
python backend/pipeline/eval_hairpins.py --input backend/data/colorado-scored.parquet --topology-export backend/data/colorado-junctions.geojsonseq --junction-index backend/data/colorado-junctions.sqlite --output-dir backend/pipeline/reports/hairpins --labels backend/pipeline/reports/hairpin-labels.csv
python -m pytest backend
```

The topology export path is emitted in its report; the SQLite output's suffix is
replaced by `.geojsonseq`. The audit seed defaults to 722026. Preserve the
checked-in labels only with the matching scored artifact hash; a different build
requires fresh plot judgments. `--no-plots` recomputes the report from retained
labels. Geometry is © OpenStreetMap contributors, ODbL.

The [25-road calibration](reports/score-calibration.md) moves provisional Twisty
850→600; all mountain examples reach Twisty and urban examples stay Relaxed.
Prototype geometry is frozen from `72479f3`, not fetched from a moving source.
Spearman is 0.994505. [Top20](reports/score-top20.md) compares old/new ordering
under the same length and speed filters. Thresholds affect labels, not ranking.

## Serving and migration

Apply forward migrations 001–007 before loading the scored artifact. Migration
007 is nullable and preserves the old index for fallback. The loader upserts
scalars into roads and road_search and stores display runs/colored geometry in
road_details. It does not replace old datasets: P4 owns production replacement.
Render has no migration hook. The API probes column capability on each request;
missing columns or incomplete row scores retain legacy order/filter/heatmap.
With complete scores, discovery defaults to Flowing+ (`min_step=2`); Any is 1.
No live migration or database load is part of P2.

## Reproduce the schema compatibility proof

Use an isolated local PostGIS container on 55473, credentials
`serpe/serpe_dev_password`. Create `serpe_p2_legacy` with forward migrations
001–005 and `serpe_p2_scored` with 001–007. Never include the bulk-load helper
that drops indexes. `score_api_fixture.py --output-dir backend/data/p2` writes
three synthetic transport fixtures; their assigned scores deliberately reverse
legacy ranking and include hidden count 999. They are not calibration geometry.

Seed the legacy DB using loader `07d8bd4` and `api-unscored.parquet` (the current
loader requires the new migration). Seed the modern DB with the current loader
and the same unscored file. Run:

```sh
python backend/pipeline/verify_score_compatibility.py --output backend/data/p2/api-legacy-null-proof.json
```

Reload only the modern fixture with `api-scored.parquet`, then run:

```sh
python backend/pipeline/verify_score_compatibility.py --populated --output backend/data/p2/api-populated-proof.json
```

Use explicit local database URLs with the loaders. The verifier accepts no
arbitrary database target and clears inherited libpq overrides. It exercises
Flask status, load, discovery, Any and selected-road details against both real
schemas. `road-names` retains main's existing 400 in PostGIS-only mode.
