# Thesis monitoring operations runbook

## Scope and safety

This runbook describes the standalone thesis-monitoring worker and the bounded reconciliation command. It is hosting-neutral: it does not provision infrastructure, apply database migrations, or authorize a production deployment.

The worker evaluates persisted thesis assumptions and creates auditable monitoring events/alerts. A threshold breach or material change is a review signal only; it must not automatically change a thesis, assumption, decision, or valuation.

Current delivery is **in-app only**. Email, SMS, push, and webhook delivery are not configured by this implementation and must remain disabled unless a separately reviewed provider integration is added.

## Components

- Queue: PostgreSQL-backed, idempotent jobs with leases and bounded retries.
- Producer: a compatible persisted metric run enqueues monitoring work.
- Worker: `python -m app.services.monitoring.worker`, run as a separate supervised process. It is intentionally not started by the API lifespan.
- Reconciliation: `python -m app.services.monitoring.reconcile`, a bounded, company-scoped one-shot command intended to be invoked by an external scheduler.
- In-app inbox: authenticated endpoints; recipient eligibility is restricted to active company owners/admins.

## Configuration

The worker requires the same application database configuration as the API. Do not put credentials in command-line arguments, logs, source control, or this document. Inject secrets through the hosting platform's secret manager or protected environment configuration.

Supported worker settings:

| Variable | Default | Meaning |
|---|---:|---|
| `THESIS_MONITORING_WORKER_ID` | hostname/process/unique suffix | Identifies this worker instance; generated automatically if omitted. |
| `THESIS_MONITORING_POLL_SECONDS` | `2` | Delay between empty-queue polls; must be positive. |
| `THESIS_MONITORING_LEASE_SECONDS` | `300` | Job lease duration; must be at least one second. |
| `LOG_LEVEL` | `INFO` | Process logging level. |

Run one or more worker instances under a process supervisor. The queue's row locking and lease ownership coordinate concurrent workers. Use a unique worker ID per instance. The process handles SIGINT/SIGTERM for graceful shutdown; the supervisor should restart unexpected exits with bounded restart backoff.

## Starting and stopping

Run the worker from the backend application environment after the database is reachable and the schema has already been migrated by the normal release process:

```bash
python -m app.services.monitoring.worker
```

For the repository's local Compose integration profile only:

```bash
docker compose -f docker-compose.app.yml --profile monitoring up -d monitoring-worker
docker compose -f docker-compose.app.yml --profile monitoring logs --tail=100 monitoring-worker
docker compose -f docker-compose.app.yml --profile monitoring stop monitoring-worker
```

The Compose profile is a local integration convenience, not a production hosting recommendation. Do not expose the worker as a public service. Do not run `alembic upgrade` from the worker process.

## Periodic reconciliation

The reconciliation command is one-shot and bounded. Schedule it outside the API and worker processes using the hosting platform's scheduler. Run it once per company that is in scope; never run an unscoped cross-tenant sweep.

Example:

```bash
python -m app.services.monitoring.reconcile --company-id <COMPANY_UUID> --limit 100
```

For larger companies, use keyset pagination: retain the last `thesis_id` returned by the command and pass it as `--after-thesis-id` on the next invocation. Continue until the batch reports no further work. Keep each batch bounded (the command accepts limits from 1 to 500) and record the company, execution time, batch size, cursor, and outcome in the scheduler's operational logs. The command accepts `--metric-run-id` when reconciliation must be scoped to a specific metric run.

Use the same stable company scope and idempotency semantics on retries. A failed scheduler invocation can be repeated; do not broaden the company scope to compensate for a failed batch. Avoid overlapping reconciliation schedules for the same company unless the scheduler deliberately coordinates them.

## Monitoring and incident response

- Observe worker process health, restart count, queue depth/age, expired leases, retry/dead-letter counts, and the application's database availability metrics.
- Alert on sustained worker unavailability, growing ready-job age, repeated lease expiry, and dead-letter growth.
- Keep logs free of credentials, session tokens, and unnecessary tenant financial data. Use job identifiers and safe error codes for correlation.
- If the database is unavailable, restore database connectivity first. Do not manually edit queue rows to force progress.
- If a job repeatedly fails, inspect the safe error code and application logs, fix the underlying cause, then use the established retry/reconciliation path. Preserve audit records.
- If a worker loses its lease, it must not finalize work owned by another worker. The handler is designed for safe replay; verify queue state and logs before intervening.
- For suspected duplicate or cross-tenant notifications, stop the affected worker process, preserve logs and database evidence, and investigate authorization/idempotency before restarting.

## Release and recovery checklist

1. Confirm the application release and database migration revision are compatible.
2. Confirm database backups and a tested restore procedure exist in the target environment.
3. Inject database credentials and application secrets through the platform's secret manager.
4. Start the worker as a separately supervised process; keep the API lifecycle independent.
5. Verify the worker starts, claims a disposable test job, completes it, and exits cleanly on SIGTERM in a non-production environment.
6. Verify in-app inbox access as an authorized owner/admin and verify another tenant cannot read the notification.
7. Run a bounded reconciliation for a test company and confirm a repeat is idempotent.
8. Record the tested commit, database version, migration revision, supervisor configuration, alert thresholds, backup/restore result, and rollback procedure.

## Current limitations

- This repository does not select or configure a production process supervisor or hosting scheduler.
- No production worker has been deployed or enabled by this runbook.
- No production migration or database operation is authorized by this document.
- External notification providers and delivery channels are not implemented/configured.
- Reconciliation is a one-shot command; periodic execution depends on a separately configured scheduler.
