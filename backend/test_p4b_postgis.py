"""Destructive integration confined to the new P4b fixture database."""
import json
import os
from pathlib import Path
import subprocess
import geopandas as gpd
import pytest
from sqlalchemy import text
from pipeline import load_roads_to_postgis as loader
from pipeline.replace_roads import replace_dataset
from pipeline.delete_first_roads import delete_first
from pipeline import backup_manifest
from pipeline.browse_api_fixture import fixture_rows

pytestmark=pytest.mark.postgis
ROOT=Path(__file__).resolve().parents[1]
URL='postgresql://serpe:serpe_dev_password@127.0.0.1:55483/serpe_p4b_test'
BIN='/opt/homebrew/opt/libpq/bin/'

def psql(sql,db='serpe_p4b_test',transaction=True):
    command=['docker','exec','-i','serpe-postgis-p4b-int83','psql','-U','serpe','-d',db,'-v','ON_ERROR_STOP=1']
    if transaction:command.append('-1')
    return subprocess.run(command,input=sql,text=True,check=True,capture_output=True)

@pytest.fixture
def data(tmp_path,monkeypatch):
    if os.environ.get('SERPE_P4B_TESTS')!='1':pytest.skip('Use run_p4b_integration.py on fixed local P4b container')
    psql('drop database if exists serpe_p4b_test with (force);',db='postgres',transaction=False)
    subprocess.run(['docker','exec','serpe-postgis-p4b-int83','createdb','-U','serpe','serpe_p4b_test'],check=True,capture_output=True)
    for migration in sorted((ROOT/'backend/migrations').glob('00[1-9]_*.sql')):psql(migration.read_text())
    engine=loader.make_engine(URL)
    rows=fixture_rows()[3:11]
    rows[2]['lanes_min']=None  # Parquet/pandas represents other nullable integers as 2.0.
    old=tmp_path/'old.parquet';new=tmp_path/'new.parquet';coverage=tmp_path/'coverage.geojson'
    gpd.GeoDataFrame(rows[:3],crs=4326).to_parquet(old,index=False)
    gpd.GeoDataFrame(rows[1:],crs=4326).to_parquet(new,index=False)
    coverage.write_text(json.dumps({'type':'Feature','properties':{'name':'fixture'},'geometry':{
      'type':'Polygon','coordinates':[[[-109,37],[-102,37],[-102,41],[-109,41],[-109,37]]]}}))
    replace_dataset(engine,old,coverage,'test',batch_size=2)
    monkeypatch.setenv('DATABASE_URL',URL);monkeypatch.setenv('SERPE_DATA_SOURCE','postgis')
    monkeypatch.setenv('SERPE_ENABLE_PARQUET_FALLBACK','false')
    yield engine,new,coverage,tmp_path
    engine.dispose()

def migrate():psql((ROOT/'backend/migrations/010_lean_road_storage.sql').read_text())

def backup(data):
    engine,_,_,tmp_path=data
    return backup_manifest.create(engine,tmp_path/'before.dump',BIN+'pg_dump',BIN+'pg_restore')

def test_010_preserves_http_contract_and_old_loaders(data):
    engine,new,coverage,_=data
    from core import road_repository
    from api.main import app
    client=app.test_client()
    endpoints=['/api/coverage','/api/roads?bbox=-109,37,-102,41&zoom=9&paved_only=0&min_step=1','/api/search?q=Test']
    def capture():
        road_repository.reset_engine_cache()
        output={path:(r.status_code,r.get_json()) for path in endpoints for r in [client.get(path)]}
        roads=output[endpoints[1]][1]['roads'];assert roads
        for row in roads:
            r=client.get('/api/roads/'+row['id']);assert r.status_code==200
            output[row['id']]=r.get_json()
            r=client.post('/api/road-details',json={'road_id':row['uuid_id']});assert r.status_code==200
            output[row['uuid_id']]=r.get_json()
        return output
    before=capture();migrate();assert capture()==before
    run,count=replace_dataset(engine,new,coverage,'test',batch_size=2)
    assert count==7
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from road_details where full_geom is not null')).scalar_one()==0
        assert conn.execute(text("select relkind from pg_class where oid='road_search'::regclass")).scalar_one()=='v'
        assert conn.execute(text("select pg_typeof(bbox)::text from roads limit 1")).scalar_one()=='box2d'

def test_delete_first_backup_gate_failure_restart_and_census(data):
    engine,new,coverage,_=data
    manifest=backup(data);migrate()
    with pytest.raises(ValueError):delete_first(engine,new,coverage,'test',None,'owner')
    with pytest.raises(ValueError):delete_first(engine,new,coverage,'test',manifest,'')
    def fail(phase,n):
        if phase=='after_copy_batch' and n>=2:raise RuntimeError('injected copy interruption')
    with pytest.raises(RuntimeError,match='interruption'):
        delete_first(engine,new,coverage,'test',manifest,'owner-test',batch_size=2,pg_restore=BIN+'pg_restore',failpoint=fail)
    with engine.connect() as conn:
        run=str(conn.execute(text("select run_id from road_delete_runs where phase='failed'")).scalar_one())
        assert conn.execute(text('select count(*) from roads')).scalar_one()==2
        assert not conn.execute(text('select valid from road_dataset_census')).scalar_one()
    result,count=delete_first(engine,new,coverage,'test',manifest,'owner-test',batch_size=3,resume_run=run,pg_restore=BIN+'pg_restore')
    assert result==run and count==7
    with engine.connect() as conn:
        census=conn.execute(text('select valid,payload from road_dataset_census')).one()
        assert census.valid and census.payload['road_count']==7 and census.payload['pipeline_run_id']==run
        assert census.payload['row_counts']['road_search']==7
        run_manifest=conn.execute(text('select manifest from road_delete_runs where run_id=cast(:run as uuid)'),{'run':run}).scalar_one()
        assert run_manifest['published_counts_by_highway']=={'secondary':7}
        assert conn.execute(text('select count(*) from road_details where full_geom is not null')).scalar_one()==0
    with pytest.raises(ValueError,match='unpublished'):
        delete_first(engine,new,coverage,'test',manifest,'owner-test',resume_run=run,pg_restore=BIN+'pg_restore')

def test_delete_first_rejects_corrupt_backup_and_shrinking_coverage(data):
    engine,new,coverage,tmp_path=data
    manifest=backup(data);migrate()
    original=json.loads(manifest.read_text());bad=tmp_path/'bad.json'
    bad.write_text(json.dumps({**original,'sha256':'0'*64}))
    with pytest.raises(ValueError,match='checksum'):
        delete_first(engine,new,coverage,'test',bad,'owner',pg_restore=BIN+'pg_restore')
    small=tmp_path/'small.json';small.write_text(json.dumps({'type':'Feature','properties':{},'geometry':{
      'type':'Polygon','coordinates':[[[-106,39],[-105,39],[-105,40],[-106,40],[-106,39]]]}}))
    with pytest.raises(ValueError,match='D9'):
        delete_first(engine,new,small,'test',manifest,'owner',pg_restore=BIN+'pg_restore')
    with engine.connect() as conn:assert conn.execute(text('select count(*) from roads')).scalar_one()==3


def test_legacy_d9_checks_each_road_not_bounding_box(data):
    engine,_,_,_=data
    from shapely.geometry import box, mapping
    from shapely.ops import unary_union
    from pipeline.delete_first_roads import coverage_guard
    feature=lambda g:{'type':'Feature','properties':{},'geometry':mapping(g)}
    with engine.connect() as conn:
        from shapely import wkt
        lines=[wkt.loads(row[0]) for row in conn.execute(text('select ST_AsText(geom) from roads order by id'))]
        assert len(lines)==3
        # Coverage hugging each legacy road covers every road but not their joint
        # bounding box: the national-extent case a box test wrongly refused.
        around=[line.buffer(.0005) for line in lines]
        hugging=unary_union(around)
        assert not hugging.covers(box(*unary_union(lines).bounds))
        conn.execute(text('delete from coverage_areas'))
        coverage_guard(conn,feature(hugging))
        missing=unary_union([a for a in around[1:] if not a.intersects(lines[0])])
        assert not missing.is_empty and not missing.intersects(lines[0])
        with pytest.raises(ValueError,match=r'D9: [12] legacy roads'):coverage_guard(conn,feature(missing))
        conn.rollback()


def test_live_validation_is_serial_and_catches_broken_links(data):
    engine,_,_,_=data
    from pipeline.delete_first_roads import validate_live
    with engine.connect() as conn:
        run=str(conn.execute(text('select distinct pipeline_run_id from roads')).scalar_one())
        first,second=[r[0] for r in conn.execute(text('select stable_id from roads order by id limit 2'))]
        conn.execute(text("""update roads set path_id='chain',section_count=2,
          section_index=case when stable_id=:a then 1 else 2 end,
          prev_section_id=case when stable_id=:b then :a end,next_section_id=case when stable_id=:a then :b end
          where stable_id in (:a,:b)"""),{'a':first,'b':second})
        validate_live(conn,run,3)
        assert conn.execute(text('show max_parallel_workers_per_gather')).scalar_one()=='0'
        assert conn.execute(text('show jit')).scalar_one()=='off'
        conn.execute(text("update roads set prev_section_id='elsewhere' where stable_id=:b"),{'b':second})
        with pytest.raises(ValueError,match='broken section links: 2'):validate_live(conn,run,3)
        conn.rollback()
        conn.execute(text("update roads set next_section_id='dangling' where stable_id=:a"),{'a':first})
        with pytest.raises(ValueError,match='section ends: 1'):validate_live(conn,run,3)
        conn.rollback()


def test_real_payload_seed_into_005_preserves_legacy_details(tmp_path):
    if os.environ.get('SERPE_P4B_TESTS')!='1':pytest.skip('Use fixed local P4b integration runner')
    name='serpe_p4b_seed_test'
    psql('drop database if exists '+name+' with (force);',db='postgres',transaction=False)
    subprocess.run(['docker','exec','serpe-postgis-p4b-int83','createdb','-U','serpe',name],check=True,capture_output=True)
    for migration in sorted((ROOT/'backend/migrations').glob('00[1-5]_*.sql')):psql(migration.read_text(),db=name)
    rows=fixture_rows()[3:7];rows[1]['lanes_min']=None
    source=tmp_path/'legacy.parquet'
    gpd.GeoDataFrame(rows,crs=4326).to_parquet(source,index=False)
    from pipeline.seed_legacy_rehearsal import seed,fingerprints
    db=loader.make_engine(URL.replace('serpe_p4b_test',name))
    result=seed(db,source,batch_size=2)
    assert result['rows']==4
    assert all(row['rows']==4 for key,row in fingerprints(db).items() if key!='pipeline_runs')
    with db.connect() as conn:
        assert conn.execute(text('select bool_and(ST_Equals(r.geom,d.full_geom)) from roads r join road_details d on r.id=d.road_id')).scalar_one()
        assert conn.execute(text('select bool_and(heatmap_segments is not null) from road_details')).scalar_one()
        assert conn.execute(text('select status from pipeline_runs')).scalar_one()=='completed'
    with pytest.raises(ValueError,match='empty'):seed(db,source)
    db.dispose()


def test_delete_first_applies_010_011_after_truncate_on_empty_tables(data):
    """A2: TRUNCATE runs before 010's rewrite, so it never touches legacy rows."""
    engine,new,coverage,_=data
    manifest=backup(data)
    migrations=[ROOT/'backend/migrations/010_lean_road_storage.sql',ROOT/'backend/migrations/011_browse_serving.sql']
    seen=[]
    def failpoint(phase,count):
        if phase=='after_migration':
            with engine.connect() as conn:
                seen.append(conn.execute(text('select count(*) from roads')).scalar_one())
    run,count=delete_first(engine,new,coverage,'test',manifest,'owner-test',batch_size=3,pg_restore=BIN+'pg_restore',
                           failpoint=failpoint,migrations=migrations)
    assert count==7 and seen==[0,0]  # Both migrations saw empty tables.
    with engine.connect() as conn:
        assert conn.execute(text('select exists(select 1 from road_storage_version where version=10)')).scalar_one()
        assert conn.execute(text("select relkind from pg_class where relname='road_search'")).scalar_one()=='v'
        census=conn.execute(text('select valid,payload from road_dataset_census')).one()
        assert census.valid and census.payload['browse_serving']['rows']==conn.execute(text('select count(*) from road_browse')).scalar_one()==7
        record=conn.execute(text('select manifest from road_delete_runs where run_id=cast(:run as uuid)'),{'run':run}).scalar_one()
        assert [m['name'] for m in record['migrations_after_truncate']]==['010_lean_road_storage.sql','011_browse_serving.sql']
        # Index set was captured after the migrations, so 010's indexes survive the drop/recreate.
        names={i['name'] for i in record['indexes']}
        assert 'road_search_peak_density_idx' in names and 'roads_bbox_gix' in names
        assert conn.execute(text("select count(*) from pg_indexes where indexname in ('road_search_peak_density_idx','roads_bbox_gix')")).scalar_one()==2
