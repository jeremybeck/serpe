#!/usr/bin/env python3
"""A2 PostGIS integration on the dedicated local serpe-postgis-a2-int84 container.

Builds three fixture databases (only in that container) and runs:
- the A1 browse contract on every migration with the census-gated road_browse table;
- the state filter there, on the 011 schema (hidden: no states yet) and on the 010 view;
- the same contract on 001-010 only (fallback to the 010 view, unchanged path);
- A2 low-zoom/search/rebuild/delete-first checks;
- full-Colorado search relevance on 001-011 (--colorado).
Override the target with SERPE_A2_PG (host:port) and SERPE_A2_CONTAINER.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'backend'))
CONTAINER = os.environ.get('SERPE_A2_CONTAINER', 'serpe-postgis-a2-int84')
HOST = os.environ.get('SERPE_A2_PG', '127.0.0.1:55486')
BASE = f'postgresql://serpe:serpe_dev_password@{HOST}/'
COLORADO = Path('/Users/jmbeck/.openrig/workspace/worktrees/serpe-int74-p4/backend/data/p4/colorado')
LATEST = max(int(p.name[:3]) for p in (ROOT/'backend/migrations').glob('0[0-9][0-9]_*.sql'))
FIXTURE_COVERAGE = {'type':'Feature','properties':{'name':'fixture'},'geometry':{
    'type':'Polygon','coordinates':[[[-109,37],[-102,37],[-102,41],[-109,41],[-109,37]]]}}


def psql(db, sql):
    subprocess.run(['docker','exec','-i',CONTAINER,'psql','-U','serpe','-d',db,'-v','ON_ERROR_STOP=1','-q'],
                   input=sql, text=True, check=True, capture_output=True)


def fresh(db, last_migration, source, coverage):
    psql('postgres', f'drop database if exists {db} with (force);')
    subprocess.run(['docker','exec',CONTAINER,'createdb','-U','serpe',db], check=True, capture_output=True)
    for migration in sorted((ROOT/'backend/migrations').glob('0[0-9][0-9]_*.sql')):
        if int(migration.name[:3]) <= last_migration:
            psql(db, migration.read_text())
    # The plain loader, as A1 used: the fixture keeps one deliberately unscored row,
    # which the atomic replace path (correctly) refuses.
    subprocess.run([sys.executable,'backend/pipeline/load_roads_to_postgis.py','--input',str(source),'--coverage',str(coverage),
                    '--region','test','--database-url',BASE+db],cwd=ROOT,check=True,capture_output=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--colorado', action='store_true', help='Also (re)build and run full-Colorado search relevance.')
    parser.add_argument('-k', help='pytest -k expression')
    args = parser.parse_args()
    for key in list(os.environ):
        if key.startswith('PG'):del os.environ[key]
    work = ROOT/'backend/data/a2'; work.mkdir(parents=True, exist_ok=True)
    import geopandas as gpd
    from pipeline.browse_api_fixture import fixture_rows
    source = work/'fixture.parquet'; coverage = work/'fixture-coverage.geojson'
    gpd.GeoDataFrame(fixture_rows(), crs=4326).to_parquet(source, index=False)
    coverage.write_text(json.dumps(FIXTURE_COVERAGE))
    fresh('serpe_a2_test', LATEST, source, coverage)
    fresh('serpe_a2_pre013', 11, source, coverage)  # published by 013-aware code on the 011 schema
    fresh('serpe_a2_view', 10, source, coverage)
    if args.colorado:
        fresh('serpe_a2_colorado', 11, COLORADO/'sections.parquet', COLORADO/'coverage.geojson')
    env = {k:v for k,v in os.environ.items() if not k.startswith('PG')}
    env['MPLCONFIGDIR'] = str(work/'mplconfig')
    env['SERPE_A2_TESTS'] = '1'
    runs = [('serving', 'serpe_a2_test', ['backend/test_browse_postgis.py','backend/test_a2_postgis.py','backend/test_states_postgis.py']),
            ('serving-pre013', 'serpe_a2_pre013', ['backend/test_states_postgis.py']),
            ('view-fallback', 'serpe_a2_view', ['backend/test_browse_postgis.py','backend/test_states_postgis.py'])]
    if args.colorado:
        runs.append(('colorado', 'serpe_a2_colorado', ['backend/test_search_relevance_postgis.py']))
    failed = 0
    for label, db, tests in runs:
        url = BASE+db
        print(f'== {label}: {db}', flush=True)
        command = [sys.executable,'-m','pytest','-q','-m','postgis',*tests]
        if args.k:command += ['-k', args.k]
        failed |= subprocess.call(command, env={**env,'DATABASE_URL':url,'SERPE_BROWSE_FIXTURE_URL':url}, cwd=ROOT)
    raise SystemExit(failed)


if __name__ == '__main__':
    main()
