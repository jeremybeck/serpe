#!/usr/bin/env python3
"""Fixed-local runbook rehearsal; --legacy-input supplies representative road data."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import text
from pipeline import load_roads_to_postgis as loader
from pipeline import backup_manifest
from pipeline.delete_first_roads import delete_first

ROOT=Path(__file__).resolve().parents[2]
CONTAINER='serpe-postgis-p4b-int83'
BASE='postgresql://serpe:serpe_dev_password@127.0.0.1:55483/'
DISK_CAP_BYTES=25_000_000_000


def capped_disk_usage(output):
    total,used,available=map(int,output.splitlines()[-1].split())
    if not 24_000_000_000<=total<=DISK_CAP_BYTES or min(used,available)<0 or used+available>total:
        raise ValueError('Expected the dedicated25GB capped filesystem')
    # df used excludes formatting/reserved overhead. Budget against actual free
    # bytes so the20GB stop always preserves5GB within the25GB image.
    return {'filesystem_bytes':total,'filesystem_used_bytes':used,
            'filesystem_available_bytes':available,'capacity_consumed_bytes':DISK_CAP_BYTES-available}

def main():
    global CONTAINER,BASE
    for key in list(os.environ):
        if key.startswith('PG'):del os.environ[key]
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--coverage',type=Path,required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--pg-bin',type=Path,required=True)
    parser.add_argument('--capped',action='store_true',help='Use the dedicated 25GB ext4 disk on55484.')
    parser.add_argument('--region',default='colorado')
    parser.add_argument('--legacy-first-010',action='store_true',help='P4b order: apply 010 to legacy rows before delete-first (no 011).')
    parser.add_argument('--legacy-input',type=Path,help='Real legacy payload projected into001-005; default400synthetic rows is checkpoint-only.')
    args=parser.parse_args();out=args.output_dir.resolve()
    if args.capped:
        CONTAINER='serpe-postgis-p4b-cap-int83';BASE='postgresql://serpe:serpe_dev_password@127.0.0.1:55484/'
    baseline_disk=None
    if args.capped:
        baseline_disk=capped_disk_usage(subprocess.check_output(['docker','exec',CONTAINER,'df','-B1','--output=size,used,avail','/var/lib/postgresql/data'],text=True))
        if baseline_disk['capacity_consumed_bytes']>20_000_000_000:
            raise ValueError('Practice already exceeds20GB budget before starting')
        if args.region=='us':
            databases=set(subprocess.check_output(['docker','exec',CONTAINER,'psql','-U','serpe','-d','serpe_p4b_cap','-tAc','select datname from pg_database'],text=True).split())
            if databases-{'postgres','serpe_p4b_cap','template0','template1','template_postgis'}:
                raise ValueError('Full-US practice requires a fresh capped environment; retain proof and remove only owned prior practice databases first')
    if out.exists():raise ValueError('Fresh output directory required')
    def oom_kills():
        events=subprocess.check_output(['docker','exec',CONTAINER,'cat','/sys/fs/cgroup/memory.events'],text=True)
        return int(next(line.split()[1] for line in events.splitlines() if line.startswith('oom_kill ')))
    oom_before=oom_kills()
    out.mkdir(parents=True)
    stem='serpe_p4b_'+('us' if args.region=='us' else 'co')+'_'+str(int(time.time()))
    names=[stem,stem+'_restore',stem+'_rollback']
    urls=[BASE+name for name in names]
    for name in names:
        subprocess.run(['docker','exec',CONTAINER,'createdb','-U','serpe',name],check=True,capture_output=True)
    engine=loader.make_engine(urls[0])
    report={'scope':args.region+' practice; '+('25GB ext4 hard cap' if args.capped else 'ordinary uncapped dedicated volume')+', DB1GiB/0.5CPU/no swap',
            'databases':names,'steps_seconds':{},'baseline_disk':baseline_disk,'db_oom_kills_before':oom_before}
    samples=[];sampling_errors=[];stop=threading.Event();over_limit=threading.Event()
    def guard():
        if over_limit.is_set():raise ValueError('Peak exceeded20GB; stop and return measurements')
        if sampling_errors:raise RuntimeError('Disk sampling failed')
    def step(name,call):
        guard()
        start=time.monotonic();result=call();report['steps_seconds'][name]=time.monotonic()-start;guard()
        (out/'checkpoint.json').write_text(json.dumps(report,indent=2)+'\n')
        print('PASS '+name,flush=True);return result
    def migrate(path):
        env=backup_manifest.pg_environment(engine)
        process=subprocess.run([str(args.pg_bin/'psql'),'-v','ON_ERROR_STOP=1','-1','-f',str(path)],env=env,text=True,capture_output=True)
        if process.returncode:raise RuntimeError(process.stderr)
    def sample_impl():
        while not stop.is_set():
            start=time.monotonic()
            result=subprocess.run(['docker','exec',CONTAINER,'du','-s','-B1','/var/lib/postgresql/data'],capture_output=True,text=True)
            if result.returncode:
                sampling_errors.append('PGDATA sampling failed: '+result.stderr);return
            if result.returncode==0:
                sample={'monotonic':start,'cluster_allocated_bytes':int(result.stdout.split()[0])}
                if args.capped:
                    try:
                        disk=capped_disk_usage(subprocess.check_output(['docker','exec',CONTAINER,'df','-B1','--output=size,used,avail','/var/lib/postgresql/data'],text=True))
                    except (subprocess.SubprocessError,ValueError,IndexError) as exc:
                        sampling_errors.append(str(exc));return
                    sample.update(disk)
                    if disk['capacity_consumed_bytes']>20_000_000_000:
                        over_limit.set()
                        with engine.begin() as conn:
                            conn.execute(text('select pg_cancel_backend(pid) from pg_stat_activity where datname=any(:names) and pid<>pg_backend_pid() and state=\'active\''),{'names':names})
                samples.append(sample)
            stop.wait(1)
    def sample():
        try:
            sample_impl()
        except Exception as exc:
            sampling_errors.append(type(exc).__name__+': '+str(exc))
    thread=threading.Thread(target=sample,daemon=True);thread.start()
    try:
        for migration in sorted((ROOT/'backend/migrations').glob('00[1-5]_*.sql')):
            step(migration.stem,lambda m=migration:migrate(m))
        if args.legacy_input:
            from pipeline.seed_legacy_rehearsal import seed
            report['legacy_source']=step('seed_real_legacy',lambda:seed(engine,args.legacy_input))
        else:
            with engine.begin() as conn:
                run=conn.execute(text("""insert into pipeline_runs(source_name,highway_classes,pipeline_version,status,road_count,finished_at)
                  values('legacy-rehearsal',array['primary'],'legacy-v1','completed',400,now()) returning id""")).scalar_one()
                conn.execute(text("""insert into roads(stable_id,pipeline_run_id,road_name,highway,region,length_m,length_mi,
                  avg_speed_kph,fd_overall,fd_peak,curvature_avg,curvature_peak,score,geom,geom_simplified,bbox,center)
                  select 'legacy-'||i,:run,'Legacy Road '||i,'primary','CO',10000,6.2,70,1.1,1.3,.004,.02,1.3,
                  g,g,ST_Envelope(g),ST_Centroid(g) from generate_series(1,400) i cross join lateral
                  (select ST_GeomFromText('LINESTRING(-105.4 39.7,-105.35 39.72,-105.3 39.7)',4326) g) x"""),{'run':run})
                conn.execute(text("insert into road_details(road_id,full_geom,metrics) select id,geom,jsonb_build_object('legacy',stable_id) from roads"))
                conn.execute(text("""insert into road_search(road_id,road_name,highway,region,length_mi,avg_speed_kph,fd_overall,fd_peak,
                  curvature_avg,curvature_peak,score,bbox,center) select id,road_name,highway,region,length_mi,avg_speed_kph,fd_overall,fd_peak,
                  curvature_avg,curvature_peak,score,bbox,center from roads"""))
        from pipeline.seed_legacy_rehearsal import fingerprints
        original=fingerprints(engine)
        report['legacy_before_fingerprints']=original
        with engine.connect() as conn:
            report['legacy_database_bytes']=conn.execute(text('select pg_database_size(current_database())')).scalar_one()
        manifest=step('backup',lambda:backup_manifest.create(engine,out/'legacy.dump',str(args.pg_bin/'pg_dump'),str(args.pg_bin/'pg_restore')))
        report['legacy_backup_bytes']=(out/'legacy.dump').stat().st_size
        report['backup_manifest']=json.loads(manifest.read_text())
        def restore(url):
            db=loader.make_engine(url)
            result=subprocess.run([str(args.pg_bin/'pg_restore'),'--dbname',db.url.database,'--no-owner','--no-privileges','--exit-on-error','--single-transaction',str(out/'legacy.dump')],
                                  env=backup_manifest.pg_environment(db),capture_output=True)
            if result.returncode:raise RuntimeError(result.stderr.decode())
            assert fingerprints(db)==original
            db.dispose()
        step('restore_rehearsal',lambda:restore(urls[1]))
        # A2 order: only the cheap 006-009 touch legacy rows; delete-first applies
        # 010 (rewrite) and 011 (serving table) after its TRUNCATE, on empty tables.
        late=[] if args.legacy_first_010 else [ROOT/'backend/migrations/010_lean_road_storage.sql',ROOT/'backend/migrations/011_browse_serving.sql']
        early=sorted((ROOT/'backend/migrations').glob('00[6-9]_*.sql'))+([ROOT/'backend/migrations/010_lean_road_storage.sql'] if args.legacy_first_010 else [])
        report['migrations_after_truncate']=[m.name for m in late]
        for migration in early:
            step(migration.stem,lambda m=migration:migrate(m))
        phases={}
        def limit_guard(phase,count):
            phases.setdefault(phase,time.time())
            guard()
        run,count=step('delete_first_including_preflight',lambda:delete_first(engine,args.input,args.coverage,args.region,manifest,
             'qitem-20261222020654-06be6f7f989f7187 owner2026-12-22 strict delete-first',batch_size=1000,pg_restore=str(args.pg_bin/'pg_restore'),failpoint=limit_guard,migrations=late))
        report['delete_first_phase_first_seen_epoch']=phases
        report.update(run_id=run,roads=count)
        with engine.connect() as conn:
            report['final_database_bytes']=conn.execute(text('select pg_database_size(current_database())')).scalar_one()
            report['downtime_loader_seconds']=conn.execute(text('select seconds from road_delete_runs where run_id=cast(:run as uuid)'),{'run':run}).scalar_one()
            report['run_manifest']=conn.execute(text('select manifest from road_delete_runs where run_id=cast(:run as uuid)'),{'run':run}).scalar_one()
            report['relation_bytes']={r[0]:r[1] for r in conn.execute(text("select relname,pg_total_relation_size(relid) from pg_stat_user_tables where schemaname=current_schema()"))}
        os.environ.update(DATABASE_URL=urls[0],SERPE_DATA_SOURCE='postgis',SERPE_ENABLE_PARQUET_FALLBACK='false',
                          SERPE_GEOCODER_PROVIDER='openrouteservice',OPENROUTESERVICE_API_KEY='',MPLCONFIGDIR=str(out/'mplconfig'))
        from core import road_repository
        from api.main import app
        client=app.test_client();road_repository.reset_engine_cache()
        paths=['/api/status','/api/coverage','/api/roads?bbox=-106.4,38.5,-104,41.1&zoom=8','/api/search?q=Lookout%20Mountain']
        def postchecks():
            responses={path:client.get(path) for path in paths}
            assert all(r.status_code==200 for r in responses.values())
            roads=responses[paths[2]].get_json()['roads'];assert roads
            selected=client.get('/api/roads/'+roads[0]['id']);assert selected.status_code==200 and selected.get_json()['display_runs']
            return {'http_statuses':{p:r.status_code for p,r in responses.items()},'viewport_roads':len(roads),'detail_id':roads[0]['id']}
        report['postchecks']=step('api_postchecks',postchecks)
        with engine.connect() as conn:
            truncated=conn.execute(text('select truncated_at from road_delete_runs where run_id=cast(:run as uuid)'),{'run':run}).scalar_one()
        report['downtime_to_passing_postchecks_seconds']=time.time()-truncated.timestamp()
        step('rollback_rehearsal',lambda:restore(urls[2]))
        os.environ['DATABASE_URL']=urls[2];road_repository.reset_engine_cache()
        from core import geocoding_service
        geocoding_service._cache_put(geocoding_service.normalize_place('Golden, CO, USA'),(-105.6,39.55,-105.05,40.18))
        assert client.post('/api/load-roads',json={'place':'Golden, CO, USA'}).status_code==200
        discovery=client.post('/api/discover-roads',json=dict(bbox=[-105.6,39.55,-105.05,40.18],min_len=0,min_speed=0,max_roads=10))
        assert discovery.status_code==200 and discovery.get_json()['roads']
        old=discovery.get_json()['roads'][0]
        assert client.post('/api/road-details',json={'road_id':old['id']}).status_code==200
        assert client.get('/api/coverage').status_code==503
        report['rollback_legacy_http_pass']=True
    except BaseException as exc:
        report['failure']={'type':type(exc).__name__,'message':str(exc)}
        raise
    finally:
        stop.set();thread.join(timeout=5)
        if thread.is_alive():sampling_errors.append('Sampler did not stop within5s')
        (out/'disk-samples.json').write_text(json.dumps(samples,indent=2)+'\n')
        (out/'sampling-errors.json').write_text(json.dumps(sampling_errors)+'\n')
        if samples:
            report['observed_peak_cluster_bytes']=max(row['cluster_allocated_bytes'] for row in samples)
            if args.capped:report['observed_peak_filesystem_bytes']=max(row['filesystem_used_bytes'] for row in samples)
            if args.capped:report['observed_peak_capacity_consumed_bytes']=max(row['capacity_consumed_bytes'] for row in samples)
        (out/'checkpoint.json').write_text(json.dumps(report,indent=2)+'\n')
        engine.dispose()
    report['db_oom_kills_during_practice']=oom_kills()-oom_before
    (out/'checkpoint.json').write_text(json.dumps(report,indent=2)+'\n')
    if report['db_oom_kills_during_practice']:
        raise RuntimeError('Database was OOM-killed during the practice under the 1GiB cap')
    if sampling_errors or not samples:
        raise RuntimeError('Incomplete disk sampling; inspect sampling-errors.json')
    if over_limit.is_set():
        raise ValueError('Peak exceeded20GB; return measured samples to Director, do not proceed')
    report['peak_cluster_allocated_bytes']=max(s['cluster_allocated_bytes'] for s in samples)
    report['disk_sample_count']=len(samples)
    report['max_sample_gap_seconds']=max((b['monotonic']-a['monotonic'] for a,b in zip(samples,samples[1:])),default=0)
    report['disk_sampling']='du -s -B1 whole dedicated PGDATA, including pg_wal and temp, about1s plus Docker roundtrip; schema/seed/backup/restore/migrations/load/rollback all sampled. '+('Also df filesystemused on25GBext4, abort above20GB.' if args.capped else 'No disk quota at this checkpoint.')
    if args.capped:report['peak_filesystem_used_bytes']=max(s['filesystem_used_bytes'] for s in samples)
    if args.capped:report['peak_capacity_consumed_bytes']=max(s['capacity_consumed_bytes'] for s in samples)
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='run_manifest'},indent=2))

if __name__=='__main__':main()
