# Hairpin audit: keep counts and floor disabled

Uniform random sample: 50 of 4,473 accepted Colorado candidates, seed 722026.
All seven [geometry plot pages](hairpins/page-01.png) were inspected by the
implementer; [labels and notes](hairpin-labels.csv) are retained for independent
QA. Blue is the scored path, gray is full drivable OSM context, triangles mark
degree ≥3 junctions, and the red circle is the 30 m junction exclusion radius.

39 clear hairpins / 50 = **78% precision**, below the required 90%. Eight are
terminal turnaround/cul-de-sac loops; three are ambiguous neighbourhood or
composite loops, conservatively counted against precision. No sampled event
was relabelled solely to reach the target. This is a geometry-only judgment,
not evidence of road access, driving conditions or ground truth from imagery.

**Decision: `SHOW_HAIRPINS=False`.** Counts and the best-window floor remain
disabled in serving. Raw events/counts are retained only as pipeline evidence.
The sample demonstrates a limitation in the current 150°/120 m detector; a
future decision can address loop false positives and rerun an independent
audit before showing counts. The floor constant remains five but cannot affect
labels while the flag is off. Existing API proof uses a count of 999 to verify
that both summaries and details suppress it.

[Machine-readable report](hairpin-audit.json) includes input SHA-256, every
sample location, event and label. Pages 01–07 live in `hairpins/`.
Geometry/context: © OpenStreetMap contributors, ODbL. Source and reproduction
commands are in [SCORING.md](../SCORING.md).
