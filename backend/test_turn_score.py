import json
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))
from core import score_config as cfg
from core import turn_score as score


def switchback():
    approach = np.column_stack((np.arange(-120, 1, 5), np.zeros(25)))
    angles = np.linspace(-np.pi/2, np.pi/2, 41)
    arc = np.column_stack((20*np.cos(angles), 20+20*np.sin(angles)))
    departure = np.column_stack((np.arange(-5, -125, -5), np.full(24, 40)))
    return np.concatenate((approach, arc[1:], departure))


def test_straight_and_25_m_arc():
    straight = score.score_metric([[0, 0], [1000, 0]], include_bins=True)
    assert set(straight['raw_bins']) == {1}
    assert straight['peak_density'] == 0
    angles = np.linspace(0, np.pi*1.5, 200)
    arc = score.score_metric(np.column_stack((25*np.cos(angles), 25*np.sin(angles))), include_bins=True)
    assert set(arc['raw_bins']) == {5}


def test_switchback_junction_and_divided_exclusion():
    road = switchback()
    raw = score.score_metric(road)
    assert raw['hairpin_count'] == 1
    point = raw['hairpin_events'][0]['point']
    junction = score.score_metric(road, junction_points=[point])
    assert junction['hairpin_count'] == 0
    assert junction['excluded_hairpins'][0]['excluded'] == 'junction'
    spans = [{'start_m': 0, 'end_m': 150, 'way_id': 1, 'oneway': 'yes'},
             {'start_m': 150, 'end_m': 400, 'way_id': 2, 'oneway': 'yes'}]
    assert score.score_metric(road, source_spans=spans)['hairpin_count'] == 0
    assert score.score_metric(road, source_spans=[{'start_m': 0, 'end_m': 400,
                           'way_id': 1, 'highway': 'primary_link'}])['hairpin_count'] == 0


def test_t_junction_turn_is_not_a_hairpin():
    assert score.score_metric([[0, 0], [100, 0], [100, 100]])['hairpin_count'] == 0


def test_exact_best_2_miles_on_a_20_mile_road():
    total = 20*cfg.METRES_PER_MILE
    distances = np.concatenate((np.arange(0, total, 10), [total]))
    weights = np.zeros(len(distances)-1)
    low, high = 5000, 5000+1.5*cfg.METRES_PER_MILE
    weights[(distances[:-1] >= low) & (distances[1:] <= high)] = 2
    best, density = score.best_window(distances, weights)
    assert best[1]-best[0] == pytest.approx(2*cfg.METRES_PER_MILE)
    assert best[0] <= low and best[1] >= high-10
    expected = np.sum(np.diff(distances)*weights)/(2*cfg.METRES_PER_MILE)*cfg.METRES_PER_MILE
    assert density == pytest.approx(expected)
    assert density > np.sum(np.diff(distances)*weights)/total*cfg.METRES_PER_MILE


def test_display_runs_and_raw_score_invariance():
    distances = np.arange(0, 1001, 10, dtype=float)
    bins = np.asarray([2]*40+[3]*2+[4]*58)
    runs = score.display_runs(distances, bins)
    assert all(end-start >= cfg.DISPLAY_RUN_MIN_M-1e-7 for start, end, _ in runs)
    assert not any(bucket == 3 for _, _, bucket in runs)
    assert bins[40] == 3
    a = score.score_metric(switchback(), smooth_display=True)
    b = score.score_metric(switchback(), smooth_display=False)
    assert a['peak_density'] == b['peak_density']
    assert a['best_stretch_start_m'] == b['best_stretch_start_m']
    assert score.display_runs(np.array([0., 50.]), np.array([5])) == [[0., 50., 5]]


def test_fixed_window_can_average_less_than_the_whole_road():
    # One curvy mile at each end of a three-mile road. Every two-mile window
    # contains only one curvy mile, while the whole road is two-thirds curvy.
    mile = cfg.METRES_PER_MILE
    distances = np.arange(4, dtype=float)*mile
    weights = np.array([2., 0., 2.])
    best, peak = score.best_window(distances, weights)
    overall = np.sum(np.diff(distances)*weights)/distances[-1]*mile
    assert best == pytest.approx([0., 2*mile])
    assert peak == pytest.approx(mile)
    assert peak < overall


def test_single_sharp_vertex_on_a_long_road_stays_relaxed():
    road = [[0., 0.], [10000., 0.], [10000., 10000.]]
    assert score.score_metric(road)['label_step'] == 1


def test_hairpin_floor_is_gated_off(monkeypatch):
    events = [{'distance_m': float(100+i*10), 'angle_degrees': 180,
               'start_m': 90., 'end_m': 200., 'point': [100., 0.]} for i in range(5)]
    monkeypatch.setattr(score, 'hairpin_candidates', lambda *args: events)
    assert not cfg.SHOW_HAIRPINS
    assert score.score_metric([[0, 0], [1000, 0]])['label_step'] == 1
    monkeypatch.setattr(cfg, 'SHOW_HAIRPINS', True)
    assert score.score_metric([[0, 0], [1000, 0]])['label_step'] == 4


def test_frozen_prototype_geometry_parity():
    fixture = json.loads((Path(__file__).parent/'fixtures/score_prototype.json').read_text())
    rows = []
    for road in fixture['roads']:
        result = score.score_path([[lon, lat] for lat, lon in road['points']])
        rows.append((road['id'], road['peakDensity'], result['peak_density']))
        if road['id'] in {'indiana', 'mccaslin', 'south-boulder'}:
            assert result['label_step'] == 1
    expected = sorted(rows, key=lambda r: r[1])
    actual = {r[0]: rank for rank, r in enumerate(sorted(rows, key=lambda r: r[2]))}
    n = len(rows)
    rho = 1-6*sum((rank-actual[r[0]])**2 for rank, r in enumerate(expected))/(n*(n*n-1))
    assert rho >= .9


def test_prototype_urban_false_positives_removed_by_real_source_context():
    fixture = json.loads((Path(__file__).parent/'fixtures/score_prototype.json').read_text())
    for road in fixture['roads']:
        if road['id'] not in {'mccaslin', 'south-boulder'}:
            continue
        xy = score.metric_points([[lon, lat] for lat, lon in road['points']])
        assert score.score_metric(xy)['hairpin_count'] >= 1
        corrected = score.score_metric(xy, junction_points=road['junctionPointsXY'],
                                        source_spans=road.get('sourceSpans', []))
        assert corrected['hairpin_count'] == 0
        assert corrected['excluded_hairpins']


def test_topology_degree_includes_unnamed_service_roads():
    import sqlite3
    from pipeline.build_junction_index import create_tables, add_way, finish_index
    conn = sqlite3.connect(':memory:')
    create_tables(conn)
    for way_id, highway, nodes, coords in [
        (1, 'tertiary', [1,2,3], [[-105,39],[-105.001,39],[-105.002,39]]),
        (2, 'service', [2,4], [[-105.001,39],[-105.001,39.001]]),
    ]:
        assert add_way(conn, {'id':f'w{way_id}', 'properties':{'highway':highway,'@way_nodes':nodes},
                              'geometry':{'coordinates':coords}})
    stats = finish_index(conn)
    assert stats['junctions'] == 1 and stats['service_ways'] == 1
    assert conn.execute('select id,degree from junctions').fetchall() == [(2,3)]
    conn.close()


def test_25_road_calibration_ranges_from_frozen_real_geometry():
    root = Path(__file__).parent/'fixtures'
    cases = json.loads((root/'score_calibration.json').read_text())['roads']
    prototype = {r['id']:r for r in json.loads((root/'score_prototype.json').read_text())['roads']}
    assert len(cases) == 25
    for case in cases:
        if 'prototype_id' in case:
            coords = [[lon,lat] for lat,lon in prototype[case['prototype_id']]['points']]
        else:
            coords = case['coordinates']
        result = score.score_path(coords)
        assert case['expected_min_step'] <= result['label_step'] <= case['expected_max_step'], (case['name'],result['peak_density'])
