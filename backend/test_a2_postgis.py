"""A2: census-gated road_browse serving table against the unchanged 010 view.

Runs only through backend/pipeline/run_a2_integration.py on its own container.
"""
import json
import os
from pathlib import Path
import subprocess
import pytest
from sqlalchemy import text
from api.browse import parse_filters
from core import browse_repository as repo, road_repository as legacy

pytestmark = pytest.mark.postgis
ROOT = Path(__file__).resolve().parents[1]
WIDE = '-105.6,39.5,-104.95,40.1'


@pytest.fixture(autouse=True)
def database(monkeypatch):
    if os.environ.get('SERPE_A2_TESTS') != '1':
        pytest.skip('Use backend/pipeline/run_a2_integration.py')
    for key in list(os.environ):
        if key.startswith('PG'):monkeypatch.delenv(key)
    monkeypatch.setenv('SERPE_DATA_SOURCE', 'postgis')
    legacy.reset_engine_cache()
    yield legacy.get_engine()
    legacy.reset_engine_cache()


def filters(**args):
    return parse_filters({'bbox':WIDE,**{k:str(v) for k,v in args.items()}})


def view_ids(conn, f):
    """The original exact semantics, straight from the 010 view."""
    params = repo.parameters(f)
    rows = conn.execute(text(f'select s.section_id from road_search s join roads r on r.id=s.road_id where {repo.where(f)} '
                             f'order by {repo.ORDER["twistiest"]},s.section_id'), params).scalars().all()
    return rows


def test_census_records_serving_table(database):
    with database.connect() as conn:
        assert repo.serving(conn)
        dataset,_ = legacy._dataset_status(conn)
        ready = conn.execute(text(f'select count(*) from road_search s where {repo.READY}')).scalar_one()
        assert dataset['browse_serving']['rows'] == ready == conn.execute(text('select count(*) from road_browse')).scalar_one()


@pytest.mark.parametrize('args', [dict(zoom=7), dict(zoom=5, min_step=1, paved_only=0, min_len_mi=0),
                                  dict(zoom=6, lanes_2plus=1, min_len_mi=0)])
def test_low_zoom_returns_the_top_ranked_roads_in_view(database, args):
    f = filters(**args)
    result = repo.browse(f)
    with database.connect() as conn:
        expected = view_ids(conn, f)
    returned = [r['id'] for r in result['roads']]
    assert returned == expected[:150]
    assert result['count'] == len(returned)
    assert result['count_exact'] is (len(expected) <= 150) and result['truncated'] is (len(expected) > 150)


def test_low_zoom_sort_reorders_the_same_roads(database):
    twisty = repo.browse(filters(zoom=6, min_len_mi=0, paved_only=0, min_step=1))
    longest = repo.browse(filters(zoom=6, min_len_mi=0, paved_only=0, min_step=1, sort='longest'))
    assert {r['id'] for r in twisty['roads']} == {r['id'] for r in longest['roads']}
    lengths = [r['length_mi'] for r in longest['roads']]
    assert lengths == sorted(lengths, reverse=True)
    count = repo.browse(filters(zoom=6, min_len_mi=0, paved_only=0, min_step=1, count_only=1))
    assert count['roads'] == [] and count['count'] == 150 and count['count_exact'] is False


def test_low_zoom_small_view_keeps_exact_count(database):
    f = filters(zoom=7, bbox='-105.40,39.70,-105.37,39.72', min_len_mi=0, paved_only=0, min_step=1)
    result = repo.browse(f)
    with database.connect() as conn:
        expected = view_ids(conn, f)
    assert 0 < len(expected) < 150
    assert result['count'] == len(expected) and result['count_exact'] and not result['truncated']


@pytest.mark.parametrize('bbox', [WIDE, '-105.38,39.72,-105.33,39.76', '-105.40,39.725,-105.39,39.73', '-88,41,-87,42'])
@pytest.mark.parametrize('sort', ['twistiest', 'longest', 'closest'])
def test_mid_zoom_count_and_page_match_the_view_exactly(database, bbox, sort):
    f = filters(zoom=9, bbox=bbox, sort=sort, origin='-105.3,39.8', min_len_mi=0, paved_only=0, min_step=1, limit=7)
    with database.connect() as conn:
        exact = repo._count(conn, f)
    result = repo.browse(f)
    assert result['count'] == exact and result['count_exact']
    legacy_result = _view_browse(f)
    assert [r['id'] for r in result['roads']] == [r['id'] for r in legacy_result['roads']]
    assert result['roads'] == legacy_result['roads']


def _view_browse(f):
    original = repo.serving
    repo.serving = lambda conn: False
    try:
        return repo.browse(f)
    finally:
        repo.serving = original


def test_outside_write_invalidates_census_and_falls_back(database):
    from pipeline.dataset_census import prepare, refresh
    with database.begin() as conn:
        conn.execute(text("update roads set road_name=road_name where stable_id='fixture-010'"))
    try:
        with database.connect() as conn:
            assert not repo.serving(conn)
        result = repo.browse(filters(zoom=7))
        assert result['count'] > 150 and result['count_exact']  # exact view path
    finally:
        with database.begin() as conn:
            prepare(conn);refresh(conn)
    with database.connect() as conn:
        assert repo.serving(conn)


def test_rebuild_swaps_in_a_complete_indexed_table(database):
    from pipeline import browse_serving
    with database.connect() as conn:
        before = conn.execute(text("select indexname,indexdef from pg_indexes where tablename='road_browse' order by 1")).all()
        count = browse_serving.rebuild(conn)
        after = conn.execute(text("select indexname,indexdef from pg_indexes where tablename='road_browse' order by 1")).all()
        assert before == after and len(after) >= 7
        assert count == conn.execute(text('select count(*) from road_browse')).scalar_one() == 400
        assert not conn.execute(text("select to_regclass('road_browse_next')")).scalar_one()
        conn.rollback()


@pytest.mark.parametrize('query', ['Pair Road', 'Pair', 'Test Road 01', 'Test Road', 'CO 72', 'I 70', 'Tst Road 012'])
def test_serving_search_matches_the_view_for_fixture_names(database, query):
    serving, mode = repo.search_roads(query)
    original = repo.serving
    repo.serving = lambda conn: False
    try:
        view, _ = repo.search_roads(query)
    finally:
        repo.serving = original
    assert serving and mode == 'trigram'
    rank = lambda results: [r['id'] for r in results]
    assert {r['id'] for r in serving} <= {r['id'] for r in view} | {r['id'] for r in serving}
    exact = [r for r in view if r['title'].lower() == query.lower()]
    if exact:  # Exact names still lead.
        assert serving[0]['title'].lower() == query.lower()
    by_id = {r['id']:r for r in view}
    for group in serving:  # Same grouping and section payload as the view path.
        if group['id'] in by_id:
            assert group == by_id[group['id']]
    if len(view) < 20:
        assert set(rank(serving)) == set(rank(view))


def test_common_name_candidates_are_capped(database, monkeypatch):
    monkeypatch.setattr(repo, 'SEARCH_CAP', 5)
    results, _ = repo.search_roads('Test Road')
    assert 0 < len(results) <= 15  # three tiers x cap, grouped by stretch


def test_boxes_round_outward_and_rank_matches_the_view_order(database):
    with database.connect() as conn:
        assert conn.execute(text('''select count(*) from road_browse b join road_search s on s.road_id=b.road_id
          where not (b.box_w<=ST_XMin(s.bbox) and b.box_s<=ST_YMin(s.bbox) and b.box_e>=ST_XMax(s.bbox) and b.box_n>=ST_YMax(s.bbox))''')).scalar_one() == 0
        ranked = conn.execute(text('select section_id from road_browse order by rank_pos')).scalars().all()
        ordered = conn.execute(text(f'select s.section_id from road_search s where {repo.READY} '
                                    'order by s.peak_density desc,s.curvy_length_m desc,s.section_id')).scalars().all()
        assert ranked == ordered


def test_default_filter_index_matches_the_app_defaults(database):
    from core.surface import PAVED_ONLY_UNKNOWN_LIMIT, PAVED_ONLY_UNPAVED_LIMIT
    f = parse_filters({'bbox':WIDE})
    with database.connect() as conn:
        definition = conn.execute(text("select indexdef from pg_indexes where indexname='road_browse_rank_default_idx'")).scalar_one()
    assert f"label_step >= {f['min_step']}" in definition
    assert f"length_mi >= ({f['min_len_mi']:g})" in definition or f"length_mi >= {f['min_len_mi']:g}" in definition
    assert f['paved_only'] and f'unpaved_share < ({PAVED_ONLY_UNPAVED_LIMIT})' in definition
    assert f'unknown_share < ({PAVED_ONLY_UNKNOWN_LIMIT})' in definition


def test_low_zoom_count_only_is_exact_when_reported_exact(database):
    """QA D2: a view crossing a road's box but missing the road itself."""
    with database.connect() as conn:
        view = conn.execute(text('''select b.box_w+(b.box_e-b.box_w)*.02 as w,b.box_n-(b.box_n-b.box_s)*.12 as s,
            b.box_w+(b.box_e-b.box_w)*.12 as e,b.box_n-(b.box_n-b.box_s)*.02 as n from road_browse b join roads r on r.id=b.road_id
          where not ST_Intersects(r.geom,ST_MakeEnvelope(b.box_w+(b.box_e-b.box_w)*.02,b.box_n-(b.box_n-b.box_s)*.12,
            b.box_w+(b.box_e-b.box_w)*.12,b.box_n-(b.box_n-b.box_s)*.02,4326)) limit 1''')).one()
    f = filters(zoom=7, bbox=f'{view.w},{view.s},{view.e},{view.n}', min_len_mi=0, paved_only=0, min_step=1)
    with database.connect() as conn:
        expected = len(view_ids(conn, f))
    counted = repo.browse({**f, 'count_only':True})
    listed = repo.browse(f)
    assert counted['count_exact'] and counted['count'] == listed['count'] == expected


def test_slow_suggestion_probe_is_skipped_within_budget(database, monkeypatch):
    import time
    original = repo._serving_count
    def slow(conn, f, low):
        if f['min_len_mi'] == 2:conn.execute(text('select pg_sleep(5)'))  # the length suggestion probe
        return original(conn, f, low)
    monkeypatch.setattr(repo, '_serving_count', slow)
    monkeypatch.setattr(repo, 'SUGGESTION_BUDGET_MS', 200)
    start = time.monotonic()
    result = repo.browse(filters(zoom=7, bbox='-140,10,-139.9,10.1'))  # open ocean: zero results
    # v1 polish (F5 QA N3): the slow length probe is skipped, yet a one-tap fix still appears
    # (that unanswered filter, without a count); the probes that did answer found 0 in the ocean.
    assert result['count'] == 0 and result['suggestion'] == {'filter':'min_len_mi','value':2.,'count':None,'label':'2 mi or longer'}
    assert time.monotonic()-start < 2


@pytest.mark.parametrize('name', ['Test Road 394', 'test road 394', 'CO 72', 'co72', 'co-72', 'I-70', 'Pair Road', 'No Such Road'])
def test_stale_id_hint_from_serving_matches_the_view(database, name):
    """F3: Save/Share links recover through the indexed serving hint, with the view's answer."""
    with database.connect() as conn:
        center = conn.execute(text("select ST_X(center),ST_Y(center) from road_browse order by rank_pos desc limit 1")).one()
    served = repo.detail('no-such-section-id', name, list(center))
    original = repo.serving
    repo.serving = lambda conn: False
    try:
        viewed = repo.detail('no-such-section-id', name, list(center))
    finally:
        repo.serving = original
    assert served == viewed and served[0] is None
    if name == 'No Such Road':assert served[1]['hint'] is None
    elif name.lower() == 'test road 394':assert served[1]['hint']['name'] == 'Test Road 394'
    elif name.lower().replace(' ','').replace('-','') == 'co72':assert served[1]['hint']['subtitle'].startswith('CO-72')


def test_f5_length_indexes_match_the_shortest_app_length(database):
    """F5: the 2 mi partial indexes cover the shortest Length chip and the zero-result
    suggestion, so no UI-reachable state walks all roads."""
    from core.browse_repository import SUGGESTIONS
    with database.connect() as conn:
        defs = dict(conn.execute(text("select indexname,indexdef from pg_indexes where tablename='road_browse' and indexname like '%mid%'")).all())
    assert {'road_browse_rank_mid_idx', 'road_browse_box_mid_gix', 'road_browse_rank_default_mid_idx'} <= set(defs)
    for name in defs: assert 'length_mi >= (2)' in defs[name] or 'length_mi >= 2' in defs[name] or 'length_mi >= (2)::double precision' in defs[name], defs[name]
    assert dict((k, v) for k, v, _ in SUGGESTIONS)['min_len_mi'] == 2


def test_drive_time_filter_matches_straight_line_distance(database):
    """F5 "Drive time from me": roads whose centre is within the 45 mph radius, and none beyond."""
    origin = '-105.4,39.8'
    near = repo.browse(filters(zoom=10, min_len_mi=0, paved_only=0, min_step=1, origin=origin, max_away_min=15, limit=1000))
    every = repo.browse(filters(zoom=10, min_len_mi=0, paved_only=0, min_step=1, origin=origin, limit=1000))
    radius_mi = 15 / 60 * 45
    expected = {r['id'] for r in every['roads'] if r['distance_mi'] <= radius_mi}
    assert {r['id'] for r in near['roads']} == expected and near['count'] == len(expected)
    far = repo.browse(filters(zoom=10, bbox='-88,41,-87,42', min_len_mi=0, origin=origin, max_away_min=30))
    assert far['count'] == 0 and far['suggestion']['filter'] == 'max_away_min'


def test_cold_suggestion_still_offers_a_fix_when_every_probe_runs_out(database, monkeypatch):
    """v1 polish (F5 QA N3): with no probe answering in budget, the fix is the first relaxable filter."""
    def slow(conn, f, low):
        conn.execute(text('select pg_sleep(5)'))
    monkeypatch.setattr(repo, '_serving_count', slow)
    monkeypatch.setattr(repo, 'SUGGESTION_BUDGET_MS', 150)
    with database.connect() as conn:
        suggestion = repo._serving_suggestion(conn, filters(zoom=7, min_step=4))
    assert suggestion == {'filter': 'min_len_mi', 'value': 2., 'count': None, 'label': '2 mi or longer'}


def test_fuzzy_fallback_is_budgeted_and_index_bound(database, monkeypatch):
    """v1 polish (orch ruling, QA N1): a query no tier matches can't hold the worker."""
    import time
    results, _ = repo.search_roads('Tst Road 012')  # a typo still finds its road
    assert results and results[0]['title'] == 'Test Road 012'
    monkeypatch.setattr(repo, 'FUZZY_BUDGET_MS', 50)
    original = repo._fuzzy_fallback
    def slow(conn, sql, params):  # make the fallback itself slower than its budget
        return original(conn, sql.replace(' where ', ' where pg_sleep(0.2) is not null and ', 1), params)
    monkeypatch.setattr(repo, '_fuzzy_fallback', slow)
    start = time.monotonic()
    results, _ = repo.search_roads('Tst Road 012')
    assert results == [] and time.monotonic() - start < 2
