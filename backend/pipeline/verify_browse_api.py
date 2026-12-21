#!/usr/bin/env python3
"""Read-only real API compatibility, payload and sample proof on own A1 DBs."""
import argparse
import gzip
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args();args.output_dir.mkdir(parents=True,exist_ok=True)
    for key in list(os.environ):
        if key.startswith('PG'):del os.environ[key]
    base='postgresql://serpe:serpe_dev_password@127.0.0.1:55475/'
    os.environ.update(SERPE_DATA_SOURCE='postgis',SERPE_ENABLE_PARQUET_FALLBACK='false',DATABASE_URL=base+'serpe_a1_legacy5',
                      MPLCONFIGDIR=str(Path(__file__).resolve().parents[1]/'data/a1/mplconfig'))
    from api.main import app
    from core import road_repository as legacy,geocoding_service as geo
    geo._cache_put(geo.normalize_place('Golden, CO, USA'),(-105.6,39.55,-105.05,40.18))
    client=app.test_client();report={}
    for db in ('serpe_a1_legacy5','serpe_a1_legacy6','serpe_a1_legacy7','serpe_a1_null8'):
        os.environ['DATABASE_URL']=base+db;legacy.reset_engine_cache()
        assert client.get('/api/status').status_code==200
        assert client.post('/api/load-roads',json={'place':'Golden, CO, USA'}).status_code==200
        response=client.post('/api/discover-roads',json={'bbox':[-105.6,39.55,-105.05,40.18],'min_len':0,'min_speed':0,'max_roads':10})
        assert response.status_code==200,response.get_json()
        rows=response.get_json()['roads'];names=[r['road_name'] for r in rows]
        expected=['Legacy sharp'] if db.endswith(('5','6')) else ['Best two-mile road','Legacy sharp']
        assert names==expected
        details=client.post('/api/road-details',json={'id':rows[0]['id']})
        assert details.status_code==200 and details.get_json()['heatmap']
        statuses={}
        for endpoint in ('/api/roads?bbox=-105.6,39.5,-105,40.1','/api/roads/stale','/api/search?q=Golden','/api/coverage'):
            unavailable=client.get(endpoint);assert unavailable.status_code==503,(endpoint,unavailable.get_json())
            assert unavailable.get_json()['error']=='not_available'
            statuses[endpoint]=unavailable.get_json()['reason']
        report[db]={'legacy_order':names,'legacy_detail_heatmap':True,'new_api_503':statuses}
    for db in ('serpe_a1_no_trgm','serpe_a1_indexless'):
        os.environ['DATABASE_URL']=base+db;legacy.reset_engine_cache()
        with patch.object(geo,'suggest_places',return_value=[]):response=client.get('/api/search?q=Pair')
        assert response.status_code==200,response.get_json()
        body=response.get_json();assert body['road_search_mode']=='ilike'
        assert any(r['id']=='fixture-parent' and len(r['sections'])==2 for r in body['roads'])
        report[db]={'ilike_fallback':True,'grouped_search':True}
    os.environ['DATABASE_URL']=base+'serpe_a1_colorado';legacy.reset_engine_cache()
    url='/api/roads?bbox=-106.4,38.5,-104.0,41.1&zoom=8'
    response=client.get(url,headers={'Accept-Encoding':'gzip'})
    assert response.status_code==200,response.data[:500]
    assert response.headers.get('Content-Encoding')=='gzip'
    assert len(response.data)<=2*1024*1024,len(response.data)
    body=json.loads(gzip.decompress(response.data));assert body['roads']
    for name,value in [('roads',body),('coverage',client.get('/api/coverage').get_json())]:
        (args.output_dir/(name+'-sample.json')).write_text(json.dumps(value,indent=2)+'\n')
    selected=body['roads'][0]['id']
    detail=client.get('/api/roads/'+selected)
    assert detail.status_code==200,detail.get_json()
    assert detail.get_json()['display_runs'] and detail.get_json()['heatmap_segments']
    assert 'hairpin_count' not in detail.get_json()
    (args.output_dir/'detail-sample.json').write_text(json.dumps(detail.get_json(),indent=2)+'\n')
    with patch.object(geo,'suggest_places',return_value=[{'id':'mock-pelias-golden','label':'Golden, Colorado','center':[-105.2,39.7]}]):
        search=client.get('/api/search?q=Golden')
    assert search.status_code==200 and search.get_json()['roads'],search.get_json()
    (args.output_dir/'search-sample.json').write_text(json.dumps(search.get_json(),indent=2)+'\n')
    report['colorado']={'front_range_bbox':[-106.4,38.5,-104,41.1],'zoom':8,'count':body['count'],
                        'rows':len(body['roads']),'gzip_bytes':len(response.data),
                        'raw_bytes':len(gzip.decompress(response.data)),'within_2MiB':True,
                        'places_mocked':True,'detail_id':selected}
    (args.output_dir/'api-proof.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
