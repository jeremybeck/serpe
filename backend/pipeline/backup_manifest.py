"""Create and verify an off-box custom-format backup before destructive loading."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import text
from sqlalchemy.engine import make_url
from pipeline.replace_roads import checksum


def pg_environment(engine):
    url = make_url(engine.url)
    env = {k:v for k,v in os.environ.items() if not k.startswith('PG')}
    env.update(PGHOST=url.host or 'localhost', PGPORT=str(url.port or 5432),
               PGUSER=url.username or '', PGPASSWORD=url.password or '', PGDATABASE=url.database or '')
    return env


def snapshot(conn):
    # These fields survive 006-010 unchanged. The backup may intentionally predate
    # the migrations so rollback can restore the original 001-005 app.
    fields={'roads':'id,stable_id,updated_at','road_details':'road_id,updated_at',
            'road_segments':'id,stable_id','pipeline_runs':'id,status,road_count'}
    return {table:dict(conn.execute(text(f'''select count(*) as rows,
      md5(coalesce(string_agg(md5(to_jsonb(t)::text),'' order by md5(to_jsonb(t)::text)),'')) as content
      from (select {columns} from {table}) t''')).mappings().one()) for table,columns in fields.items()}


def identity(conn):
    return dict(conn.execute(text('select current_database() as database,(select oid::text from pg_database where datname=current_database()) as oid')).mappings().one())


def verify_archive(path, expected_hash, pg_restore='pg_restore'):
    if not path.is_file() or checksum(path) != expected_hash:
        raise ValueError('Backup missing or checksum mismatch')
    result = subprocess.run([pg_restore,'--list',str(path)],capture_output=True,text=True)
    if result.returncode or not any('TABLE DATA' in line and ' roads ' in line for line in result.stdout.splitlines()):
        raise ValueError('Backup failed pg_restore --list or lacks roads data')
    return checksum(path)


def create(engine, output, pg_dump='pg_dump', pg_restore='pg_restore'):
    output=Path(output).resolve()
    if output.exists():
        raise ValueError('Refusing to overwrite backup')
    output.parent.mkdir(parents=True,exist_ok=True)
    from pipeline.replace_roads import replacement_lock
    with replacement_lock(engine) as conn:
        before=snapshot(conn);database=identity(conn);conn.commit()
        # A stable content check brackets the dump; a changing source is not a verified backup.
        result=subprocess.run([pg_dump,'--format=custom','--file',str(output)],env=pg_environment(engine),capture_output=True)
        if result.returncode:
            raise ValueError('pg_dump failed; no verified backup manifest written')
        if snapshot(conn)!=before:
            raise ValueError('Dataset changed during backup; retry in the downtime window')
        conn.commit()
    digest=verify_archive(output,checksum(output),pg_restore)
    manifest={'format':'serpe.backup.v1','archive':str(output),'sha256':digest,
              'pg_restore_list':True,'database':database,'snapshot':before}
    path=output.with_suffix(output.suffix+'.manifest.json')
    path.write_text(json.dumps(manifest,indent=2)+'\n')
    return path


def verify(path, pg_restore='pg_restore'):
    manifest=json.loads(Path(path).read_text())
    if manifest.get('format')!='serpe.backup.v1' or manifest.get('pg_restore_list') is not True:
        raise ValueError('Verified backup manifest required')
    verify_archive(Path(manifest['archive']),manifest['sha256'],pg_restore)
    return manifest


if __name__=='__main__':
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from pipeline.load_roads_to_postgis import make_engine
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database-url',default=os.environ.get('DATABASE_URL'),required=not os.environ.get('DATABASE_URL'))
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--pg-dump',default='pg_dump');parser.add_argument('--pg-restore',default='pg_restore')
    args=parser.parse_args()
    print(create(make_engine(args.database_url),args.output,args.pg_dump,args.pg_restore))
