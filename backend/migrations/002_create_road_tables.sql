create table if not exists pipeline_runs (
  id uuid primary key default gen_random_uuid(),
  source_name text not null,
  source_pbf_path text,
  source_pbf_bytes bigint,
  region text,
  bbox geometry(Polygon, 4326),
  highway_classes text[] not null,
  pipeline_version text not null,
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  status text not null default 'running',
  road_count integer,
  notes text
);

create table if not exists roads (
  id uuid primary key default gen_random_uuid(),
  stable_id text not null unique,
  pipeline_run_id uuid references pipeline_runs(id),

  road_name text not null,
  highway text,
  region text,

  length_m double precision,
  length_mi double precision,
  avg_speed_kph double precision,

  fd_overall double precision,
  fd_peak double precision,
  curvature_avg double precision,
  curvature_peak double precision,
  score double precision,

  center geometry(Point, 4326),
  bbox geometry(Polygon, 4326),
  geom geometry(LineString, 4326),
  geom_simplified geometry(LineString, 4326),

  properties jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists road_details (
  road_id uuid primary key references roads(id) on delete cascade,
  full_geom geometry(LineString, 4326),
  sampled_points jsonb,
  heatmap_segments jsonb,
  metrics jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);

create table if not exists road_segments (
  id uuid primary key default gen_random_uuid(),
  stable_id text not null unique,
  road_id uuid references roads(id),
  pipeline_run_id uuid references pipeline_runs(id),

  osm_id bigint,
  road_name text,
  highway text,
  region text,

  length_m double precision,
  speed_kph double precision,
  travel_time_s double precision,
  fun_score double precision,

  source_node bigint,
  target_node bigint,
  geom geometry(LineString, 4326),

  properties jsonb not null default '{}'::jsonb
);
