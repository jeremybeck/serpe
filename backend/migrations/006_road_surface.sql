-- Conservative defaults keep existing, unclassified datasets out of Paved only.
alter table roads
  add column if not exists surface_class text not null default 'unknown'
    check (surface_class in ('paved', 'mostly_paved', 'mixed', 'unpaved', 'unknown')),
  add column if not exists paved_share double precision not null default 0 check (paved_share between 0 and 1),
  add column if not exists unpaved_share double precision not null default 0 check (unpaved_share between 0 and 1),
  add column if not exists unknown_share double precision not null default 1 check (unknown_share between 0 and 1),
  add column if not exists surface_assumed boolean not null default false;

alter table road_search
  add column if not exists surface_class text not null default 'unknown'
    check (surface_class in ('paved', 'mostly_paved', 'mixed', 'unpaved', 'unknown')),
  add column if not exists paved_share double precision not null default 0 check (paved_share between 0 and 1),
  add column if not exists unpaved_share double precision not null default 0 check (unpaved_share between 0 and 1),
  add column if not exists unknown_share double precision not null default 1 check (unknown_share between 0 and 1),
  add column if not exists surface_assumed boolean not null default false;

create index if not exists road_search_surface_idx on road_search (surface_class);
