# Search relevance remediation

Independent QA found that c5c5f38 returned the intended road for only3 of16
flagship queries in trigram mode, despite ILIKE returning16/16. Broad fuzzy
matches were alphabetically limited to20 groups before relevance was considered.
The new full-Colorado regression reproduced13 recall failures plus the exact-
first assertion failure before the change.

Literal results now rank exact name/ref, prefix and substring before the limit.
Only an empty literal set invokes fuzzy search, ordered by group similarity
descending. Fuzzy matches cannot displace an actual name/ref substring. Trigram
GIN still accelerates literal search. An optional compact-ref GIN supports route
punctuation normalization; ordinary name queries no longer OR that unindexed
expression into their predicate. ILIKE remains the fallback when capabilities
are missing. All16 targets now appear, as do all16 in ILIKE mode; exact Lookout
comes first and a misspelt Lookout query still resolves by relevance.

Three adjacent fixes: selected/continues/stale-hint subtitles use one formatter;
coverage focus bounds cache60s without per-request geometry union; identity
lookup uses indexed roads UUID/stable/path/stretch keys and road_search's
existing road_id primary key. UUID parsing happens before casting parameters,
so legacy details retain indexed UUID lookups on the live pre-section schema.
No column-side `id::text` cast or full-table identity OR remains.

## Own local before/after observations

145,043-section Colorado DB, same final indexes, previous candidate source
c5c5f38 versus remediation. Three warmups +20 calls, nearest-rank p95; DB/DTO
timing only, no production claim. Full per-query ranks/timings are retained in
the slice proof's remediation-profile.json; initial measurements are not erased.

| Call | Before p95,ms | After p95,ms |
| --- | ---: | ---: |
| Trail Ridge Road search | 102.27 | 3.80 |
| Lookout Mountain Road search | 67.45 | 2.93 |
| US550 search | 39.77 | 3.70 |
| Selected section detail | 121.85 | 3.27 |
| Legacy UUID detail | 56.33 | 2.54 |

Stable-ID resolution alone:0.424ms p95. EXPLAIN observes roads_pkey for UUID
and roads_stable_id_key for text identity. These are local measurements on the
same emulated PostGIS container, not service-level promises.

Full-build tests cover16 named queries plus exact/typo search and every split
Interstate's neighbour/hint format. Existing browse/legacy/schema/payload proofs
are rechecked; original QA FAIL remains in the durable history. Replacement
candidate requires fresh independent QA and independent review before release.
No merge, deployment, live provider or Render access is part of remediation.
