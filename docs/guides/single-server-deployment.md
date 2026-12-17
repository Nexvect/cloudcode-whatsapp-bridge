# Single-server deployment (EC2)

Everything (Caddy, API, workers, beat, Redis, optionally Postgres) runs on one VM with
`docker-compose.prod.yml`. This is the cheapest setup that is still safe. Move pieces out
(managed Postgres first) when load or risk demands it.

## 1. Server

- **Instance:** ARM (Graviton) such as `t4g.medium`/`t4g.large`. The images build for `arm64`.
- **Disk:** gp3, encrypted, size for Postgres data + backups + Docker images (start ~40 GB).
- **Network:** a public subnet with an Elastic IP. **No NAT Gateway** is needed, because the
  instance reaches the internet directly.
- **Security group (inbound):** 80 and 443 from anywhere (Caddy). 22 only from your IP, or
  better none: use SSM Session Manager. Never open 5432/6379/8000.
- **IAM role:** only what it needs (e.g. `s3:PutObject` on the backup bucket, SSM core).
- **Billing safety:** create an AWS Budget with an email alert before launching anything.

## 2. Install

```bash
# Amazon Linux 2023 / Ubuntu: install Docker Engine + compose plugin per Docker's docs, then:
sudo mkdir -p /opt/cloudcode && sudo chown "$USER" /opt/cloudcode
git clone <repo-url> /opt/cloudcode && cd /opt/cloudcode
cp .env.production.example .env.production && chmod 600 .env.production
# edit: SITE_ADDRESS, ACME_EMAIL, DATABASE_URL, passwords (openssl rand -base64 32), META_*
```

Point the domain's DNS `A` record at the Elastic IP **before** starting Caddy, so it can get a
certificate.

## 3. Start

```bash
# Postgres on this server:  add --profile selfhosted-db to every command
docker compose -f docker-compose.prod.yml --env-file .env.production --profile selfhosted-db up -d postgres redis
make prod-build
make prod-migrate
docker compose -f docker-compose.prod.yml --env-file .env.production --profile selfhosted-db up -d
curl -fsS https://<your-domain>/health/ready
```

## 4. Release a new version

```bash
git pull && make prod-build && make prod-migrate && make prod-up
```

Migrations must be backward compatible with the running code (expand → migrate → contract),
because old containers keep serving while the new ones start.

## 5. Backups

Self-hosted Postgres means **you** own backups. Configure
[`backup-postgres.sh`](../../deploy/scripts/backup-postgres.sh) in cron with `BACKUP_S3_URI`
pointing to an S3 bucket with versioning + a lifecycle rule. Also enable EBS snapshots
(Data Lifecycle Manager). Rehearse a restore: [runbook](../runbooks/backup-restore.md).

## 6. Memory budget (4 GB instance, approximate)

| Service | Limit |
| --- | --- |
| postgres | 1.5 GB |
| api | 768 MB |
| worker | 768 MB |
| worker-bulk | 512 MB |
| redis | 384 MB |
| beat | 256 MB |
| caddy | 128 MB |

Adjust `mem_limit` in `docker-compose.prod.yml` to your instance size. Limits stop one runaway
process from making the kernel kill Postgres.
