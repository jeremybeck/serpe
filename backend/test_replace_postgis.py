"""Destructive integration tests confined to the dedicated P4 fixture database."""
import json
import os
from pathlib import Path
import subprocess

import geopandas as gpd
import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from pipeline import load_roads_to_postgis as loader
from pipeline.replace_roads import replace_dataset
from pipeline.browse_api_fixture import fixture_rows

pytestmark=pytest.mark.postgis
ROOT=Path(__file__).resolve().parents[1]
URL='postgresql://serpe:serpe_dev_password@127.0.0.1:55476/serpe_p4_test'


@pytest.fixture(scope='module')
def engine():
    if os.environ.get('SERPE_P4_TESTS') != '1':
        pytest.skip('Run python backend/pipeline/run_p4_integration.py for the fixed P4 container')
    for key in list(os.environ):
        if key.startswith('PG'):
            del os.environ[key]
    command=['docker','exec','-i','serpe-postgis-p4-int74','psql','-U','serpe','-v','ON_ERROR_STOP=1']
    subprocess.run([*command,'-d','postgres'],input="SELECT 'CREATE DATABASE serpe_p4_test' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname='serpe_p4_test')\\gexec\n",text=True,check=True,capture_output=True)
    for migration in sorted((ROOT/'backend/migrations').glob('[0-9][0-9][0-9]_*.sql')):
        subprocess.run([*command,'-d','serpe_p4_test'],input=migration.read_text(),text=True,check=True,capture_output=True)
    db=loader.make_engine(URL)
    yield db
    db.dispose()


@pytest.fixture
def data(engine,tmp_path):
    with engine.begin() as conn:
        conn.execute(text('truncate roads,road_details,road_search,road_segments,coverage_areas,pipeline_runs cascade'))
        # These tables may not exist until the first replacement attempt.
        if conn.execute(text("select to_regclass('road_replace_staging')")).scalar_one():
            conn.execute(text('truncate road_replace_staging,road_replace_runs'))
    rows=fixture_rows()[3:11] # Independent complete single-section paths.
    old=tmp_path/'old.parquet';new=tmp_path/'new.parquet';coverage=tmp_path/'coverage.geojson'
    gpd.GeoDataFrame(rows[:3],crs=4326).to_parquet(old,index=False)
    gpd.GeoDataFrame(rows[1:],crs=4326).to_parquet(new,index=False)
    coverage.write_text(json.dumps({'type':'Feature','properties':{'name':'fixture'},'geometry':{
      'type':'Polygon','coordinates':[[[-109,37],[-102,37],[-102,41],[-109,41],[-109,37]]]}}))
    return old,new,coverage


def snapshot(engine):
    with engine.begin() as conn:
        # Compare actual content, including UUIDs and timestamps, not only counts.
        return {table:conn.execute(text(f'select jsonb_agg(to_jsonb(t) order by to_jsonb(t)::text) from {table} t')).scalar_one()
                for table in ('roads','road_details','road_search','road_segments','coverage_areas')}


def seed(engine,data):
    old,_,coverage=data
    run,count=replace_dataset(engine,old,coverage,'test',batch_size=1)
    with engine.begin() as conn:
        conn.execute(text("insert into road_segments(stable_id,road_id,pipeline_run_id) select 'stale-routing',id,pipeline_run_id from roads limit 1"))
    return run


def test_mid_stage_failure_leaves_previous_run_byte_for_byte_live_and_resumes(engine,data):
    old_run=seed(engine,data);before=snapshot(engine)
    def fail(phase,count):
        if phase=='after_stage_batch' and count>=2:
            assert snapshot(engine)==before
            raise RuntimeError('injected mid-load failure')
    with pytest.raises(RuntimeError,match='injected'):
        replace_dataset(engine,data[1],data[2],'test',batch_size=2,failpoint=fail)
    assert snapshot(engine)==before
    with engine.begin() as conn:
        failed=conn.execute(text("select id from pipeline_runs where status='failed'")).scalar_one()
        assert conn.execute(text('select count(*) from road_replace_staging where pipeline_run_id=:run'),{'run':failed}).scalar_one()==2
    run,count=replace_dataset(engine,data[1],data[2],'test',batch_size=3,resume_run=str(failed))
    assert count==7 and run!=old_run
    with engine.begin() as conn:
        assert conn.execute(text('select count(*) from roads where pipeline_run_id<>cast(:run as uuid)'),{'run':run}).scalar_one()==0
        assert conn.execute(text('select count(*) from road_segments')).scalar_one()==0
        assert conn.execute(text('select count(*) from roads')).scalar_one()==7
        assert conn.execute(text('select count(*) from road_details')).scalar_one()==7
        assert conn.execute(text('select count(*) from road_search')).scalar_one()==7


def test_failure_after_live_writes_rolls_back_every_serving_table(engine,data):
    seed(engine,data);before=snapshot(engine)
    def fail(phase,_):
        if phase=='after_live_upsert':
            # An independent reader still sees every old field while publication is open.
            assert snapshot(engine)==before
            raise RuntimeError('injected publication failure')
    with pytest.raises(RuntimeError,match='publication failure'):
        replace_dataset(engine,data[1],data[2],'test',batch_size=2,failpoint=fail)
    assert snapshot(engine)==before


def test_stage_only_then_publish_and_refuse_changed_artifact(engine,data):
    seed(engine,data);before=snapshot(engine)
    run,count=replace_dataset(engine,data[1],data[2],'test',stage_only=True)
    assert count==7 and snapshot(engine)==before
    with pytest.raises(ValueError,match='identical'):
        replace_dataset(engine,data[0],data[2],'test',resume_run=run)
    assert snapshot(engine)==before
    replace_dataset(engine,data[1],data[2],'test',resume_run=run)
    with pytest.raises(ValueError,match='unpublished'):
        replace_dataset(engine,data[1],data[2],'test',resume_run=run)


def test_duplicate_ids_or_partial_scores_cannot_publish(engine,data,tmp_path):
    seed(engine,data);before=snapshot(engine)
    for kind in ('duplicate','partial','runs'):
        rows=fixture_rows()[3:6]
        if kind=='duplicate':rows.append(rows[0])
        elif kind=='partial':rows[-1]['peak_density']=None
        else:rows[-1]['display_runs']=json.dumps([[1,rows[-1]['scored_length_m'],3]])
        path=tmp_path/f'{kind}.parquet';gpd.GeoDataFrame(rows,crs=4326).to_parquet(path,index=False)
        with pytest.raises(IntegrityError if kind=='duplicate' else ValueError):
            replace_dataset(engine,path,data[2],'test',batch_size=1)
        assert snapshot(engine)==before


def test_broken_links_or_invalid_coverage_cannot_publish(engine,data,tmp_path):
    seed(engine,data);before=snapshot(engine)
    rows=fixture_rows()[3:6];rows[0]['next_section_id']='missing'
    path=tmp_path/'broken.parquet';gpd.GeoDataFrame(rows,crs=4326).to_parquet(path,index=False)
    with pytest.raises(ValueError,match='broken section links'):
        replace_dataset(engine,path,data[2],'test')
    data[2].write_text('{"type":"Feature","geometry":{"type":"Polygon","coordinates":[]}}')
    with pytest.raises(ValueError,match='Coverage'):
        replace_dataset(engine,data[1],data[2],'test')
    assert snapshot(engine)==before


def test_status_reports_active_rows_not_a_new_failed_attempt(engine,data,monkeypatch):
    active=seed(engine,data)
    monkeypatch.setenv('DATABASE_URL',URL)
    monkeypatch.setenv('SERPE_DATA_SOURCE','postgis')
    from core import road_repository
    from api.main import app
    road_repository.reset_engine_cache()
    def fail(*_):raise RuntimeError('injected')
    with pytest.raises(RuntimeError):replace_dataset(engine,data[1],data[2],'test',failpoint=fail)
    status=app.test_client().get('/api/status').get_json()['postgis']['dataset']
    assert status['pipeline_run_id']==active and status['road_count']==3 and not status['mixed_runs']


def test_stale_staging_cannot_replace_a_newly_published_run(engine,data):
    seed(engine,data)
    staged,_=replace_dataset(engine,data[1],data[2],'test',stage_only=True)
    newer,_=replace_dataset(engine,data[0],data[2],'test')
    before=snapshot(engine)
    with pytest.raises(ValueError,match='Active dataset changed'):
        replace_dataset(engine,data[1],data[2],'test',resume_run=staged)
    assert snapshot(engine)==before
    with engine.begin() as conn:
        assert str(conn.execute(text('select pipeline_run_id from roads limit 1')).scalar_one())==newer


def test_concurrent_replacement_is_rejected_while_staging(engine,data):
    seed(engine,data)
    observed=[]
    def attempt(phase,_):
        if phase=='after_stage_batch' and not observed:
            with pytest.raises(ValueError,match='Another replacement loader'):
                replace_dataset(engine,data[0],data[2],'test')
            observed.append(True)
    replace_dataset(engine,data[1],data[2],'test',batch_size=2,failpoint=attempt)
    assert observed==[True]


def test_status_empty_and_mixed_untracked_rows_are_honest(engine,data,monkeypatch):
    monkeypatch.setenv('DATABASE_URL',URL)
    from core import road_repository
    road_repository.reset_engine_cache()
    assert road_repository.health_check()['dataset']['road_count']==0
    seed(engine,data)
    with engine.begin() as conn:
        conn.execute(text('update roads set pipeline_run_id=null where id=(select id from roads limit 1)'))
    dataset=road_repository.health_check()['dataset']
    assert dataset['pipeline_run_id'] is None and dataset['mixed_runs'] and dataset['untracked_roads']==1


def test_status_summary_is_cached_but_health_and_publication_are_live(engine,data,monkeypatch):
    active=seed(engine,data)
    monkeypatch.setenv('DATABASE_URL',URL)
    from core import road_repository
    road_repository.reset_engine_cache()
    clock=[1000.]
    monkeypatch.setattr(road_repository.time,'monotonic',lambda:clock[0])
    statements=[]
    fail_health=[False]
    db=road_repository.get_engine()
    def record(_conn,_cursor,statement,_params,_context,_many):
        statements.append(statement)
        if fail_health[0] and statement.strip().lower()=='select 1':
            raise RuntimeError('connection failed with a populated dataset cache')
    event.listen(db,'before_cursor_execute',record)
    try:
        assert road_repository.health_check()['dataset']['pipeline_run_id']==active
        statements.clear()
        for _ in range(3):
            assert road_repository.health_check()['dataset']['pipeline_run_id']==active
        assert not any('from roads' in query.lower() for query in statements)
        assert sum(query.strip().lower()=='select 1' for query in statements)>=3
        # Publishing coverage changes the token, so the new run is visible even
        # before TTL expiry. Arbitrary/manual data edits refresh within the TTL.
        newer,_=replace_dataset(engine,data[1],data[2],'test')
        assert road_repository.health_check()['dataset']['pipeline_run_id']==newer
        with engine.begin() as conn:
            conn.execute(text('update roads set pipeline_run_id=null where id=(select id from roads limit 1)'))
        clock[0]+=61
        status=road_repository.health_check()['dataset']
        assert status['pipeline_run_id'] is None and status['mixed_runs'] and status['untracked_roads']==1
        # A cached census must never turn a failed connection probe green.
        fail_health[0]=True
        assert road_repository.health_check()['available'] is False
        fail_health[0]=False
        road_repository.reset_engine_cache()
        assert road_repository.health_check()['dataset']['untracked_roads']==1
    finally:
        event.remove(db,'before_cursor_execute',record)
