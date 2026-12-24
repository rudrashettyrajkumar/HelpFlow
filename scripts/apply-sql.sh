#!/usr/bin/env bash
# Idempotent SQL runner against Supabase (spec E1 Req 4 / acceptance:
# "runs clean twice"). Applies every migration in order, then optionally the
# assertion scripts.
#
# Usage:
#   SUPABASE_DB_URL="postgres://...session-pooler..." scripts/apply-sql.sh
#   SUPABASE_DB_URL=... scripts/apply-sql.sh --assert   # also run assertions
#
# ALL migrations run in ONE transaction. 002 and 005 grant the views to `anon`
# and 007 takes that away again; applied one by one, a re-run would expose
# tenant data until 007 ran, or for good if a file in between failed.
#
# Requires: psql on PATH. SUPABASE_DB_URL must be the SESSION POOLER connection
# string (the direct db host is IPv6-only on Supabase free tier).
set -euo pipefail

: "${SUPABASE_DB_URL:?set SUPABASE_DB_URL to the Supabase session-pooler connection string}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SQL_DIR="$ROOT/sql"

echo "== applying migrations =="
for file in "$SQL_DIR"/0*.sql; do
  echo "\\echo '-- $(basename "$file")'"
  # Drop each file's own begin/commit: a nested COMMIT would end our transaction.
  tr -d '\r' < "$file" | sed -E '/^(begin|commit);[[:space:]]*$/d'
done | psql -d "$SUPABASE_DB_URL" -X -q -v ON_ERROR_STOP=1 --single-transaction -f -

if [[ "${1:-}" == "--assert" ]]; then
  echo "== running assertions =="
  for file in "$SQL_DIR"/assert_*.sql; do
    psql -d "$SUPABASE_DB_URL" -X -v ON_ERROR_STOP=1 -f "$file"
  done
fi

echo "== done =="
