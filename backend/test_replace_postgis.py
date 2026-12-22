"""Destructive integration tests confined to the dedicated P4 fixture database."""
import json
import os
from pathlib import Path
import subprocess
from concurrent.futures import ThreadPoolExecutor

import geopandas as gpd
import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from pipeline import load_roads_to_postgis as loader
from pipeline.replace_roads import replace_dataset
from pipeline.dataset_census import prepare as prepare_census, refresh as refresh_census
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
    db=loader.make_engine(URL)
    with db.connect() as conn:
        already_lean=bool(conn.execute(text("select to_regclass('road_storage_version')")).scalar_one())
    migrations=sorted((ROOT/'backend/migrations').glob('010_*.sql' if already_lean else '[0-9][0-9][0-9]_*.sql'))
    for migration in migrations:
        subprocess.run([*command,'-d','serpe_p4_test'],input=migration.read_text(),text=True,check=True,capture_output=True)
    yield db
    db.dispose()


@pytest.fixture
def data(engine,tmp_path):
    with engine.begin() as conn:
        tables=['roads','road_details','road_segments','coverage_areas','pipeline_runs']
        if not loader.search_is_view(conn):tables.append('road_search')
        conn.execute(text('truncate '+','.join(tables)+' cascade'))
        # These tables may not exist until the first replacement attempt.
        if conn.execute(text("select to_regclass('road_replace_staging')")).scalar_one():
            conn.execute(text('truncate road_replace_staging,road_replace_runs'))
        prepare_census(conn)
        refresh_census(conn)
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
                for table in ('roads','road_details','road_search','road_segments','coverage_areas','road_dataset_census')}


def seed(engine,data):
    old,_,coverage=data
    run,count=replace_dataset(engine,old,coverage,'test',batch_size=1)
    with engine.begin() as conn:
        conn.execute(text("insert into road_segments(stable_id,road_id,pipeline_run_id) select 'stale-routing',id,pipeline_run_id from roads limit 1"))
        refresh_census(conn)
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
    unknown=road_repository.health_check()
    assert unknown['dataset'] is None and unknown['dataset_reason']=='census_refresh_required'
    with engine.begin() as conn:refresh_census(conn)
    dataset=road_repository.health_check()['dataset']
    assert dataset['pipeline_run_id'] is None and dataset['mixed_runs'] and dataset['untracked_roads']==1


def test_status_never_queries_roads_cold_warm_reset_or_unavailable(engine,data,monkeypatch):
    active=seed(engine,data)
    monkeypatch.setenv('DATABASE_URL',URL)
    monkeypatch.setenv('SERPE_DATA_SOURCE','postgis')
    from core import road_repository
    from api.main import app
    road_repository.reset_engine_cache()
    statements=[]
    fail_health=[False]
    db=road_repository.get_engine()
    def record(_conn,_cursor,statement,_params,_context,_many):
        statements.append(statement)
        if fail_health[0] and statement.strip().lower()=='select 1':
            raise RuntimeError('connection failed with a populated dataset cache')
    event.listen(db,'before_cursor_execute',record)
    try:
        for _ in range(3):
            response=app.test_client().get('/api/status')
            assert response.status_code==200
            assert response.get_json()['postgis']['dataset']['pipeline_run_id']==active
        assert not any('from roads' in query.lower() for query in statements)
        assert sum(query.strip().lower()=='select 1' for query in statements)>=3
        statements.clear()
        # Publication updates the summary in the same transaction, without a TTL.
        newer,_=replace_dataset(engine,data[1],data[2],'test')
        assert road_repository.health_check()['dataset']['pipeline_run_id']==newer
        with engine.begin() as conn:
            conn.execute(text('update roads set pipeline_run_id=null where id=(select id from roads limit 1)'))
        assert road_repository.health_check()['dataset'] is None
        with engine.begin() as conn:refresh_census(conn)
        status=road_repository.health_check()['dataset']
        assert status['pipeline_run_id'] is None and status['mixed_runs'] and status['untracked_roads']==1
        # A cached census must never turn a failed connection probe green.
        fail_health[0]=True
        assert road_repository.health_check()['available'] is False
        fail_health[0]=False
        road_repository.reset_engine_cache()
        fresh_db=road_repository.get_engine()
        event.listen(fresh_db,'before_cursor_execute',record)
        try:
            assert road_repository.health_check()['dataset']['untracked_roads']==1
            with engine.begin() as conn:
                conn.execute(text('alter table road_dataset_census rename to hidden_dataset_census'))
            try:
                status=road_repository.health_check()
                assert status['available'] and status['dataset'] is None and status['dataset_reason']=='census_not_available'
            finally:
                with engine.begin() as conn:
                    conn.execute(text('alter table hidden_dataset_census rename to road_dataset_census'))
            with engine.begin() as conn:conn.execute(text('delete from road_dataset_census'))
            status=road_repository.health_check()
            assert status['available'] and status['dataset'] is None and status['dataset_reason']=='census_refresh_required'
            assert not any('from roads' in query.lower() for query in statements)
        finally:event.remove(fresh_db,'before_cursor_execute',record)
    finally:
        event.remove(db,'before_cursor_execute',record)


def test_ordinary_loader_writes_exact_mixed_and_untracked_census(engine,data,monkeypatch):
    seed(engine,data)
    monkeypatch.setenv('DATABASE_URL',URL)
    from core import road_repository
    road_repository.reset_engine_cache()
    new_run=loader.create_pipeline_run(engine,'ordinary',data[1],None,'legacy',[],None)
    loader.load_to_postgis(engine,loader.iter_road_batches(data[1],2),new_run,'legacy',.0005,False,batch_size=2)
    dataset=road_repository.health_check()['dataset']
    assert dataset['road_count']==8 and dataset['pipeline_run_id'] is None and dataset['mixed_runs']
    assert dataset['row_counts']['road_search']==8 and dataset['regions']==['legacy','test']
    with engine.begin() as conn:
        conn.execute(text('update roads set pipeline_run_id=null'))
    assert road_repository.health_check()['dataset'] is None
    with engine.begin() as conn:refresh_census(conn)
    dataset=road_repository.health_check()['dataset']
    assert dataset['pipeline_run_id'] is None and dataset['untracked_roads']==8


def test_census_refresh_excludes_concurrent_writers(engine,data):
    seed(engine,data)
    def write():
        with engine.begin() as conn:
            conn.execute(text("set local lock_timeout='100ms'"))
            conn.execute(text('update roads set pipeline_run_id=null'))
    with ThreadPoolExecutor(max_workers=1) as pool:
        with engine.begin() as conn:
            payload=refresh_census(conn)
            with pytest.raises(DBAPIError,match='lock timeout'):
                pool.submit(write).result(timeout=5)
            assert conn.execute(text('select valid from road_dataset_census')).scalar_one()
        write()
    with engine.connect() as conn:
        assert not conn.execute(text('select valid from road_dataset_census')).scalar_one()
        assert payload['road_count']==3
