# A1 local API evidence

Search/detail remediation after independent QA is recorded separately in
[a1-search-remediation.md](a1-search-remediation.md); initial timings below are
retained as history, while checked endpoint samples reflect the replacement.

Colorado:145,043 P3 sections, source artifact SHA-256
`d3044735e1f7416a97d393c11815d620204a015e52b2d058b75a6545db26ffa5`.
Own local PostGIS on55475, container serpe-postgis-a1-int74, volume
serpe-a1-int74_data; run39876054-9827-4d7a-ae0d-132911bb454f.

Front Range bbox **[-106.4,38.5,-104,41.1]**, zoom8, default filters:
**74 sections,123,985 uncompressed bytes,27,896 actual negotiated gzip bytes**
(limit2,097,152). The response includes the complete count. [Real endpoint
samples](a1-samples/roads-sample.json) are checked in beside this report;
detail/search/coverage samples use the same build. Place results are explicitly
mock Pelias responses; roads and geometry are real Colorado data.

## Warm p95 (milliseconds)

Same isolated full database,3 warmups +30 measured calls, nearest-rank p95.
Before uses exact P3 ccf5557 code; after uses A1. Legacy comparisons request
1000 roads, no length/speed minimum. Measurements include DB query and DTO
construction, exclude HTTP/gzip, and do not predict Render or phone latency.
Final runs were sequential without concurrent API checks; initial exploratory
runs are retained locally. Small timing differences remain subject to noise.

| Region | Legacy before | Legacy after | New browse defaults | New rows |
| --- | ---: | ---: | ---: | ---: |
| Golden25km | 117.87 | 112.29 | 23.63 | 17 |
| LA25km (outside loaded data) | 4.83 | 2.34 | 4.49 | 0 |
| Front Range z8 | 155.53 | 150.74 | 100.19 | 74 |

New browse does different work (count + filtered/coarsened results); its timing
is not a like-for-like speedup over the1000-row legacy request.

## Compatibility and behavior

Actual Flask proof passes legacy status/load/discovery/details against schemas
005,006,007,008 withNULL section fields; the new GET API returns structured503
on those unavailable states. Current sections serve viewport/detail/search/
coverage. Extension-absent and index-absent databases both use working grouped
ILIKE search.009 also succeeds under a restricted role lacking extension
privilege. No Render connection was made; extension support there remains a
release-prep documentation check.

Mocked tests cover validation/defaults, gzip negotiation, TTL/reset capability
cache, SQL identity/ranking contracts, interstate formatting and Pelias cache/
bias/rate limit. Real PostGIS tests cover filters/sorts/live count, z7 top150,
empty suggestion, canonical/parent/legacy IDs, stale hints, continues, grouped
search, coverage and partial-score exclusion. An added regression distinguishes
an existing unscored target (503) from a stale ID (404); bare parents cannot
skip an incomplete first section. Hairpin counts/floor remain hidden.

Reproduction and field contracts: [BROWSE_API.md](../BROWSE_API.md). Builder
evidence only; independent QA/review pending. Geometry © OpenStreetMap
contributors, ODbL; county geography US Census, coverage supplied by Geofabrik.
