import os
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from api.main import app
from api.browse import parse_filters
from core import road_repository as legacy,browse_repository as repo,geocoding_service as geo
from core.sections import display_ref


@pytest.mark.parametrize('query',[{}, {'bbox':'0,0,1,1','min_step':'nan'}, {'bbox':'1,0,0,1'},
    {'bbox':'0,0,1,1','paved_only':'yes'},{'bbox':'0,0,1,1','sort':'closest'},
    {'bbox':'0,0,1,1','sort':'hairpins'}, {'bbox':'0,0,1,1','road_type':'sql injection'}])
def test_filter_validation(query):
    with pytest.raises(ValueError):parse_filters(query)


def test_defaults_and_mocked_route(monkeypatch):
    monkeypatch.setenv('SERPE_DATA_SOURCE','postgis')
    def browse(filters):
        assert filters['min_len_mi']==5 and filters['min_step']==2 and filters['paved_only']
        return {'roads':[],'count':0,'truncated':False,'suggestion':None}
    monkeypatch.setattr(repo,'browse',browse)
    assert app.test_client().get('/api/roads?bbox=0,0,1,1').get_json()['count']==0


def test_gzip_response_negotiation(monkeypatch):
    import gzip,json
    monkeypatch.setenv('SERPE_DATA_SOURCE','postgis')
    body={'roads':[{'title':'A real JSON contract'}]*100,'count':100}
    monkeypatch.setattr(repo,'browse',lambda filters:body)
    client=app.test_client()
    compressed=client.get('/api/roads?bbox=0,0,1,1',headers={'Accept-Encoding':'gzip'})
    assert compressed.headers['Content-Encoding']=='gzip'
    assert json.loads(gzip.decompress(compressed.data))==body
    plain=client.get('/api/roads?bbox=0,0,1,1',headers={'Accept-Encoding':'gzip;q=0'})
    assert 'Content-Encoding' not in plain.headers and plain.get_json()==body


def test_new_unavailable_is_503_not_legacy_500(monkeypatch):
    monkeypatch.setenv('SERPE_DATA_SOURCE','postgis');monkeypatch.delenv('DATABASE_URL',raising=False)
    legacy.reset_engine_cache()
    response=app.test_client().get('/api/roads?bbox=0,0,1,1')
    assert response.status_code==503 and response.get_json()['reason']=='database_unavailable'


def test_capability_probe_cache_ttl_and_reset():
    class Engine:pass
    engine=Engine();calls=[]
    conn=SimpleNamespace(engine=engine,execute=lambda sql:(calls.append(sql) or SimpleNamespace(all=lambda:[])))
    legacy.reset_engine_cache()
    with patch.object(legacy.time,'monotonic',return_value=1):
        legacy.available_columns(conn);legacy.available_columns(conn)
    assert len(calls)==1
    with patch.object(legacy.time,'monotonic',return_value=62):legacy.available_columns(conn)
    assert len(calls)==2
    legacy.reset_engine_cache();legacy.available_columns(conn)
    assert len(calls)==3


def test_section_sql_identity_and_strict_score_contract():
    for sql in (legacy.SECTION_DETAIL_SQL,legacy.SECTION_SCORED_DETAIL_SQL):
        assert 'r.id = cast(:road_id as uuid)' in str(sql)
        assert 'r.id::text' not in str(sql)
        assert 'r.section_index' in str(sql)
    assert ':strict_min_step' in str(legacy.SCORED_DISCOVERY_SQL)
    assert 'road_search.section_id' in str(legacy.SECTION_SCORED_DISCOVERY_SQL)
    assert 'candidates.section_id' in str(legacy.SECTION_SCORED_DISCOVERY_SQL)


def test_uuid_resolution_does_not_query_or_cast_the_indexed_column():
    from unittest.mock import Mock
    conn=Mock()
    identifier='4f9ad6bc-c727-4a19-bae6-bf4ed2db6fb3'
    assert legacy.resolve_road_id(conn,identifier)==identifier
    conn.execute.assert_not_called()
    assert 'r.id = cast(:road_id as uuid)' in str(legacy.DETAIL_SQL)
    assert 'r.id::text' not in str(legacy.DETAIL_SQL)


def test_interstate_display_ref():
    assert display_ref('I 70;US 24')=='I-70'
    assert display_ref('US 24;I 70')=='I-70'
    assert display_ref('CR 70;CO 46')=='CO-46'


def test_autocomplete_cache_bias_and_failure(monkeypatch):
    geo.clear_geocode_cache();calls=[]
    monkeypatch.setattr(geo.secrets,'get_openrouteservice_key',lambda:'test-key-not-real')
    def request(url,**kwargs):
        calls.append((url,kwargs))
        return SimpleNamespace(status_code=200,json=lambda:{'features':[{'properties':{'gid':'place:1','label':'Golden'},
              'geometry':{'coordinates':[-105.2,39.7]},'bbox':[-105.3,39.6,-105.1,39.8]}]})
    monkeypatch.setattr(geo.requests,'get',request)
    bounds=(-109,37,-102,41)
    result=geo.suggest_places('Golden',bounds)
    assert geo.suggest_places('golden',bounds)==result and len(calls)==1
    assert calls[0][0]=='https://api.heigit.org/pelias/v1/autocomplete'
    assert calls[0][1]['params']['focus.point.lon']==-105.5
    result[0]['label']='changed'
    assert geo.suggest_places('Golden',bounds)[0]['label']=='Golden'
    monkeypatch.setattr(geo.requests,'get',lambda *a,**k:SimpleNamespace(status_code=429))
    with pytest.raises(geo.GeocodingRateLimitError):geo.suggest_places('Denver',bounds)


def test_origin_is_rounded_server_side_and_coarse_in_request_logs():
    """v1 polish privacy: ~1 km (2 decimals) everywhere the API keeps or logs a location."""
    import logging
    from api.browse import CoarseOriginFilter, parse_filters
    f = parse_filters({'bbox': '-106,39,-105,40', 'origin': '-105.221104,39.755512', 'max_away_min': '30'})
    assert f['origin'] == [-105.22, 39.76]
    line = '127.0.0.1 - - "GET /api/roads?bbox=1,2,3,4&origin=-105.221104%2C39.755512&max_away_min=30 HTTP/1.1" 200 -'
    record = logging.LogRecord('werkzeug', logging.INFO, __file__, 1, '%s', (line,), None)
    assert CoarseOriginFilter().filter(record)
    assert record.getMessage().endswith('origin=-105.22%2C39.76&max_away_min=30 HTTP/1.1" 200 -')
    assert '221104' not in record.getMessage()
    assert CoarseOriginFilter in [type(f) for f in logging.getLogger('werkzeug').filters]
