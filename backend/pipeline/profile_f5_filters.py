#!/usr/bin/env python3
"""F5: latency of every UI-reachable filter state on the capped full-US practice DB.

In-process (repository.browse / search_roads), as A2 QA measured. For each
filter state (one chip moved from the defaults, plus the heaviest
combinations) it runs N random 390x844 phone viewports over the lower 48
at each zoom, and records p95/max. Also the More sheet's live count
(count_only) and route/name search. Reads only; never writes.

Usage: profile_f5_filters.py --database serpe_p4b_us_<n> --output out.json [--viewports 10]
"""
import argparse
import json
import math
import os
from pathlib import Path
import random
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
STATE = 'trunk,primary,secondary'          # More sheet: "State highways"
COUNTY = 'tertiary,unclassified'           # More sheet: "County roads"
NO_URBAN = 'motorway,trunk,primary,secondary,tertiary,unclassified'  # "Hide urban roads" (D10: residential)
ORIGIN = 'origin'                          # placeholder: replaced by the viewport centre (drive time from me)
STATES = {
    # Every state the F5 app can reach: one chip moved from the defaults, then the heaviest combinations.
    'defaults': {},
    'length_2': {'min_len_mi': '2'}, 'length_10': {'min_len_mi': '10'}, 'length_20': {'min_len_mi': '20'},
    'twist_any': {'min_step': '1'}, 'twist_3': {'min_step': '3'}, 'twist_5': {'min_step': '5'},
    'any_surface': {'paved_only': '0'}, 'lanes_2plus': {'lanes_2plus': '1'},
    'type_state': {'road_type': STATE}, 'type_county': {'road_type': COUNTY}, 'hide_urban': {'road_type': NO_URBAN},
    'drive_30': {'max_away_min': '30', ORIGIN: '1'}, 'drive_60': {'max_away_min': '60', ORIGIN: '1'}, 'drive_120': {'max_away_min': '120', ORIGIN: '1'},
    'loosest': {'min_len_mi': '2', 'min_step': '1', 'paved_only': '0'},
    'loosest_county': {'min_len_mi': '2', 'min_step': '1', 'paved_only': '0', 'road_type': COUNTY},
    'loosest_hide_urban': {'min_len_mi': '2', 'min_step': '1', 'paved_only': '0', 'road_type': NO_URBAN},
    'short_lanes_state': {'min_len_mi': '2', 'lanes_2plus': '1', 'road_type': STATE},
    'strictest': {'min_len_mi': '20', 'min_step': '5', 'lanes_2plus': '1', 'road_type': STATE},
    'loosest_drive_120': {'min_len_mi': '2', 'min_step': '1', 'paved_only': '0', 'max_away_min': '120', ORIGIN: '1'},
    # API-only (no UI control reaches them): kept to show why the Length chip stops at 2 mi.
    'api_only_length_any': {'min_len_mi': '0'},
    'api_only_loosest_length_any': {'min_len_mi': '0', 'min_step': '1', 'paved_only': '0'},
}
COUNT_STATES = ['defaults', 'length_2', 'twist_any', 'type_county', 'hide_urban', 'lanes_2plus', 'loosest', 'loosest_county', 'drive_60', 'api_only_loosest_length_any']
SEARCHES = ['CO-72', 'CO 72', 'US 550', 'US-34', 'I-70', 'Main Street', 'Route 66', 'Lookout Mountain', 'Trail Ridge Road', 'Peak to Peak',
            # no-match / fuzzy fallback (v1 polish, orch ruling on QA N1)
            'WA-20', 'Lokout Moutain Road', 'Main Stret', 'zzzq road']


def viewport(lon, lat, z):
    dlon = 390 / 256 / 2 ** z * 360
    y = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)); dy = 844 / 256 / 2 ** z * 2 * math.pi
    s = math.degrees(2 * math.atan(math.exp(y - dy / 2)) - math.pi / 2); n = math.degrees(2 * math.atan(math.exp(y + dy / 2)) - math.pi / 2)
    return f'{max(-180, lon - dlon / 2):.5f},{max(-85, s):.5f},{min(180, lon + dlon / 2):.5f},{min(85, n):.5f}'


def p95(values):
    values = sorted(values); return values[math.ceil(.95 * len(values)) - 1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--viewports', type=int, default=10)
    parser.add_argument('--states', help='comma-separated subset')
    args = parser.parse_args()
    if not re.fullmatch(r'serpe_p4b_us_[0-9]+', args.database): parser.error('Expected own full-US practice database')
    for key in list(os.environ):
        if key.startswith('PG'): del os.environ[key]
    os.environ.update(DATABASE_URL=f'postgresql://serpe:serpe_dev_password@127.0.0.1:55484/{args.database}',
                      SERPE_DATA_SOURCE='postgis', SERPE_ENABLE_PARQUET_FALLBACK='false')
    sys.path.insert(0, str(ROOT / 'backend'))
    from werkzeug.datastructures import MultiDict
    from api.browse import parse_filters
    from core import browse_repository as repo
    states = {k: v for k, v in STATES.items() if not args.states or k in args.states.split(',')}
    rng = random.Random(23)
    result = {'database': args.database, 'viewports_per_cell': args.viewports, 'browse': {}, 'count_only': {}, 'search': {}}

    def run(extra, lon, lat, z, count_only=False):
        params = {k: v for k, v in extra.items() if k != ORIGIN}
        if ORIGIN in extra: params['origin'] = f'{lon:.5f},{lat:.5f}'
        if count_only: params['count_only'] = '1'
        f = parse_filters(MultiDict({'bbox': viewport(lon, lat, z), 'zoom': str(z), **params}))
        start = time.perf_counter(); out = repo.browse(f)
        return (time.perf_counter() - start) * 1000, out['count']

    for z in (4, 5, 6, 7, 8, 10, 12):
        centres = [(rng.uniform(-123, -70), rng.uniform(26, 48)) for _ in range(args.viewports)]
        for name, extra in states.items():
            samples = [run(extra, lon, lat, z) for lon, lat in centres]
            times = [t for t, _ in samples]
            result['browse'][f'z{z}:{name}'] = {'p95_ms': round(p95(times)), 'max_ms': round(max(times)), 'median_ms': round(sorted(times)[len(times) // 2])}
            print('browse', z, name, result['browse'][f'z{z}:{name}'], flush=True)
            if name in COUNT_STATES:
                times = [run(extra, lon, lat, z, True)[0] for lon, lat in centres]
                result['count_only'][f'z{z}:{name}'] = {'p95_ms': round(p95(times)), 'max_ms': round(max(times))}
                print('count', z, name, result['count_only'][f'z{z}:{name}'], flush=True)
    for q in SEARCHES:
        times, top = [], None
        for i in range(4):
            start = time.perf_counter(); roads, _ = repo.search_roads(q); times.append((time.perf_counter() - start) * 1000)
            top = [(r['title'], (r['sections'][0].get('ref') if r.get('sections') else None)) for r in roads[:3]]
        result['search'][q] = {'max_ms': round(max(times)), 'warm_ms': round(min(times)), 'top3': top}
        print('search', q, result['search'][q], flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=1))


if __name__ == '__main__':
    main()
