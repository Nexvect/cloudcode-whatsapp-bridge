#!/usr/bin/env bash
# Back up the self-hosted Postgres database (docker-compose.prod.yml, profile selfhosted-db).
#
#   deploy/scripts/backup-postgres.sh                 # writes backups/<db>-<timestamp>.dump
#   BACKUP_S3_URI=s3://my-bucket/db deploy/scripts/backup-postgres.sh   # ...and uploads it
#
# Run it from cron, e.g. every night at 02:17:
#   17 2 * * * cd /opt/cloudcode && deploy/scripts/backup-postgres.sh >> backups/backup.log 2>&1
#
# A backup you have never restored is only a hope: test restore-postgres.sh regularly.
set -euo pipefail

COMPOSE=(docker compose -f docker-compose.prod.yml --env-file "${ENV_FILE:-.env.production}")
DB_NAME="${APP_DB_NAME:-cloudcode}"
BACKUP_DIR="${BACKUP_DIR:-backups}"
KEEP_DAYS="${KEEP_DAYS:-14}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FILE="${BACKUP_DIR}/${DB_NAME}-${STAMP}.dump"

mkdir -p "$BACKUP_DIR"
umask 077 # backups contain customer data: owner-only permissions

# -Fc = custom format: compressed, and pg_restore can restore single tables from it.
"${COMPOSE[@]}" exec -T postgres pg_dump -U postgres -Fc --no-owner "$DB_NAME" > "$FILE.partial"
mv "$FILE.partial" "$FILE" # only a complete dump gets the final name
echo "backup written: $FILE ($(du -h "$FILE" | cut -f1))"

if [[ -n "${BACKUP_S3_URI:-}" ]]; then
  aws s3 cp "$FILE" "${BACKUP_S3_URI%/}/$(basename "$FILE")" --sse AES256 --only-show-errors
  echo "uploaded to ${BACKUP_S3_URI}"
fi

find "$BACKUP_DIR" -name "${DB_NAME}-*.dump" -type f -mtime "+${KEEP_DAYS}" -delete
