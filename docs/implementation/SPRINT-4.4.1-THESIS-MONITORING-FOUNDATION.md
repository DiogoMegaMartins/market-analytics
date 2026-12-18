# Sprint 4.4.1 — Automated Thesis Monitoring Foundation

**Status:** PARTIALLY IMPLEMENTED — durable queue, standalone worker, lease renewal, retries, automatic enqueue, queue metrics, idempotent per-recipient in-app alert receipts, and bounded tenant-scoped periodic reconciliation are implemented. Production deployment and external notification channels remain pending.  
**Tracking:** GitHub issue #75  
**Scope:** durable execution and in-app alert delivery; no external notification provider is enabled by default.

## Implemented

- Alembic revisions `0026_thesis_monitoring_jobs`, `0027_monitoring_audit_actor` and `0028_thesis_alert_notifications`.
- Tenant-scoped PostgreSQL jobs with company, thesis and immutable thesis-version references.
- Idempotent enqueue, atomic concurrent claim using `FOR UPDATE SKIP LOCKED`, lease expiry/reclaim, bounded attempts, exponential backoff with jitter, and sanitized error codes.
- Standalone worker with independent claim, handler and completion/failure transactions; lease heartbeat; graceful SIGINT/SIGTERM handling.
- Deterministic monitoring handler that creates idempotent thesis alerts and append-only audit events. System-generated events use a null actor; alerts require human review and never invalidate a thesis automatically.
- Per-recipient in-app alert receipts with a unique `(alert_id, recipient_user_id)` key. New alerts from both the worker and on-demand API create receipts in the same transaction for the active thesis owner and active company Admins.
- Authenticated in-app inbox endpoints list only the current user's receipts within the requested company and allow idempotent read acknowledgement. `SENT` means persisted and available in-app; no external provider is contacted.
- Automatic enqueue for active theses/current versions after annual metric persistence, in the same PostgreSQL transaction as the `FinancialMetricRun`.
- Bounded reconciliation command scoped to one explicitly supplied company, optionally pinned to a metric run, limited to 1–500 active theses/current versions, and using the producer's exact idempotency key. It repairs missing enqueues without global tenant scans or replaying older thesis versions.
- Opt-in local Compose service under the `monitoring` profile. The default Compose stack does not start the worker.
- Prometheus queue metrics for state counts, oldest ready-job age, expired leases and database availability, using bounded labels and read-only PostgreSQL aggregates.
- PostgreSQL concurrency/recovery tests, worker tests, and CI validation. The merged Compose-profile PR also passed frontend build, browser E2E, backend quality, PostgreSQL, authenticated acceptance, and container-image verification. Security scans passed before merge.

## Runtime and operational boundaries

The worker is invoked with:

```bash
python -m app.services.monitoring.worker
```

Run the reconciliation command periodically from an external scheduler, once per company:

```bash
python -m app.services.monitoring.reconcile --company-id <COMPANY_UUID> --limit 100
```

An optional `--metric-run-id` pins the operation to a specific run. The command does not enumerate companies; the scheduler must supply the tenant ID. Each invocation commits one bounded company batch. When `next_after_thesis_id` is returned, pass it as `--after-thesis-id` on the next invocation and continue until the cursor is null.

For local Compose integration:

```bash
docker compose --profile monitoring -f docker-compose.app.yml up --build -d
docker compose -f docker-compose.app.yml logs --tail=100 monitoring-worker
```

The worker is deliberately not started by the API lifespan. Without a separately running worker, jobs remain queued; the API does not process them in the background. The Compose profile is local/pre-production packaging only and does not constitute a production deployment.

The worker and on-demand monitoring path persist in-app receipts alongside new alerts. The active thesis owner and active company `ADMIN` members receive them. The inbox is scoped to the authenticated recipient and company. No email, SMS, push, chat, or webhook notifications are sent. Queue metrics expose aggregate state counts, oldest ready-job age, expired leases and database availability; they do not expose per-tenant identifiers or worker execution duration.

## Remaining work

1. **Production worker deployment:** identify the actual hosting/orchestration provider, configure a separately supervised process with the same backend image and database/secret configuration, and validate health, restart, shutdown and recovery behaviour. No production deployment has been performed.
2. **External channels:** only in a separate explicitly configured phase, with provider review, opt-in, managed secrets, retry policy and delivery tests.

## Safety and acceptance gates

- No production database migrations or deployment as part of this implementation work.
- No real credentials or external notification secrets in code, fixtures, logs or CI output.
- No automatic investment recommendation, thesis invalidation, assumption rewrite or valuation update.
- PostgreSQL tests must cover concurrency, duplicate enqueue, process-crash recovery, lease expiry, retry exhaustion and tenant isolation.
- CI must pass migration upgrade/downgrade checks, backend unit and PostgreSQL integration tests, authenticated acceptance, frontend checks, browser E2E and applicable container scans.
- Do not merge while any required check is pending or failing.
- The `develop` integration branch was established from the validated `main` line on 2026-12-11. Feature PRs for this increment target `develop`; promotion to `main` follows only after all required checks pass.

## Explicit non-goals

- Market-price monitoring or real-time market feeds.
- External notifications enabled by default.
- Automatic changes to investment theses or portfolio decisions.
- Claims of exactly-once execution. The target is durable at-least-once task processing with idempotent handlers.


## Notification outbox hardening (revision 0029)

- Added a separate tenant-scoped `thesis_notification_outbox` with per-alert/per-recipient idempotency, bounded attempts, leases, retry scheduling and terminal failure state.
- Alert creation now enqueues delivery intents in the same transaction as the alert, instead of marking inbox receipts as delivered immediately.
- The standalone worker drains the outbox independently from monitoring jobs. Delivery rechecks active membership and thesis ownership/admin eligibility, writes the in-app inbox receipt and marks the outbox item SENT atomically.
- Transient failures are retried with bounded exponential backoff and jitter; expired PROCESSING leases can be reclaimed. Authorization loss is terminal and does not expose alert content.
- Prometheus exposes fixed-cardinality outbox state, oldest-ready age and expired-lease metrics. No tenant/user identifiers are emitted.
- External email/SMS/push providers remain intentionally unsupported and disabled. SENT means delivered to the internal inbox only.
- Added PostgreSQL coverage for enqueue idempotency, role/tenant scoping, retry and delivery, plus worker dispatch.


## Periodic reconciliation and operations handoff

- Extended the tenant-scoped reconciliation CLI with `--all-pages`, a hard per-page limit (1–500), and a hard invocation cap (1–1000 pages).
- Each page commits independently and the CLI pins the selected metric run across all pages, so a new ingestion during a long scan cannot mix run IDs.
- The JSON result reports completion and the next thesis cursor. An external scheduler must persist the cursor per company and resume with the same metric-run ID when the page cap is reached.
- Added a Kubernetes example for one worker Deployment and one per-company CronJob. Both are deliberately disabled by default (`replicas: 0`, `suspend: true)); image, company ID and runtime Secret must be supplied by an operator.
- No production resources were applied, no production database was migrated, and no worker or scheduler was activated.
