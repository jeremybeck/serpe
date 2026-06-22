create table if not exists road_search (
  road_id uuid primary key references roads(id) on delete cascade,
  road_name text not null,
  highway text,
  region text,
  length_mi double precision,
  avg_speed_kph double precision,
  fd_overall double precision,
  fd_peak double precision,
  curvature_avg double precision,
  curvature_peak double precision,
  score double precision,
  bbox geometry(Polygon, 4326) not null,
  center geometry(Point, 4326) not null,
  updated_at timestamptz not null default now()
);

create index if not exists road_search_bbox_gix on road_search using gist (bbox);
create index if not exists road_search_center_gix on road_search using gist (center);
create index if not exists road_search_rank_idx on road_search (
  curvature_peak desc nulls last,
  curvature_avg desc nulls last,
  score desc nulls last,
  fd_peak desc nulls last,
  fd_overall desc nulls last
);
create index if not exists road_search_filters_idx on road_search (length_mi, avg_speed_kph);
create index if not exists road_search_name_idx on road_search (road_name);

create index if not exists road_search_interesting_bbox_gix on road_search using gist (bbox)
where curvature_peak >= 0.003
   or fd_peak >= 1.08
   or fd_overall >= 1.08;
