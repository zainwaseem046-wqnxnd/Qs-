#!/usr/bin/env bash
# Back up the database to a compressed custom-format dump with a SHA-256 checksum next to it.
#
#   scripts/backup.sh <postgres-url> <output-dir>
#
# <postgres-url> must be the schema-owner (or a read-all backup) connection, e.g. the migration URL:
#   postgresql://qs_owner:***@db.internal:5432/qs
# Never pass the URL on a shared command line in production; set it from the secret manager instead:
#   scripts/backup.sh "$QS_BACKUP_DATABASE_URL" /backups
# Copy the dump and its .sha256 to off-site storage in the SAME region (US data stays in the US, UK in the UK).
set -euo pipefail

url="${1:?postgres url required}"
out_dir="${2:?output directory required}"
url="${url/postgresql+psycopg:/postgresql:}"   # accept the SQLAlchemy form as well
mkdir -p "$out_dir"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
file="$out_dir/qs-${stamp}.dump"

pg_dump --format=custom --compress=9 --file="$file" "$url"
( cd "$out_dir" && sha256sum "$(basename "$file")" > "$(basename "$file").sha256" )
echo "Backup written: $file ($(du -h "$file" | cut -f1)), checksum: $file.sha256"
