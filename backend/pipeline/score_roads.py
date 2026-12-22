#!/usr/bin/env python3
"""Enrich a P1/P1b Parquet with P2 scores, display geometry and dataset ranks."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.score_context import JunctionIndex, score_record, heatmap_segments
from core.score_config import FLOAT_COLUMNS as FLOAT_FIELDS, INT_COLUMNS as INT_FIELDS

JSON_FIELDS = ('display_runs', 'heatmap_segments', 'hairpin_events', 'excluded_hairpins')


def score_schema(original):
    for name in (*FLOAT_FIELDS, *INT_FIELDS, *JSON_FIELDS):
        if name in original.names:
            raise ValueError('Score an unscored identity/surface Parquet, not an existing P2 output')
    return pa.schema(
        list(original) + [pa.field(k, pa.float64()) for k in FLOAT_FIELDS]
        + [pa.field(k, pa.int32()) for k in INT_FIELDS]
        + [pa.field(k, pa.string()) for k in JSON_FIELDS], metadata=original.metadata)


def prepare_reference(conn, path, artifact=None):
    conn.execute('create table reference_scores (path_id text primary key,peak real,curvy real,percentile real)')
    from contextlib import nullcontext
    source=pq.ParquetFile(path);columns=['path_id','peak_density','curvy_length_m','score_0_100']
    schema=pa.schema([source.schema_arrow.field(name) for name in columns])
    with (pq.ParquetWriter(artifact,schema) if artifact else nullcontext()) as writer:
        for batch in source.iter_batches(batch_size=1000,columns=columns):
            rows=batch.to_pylist()
            conn.executemany('insert into reference_scores values (?,?,?,?)',
                [(r['path_id'],r['peak_density'],r['curvy_length_m'],r['score_0_100']) for r in rows])
            if writer:writer.write_table(pa.Table.from_pylist(rows,schema=schema))
    conn.execute('create index reference_rank_idx on reference_scores(peak,curvy)')
    conn.commit()


def reference_percentile(conn, row):
    # Unsplit paths retain their original display score exactly. New sections
    # use the original population's lower-bound rank, never a retained-set rank.
    original=conn.execute('select percentile from reference_scores where path_id=?',
                         (row.get('section_id') or row['path_id'],)).fetchone()
    if original is not None:return original[0]
    rank=conn.execute('select percentile from reference_scores where (peak,curvy)>=(?,?) order by peak,curvy limit 1',
                     (row['peak_density'],row['curvy_length_m'])).fetchone()
    return rank[0] if rank else 100.


def enrich(input_path, output_path, index_path, percentile_reference=None):
    if output_path.exists() or input_path.resolve() == output_path.resolve():
        raise ValueError('Refusing to overwrite input or an existing scored output')
    output_path.parent.mkdir(parents=True, exist_ok=True)
    staged = output_path.with_suffix('.unranked.parquet')
    ranks_path = output_path.with_suffix('.ranks.sqlite')
    if staged.exists() or ranks_path.exists():
        raise ValueError('Existing intermediate evidence: choose a fresh output path')
    source = pq.ParquetFile(input_path)
    schema = score_schema(source.schema_arrow)
    index = JunctionIndex(index_path)
    rows_written = 0
    try:
        with sqlite3.connect(ranks_path) as ranks, pq.ParquetWriter(staged, schema) as writer:
            if percentile_reference:
                prepare_reference(ranks,percentile_reference,output_path.with_suffix('.percentiles.parquet'))
            ranks.execute('create table scores (path_id text primary key, peak real, curvy real)')
            for batch in source.iter_batches(batch_size=1000):
                rows = batch.to_pylist()
                for row in rows:
                    result = score_record(row, index)
                    result['heatmap_segments'] = heatmap_segments(row, result)
                    for key in (*FLOAT_FIELDS, *INT_FIELDS):
                        row[key] = result.get(key)
                    for key in JSON_FIELDS:
                        row[key] = json.dumps(result[key], separators=(',', ':'))
                    ranks.execute('insert into scores values (?,?,?)',
                                   (row.get('section_id') or row['path_id'], result['peak_density'], result['curvy_length_m']))
                writer.write_table(pa.Table.from_pydict({key: [r.get(key) for r in rows] for key in schema.names}, schema=schema))
                ranks.commit()
                rows_written += len(rows)
                if rows_written % 10000 == 0:
                    print(f'Scored {rows_written} paths', flush=True)
            ranks.execute('create table percentiles as select path_id,100.0*percent_rank() over (order by peak,curvy) as percentile from scores')
            ranks.execute('create unique index percentile_path_idx on percentiles(path_id)')
            ranks.commit()
        with sqlite3.connect(ranks_path) as ranks, pq.ParquetWriter(output_path, schema) as writer:
            for batch in pq.ParquetFile(staged).iter_batches(batch_size=1000):
                rows = batch.to_pylist()
                for row in rows:
                    row['score_0_100'] = reference_percentile(ranks,row) if percentile_reference else ranks.execute(
                        'select percentile from percentiles where path_id=?',
                        (row.get('section_id') or row['path_id'],)).fetchone()[0]
                writer.write_table(pa.Table.from_pydict({key: [r.get(key) for r in rows] for key in schema.names}, schema=schema))
    finally:
        index.close()
    print(json.dumps({'rows': rows_written, 'output': str(output_path), 'topology': index.source}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--junction-index', type=Path, required=True)
    args = parser.parse_args()
    enrich(args.input, args.output, args.junction_index)


if __name__ == '__main__':
    main()
