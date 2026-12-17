# Runbook: Postgres backup and restore

Applies to the self-hosted Postgres profile. A managed database (RDS) has its own automated
backups and point-in-time recovery. Use those instead.

## Take a backup now

```bash
cd /opt/cloudcode
deploy/scripts/backup-postgres.sh        # → backups/cloudcode-<UTC timestamp>.dump
```

## Restore (into a new database: nothing is overwritten)

```bash
deploy/scripts/restore-postgres.sh backups/cloudcode-20261217T021700Z.dump cloudcode_restore
```

Check it:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production exec postgres \
  psql -U postgres -d cloudcode_restore -c "select count(*) from organizations;" \
  -c "select version_num from alembic_version;"
```

## Switch production to the restored copy

1. Announce maintenance. Stop writers: `docker compose ... stop api worker worker-bulk beat`.
2. Rename databases in `psql -U postgres -d postgres`:
   `ALTER DATABASE cloudcode RENAME TO cloudcode_broken;`
   `ALTER DATABASE cloudcode_restore RENAME TO cloudcode;`
3. `make prod-migrate` (no-op if the dump is on the latest revision), then `make prod-up`.
4. Check `/health/ready` and a few recent records. Keep `cloudcode_broken` until you are sure.

## Rehearsal (monthly)

Restore the latest backup into a scratch database, run the checks above, write down how long it
took, and drop the scratch database. An untested backup is not a backup.
