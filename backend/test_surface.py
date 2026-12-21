import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from core import surface


def way(length=100, **tags):
    return {'way_id': 1, 'length_m': length, 'tags': tags}


@pytest.mark.parametrize('value', sorted(surface.PAVED_SURFACES) + ['concrete:plates', 'concrete:lanes'])
def test_explicit_paved(value):
    result = surface.classify_way({'surface': value, 'tracktype': 'grade5', 'smoothness': 'bad'})
    assert result.surface == 'paved' and not result.assumed


@pytest.mark.parametrize('value', ['unpaved', 'gravel', 'fine_gravel', 'compacted', 'dirt', 'earth',
                                 'ground', 'mud', 'sand', 'grass', 'rock', 'pebblestone', 'unrecognized'])
def test_explicit_dirt_wins(value):
    assert surface.classify_way({'surface': value, 'highway': 'primary', 'lit': 'yes'}, rule5=True).surface == 'unpaved'


@pytest.mark.parametrize('tracktype', ['grade2', 'grade3', 'grade4', 'grade5'])
def test_tracktype_dirt(tracktype):
    assert surface.classify_way({'tracktype': tracktype, 'highway': 'primary'}).surface == 'unpaved'


@pytest.mark.parametrize('smoothness', sorted(surface.ROUGH_SMOOTHNESS))
def test_roughness_wins_prior(smoothness):
    assert surface.classify_way({'smoothness': smoothness, 'highway': 'primary'}).surface == 'unpaved'


def test_grade1_and_tertiary_prior_amendments():
    assert not surface.TERTIARY_PRIOR_PAVED
    for highway in ('unclassified', 'tertiary'):
        assert surface.classify_way({'highway': highway, 'tracktype': 'grade1'}).surface == 'unknown'
        assert surface.classify_way({'highway': highway}).surface == 'unknown'
    for highway in ('primary', 'secondary'):
        result = surface.classify_way({'highway': highway})
        assert result.surface == 'paved' and result.assumed
    assert surface.classify_way({'highway': 'tertiary'}, tertiary_prior=True).surface == 'paved'


def test_optional_corroboration_and_units():
    for highway in ('tertiary', 'unclassified'):
        for tags in ({'lit': 'yes'}, {'smoothness': 'good'}, {'smoothness': 'excellent'}):
            assert surface.classify_way({'highway': highway, **tags}, rule5=True).assumed
        for tags in ({'lanes': '2'}, {'maxspeed': '35 mph'}, {'maxspeed': '60'}):
            raw = {'highway': highway, **tags}
            assert surface.classify_way(raw, rule5=True, lanes_speed=True).surface == 'paved'
            assert surface.classify_way(raw, rule5=True, lanes_speed=False).surface == 'unknown'
        for tags in ({'lanes': '1'}, {'maxspeed': '35'}, {'maxspeed': 'signals'}):
            assert surface.classify_way({'highway': highway, **tags}, rule5=True, lanes_speed=True).surface == 'unknown'


@pytest.mark.parametrize('highway', ['motorway', 'trunk', 'primary', 'secondary',
                                      'motorway_link', 'trunk_link', 'primary_link', 'secondary_link'])
def test_major_road_prior_and_explicit_dirt_precedence(highway):
    result = surface.classify_way({'highway': highway})
    assert result.surface == 'paved' and result.assumed and result.reason == 'class_prior'
    for tags in ({'surface': 'gravel'}, {'tracktype': 'grade2'}, {'smoothness': 'bad'}):
        assert surface.classify_way({'highway': highway, **tags}).surface == 'unpaved'


def test_residential_without_surface_remains_unknown():
    assert surface.classify_way({'highway': 'residential'}).surface == 'unknown'


def test_by_class_hidden_report_keeps_residential_separate():
    from pipeline.eval_surface import length_report, markdown_report
    report = length_report([{'ways': [way(highway=h)]}
                            for h in ('motorway', 'residential', 'tertiary')], {})
    classes = report['by_highway_class']
    assert classes['motorway']['hidden_m'] == 0
    assert classes['residential']['hidden_share'] == 1
    assert classes['tertiary']['hidden_share'] == 1
    assert report['residential_hidden_projected_km'] == .1
    assert '| residential |' in markdown_report({'lengths': report})


def test_length_shares_and_strict_boundaries():
    path = [way(91, surface='asphalt'), way(9, surface='gravel')]
    result = surface.classify_path(path)
    assert result['surface_class'] == 'mostly_paved' and surface.paved_only(result)
    assert result['paved_share'] == .91 and result['unpaved_share'] == .09
    assert not surface.paved_only(surface.classify_path([way(90, surface='paved'), way(10, surface='gravel')]))
    assert not surface.paved_only(surface.classify_path([way(80, surface='paved'), way(20, highway='unclassified')]))
    assert surface.classify_path([way(surface='gravel')])['surface_class'] == 'unpaved'
    assert surface.classify_path([way()])['surface_class'] == 'unknown'
    assert surface.classify_path([])['unknown_share'] == 1


def test_inheritance_threshold_and_assumption():
    yes = surface.classify_path([way(80, surface='asphalt'), way(20, surface='gravel'), way(50)], inheritance=True)
    assert yes['surface_assumed'] and yes['paved_share'] == 130 / 150
    no = surface.classify_path([way(79, surface='asphalt'), way(21, surface='gravel'), way(50)], inheritance=True)
    assert no['unknown_share'] == 50 / 150 and not no['surface_assumed']
    assert surface.classify_path([way()], inheritance=True)['surface_class'] == 'unknown'


def test_zero_length_way_does_not_change_shares_or_assumed():
    result = surface.classify_path([way(surface='asphalt'), way(0, highway='primary')])
    assert result['surface_class'] == 'paved' and not result['surface_assumed']


def test_builder_surface_fields_and_lit_provenance():
    from pipeline import build_precomputed_roads as builder
    from shapely.geometry import LineString
    segment = {'way_id': 1, 'highway': 'unclassified', 'tags': {'highway': 'unclassified', 'lit': 'yes'},
               'geom': LineString([(0, 0), (100, 0)])}
    attrs = builder.path_attributes([(segment, 100)])
    assert attrs['surface_class'] == 'unknown'  # optional upgrade defaults reflect the eval gate
    assert json.loads(attrs['properties'])['way_attributes'][0]['tags']['lit'] == 'yes'


def test_leave_one_way_out_preserves_neighbours_and_masks_all_own_parts():
    from pipeline.eval_surface import addition_eval
    target = way(50, highway='unclassified', surface='gravel')
    neighbour = dict(way(400, highway='tertiary', surface='asphalt'), way_id=2)
    report = addition_eval([{'ways': [target, neighbour]}], 'inheritance')
    assert report['metrics']['combined']['upgraded_length_m'] == 50
    assert report['metrics']['combined']['dirt_leakage'] == 1
    assert not report['passes']
    same_way_parts = [way(50, highway='tertiary', surface='asphalt'),
                      way(50, highway='tertiary', surface='asphalt')]
    report = addition_eval([{'ways': same_way_parts}], 'inheritance')
    assert report['metrics']['combined'].get('upgraded_length_m', 0) == 0


def test_leave_one_out_rule5_gate_uses_only_addition_upgrades():
    from pipeline.eval_surface import addition_eval
    roads = [{'ways': [way(90, highway='tertiary', surface='gravel', lanes='2'),
                        dict(way(10, highway='unclassified', surface='asphalt', lanes='2'), way_id=2)]}]
    result = addition_eval(roads, 'rule5', lanes_speed=True)
    assert result['metrics']['combined']['dirt_leakage'] == .9
    assert result['metrics']['tertiary']['dirt_leakage'] == 1
    assert result['metrics']['unclassified']['dirt_leakage'] == 0


def test_named_colorado_fixture():
    from pipeline.eval_surface import named_check
    fixture = json.loads((Path(__file__).parent / 'fixtures/surface_colorado.json').read_text())
    assert len(fixture['rollins_excluded_track_ways']) == 15
    assert all(w['highway'] == 'track' for w in fixture['rollins_excluded_track_ways'])
    assert named_check(fixture['rows'])['passed']


def test_named_rollins_tracks_cannot_enter_builder(tmp_path):
    import sqlite3
    from pipeline import build_precomputed_roads as builder
    fixture = json.loads((Path(__file__).parent / 'fixtures/surface_colorado.json').read_text())
    features = [{'type': 'Feature', 'id': f'w{w["way_id"]}',
                 'properties': {**w, 'name': 'Rollins Pass Road', '@way_nodes': [1, 2]},
                 'geometry': {'type': 'LineString', 'coordinates': [[-105, 39], [-105.1, 39.1]]}}
                for w in fixture['rollins_excluded_track_ways']]
    source = tmp_path / 'rollins.geojsonseq'
    source.write_text('\n'.join(json.dumps(f) for f in features))
    with sqlite3.connect(':memory:') as conn:
        builder.setup_staging(conn)
        _, kept = builder.stage_geojsonseq(source, conn, set(builder.DEFAULT_HIGHWAYS) | {'track'}, 0)
    assert kept == 0


def test_loader_recomputes_surface_from_provenance():
    import pandas as pd
    from shapely.geometry import LineString
    from pipeline.load_roads_to_postgis import road_params
    row = pd.Series({'path_id': 'surface-fixture', 'road_name': 'Test',
                     'geometry': LineString([(-105, 39), (-105.1, 39.1)]),
                     'properties': json.dumps({'way_attributes': [way(90, surface='asphalt'),
                                                                  way(10, surface='gravel')]})})
    result = road_params(row, '00000000-0000-0000-0000-000000000001', 'CO', .0001)
    assert result['surface_class'] == 'mixed'
    assert result['paved_share'] == .9 and result['unpaved_share'] == .1
    assert not result['surface_assumed']
