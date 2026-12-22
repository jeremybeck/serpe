# P4b Colorado checkpoint — full US remains pending

This is measured local Colorado evidence, not a production or full-US estimate.
No Render connection, merge or deployment occurred. Full-US build/rehearsal,
representative backup recovery and independent QA/review are not complete.

Strict scope uses the original global percentile and physical scored length.
144,910 input paths → 37,814 kept paths → 37,943 county sections. Residential:
8,303 kept / 107,096 dropped; every other included highway class is retained.
No retained residential section is below score50 or0.5physicalmi. 52,963 excluded
sections score>=50 but fail the length condition. The sole excluded >=25mi path
was actually sectioned/rescored for this audit; it remains one section below50.
Reference Parquet SHA256: a8ed126ed363e6c288d22d09695186b86c5113bea6c98c0b20ed2b7979e7a685.
Final sections SHA256: d6a7c97f3e1a46b85cafa32cecdcfec573f415789c23d7f6109ca32e0efc49d7.

The practice started with001–005 and400synthetic legacy roads, backed up and
restored exact table contents, migrated006–010, delete-first loaded Colorado,
passed HTTP status/browse/detail/search/coverage, then restored and exercised
legacy Load Roads/discovery/detail with the new API correctly unavailable.

| Measurement | Result |
| --- | --- |
| Final DB, including required length/surface indexes |264,602,127bytes|
| Peak entire capped filesystem, including prior checkpoint DBs/WAL/temp |1,592,643,584bytes|
| TRUNCATE through passing HTTP post-checks |85.324s|
| Loader destructive window through publication |72.804s|
|400-row backup restore rehearsal |1.721s|
|400-row rollback restore |1.899s|
| Warm HTTP p95,30calls: browse/detail/search/status |98.507/67.112/22.466/9.291ms|
|4concurrent requests p95,80requests |202.385ms|
| API peak RSS, master plus one worker |391,102,464bytes|
| Front Range z8 gzip payload / roads |27,905bytes /74|

The hard cap is a dedicated25,000,000,000-byte ext4 disk image in Docker's Linux
VM. Formatted filesystem size is24,427,294,720bytes. DB caps:1GiB memory,
1GiB memory+swap (no swap),0.5CPU; unprivileged PostGIS17/3.5 container under amd64
emulation. Privileged helper only attaches the dedicated loop image. Sampling:
71whole-PGDATA du/df samples, maximum gap1.890s, covering pg_wal/temp. All prior
checkpoint databases contribute to this conservative peak; full-US rehearsal
still needs a fresh practice environment and representative legacy source.

An initial010 omitted A1's length/surface indexes: browse p95 was993ms. EXPLAIN
showed excessive heap filtering; restoring the indexes reduced count/row SQL
to about11.5ms. The indexed measurements above supersede that experiment.
No query-contract workaround or unproven self-join rewrite was retained.

Checks:187ordinary tests pass,1skip;12existing P4 PostGIS checks pass on010;
3new P4b integration checks pass, including exact pre/post010HTTP comparisons,
missing/corrupt backup and D9 rejection, nullable integer COPY, mid-copy failure,
restart-from-TRUNCATE and census/indexed publication. Full raw JSON and disk
samples are in canonical slice15 proof/colorado-checkpoint/; generated OSM and
Parquet remain outside Git. Runbook section8 describes pending production gates.
