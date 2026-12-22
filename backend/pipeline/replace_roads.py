"""Durable, resumable staging and one-transaction publication of a section dataset.

No staging batch writes a live table. Publication includes roads, details,
search, coverage and completed-run status in the same MVCC transaction.
"""
from contextlib import contextmanager
import hashlib
import json
import logging
import math
from pathlib import Path
from uuid import UUID

import pyarrow.parquet as pq
from sqlalchemy import text
from core.score_config import SCORE_COLUMNS
from core.section_config import SECTION_FIELDS
from pipeline import load_roads_to_postgis as loader
from pipeline.dataset_census import prepare as prepare_census, refresh as refresh_census

LOG = logging.getLogger(__name__)
LOCK_ID = 739821401
CREATE_STAGE = text(str(loader.CREATE_STAGING_SQL).replace('create temporary table', 'create table')
    .replace('road_load_staging', 'road_replace_staging').replace('on commit delete rows', ''))
INSERT_STAGE = text(str(loader.INSERT_STAGING_SQL).replace('road_load_staging', 'road_replace_staging'))


def checksum(path):
    with Path(path).open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


@contextmanager
def replacement_lock(engine):
    # A session lock must be released before this pooled connection is returned.
    with engine.connect() as conn:
        locked = conn.execute(text('select pg_try_advisory_lock(:key)'), {'key': LOCK_ID}).scalar_one()
        conn.commit()
        if not locked:
            raise ValueError('Another replacement loader owns this database')
        try:
            yield conn
        finally:
            conn.rollback()
            conn.execute(text('select pg_advisory_unlock(:key)'), {'key': LOCK_ID})
            conn.commit()


def prepare(conn):
    with conn.begin():
        prepare_census(conn)
        conn.execute(CREATE_STAGE)
        conn.execute(text('create unique index if not exists road_replace_run_id_idx on road_replace_staging(pipeline_run_id,stable_id)'))
        conn.execute(text('''create table if not exists road_replace_runs (
          run_id uuid primary key references pipeline_runs(id), manifest jsonb not null,
          staged_count bigint not null default 0)'''))


def validate_row(params):
    required = (*SCORE_COLUMNS, *SECTION_FIELDS, 'heatmap_segments')
    if params is None or any(params.get(k) is None for k in required if k not in ('prev_section_id', 'next_section_id')):
        raise ValueError('Replacement requires complete scored sections and details; no rows may be skipped')
    if params['section_id'] != params['stable_id'] or not 1 <= params['label_step'] <= 5 or params['length_m'] <= 0:
        raise ValueError('Invalid replacement section identity, length or label')
    if not all(math.isfinite(params[k]) for k in (*SCORE_COLUMNS,'length_m','length_mi')):
        raise ValueError('Replacement scores and lengths must be finite')
    metrics = json.loads(params['metrics'])
    runs = metrics.get('display_runs')
    if not runs or not json.loads(params['heatmap_segments']):
        raise ValueError('Replacement section lacks display runs or heatmap geometry')
    length = params['scored_length_m']
    if not (0 <= params['score_0_100'] <= 100 and length > 0 and params['peak_density'] >= 0
            and 0 <= params['curvy_length_m'] <= length+1e-6
            and 0 <= params['best_stretch_start_m'] <= params['best_stretch_end_m'] <= length+1e-6):
        raise ValueError('Replacement score bounds are invalid')
    previous = 0.
    for start,end,bucket in runs:
        if not math.isfinite(start) or not math.isfinite(end) or abs(start-previous)>1e-6 or end<=start or bucket not in (1,2,3,4,5):
            raise ValueError('Replacement display runs are not contiguous valid steps')
        previous=end
    if abs(previous-length)>1e-6:
        raise ValueError('Replacement display runs do not cover the scored section')


def validate_stage(conn, run_id, expected):
    count, bad = conn.execute(text('''select count(*), count(*) filter(where
      not ST_IsValid(ST_GeomFromText(geom_wkt,4326)) or
      ST_IsEmpty(ST_GeomFromText(geom_wkt,4326)) or
      ST_XMin(ST_GeomFromText(geom_wkt,4326)) < -180 or
      ST_XMax(ST_GeomFromText(geom_wkt,4326)) > 180 or
      ST_YMin(ST_GeomFromText(geom_wkt,4326)) < -90 or
      ST_YMax(ST_GeomFromText(geom_wkt,4326)) > 90)
      from road_replace_staging where pipeline_run_id=cast(:run as uuid)'''), {'run':run_id}).one()
    if count != expected or count == 0 or bad:
        raise ValueError(f'Staged dataset invalid: expected={expected}, staged={count}, bad_geometry={bad}')
    missing = conn.execute(text('''select count(*) from road_replace_staging s
      left join road_replace_staging n on n.pipeline_run_id=s.pipeline_run_id and n.stable_id=s.next_section_id
      left join road_replace_staging p on p.pipeline_run_id=s.pipeline_run_id and p.stable_id=s.prev_section_id
      where s.pipeline_run_id=cast(:run as uuid) and
        ((s.next_section_id is not null and (n.stable_id is null or n.prev_section_id is distinct from s.stable_id
            or n.path_id is distinct from s.path_id or n.section_index<>s.section_index+1)) or
         (s.prev_section_id is not null and (p.stable_id is null or p.next_section_id is distinct from s.stable_id
            or p.path_id is distinct from s.path_id or p.section_index<>s.section_index-1)) or
         s.section_index<1 or s.section_count<s.section_index or
         (s.section_index=1)<>(s.prev_section_id is null) or
         (s.section_index=s.section_count)<>(s.next_section_id is null))'''), {'run':run_id}).scalar_one()
    if missing:
        raise ValueError(f'Staged dataset has {missing} broken section links')


def live_runs(conn):
    return [list(row) for row in conn.execute(text('''select pipeline_run_id::text,count(*) from roads
      group by pipeline_run_id order by pipeline_run_id::text nulls first'''))]


def publish(conn, run_id, expected, coverage, base_runs, failpoint=None):
    properties = coverage.get('properties') or {}
    source = '(select * from road_replace_staging where pipeline_run_id=cast(:run as uuid)) as road_load_staging'
    conn.execute(text("set local lock_timeout='30s'"))
    # Block concurrent writes without blocking ordinary reads of the prior run.
    conn.execute(text('lock table roads,road_details,road_search,road_segments,coverage_areas in share row exclusive mode'))
    if live_runs(conn) != base_runs:
        raise ValueError('Active dataset changed since staging began; start a new replacement run')
    conn.execute(text(str(loader.UPSERT_ROADS_FROM_STAGING_SQL).replace('from road_load_staging', 'from '+source)), {'run':run_id})
    conn.execute(text(str(loader.UPSERT_DETAILS_FROM_STAGING_SQL).replace('from road_load_staging', 'from '+source)), {'run':run_id})
    if failpoint:
        failpoint('after_live_upsert', expected)
    if not loader.search_is_view(conn):
        conn.execute(text('delete from road_search where road_id in (select id from roads where pipeline_run_id is distinct from cast(:run as uuid))'), {'run':run_id})
    # Routing scaffolding can reference old roads without an ON DELETE CASCADE.
    conn.execute(text('delete from road_segments where pipeline_run_id is distinct from cast(:run as uuid) or road_id in (select id from roads where pipeline_run_id is distinct from cast(:run as uuid))'), {'run':run_id})
    conn.execute(text('delete from roads where pipeline_run_id is distinct from cast(:run as uuid)'), {'run':run_id})
    loader.refresh_search_rows(conn)
    conn.execute(text('delete from coverage_areas'))
    conn.execute(text('''insert into coverage_areas(name,geom,properties,pipeline_run_id)
      values(:name,ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(:geometry),4326)),cast(:properties as jsonb),cast(:run as uuid))'''),
      {'run':run_id, 'name':properties.get('name') or 'coverage',
       'geometry':json.dumps(coverage['geometry']), 'properties':json.dumps(properties)})
    actual = conn.execute(text('select count(*) from roads')).scalar_one()
    details = conn.execute(text('select count(*) from road_details')).scalar_one()
    search = conn.execute(text('select count(*) from road_search')).scalar_one()
    if (actual,details,search) != (expected,expected,expected):
        raise ValueError(f'Publication count mismatch: roads={actual},details={details},search={search},expected={expected}')
    conn.execute(text("update pipeline_runs set status='completed',finished_at=now(),road_count=:count where id=cast(:run as uuid)"), {'run':run_id,'count':expected})
    refresh_census(conn)
    for table in ('roads','road_details','road_search'):
        if table == 'road_search' and loader.search_is_view(conn):
            continue
        conn.execute(text(f'analyze {table}'))


def replace_dataset(engine, input_path, coverage_path, region, tolerance=.0005, batch_size=1000,
                    resume_run=None, stage_only=False, failpoint=None):
    if batch_size <= 0 or not math.isfinite(tolerance) or tolerance < 0 or not coverage_path:
        raise ValueError('Replacement needs positive batch size, nonnegative tolerance and --coverage')
    input_path, coverage_path = Path(input_path), Path(coverage_path)
    coverage = json.loads(coverage_path.read_text())
    from shapely.geometry import shape
    geom = shape(coverage['geometry'])
    if coverage.get('type') != 'Feature' or geom.geom_type not in ('Polygon','MultiPolygon') or geom.is_empty or not geom.is_valid:
        raise ValueError('Coverage must be a valid nonempty GeoJSON polygon Feature')
    expected = pq.ParquetFile(input_path).metadata.num_rows
    if expected == 0:
        raise ValueError('Refusing an empty dataset replacement')
    manifest = {'input_sha256':checksum(input_path), 'coverage_sha256':checksum(coverage_path),
                'rows':expected, 'region':region, 'tolerance':tolerance, 'pipeline_version':loader.PIPELINE_VERSION}
    run_id = None
    with replacement_lock(engine) as conn:
        prepare(conn)
        if resume_run:
            run_id = str(UUID(resume_run))
            with conn.begin():
                row = conn.execute(text('''select x.manifest,x.staged_count,p.status from road_replace_runs x
                  join pipeline_runs p on p.id=x.run_id where run_id=cast(:run as uuid) for update'''), {'run':run_id}).one_or_none()
                if row is None or {k:v for k,v in row.manifest.items() if k!='base_runs'} != manifest or row.status == 'completed':
                    raise ValueError('Resume requires an unpublished replacement run and identical artifact/options')
                base_runs = row.manifest['base_runs']
                staged = row.staged_count
                conn.execute(text("update pipeline_runs set status='running',finished_at=null where id=cast(:run as uuid)"),{'run':run_id})
        else:
            run_id = loader.create_pipeline_run(engine, 'atomic-section-replacement', input_path, None, region, [], None)
            staged = 0
            with conn.begin():
                base_runs = live_runs(conn)
                conn.execute(text('insert into road_replace_runs(run_id,manifest) values(cast(:run as uuid),cast(:manifest as jsonb))'),
                             {'run':run_id,'manifest':json.dumps({**manifest,'base_runs':base_runs})})
        LOG.info('Replacement run %s: resume at %s/%s staged rows', run_id, staged, expected)
        try:
            consumed = 0
            for frame in loader.iter_road_batches(input_path, batch_size):
                if consumed + len(frame) <= staged:
                    consumed += len(frame)
                    continue
                pending = frame.iloc[max(0,staged-consumed):]
                params = [loader.road_params(row,run_id,region,tolerance) for _,row in pending.iterrows()]
                for param in params:
                    validate_row(param)
                with conn.begin():
                    conn.execute(INSERT_STAGE, params)
                    conn.execute(text('update road_replace_runs set staged_count=staged_count+:n where run_id=cast(:run as uuid)'),
                                 {'n':len(params),'run':run_id})
                staged += len(params)
                consumed += len(frame)
                LOG.info('Staged %s/%s; previous dataset remains live',staged,expected)
                if failpoint:
                    failpoint('after_stage_batch',staged)
            if checksum(input_path) != manifest['input_sha256'] or checksum(coverage_path) != manifest['coverage_sha256']:
                raise ValueError('Input changed while staging; refusing publication')
            with conn.begin():
                validate_stage(conn,run_id,expected)
                if stage_only:
                    conn.execute(text("update pipeline_runs set status='staged',road_count=:n where id=cast(:run as uuid)"), {'n':staged,'run':run_id})
                else:
                    publish(conn,run_id,expected,coverage,base_runs,failpoint)
            # Staging is retained for inspection and resumability. Operator prunes after backup retention.
            return run_id,staged
        except BaseException:
            conn.rollback()
            with conn.begin():
                conn.execute(text("update pipeline_runs set status='failed',finished_at=now(),road_count=:n where id=cast(:run as uuid)"), {'n':staged,'run':run_id})
            raise
