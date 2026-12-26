#!/usr/bin/env python3
"""Rehearse the production runbook on NEW databases in the fixed P4 container.

No arbitrary URL is accepted. All created databases have a serpe_p4_walk prefix.
Leaves backup, reports and databases intact as evidence.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import geopandas as gpd
from sqlalchemy import text

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'backend'))
from pipeline import load_roads_to_postgis as loader
from pipeline.browse_api_fixture import fixture_rows
from pipeline.production_load_precheck import inventory


def main():
    for key in list(os.environ):
        if key.startswith('PG'):del os.environ[key]
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--pg-bin',type=Path,required=True)
    args=parser.parse_args();out=args.output_dir.resolve()
    if out.exists():raise ValueError('Choose a fresh evidence output directory')
    out.mkdir(parents=True)
    env={k:v for k,v in os.environ.items() if not k.startswith('PG')}
    env['MPLCONFIGDIR']=str(out/'mplconfig')
    stem='serpe_p4_walk_'+str(int(time.time()))
    urls={key:'postgresql://serpe:serpe_dev_password@127.0.0.1:55476/'+stem+suffix
          for key,suffix in [('main',''),('rehearsal','_rehearsal'),('recovery','_recovery')]}
    tools={name:str(args.pg_bin/name) for name in ('psql','pg_dump','pg_restore')}
    commands=[]
    def run(name,command,url=None):
        local_env={**env,**({'DATABASE_URL':url} if url else {})}
        with (out/(name+'.log')).open('w') as log:
            subprocess.run(command,cwd=ROOT,env=local_env,stdout=log,stderr=subprocess.STDOUT,check=True)
        commands.append({'name':name,'command':[part.replace(url,'<fixed-local-url>') if url else part for part in command]})
        print('PASS '+name,flush=True)
    for url in urls.values():
        database=url.rsplit('/',1)[-1]
        subprocess.run(['docker','exec','serpe-postgis-p4-int74','createdb','-U','serpe',database],check=True,capture_output=True)
    for migration in sorted((ROOT/'backend/migrations').glob('00[1-5]_*.sql')):
        run('initial-'+migration.stem,[tools['psql'],'-v','ON_ERROR_STOP=1',urls['main'],'-f',str(migration)],urls['main'])
    engine=loader.make_engine(urls['main'])
    def content(db):
        with db.connect() as conn:
            return {table:conn.execute(text(f'select jsonb_agg(to_jsonb(t) order by to_jsonb(t)::text) from {table} t')).scalar_one()
                    for table in ('roads','road_details','road_search')}
    with engine.begin() as conn:
        legacy=conn.execute(text("""insert into pipeline_runs(source_name,highway_classes,pipeline_version,status,road_count,finished_at)
          values('old-geometry-hash',array['primary'],'legacy-v1','completed',1,now()) returning id""")).scalar_one()
        road=conn.execute(text("""insert into roads(stable_id,pipeline_run_id,road_name,highway,region,length_m,length_mi,
          avg_speed_kph,fd_overall,fd_peak,curvature_avg,curvature_peak,score,geom,geom_simplified,bbox,center)
          select 'legacy-stale',:run,'Legacy Road','primary','CO',10000,6.2,70,1.1,1.3,.004,.02,1.3,
          g,g,ST_Envelope(g),ST_Centroid(g) from (select ST_GeomFromText('LINESTRING(-105.4 39.7,-105.35 39.72,-105.3 39.7)',4326) g) x returning id"""),{'run':legacy}).scalar_one()
        conn.execute(text("insert into road_details(road_id,full_geom) select id,geom from roads where id=:id"),{'id':road})
        conn.execute(text('''insert into road_search(road_id,road_name,highway,region,length_mi,avg_speed_kph,fd_overall,fd_peak,
          curvature_avg,curvature_peak,score,bbox,center) select id,road_name,highway,region,length_mi,avg_speed_kph,fd_overall,fd_peak,
          curvature_avg,curvature_peak,score,bbox,center from roads'''))
    before=inventory(engine)
    before_content=content(engine)
    assert before['ready_for_006'] and not before['ready_for_replace']
    (out/'before.json').write_text(json.dumps(before,indent=2)+'\n')
    run('precheck-before',[sys.executable,'backend/pipeline/production_load_precheck.py','--output',str(out/'before-cli.json')],urls['main'])
    backup=out/'before.dump'
    run('backup',[tools['pg_dump'],'--format=custom','--no-owner','--no-privileges','--file',str(backup),'--dbname',urls['main']],urls['main'])
    run('backup-list',[tools['pg_restore'],'--list',str(backup)])
    run('backup-hash',['shasum','-a','256',str(backup)])
    restore=[tools['pg_restore'],'--no-owner','--no-privileges','--exit-on-error','--single-transaction']
    run('restore-rehearsal',[*restore,'--dbname',urls['rehearsal'],str(backup)],urls['rehearsal'])
    rehearsal=loader.make_engine(urls['rehearsal']);restored=inventory(rehearsal)
    assert restored['row_counts']==before['row_counts'] and restored['active_runs']==before['active_runs']
    assert content(rehearsal)==before_content
    for migration in sorted((ROOT/'backend/migrations').glob('00[6-9]_*.sql')):
        run('migrate-'+migration.stem,[tools['psql'],'-v','ON_ERROR_STOP=1',urls['main'],'-f',str(migration)],urls['main'])
    run('precheck-migrated',[sys.executable,'backend/pipeline/production_load_precheck.py','--output',str(out/'migrated.json')],urls['main'])
    run('initialize-census',[sys.executable,'backend/pipeline/dataset_census.py'],urls['main'])
    rows=fixture_rows()[:400]
    source=out/'fixture.parquet';coverage=out/'coverage.geojson'
    gpd.GeoDataFrame(rows,crs=4326).to_parquet(source,index=False)
    coverage.write_text(json.dumps({'type':'Feature','properties':{'name':'local-walkthrough'},'geometry':{
      'type':'Polygon','coordinates':[[[-109,37],[-102,37],[-102,41],[-109,41],[-109,37]]]}}))
    command=[sys.executable,'backend/pipeline/load_roads_to_postgis.py','--replace','--input',str(source),
      '--coverage',str(coverage),'--region','local-walkthrough','--batch-size','100']
    run('stage-only',[*command,'--stage-only'],urls['main'])
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from roads')).scalar_one()==1
        run_id=str(conn.execute(text("select id from pipeline_runs where status='staged'")).scalar_one())
    run('inspect-stage',[tools['psql'],'-v','ON_ERROR_STOP=1',urls['main'],'-c',
      'select p.id,p.status,p.road_count,x.staged_count,x.manifest from pipeline_runs p join road_replace_runs x on x.run_id=p.id order by p.started_at desc limit 5;'],urls['main'])
    run('publish',[*command,'--resume-run',run_id],urls['main'])
    after=inventory(engine)
    assert after['row_counts']['roads']==400 and after['active_runs']==[{'pipeline_run_id':run_id,'roads':400}]
    assert after['dataset_census']['valid'] and after['dataset_census']['payload']['pipeline_run_id']==run_id
    run('precheck-after',[sys.executable,'backend/pipeline/production_load_precheck.py','--output',str(out/'after.json')],urls['main'])
    run('validate',[sys.executable,'backend/pipeline/validate_postgis_roads.py','--known-road','Test Road 003'],urls['main'])
    run('profile',[sys.executable,'backend/pipeline/profile_postgis_discovery.py','--mode','browse','--measure-only','--iterations','30','--output',str(out/'profile.json')],urls['main'])
    # Same HTTP contracts as the runbook, local Flask instead of Render origins.
    os.environ.update(env);os.environ['DATABASE_URL']=urls['main'];os.environ['SERPE_DATA_SOURCE']='postgis';os.environ['SERPE_ENABLE_PARQUET_FALLBACK']='false'
    from core import road_repository,geocoding_service
    road_repository.reset_engine_cache()
    from api.main import app
    client=app.test_client();http={}
    for path in ('/api/status','/api/coverage','/api/roads?bbox=-106.4,38.5,-104,41.1&zoom=8','/api/search?q=Test%20Road%20003','/api/roads/fixture-003'):
        response=client.get(path);assert response.status_code==200,(path,response.get_json());http[path]=response.status_code
    assert client.get('/api/status').get_json()['postgis']['dataset']['pipeline_run_id']==run_id
    served=client.get('/api/roads?bbox=-106.4,38.5,-104,41.1&zoom=8').get_json()['roads']
    assert served and served[0]['geometry']['type']=='LineString' and served[0]['label_step'] in (1,2,3,4,5)
    assert client.get('/api/search?q=Test%20Road%20003').get_json()['roads']
    for path,data in [('/api/discover-roads',{'bbox':[-106.4,38.5,-104,41.1],'min_len':5,'min_speed':20,'max_roads':10}),
                      ('/api/road-details',{'road_id':'fixture-003'})]:
        response=client.post(path,json=data);assert response.status_code==200,response.get_json();http[path]=200
    geocoding_service._cache_put(geocoding_service.normalize_place('Golden, CO, USA'),(-106.4,38.5,-104,41.1))
    response=client.post('/api/load-roads',json={'place':'Golden, CO, USA','min_len':5,'min_speed':20,'max_roads':10})
    assert response.status_code==200;http['/api/load-roads (local cached geocode)']=200
    run('prune',[tools['psql'],'-v','ON_ERROR_STOP=1',urls['main'],'-v',f'run_id={run_id}','-f','backend/pipeline/prune_replacement.sql'],urls['main'])
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from road_replace_staging where pipeline_run_id=cast(:run as uuid)'),{'run':run_id}).scalar_one()==0
    for table in ('roads','road_details','road_search','road_replace_staging'):
        run('vacuum-'+table,[tools['psql'],'-v','ON_ERROR_STOP=1',urls['main'],'-c',f'vacuum (analyze) {table};'],urls['main'])
    run('rollback-restore',[*restore,'--dbname',urls['recovery'],str(backup)],urls['recovery'])
    recovery=loader.make_engine(urls['recovery']);rollback=inventory(recovery)
    assert rollback['row_counts']==before['row_counts'] and rollback['active_runs']==before['active_runs']
    assert rollback['schema_capabilities']==before['schema_capabilities']
    assert content(recovery)==before_content
    os.environ['DATABASE_URL']=urls['recovery'];road_repository.reset_engine_cache()
    assert client.get('/api/coverage').status_code==503
    old_status=client.get('/api/status').get_json()['postgis']
    assert old_status['available'] and old_status['dataset'] is None and old_status['dataset_reason']=='census_not_available'
    assert rollback['active_runs']==[{'pipeline_run_id':str(legacy),'roads':1}]
    old_roads=client.post('/api/discover-roads',json={'bbox':[-106.4,38.5,-104,41.1],'min_len':5,'min_speed':20,'max_roads':10})
    assert old_roads.status_code==200 and old_roads.get_json()['roads'][0]['id']==str(road)
    report={'old_run':str(legacy),'published_run':run_id,'backup_sha256':hashlib.sha256(backup.read_bytes()).hexdigest(),
      'backup_content_sha256':hashlib.sha256(json.dumps(before_content,sort_keys=True).encode()).hexdigest(),
      'before':before,'after':after,'rollback':rollback,'http':http,'commands':commands,
      'limits':'Local transport fixture; no Render access or live ORS verification. Render dashboard/PITR steps remain owner actions.'}
    (out/'walkthrough.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':True,'report':str(out/'walkthrough.json'),'commands':len(commands)},indent=2))


if __name__=='__main__':main()
