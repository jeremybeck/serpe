#!/usr/bin/env bash
# Preserve the retained F0 database; initialize only the P1 smoke fixture DB.
set -euo pipefail
e2e_dir="$(cd "$(dirname "$0")" && pwd)"
compose=(docker compose -f "$e2e_dir/docker-compose.yml")
"${compose[@]}" up -d --wait
"${compose[@]}" exec -T postgis psql -U serpe -d postgres -v ON_ERROR_STOP=1 <<'SQL'
SELECT 'CREATE DATABASE serpe_smoke_p1'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'serpe_smoke_p1')\gexec
SQL
for migration in "$e2e_dir"/../../backend/migrations/[0-9][0-9][0-9]_*.sql; do
  "${compose[@]}" exec -T postgis psql -U serpe -d serpe_smoke_p1 \
    -v ON_ERROR_STOP=1 < "$migration"
done
