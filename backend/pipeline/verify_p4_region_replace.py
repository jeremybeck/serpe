#!/usr/bin/env python3
"""Measure a full replacement on the fixed isolated P4 DB, preserving evidence."""
import argparse
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import pyarrow.parquet as pq
from sqlalchemy import text
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'backend'))
from pipeline.load_roads_to_postgis import make_engine
from pipeline.replace_roads import replace_dataset,checksum
from pipeline.production_load_precheck import inventory
URL='postgresql://serpe:serpe_dev_password@127.0.0.1:55476/serpe_p4'


class InjectedStageFailure(RuntimeError):
    pass


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--coverage',type=Path,required=True)
    parser.add_argument('--region',required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args();out=args.output_dir.resolve()
    if out.exists():raise ValueError('Choose a fresh evidence directory')
    out.mkdir(parents=True)
    logging.basicConfig(filename=out/'replacement.log',level=logging.INFO,format='%(asctime)s %(message)s')
    for key in list(os.environ):
        if key.startswith('PG'):del os.environ[key]
    engine=make_engine(URL);before=inventory(engine)
    assert before['row_counts']['roads']>0,'An older dataset must be live first'
    samples=[];errors=[];stop=threading.Event()
    def observe():
        while not stop.wait(2):
            try:
                with engine.connect() as conn:
                    rows=[{'run':str(r[0]) if r[0] else None,'roads':r[1]} for r in conn.execute(text('select pipeline_run_id,count(*) from roads group by pipeline_run_id order by pipeline_run_id'))]
                    size=conn.execute(text('select pg_database_size(current_database())')).scalar_one()
                disk=int(subprocess.check_output(['docker','exec','serpe-postgis-p4-int74','du','-sb','/var/lib/postgresql/data'],text=True).split()[0])
                samples.append({'seconds':time.monotonic(),'live_runs':rows,'database_bytes':size,'volume_bytes':disk})
            except Exception as exc:errors.append(type(exc).__name__+': '+str(exc))
    observer=threading.Thread(target=observe,daemon=True);observer.start()
    try:
        start=time.monotonic()
        expected=pq.ParquetFile(args.input).metadata.num_rows
        def fail_midway(phase,count):
            if phase=='after_stage_batch' and count>=expected/2:
                raise InjectedStageFailure('Intentional half-dataset staging interruption')
        try:
            replace_dataset(engine,args.input,args.coverage,args.region,stage_only=True,failpoint=fail_midway)
        except InjectedStageFailure:
            pass
        else:raise AssertionError('Mid-load failure was not injected')
        failed=inventory(engine)
        assert failed['active_runs']==before['active_runs'] and failed['row_counts']==before['row_counts']
        with engine.connect() as conn:
            attempt=conn.execute(text("select p.id,x.staged_count from pipeline_runs p join road_replace_runs x on x.run_id=p.id where p.status='failed' order by p.started_at desc limit 1")).one()
        run=str(attempt.id)
        (out/'mid-load-failure.json').write_text(json.dumps({'failed_run':run,'committed_staging_rows':attempt.staged_count,
          'previous_run_unchanged':True,'inventory':failed},indent=2)+'\n')
        run,count=replace_dataset(engine,args.input,args.coverage,args.region,resume_run=run,stage_only=True)
        stage_seconds=time.monotonic()-start
        staged=inventory(engine)
        assert staged['active_runs']==before['active_runs'] and staged['row_counts']==before['row_counts']
        (out/'staged.json').write_text(json.dumps(staged,indent=2)+'\n')
        print(f'Validated staging: {count} rows, previous run unchanged, run={run}',flush=True)
        start=time.monotonic()
        replace_dataset(engine,args.input,args.coverage,args.region,resume_run=run)
        publish_seconds=time.monotonic()-start
        after=inventory(engine)
        assert after['active_runs']==[{'pipeline_run_id':run,'roads':count}]
        assert all(after['row_counts'][table]==count for table in ('roads','road_details','road_search'))
        with engine.connect() as conn:
            assert conn.execute(text("select count(*) from roads where stable_id='old-geometry-hash-stale'")).scalar_one()==0
            assert conn.execute(text('select count(*) from coverage_areas where pipeline_run_id is distinct from cast(:run as uuid)'),{'run':run}).scalar_one()==0
        # Let the independent reader record the committed new dataset too.
        stop.wait(3)
        expected_old=[{'run':r['pipeline_run_id'],'roads':r['roads']} for r in before['active_runs']]
        expected_new=[{'run':run,'roads':count}]
        assert samples and not errors,errors
        assert all(s['live_runs'] in (expected_old,expected_new) for s in samples),'Reader observed mixed publication'
        report={'input_sha256':checksum(args.input),'input_rows':pq.ParquetFile(args.input).metadata.num_rows,
          'published_run':run,'stage_seconds_including_failure_and_resume':stage_seconds,'publish_seconds':publish_seconds,
          'injected_failure_after_staged_rows':attempt.staged_count,'resumed_same_run':True,
          'before':before,'after':after,'peak_database_bytes_sampled':max(s['database_bytes'] for s in samples),
          'peak_volume_bytes_sampled':max(s['volume_bytes'] for s in samples),
          'old_observations':sum(s['live_runs']==expected_old for s in samples),
          'new_observations':sum(s['live_runs']==expected_new for s in samples),
          'mixed_observations':0,'observer_errors':errors,
          'cgroup_memory':subprocess.check_output(['docker','exec','serpe-postgis-p4-int74','sh','-c','cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events'],text=True)}
        (out/'replacement.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps({'passed':True,'run':run,'rows':count,'stage_seconds_including_failure_and_resume':stage_seconds,'publish_seconds':publish_seconds},indent=2))
    finally:
        stop.set();observer.join(timeout=10)
        (out/'reader-storage-samples.json').write_text(json.dumps(samples,indent=2)+'\n')
        engine.dispose()


if __name__=='__main__':main()
