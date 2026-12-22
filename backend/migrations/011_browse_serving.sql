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
create table if not exists road_browse(
  road_id uuid not null,
  section_id text not null,
  parent_stretch_id text not null,
  path_index integer,
  section_index integer,
  bbox geometry(Geometry,4326) not null,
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
create index if not exists road_browse_bbox_gix on road_browse using gist(bbox);
-- Low-zoom "twistiest" order is served from this index, not a per-request sort.
create index if not exists road_browse_rank_idx on road_browse(peak_density desc,curvy_length_m desc,section_id);
create index if not exists road_browse_stretch_idx on road_browse(parent_stretch_id);
create index if not exists road_browse_name_idx on road_browse(lower(road_name) text_pattern_ops,peak_density desc);
create index if not exists road_browse_ref_idx on road_browse(lower(ref) text_pattern_ops);
do $$ begin
  if exists(select 1 from pg_extension where extname='pg_trgm') then
    create index if not exists road_browse_name_trgm_idx on road_browse using gin(road_name gin_trgm_ops);
    create index if not exists road_browse_ref_trgm_idx on road_browse using gin(ref gin_trgm_ops);
    create index if not exists road_browse_compact_ref_trgm_idx on road_browse using gin((regexp_replace(ref,'[ -]','','g')) gin_trgm_ops);
  end if;
end $$;

create table if not exists road_browse_version(version integer primary key);
insert into road_browse_version values(11) on conflict do nothing;
