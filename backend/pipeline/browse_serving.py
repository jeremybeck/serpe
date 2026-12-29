"""Write-time narrow browse/search serving table (migration 011).

rebuild() runs inside the publication transaction (dataset_census.refresh).
It fills a fresh table, bulk-builds the same indexes as the live one, then
swaps names, so a reload never maintains GIN/GiST indexes row by row and
readers keep the previous table until commit. Rows go in spatial order with
the twistiest rank precomputed (rank_pos). Call vacuum() after the commit.
"""
import re

from sqlalchemy import text

from core.browse_repository import READY

COLUMNS = ('road_id','section_id','parent_stretch_id','path_index','section_index','rank_pos',
           'box_w','box_s','box_e','box_n','center',
           'label_step','length_mi','surface_class','unpaved_share','unknown_share','lanes_min',
           'highway_dominant','peak_density','curvy_length_m','hairpin_count','road_name','ref','title','subtitle',
           'state_mask')
# Outward-rounded real box (a superset prefilter; see migration 011).
MARGIN = 1e-4
SOURCE = {'road_id':'s.road_id','center':'s.center',
          'rank_pos':'(row_number() over (order by s.peak_density desc,s.curvy_length_m desc,s.section_id))::integer',
          'box_w':f'(ST_XMin(s.bbox)-{MARGIN})::real','box_s':f'(ST_YMin(s.bbox)-{MARGIN})::real',
          'box_e':f'(ST_XMax(s.bbox)+{MARGIN})::real','box_n':f'(ST_YMax(s.bbox)+{MARGIN})::real',
          'state_mask':'serpe_state_mask(s.states)'}  # migration 013


def available(conn):
    return bool(conn.execute(text("select to_regclass('road_browse')")).scalar_one())


def version(conn):
    """The serving schema this database's road_browse has: 13 once it carries state_mask."""
    return 13 if conn.execute(text('''select exists(select 1 from information_schema.columns where table_schema=current_schema()
      and table_name='road_browse' and column_name='state_mask')''')).scalar_one() else 11


def rebuild(conn):
    """Replace road_browse from the published rows; returns the row count."""
    if not available(conn):
        return None
    indexes = conn.execute(text("""select indexname,indexdef from pg_indexes
      where schemaname=current_schema() and tablename='road_browse' order by indexname""")).all()
    conn.execute(text('drop table if exists road_browse_next'))
    conn.execute(text('create table road_browse_next (like road_browse including defaults including constraints)'))
    columns = COLUMNS if version(conn) >= 13 else COLUMNS[:-1]  # before 013: no state_mask
    select = ','.join(SOURCE.get(c, 's.'+c) for c in columns)
    count = conn.execute(text(f'insert into road_browse_next ({",".join(columns)}) select {select} '
                              f'from road_search s where {READY} order by ST_GeoHash(s.center,7)')).rowcount
    for index in indexes:
        ddl = re.sub(r' ON (?:\S+\.)?road_browse ', ' ON road_browse_next ', index.indexdef, count=1)
        ddl = ddl.replace(f'INDEX {index.indexname} ', f'INDEX {index.indexname}_next ', 1)
        conn.execute(text(ddl))
    conn.execute(text('drop table road_browse'))
    conn.execute(text('alter table road_browse_next rename to road_browse'))
    for index in indexes:
        conn.execute(text(f'alter index {index.indexname}_next rename to {index.indexname}'))
    conn.execute(text('analyze road_browse'))
    return count


def vacuum(engine):
    """After the publication commits: set the visibility map so low-zoom rank
    scans stay index-only (no heap). Autovacuum would get there too, later."""
    with engine.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
        if available(conn):
            conn.execute(text('vacuum (analyze) road_browse'))
