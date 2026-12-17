#!/usr/bin/env bash
# Restore a dump made by backup-postgres.sh INTO A NEW DATABASE, so nothing is overwritten.
#
#   deploy/scripts/restore-postgres.sh backups/cloudcode-20261217T021700Z.dump cloudcode_restore
#
# Check the restored copy (row counts, a few recent records), then switch DATABASE_URL to it
# or rename databases during a maintenance window. See docs/runbooks/backup-restore.md.
set -euo pipefail

DUMP="${1:?usage: restore-postgres.sh <dump-file> <target-database>}"
TARGET="${2:?usage: restore-postgres.sh <dump-file> <target-database>}"
APP_USER="${APP_DB_USER:-cloudcode}"
COMPOSE=(docker compose -f docker-compose.prod.yml --env-file "${ENV_FILE:-.env.production}")

[[ -f "$DUMP" ]] || { echo "no such file: $DUMP" >&2; exit 1; }
[[ "$TARGET" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || { echo "invalid database name: $TARGET" >&2; exit 1; }

"${COMPOSE[@]}" exec -T postgres createdb -U postgres --owner "$APP_USER" "$TARGET"
"${COMPOSE[@]}" exec -T postgres pg_restore -U postgres --no-owner --role "$APP_USER" \
  --exit-on-error -d "$TARGET" < "$DUMP"
echo "restored $DUMP into database '$TARGET'"
