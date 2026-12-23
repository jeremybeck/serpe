-- A2: narrow serving table for viewport browse and name search at full-US scale.
-- 010 made road_search a view over the wide roads heap (JSON/geometry/TOAST).
-- Under a 1 GiB server that heap cannot stay cached, so every viewport count
-- and common-name search read hundreds of MB. This table carries only what
-- filtering, ranking and grouping need (no geometry beyond the bbox/center),
-- holds READY rows only, and is rebuilt by every loader at publication.
-- dataset_census.refresh rebuilds it (build-and-swap) in every publication
-- transaction and records it in the census. Readers use it only while that
-- census is valid; any other write to roads invalidates it and readers fall
-- back to the 010 view. No foreign key: the table is replaced, never patched.
-- Rows are stored in spatial order (geohash of the center), so a viewport's
-- rows share pages; rank_pos is the precomputed "twistiest" order
-- (peak_density desc, curvy_length_m desc, section_id). Low zoom walks a
-- covering rank index (index-only, no heap) or, for sparse views, the box
-- index; the planner picks by its box selectivity estimate.
-- box_* is the section bbox rounded OUTWARD to real (1e-4 deg margin): a
-- superset prefilter only. Exact membership is still ST_Intersects on
-- roads.geom, except that a box inside the view certainly intersects it.
create table if not exists road_browse(
  road_id uuid not null,
  section_id text not null,
  parent_stretch_id text not null,
  path_index integer,
  section_index integer,
  rank_pos integer not null,
  box_w real not null,
  box_s real not null,
  box_e real not null,
  box_n real not null,
  center geometry(Point,4326) not null,
  label_step smallint not null,
  length_mi double precision not null,
  surface_class text,
  unpaved_share double precision,
  unknown_share double precision,
  lanes_min smallint,
  highway_dominant text,
  peak_density double precision not null,
  curvy_length_m double precision not null,
  hairpin_count integer,
  road_name text,
  ref text,
  title text,
  subtitle text
);

create unique index if not exists road_browse_road_id_key on road_browse(road_id);
create index if not exists road_browse_box_gix on road_browse using gist(ST_MakeEnvelope(box_w,box_s,box_e,box_n,4326));
create index if not exists road_browse_rank_idx on road_browse(rank_pos)
  include (road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant);
-- The app's default filters (min_step 2, min_len_mi 5, paved only with the
-- core/surface.py limits) keep about 0.3% of US sections: a tiny index that
-- serves the common request. Stricter filters still imply this predicate.
-- test_a2_postgis checks these literals against the code defaults.
create index if not exists road_browse_rank_default_idx on road_browse(rank_pos)
  include (road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant)
  where label_step>=2 and length_mi>=5 and surface_class in ('paved','mostly_paved') and unpaved_share<0.1 and unknown_share<0.2;
-- Every UI filter state keeps min_len_mi 5 (122k US rows, about 7%), so a
-- rank walk and a box walk over just those rows serve the header toggles
-- ("Any surface", "Any twistiness"): the planner walks rank order where the
-- view is dense and the long-road box index where it is sparse, both
-- index-only.
create index if not exists road_browse_rank_long_idx on road_browse(rank_pos)
  include (road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant)
  where length_mi>=5;
create index if not exists road_browse_box_long_gix on road_browse using gist(ST_MakeEnvelope(box_w,box_s,box_e,box_n,4326))
  include (rank_pos,road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant)
  where length_mi>=5;
-- F5: the Length chip goes down to 2 mi (359k US rows) and the More sheet adds
-- lanes and road types. The same rank/box pair over roads of 2 mi or more keeps
-- every reachable state index-only; the default filters at 2 mi get their own
-- small rank index (about 11k rows). "Any length" (all 1.7M rows) is API-only.
-- These two also carry the centre, so "Drive time from me" (ST_DWithin on it) stays
-- index-only once the app turns bitmap scans off for that query.
create index if not exists road_browse_rank_mid_idx on road_browse(rank_pos)
  include (road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant,center)
  where length_mi>=2;
create index if not exists road_browse_box_mid_gix on road_browse using gist(ST_MakeEnvelope(box_w,box_s,box_e,box_n,4326))
  include (rank_pos,road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant,center)
  where length_mi>=2;
create index if not exists road_browse_rank_default_mid_idx on road_browse(rank_pos)
  include (road_id,box_w,box_s,box_e,box_n,label_step,length_mi,surface_class,unpaved_share,unknown_share,lanes_min,highway_dominant)
  where label_step>=2 and length_mi>=2 and surface_class in ('paved','mostly_paved') and unpaved_share<0.1 and unknown_share<0.2;
create index if not exists road_browse_stretch_idx on road_browse(parent_stretch_id);
create index if not exists road_browse_name_idx on road_browse(lower(road_name) text_pattern_ops,rank_pos);
create index if not exists road_browse_ref_idx on road_browse(lower(ref) text_pattern_ops,rank_pos);
do $$ begin
  if exists(select 1 from pg_extension where extname='pg_trgm') then
    create index if not exists road_browse_name_trgm_idx on road_browse using gin(road_name gin_trgm_ops);
    create index if not exists road_browse_ref_trgm_idx on road_browse using gin(ref gin_trgm_ops);
    create index if not exists road_browse_compact_ref_trgm_idx on road_browse using gin((regexp_replace(ref,'[ -]','','g')) gin_trgm_ops);
  end if;
end $$;

create table if not exists road_browse_version(version integer primary key);
insert into road_browse_version values(11) on conflict do nothing;
