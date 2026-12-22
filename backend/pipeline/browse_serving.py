"""Write-time narrow browse/search serving table (migration 011).

rebuild() runs inside the publication transaction (dataset_census.refresh).
It fills a fresh table, bulk-builds the same indexes as the live one, then
swaps names, so a reload never maintains GIN/GiST indexes row by row and
readers keep the previous table until commit.
"""
import re

from sqlalchemy import text

from core.browse_repository import READY

COLUMNS = ('road_id','section_id','parent_stretch_id','path_index','section_index','bbox','center',
           'label_step','length_mi','surface_class','unpaved_share','unknown_share','lanes_min',
           'highway_dominant','peak_density','curvy_length_m','hairpin_count','road_name','ref','title','subtitle')
SOURCE = {'road_id':'s.road_id','bbox':'ST_SetSRID(s.bbox::geometry,4326)','center':'s.center'}


def available(conn):
    return bool(conn.execute(text("select to_regclass('road_browse')")).scalar_one())


def rebuild(conn):
    """Replace road_browse from the published rows; returns the row count."""
    if not available(conn):
        return None
    indexes = conn.execute(text("""select indexname,indexdef from pg_indexes
      where schemaname=current_schema() and tablename='road_browse' order by indexname""")).all()
    conn.execute(text('drop table if exists road_browse_next'))
    conn.execute(text('create table road_browse_next (like road_browse including defaults including constraints)'))
    select = ','.join(SOURCE.get(c, 's.'+c) for c in COLUMNS)
    count = conn.execute(text(f'insert into road_browse_next ({",".join(COLUMNS)}) select {select} '
                              f'from road_search s where {READY}')).rowcount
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
