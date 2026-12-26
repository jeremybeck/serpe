#!/usr/bin/env python3
"""Read-only API proof against the implementer's isolated local P2 fixtures.

The two fixture databases must be prepared on localhost:55473. No arbitrary URL,
connection options or inherited libpq target overrides are accepted here.
"""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--populated', action='store_true', help='Expect populated P2 columns in the modern fixture.')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    for key in list(os.environ):
        if key.startswith('PG'):
            del os.environ[key]
    os.environ['SERPE_DATA_SOURCE'] = 'postgis'
    os.environ['SERPE_ENABLE_PARQUET_FALLBACK'] = 'false'
    os.environ['MPLCONFIGDIR'] = str(Path(__file__).resolve().parents[1]/'data/p2/mplconfig')
    os.environ['DATABASE_URL'] = 'postgresql://serpe:serpe_dev_password@127.0.0.1:55473/serpe_p2_legacy'
    from core import geocoding_service, road_repository, score_config
    from api.main import app
    assert not score_config.SHOW_HAIRPINS
    geocoding_service._cache_put(geocoding_service.normalize_place('Golden, CO, USA'),
                                (-105.6, 39.55, -105.05, 40.18))
    report = {}
    client = app.test_client()
    for database in ('serpe_p2_legacy', 'serpe_p2_scored'):
        os.environ['DATABASE_URL'] = f'postgresql://serpe:serpe_dev_password@127.0.0.1:55473/{database}'
        road_repository.reset_engine_cache()
        assert client.get('/api/status').status_code == 200
        assert client.post('/api/load-roads', json={'place': 'Golden, CO, USA'}).status_code == 200
        names = client.get('/api/road-names')
        # This legacy endpoint requires an OSMnx graph, including on main.
        # PostGIS load only sets bounds; retain its existing 400 response.
        assert names.status_code == 400, names.get_json()
        common = {'bbox': [-105.6, 39.55, -105.05, 40.18], 'min_len': 0, 'min_speed': 0, 'max_roads': 10}
        discovered = client.post('/api/discover-roads', json=common)
        assert discovered.status_code == 200, discovered.get_json()
        roads = discovered.get_json()['roads']
        populated = database == 'serpe_p2_scored' and args.populated
        expected = ['Best two-mile road', 'Legacy sharp'] if populated else ['Legacy sharp']
        assert [r['road_name'] for r in roads] == expected, roads
        any_step = client.post('/api/discover-roads', json={**common, 'min_step': 1})
        assert any_step.status_code == 200
        any_names = [r['road_name'] for r in any_step.get_json()['roads']]
        assert any_names == (expected+['Straight relaxed'] if populated else expected), any_names
        details = client.post('/api/road-details', json={'road_id': roads[0]['id']})
        assert details.status_code == 200, details.get_json()
        body = details.get_json()
        assert body['heatmap'] and {'geometry', 'metrics', 'road_name'} <= set(body)
        assert 'hairpin' not in json.dumps(roads)+' '+json.dumps(body)
        if populated:
            assert roads[0]['peak_density'] == 1500
            assert body['display_runs'] == [[0, 10000, 5]]
            assert body['heatmap'][0]['color'] == score_config.BUCKET_COLORS[4]
        else:
            assert 'peak_density' not in roads[0] and 'display_runs' not in body
            assert body['heatmap'][0]['color'] != score_config.BUCKET_COLORS[4]
        report[database] = {'populated': populated, 'order': expected, 'any_order': any_names,
                            'legacy_filter_when_unscored': not populated,
                            'heatmap': 'stored display runs' if populated else 'legacy on-demand',
                            'hairpins_hidden': True, 'endpoints': ['status', 'load-roads', 'road-names',
                                                                 'discover-roads', 'road-details'],
                            'road_names_legacy_status': names.status_code}
    args.output.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
