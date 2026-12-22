"""Stream real road payloads into a fresh 001-005 practice database only."""
from pathlib import Path
from sqlalchemy import text
from pipeline import load_roads_to_postgis as loader
from pipeline.delete_first_roads import copy_staging
from pipeline.replace_roads import checksum

IDENTITY=('stretch_id','path_index','path_count','ref','highway_dominant','way_ids','lanes_min','lanes_max','maxspeed_mph')
DATA=('road_name','highway','region','length_m','length_mi','avg_speed_kph',
      'fd_overall','fd_peak','curvature_avg','curvature_peak','score')
FIELDS=('stable_id','pipeline_run_id',*IDENTITY,*DATA)
SEARCH=(*IDENTITY,*[key for key in DATA if key!='length_m'])


def fingerprints(engine):
    # Hash each full row before aggregating: no multi-GB JSON aggregation under1GiB.
    with engine.connect() as conn:
        return {table:dict(conn.execute(text(f'''select count(*) as rows,
          md5(coalesce(string_agg(md5(to_jsonb(t)::text),'' order by md5(to_jsonb(t)::text)),'')) as content
          from {table} t''')).mappings().one())
          for table in ('roads','road_details','road_search','pipeline_runs')}


def seed(engine, source, batch_size=1000):
    source=Path(source)
    with engine.connect() as conn:
        if conn.execute(text('select exists(select 1 from roads)')).scalar_one():
            raise ValueError('Legacy rehearsal seed requires an empty roads table')
        if conn.execute(text("select exists(select 1 from information_schema.columns where table_schema=current_schema() and table_name='roads' and column_name='surface_class')")).scalar_one():
            raise ValueError('Seed legacy data before migrations006-010')
    digest=checksum(source)
    run=loader.create_pipeline_run(engine,'real-legacy-rehearsal',source,None,'legacy-rehearsal',[],None)
    geometry=lambda name:f'ST_SetSRID(ST_GeomFromText({name}_wkt),4326)'
    roads=text('insert into roads ('+','.join((*FIELDS,'properties','center','bbox','geom','geom_simplified'))+
      ') select '+','.join((*FIELDS,'cast(properties as jsonb)',*[geometry(k) for k in ('center','bbox','geom','geom_simplified')]))+' from road_load_staging')
    details=text('''insert into road_details(road_id,full_geom,metrics,heatmap_segments)
      select r.id,r.geom,cast(s.metrics as jsonb),cast(s.heatmap_segments as jsonb)
      from road_load_staging s join roads r on r.stable_id=s.stable_id''')
    loaded=0
    try:
        with engine.connect() as conn:
            conn.execute(loader.CREATE_STAGING_SQL);conn.commit()
            for frame in loader.iter_road_batches(source,batch_size):
                params=[loader.road_params(row,run,None,.0005) for _,row in frame.iterrows()]
                if any(row is None for row in params):raise ValueError('Legacy seed must not skip source rows')
                with conn.begin():
                    copy_staging(conn,params);conn.execute(roads);conn.execute(details)
                loaded+=len(params)
            with conn.begin():
                conn.execute(text('insert into road_search (road_id,'+','.join((*SEARCH,'bbox','center'))+
                  ') select id,'+','.join((*SEARCH,'bbox','center'))+' from roads'))
                for table in ('roads','road_details','road_search'):conn.execute(text('analyze '+table))
        if checksum(source)!=digest:raise ValueError('Legacy seed source changed')
        loader.finish_pipeline_run(engine,run,'completed',loaded)
    except BaseException:
        loader.finish_pipeline_run(engine,run,'failed',loaded)
        raise
    return {'rows':loaded,'input_sha256':digest,'run_id':run,'source':str(source),
            'scope':'real source projected into001-005, including full duplicate geometry, properties, metrics and heatmap'}
