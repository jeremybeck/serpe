#!/usr/bin/env python3
"""Reproduce P2 calibration, comparable Colorado top20 and dataset invariants."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import pyarrow.parquet as pq

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import score_config as cfg
from core.turn_score import score_path


def calibration():
    root=Path(__file__).resolve().parents[1]/'fixtures'
    prototype={r['id']:r for r in json.loads((root/'score_prototype.json').read_text())['roads']}
    cases=json.loads((root/'score_calibration.json').read_text())['roads']
    rows=[]
    parity=[]
    for case in cases:
        if 'prototype_id' in case:
            road=prototype[case['prototype_id']]
            coords=[[lon,lat] for lat,lon in road['points']]
        else:
            coords=case['coordinates']
        result=score_path(coords)
        if 'prototype_id' in case:
            parity.append((case['prototype_id'],road['peakDensity'],result['peak_density']))
        rows.append({k:v for k,v in case.items() if k!='coordinates'} | {
            'peak_density':result['peak_density'],'label_step':result['label_step'],
            'label':cfg.LABELS[result['label_step']-1],
            'passed':case['expected_min_step']<=result['label_step']<=case['expected_max_step']})
    expected=sorted(parity,key=lambda r:r[1]);actual={r[0]:i for i,r in enumerate(sorted(parity,key=lambda r:r[2]))}
    n=len(parity);rho=1-6*sum((i-actual[r[0]])**2 for i,r in enumerate(expected))/(n*(n*n-1))
    return {'thresholds_before':[300,850,1080,1380],'thresholds_after':list(cfg.LABEL_THRESHOLDS),
            'reason':'Twisty850→600 separates calibrated mountain minimum642.844 from urban maximum79.5; density/order unchanged.',
            'prototype_spearman':rho,'passes':rho>=.9 and all(r['passed'] for r in rows),
            'SHOW_HAIRPINS':cfg.SHOW_HAIRPINS,'roads':rows}


def validate(rows):
    errors=[]
    for row in rows:
        length=row['scored_length_m'];start=row['best_stretch_start_m'];end=row['best_stretch_end_m']
        valid=all(math.isfinite(row[k]) for k in cfg.FLOAT_COLUMNS)
        valid &= 0<=row['score_0_100']<=100 and 1<=row['label_step']<=5
        # A fixed-width window can omit curves at opposite ends of a longer
        # road, so its maximum average need not exceed the whole-road mean.
        maximum_density = max(cfg.BUCKET_WEIGHTS)*cfg.METRES_PER_MILE
        valid &= 0 <= row['peak_density'] <= maximum_density+1e-7
        valid &= 0 <= row['overall_density'] <= maximum_density+1e-7
        valid &= -1e-7<=start<=end<=length+1e-7
        valid &= abs(end-start-min(length,cfg.HEADLINE_WINDOW_MI*cfg.METRES_PER_MILE))<1e-6
        runs=json.loads(row['display_runs'])
        valid &= bool(runs) and abs(runs[0][0])<1e-7 and abs(runs[-1][1]-length)<1e-6
        for i,(a,b,bucket) in enumerate(runs):
            valid &= 1<=bucket<=5 and b>a
            valid &= length<cfg.DISPLAY_RUN_MIN_M or b-a>=cfg.DISPLAY_RUN_MIN_M-1e-7
            if i:valid &= abs(a-runs[i-1][1])<1e-6
        if not valid:errors.append(row['path_id'])
    ranked=sorted(rows,key=lambda r:(r['peak_density'],r['curvy_length_m']))
    monotonic=all(a['score_0_100']<=b['score_0_100']+1e-9 for a,b in zip(ranked,ranked[1:]))
    return {'rows':len(rows),'invalid_rows':errors,'percentile_order_monotonic':monotonic,
            'passes':not errors and monotonic}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args();args.output_dir.mkdir(parents=True,exist_ok=True)
    report=calibration()
    fields=['path_id','road_name','length_mi','avg_speed_kph','curvature_peak','curvature_avg','fd_peak','fd_overall','score','display_runs',*cfg.SCORE_COLUMNS]
    rows=pq.read_table(args.input,columns=fields).to_pylist()
    report['dataset']=validate(rows)
    report['input_sha256']=hashlib.sha256(args.input.read_bytes()).hexdigest()
    (args.output_dir/'score-calibration.json').write_text(json.dumps(report,indent=2)+'\n')
    lines=['# Colorado score calibration','','Provisional thresholds [300,850,1080,1380] → [300,600,1080,1380].',
           f'Prototype geometry Spearman: {report["prototype_spearman"]:.6f}. Hairpins remain hidden.',
           'Threshold movement changes labels, not density or ordering. Frozen fixtures preserve exact source geometry.',
           '','','| Road | Kind | Density/mi | Label | Pass |','| --- | --- | ---: | --- | --- |']
    for r in report['roads']:lines.append(f'| {r["name"]} | {r["kind"]} | {r["peak_density"]:.2f} | {r["label"]} | {r["passed"]} |')
    lines += ['',f'Dataset invariant check: {len(rows)} rows, {len(report["dataset"]["invalid_rows"])} invalid rows; percentile monotonic={report["dataset"]["percentile_order_monotonic"]}.','']
    (args.output_dir/'score-calibration.md').write_text('\n'.join(lines))
    filtered=[r for r in rows if r['length_mi']>=5 and r['avg_speed_kph']>=20*1.60934]
    old=[r for r in filtered if r['curvature_peak']>=.003 or max(r['fd_peak'],r['fd_overall'])>=1.08]
    old.sort(key=lambda r:(-r['curvature_peak'],-r['curvature_avg'],-r['score'],-r['fd_peak'],-r['fd_overall']))
    new=sorted([r for r in filtered if r['label_step']>=2],key=lambda r:(-r['peak_density'],-r['curvy_length_m']))
    lines=['# Colorado top20: legacy versus P2','','Both lists apply existing default ≥5mi and ≥20mph filters. Legacy uses its straight-road filter; P2 uses Flowing+. No surface filter is applied yet.','','| Rank | Legacy curvature_peak road | P2 peak_density road | P2 density |','| ---: | --- | --- | ---: |']
    for i,(a,b) in enumerate(zip(old[:20],new[:20]),1):lines.append(f'| {i} | {a["road_name"]} | {b["road_name"]} | {b["peak_density"]:.2f} |')
    (args.output_dir/'score-top20.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps({'calibration_passes':report['passes'],'spearman':report['prototype_spearman'],'dataset':report['dataset']},indent=2))
    if not report['passes'] or not report['dataset']['passes']:raise SystemExit(1)


if __name__=='__main__':main()
