# Runbook: rotate keys and secrets

Rotate on a schedule (once a year), when someone with access leaves, and at once if a secret
may have leaked. Each section says what users notice.

## Encryption keys (`ENCRYPTION_KEYS`)

These encrypt stored secrets: Meta access tokens, onboarding codes, number registration PINs,
MFA secrets, and secrets inside background event payloads. `ENCRYPTION_KEYS` is a
comma-separated list, **newest first**. The first key encrypts; every key in the list can
decrypt. Users notice nothing.

1. Make a new key:
   `docker compose ... run --rm api python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
2. Put it **in front** of the old one in `.env.production`:
   `ENCRYPTION_KEYS=<new>,<old>`. Restart: `make prod-up`.
3. Re-encrypt everything with the new key:
   `docker compose ... run --rm api python -m app.cli rotate-encryption-keys`.
   It prints how many values it re-encrypted in each place. It is safe to run twice.
4. Check: the console shows connections as active, and a test login with MFA works.
5. Remove the old key: `ENCRYPTION_KEYS=<new>`, then `make prod-up`.
6. Keep the old key in the password manager until the oldest backup that used it has expired:
   restoring such a backup needs it.

If step 3 fails halfway, run it again: values already on the new key are simply rewritten.

## Login token secrets

| Secret | Effect of changing it |
|---|---|
| `AUTH_ACCESS_TOKEN_SECRET` | Every access token stops working; browsers refresh silently within seconds. |
| `AUTH_REFRESH_TOKEN_PEPPER` | Every session ends; everyone must log in again. Use after a suspected breach. |

Generate with `openssl rand -base64 48`, change `.env.production`, `make prod-up`.

## Meta App Secret and webhook verify token

The App Secret signs webhooks. Reset it in the Meta App Dashboard (Settings → Basic), update
`META_APP_SECRET` and restart **at once**: until you do, webhooks fail signature checks. Meta
retries failed webhooks for a while, so a short gap loses nothing. Rotate the verify token by
changing `META_WEBHOOK_VERIFY_TOKEN` first, then the same value in Meta's webhook settings.

## Other secrets

- `METRICS_TOKEN`: change it here and in Prometheus's scrape config at the same time.
- `SMTP_PASSWORD`, storage keys, database password: change at the provider, then here, then
  `make prod-up`.

Never commit a secret. Write down in the team's password manager what was rotated and when.
