#!/usr/bin/env bash
# Dump the Postgres database to backups/askowl-YYYY-MM-DD_HHMM.sql.gz and keep 14 days.
# Restore:  gunzip -c backups/FILE.sql.gz | docker compose -f docker-compose.prod.yml --env-file deploy/.env exec -T db psql -U askowl askowl
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
FILE="backups/askowl-$(date +%F_%H%M).sql.gz"
docker compose -f docker-compose.prod.yml --env-file deploy/.env exec -T db pg_dump -U askowl askowl | gzip > "$FILE"
find backups -name 'askowl-*.sql.gz' -mtime +14 -delete
echo "$(date '+%F %T') backup saved: $FILE ($(du -h "$FILE" | cut -f1))"
