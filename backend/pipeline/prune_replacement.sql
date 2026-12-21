-- psql -v run_id=<the reviewed UUID> -f this-file; never prune unpublished staging.
delete from road_replace_staging s
using pipeline_runs p
where s.pipeline_run_id=p.id
  and p.id=:'run_id'::uuid
  and p.status='completed';
