-- One canonical full geometry and one copy of serving attributes/identities.
-- All HTTP DTO fields remain available through the road_search compatibility view.
-- Run in a transaction; the runbook requires a rehearsed off-box backup first.
create table if not exists road_storage_version(version integer primary key);

do $$
declare columns_sql text;
begin
  if exists(select 1 from road_storage_version where version=10) then return; end if;
  -- Preserve the geometry previously returned by the detail endpoints.
  update roads r set geom=d.full_geom from road_details d
    where d.road_id=r.id and d.full_geom is not null and not ST_Equals(r.geom,d.full_geom);
  update road_details set full_geom=null where full_geom is not null;
  drop table road_search;
  drop index if exists roads_bbox_gix;
  alter table roads alter column bbox type box2d using box2d(bbox);
  -- Retain the column for pre-010 reader SQL; never store a second full geometry.
  alter table road_details add constraint road_details_single_geometry check(full_geom is null);
  alter table roads set (toast_tuple_target=128);
  alter table road_details set (toast_tuple_target=128);
  alter table roads alter column properties set storage extended;
  alter table road_details alter column metrics set storage extended;
  alter table road_details alter column heatmap_segments set storage extended;
  -- Existing JSONB is re-encoded under the new compression threshold.
  update roads set properties=properties || '{}'::jsonb;
  update road_details set metrics=metrics || '{}'::jsonb,
    heatmap_segments=heatmap_segments::text::jsonb;
  select string_agg(format('r.%I',column_name),',' order by ordinal_position)
    into columns_sql from information_schema.columns
    where table_schema=current_schema() and table_name='roads' and column_name<>'bbox';
  execute 'create view road_search as select r.id as road_id,' || columns_sql ||
    ',ST_SetSRID(r.bbox::geometry,4326) as bbox from roads r where r.bbox is not null and r.center is not null';
  insert into road_storage_version values(10);
end $$;

create or replace function canonical_road_detail_geometry() returns trigger language plpgsql as $$
begin
  -- Older loaders still pass the geometry. roads.geom was written in that batch.
  new.full_geom=null;
  return new;
end $$;
create or replace trigger canonical_road_detail_geometry before insert or update on road_details
  for each row execute function canonical_road_detail_geometry();

-- Keep only spatial/rank/identity/search indexes used by shipped readers.
drop index if exists roads_simplified_geom_gix;
drop index if exists roads_score_idx;
drop index if exists roads_rank_idx;
drop index if exists roads_region_highway_idx;
-- A1's direct length predicate uses this index (unlike legacy COALESCE).
create index if not exists roads_filters_idx on roads(length_mi,avg_speed_kph);
create index if not exists roads_surface_idx on roads(surface_class);
create index if not exists roads_bbox_gix on roads using gist ((ST_SetSRID(bbox::geometry,4326)));
create index if not exists road_search_peak_density_idx on roads(peak_density desc,curvy_length_m desc,score_0_100 desc) where peak_density is not null;
create index if not exists road_search_ref_idx on roads(ref);
do $$ begin
  if exists(select 1 from pg_extension where extname='pg_trgm') then
    create index if not exists road_search_name_trgm_idx on roads using gin(road_name gin_trgm_ops);
    create index if not exists road_search_ref_trgm_idx on roads using gin(ref gin_trgm_ops);
    create index if not exists road_search_compact_ref_trgm_idx on roads using gin((regexp_replace(ref,'[ -]','','g')) gin_trgm_ops);
  end if;
end $$;
