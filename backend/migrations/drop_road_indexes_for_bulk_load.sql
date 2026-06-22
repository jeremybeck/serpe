drop index if exists roads_geom_gix;
drop index if exists roads_simplified_geom_gix;
drop index if exists roads_bbox_gix;
drop index if exists roads_center_gix;
drop index if exists roads_score_idx;
drop index if exists roads_rank_idx;
drop index if exists roads_discovery_rank_idx;
drop index if exists roads_region_highway_idx;
drop index if exists roads_filters_idx;
drop index if exists roads_name_idx;

drop index if exists road_search_bbox_gix;
drop index if exists road_search_center_gix;
drop index if exists road_search_rank_idx;
drop index if exists road_search_filters_idx;
drop index if exists road_search_name_idx;
drop index if exists road_search_interesting_bbox_gix;

drop index if exists road_segments_geom_gix;
drop index if exists road_segments_nodes_idx;
drop index if exists road_segments_fun_idx;
drop index if exists road_segments_road_id_idx;
