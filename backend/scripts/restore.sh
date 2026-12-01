#!/usr/bin/env bash
# Restore a dump made by backup.sh into an EMPTY database, after verifying its checksum.
#
#   scripts/restore.sh <dump-file> <target-postgres-url>
#
# Prepare the target first with scripts/bootstrap_db.sh (creates the qs_owner / qs_app roles, extensions and schema
# grants), then restore as qs_owner. Owners, grants, RLS policies and the immutability triggers are restored as in
# the source (triggers are created after the data loads). The target must contain no tables: restoring over live
# data is refused. Afterwards run `alembic upgrade head` (a no-op when the dump is at the latest migration).
set -euo pipefail

dump="${1:?dump file required}"
url="${2:?target postgres url required}"
url="${url/postgresql+psycopg:/postgresql:}"

( cd "$(dirname "$dump")" && sha256sum --check --status "$(basename "$dump").sha256" ) \
  || { echo "Checksum mismatch or missing .sha256 for $dump — refusing to restore." >&2; exit 1; }

tables="$(psql "$url" -At -c "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")"
if [ "$tables" != "0" ]; then
  echo "Target database is not empty ($tables tables) — refusing to restore over existing data." >&2
  exit 1
fi

# Extensions (and their comments) belong to the database superuser and are created by bootstrap_db.sh; skip them.
list="$(mktemp)"
trap 'rm -f "$list"' EXIT
pg_restore --list "$dump" | grep -v -E ' EXTENSION | COMMENT - EXTENSION ' > "$list"
pg_restore --exit-on-error --use-list="$list" --dbname="$url" "$dump"
echo "Restored $dump. Migration version: $(psql "$url" -At -c 'SELECT version_num FROM alembic_version')"
