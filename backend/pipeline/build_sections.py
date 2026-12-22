#!/usr/bin/env python3
"""Split P2 paths at safe county boundaries, then reuse P2 dataset scoring."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from pyproj import Transformer
from shapely import wkb
from shapely.geometry import LineString
from shapely.ops import transform

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import score_config as scores
from core.sections import section_ranges, section_metadata
from core.turn_score import metric_points
from pipeline.section_geography import Counties, coverage_from_poly
from pipeline.score_roads import enrich, JSON_FIELDS
from pipeline.build_precomputed_roads import output_row
from core.surface import classify_path

MERCATOR = Transformer.from_crs(4326,3857,always_xy=True).transform


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def subpath(coords, distances, start, end):
    positions = np.concatenate(([start],distances[(distances>start)&(distances<end)],[end]))
    keep = np.concatenate(([True],np.diff(distances)>1e-9))
    return LineString(np.column_stack([np.interp(positions,distances[keep],coords[keep,i]) for i in (0,1)]))


def clipped_attributes(row, coords, distances, start, end):
    source = json.loads(row['properties'])
    # Original P1 way lengths are Web Mercator. Map exact cumulative boundaries
    # into the same physical measure as the parent runs, not a global proportion.
    merc = np.asarray(transform(MERCATOR,LineString(coords)).coords)
    merc_dist = np.concatenate(([0.],np.cumsum(np.linalg.norm(np.diff(merc,axis=0),axis=1))))
    raw, offset = [], 0.
    for way in source['way_attributes']:
        a,b = np.interp([offset,offset+way['length_m']],merc_dist,distances)
        # Projection roundoff at a source-way boundary must not introduce a
        # nanometre of the next way's dirt into an otherwise paved section.
        a = start if abs(a-start)<1e-7 else end if abs(a-end)<1e-7 else a
        b = start if abs(b-start)<1e-7 else end if abs(b-end)<1e-7 else b
        overlap = max(0., min(end,b)-max(start,a))
        zero_connector = way['length_m'] == 0 and (start <= a < end or a == end == distances[-1])
        if overlap > 0 or zero_connector:
            raw.append({**way,'length_m':overlap,'length_share':overlap/(end-start)})
        offset += way['length_m']
    if abs(sum(w['length_m'] for w in raw)-(end-start)) > .01:
        raise ValueError(f'Way provenance fails section length conservation: {row["path_id"]}')
    source['way_attributes'] = raw
    shares = Counter()
    for way in raw:
        shares[way['tags'].get('highway',row['highway'])] += way['length_share']
    source['highway_length_shares'] = dict(shares)
    return source, raw


def build(input_path, output, counties_path, poly_path, index_path, percentile_reference=None):
    if output.exists():
        raise ValueError('Refusing to overwrite output')
    output.parent.mkdir(parents=True,exist_ok=True)
    staged = output.with_suffix('.sections.parquet')
    if staged.exists():
        raise ValueError('Choose a fresh staged output')
    counties = Counties(counties_path)
    source = pq.ParquetFile(input_path)
    removed = set((*scores.SCORE_COLUMNS,*JSON_FIELDS))
    fields = [f for f in source.schema_arrow if f.name not in removed]
    additions = [pa.field(k,pa.string()) for k in ('section_id','parent_stretch_id','prev_section_id','next_section_id','title','subtitle','dominant_county_fips')]
    additions += [pa.field(k,pa.int32()) for k in ('section_index','section_count')]
    additions += [pa.field(k,pa.list_(pa.string())) for k in ('counties','states')]
    additions += [pa.field(k,pa.float64()) for k in ('section_start_m','section_end_m')]
    schema = pa.schema(fields+additions,metadata=source.schema_arrow.metadata)
    paths, total, split = 0,0,0
    longest = None
    decisions, examples = [], []
    with pq.ParquetWriter(staged,schema) as writer:
        for batch in source.iter_batches(batch_size=1000):
            output_rows=[]
            for row in batch.to_pylist():
                coords=np.asarray(wkb.loads(row['geometry']).coords)
                metric=metric_points(coords)
                distances=np.concatenate(([0.],np.cumsum(np.linalg.norm(np.diff(metric,axis=0),axis=1))))
                intervals=counties.intervals(coords,metric)
                ranges,cuts=section_ranges(distances[-1],intervals,json.loads(row['display_runs']))
                metadata=section_metadata(row['path_id'],row['stretch_id'],ranges,intervals,counties.records,row['road_name'],row.get('ref'))
                if len(ranges)>1:split+=1
                for cut in cuts:
                    decisions.append({'path_id':row['path_id'],'road_name':row['road_name'],**cut})
                for meta,(start,end) in zip(metadata,ranges):
                    result={k:v for k,v in row.items() if k not in removed}
                    geometry=subpath(coords,distances,start,end) if len(ranges)>1 else LineString(coords)
                    if len(ranges)>1:
                        result.update(output_row(row['road_name'],row['highway'],row.get('region'),transform(MERCATOR,geometry),1.))
                    properties,ways=clipped_attributes(row,coords,distances,start,end)
                    result.update(meta,geometry=wkb.dumps(geometry),length_m=end-start,
                                  length_mi=(end-start)/scores.METRES_PER_MILE,
                                  properties=json.dumps(properties),way_ids=sorted({w['way_id'] for w in ways}),
                                  center_lon=geometry.centroid.x,center_lat=geometry.centroid.y,
                                  **classify_path(ways))
                    output_rows.append(result)
                    if longest is None or result['length_mi']>longest['length_mi']:
                        longest={k:result[k] for k in ('section_id','road_name','subtitle','length_mi')}
                    if result.get('ref') in ('CO 46','US 550'):
                        examples.append({k:result[k] for k in ('section_id','path_id','road_name','ref','subtitle','length_mi','section_start_m','section_end_m')})
                paths+=1
            writer.write_table(pa.Table.from_pylist(output_rows,schema=schema))
            total+=len(output_rows)
            if paths%10000==0:print(f'Sectioned {paths} paths -> {total} rows',flush=True)
    coverage=coverage_from_poly(poly_path,output.parent/'coverage.geojson')
    report={'input_paths':paths,'split_paths':split,'sections':total,'longest':longest,
            'cuts':decisions,'named_examples':examples,
            'sources':{str(p):digest(p) for p in (input_path,counties_path,poly_path)},
            'coverage':coverage['properties']}
    output.with_suffix('.report.json').write_text(json.dumps(report,indent=2)+'\n')
    if percentile_reference:
        report['score_percentile_reference']={'population':'unfiltered scored paths',
          'sha256':digest(percentile_reference),
          'path':str(percentile_reference),'renormalized':False}
        output.with_suffix('.report.json').write_text(json.dumps(report,indent=2)+'\n')
    enrich(staged,output,index_path,percentile_reference)
    if percentile_reference:
        reference=output.with_suffix('.percentiles.parquet')
        report['score_percentile_reference'].update(artifact=reference.name,artifact_sha256=digest(reference))
        output.with_suffix('.report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('cuts','named_examples')},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('input','output','counties','poly','junction-index'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--score-reference',type=Path,help='Retain unfiltered percentile context after strict scoping.')
    args=parser.parse_args()
    build(args.input,args.output,args.counties,args.poly,args.junction_index,args.score_reference)
