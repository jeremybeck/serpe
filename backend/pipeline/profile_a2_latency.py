#!/usr/bin/env python3
"""A2 before/after latency on one fixed local full-US practice database.

Runs the given checkout's API (gunicorn, one worker, as on Render) against the
capped P4b/A2 practice database and measures, per probe:
- warm: 3 warm-ups, then 30 identical requests;
- distinct: 30 different viewports (same zoom/size) or common names, so pages
  are mostly uncached, as for real users in different places;
- cold: before each of 3 samples, evict PostgreSQL shared buffers
  (pg_buffercache_evict, PG17) and push the 1 GiB container page cache out by
  reading 2.7 GB of unrelated files (the rehearsal's restore/rollback DBs, WAL).
Also 4-way mixed concurrency, API RSS and EXPLAIN (ANALYZE, BUFFERS) of every
SQL statement the changed endpoints issue. Never targets anything but the
fixed local capped container; never an arbitrary URL.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import threading
import time

import psutil
import requests

CONTAINER = 'serpe-postgis-p4b-cap-int83'
HOST = '127.0.0.1:55484'
PHONE_DEG = {4:34., 5:17., 6:8.6, 7:4.3, 8:2.15, 9:1.07, 10:.54, 12:.134}  # 390 px wide viewport
ASPECT = .55  # half sheet: visible map height/width in degrees at US latitudes

PROBES = {
    'z4_west':'/api/roads?bbox=-122,26,-88,49&zoom=4',
    'z5_conus':'/api/roads?bbox=-125,24,-66,50&zoom=5',
    'z5_conus_count':'/api/roads?bbox=-125,24,-66,50&zoom=5&count_only=1',
    'z6_colorado':'/api/roads?bbox=-112,35,-98,44&zoom=6',
    'z7_front_range':'/api/roads?bbox=-108,37.5,-102,42&zoom=7',
    'z8_front_range':'/api/roads?bbox=-106.4,38.5,-104,41.1&zoom=8',
    'z9_los_angeles':'/api/roads?bbox=-118.7,33.6,-117.6,34.4&zoom=9',
    'z9_new_york':'/api/roads?bbox=-74.6,40.4,-73.5,41.1&zoom=9',
    'z10_golden':'/api/roads?bbox=-105.6,39.5,-104.95,40.1&zoom=10',
    'z12_golden':'/api/roads?bbox=-105.3,39.7,-105.15,39.8&zoom=12',
    'search_main_street':'/api/search?q=Main%20Street',
    'search_route_66':'/api/search?q=Route%2066',
    'search_dragon':'/api/search?q=Tail%20of%20the%20Dragon',
    'search_literal':'/api/search?q=Lookout%20Mountain',
    'coverage':'/api/coverage', 'status':'/api/status',
}
COMMON = ['Main Street','Oak Street','Church Street','Park Avenue','Washington Street','Elm Street','Maple Avenue',
          'Mill Road','Lake Road','River Road','Ridge Road','Hill Road','School Street','Spring Street','Pine Street',
          'Cedar Street','Center Street','Highland Avenue','Broadway','County Road','State Street','Lincoln Avenue',
          'Jefferson Street','Franklin Street','Union Street','Market Street','Water Street','High Street','First Street','Second Street']


def viewport(zoom, rng):
    width = PHONE_DEG[zoom]; height = width*ASPECT
    lon = rng.uniform(-124+width/2, -67-width/2); lat = rng.uniform(25+height/2, 49-height/2)
    return f'/api/roads?bbox={lon-width/2:.4f},{lat-height/2:.4f},{lon+width/2:.4f},{lat+height/2:.4f}&zoom={zoom}'


def p95(values):
    ordered = sorted(values)
    return ordered[math.ceil(.95*len(ordered))-1]


def summary(values):
    return {'p95_ms':p95(values),'median_ms':sorted(values)[len(values)//2],'min_ms':min(values),'max_ms':max(values),'n':len(values)}


def evict(database):
    subprocess.run(['docker','exec',CONTAINER,'psql','-U','serpe','-d',database,'-qAtc',
                    'create extension if not exists pg_buffercache;'
                    'select count(*) from (select pg_buffercache_evict(bufferid) from pg_buffercache where relfilenode is not null) t'],
                   check=True, capture_output=True)
    oids = subprocess.check_output(['docker','exec',CONTAINER,'psql','-U','serpe','-d',database,'-qAtc',
        f"select oid from pg_database where datname in ('{database}_restore','{database}_rollback')"], text=True).split()
    paths = ' '.join(f'/var/lib/postgresql/data/pgdata/base/{oid}' for oid in oids)+' /var/lib/postgresql/data/pgdata/pg_wal'
    subprocess.run(['docker','exec',CONTAINER,'sh','-c',f'find {paths} -type f -exec cat {{}} + > /dev/null'],check=True)


def capture_plans(code_root, url, probes, out):
    """EXPLAIN (ANALYZE, BUFFERS) each SQL statement the given endpoints issue, in-process."""
    script = r'''
import json,sys,os
sys.path.insert(0,os.environ['CODE_BACKEND'])
from sqlalchemy import event,text
from api.main import app
from core import road_repository as legacy
statements=[]
engine=legacy.get_engine()
@event.listens_for(engine,'before_cursor_execute')
def grab(conn,cursor,statement,parameters,context,executemany):
    if statement.lstrip().lower().startswith(('select','with')) and 'pg_' not in statement[:80] and 'to_regclass' not in statement:
        statements.append((statement,parameters))
client=app.test_client();result={}
for name,path in json.loads(os.environ['PROBES']).items():
    statements.clear();client.get(path);grabbed=list(statements)
    plans=[]
    with engine.connect() as conn:
        for statement,parameters in grabbed:
            if 'road_dataset_census' in statement or 'information_schema' in statement:continue
            raw=conn.connection.driver_connection.cursor()
            raw.execute('explain (analyze,buffers,format text) '+statement,parameters)
            plans.append({'sql':statement,'plan':'\n'.join(r[0] for r in raw.fetchall())})
    result[name]=plans
print(json.dumps(result))
'''
    env = {k:v for k,v in os.environ.items() if not k.startswith('PG')}
    env.update(CODE_BACKEND=str(code_root/'backend'),PROBES=json.dumps(probes),DATABASE_URL=url,SERPE_DATA_SOURCE='postgis',
               SERPE_ENABLE_PARQUET_FALLBACK='false',SERPE_GEOCODER_PROVIDER='openrouteservice',OPENROUTESERVICE_API_KEY='',
               MPLCONFIGDIR=str(out/'mplconfig'))
    output = subprocess.check_output([sys.executable,'-c',script],cwd=code_root/'backend',env=env,text=True,stderr=subprocess.DEVNULL)
    plans = json.loads(output.strip().splitlines()[-1])
    (out/'plans.json').write_text(json.dumps(plans,indent=2)+'\n')
    with (out/'plans.txt').open('w') as handle:
        for name,items in plans.items():
            for i,item in enumerate(items):
                handle.write(f'===== {name} statement {i+1}\n{item["sql"].strip()}\n-----\n{item["plan"]}\n\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--code-root', type=Path, required=True, help='Checkout whose backend serves the probes.')
    parser.add_argument('--label', required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--port', type=int, default=5061)
    parser.add_argument('--cold-samples', type=int, default=3)
    args = parser.parse_args()
    if not re.fullmatch(r'serpe_p4b_us_[0-9]+', args.database):parser.error('Expected own full-US practice database')
    out = args.output_dir.resolve()
    if out.exists():raise ValueError('Choose a fresh evidence directory')
    out.mkdir(parents=True)
    for key in list(os.environ):
        if key.startswith('PG'):del os.environ[key]
    url = f'postgresql://serpe:serpe_dev_password@{HOST}/{args.database}'
    origin = f'http://127.0.0.1:{args.port}'
    commit = subprocess.check_output(['git','-C',str(args.code_root),'rev-parse','HEAD'],text=True).strip()
    env = {**os.environ,'DATABASE_URL':url,'SERPE_DATA_SOURCE':'postgis','SERPE_ENABLE_PARQUET_FALLBACK':'false',
           'SERPE_GEOCODER_PROVIDER':'openrouteservice','OPENROUTESERVICE_API_KEY':'','MPLCONFIGDIR':str(out/'mplconfig')}
    env.pop('WEB_CONCURRENCY', None)
    memory = []; stop = threading.Event()
    with (out/'gunicorn.log').open('w') as log:
        process = subprocess.Popen([sys.executable,'-m','gunicorn','wsgi:app','--bind',origin.removeprefix('http://'),
                                    '--workers','1','--threads','1','--timeout','120'],cwd=args.code_root/'backend',env=env,stdout=log,stderr=subprocess.STDOUT)
        def sample():
            parent = psutil.Process(process.pid)
            while not stop.wait(.05):
                try:memory.append(sum(p.memory_info().rss for p in [parent,*parent.children(recursive=True)] if p.is_running()))
                except psutil.NoSuchProcess:pass
        thread = threading.Thread(target=sample, daemon=True); thread.start()
        try:
            deadline = time.monotonic()+90
            while True:
                if process.poll() is not None:raise RuntimeError('API exited; see gunicorn.log')
                try:
                    if requests.get(origin+'/api/status',timeout=2).status_code==200:break
                except requests.RequestException:pass
                if time.monotonic()>deadline:raise RuntimeError('API startup exceeded 90s')
                time.sleep(.2)
            def hit(path):
                start = time.perf_counter(); response = requests.get(origin+path,timeout=120)
                response.raise_for_status(); return (time.perf_counter()-start)*1000, response
            probes = dict(PROBES)
            first = hit(probes['z8_front_range'])[1].json()['roads']
            probes['detail'] = '/api/roads/'+first[0]['id']
            result = {'label':args.label,'code_root':str(args.code_root),'commit':commit,'database':args.database,
                      'warm':{},'distinct':{},'cold':{},'shapes':{}}
            for name,path in probes.items():
                for _ in range(3):hit(path)
                samples = [hit(path)[0] for _ in range(30)]
                result['warm'][name] = summary(samples)
                body = hit(path)[1].json()
                if 'roads' in body and isinstance(body.get('count'),int):
                    result['shapes'][name] = {k:body.get(k) for k in ('count','count_exact','truncated')}|{'returned':len(body['roads'])}
                elif 'roads' in body:
                    result['shapes'][name] = {'groups':len(body['roads']),'first':body['roads'][0]['title'] if body['roads'] else None}
                print('warm',name,round(result['warm'][name]['p95_ms'],1),flush=True)
            rng = random.Random(84)
            for zoom in (4,5,6,7,8,9,10,12):
                result['distinct'][f'browse_z{zoom}'] = summary([hit(viewport(zoom,rng))[0] for _ in range(30)])
                print('distinct z',zoom,round(result['distinct'][f'browse_z{zoom}']['p95_ms'],1),flush=True)
            result['distinct']['search_common_names'] = summary([hit('/api/search?q='+requests.utils.quote(n))[0] for n in COMMON])
            for name in ('z4_west','z5_conus','z7_front_range','z8_front_range','z10_golden','search_main_street','search_literal','detail','status'):
                samples = []
                for _ in range(args.cold_samples):
                    evict(args.database); samples.append(hit(probes[name])[0])
                result['cold'][name] = summary(samples)
                print('cold',name,round(result['cold'][name]['p95_ms'],1),flush=True)
            mixed = [probes[n] for _ in range(20) for n in ('z8_front_range','detail','search_main_street','status')]
            with ThreadPoolExecutor(max_workers=4) as pool:
                concurrent = [ms for ms,_ in pool.map(hit, mixed)]
            result['concurrency4_mixed'] = summary(concurrent)
            result['api_peak_rss_bytes'] = max(memory) if memory else None
            result['db_cgroup'] = subprocess.check_output(['docker','exec',CONTAINER,'sh','-c','cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.events'],text=True)
            result['limits'] = ('Local macOS native API (gunicorn, 1 worker); PostGIS 17 1 GiB/0.5 CPU/no swap under amd64 emulation '
                                'on a 25 GB ext4 loop image. Loopback HTTP; not an internet or Render SLA.')
        finally:
            stop.set(); process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()
    (out/'latency.json').write_text(json.dumps(result,indent=2)+'\n')
    capture_plans(args.code_root, url, {k:probes[k] for k in ('z5_conus','z5_conus_count','z7_front_range','z8_front_range','search_main_street','search_literal')}, out)
    print(json.dumps({k:result[k] for k in ('concurrency4_mixed','api_peak_rss_bytes')},indent=2))


if __name__ == '__main__':
    main()
