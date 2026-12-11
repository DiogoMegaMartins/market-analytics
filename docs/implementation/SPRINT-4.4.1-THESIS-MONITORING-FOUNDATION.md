# Sprint 4.4.1 — Automated Thesis Monitoring Foundation

**Status:** PARTIALLY IMPLEMENTED — durable queue, standalone worker, lease renewal, retries, automatic enqueue, queue metrics, and idempotent per-recipient in-app alert receipts are implemented. Production deployment, periodic reconciliation sweep, and external notification channels remain pending.  
**Tracking:** GitHub issue #75  
**Scope:** durable execution and in-app alert delivery; no external notification provider is enabled by default.

## Implemented

- Alembic revisions `0026_thesis_monitoring_jobs` and `0027_monitoring_audit_actor`.
- Tenant-scoped PostgreSQL jobs with company, thesis and immutable thesis-version references.
- Idempotent enqueue, atomic concurrent claim using `FOR UPDATE SKIP LOCKED`, lease expiry/reclaim, bounded attempts, exponential backoff with jitter, and sanitized error codes.
- Standalone worker with independent claim, handler and completion/failure transactions; lease heartbeat; graceful SIGINT/SIGTERM handling.
- Deterministic monitoring handler that creates idempotent thesis alerts and append-only audit events. System-generated events use a null actor; alerts require human review and never invalidate a thesis automatically.
- Alembic revision `0028_thesis_alert_notifications` adds tenant-scoped, per-recipient delivery receipts with a unique `(alert_id, recipient_user_id)` key. New alerts from both the worker and on-demand API create receipts in the same transaction for active company Analysts/Admins.
- Authenticated in-app inbox endpoints list only the current user's receipts within the requested company and allow idempotent read acknowledgement. `SENT` means persisted and available in-app; no external provider is contacted.
- Automatic enqueue for active theses/current versions after successful annual metric persistence, in the same PostgreSQL transaction as the `FinancialMetricRun`.
- Opt-in local Compose service under the `monitoring` profile. The default Compose stack does not start the worker.
- PostgreSQL concurrency/recovery tests, worker tests, and CI validation. The merged Compose-profile PR also passed frontend build, browser E2E, backend quality, PostgreSQL, authenticated acceptance, and container-image verification. Security scans passed before merge.

## Runtime and operational boundaries

The worker is invoked with:

```bash
python -m app.services.monitoring.worker
```

For local Compose integration:

```bash
docker compose --profile monitoring -f docker-compose.app.yml up --build -d
docker compose -f docker-compose.app.yml logs --tail=100 monitoring-worker
```

The worker is deliberately not started by the API lifespan. Without a separately running worker, jobs remain queued; the API does not process them in the background. The Compose profile is local/pre-production packaging only and does not constitute a production deployment.

The worker and on-demand monitoring path persist in-app receipts alongside new alerts. Only active `ANALYST` and `ADMIN` company members receive them. The inbox is scoped to the authenticated recipient and company. No email, SMS, push, chat, or webhook notifications are sent. Existing API metrics are process-local and do not yet expose queue depth, retries, dead-letter counts, lease expiry, or worker execution duration.

## Remaining work

1. **Periodic reconciliation:** add a bounded, tenant-safe sweep that can enqueue missing monitoring work using stable idempotency keys, without scanning every company on each poll or reprocessing stale/incompatible metric runs.
2. **Queue observability:** expose bounded-cardinality gauges/counters for pending, processing, retry and dead-letter jobs; lease expiry/reclaim; handler duration and failure reason. Never use tenant, thesis, user or alert IDs as metric labels.
3. **In-app delivery state:** implemented as idempotent per-recipient receipts and an authenticated inbox. Extend only with explicit product requirements; keep the alert as the source of truth.
4. **Production worker deployment:** identify the actual hosting/orchestration provider, configure a separately supervised process with the same backend image and database/secret configuration, and validate health, restart, shutdown and recovery behaviour. No production deployment has been performed.
5. **External channels:** only in a separate explicitly configured phase, with provider review, opt-in, managed secrets, retry policy and delivery tests.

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
