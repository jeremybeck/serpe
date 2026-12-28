-- State filter (state-filter slice 02): road_browse learns each road's states.
--
-- state_mask is a bitmask over the 50 states plus DC (serpe_state_bit below; the
-- unassigned code 'US' has no bit). A road that crosses a state line has both bits,
-- so it is listed under both states. It is added to the INCLUDE list of every
-- covering browse index, so a state-filtered browse stays index-only exactly where
-- today's queries are: "state_mask & bit <> 0" is evaluated from the index tuple.
--
-- The covering indexes can't gain a column in place, so this rebuilds road_browse
-- the way every publication does (pipeline/browse_serving.py): fill a fresh table in
-- spatial order, bulk-build its indexes, then swap names. Readers keep the old table
-- until commit. Measured on the full-US practice load (1.70M rows, 1 GiB / 0.5 CPU):
-- see the slice PROOF. On an empty database (a fresh install) it is instant.
--
-- The column is nullable on purpose: a publication run by pre-013 code would rebuild
-- road_browse without it. The API trusts state_mask only while the census records
-- browse_serving version 13 or later, which this file and the 013 rebuild write.

-- The swap needs a moment of exclusive lock on road_browse. Never queue every API
-- reader behind a long query: give up after 10 s and fail the deploy instead (the
-- previous version keeps serving; retry the deploy).
set local lock_timeout = '10s';

create or replace function serpe_state_bit(code text) returns bigint
language sql immutable parallel safe as $$
  select case when p is null then 0::bigint else 1::bigint << (p - 1) end
  from (select array_position(array['AK','AL','AR','AZ','CA','CO','CT','DC','DE','FL','GA','HI','IA','ID','IL','IN',
    'KS','KY','LA','MA','MD','ME','MI','MN','MO','MS','MT','NC','ND','NE','NH','NJ','NM','NV','NY','OH','OK','OR',
    'PA','RI','SC','SD','TN','TX','UT','VA','VT','WA','WI','WV','WY'], upper(code)) as p) t
$$;

create or replace function serpe_state_mask(codes text[]) returns bigint
language sql immutable parallel safe as $$
  select coalesce(bit_or(serpe_state_bit(c)), 0) from unnest(codes) c
$$;

drop table if exists road_browse_next;
create table road_browse_next (like road_browse including defaults including constraints);
alter table road_browse_next add column state_mask bigint;

-- Same rows, same spatial order as the last publication; the states come from roads.
insert into road_browse_next
select b.*, serpe_state_mask(r.states)
from road_browse b join roads r on r.id = b.road_id
order by ST_GeoHash(b.center, 7);

create unique index road_browse_road_id_key_next on road_browse_next(road_id);
create index road_browse_box_gix_next on road_browse_next using gist(ST_MakeEnvelope(box_w,box_s,box_e,box_n,4326));
create index road_browse_rank_idx_next on road_browse_next(rank_pos)
  include (road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant,state_mask);
create index road_browse_rank_default_idx_next on road_browse_next(rank_pos)
  include (road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant,state_mask)
  where label_step>=2 and length_mi>=5 and surface_class in ('paved','mostly_paved') and unpaved_share<0.1 and unknown_share<0.2;
create index road_browse_rank_long_idx_next on road_browse_next(rank_pos)
  include (road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant,state_mask)
  where length_mi>=5;
create index road_browse_box_long_gix_next on road_browse_next using gist(ST_MakeEnvelope(box_w,box_s,box_e,box_n,4326))
  include (rank_pos,road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant,state_mask)
  where length_mi>=5;
create index road_browse_rank_mid_idx_next on road_browse_next(rank_pos)
  include (road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant,center,state_mask)
  where length_mi>=2;
create index road_browse_box_mid_gix_next on road_browse_next using gist(ST_MakeEnvelope(box_w,box_s,box_e,box_n,4326))
  include (rank_pos,road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant,center,state_mask)
  where length_mi>=2;
create index road_browse_rank_default_mid_idx_next on road_browse_next(rank_pos)
  include (road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant,state_mask)
  where label_step>=2 and length_mi>=2 and surface_class in ('paved','mostly_paved') and unpaved_share<0.1 and unknown_share<0.2;
create index road_browse_stretch_idx_next on road_browse_next(parent_stretch_id);
create index road_browse_name_idx_next on road_browse_next(lower(road_name) text_pattern_ops,rank_pos);
create index road_browse_ref_idx_next on road_browse_next(lower(ref) text_pattern_ops,rank_pos);
do $$ begin
  if exists(select 1 from pg_extension where extname='pg_trgm') then
    create index road_browse_name_trgm_idx_next on road_browse_next using gin(road_name gin_trgm_ops);
    create index road_browse_ref_trgm_idx_next on road_browse_next using gin(ref gin_trgm_ops);
    create index road_browse_compact_ref_trgm_idx_next on road_browse_next using gin((regexp_replace(ref,'[ -]','','g')) gin_trgm_ops);
  end if;
end $$;

drop table road_browse;
alter table road_browse_next rename to road_browse;
do $$ declare i record; begin
  for i in select indexname from pg_indexes where schemaname=current_schema() and tablename='road_browse' and indexname like '%\_next' loop
    execute format('alter index %I rename to %I', i.indexname, left(i.indexname, length(i.indexname) - 5));
  end loop;
end $$;
analyze road_browse;

-- The table now holds states for exactly the rows the census describes.
do $$ begin
  if to_regclass('road_dataset_census') is not null then
    update road_dataset_census set payload = jsonb_set(payload, '{browse_serving,version}', '13')
      where singleton and payload ? 'browse_serving';
  end if;
end $$;
insert into road_browse_version values(13) on conflict do nothing;
