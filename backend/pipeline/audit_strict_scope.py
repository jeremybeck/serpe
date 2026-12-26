#!/usr/bin/env python3
"""Audit strict exclusions in the original percentile context, including split effects."""
import argparse
import json
from pathlib import Path
import sys
import pyarrow as pa
import pyarrow.parquet as pq
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.scope_roads import keep
from pipeline.build_sections import build,digest
from core.section_config import NO_SPLIT_UNDER_MI

def audit(source_path,kept_path,counties,poly,index,out):
    out=Path(out)
    if out.exists():raise ValueError('Fresh audit directory required')
    out.mkdir(parents=True)
    source=pq.ParquetFile(source_path)
    long_path=out/'dropped-long-paths.parquet'
    short_count=short_high=long_count=0
    with pq.ParquetWriter(long_path,source.schema_arrow) as writer:
        for batch in source.iter_batches(batch_size=1000):
            long=[]
            for row in batch.to_pylist():
                if keep(row):continue
                if row['scored_length_m']/1609.344>=NO_SPLIT_UNDER_MI:
                    long.append(row);long_count+=1
                else:
                    short_count+=1;short_high+=row['score_0_100']>=50
            writer.write_table(pa.Table.from_pylist(long,schema=source.schema_arrow))
    long_sections=long_high=0
    if long_count:
        sections=out/'dropped-long-sections.parquet'
        build(long_path,sections,counties,poly,index,source_path)
        for batch in pq.ParquetFile(sections).iter_batches(batch_size=1000,columns=['score_0_100']):
            for row in batch.to_pylist():
                long_sections+=1;long_high+=row['score_0_100']>=50
    residential=below_score=below_length=0
    for batch in pq.ParquetFile(kept_path).iter_batches(batch_size=1000,columns=['highway','score_0_100','length_mi']):
        for row in batch.to_pylist():
            if row['highway']=='residential':
                residential+=1;below_score+=row['score_0_100']<50;below_length+=row['length_mi']<.5
    result={'unfiltered_source_sha256':digest(source_path),'kept_sections_sha256':digest(kept_path),
            'kept_residential_sections':residential,'kept_residential_sections_below_global_50':below_score,
            'kept_residential_sections_below_half_physical_mile':below_length,
            'non_kept_short_paths_sections':short_count,'non_kept_long_paths':long_count,
            'non_kept_long_sections':long_sections,'non_kept_sections_score_ge50':short_high+long_high,
            'non_kept_total_sections':short_count+long_sections,
            'method':'Below25physicalmiles sections never split; use original score. Actually section/rescore longer exclusions against original unfiltered reference. No reduced-set renormalization.'}
    (out/'audit.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('source','kept','counties','poly','junction-index','output-dir'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    audit(args.source,args.kept,args.counties,args.poly,args.junction_index,args.output_dir)
