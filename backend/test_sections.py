import sys
from pathlib import Path

import pytest

sys.path.insert(0,str(Path(__file__).parent))
from core.sections import section_ranges, section_metadata
from core.score_config import METRES_PER_MILE as M
from core import section_config as cfg

COUNTIES={'08059':{'name':'Jefferson','state':'CO'},'08013':{'name':'Boulder','state':'CO'}}


def sections(length=40, crossing=20, runs=None):
    intervals=[(0,crossing*M,'08059'),(crossing*M,length*M,'08013')]
    ranges,cuts=section_ranges(length*M,intervals,runs or [[0,length*M,1]])
    return section_metadata('path','stretch',ranges,intervals,COUNTIES,'Peak to Peak','CO-72'),cuts


def test_40_miles_ids_labels_and_links():
    rows,_=sections()
    assert [r['section_id'] for r in rows]==['path-08059','path-08013']
    assert rows[0]['subtitle']=='CO-72 · Jefferson Co., CO'
    assert rows[0]['next_section_id']==rows[1]['section_id']
    assert rows[1]['prev_section_id']==rows[0]['section_id']
    assert rows[0]['prev_section_id'] is None and rows[1]['next_section_id'] is None
    assert all(r['path_id']=='path' and r['parent_stretch_id']=='stretch' for r in rows)
    assert rows==sections()[0]


def test_cut_moves_out_of_twisty_run_to_nearest_low_segment():
    rows,cuts=sections(runs=[[0,19*M,1],[19*M,21.5*M,4],[21.5*M,40*M,2]])
    assert rows[0]['section_end_m']==19*M
    assert cuts[0]['retained']
    assert rows[1]['dominant_county_fips']=='08013'


def test_no_cut_when_no_low_run_nearby():
    rows,cuts=sections(runs=[[0,10*M,1],[10*M,30*M,4],[30*M,40*M,1]])
    assert len(rows)==1 and rows[0]['section_id']=='path'
    assert cuts[0]['cut_m'] is None


def test_20_mile_path_never_splits():
    rows,_=sections(length=20,crossing=10)
    assert len(rows)==1 and rows[0]['counties']==['08013','08059']


def test_short_remainder_merges():
    rows,_=sections(crossing=38.5)
    assert len(rows)==1 and rows[0]['section_id']=='path'


def test_reentry_suffix_and_minimum_conservation():
    intervals=[(0,10*M,'08059'),(10*M,20*M,'08013'),(20*M,40*M,'08059')]
    ranges,_=section_ranges(40*M,intervals,[[0,40*M,2]])
    rows=section_metadata('p','s',ranges,intervals,COUNTIES,'Road',None)
    assert [r['section_id'] for r in rows]==['p-08059','p-08013','p-08059-2']
    assert sum(b-a for a,b in ranges)==pytest.approx(40*M)
    assert all(b-a>=cfg.MIN_SECTION_MI*M for a,b in ranges)


def test_subtitle_prefers_state_route_to_county_alias():
    rows=section_metadata('p','s',[(0,100)],[(0,100,'08059')],COUNTIES,'Golden Gate Canyon Road','CR 70;CO 46')
    assert rows[0]['subtitle']=='CO-46 · Jefferson Co., CO'


def test_section_surface_uses_clipped_source_ways_and_preserves_zero_connector():
    import json
    import numpy as np
    from shapely.geometry import LineString
    from shapely.ops import transform
    from pipeline.build_sections import clipped_attributes,MERCATOR
    from core.turn_score import metric_points
    from core.surface import classify_path
    coords=np.array([[-105.,39.],[-104.9,39.],[-104.8,39.]])
    metric=metric_points(coords)
    distances=np.concatenate(([0.],np.cumsum(np.linalg.norm(np.diff(metric,axis=0),axis=1))))
    length=transform(MERCATOR,LineString(coords)).length/2
    ways=[{'way_id':1,'length_m':length,'tags':{'highway':'tertiary','surface':'asphalt'}},
          {'way_id':2,'length_m':0.,'tags':{'highway':'tertiary'}},
          {'way_id':3,'length_m':length,'tags':{'highway':'tertiary','surface':'gravel'}}]
    row={'path_id':'p','highway':'tertiary','properties':json.dumps({'way_attributes':ways})}
    _,left=clipped_attributes(row,coords,distances,0,distances[1])
    _,right=clipped_attributes(row,coords,distances,distances[1],distances[-1])
    assert classify_path(left)['surface_class']=='paved'
    assert classify_path(right)['surface_class']=='unpaved'
    assert {w['way_id'] for w in left+right}=={1,2,3}
    assert sum(w['length_m'] for w in left+right)==pytest.approx(distances[-1])


def test_county_overlay_preserves_traversal_on_a_retraced_path():
    import numpy as np
    from shapely.geometry import box
    from shapely.strtree import STRtree
    from pipeline.section_geography import Counties
    from core.turn_score import metric_points
    counties=Counties.__new__(Counties)
    counties.geometries=[box(-1,-1,0,1),box(0,-1,1,1)]
    counties.ids=['08059','08013']
    counties.tree=STRtree(counties.geometries)
    coords=np.array([[-.1,0.],[.1,0.],[-.1,0.]])
    intervals=counties.intervals(coords,metric_points(coords))
    assert [r[2] for r in intervals]==['08059','08013','08059']
    assert sum(b-a for a,b,_ in intervals)==pytest.approx(4*11119.50802335329)


def test_poly_hole_and_named_coverage(tmp_path):
    from pipeline.section_geography import coverage_from_poly
    from shapely.geometry import shape,Point
    source=tmp_path/'fixture.poly'
    source.write_text('none\n1\n0 0\n4 0\n4 4\n0 4\n0 0\nEND\n!1\n1 1\n2 1\n2 2\n1 2\n1 1\nEND\nEND\n')
    feature=coverage_from_poly(source,tmp_path/'coverage.geojson')
    assert feature['properties']['name']=='fixture'
    polygon=shape(feature['geometry'])
    assert polygon.covers(Point(3,3)) and not polygon.covers(Point(1.5,1.5))
