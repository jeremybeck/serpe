#!/usr/bin/env python3
"""Read-only database/schema/coverage/size inventory; never prints a URL."""
import argparse
import json
import os
from pathlib import Path
import sys
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.load_roads_to_postgis import make_engine
from core.score_config import SCORE_COLUMNS
from core.section_config import SECTION_FIELDS

IDENTITY=('stretch_id','path_index','path_count','ref','highway_dominant','way_ids','lanes_min','lanes_max','maxspeed_mph')
SURFACE=('surface_class','paved_share','unpaved_share','unknown_share','surface_assumed')


def inventory(engine):
    with engine.connect() as conn:
        conn.execute(text('set transaction read only'))
        version=conn.execute(text('show server_version')).scalar_one()
        extensions=dict(conn.execute(text('select extname,extversion from pg_extension')).all())
        columns=set(conn.execute(text("select table_name,column_name from information_schema.columns where table_schema='public'")).all())
        tables={table for table,_ in columns}
        indexes={row[0] for row in conn.execute(text("select indexname from pg_indexes where schemaname='public'"))}
        lean='road_storage_version' in tables and conn.execute(text('select exists(select 1 from road_storage_version where version=10)')).scalar_one()
        capabilities={
          '001':all(name in extensions for name in ('postgis','pgcrypto')),
          '002':all(name in tables for name in ('pipeline_runs','roads','road_details','road_segments')),
          '003':all(name in indexes for name in ('roads_geom_gix','roads_bbox_gix')) and (lean or 'roads_simplified_geom_gix' in indexes),
          '004':'road_search' in tables,
          '005':all((table,key) in columns for table in ('roads','road_search') for key in IDENTITY),
          '006':all((table,key) in columns for table in ('roads','road_search') for key in SURFACE),
          '007':all((table,key) in columns for table in ('roads','road_search') for key in SCORE_COLUMNS),
          '008':'coverage_areas' in tables and all((table,key) in columns for table in ('roads','road_search') for key in SECTION_FIELDS),
          '009':'pg_trgm' in extensions and all(name in indexes for name in ('road_search_name_trgm_idx','road_search_ref_trgm_idx','road_search_compact_ref_trgm_idx')),
          '010':bool(lean),
        }
        counts={table:conn.execute(text(f'select count(*) from {table}')).scalar_one()
                for table in ('roads','road_details','road_search','road_segments','coverage_areas') if table in tables}
        runs=[{'pipeline_run_id':str(row[0]) if row[0] else None,'roads':row[1]}
              for row in conn.execute(text('select pipeline_run_id,count(*) from roads group by pipeline_run_id order by pipeline_run_id'))] if 'roads' in tables else []
        sizes={row[0]:row[1] for row in conn.execute(text("select relname,pg_total_relation_size(relid) from pg_stat_user_tables where schemaname='public'"))}
        census = {'available':'road_dataset_census' in tables,'valid':False,'payload':None}
        if census['available']:
            row=conn.execute(text('select valid,payload from road_dataset_census where singleton')).one_or_none()
            if row is not None:census.update(valid=row.valid,payload=row.payload)
        def extent(table):
            return list(conn.execute(text(f'select ST_XMin(ST_Extent(geom)),ST_YMin(ST_Extent(geom)),ST_XMax(ST_Extent(geom)),ST_YMax(ST_Extent(geom)) from {table}')).one()) if table in tables else None
        return {'database':conn.execute(text('select current_database()')).scalar_one(),'server_version':version,
          'schema_capabilities':capabilities,'migration_history':'Inferred from objects; this repository has no applied-migration ledger.',
          'ready_for_006':all(capabilities[k] for k in ('001','002','003','004','005')),
          'ready_for_replace':all(capabilities[k] for k in ('001','002','003','004','005','006','007','008')),
          'extensions':extensions,'row_counts':counts,'active_runs':runs,'relation_bytes':sizes,'dataset_census':census,
          'database_bytes':conn.execute(text('select pg_database_size(current_database())')).scalar_one(),
          'road_extent':extent('roads'),'coverage_extent':extent('coverage_areas'),
          'settings':{key:conn.execute(text(f'show {key}')).scalar_one() for key in ('shared_buffers','work_mem','maintenance_work_mem','max_connections')}}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database-url',default=os.environ.get('DATABASE_URL'))
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if not args.database_url:parser.error('Set DATABASE_URL privately or pass --database-url')
    for key in list(os.environ):
        if key.startswith('PG'):del os.environ[key]
    engine=make_engine(args.database_url)
    try:report=inventory(engine)
    finally:engine.dispose()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    return 0 if report['ready_for_006'] else 1


if __name__=='__main__':raise SystemExit(main())
