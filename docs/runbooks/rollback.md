# Runbook: roll back a release

Releases on the single server are `git pull && make prod-build && make prod-migrate &&
make prod-up` (see the [deployment guide](../guides/single-server-deployment.md)). Rolling back
means running the previous code again. The database usually stays as it is.

## Before every release (so a rollback is possible)

1. Tag the images you are about to replace:
   `docker tag cloudcode-backend:latest cloudcode-backend:previous` and the same for
   `cloudcode-edge`.
2. Take a backup: `make backup` (self-hosted Postgres) or a manual RDS snapshot.
3. Note the current commit: `git rev-parse HEAD`.

## Roll back the code

```bash
cd /opt/cloudcode
IMAGE_TAG=previous docker compose -f docker-compose.prod.yml --env-file .env.production up -d
curl -fsS https://<domain>/health/ready
```

If the `previous` images are gone, rebuild them from the noted commit:
`git checkout <commit> && make prod-build && make prod-up`, then `git checkout main` again.

## Migrations

Migrations are written expand → migrate → contract, so the previous code keeps working with
the newer schema. **Do not run `alembic downgrade` in production** as a first response: it can
drop columns that already hold new data.

Only when the new schema itself is the problem:

1. Stop writers: `docker compose ... stop api worker worker-bulk beat`.
2. Take a backup.
3. `docker compose ... run --rm migrate alembic downgrade <previous revision>`.
4. Start the previous images (above).

If a migration damaged data, restore the backup into a new database and switch to it:
[backup and restore](backup-restore.md).

## After a rollback

- Check the console: outbox and webhook backlogs should drain.
- Messages held by a pause stay held until you resume it.
- Write down what went wrong before releasing again.
