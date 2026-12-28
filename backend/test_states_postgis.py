"""State filter (state-filter slice 02) on the A2 fixture databases.

Runs only through backend/pipeline/run_a2_integration.py, on three schemas:
- serving: every migration, published by current code (road_browse.state_mask, census version 13);
- serving-pre013: the 011 schema published by current code (no states yet: the filter is hidden);
- view-fallback: 001-010 only (the 010 view reads roads.states).
"""
import os
from pathlib import Path
import pytest
from sqlalchemy import text
from api.browse import parse_filters
from api.main import app
from core import browse_repository as repo, road_repository as legacy, states
from pipeline.browse_api_fixture import fixture_rows

pytestmark = pytest.mark.postgis
WIDE = '-105.6,39.5,-104.95,40.1'
MIGRATION = Path(__file__).resolve().parent/'migrations'/'013_browse_states.sql'


@pytest.fixture(autouse=True)
def database(monkeypatch):
    if os.environ.get('SERPE_A2_TESTS') != '1':
        pytest.skip('Use backend/pipeline/run_a2_integration.py')
    for key in list(os.environ):
        if key.startswith('PG'):monkeypatch.delenv(key)
    monkeypatch.setenv('SERPE_DATA_SOURCE', 'postgis')
    monkeypatch.setenv('SERPE_ENABLE_PARQUET_FALLBACK', 'false')
    legacy.reset_engine_cache()
    yield legacy.get_engine()
    legacy.reset_engine_cache()


def schema(engine):
    with engine.connect() as conn:
        if not repo.serving(conn):return 'view'
        dataset,_ = legacy._dataset_status(conn)
        return 'serving' if dataset['browse_serving']['version'] >= 13 else 'pre013'


def expected(state, **args):
    """Fixture truth: ready rows of the state that pass the filters, by the fixture's own fields."""
    f = parse_filters({'bbox':WIDE,**{k:str(v) for k,v in args.items()}})
    return sorted(r['section_id'] for r in fixture_rows() if r['peak_density'] is not None and state in r['states']
                  and r['label_step'] >= f['min_step'] and r['length_mi'] >= f['min_len_mi']
                  and (not f['paved_only'] or 'gravel' not in r['properties']))


def ids(result):
    return sorted(r['id'] for r in result['roads'])


@pytest.mark.parametrize('args', [dict(zoom=9), dict(zoom=9, min_step=1, paved_only=0, min_len_mi=0), dict(zoom=12, min_len_mi=2)])
@pytest.mark.parametrize('state', ['CO', 'WY'])
def test_state_filter_lists_exactly_the_roads_in_the_state(database, args, state):
    if schema(database) == 'pre013':pytest.skip('No states on the 011 schema')
    result = repo.browse(parse_filters({'bbox':WIDE,'state':state,**{k:str(v) for k,v in args.items()}}))
    assert ids(result) == expected(state, **args) and result['count'] == len(result['roads'])


def test_a_road_across_a_state_line_is_listed_in_both(database):
    if schema(database) == 'pre013':pytest.skip('No states on the 011 schema')
    f = lambda state:{r['id'] for r in repo.browse(parse_filters({'bbox':WIDE,'zoom':'12','min_step':'1','paved_only':'0',
                                                                  'min_len_mi':'0','state':state}))['roads']}
    both = {r['section_id'] for r in fixture_rows() if r['peak_density'] is not None and r['states'] == ['CO','WY']}
    unassigned = {r['section_id'] for r in fixture_rows() if r['states'] == ['US']}
    assert both and both <= f('CO') and both <= f('WY')
    assert unassigned and not unassigned & (f('CO') | f('WY'))


def test_low_zoom_state_filter_keeps_the_twistiest_of_the_state(database):
    if schema(database) == 'pre013':pytest.skip('No states on the 011 schema')
    result = repo.browse(parse_filters({'bbox':WIDE,'zoom':'6','state':'WY','min_step':'1','paved_only':'0','min_len_mi':'0'}))
    rows = [r for r in fixture_rows() if r['peak_density'] is not None and 'WY' in r['states']]
    assert result['count'] == len(result['roads']) == min(150, len(rows))
    assert {r['id'] for r in result['roads']} <= {r['section_id'] for r in rows}


def test_an_unknown_state_is_rejected(database):
    response = app.test_client().get('/api/roads', query_string={'bbox':WIDE,'state':'ZZ'})
    assert response.status_code == 400 and response.get_json()['error'] == 'Invalid state'
    assert app.test_client().get('/api/roads', query_string={'bbox':WIDE,'state':'US'}).status_code == 400


def test_coverage_says_whether_the_state_filter_is_available(database):
    available = schema(database) != 'pre013'
    response = app.test_client().get('/api/coverage')
    assert response.status_code == 200 and response.get_json()['states_available'] is available
    roads = app.test_client().get('/api/roads', query_string={'bbox':WIDE,'state':'co'})
    if available:
        assert roads.status_code == 200 and roads.get_json()['count'] > 0
    else:  # hidden in the app; a stale client gets a clear 503, never unfiltered roads
        assert roads.status_code == 503 and roads.get_json()['reason'] == 'state_filter_not_available'


def test_bit_order_matches_the_sql_function(database):
    if schema(database) != 'serving':pytest.skip('013 not applied')
    with database.connect() as conn:
        for i, code in enumerate(states.CODES):
            assert conn.execute(text('select serpe_state_bit(:c)'), {'c':code}).scalar_one() == 1 << i == states.bit(code)
        assert conn.execute(text("select serpe_state_bit('US')")).scalar_one() == 0
        assert conn.execute(text("select serpe_state_mask(array['CO','WY','US'])")).scalar_one() == states.bit('CO') | states.bit('WY')


def test_rebuild_keeps_state_mask_and_covering_indexes(database):
    if schema(database) != 'serving':pytest.skip('013 schema only')
    from pipeline import browse_serving
    with database.connect() as conn:
        before = conn.execute(text("select indexname,indexdef from pg_indexes where tablename='road_browse' order by 1")).all()
        assert sum('state_mask' in r.indexdef for r in before) == 7
        browse_serving.rebuild(conn)
        after = conn.execute(text("select indexname,indexdef from pg_indexes where tablename='road_browse' order by 1")).all()
        assert before == after
        wrong = conn.execute(text('select count(*) from road_browse b join roads r on r.id=b.road_id '
                                  'where b.state_mask is distinct from serpe_state_mask(r.states)')).scalar_one()
        assert wrong == 0
        conn.rollback()


def test_migration_013_on_a_published_011_database(database):
    """The production path: 013 rebuilds a populated road_browse with states, same rows, same indexes as a 013 publication."""
    if schema(database) != 'pre013':pytest.skip('011 schema only')
    with database.connect() as conn:
        rows = conn.execute(text('select count(*) from road_browse')).scalar_one()
        conn.connection.cursor().execute(MIGRATION.read_text())  # as migrate.py runs it: no parameters
        assert conn.execute(text('select count(*) from road_browse')).scalar_one() == rows
        assert conn.execute(text('select count(*) from road_browse b join roads r on r.id=b.road_id '
                                 'where b.state_mask is distinct from serpe_state_mask(r.states)')).scalar_one() == 0
        indexes = conn.execute(text("select indexname from pg_indexes where tablename='road_browse'")).scalars().all()
        assert not [i for i in indexes if i.endswith('_next')] and sum(1 for i in indexes if i.startswith('road_browse_')) >= 13
        assert legacy._dataset_status(conn)[0]['browse_serving']['version'] == 13
        assert repo.states_available(conn)
        conn.rollback()
