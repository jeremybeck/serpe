# Database migrations

Each `serpe-api` deploy on Render runs `cd backend && python migrate.py` first (`preDeployCommand`
in `render.yaml`). The runner applies every numbered file here that the database hasn't recorded,
in number order, once each. If a migration fails, Render stops the deploy and the previous version
keeps serving. Nothing has to be run by hand.

## Adding a migration

1. Add the next numbered file: `012_short_name.sql`, `013_…`. Three digits, then `_`, then `.sql`.
2. Write plain SQL. The runner wraps the whole file and its `schema_migrations` row in one
   transaction, so don't add `begin`/`commit`, and don't use statements that can't run inside a
   transaction (`create index concurrently`, `vacuum`).
3. Make it safe for the version already serving. The new schema goes live before the new code
   starts, and if a later file in the same deploy fails, the earlier ones stay applied while the old
   version keeps serving. Add before you remove; drop old columns in a later deploy.
4. Never edit a file once it has been deployed; it won't run again. Fix it with a new numbered file.
   The runner warns when an applied file's checksum changes.
5. Test it locally: `DATABASE_URL=<local url> python backend/migrate.py`, then run the opt-in
   tests in `backend/test_migrate.py`.

Files without a number, like `drop_road_indexes_for_bulk_load.sql`, are manual scripts for the
data-load runbooks. The runner never runs them.

## Checking what ran

- Deploy log: the pre-deploy step prints one line per migration (`applying 012_….sql`,
  `applied 012_….sql`) or `database is up to date`.
- From a trusted machine, without changing anything:
  `DATABASE_URL=<render external url> python backend/migrate.py --status`.
  It lists each file as `adopted`, `applied` (with the time) or `pending`.
- In SQL: `select version, name, applied_at, adopted from schema_migrations order by version;`

## Databases migrated by hand before this runner

001–011 were applied with `psql` before `schema_migrations` existed. On its first run the runner
checks the markers that 010 and 011 write (`road_storage_version` holds 10, `road_browse_version`
holds 11). If both are there, it records 001–011 as `adopted` without running them. An empty
database runs everything from 001. Any other state, such as some Serpe tables but no 011 marker,
stops the deploy and changes nothing, because re-running 003 or 010 on a live database is unsafe.
