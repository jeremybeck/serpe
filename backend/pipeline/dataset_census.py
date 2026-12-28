"""Write-time serving census. API requests never build or repair this table."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

from sqlalchemy import text

TABLES = ('roads', 'road_details', 'road_search', 'road_segments', 'coverage_areas')


def prepare(conn):
    tables = [table for table in TABLES if conn.execute(
        text('select to_regclass(:table)'), {'table':table}).scalar_one()]
    # Keep lock order roads -> dependent tables -> census for every writer.
    conn.execute(text('lock table '+','.join(tables)+' in share row exclusive mode'))
    conn.execute(text('''create table if not exists road_dataset_census (
      singleton boolean primary key default true check(singleton),
      valid boolean not null default false,
      payload jsonb,
      observed_at timestamptz)'''))
    conn.execute(text('insert into road_dataset_census(singleton) values(true) on conflict do nothing'))
    conn.execute(text('''create or replace function invalidate_road_dataset_census()
      returns trigger language plpgsql as $$ begin
        update road_dataset_census set valid=false where singleton and valid;
        return null;
      end $$'''))
    for table in tables:
        kind = conn.execute(text('select relkind from pg_class where oid=to_regclass(:table)'), {'table':table}).scalar_one()
        if kind == 'v':
            continue  # A compatibility view is invalidated by its base roads table.
        conn.execute(text(f'''create or replace trigger invalidate_dataset_census
          after insert or update or delete or truncate on {table}
          for each statement execute function invalidate_road_dataset_census()'''))


def refresh(conn):
    """Called by the operator/loader, in the same transaction as publication.

    Lock writers before counting so a concurrent legacy write cannot leave a
    valid but stale census. Ordinary reads continue; external writes subsequently
    invalidate it in their own transaction. No trigger scans serving rows.
    """
    tables = [table for table in TABLES if conn.execute(
        text('select to_regclass(:table)'), {'table':table}).scalar_one()]
    conn.execute(text('lock table '+','.join(tables)+' in share mode'))
    # A2: rebuild the narrow serving table from exactly the rows being published.
    from pipeline import browse_serving
    browse_rows = browse_serving.rebuild(conn)
    row = conn.execute(text('''select count(*) as road_count,
      count(*) filter(where pipeline_run_id is null) as untracked_roads,
      coalesce(array_remove(array_agg(distinct pipeline_run_id::text),null),'{}'::text[]) as runs,
      coalesce(array_remove(array_agg(distinct region),null),'{}'::text[]) as regions from roads''')).one()
    counts = {table:conn.execute(text(f'select count(*) from {table}')).scalar_one()
              for table in tables if table != 'roads'}
    counts['roads'] = row.road_count
    coverage_runs = conn.execute(text('''select coalesce(array_remove(
      array_agg(distinct pipeline_run_id::text),null),'{}'::text[]) from coverage_areas''')).scalar_one() if 'coverage_areas' in tables else []
    payload = {'road_count':row.road_count,
      'pipeline_run_id':row.runs[0] if len(row.runs)==1 and not row.untracked_roads else None,
      'mixed_runs':len(row.runs)>1 or bool(row.runs and row.untracked_roads),
      'untracked_roads':row.untracked_roads,'regions':row.regions,
      'row_counts':counts,'coverage_run_ids':coverage_runs,'observed_at':time.time()}
    if browse_rows is not None:
        payload['browse_serving'] = {'rows':browse_rows,'version':browse_serving.version(conn)}
    conn.execute(text('''update road_dataset_census set payload=cast(:payload as jsonb),
      valid=true,observed_at=clock_timestamp() where singleton'''), {'payload':json.dumps(payload)})
    return payload


def main():
    parser = argparse.ArgumentParser(description='Offline create/refresh of the serving census; takes writer locks, never runs in the API.')
    parser.add_argument('--database-url',default=os.environ.get('DATABASE_URL'))
    args = parser.parse_args()
    if not args.database_url:parser.error('Set DATABASE_URL privately or pass --database-url')
    for key in list(os.environ):
        if key.startswith('PG'):del os.environ[key]
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from pipeline.load_roads_to_postgis import make_engine
    from pipeline import browse_serving
    engine = make_engine(args.database_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("set local lock_timeout='30s'"))
            prepare(conn)
            payload = refresh(conn)
        browse_serving.vacuum(engine)
        print(json.dumps(payload,indent=2))
    finally:engine.dispose()


if __name__ == '__main__':main()
