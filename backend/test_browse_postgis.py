"""Real PostGIS fixture suite. No database mutations or external HTTP calls."""
import json
import os
from urllib.parse import urlsplit
import pytest
from api.main import app
from core import road_repository as legacy,geocoding_service
from pipeline.browse_api_fixture import fixture_rows

pytestmark=pytest.mark.postgis
BBOX='-105.6,39.5,-104.95,40.1'


@pytest.fixture
def client(monkeypatch):
    url=os.environ.get('DATABASE_URL')
    if not url:pytest.skip('DATABASE_URL required')
    parsed=urlsplit(url)
    if url!=os.environ.get('SERPE_BROWSE_FIXTURE_URL') and (parsed.hostname not in ('localhost','127.0.0.1') or parsed.port!=55475 or parsed.path!='/serpe_a1_test'):
        pytest.skip('Dedicated A1 fixture not selected; use run_browse_integration.py')
    for key in list(os.environ):
        if key.startswith('PG'):monkeypatch.delenv(key)
    monkeypatch.setenv('SERPE_DATA_SOURCE','postgis')
    monkeypatch.setenv('SERPE_ENABLE_PARQUET_FALLBACK','false')
    monkeypatch.setattr(geocoding_service,'suggest_places',lambda *a:[{'id':'test-place','label':'Golden, Colorado','center':[-105.2,39.7]}])
    legacy.reset_engine_cache()
    return app.test_client()


def browse(client,**args):
    response=client.get('/api/roads',query_string={'bbox':BBOX,**args})
    assert response.status_code==200,response.get_json()
    return response.get_json()


def test_default_filters_live_count_and_unknown_rows(client):
    result=browse(client)
    expected=[r for r in fixture_rows() if r['peak_density'] is not None and r['label_step']>=2
              and r['length_mi']>=5 and r['properties'].find('gravel')<0]
    assert result['count']==len(expected)>150
    assert all(r['length_mi']>=5 and r['label_step']>=2 and r['surface_class']=='paved' for r in result['roads'])
    count=browse(client,count_only=1)
    assert count['roads']==[] and count['count']==result['count']
    any_road=browse(client,paved_only=0,min_len_mi=0,min_step=1,limit=1000)
    assert any_road['count']==400 and all(r['id']!='unscored' for r in any_road['roads'])


def test_filter_lanes_type_and_sorts(client):
    rows=browse(client,lanes_2plus=1)['roads'];assert rows and all(r['lanes_min']>=2 for r in rows)
    for sort,key,reverse in [('twistiest','peak_density',True),('longest','length_mi',True),('closest','distance_mi',False)]:
        rows=browse(client,sort=sort,origin='-105.3,39.8')['roads']
        assert [r[key] for r in rows]==sorted([r[key] for r in rows],reverse=reverse)
    result=browse(client,road_type='primary')
    assert result['count']==0 and result['suggestion']['filter']=='road_types'


def serving():
    from core import browse_repository
    with legacy.get_engine().connect() as conn:return browse_repository.serving(conn)


def test_z7_truncation_and_empty_suggestion(client):
    result=browse(client,zoom=7)
    assert len(result['roads'])==150 and result['truncated']
    if serving():  # A2: low zoom reports only the roads returned, never a total.
        assert result['count']==150 and result['count_exact'] is False
    else:          # 010 view fallback keeps the exact total.
        assert result['count']>150 and result['count_exact'] is True
    result=browse(client,min_len_mi=99)
    assert result['count']==0 and result['suggestion']['filter']=='min_len_mi'
    assert result['suggestion']['count']>0 and result['suggestion']['value']==2  # F5: the shortest Length the app offers
    outside=browse(client,bbox='-88,41,-87,42')
    assert outside['count']==0 and outside['suggestion'] is None


def test_detail_section_parent_legacy_and_stale_id(client):
    first=client.get('/api/roads/fixture-pair-08059')
    assert first.status_code==200,first.get_json()
    body=first.get_json()
    assert body['continues']['next']['id']=='fixture-pair-08059-2' and body['continues']['prev'] is None
    assert body['geometry']['type']=='LineString' and body['display_runs'] and body['best_stretch']['end_m']>0
    assert 'hairpin' not in json.dumps(body)
    for identity in ('fixture-pair','fixture-parent'):
        response=client.get('/api/roads/'+identity)
        assert response.status_code==200 and response.get_json()['section_index']==1
    response=client.post('/api/road-details',json={'road_id':'fixture-pair-08059-2'})
    assert response.status_code==200 and response.get_json()['section_index']==2
    stale=client.get('/api/roads/retired-id')
    assert stale.status_code==404 and stale.get_json()['hint'] is None
    hint=client.get('/api/roads/retired-id',query_string={'name':'Pair Road','center':'-105.395,39.7'})
    assert hint.status_code==404 and hint.get_json()['hint']['id']=='fixture-pair-08059'
    assert client.get('/api/roads/fixture-003').get_json()['subtitle']=='I-70 · Jefferson Co., CO'


def test_grouped_search_and_coverage(client):
    response=client.get('/api/search?q=Pair');assert response.status_code==200,response.get_json()
    result=response.get_json()
    group=next(r for r in result['roads'] if r['id']=='fixture-parent')
    assert len(group['sections'])==2 and result['places'][0]['label']=='Golden, Colorado'
    assert result['road_search_mode']=='trigram'
    coverage=client.get('/api/coverage')
    assert coverage.status_code==200 and coverage.get_json()['features']


def test_explicit_min_step_rejects_unscored_in_legacy_partial_database(client):
    args={'bbox':[-105.6,39.5,-104.95,40.1],'min_len':0,'min_speed':0,'max_roads':1000}
    default=client.post('/api/discover-roads',json=args)
    assert default.status_code==200 and any(r['road_name']=='Unscored sharp' for r in default.get_json()['roads'])
    strict=client.post('/api/discover-roads',json={**args,'min_step':1})
    assert strict.status_code==200 and all(r['road_name']!='Unscored sharp' for r in strict.get_json()['roads'])


def test_existing_unscored_section_is_unavailable_not_stale(client):
    response=client.get('/api/roads/unscored')
    assert response.status_code==503 and response.get_json()['reason']=='section_scores_not_available'
