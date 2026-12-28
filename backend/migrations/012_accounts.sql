-- Accounts v1 (A03): Google sign-in users, their server sessions and their saved roads.
-- Additive only: the version already serving never reads these tables.

create table if not exists users(
  id uuid primary key default gen_random_uuid(),
  google_sub text not null unique,            -- Google's stable account id; never key on email
  email text not null,
  name text,
  picture text,
  created_at timestamptz not null default now(),
  last_login_at timestamptz not null default now()
);

-- One row per signed-in browser. The cookie carries a random token; only its keyed hash
-- (HMAC-SHA256 with SESSION_SECRET) is stored, so a database read can't be replayed as a login.
create table if not exists user_sessions(
  token_hash text primary key,
  user_id uuid not null references users(id) on delete cascade,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null
);
create index if not exists user_sessions_user_idx on user_sessions(user_id);
create index if not exists user_sessions_expires_idx on user_sessions(expires_at);

create table if not exists saved_roads(
  user_id uuid not null references users(id) on delete cascade,
  road_id text not null check (length(road_id) between 1 and 200),
  name text,
  subtitle text,
  center double precision[] check (center is null or cardinality(center) = 2),  -- as the app sends it
  saved_at timestamptz not null default now(),
  primary key (user_id, road_id)
);
create index if not exists saved_roads_recent_idx on saved_roads(user_id, saved_at desc);
