#!/usr/bin/env python3
"""Measure local P4 API latency/RSS and 1GiB PostGIS usage; no remote target."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import psutil
import requests
import re

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'backend'))
from pipeline.load_roads_to_postgis import make_engine
from pipeline.production_load_precheck import inventory

URL='postgresql://serpe:serpe_dev_password@127.0.0.1:55476/serpe_p4'
ORIGIN='http://127.0.0.1:5057'


def main():
    global URL,ORIGIN
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--p4b-database',help='Fixed-local P4b practice database name; never an arbitrary URL.')
    parser.add_argument('--p4b-capped',action='store_true')
    parser.add_argument('--national-probes',action='store_true',help='Also time dense-metro, low-zoom CONUS and common-name probes (full-US data).')
    args=parser.parse_args();out=args.output_dir.resolve()
    container='serpe-postgis-p4-int74'
    if args.p4b_database:
        if not re.fullmatch(r'serpe_p4b_(?:co|us)_[0-9]+',args.p4b_database):parser.error('Expected own P4b practice database name')
        URL='postgresql://serpe:serpe_dev_password@127.0.0.1:'+('55484' if args.p4b_capped else '55483')+'/'+args.p4b_database
        ORIGIN='http://127.0.0.1:5059'
        container='serpe-postgis-p4b-cap-int83' if args.p4b_capped else 'serpe-postgis-p4b-int83'
    if out.exists():raise ValueError('Choose a fresh evidence directory')
    out.mkdir(parents=True)
    for key in list(os.environ):
        if key.startswith('PG'):del os.environ[key]
    env={**os.environ,'DATABASE_URL':URL,'SERPE_DATA_SOURCE':'postgis','SERPE_ENABLE_PARQUET_FALLBACK':'false',
         'SERPE_GEOCODER_PROVIDER':'openrouteservice','OPENROUTESERVICE_API_KEY':'',
         'MPLCONFIGDIR':str(out/'mplconfig')}
    engine=make_engine(URL);before=inventory(engine)
    env.pop('WEB_CONCURRENCY',None)
    stop=threading.Event();memory=[];memory_errors=[]
    with (out/'gunicorn.log').open('w') as log:
        process=subprocess.Popen([sys.executable,'-m','gunicorn','wsgi:app','--bind',ORIGIN.removeprefix('http://'),
             '--workers','1','--threads','1','--timeout','60'],cwd=ROOT/'backend',env=env,stdout=log,stderr=subprocess.STDOUT)
        def sample():
            parent=psutil.Process(process.pid)
            while not stop.wait(.05):
                try:
                    procs=[parent,*parent.children(recursive=True)]
                    memory.append({'seconds':time.monotonic(),'rss':sum(p.memory_info().rss for p in procs if p.is_running()),'processes':len(procs)})
                except psutil.NoSuchProcess:pass
                except (psutil.AccessDenied,PermissionError) as exc:
                    memory_errors.append(str(exc));return
        thread=threading.Thread(target=sample,daemon=True);thread.start()
        try:
            deadline=time.monotonic()+90
            while True:
                if process.poll() is not None:raise RuntimeError('Own API exited; refusing to reuse another listener')
                try:
                    status=requests.get(ORIGIN+'/api/status',timeout=2)
                    if status.status_code==200:break
                except requests.RequestException:pass
                if time.monotonic()>deadline:raise RuntimeError('Own API startup exceeded90s')
                time.sleep(.2)
            assert status.json()['postgis']['dataset']['pipeline_run_id']==before['active_runs'][0]['pipeline_run_id']
            roads_path='/api/roads?bbox=-106.4,38.5,-104,41.1&zoom=8'
            initial=requests.get(ORIGIN+roads_path,timeout=30);initial.raise_for_status()
            roads=initial.json()['roads'];assert roads,'Colorado roads required'
            road_id=roads[0]['id']
            paths={'front_range_z8':roads_path,'selected_section':'/api/roads/'+road_id,
                   'literal_search':'/api/search?q=Lookout%20Mountain','coverage':'/api/coverage','status':'/api/status'}
            if args.national_probes:
                # Full-US worst cases: dense metros at the default browse zoom, the
                # whole lower 48 with its total count, and very common names.
                paths.update(los_angeles_z9='/api/roads?bbox=-118.7,33.6,-117.6,34.4&zoom=9',
                    new_york_z9='/api/roads?bbox=-74.6,40.4,-73.5,41.1&zoom=9',
                    conus_z5='/api/roads?bbox=-125,24,-66,50&zoom=5',
                    conus_z5_count='/api/roads?bbox=-125,24,-66,50&zoom=5&count_only=1',
                    search_main_street='/api/search?q=Main%20Street',search_route_66='/api/search?q=Route%2066',
                    search_dragon='/api/search?q=Tail%20of%20the%20Dragon')
            def hit(path):
                start=time.perf_counter();response=requests.get(ORIGIN+path,timeout=60)
                response.raise_for_status()
                return (time.perf_counter()-start)*1000
            latencies={}
            for name,path in paths.items():
                for _ in range(3):hit(path)
                samples=[hit(path) for _ in range(30)];ordered=sorted(samples)
                latencies[name]={'p95_ms':ordered[math.ceil(.95*len(ordered))-1],'min_ms':ordered[0],'max_ms':ordered[-1]}
            with ThreadPoolExecutor(max_workers=4) as pool:
                concurrent=list(pool.map(hit,[paths[name] for _ in range(20) for name in ('front_range_z8','selected_section','literal_search','status')]))
            wire={}
            if args.national_probes:
                for name in ('los_angeles_z9','new_york_z9','conus_z5'):
                    response=requests.get(ORIGIN+paths[name],headers={'Accept-Encoding':'gzip'},stream=True,timeout=60)
                    response.raise_for_status();wire[name]=len(response.raw.read());response.close()
            zipped=requests.get(ORIGIN+roads_path,headers={'Accept-Encoding':'gzip'},stream=True,timeout=30)
            zipped.raise_for_status();raw=zipped.raw.read();encoding=zipped.headers.get('Content-Encoding');zipped.close()
            if not memory or memory_errors:
                raise RuntimeError('Process RSS sampling needs native permission: '+str(memory_errors))
            peak=max(m['rss'] for m in memory)
            result={'database_before':before,'latency_30_warm_calls':latencies,
              'concurrency4':{'requests':len(concurrent),'p95_ms':sorted(concurrent)[math.ceil(.95*len(concurrent))-1],'max_ms':max(concurrent)},
              'api_peak_rss_bytes_master_plus_one_worker':peak,'api_memory_samples':len(memory),
              'below_starter_512MiB':peak<512*1024**2,'front_range_roads':len(roads),
              'front_range_wire_bytes':len(raw),'content_encoding':encoding,
              'front_range_within_2MiB':len(raw)<=2*1024**2,
              'national_wire_bytes':wire,
              'database_cgroup':subprocess.check_output(['docker','exec',container,'sh','-c','cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events'],text=True),
              'database_stats':json.loads(subprocess.check_output(['docker','stats','--no-stream','--format','{{json .}}',container],text=True)),
              'limits':'Local macOS native API RSS, single-worker Render command; DB1GiB/0.5CPU under amd64 emulation, no live geocoder. Warm HTTP p95, not internet/Render SLA.'}
            (out/'capacity.json').write_text(json.dumps(result,indent=2)+'\n')
            (out/'memory-samples.json').write_text(json.dumps(memory)+'\n')
            print(json.dumps(result,indent=2))
            if not result['below_starter_512MiB'] or not result['front_range_within_2MiB']:
                raise SystemExit(1)
        finally:
            stop.set();process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()
            thread.join(timeout=2);engine.dispose()


if __name__=='__main__':main()
