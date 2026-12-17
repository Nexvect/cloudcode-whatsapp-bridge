# Receiving Meta webhooks during local development

Meta sends webhooks only to a **public HTTPS URL**. Your laptop has none, so a tunnel forwards a
public URL to `localhost:8000`.

```
Meta servers ──HTTPS──▶ https://random-name.trycloudflare.com ──tunnel──▶ localhost:8000
```

## Option A: Cloudflare Tunnel (free, no account needed for quick tunnels)

```bash
cloudflared tunnel --url http://localhost:8000
# prints https://<random>.trycloudflare.com
```

## Option B: ngrok

```bash
ngrok http 8000
```

## Then

1. In the Meta App Dashboard → WhatsApp → Configuration, set the callback URL to
   `https://<tunnel-host>/api/v1/webhooks/meta` (the endpoint arrives in a later work package) and
   the verify token to your `META_WEBHOOK_VERIFY_TOKEN`.
2. Use a **separate Meta test app** for development, never the production app's secret.
3. Quick tunnels get a new URL each run. Update the dashboard, or use a named tunnel.

## Safety

- The tunnel exposes your local API to the internet while it runs. Stop it when done.
- Webhook signature checking (`X-Hub-Signature-256`, HMAC with the app secret) must stay on
  in development too. Do not add a "skip verification" flag.
