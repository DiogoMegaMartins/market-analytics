# Sprint 4.4.1 — Automated Thesis Monitoring Foundation

**Status:** DESIGN BASELINE — implementation must follow the staged rollout below.  
**Tracking:** GitHub issue #75  
**Scope:** durable execution and in-app alert delivery; no external notification provider is enabled by default.

## Current baseline

Sprint 4.4.0 provides deterministic, explicitly triggered thesis monitoring. It persists alerts and append-only status events, but it does not provide a scheduler, background worker, automatic execution after metric ingestion, delivery retries, or delivery observability. The existing monitor endpoint remains the source of truth for alert detection.

The repository currently has no dedicated task-queue implementation or notification outbox. Redis is present as a configured service URL, but configuration alone is not evidence of a running worker or delivery guarantee. This increment must not introduce an implicit dependency on Redis or claim at-least-once delivery until durable queue semantics are implemented and tested.

## Architecture decisions

### 1. Keep detection deterministic and human-governed
- Reuse the existing thesis-monitoring service and its point-in-time metric selection rules.
- A scheduled or ingestion-triggered task may request a monitoring run; it must not modify thesis status, assumptions, investment decisions, or valuation snapshots.
- Preserve the existing alert uniqueness/idempotency contract.
- A monitoring task must be scoped to one company/thesis and re-check ownership/tenant boundaries at execution time.
- Do not create alerts from missing, incompatible, non-finite, or uncalculated metric results.

### 2. Persist work before acknowledging it
Introduce a database-backed work/outbox record in a later implementation slice. The record should include stable task identity and type; tenant/company and optional thesis identifiers; identifier-only bounded payload; state, attempt count, next-attempt timestamp, lease/claim metadata; timestamps; and a bounded error classification.

Enqueueing must commit in the same transaction as the event that requires follow-up wherever that event is owned by this application. If a safe shared transaction is not possible, document the weaker guarantee rather than silently dropping work.

### 3. Worker execution and recovery
- Claim work atomically using PostgreSQL row locking with SKIP LOCKED.
- Commit the claim before performing work; do not hold a database transaction open while calling external systems.
- Make handlers idempotent and safe to replay after process termination.
- Use bounded exponential backoff with jitter, a maximum attempt count, and a terminal/dead-letter state.
- Reclaim expired leases after crashes.
- Keep task payloads and error messages free of secrets and avoid logging full user-provided content.

### 4. In-app alert delivery first
The first delivery target is the authenticated in-app alert list already backed by thesis alert records. Do not add email, SMS, chat, or webhook delivery in this phase.

If a separate delivery receipt is needed, model it as an append-only or state-transition record keyed by alert and recipient. Never duplicate the underlying alert merely because delivery was retried. External channels require a separate explicit configuration, provider security review, secret management, opt-in, and delivery tests.

### 5. Scheduling strategy
Start with a single configurable polling worker process that reads due work from PostgreSQL. Do not add a second scheduler technology until operational requirements justify it. The worker must be independently deployable and disabled unless explicitly enabled by deployment configuration.

Monitoring after metric ingestion should enqueue work only after a successful, committed metric run. Periodic sweeps should be bounded, tenant-safe, and use stable deduplication keys. Avoid a full-company scan on every poll.

### 6. Operational visibility
Expose bounded-cardinality counters and gauges for queued, running, completed, retrying, and dead-letter work; task execution duration and failures by task type/reason; expired leases and retry counts.

Do not use thesis IDs, company IDs, user IDs, or alert IDs as metric labels. Add structured logs with correlation/task IDs and redacted error classifications.

## Delivery sequence
1. Schema and contracts: database migration, SQLAlchemy model, constraints/indexes, task state machine, and migration upgrade/downgrade tests.
2. Queue service: transactional enqueue, atomic claim, lease expiry/reclaim, retry/backoff, and idempotent completion.
3. Monitoring handler: invoke the existing monitoring domain service from a task; enforce company scope and committed metric-run provenance.
4. Triggers: enqueue after successful metric persistence and add a bounded periodic sweep; keep the worker disabled by default.
5. In-app delivery and operations: alert receipts if required, operational metrics, structured logs, runbook, and recovery procedure.

Each slice must have PostgreSQL integration tests for concurrency, duplicate enqueue, process-crash recovery, lease expiry, retry exhaustion, and tenant isolation. The test suite must use disposable databases only.

## Safety and acceptance gates
- No production database migrations or deployment as part of this work.
- No real credentials or external notification secrets in code, fixtures, logs, or CI output.
- No automatic investment recommendation, thesis invalidation, assumption rewrite, or valuation update.
- CI must pass the complete migration upgrade/downgrade checks, backend unit and PostgreSQL integration tests, authenticated acceptance, frontend checks, browser E2E, and applicable container scans.
- Do not merge while any required check is pending or failing.
- Repository branch policy currently exposes main but no develop branch. Until develop is created and protected, this PR targets main rather than creating an undocumented integration branch.

## Explicit non-goals
- Market-price monitoring or real-time market feeds.
- Email, SMS, push, chat, or webhook notifications.
- Automatic changes to investment theses or portfolio decisions.
- Claims of exactly-once execution. The target is durable at-least-once task processing with idempotent handlers.