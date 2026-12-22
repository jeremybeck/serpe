"""Owner-selected strict scope, applied to scored paths before section linking."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

RULE = {'name': 'strict', 'non_residential': 'all',
        'residential_min_score_0_100': 50, 'residential_min_length_mi': .5,
        'length_basis': 'physical scored_length_m / 1609.344; length_mi only for older rows without scored_length_m',
        'applied_before': 'county sections and prev/next links'}


def keep(row):
    if row['highway'] != 'residential':
        return True
    score = row['score_0_100']
    # P1 length_mi is Web Mercator; P2 scored_length_m and P3 lengths are physical.
    physical=row.get('scored_length_m')
    length=(physical/1609.344 if physical is not None else None) if 'scored_length_m' in row else row['length_mi']
    return (score is not None and length is not None and math.isfinite(score)
            and math.isfinite(length) and score >= 50 and length >= .5)


def scope(input_path, output_path):
    output_path = Path(output_path)
    if output_path.exists():
        raise ValueError('Refusing to overwrite scoped artifact')
    source = pq.ParquetFile(input_path)
    counts = defaultdict(lambda: {'kept': 0, 'dropped': 0})
    output_path.parent.mkdir(parents=True, exist_ok=True)
    partial = output_path.with_suffix('.partial.parquet')
    with pq.ParquetWriter(partial, source.schema_arrow) as writer:
        for batch in source.iter_batches(batch_size=1000):
            selected = []
            for row in batch.to_pylist():
                accepted = keep(row)
                counts[row['highway'] or 'unknown']['kept' if accepted else 'dropped'] += 1
                if accepted:
                    selected.append(row)
            writer.write_table(pa.Table.from_pylist(selected, schema=source.schema_arrow))
    manifest = {'scope_rule': RULE, 'counts_by_highway': dict(sorted(counts.items())),
                'input_paths': source.metadata.num_rows,
                'kept_paths': sum(c['kept'] for c in counts.values()),
                'dropped_paths': sum(c['dropped'] for c in counts.values())}
    if not manifest['kept_paths']:
        raise ValueError('Strict scope retained no roads')
    partial.rename(output_path)
    output_path.with_suffix('.scope.json').write_text(json.dumps(manifest, indent=2)+'\n')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(scope(args.input, args.output), indent=2))
