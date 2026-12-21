-- Search remains usable via ILIKE if this deployment cannot install pg_trgm.
do $$
begin
  begin
    create extension if not exists pg_trgm;
  exception when insufficient_privilege or undefined_file or feature_not_supported then
    raise notice 'pg_trgm unavailable; road search will use ILIKE';
  end;
  if exists(select 1 from pg_extension where extname='pg_trgm') then
    begin
      create index if not exists road_search_name_trgm_idx on road_search using gin(road_name gin_trgm_ops);
      create index if not exists road_search_ref_trgm_idx on road_search using gin(ref gin_trgm_ops);
      create index if not exists road_search_compact_ref_trgm_idx on road_search using gin ((regexp_replace(ref,'[ -]','','g')) gin_trgm_ops);
    exception when insufficient_privilege or undefined_object or feature_not_supported then
      raise notice 'trigram indexes unavailable; road search will use ILIKE';
    end;
  end if;
end $$;
