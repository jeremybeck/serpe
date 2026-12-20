-- Paths stay LineStrings; a connected stretch may own multiple path rows.
alter table roads
  add column if not exists stretch_id text,
  add column if not exists path_index integer,
  add column if not exists path_count integer,
  add column if not exists ref text,
  add column if not exists highway_dominant text,
  add column if not exists way_ids bigint[],
  add column if not exists lanes_min integer,
  add column if not exists lanes_max integer,
  add column if not exists maxspeed_mph double precision;

alter table road_search
  add column if not exists stretch_id text,
  add column if not exists path_index integer,
  add column if not exists path_count integer,
  add column if not exists ref text,
  add column if not exists highway_dominant text,
  add column if not exists way_ids bigint[],
  add column if not exists lanes_min integer,
  add column if not exists lanes_max integer,
  add column if not exists maxspeed_mph double precision;

create index if not exists roads_stretch_idx on roads (stretch_id);
create index if not exists road_search_stretch_idx on road_search (stretch_id);
create index if not exists road_search_ref_idx on road_search (ref);
create index if not exists road_search_attributes_idx on road_search (highway_dominant, lanes_min, maxspeed_mph);
