"""A02: the deploy-time migration runner (backend/migrate.py).

Discovery tests run everywhere. The PostGIS tests are opt-in: they create and drop their own
databases on a disposable server named by SERPE_MIGRATE_TEST_URL (an admin URL to its `postgres`
database), for example the isolated container in docs/render-deployment.md's "Migrations" section:

    SERPE_MIGRATE_TEST_URL=postgresql://serpe:serpe_a02_test@127.0.0.1:55490/postgres \
      python -m pytest backend/test_migrate.py
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import migrate

REAL = migrate.discover()
HAND = [m for m in REAL if m.version <= migrate.ADOPT_THROUGH]  # what production ran by psql
ADMIN_URL = os.environ.get('SERPE_MIGRATE_TEST_URL')


def test_discovers_numbered_migrations_in_order_and_skips_manual_scripts():
    names = [m.name for m in REAL]
    assert names == sorted(names) and len(HAND) == 11 and names[0] == '001_enable_postgis.sql'
    assert [m.version for m in REAL] == sorted(m.version for m in REAL)
    assert 'drop_road_indexes_for_bulk_load.sql' not in names
    assert (migrate.MIGRATIONS_DIR / 'drop_road_indexes_for_bulk_load.sql').exists()
    assert all(m.name[:3].isdigit() for m in REAL)


def test_duplicate_numbers_are_refused(tmp_path):
    (tmp_path / '001_a.sql').write_text('select 1;')
    (tmp_path / '001_b.sql').write_text('select 1;')
    with pytest.raises(migrate.MigrationError, match='share number 001'):
        migrate.discover(tmp_path)


def test_sqlalchemy_urls_are_accepted():
    assert migrate.connection_url('postgresql+psycopg://u@h/d') == 'postgresql://u@h/d'
    assert migrate.connection_url('postgres://u@h/d') == 'postgresql://u@h/d'
    assert migrate.connection_url('postgresql://u@h/d') == 'postgresql://u@h/d'


def test_render_runs_the_runner_before_each_api_deploy():
    render = (Path(__file__).resolve().parents[1] / 'render.yaml').read_text()
    api = render.split('- type: web')[1]
    assert 'name: serpe-api' in api
    assert 'preDeployCommand: cd backend && python migrate.py' in api


# --- PostGIS ---------------------------------------------------------------------------------

postgis = pytest.mark.skipif(not ADMIN_URL, reason='set SERPE_MIGRATE_TEST_URL to a disposable PostGIS server')
psycopg = pytest.importorskip('psycopg')

DDL_LOG = '''
create table ddl_log(id serial primary key, tag text, object text);
create function log_ddl() returns event_trigger language plpgsql as $$
declare r record;
begin
  for r in select * from pg_event_trigger_ddl_commands() loop
    insert into ddl_log(tag, object) values (r.command_tag, r.object_identity);
  end loop;
end $$;
create event trigger log_ddl on ddl_command_end execute function log_ddl();
'''


@pytest.fixture
def database(request):
    """A brand-new empty database (no extensions) on the test server; dropped afterwards."""
    name = 'serpe_migrate_' + request.node.name.split('[')[0][5:40].lower()
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f'drop database if exists {name} with (force)')
        admin.execute(f'create database {name}')
    url = ADMIN_URL.rsplit('/', 1)[0] + '/' + name
    with psycopg.connect(url, autocommit=True) as conn:
        yield url, conn
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f'drop database if exists {name} with (force)')


def hand_apply(conn, migrations):
    """What the owner did before A02: psql -f each file, no tracking table."""
    for m in migrations:
        conn.execute(m.sql)


def rows(conn):
    return conn.execute('select version, name, checksum, adopted from schema_migrations order by version').fetchall()


def exists(conn, name):
    return conn.execute('select to_regclass(%s) is not null', (name,)).fetchone()[0]


def with_extra(tmp_path, sql):
    for m in REAL:
        shutil.copy(m.path, tmp_path / m.name)
    (tmp_path / 'drop_road_indexes_for_bulk_load.sql').write_text('select 1/0;')  # must never run
    (tmp_path / '999_probe.sql').write_text(sql)
    return migrate.discover(tmp_path)


@postgis
def test_fresh_database_runs_every_migration_once(database):
    _, conn = database
    executed = migrate.migrate(conn, REAL, log=lambda _: None)
    assert [m.name for m in executed] == [m.name for m in REAL]
    assert [(v, n, c, a) for v, n, c, a in rows(conn)] == [(m.version, m.name, m.checksum, False) for m in REAL]
    # The end state of the hand-run chain: 010's view, 011's serving table and both markers.
    assert conn.execute("select relkind from pg_class where relname='road_search'").fetchone()[0] == 'v'
    assert exists(conn, 'road_browse') and exists(conn, 'roads')
    assert conn.execute('select version from road_browse_version order by 1').fetchall() == [(11,), (13,)]
    assert not exists(conn, 'roads_score_idx')  # created by 003, dropped by 010


@postgis
def test_already_current_database_runs_nothing(database):
    _, conn = database
    migrate.migrate(conn, REAL, log=lambda _: None)
    before = rows(conn)
    conn.execute(DDL_LOG)
    messages = []
    assert migrate.migrate(conn, REAL, log=messages.append) == []
    assert rows(conn) == before
    assert conn.execute('select tag, object from ddl_log').fetchall() == []
    assert messages == ['database is up to date']


@postgis
def test_hand_migrated_001_to_011_is_adopted_not_rerun(database, tmp_path):
    _, conn = database
    hand_apply(conn, HAND)  # production today: 001-011 applied by psql, no schema_migrations
    preview = []
    migrate.status(conn, REAL, log=preview.append)
    assert 'the next deploy adopts 001-011' in preview[0] and preview[1] == 'to adopt 001_enable_postgis.sql'
    conn.execute("insert into pipeline_runs(source_name, highway_classes, pipeline_version, status) values ('prod-like', '{secondary}', 'p4b', 'succeeded')")
    conn.execute(DDL_LOG)
    migrations = with_extra(tmp_path, 'create table probe_999(id int);')
    messages = []
    executed = migrate.migrate(conn, migrations, log=messages.append)
    assert [m.name for m in executed] == [m.name for m in migrations if m.version > 11]
    assert executed[-1].name == '999_probe.sql'
    assert rows(conn) == [(m.version, m.name, m.checksum, m.version <= 11) for m in migrations]
    # The only DDL was the tracking table and the files after 011. Re-running 003 would have
    # recreated roads_score_idx (010 dropped it); re-running 002/010 would have logged their DDL.
    logged = conn.execute('select tag, object from ddl_log order by id').fetchall()
    assert logged[:2] == [('CREATE TABLE', 'public.schema_migrations'), ('CREATE INDEX', 'public.schema_migrations_pkey')]
    after_011 = ('public.users', 'public.user_sessions', 'public.saved_roads',  # 012
                 'public.road_browse', 'public.serpe_state_',  # 013 rebuilds road_browse with state_mask
                 'public.probe_999')
    assert all(obj.startswith(after_011) for _, obj in logged[2:]), logged
    assert ('CREATE TABLE', 'public.probe_999') in logged
    assert not exists(conn, 'roads_score_idx')
    assert conn.execute('select count(*) from pipeline_runs').fetchone()[0] == 1
    assert messages[0] == 'adopted 11 hand-applied migrations (001-011) without running them'
    # And the next deploy is a no-op.
    assert migrate.migrate(conn, migrations, log=lambda _: None) == []


@postgis
def test_partially_hand_migrated_database_is_refused_untouched(database):
    _, conn = database
    hand_apply(conn, REAL[:9])  # 001-009: tables exist but no 010/011 markers
    with pytest.raises(migrate.MigrationError, match='no schema_migrations table and no proof'):
        migrate.migrate(conn, REAL, log=lambda _: None)
    with pytest.raises(migrate.MigrationError):
        migrate.status(conn, REAL, log=lambda _: None)  # --status warns before a deploy fails
    assert not exists(conn, 'schema_migrations') and not exists(conn, 'road_browse')


@postgis
def test_failed_migration_rolls_back_and_fails_the_deploy(database, tmp_path, monkeypatch):
    url, conn = database
    migrate.migrate(conn, REAL, log=lambda _: None)
    migrations = with_extra(tmp_path, 'create table probe_999(id int);\nselect no_such_function();')
    monkeypatch.setattr(migrate, 'MIGRATIONS_DIR', tmp_path)
    assert migrate.main(['--database-url', url]) == 1
    assert not exists(conn, 'probe_999')  # no partial schema
    assert [r[0] for r in rows(conn)] == [m.version for m in REAL]  # 999 not recorded: retried next deploy
    assert len(migrations) == len(REAL) + 1


@postgis
def test_command_line_exit_codes_and_status(database):
    url, conn = database
    env = {**os.environ, 'DATABASE_URL': url.replace('postgresql://', 'postgresql+psycopg://', 1)}
    run = lambda *a: subprocess.run([sys.executable, 'migrate.py', *a], cwd=Path(migrate.__file__).parent,
                                    env=env, capture_output=True, text=True)
    first = run('--status')
    assert first.returncode == 0 and 'pending  011_browse_serving.sql' in first.stdout
    assert not exists(conn, 'schema_migrations')  # --status changes nothing
    applied = run()
    assert applied.returncode == 0 and 'applied 011_browse_serving.sql' in applied.stdout
    assert run().stdout.strip() == 'database is up to date'
    shown = run('--status')
    assert shown.returncode == 0 and shown.stdout.count('applied ') == len(REAL)
    env['DATABASE_URL'] = ''
    assert run().returncode == 2


@postgis
def test_a_held_lock_fails_the_deploy_instead_of_hanging(database):
    url, conn = database
    with psycopg.connect(url, autocommit=True) as other:
        other.execute('select pg_advisory_lock(%s)', (migrate.LOCK_KEY,))
        messages = []
        with pytest.raises(migrate.MigrationError, match='held the lock'):
            migrate.migrate(conn, REAL, log=messages.append, lock_wait=1.5)
        assert messages == ['waiting for another migration runner to finish ...']
        assert not exists(conn, 'schema_migrations')
    assert len(migrate.migrate(conn, REAL, log=lambda _: None)) == len(REAL)  # lock released: proceeds
