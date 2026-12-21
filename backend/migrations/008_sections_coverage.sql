-- Nullable to retain legacy path rows until P4 replaces the dataset.
alter table roads
  add column if not exists section_id text,
  add column if not exists path_id text,
  add column if not exists parent_stretch_id text,
  add column if not exists section_index integer,
  add column if not exists section_count integer,
  add column if not exists prev_section_id text,
  add column if not exists next_section_id text,
  add column if not exists title text,
  add column if not exists subtitle text,
  add column if not exists counties text[],
  add column if not exists states text[];
alter table road_search
  add column if not exists section_id text,
  add column if not exists path_id text,
  add column if not exists parent_stretch_id text,
  add column if not exists section_index integer,
  add column if not exists section_count integer,
  add column if not exists prev_section_id text,
  add column if not exists next_section_id text,
  add column if not exists title text,
  add column if not exists subtitle text,
  add column if not exists counties text[],
  add column if not exists states text[];
create index if not exists roads_path_sections_idx on roads(path_id,section_index);
create index if not exists road_search_path_sections_idx on road_search(path_id,section_index);

create table if not exists coverage_areas (
  name text primary key,
  geom geometry(MultiPolygon,4326) not null,
  properties jsonb not null default '{}',
  pipeline_run_id uuid references pipeline_runs(id),
  updated_at timestamptz not null default now()
);
create index if not exists coverage_areas_geom_idx on coverage_areas using gist(geom);
