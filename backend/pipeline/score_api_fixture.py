#!/usr/bin/env python3
"""Write synthetic transport fixtures for the local P2 compatibility proof.

Scores are deliberately assigned to disagree with the legacy ordering. These
rows test transport/filtering, not geometry calibration. No database access.
"""
import argparse
import json
from pathlib import Path
import sys

import geopandas as gpd
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import score_config as cfg


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    cases = [('Legacy sharp', .08, 700., 3, 70.),
             ('Best two-mile road', .001, 1500., 5, 100.),
             ('Straight relaxed', 0., 0., 1, 0.)]
    for i, (name, legacy, peak, step, percentile) in enumerate(cases):
        lon = -105.27-i*.01
        geometry = LineString([(lon, 39.72), (lon+.01, 39.73)])
        rows.append(dict(path_id=f'p2-api-proof:{i}', road_name=name,
                         highway='tertiary', length_m=10000., length_mi=6.21,
                         avg_speed_kph=60., fd_overall=1.01, fd_peak=1.01,
                         curvature_avg=legacy/2, curvature_peak=legacy,
                         score=1.01, geometry=geometry))
    frame = gpd.GeoDataFrame(rows, crs='EPSG:4326')
    frame.to_parquet(args.output_dir/'api-unscored.parquet', index=False)
    for row, (_, _, peak, step, percentile) in zip(rows, cases):
        row.update(peak_density=peak, overall_density=peak/2,
                   score_0_100=percentile, best_stretch_start_m=0.,
                   best_stretch_end_m=2*cfg.METRES_PER_MILE,
                   complexity=1.1, scored_length_m=10000.,
                   curvy_length_m=5000. if peak else 0., label_step=step,
                   hairpin_count=999, hairpin_window_count=999,
                   display_runs=json.dumps([[0, 10000, step]]))
        row['heatmap_segments'] = json.dumps([{
            'start_m': 0, 'end_m': 10000, 'bucket': step,
            'coordinates': [[lat, lon] for lon, lat in row['geometry'].coords],
            'color': cfg.BUCKET_COLORS[step-1], 'curvature_score': (step-1)/4}])
    gpd.GeoDataFrame(rows, crs='EPSG:4326').to_parquet(args.output_dir/'api-scored.parquet', index=False)
    print(f'Wrote three scored/unscored transport rows to {args.output_dir}')


if __name__ == '__main__':
    main()
