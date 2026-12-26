-- Nullable until P4 loads scored data; the API retains legacy capability fallback.
alter table roads
  add column if not exists peak_density double precision,
  add column if not exists overall_density double precision,
  add column if not exists score_0_100 double precision,
  add column if not exists best_stretch_start_m double precision,
  add column if not exists best_stretch_end_m double precision,
  add column if not exists complexity double precision,
  add column if not exists scored_length_m double precision,
  add column if not exists curvy_length_m double precision,
  add column if not exists label_step integer,
  add column if not exists hairpin_count integer,
  add column if not exists hairpin_window_count integer;

alter table road_search
  add column if not exists peak_density double precision,
  add column if not exists overall_density double precision,
  add column if not exists score_0_100 double precision,
  add column if not exists best_stretch_start_m double precision,
  add column if not exists best_stretch_end_m double precision,
  add column if not exists complexity double precision,
  add column if not exists scored_length_m double precision,
  add column if not exists curvy_length_m double precision,
  add column if not exists label_step integer,
  add column if not exists hairpin_count integer,
  add column if not exists hairpin_window_count integer;

-- Keep the legacy rank index for legacy/mixed rows; add a scored-data index.
create index if not exists road_search_peak_density_idx
  on road_search (peak_density desc, curvy_length_m desc, score_0_100 desc)
  where peak_density is not null;
