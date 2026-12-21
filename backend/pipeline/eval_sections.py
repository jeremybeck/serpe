#!/usr/bin/env python3
"""Verify full-build section identity/conservation, scoring and named geography."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pyarrow.parquet as pq
from shapely import wkb
from shapely.geometry import Point,shape

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import score_config as cfg,section_config as sections
from core.turn_score import metric_points
from core.surface import classify_path
from pipeline.eval_scores import validate
from pipeline.section_geography import Counties


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('input','parents','build-report','counties','coverage','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    fields=['path_id','section_id','stretch_id','parent_stretch_id','geometry','properties','road_name','subtitle',
            'counties','states','section_index','section_count','prev_section_id','next_section_id',
            'section_start_m','section_end_m','length_mi','surface_class','paved_share','unpaved_share','unknown_share','display_runs',*cfg.SCORE_COLUMNS]
    rows=pq.read_table(args.input,columns=fields).to_pylist()
    assert len({r['section_id'] for r in rows})==len(rows)
    score_validation=validate(rows)
    assert score_validation['passes'],score_validation
    groups=defaultdict(list)
    for row in rows:groups[row['path_id']].append(row)
    source=pq.read_table(args.parents,columns=['path_id','stretch_id','geometry','way_ids','road_name','ref','display_runs']).to_pylist()
    assert len(groups)==len(source)
    counts=defaultdict(int)
    for parent in source:
        children=sorted(groups[parent['path_id']],key=lambda r:r['section_index'])
        length=np.linalg.norm(np.diff(metric_points(wkb.loads(parent['geometry']).coords),axis=0),axis=1).sum()
        assert abs(children[0]['section_start_m'])<1e-6
        assert abs(children[-1]['section_end_m']-length)<1e-6
        if length<sections.NO_SPLIT_UNDER_MI*cfg.METRES_PER_MILE:
            assert len(children)==1
        if len(children)==1:assert children[0]['section_id']==parent['path_id']
        way_ids=set()
        for i,child in enumerate(children):
            assert child['section_count']==len(children) and child['section_index']==i+1
            assert child['parent_stretch_id']==child['stretch_id']==parent['stretch_id']
            assert child['prev_section_id']==(children[i-1]['section_id'] if i else None)
            assert child['next_section_id']==(children[i+1]['section_id'] if i+1<len(children) else None)
            if len(children)>1:
                assert child['section_end_m']-child['section_start_m']>=sections.MIN_SECTION_MI*cfg.METRES_PER_MILE-1e-6
            if i:
                cut=child['section_start_m']
                assert abs(cut-children[i-1]['section_end_m'])<1e-6
                assert any(a-1e-6<=cut<=b+1e-6 and bucket<3 for a,b,bucket in json.loads(parent['display_runs']))
                assert np.allclose(wkb.loads(children[i-1]['geometry']).coords[-1],wkb.loads(child['geometry']).coords[0],atol=1e-10,rtol=0)
            ways=json.loads(child['properties'])['way_attributes'];way_ids.update(w['way_id'] for w in ways)
            surface=classify_path(ways)
            assert surface['surface_class']==child['surface_class']
            assert all(abs(surface[k]-child[k])<1e-12 for k in ('paved_share','unpaved_share','unknown_share'))
            assert abs(sum(w['length_m'] for w in ways)-(child['section_end_m']-child['section_start_m']))<.01
            if '00000' in child['counties']:counts['unknown_county_sections']+=1
        assert way_ids==set(parent['way_ids'])
    co46=[r for r in rows if r['road_name']=='Golden Gate Canyon Road']
    assert co46 and co46[0]['subtitle']=='CO-46 · Jefferson Co., CO'
    red=next(p for p in source if p['road_name']=='Million Dollar Highway')
    county_index=Counties(args.counties)
    coords=np.asarray(wkb.loads(red['geometry']).coords)
    intervals=county_index.intervals(coords,metric_points(coords))
    red_lines=[]
    for left,right in zip(intervals,intervals[1:]):
        if {left[2],right[2]}=={'08091','08111'}:
            buckets=[bucket for a,b,bucket in json.loads(red['display_runs']) if a<=left[1]<=b]
            red_lines.append({'county_line_m':left[1],'buckets':buckets})
            assert buckets
    assert red_lines and len(groups[red['path_id']])==1
    coverage=shape(json.loads(args.coverage.read_text())['geometry'])
    assert coverage.covers(Point(-104.9903,39.7392)) and not coverage.covers(Point(-87.6298,41.8781))
    build=json.loads(args.build_report.read_text())
    moved=[c for c in build['cuts'] if c['retained'] and c['cut_m'] is not None and abs(c['cut_m']-c['county_line_m'])>1]
    parents={p['path_id']:p for p in source}
    for event in moved:
        runs=json.loads(parents[event['path_id']]['display_runs'])
        event['original_buckets']=[v for a,b,v in runs if a<=event['county_line_m']<=b]
        event['safe_neighbor_buckets']=[v for a,b,v in runs if a-1e-6<=event['cut_m']<=b+1e-6]
        assert min(event['original_buckets'])>=3
        assert min(event['safe_neighbor_buckets'])<=2
    report={'paths':len(source),'split_paths':sum(len(v)>1 for v in groups.values()),'sections':len(rows),
            'longest':max(({k:r[k] for k in ('section_id','road_name','subtitle','length_mi')} for r in rows),key=lambda r:r['length_mi']),
            'scores':score_validation,'unknown_county_sections':counts['unknown_county_sections'],
            'co46_subtitle':co46[0]['subtitle'],'red_mountain':{'path_id':red['path_id'],'length_mi':groups[red['path_id']][0]['length_mi'],'sections':1,'county_lines':red_lines,
              'note':'Retained P2 display bucket at exact TIGER line is Relaxed, unlike the plan assumption. The <25mi path is never split; synthetic tests verify moving a boundary inside a twisty run.'},
            'moved_county_line_events':moved,'distinct_moved_cuts':len({(r['path_id'],r['cut_m']) for r in moved}),
            'coverage':{'denver':True,'chicago':False},'input_sha256':hashlib.sha256(args.input.read_bytes()).hexdigest(),
            'source_hashes':build['sources']}
    args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
