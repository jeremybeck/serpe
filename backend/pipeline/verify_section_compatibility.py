#!/usr/bin/env python3
"""Read-only proof against isolated local P3 compatibility databases on55474."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    for key in list(os.environ):
        if key.startswith('PG'):
            del os.environ[key]
    base='postgresql://serpe:serpe_dev_password@127.0.0.1:55474/'
    os.environ.update(SERPE_DATA_SOURCE='postgis',SERPE_ENABLE_PARQUET_FALLBACK='false',DATABASE_URL=base+'serpe_p3_legacy',
                      MPLCONFIGDIR=str(Path(__file__).resolve().parents[1]/'data/p3/mplconfig'))
    from core import road_repository, geocoding_service
    from core.section_config import SECTION_FIELDS
    from core.score_config import SCORE_COLUMNS
    from api.main import app
    from shapely.geometry import shape,Point
    import psycopg
    geocoding_service._cache_put(geocoding_service.normalize_place('Golden, CO, USA'),(-105.6,39.55,-105.05,40.18))
    client=app.test_client();report={}
    common=dict(bbox=[-105.6,39.55,-105.05,40.18],min_len=0,min_speed=0,max_roads=10)
    for db in ('serpe_p3_legacy','serpe_p3_pre008','serpe_p3_null'):
        os.environ['DATABASE_URL']=base+db
        road_repository.reset_engine_cache()
        assert client.get('/api/status').status_code==200
        assert client.post('/api/load-roads',json={'place':'Golden, CO, USA'}).status_code==200
        response=client.post('/api/discover-roads',json=common)
        assert response.status_code==200,response.get_json()
        rows=response.get_json()['roads']
        expected=['Legacy sharp'] if db.endswith('legacy') else ['Best two-mile road','Legacy sharp']
        assert [r['road_name'] for r in rows]==expected
        assert not any('section_id' in r or 'subtitle' in r for r in rows)
        details=client.post('/api/road-details',json={'road_id':rows[0]['id']})
        assert details.status_code==200,details.get_json()
        assert 'section_id' not in details.get_json() and details.get_json()['heatmap']
        coverage=client.get('/api/coverage')
        assert coverage.status_code==200 and coverage.get_json()['available'] is False
        report[db]={'order':expected,'optional_section_fields_absent':True,'heatmap_present':True,'coverage_available':False}
    os.environ['DATABASE_URL']=base+'serpe_p3_colorado';road_repository.reset_engine_cache()
    with psycopg.connect(base+'serpe_p3_colorado') as conn:
        total,paths=conn.execute('select count(*),count(distinct path_id) from roads').fetchone()
        assert total==145043 and paths==144914
        mismatch=conn.execute('select count(*) from roads r join road_search s on s.road_id=r.id where '+
            ' or '.join(f'r.{key} is distinct from s.{key}' for key in (*SECTION_FIELDS,*SCORE_COLUMNS))).fetchone()[0]
        assert mismatch==0
        invalid=conn.execute('select count(*) from roads where not ST_IsValid(geom) or section_id is null or stable_id<>section_id').fetchone()[0]
        assert invalid==0
        links=conn.execute('''select count(*) from roads r left join roads n on n.stable_id=r.next_section_id
          where r.next_section_id is not null and (n.id is null or n.prev_section_id is distinct from r.section_id
          or n.path_id is distinct from r.path_id or n.section_index<>r.section_index+1)''').fetchone()[0]
        assert links==0
        run=conn.execute('select id::text,status,road_count from pipeline_runs order by started_at desc limit 1').fetchone()
        assert run[1:] == ('completed',total)
        report['database']={'rows':total,'paths':paths,'search_field_mismatches':mismatch,'invalid_geometry_or_identity':invalid,
                            'broken_next_links':links,'completed_run':run[0]}
    coverage=client.get('/api/coverage')
    assert coverage.status_code==200,coverage.get_json()
    features=coverage.get_json()['features'];assert features
    denver=any(shape(f['geometry']).covers(Point(-104.9903,39.7392)) for f in features)
    chicago=any(shape(f['geometry']).covers(Point(-87.6298,41.8781)) for f in features)
    assert denver and not chicago
    details=client.post('/api/road-details',json={'road_name':'Golden Gate Canyon Road'})
    assert details.status_code==200,details.get_json()
    body=details.get_json()
    assert body['subtitle']=='CO-46 · Jefferson Co., CO',body
    assert body['section_id']==body['path_id'] and body['section_count']==1
    assert body['display_runs'] and body['heatmap'] and 'hairpin' not in json.dumps(body)
    discovery=client.post('/api/discover-roads',json={**common,'max_roads':50})
    assert discovery.status_code==200,discovery.get_json()
    rows=discovery.get_json()['roads'];assert rows and all('subtitle' in r for r in rows)
    report['serpe_p3_colorado']={'coverage_contains_denver':denver,'coverage_contains_chicago':chicago,
                               'co46_subtitle':body['subtitle'],'section_id':body['section_id'],
                               'stored_runs':len(body['display_runs']),'discovery_section_fields':len(rows)}
    args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
