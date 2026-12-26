"""Backup-gated low-storage loading. Interrupted attempts restart from TRUNCATE.

Unlike --replace, this deliberately makes roads unavailable until final checks.
The operator must stop app writers and retain the verified off-box archive.
"""
import json
from pathlib import Path
import time
from uuid import UUID
import pyarrow.parquet as pq
from sqlalchemy import text
from shapely.geometry import shape
from pipeline import load_roads_to_postgis as loader
from pipeline import backup_manifest
from pipeline.replace_roads import replacement_lock, checksum, validate_row
from pipeline.dataset_census import prepare, refresh
from core.score_config import INT_COLUMNS

COPY_INTS={'path_index','path_count','lanes_min','lanes_max','section_index','section_count',*INT_COLUMNS}


def coverage_guard(conn, feature):
    geometry=shape(feature['geometry'])
    if feature.get('type')!='Feature' or geometry.geom_type not in ('Polygon','MultiPolygon') or geometry.is_empty or not geometry.is_valid:
        raise ValueError('Valid coverage polygon required')
    previous=conn.execute(text('select ST_AsGeoJSON(ST_UnaryUnion(ST_Collect(geom))) from coverage_areas')).scalar_one()
    if previous and not geometry.covers(shape(json.loads(previous))):
        raise ValueError('D9: candidate shrinks existing coverage; owner scope decision required')
    if not previous:
        # Legacy 001-005 has no coverage table. Test each served road, not the
        # bounding box: a multi-state extent spans Canada/Mexico/ocean corners
        # that no national polygon covers, so a box test refuses non-shrinking loads.
        outside=conn.execute(text('''with c as (select ST_Subdivide(ST_SetSRID(ST_GeomFromGeoJSON(:g),4326),256) g)
          select count(*),(array_agg(distinct road_name))[1:5] from roads r
          where not exists(select 1 from c where ST_Intersects(c.g,r.geom))'''),{'g':json.dumps(feature['geometry'])}).one()
        if outside[0]:
            raise ValueError(f'D9: {outside[0]} legacy roads lie outside candidate coverage (e.g. {outside[1]})')


def copy_staging(conn, params):
    columns=list(params[0])
    with conn.connection.driver_connection.cursor() as cursor:
        with cursor.copy('COPY road_load_staging ('+','.join(columns)+') FROM STDIN') as stream:
            for row in params:
                values=[]
                for key in columns:
                    value=row[key]
                    if key in COPY_INTS and value is not None:
                        if int(value)!=value:
                            raise ValueError('Non-integral integer field: '+key)
                        value=int(value)
                    values.append(value)
                stream.write_row(values)


def copy_batch(conn, params):
    copy_staging(conn,params)
    conn.execute(loader.UPSERT_ROADS_FROM_STAGING_SQL)
    conn.execute(loader.UPSERT_DETAILS_FROM_STAGING_SQL)


def validate_live(conn, run, expected):
    # Full US under a 1 GiB server: the former single self-join ran as a parallel
    # hash (unreclaimable shared memory with no swap) plus JIT, on unanalyzed
    # tables, and was OOM-killed. Keep it serial and index-driven, with stats.
    conn.execute(text('set local jit=off'))
    conn.execute(text('set local max_parallel_workers_per_gather=0'))
    for table in ('roads','road_details'):conn.execute(text('analyze '+table))
    counts=[conn.execute(text('select count(*) from '+table)).scalar_one() for table in ('roads','road_details','road_search')]
    if counts!=[expected]*3:
        raise ValueError('Delete-first count mismatch')
    bad=conn.execute(text('''select count(*) from roads s where
      s.pipeline_run_id<>cast(:run as uuid) or ST_IsEmpty(s.geom) or not ST_IsValid(s.geom) or
      (s.section_index=1)<>(s.prev_section_id is null) or (s.section_index=s.section_count)<>(s.next_section_id is null)'''),{'run':run}).scalar_one()
    if bad:
        raise ValueError(f'Delete-first invalid geometry/run/section ends: {bad}')
    broken=conn.execute(text('''select count(*) from roads s where
      (s.next_section_id is not null and not exists(select 1 from roads n where n.stable_id=s.next_section_id
        and n.prev_section_id=s.stable_id and n.path_id is not distinct from s.path_id and n.section_index=s.section_index+1)) or
      (s.prev_section_id is not null and not exists(select 1 from roads p where p.stable_id=s.prev_section_id
        and p.next_section_id=s.stable_id and p.path_id is not distinct from s.path_id and p.section_index=s.section_index-1))''')).scalar_one()
    if broken:
        raise ValueError(f'Delete-first broken section links: {broken}')


def secondary_indexes(conn):
    return [dict(row) for row in conn.execute(text('''select c.relname as name,pg_get_indexdef(i.indexrelid) as ddl
      from pg_index i join pg_class c on c.oid=i.indexrelid join pg_class t on t.oid=i.indrelid
      where t.relnamespace=current_schema()::regnamespace and t.relname in ('roads','road_details','road_search','road_segments','coverage_areas')
      and not i.indisprimary and not i.indisunique order by c.relname''')).mappings()]


def delete_first(engine, input_path, coverage_path, region, backup_path, approval_ref,
                 tolerance=.0005, batch_size=1000, resume_run=None, pg_restore='pg_restore', failpoint=None,
                 migrations=()):
    """migrations: schema files (e.g. 010, 011) applied right after the committed
    TRUNCATE, on empty tables, so their rewrites cost nothing and downtime and
    disk headroom no longer scale with the legacy dataset (A2)."""
    if not approval_ref or not backup_path or batch_size<=0:
        raise ValueError('Delete-first requires backup manifest, owner approval reference and positive batch size')
    backup=backup_manifest.verify(backup_path,pg_restore)
    input_path,coverage_path=Path(input_path),Path(coverage_path)
    coverage=json.loads(coverage_path.read_text())
    expected=pq.ParquetFile(input_path).metadata.num_rows
    if not expected:
        raise ValueError('Refusing empty dataset')
    manifest={'input_sha256':checksum(input_path),'coverage_sha256':checksum(coverage_path),
              'rows':expected,'region':region,'tolerance':tolerance,'backup_sha256':backup['sha256'],
              'owner_approval_ref':approval_ref,'mode':'delete-first','pipeline_version':loader.PIPELINE_VERSION}
    migrations=[Path(m) for m in migrations]
    if migrations:
        manifest['migrations_after_truncate']=[{'name':m.name,'sha256':checksum(m)} for m in migrations]
    scope_path=input_path.parent/'strict-scoped.scope.json'
    if scope_path.exists():
        manifest['scope']=json.loads(scope_path.read_text())
        manifest['scope_manifest_sha256']=checksum(scope_path)
    report_path=input_path.with_suffix('.report.json')
    if report_path.exists():
        report=json.loads(report_path.read_text())
        reference=report.get('score_percentile_reference')
        if reference:
            path=input_path.parent/reference['artifact']
            if checksum(path)!=reference['artifact_sha256']:
                raise ValueError('Global percentile reference checksum mismatch')
            manifest['score_percentile_reference']=reference
    # Validate every row before destructive work; memory is bounded to one batch.
    for frame in loader.iter_road_batches(input_path,batch_size):
        for _,row in frame.iterrows():
            validate_row(loader.road_params(row,'00000000-0000-0000-0000-000000000000',region,tolerance))
    with replacement_lock(engine) as conn:
        prepare(conn);conn.execute(text('''create table if not exists road_delete_runs(
          run_id uuid primary key references pipeline_runs(id),manifest jsonb not null,
          phase text not null,loaded bigint not null default 0,seconds double precision)'''));conn.commit()
        conn.execute(text('alter table road_delete_runs add column if not exists truncated_at timestamptz'));conn.commit()
        if resume_run:
            run=str(UUID(resume_run))
            record=conn.execute(text('select manifest,phase from road_delete_runs where run_id=cast(:run as uuid)'),{'run':run}).one_or_none()
            if record is None or record.phase=='completed' or {k:v for k,v in record.manifest.items() if k not in ('indexes','database')}!=manifest:
                raise ValueError('Resume requires identical unpublished delete-first run/options/backup')
            if record.manifest['database']!=backup_manifest.identity(conn) or conn.execute(text('select exists(select 1 from roads where pipeline_run_id is distinct from cast(:run as uuid))'),{'run':run}).scalar_one():
                raise ValueError('Dataset changed after interrupted delete-first attempt')
            indexes=record.manifest['indexes'];conn.commit()  # None: captured after migrations below
        else:
            if backup_manifest.identity(conn)!=backup['database'] or backup_manifest.snapshot(conn)!=backup['snapshot']:
                raise ValueError('Backup does not match current database dataset')
            coverage_guard(conn,coverage)
            # With migrations the post-migration schema defines the index set.
            indexes=None if migrations else secondary_indexes(conn)
            database=backup_manifest.identity(conn);conn.commit()
            run=loader.create_pipeline_run(engine,'delete-first-sections',input_path,None,region,[],approval_ref)
            with conn.begin():
                conn.execute(text("insert into road_delete_runs(run_id,manifest,phase) values(cast(:run as uuid),cast(:manifest as jsonb),'prepared')"),
                             {'run':run,'manifest':json.dumps({**manifest,'indexes':indexes,'database':database})})
        start=time.monotonic();loaded=0
        try:
            with conn.begin():
                tables=['roads','road_details','road_segments','coverage_areas']
                if not loader.search_is_view(conn):tables.append('road_search')
                if conn.execute(text("select to_regclass('road_replace_staging')")).scalar_one():tables.append('road_replace_staging')
                conn.execute(text('update road_delete_runs set truncated_at=clock_timestamp() where run_id=cast(:run as uuid)'),{'run':run})
                conn.execute(text('truncate '+','.join(tables)))
                conn.execute(text("update pipeline_runs set status='running',finished_at=null where id=cast(:run as uuid)"),{'run':run})
                conn.execute(text("update road_delete_runs set phase='copying',loaded=0 where run_id=cast(:run as uuid)"),{'run':run})
                # The view is empty; never advertise the previous census after TRUNCATE.
                refresh(conn)
            if failpoint:failpoint('after_truncate',0)
            for migration in migrations:
                if checksum(migration)!=next(m['sha256'] for m in manifest['migrations_after_truncate'] if m['name']==migration.name):
                    raise ValueError('Migration file changed during delete-first')
                with conn.begin():
                    # Raw cursor, no parameters: migration SQL contains format('%I').
                    with conn.connection.driver_connection.cursor() as cursor:cursor.execute(migration.read_text())
                if failpoint:failpoint('after_migration',0)
            if indexes is None:
                with conn.begin():
                    indexes=secondary_indexes(conn)
                    conn.execute(text("update road_delete_runs set manifest=manifest || jsonb_build_object('indexes',cast(:indexes as jsonb)) where run_id=cast(:run as uuid)"),
                                 {'run':run,'indexes':json.dumps(indexes)})
            with conn.begin():
                for index in indexes:
                    conn.execute(text('drop index if exists '+conn.dialect.identifier_preparer.quote(index['name'])))
                conn.execute(loader.CREATE_STAGING_SQL)
            for frame in loader.iter_road_batches(input_path,batch_size):
                params=[loader.road_params(row,run,region,tolerance) for _,row in frame.iterrows()]
                with conn.begin():
                    copy_batch(conn,params);loaded+=len(params)
                    conn.execute(text('update road_delete_runs set loaded=:n where run_id=cast(:run as uuid)'),{'n':loaded,'run':run})
                if failpoint:failpoint('after_copy_batch',loaded)
            if checksum(input_path)!=manifest['input_sha256'] or checksum(coverage_path)!=manifest['coverage_sha256']:
                raise ValueError('Input changed during load')
            # Build indexes separately to bound WAL/temp space; reruns use saved DDL.
            for index in indexes:
                with conn.begin():conn.execute(text(index['ddl'].replace('CREATE INDEX ','CREATE INDEX IF NOT EXISTS ',1)))
                if failpoint:failpoint('after_index',loaded)
            with conn.begin():
                loader.refresh_search_rows(conn)
                props=coverage.get('properties') or {}
                conn.execute(text('''insert into coverage_areas(name,geom,properties,pipeline_run_id)
                  values(:name,ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(:geom),4326)),cast(:props as jsonb),cast(:run as uuid))'''),
                  {'name':props.get('name') or 'coverage','geom':json.dumps(coverage['geometry']),'props':json.dumps(props),'run':run})
                validate_live(conn,run,expected)
                for table in ('road_segments','coverage_areas'):conn.execute(text('analyze '+table))  # roads/details analyzed in validate_live
                conn.execute(text("update pipeline_runs set status='completed',finished_at=now(),road_count=:n where id=cast(:run as uuid)"),{'run':run,'n':loaded})
                refresh(conn)
                counts=dict(conn.execute(text('select highway,count(*) from roads group by highway')).all())
                conn.execute(text("update road_delete_runs set manifest=manifest || jsonb_build_object('published_counts_by_highway',cast(:counts as jsonb)) where run_id=cast(:run as uuid)"),
                             {'run':run,'counts':json.dumps(counts)})
                conn.execute(text("update road_delete_runs set phase='completed',seconds=:seconds where run_id=cast(:run as uuid)"),{'run':run,'seconds':time.monotonic()-start})
            return run,loaded
        except BaseException:
            conn.rollback()
            with conn.begin():
                conn.execute(text("update pipeline_runs set status='failed',finished_at=now(),road_count=:n where id=cast(:run as uuid)"),{'run':run,'n':loaded})
                conn.execute(text("update road_delete_runs set phase='failed',seconds=:seconds where run_id=cast(:run as uuid)"),{'run':run,'seconds':time.monotonic()-start})
            raise
