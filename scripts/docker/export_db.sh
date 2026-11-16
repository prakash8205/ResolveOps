#!/bin/zsh
# Snapshot the local demo database (mock ADO data, synced bugs, knowledge base with embeddings, users, approvals)
# into data/docker/initdb/ so the Postgres container starts with exactly the same data. Git-ignored (data/).
#   scripts/docker/export_db.sh
set -eu
ROOT="${0:A:h:h:h}"
OUT="$ROOT/data/docker/initdb"
mkdir -p "$OUT"
export PATH="/opt/homebrew/opt/postgresql@17/bin:$PATH"
{
  echo "create extension if not exists vector;"
  pg_dump --no-owner --no-privileges --schema=resolveops --schema=ado_mock resolveops
  # inside Docker the mock reaches the API by its service name, not localhost
  echo "update ado_mock.hook_subscriptions set url = 'http://api:8000/api/v1/hooks/ado';"
} | gzip > "$OUT/10_resolveops.sql.gz"
echo "wrote $OUT/10_resolveops.sql.gz ($(du -h "$OUT/10_resolveops.sql.gz" | cut -f1))"
