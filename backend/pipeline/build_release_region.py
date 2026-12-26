#!/usr/bin/env python3
"""Build a pinned Colorado or US-West artifact on the operator's machine.

US West means the 13 Census western states (including AK/HI). PBFs must share
the same replication timestamp before merge. Raw data is never part of Git.
Completed steps are recorded with output checksums, not inferred from existence.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
WEST = ('alaska','arizona','california','colorado','hawaii','idaho','montana',
        'nevada','new-mexico','oregon','utah','washington','wyoming')


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def download(url,path):
    if path.exists():
        return
    partial=path.with_suffix(path.suffix+'.part')
    start=time.monotonic()
    offset=partial.stat().st_size if partial.exists() else 0
    request=urllib.request.Request(url,headers={'Range':f'bytes={offset}-'} if offset else {})
    with urllib.request.urlopen(request,timeout=60) as response:
        resumed=offset and response.status==206
        if resumed and not response.headers.get('Content-Range','').startswith(f'bytes {offset}-'):
            raise ValueError('Download resume has wrong Content-Range')
        with partial.open('ab' if resumed else 'wb') as stream:
            shutil.copyfileobj(response,stream,1024*1024)
    partial.rename(path)
    print(f'Downloaded {path.name}: {path.stat().st_size} bytes in {time.monotonic()-start:.1f}s',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--region',choices=['colorado','us-west','us'],required=True)
    parser.add_argument('--strict-scope',action='store_true',help='Owner-approved residential score>=50 and length>=0.5mi, before sections.')
    parser.add_argument('--download-only',action='store_true',help='Pin and verify source bytes; build later from the same directory.')
    parser.add_argument('--snapshot',required=True,help='Geofabrik YYMMDD archive, e.g.261220')
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--counties',type=Path,required=True)
    args=parser.parse_args()
    if len(args.snapshot)!=6 or not args.snapshot.isdigit():
        parser.error('snapshot must be YYMMDD')
    out=args.output_dir.resolve();out.mkdir(parents=True,exist_ok=True)
    state_names=('us',) if args.region=='us' else WEST if args.region=='us-west' else ('colorado',)
    def get_state(state):
        base='https://download.geofabrik.de/north-america/us' if state=='us' else 'https://download.geofabrik.de/north-america/us/'+state
        pbf=out/f'{state}-{args.snapshot}.osm.pbf';poly=out/f'{state}.poly'
        download(f'{base}-{args.snapshot}.osm.pbf',pbf);download(base+'.poly',poly)
        timestamp=subprocess.check_output(['osmium','fileinfo','-g','header.option.osmosis_replication_timestamp',str(pbf)],text=True).strip()
        return {'state':state,'url':f'{base}-{args.snapshot}.osm.pbf','pbf':str(pbf),'bytes':pbf.stat().st_size,
                'sha256':digest(pbf),'timestamp':timestamp,'poly_sha256':digest(poly)}
    with ThreadPoolExecutor(max_workers=2) as pool:
        sources=list(pool.map(get_state,state_names))
    (out/'sources.json').write_text(json.dumps(sources,indent=2)+'\n')
    if len({s['timestamp'] for s in sources})!=1 or not sources[0]['timestamp']:
        raise ValueError('State snapshots differ; refusing an inconsistent OSM merge')
    if args.download_only:
        print(json.dumps(sources,indent=2))
        return
    steps_path=out/'steps.json'
    steps=json.loads(steps_path.read_text()) if steps_path.exists() else {}
    def step(name,command,output):
        if name in steps:
            if digest(output)!=steps[name]['output_sha256'] or command!=steps[name]['command']:
                raise ValueError('Existing step does not match its evidence: '+name)
            return
        start=time.monotonic()
        print('Starting '+name,flush=True)
        with (out/f'{name}.log').open('w') as log:
            subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True)
        steps[name]={'command':command,'seconds':time.monotonic()-start,'output_sha256':digest(output),'bytes':output.stat().st_size}
        steps_path.write_text(json.dumps(steps,indent=2)+'\n')
        print(f'Completed {name}: {steps[name]["seconds"]:.1f}s',flush=True)
    merged=out/'region.osm.pbf'
    step('merge',['osmium','merge',*[s['pbf'] for s in sources],'-o',str(merged)],merged)
    # Union the actual extract polygons; keep this exact local poly beside the artifact.
    sys.path.insert(0,str(ROOT/'backend'))
    from pipeline.section_geography import coverage_from_poly
    from shapely.geometry import shape
    from shapely.ops import unary_union
    geometry=unary_union([shape(coverage_from_poly(out/f'{s}.poly',out/f'{s}-coverage.geojson')['geometry']) for s in state_names])
    polygons=list(geometry.geoms) if geometry.geom_type=='MultiPolygon' else [geometry]
    lines=[args.region]
    for i,polygon in enumerate(polygons):
        lines += [str(i), *[f' {x:.9f} {y:.9f}' for x,y in polygon.exterior.coords], 'END']
        for j,ring in enumerate(polygon.interiors):
            lines += [f'!{i}-{j}', *[f' {x:.9f} {y:.9f}' for x,y in ring.coords], 'END']
    poly=out/'region.poly';poly.write_text('\n'.join([*lines,'END','']))
    ingest=out/'ingest';base=out/'paths.parquet';index=out/'junctions.sqlite';scored=out/'scored.parquet';sections=out/'sections.parquet'
    python=sys.executable
    step('ingest',['bash','backend/pipeline/osmium_ingest.sh','--input',str(merged),'--output-dir',str(ingest)],ingest/'roads.geojsonseq')
    step('paths',[python,'backend/pipeline/build_precomputed_roads.py','--input',str(ingest/'roads.geojsonseq'),'--output',str(base),'--region',args.region],base)
    step('topology',[python,'backend/pipeline/build_junction_index.py','--pbf',str(merged),'--output',str(index)],index)
    step('score',[python,'backend/pipeline/score_roads.py','--input',str(base),'--output',str(scored),'--junction-index',str(index)],scored)
    section_input=scored
    if args.strict_scope:
        section_input=out/'strict-scoped.parquet'
        step('strict-scope',[python,'backend/pipeline/scope_roads.py','--input',str(scored),'--output',str(section_input)],section_input)
    step('sections',[python,'backend/pipeline/build_sections.py','--input',str(section_input),'--output',str(sections),
         '--counties',str(args.counties.resolve()),'--poly',str(poly),'--junction-index',str(index),
         *(['--score-reference',str(scored)] if args.strict_scope else [])],sections)
    print(json.dumps({'artifact':str(sections),'sources':str(out/'sources.json'),'steps':str(steps_path)},indent=2))


if __name__=='__main__':
    main()
