create index if not exists roads_geom_gix on roads using gist (geom);
create index if not exists roads_simplified_geom_gix on roads using gist (geom_simplified);
create index if not exists roads_bbox_gix on roads using gist (bbox);
create index if not exists roads_center_gix on roads using gist (center);
create index if not exists roads_score_idx on roads (score desc);
create index if not exists roads_rank_idx on roads (fd_peak desc, fd_overall desc);
create index if not exists roads_discovery_rank_idx on roads (
  curvature_peak desc nulls last,
  curvature_avg desc nulls last,
  score desc nulls last,
  fd_peak desc nulls last,
  fd_overall desc nulls last
);
create index if not exists roads_region_highway_idx on roads (region, highway);
create index if not exists roads_filters_idx on roads (length_mi, avg_speed_kph);
create index if not exists roads_name_idx on roads (road_name);

create index if not exists road_segments_geom_gix on road_segments using gist (geom);
create index if not exists road_segments_nodes_idx on road_segments (source_node, target_node);
create index if not exists road_segments_fun_idx on road_segments (fun_score desc);
create index if not exists road_segments_road_id_idx on road_segments (road_id);
