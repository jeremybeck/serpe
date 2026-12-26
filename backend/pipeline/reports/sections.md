# Colorado county-section build

144,914 parent paths → **145,043 sections**, with **86 paths split**.
Longest section: **US160, Las Animas Co., CO, 84.883mi**. County boundaries
are the only proposed cuts; the25mi threshold is not a maximum section length.
No section has an unknown county. All original parent path/stretch identities
and source-way memberships are preserved; unsplit section IDs equal path IDs.
Full-build IDs and prev/next links match across two independent build runs.

All145,043 scores pass finite/bounds/window/display-run checks; section-dataset
percentiles are monotonic. Per-section surface shares/classes reproduce the
accepted P1b module from clipped source ways. Every retained cut touches a
parent display bucket1/2 run, and split sections meet the2mi minimum. Geometry
endpoints, intervals, source lengths and links conserve the parent traversal.
The [machine report](sections-validation.json) records the full-build hash.

CO46 (Golden Gate Canyon Road) subtitle is exactly
**CO-46 · Jefferson Co., CO**, preserving its original `CR 70;CO 46` ref field.
The US550 Million Dollar Highway path stays whole at22.528mi, including the
Ouray/San Juan crossing. That crossing is retained P2 bucket1 rather than the
plan's assumedTwisty+; the approved25mi no-split rule protects it. Synthetic
tests separately verify moving a bucket4 cut and suppressing an unsafe cut.

## Three shifted county-line events

| Road | Original line distance, m | Safe cut distance, m | Movement, m |
| --- | ---: | ---: | ---: |
| Buzzard Divide Road, Delta→Gunnison | 36238.995 | 36490 | +251.005 |
| Marshall Pass Road, Saguache→Chaffee | 6652.721 | 6620 | −32.721 |
| Marshall Pass Road, Chaffee→Saguache | 6655.806 | 6620 | −35.806 |

All three original events lie in Twisty+ runs and move to a boundary touching
a Relaxed/Flowing run. The two Marshall crossings are only3.085m apart and
coalesce into one final cut. **These are three real county-line events and two
distinct cut positions**, not three distinct cuts or three roads. No third
distinct moved cut exists in this build under the approved policy.

## Coverage and serving proof

The simplified Geofabrik Colorado polygon contains Denver and excludes Chicago.
The loader stores it in `coverage_areas`; the real `/api/coverage` returns it.
The existing discovery/detail API serves complete section fields and42 stored
display runs for CO46. Real schema001–005, schema001–007 and schema008 withNULL
section fields retain their existing ranking/heatmap/response behavior and
report unavailable coverage. No startup migration is required.

Own local database: serpe-postgis-p3-int73:55474/serpe_p3_colorado; completed
run30d4ec85-2c7a-45e3-bbeb-858e8dbe46c7,145,043loaded/0skipped. No mismatches in
all section/score fields between roads/search; no invalid geometry/identity or
broken next links. API proof is retained under the OpenRig slice proof directory.

Sources, constants and reproduction: [SECTIONS.md](../SECTIONS.md).
Roads © OpenStreetMap contributors, ODbL; TIGER county geography: US Census.
Builder evidence only; independent QA/review pending. Hairpin counts/floor remain
off under P2's precision gate. No production load, merge or deployment occurred.
