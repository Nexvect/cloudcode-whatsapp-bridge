# Launch checklist

The roadmap's exit rule for Phase 10: every item of the spec's launch checklist (section 28)
passes or has a formally accepted exception. The spec is not in this repository, so this list
is built from the roadmap and the work done; the owner should match it against section 28 and
sign it off.

Legend: ✅ done and checked · 🟡 done in code, still to check on staging · ⬜ owner or
staging work, not started.

## Product and Meta

- ⬜ Meta App Review approved for the permissions we use; Tech Provider status confirmed.
- ⬜ Embedded Signup tested with a real business account and a real number.
- ⬜ Instructions for customers who keep using the WhatsApp Business app on the same number
  (Coexistence).
- ⬜ User acceptance testing with representative users of each role (admin, manager, agent,
  platform staff), with the results written down.

## Security

- ✅ Every API route's access rule listed and tested (`docs/security/route-inventory.md`).
- ✅ Secret scanning, dependency audits and image scans in CI.
- ✅ ASVS level 2 self-review: `docs/security/asvs-l2.md` (three chapters "Partly", with the
  gaps named).
- ⬜ External penetration test, or a written decision to launch without one.
- ⬜ Decide whether MFA is required for staff and admins.

## Reliability

- ✅ Webhook burst measured locally (1,000 requests, all 200, p99 about 100 ms).
- ⬜ The same burst, plus inbox concurrency and a 50,000-recipient bulk run, on staging.
- 🟡 Resilience drills: `docs/runbooks/resilience-drills.md` (key rotation tested
  automatically; the rest need staging).
- 🟡 Backups: script and restore runbook exist; a timed restore on staging is still to do.
- 🟡 Alerts: rules in `deploy/prometheus/alerts.yml`; routing to a person (email, phone) still
  to set up and test.

## Operations

- ✅ Runbooks: incident, rollback, key rotation, organization offboarding, backup and restore,
  drills (`docs/runbooks/`).
- ✅ Kill switches for the platform, an organization and a number; organization suspend and
  archive.
- ⬜ Who is on call, and how they are reached.
- ⬜ Data retention periods and deletion on request (owner and legal decision).
- ⬜ Production secrets generated and stored in a password manager; `.env.production` filled.
