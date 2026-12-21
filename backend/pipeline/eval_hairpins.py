#!/usr/bin/env python3
"""Deterministic geometry-only audit sample and plots for hidden hairpin counts."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import random
import sqlite3
import sys

import numpy as np
import pyarrow.parquet as pq
from shapely import wkb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import score_config as cfg


def samples(input_path, count, seed):
    candidates = []
    for row in pq.read_table(input_path, columns=['path_id', 'road_name', 'geometry', 'hairpin_events']).to_pylist():
        coords = np.asarray(wkb.loads(row['geometry']).coords)
        origin = coords[0]
        scale = math.cos(math.radians(float(np.mean(coords[:, 1]))))
        for event in json.loads(row['hairpin_events']):
            point = event['point']
            lon = origin[0]+math.degrees(point[0]/(6371008.8*scale))
            lat = origin[1]+math.degrees(point[1]/6371008.8)
            candidates.append({'path_id': row['path_id'], 'road_name': row['road_name'],
                               'event': event, 'center': [lon,lat], 'path_coordinates': coords.tolist()})
    candidates.sort(key=lambda r:(r['path_id'],r['event']['distance_m']))
    chosen = random.Random(seed).sample(candidates, min(count,len(candidates)))
    for i,row in enumerate(chosen,1):
        row['audit_id'] = i
    return chosen,len(candidates)


def plot_sample(chosen, exported, index_path, output):
    os.environ['MPLCONFIGDIR'] = str(Path(__file__).resolve().parents[1]/'data/p2/mplconfig')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    contexts = [[] for _ in chosen]
    boxes = []
    for row in chosen:
        lon,lat = row['center']
        dx = math.degrees(230/(6371008.8*math.cos(math.radians(lat))))
        dy = math.degrees(230/6371008.8)
        boxes.append((lon-dx,lat-dy,lon+dx,lat+dy))
    # One streaming pass, including unnamed service roads, for plot context.
    with exported.open() as handle:
        for line in handle:
            feature = json.loads(line.strip().lstrip('\x1e'))
            coords = feature['geometry']['coordinates']
            lo=min(p[0] for p in coords);hi=max(p[0] for p in coords)
            bottom=min(p[1] for p in coords);top=max(p[1] for p in coords)
            for i,(a,b,c,d) in enumerate(boxes):
                if lo<=c and hi>=a and bottom<=d and top>=b:
                    contexts[i].append(coords)
    with sqlite3.connect(Path(index_path).resolve().as_uri()+'?mode=ro',uri=True) as conn:
        for page in range(math.ceil(len(chosen)/8)):
            fig,axes = plt.subplots(4,2,figsize=(10,14))
            for cell,ax in enumerate(axes.flat):
                index=page*8+cell
                if index>=len(chosen):ax.axis('off');continue
                row=chosen[index];origin=np.asarray(row['center']);scale=math.cos(math.radians(origin[1]))
                def metric(coords):
                    return np.radians(np.asarray(coords)-origin)*np.array([6371008.8*scale,6371008.8])
                for coords in contexts[index]:
                    xy=metric(coords);ax.plot(xy[:,0],xy[:,1],color='#b7b7b7',linewidth=.9,zorder=1)
                path=metric(row['path_coordinates']);ax.plot(path[:,0],path[:,1],color='#1765ac',linewidth=2,zorder=2)
                a,b,c,d=boxes[index]
                junctions=conn.execute('select lon,lat from junctions where lon between ? and ? and lat between ? and ?', (a,c,b,d)).fetchall()
                if junctions:
                    xy=metric(junctions);ax.scatter(xy[:,0],xy[:,1],marker='^',s=18,c='#9227a3',zorder=3)
                ax.scatter([0],[0],s=45,c='red',zorder=4)
                circle=plt.Circle((0,0),cfg.JUNCTION_EXCLUSION_M,fill=False,color='red',linestyle=':')
                ax.add_patch(circle);ax.set_xlim(-210,210);ax.set_ylim(-210,210);ax.set_aspect('equal');ax.grid(alpha=.2)
                ax.set_title(f'{row["audit_id"]}: {row["road_name"]}\n{row["event"]["distance_m"]:.0f}m; {row["event"]["angle_degrees"]:.1f}°',fontsize=9)
            fig.suptitle('Hairpin audit: blue=path; gray=full drivable context; triangles=junctions; red=candidate/30m',fontsize=10)
            fig.tight_layout(rect=(0,0,1,.97));fig.savefig(output/f'page-{page+1:02d}.png',dpi=140);plt.close(fig)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--topology-export',type=Path,required=True)
    parser.add_argument('--junction-index',type=Path,required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--labels',type=Path,required=True)
    parser.add_argument('--seed',type=int,default=722026)
    parser.add_argument('--count',type=int,default=50)
    parser.add_argument('--no-plots',action='store_true')
    args=parser.parse_args();args.output_dir.mkdir(parents=True,exist_ok=True)
    chosen,total=samples(args.input,args.count,args.seed)
    if not args.no_plots:plot_sample(chosen,args.topology_export,args.junction_index,args.output_dir)
    if not args.labels.exists():
        args.labels.parent.mkdir(parents=True,exist_ok=True)
        with args.labels.open('w',newline='') as out:
            writer=csv.DictWriter(out,fieldnames=['audit_id','label','note']);writer.writeheader()
            writer.writerows({'audit_id':r['audit_id'],'label':'','note':''} for r in chosen)
    labels={int(r['audit_id']):r for r in csv.DictReader(args.labels.open())}
    allowed={'hairpin','junction','divided','other','uncertain',''}
    for row in chosen:
        item=labels[row['audit_id']];assert item['label'] in allowed
        row.update(label=item['label'],note=item['note'])
        row.pop('path_coordinates')
    unlabelled=sum(not r['label'] for r in chosen)
    precision=sum(r['label']=='hairpin' for r in chosen)/len(chosen) if chosen and not unlabelled else None
    report={'seed':args.seed,'total_accepted_candidates':total,'sample_size':len(chosen),
            'input_sha256':hashlib.sha256(args.input.read_bytes()).hexdigest(),
            'method':'Uniform sample of accepted candidates; geometry plots include full drivable context. Uncertain counts against precision.',
            'precision':precision,'unlabelled':unlabelled,'target':.9,
            'passes':precision is not None and precision>=.9,'SHOW_HAIRPINS':cfg.SHOW_HAIRPINS,
            'decision':'Keep hairpin counts and floor hidden pending independent audit/review; no automatic flag change.',
            'candidates':chosen}
    (args.output_dir.parent/'hairpin-audit.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='candidates'},indent=2))


if __name__=='__main__':main()
