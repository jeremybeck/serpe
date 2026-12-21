# Surface classification (P1b)

`core/surface.py` classifies source ways and summarizes their projected lengths
per P1 path, reusable for P3 sections. Columns are `surface_class`, `paved_share`,
`unpaved_share`, `unknown_share`, and `surface_assumed` on both `roads` and
`road_search` (migration 006).

First match wins: recognized paved `surface` (including `concrete:*`) is paved;
any other nonempty surface is unpaved. Tracktype grade2–5 and poor smoothness
are unpaved. Grade1 is not paved evidence. Untagged motorway, trunk, primary and
secondary, including their `_link` classes, are assumed paved. Untagged tertiary,
unclassified and residential remain unknown. The report breaks down hidden km
and share by highway class, including residential separately.
`TERTIARY_PRIOR_PAVED = False` records the
Director's tertiary tripwire ruling; do not enable it without a policy decision.

The optional corroboration and inheritance rules ship disabled. Colorado's
leave-one-source-way-out checks failed the 5% dirt leakage limit, including after
removing lanes/speed corroboration. `reports/colorado-surface.json` records each
highway and combined results, denominators, paved length lost to unknown, and
selected policy. `lit` is preserved in raw attributes for future evaluation.
These are hold-out results, not estimates of live-app dirt leakage.

Shares sum to one. All-paved, all-unpaved and all-unknown paths have the matching
class. A partly paved path is `mostly_paved` only when unpaved length is strictly
below 10% and unknown length strictly below 20%; all other combinations are
`mixed`. Zero-length connectors retain provenance without weight or an assumed
vote. Inheritance, when enabled for evaluation, uses one pass from known length
at least 80% paved, without recursive amplification.

The future Paved-only SQL predicate is:

```sql
surface_class in ('paved', 'mostly_paved')
and unpaved_share < 0.10
and unknown_share < 0.20
```

This slice adds data, not UI/filter behavior or API response fields. Migration
006 gives existing rows conservative unknown defaults. The loader recomputes
surface columns from P1 source provenance and preserves strict path IDs.
Missing/legacy source records remain unknown. Apply forward migrations before
using the new loader. P4 owns live dataset replacement; do not mix legacy
identity-free rows into the new dataset or alter Render during this work.

Reproduce from a fresh Colorado P1b build:

```sh
python backend/pipeline/eval_surface.py --input backend/data/p1b/colorado-surface-major-prior.parquet --output backend/pipeline/reports/colorado-surface.json
python -m pytest backend/test_surface.py
```

Evaluation masks only the target way's surface tag (all its parts in the path),
preserving neighbours. Rule 5 is evaluated broad, then without lanes/speed.
Inheritance is separately evaluated with the selected rule-5 mode. Every highway
and the combined sample must meet 5%; failing optional additions remain off.
A no-upgrade sample has no leakage denominator. The evaluator exits nonzero for
a named-road failure or a configured policy inconsistent with the gate result.
The historical masked-tertiary prior is reported with selection bias, not gated.
Lengths follow P1's EPSG:3857 projected metres, not geodesic kilometres.

The named fixture preserves real source IDs/tags/lengths and distinguishes
Golden's Lookout Mountain from its disconnected unpaved namesake. CO-72 checks
cover its named mainline, not dirt side streets carrying an OSM ref alias (the
report exposes those aliases). Rollins Pass source ways are tracks, excluded
upstream and never shown as paved. Cottonwood retains mixed western and paved
eastern paths. Source data: OpenStreetMap contributors, ODbL 1.0; input content
hashes are recorded with the report and fixture.
