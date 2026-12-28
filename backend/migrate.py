"""Apply pending database migrations: backend/migrations/NNN_*.sql, in order, once each.

Render runs this as serpe-api's preDeployCommand (see render.yaml). A non-zero exit stops the
deploy, so the API never starts against a schema it was not written for.

    python migrate.py            apply pending migrations (DATABASE_URL)
    python migrate.py --status   list applied and pending migrations; change nothing

What ran is recorded in the schema_migrations table: one row per file, with the file's SHA-256,
when it was recorded, and whether it was executed by this runner or adopted (see below).

Adopting a database migrated by hand
------------------------------------
Before this runner, migrations 001-011 were applied by hand with psql, and no tracking table
exists. Several of them must never run twice: 003 recreates indexes that 010 dropped, and 010
rewrites the road tables. So when schema_migrations is missing the runner inspects the database:

* no Serpe tables at all -> a fresh database: create schema_migrations and run every migration;
* the markers that 010 and 011 write (road_storage_version holds 10, road_browse_version holds
  11) and the roads table -> 001-011 are already applied: record them as adopted, without
  running them, then run only what comes after 011;
* anything else (some Serpe tables, but not the 011 marker) -> stop with an error and change
  nothing. That state needs a person to look at it; guessing could re-run a destructive file.

Only files named NNN_name.sql run. Manual scripts without a number, such as
drop_road_indexes_for_bulk_load.sql, are never touched.

Each migration runs in its own transaction together with its schema_migrations row, so a failed
migration leaves no partial schema and no record; the next deploy retries it. A session advisory
lock keeps two runners from migrating at once; a runner
that cannot get it within LOCK_WAIT_SECONDS fails without changing anything.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psycopg

MIGRATIONS_DIR = Path(__file__).resolve().parent / 'migrations'
MIGRATION_NAME = re.compile(r'^(\d{3})_.+\.sql$')
# The last migration applied by hand before this runner existed. Its markers prove 001-011 ran.
ADOPT_THROUGH = 11
# Any of these without the 011 marker means a hand-migrated database we cannot place.
SERPE_TABLES = ('pipeline_runs', 'roads', 'road_details', 'road_segments', 'road_search',
                'road_storage_version', 'road_browse', 'road_browse_version')
LOCK_KEY = 0x5E2BE_A02  # arbitrary, stable: "Serpe A02"
LOCK_WAIT_SECONDS = 300  # a stuck runner holding the lock fails this deploy instead of hanging it


class MigrationError(RuntimeError):
    """A state the runner refuses to act on. The message says what to check."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path

    @property
    def sql(self) -> str:
        return self.path.read_text(encoding='utf-8')

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()


def discover(directory: Path | None = None) -> list[Migration]:
    """Numbered migrations in order. Unnumbered .sql files are manual scripts and are skipped."""
    directory = directory or MIGRATIONS_DIR
    found: dict[int, Migration] = {}
    for path in sorted(directory.glob('*.sql')):
        match = MIGRATION_NAME.match(path.name)
        if not match:
            continue
        version = int(match.group(1))
        if version in found:
            raise MigrationError(f'two migrations share number {version:03d}: '
                                 f'{found[version].name} and {path.name}')
        found[version] = Migration(version, path.name, path)
    return [found[v] for v in sorted(found)]


def connection_url(url: str) -> str:
    """Accept the SQLAlchemy spellings used elsewhere in the backend."""
    for prefix in ('postgresql+psycopg://', 'postgres://'):
        if url.startswith(prefix):
            return 'postgresql://' + url[len(prefix):]
    return url


def _table_exists(conn, name: str) -> bool:
    return conn.execute('select to_regclass(%s) is not null', (f'public.{name}',)).fetchone()[0]


def _holds(conn, table: str, version: int) -> bool:
    return _table_exists(conn, table) and conn.execute(
        f'select exists(select 1 from {table} where version=%s)', (version,)).fetchone()[0]


def classify(conn) -> str:
    """'tracked', 'fresh' or 'adopt'. Raises MigrationError for a state it cannot place."""
    if _table_exists(conn, 'schema_migrations'):
        return 'tracked'
    present = [t for t in SERPE_TABLES if _table_exists(conn, t)]
    if not present:
        return 'fresh'
    if _table_exists(conn, 'roads') and _holds(conn, 'road_storage_version', 10) \
            and _holds(conn, 'road_browse_version', ADOPT_THROUGH):
        return 'adopt'
    raise MigrationError(
        'This database has Serpe tables (' + ', '.join(present) + ') but no schema_migrations '
        f'table and no proof that migrations 001-{ADOPT_THROUGH:03d} ran (road_storage_version=10 '
        f'and road_browse_version={ADOPT_THROUGH}). Nothing was changed. Apply the missing hand '
        'migrations as docs/road-browse-production-load.md describes (006-011), then deploy again.')


CREATE_TABLE = '''create table schema_migrations(
  version integer primary key,
  name text not null,
  checksum text not null,
  applied_at timestamptz not null default now(),
  adopted boolean not null default false)'''


def _lock(conn, wait_seconds: float, log) -> None:
    deadline = time.monotonic() + wait_seconds
    waiting = False
    while not conn.execute('select pg_try_advisory_lock(%s)', (LOCK_KEY,)).fetchone()[0]:
        if time.monotonic() >= deadline:
            raise MigrationError(f'another migration runner held the lock for {wait_seconds:g}s; '
                                 'nothing was changed. Check for a stuck deploy, then deploy again.')
        if not waiting:
            log('waiting for another migration runner to finish ...')
            waiting = True
        time.sleep(1)


def migrate(conn, migrations: list[Migration], log=print,
            lock_wait: float = LOCK_WAIT_SECONDS) -> list[Migration]:
    """Apply what is pending. Returns the migrations executed (adopted ones are not executed)."""
    _lock(conn, lock_wait, log)
    try:
        state = classify(conn)
        if state != 'tracked':
            with conn.transaction():
                conn.execute(CREATE_TABLE)
                if state == 'adopt':
                    adopted = [m for m in migrations if m.version <= ADOPT_THROUGH]
                    for m in adopted:
                        conn.execute('insert into schema_migrations(version,name,checksum,adopted) '
                                     'values(%s,%s,%s,true)', (m.version, m.name, m.checksum))
                    log(f'adopted {len(adopted)} hand-applied migrations '
                        f'(001-{ADOPT_THROUGH:03d}) without running them')
                else:
                    log('fresh database: created schema_migrations')
        applied = {row[0]: row for row in
                   conn.execute('select version,name,checksum from schema_migrations')}
        on_disk = {m.version for m in migrations}
        for version, name, _ in applied.values():
            if version not in on_disk:
                log(f'warning: {name} is recorded as applied but its file is gone')
        for m in migrations:
            if m.version in applied and applied[m.version][2] != m.checksum:
                log(f'warning: {m.name} changed after it was applied; it will not run again. '
                    'Put schema changes in a new numbered file.')
        pending = [m for m in migrations if m.version not in applied]
        if pending and max(applied, default=0) > pending[0].version:
            log(f'warning: {pending[0].name} is numbered below migrations already applied; '
                'running it now')
        for m in pending:
            log(f'applying {m.name} ...')
            with conn.transaction():
                conn.execute(m.sql)
                conn.execute('insert into schema_migrations(version,name,checksum) values(%s,%s,%s)',
                             (m.version, m.name, m.checksum))
            log(f'applied {m.name}')
        if not pending:
            log('database is up to date')
        return pending
    finally:
        conn.execute('select pg_advisory_unlock(%s)', (LOCK_KEY,))


def status(conn, migrations: list[Migration], log=print) -> None:
    applied = {}
    state = classify(conn)  # raises for a database the next deploy would refuse
    if state == 'tracked':
        applied = {row[0]: row for row in conn.execute(
            'select version,name,applied_at,adopted from schema_migrations order by version')}
    elif state == 'adopt':
        log(f'no schema_migrations table yet: the next deploy adopts 001-{ADOPT_THROUGH:03d} '
            'without running them, then applies anything after')
    else:
        log('no schema_migrations table yet: an empty database; the next deploy runs every migration')
    for m in migrations:
        row = applied.get(m.version)
        if row is None:
            will_adopt = state == 'adopt' and m.version <= ADOPT_THROUGH
            log(f'{"to adopt" if will_adopt else "pending "} {m.name}')
        else:
            how = 'adopted ' if row[3] else 'applied '
            log(f'{how} {m.name}  {row[2]:%Y-%m-%d %H:%M:%S %Z}')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--status', action='store_true', help='list applied and pending; change nothing')
    parser.add_argument('--database-url', default=os.environ.get('DATABASE_URL'),
                        help='defaults to $DATABASE_URL')
    args = parser.parse_args(argv)
    if not args.database_url:
        print('migrate: DATABASE_URL is not set', file=sys.stderr)
        return 2
    try:
        migrations = discover()
        # autocommit: each migration opens its own transaction; nothing is left idle-in-transaction.
        with psycopg.connect(connection_url(args.database_url), autocommit=True) as conn:
            if args.status:
                status(conn, migrations)
            else:
                migrate(conn, migrations)
    except MigrationError as error:
        print(f'migrate: {error}', file=sys.stderr)
        return 1
    except psycopg.Error as error:
        print(f'migrate: failed: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
