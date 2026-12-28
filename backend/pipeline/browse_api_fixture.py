#!/usr/bin/env python3
"""Synthetic API transport rows; assigned metrics are not calibration data."""
import argparse
import json
from pathlib import Path
import sys
import geopandas as gpd
from shapely.geometry import LineString
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import score_config as cfg


def fixture_states(i):
    """State-filter slice 02: some roads cross the CO/WY line (listed in both), some are WY only,
    and some carry only the pipeline's unassigned code 'US' (in no state)."""
    return ['CO','WY'] if i%10==5 else ['WY'] if i%10==9 else ['US'] if i%50==7 else ['CO']


def fixture_rows():
    rows=[]
    for i in range(400):
        step=i%5+1;length=1.5 if i%7==0 else 6.+i/100
        surface='gravel' if i%4==0 else 'asphalt'
        lon=-105.4+(i%20)*.005;lat=39.7+(i//20)*.005
        geometry=LineString([(lon,lat),(lon+.04,lat+.03)])
        section=f'fixture-{i:03d}';path=section;parent=section
        index,count,prev,nxt=1,1,None,None
        if i in (1,2):
            path='fixture-pair';parent='fixture-parent';index=i;count=2
            section=f'fixture-pair-08059'+('' if i==1 else '-2')
            prev='fixture-pair-08059' if i==2 else None
            nxt='fixture-pair-08059-2' if i==1 else None
        name='Pair Road' if i in (1,2) else f'Test Road {i:03d}'
        ref='I 70;US 24' if i==3 else 'CO 72'
        metres=length*cfg.METRES_PER_MILE
        props={'way_attributes':[{'way_id':i+1,'length_m':metres,'tags':{'highway':'secondary','surface':surface}}]}
        row=dict(section_id=section,path_id=path,stretch_id=parent,parent_stretch_id=parent,
            path_index=1,path_count=1,section_index=index,section_count=count,prev_section_id=prev,next_section_id=nxt,
            title=name,road_name=name,subtitle=('I 70' if i==3 else 'CO-72')+' · Jefferson Co., CO',ref=ref,
            counties=['08059'],states=fixture_states(i),highway='secondary',highway_dominant='secondary',way_ids=[i+1],
            lanes_min=1 if i%3==0 else 2,lanes_max=2,maxspeed_mph=45.,
            geometry=geometry,length_m=metres,length_mi=length,avg_speed_kph=70.,fd_peak=1.2,fd_overall=1.1,
            curvature_peak=.02,curvature_avg=.004,score=1.2,properties=json.dumps(props),
            peak_density=step*400.,overall_density=step*200.,score_0_100=i/399*100,
            best_stretch_start_m=0.,best_stretch_end_m=min(metres,2*cfg.METRES_PER_MILE),
            complexity=1.2,scored_length_m=metres,curvy_length_m=metres*.5,label_step=step,
            hairpin_count=999,hairpin_window_count=999,display_runs=json.dumps([[0,metres,step]]),
            heatmap_segments=json.dumps([{'coordinates':[[lat,lon],[lat+.03,lon+.04]],'color':cfg.BUCKET_COLORS[step-1],
                                        'bucket':step,'start_m':0,'end_m':metres}]))
        rows.append(row)
    partial={**rows[11],'section_id':'unscored','path_id':'unscored','stretch_id':'unscored','parent_stretch_id':'unscored',
             'road_name':'Unscored sharp','title':'Unscored sharp','peak_density':None}
    rows.append(partial)
    return rows


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.parent.mkdir(parents=True,exist_ok=True)
    gpd.GeoDataFrame(fixture_rows(),crs=4326).to_parquet(args.output,index=False)
    print('Wrote401 transport rows')
