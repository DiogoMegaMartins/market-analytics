# Beta readiness audit — 2026-12-02

## Scope and baseline

- Repository: `DiogoMegaMartins/market-analytics`
- Audited branch: `main`
- Baseline commit: `2e605819c7ae2f691ead2d8053e6ff943f7634ad` (merge of PR #56)
- This is a repository/CI evidence review, not a live production deployment assessment.

## Verified in GitHub Actions

Workflow run [#514](https://github.com/DiogoMegaMartins/market-analytics/actions/runs/46973149249) completed successfully for the baseline commit.

| Area | Evidence | Result |
|---|---|---|
| Backend quality | `backend-quality` job | Passed |
| Backend + PostgreSQL | `backend-postgres` job | 318 tests passed; no test skips reported |
| Schema migrations | PostgreSQL job | Upgraded to `0025_sec_sic_classification`, downgraded to `0018_point_in_time_contract`, then upgraded to head |
| API runtime smoke test | PostgreSQL job | `/health/live` returned alive; `/health/ready` returned database connected and schema revision `0025_sec_sic_classification` |
| Frontend | `frontend-build` job | Type-check and production build passed |
| Container image verification | `verify-container-images` job | Passed |
| Neon integration migration | `neon-integration-migrations` job | Skipped by design; workflow is manual-dispatch only |
| Image publishing | `publish-container-images` job | Skipped by design; workflow publishes on pushes to `develop` |

The CI evidence is reproducible for this commit. It does not imply a production deployment or a completed live acceptance exercise.

## Integration coverage and gaps

### Confirmed

- PostgreSQL-backed backend tests execute in CI, including tests classified as integration/PostgreSQL; the workflow explicitly fails if those tests are skipped.
- Alembic upgrade/downgrade/upgrade is exercised against PostgreSQL 16.
- API liveness/readiness is exercised against the migrated PostgreSQL database.
- Frontend TypeScript type-checking and production build are exercised.
- Portfolio performance and benchmark backend/frontend components exist in the repository. Their existence is not equivalent to a browser-level end-to-end acceptance result.

### Not yet demonstrated by the current CI run

1. **Full API + browser acceptance:** CI does not invoke `scripts/acceptance-test.sh`, start the Next.js server for an HTTP acceptance check, or execute a browser-based login-to-workspace flow.
2. **Authenticated HTTP acceptance:** the acceptance script supports optional disposable credentials, but the current CI run does not supply `MA_ACCEPTANCE_EMAIL` / `MA_ACCEPTANCE_PASSWORD`.
3. **Cross-tenant HTTP acceptance:** the script's optional foreign-company HTTP check is not run in this workflow. Backend PostgreSQL authorization tests provide lower-level coverage, but are not the same as a live authenticated HTTP acceptance request.
4. **Operations readiness:** no backup/restore drill, measured RTO/RPO, external alert-delivery test, or load test is evidenced by this run.
5. **Live SEC pipeline reconciliation:** the existing filing-backed reference report explicitly distinguishes curated regression fixtures from proof of live SEC imports. Cash flow and CAPEX reference coverage remains a documented follow-up.
6. **Neon integration environment:** its migration job was skipped because it is manual-dispatch only. No claim is made here that Neon was migrated or validated.

## Risk register

| Priority | Finding | Evidence / impact | Recommended action |
|---|---|---|---|
| P1 | No automated authenticated browser/API acceptance in CI | Build and API smoke tests can pass while cookie, CSRF, routing, or browser integration regressions remain undetected | Add a disposable, isolated acceptance environment and run the acceptance script with test-only accounts; add browser-level coverage for login and one protected workspace |
| P1 | Operational recovery and resilience are unverified | CI does not exercise backup restoration, alert delivery, or load behaviour | Schedule isolated backup/restore, alert receiver, and load-test exercises; record RTO/RPO and results |
| P2 | SEC import-to-normalized-facts reconciliation is not proven by fixtures alone | Sprint 4.0.7 documents curated FY2024 references and explicitly lists live import reconciliation as follow-up work | Run controlled imports for the reference CIKs and reconcile accession, tag, context, unit, period, and accounting scope |
| P2 | Portfolio and benchmark features lack a recorded browser-level acceptance result | Backend endpoints and workspace components are present, but this CI run only proves type-check/build plus backend tests | Add authenticated acceptance scenarios for portfolio ledger, valuation snapshots, TWR/MWR, and benchmark comparison |
| P2 | Historical acceptance documentation needs a current validation addendum | Earlier Sprint 4.3.0 report records an older local environment and migration head; current CI now reports 318 passing tests and migration head 0025 | Keep historical results intact and link this dated audit as the current CI evidence |

## Recommended next increment

Implement **automated authenticated acceptance in CI** using disposable test-only users and companies in the ephemeral PostgreSQL service. Keep credentials and fixtures isolated to the workflow, avoid Neon/production, assert login cookies and authenticated `/auth/me`, exercise one protected company-scoped endpoint, and assert a foreign-company request returns the tenant-hiding 404. Start the frontend server and verify its HTTP response in the same acceptance job. Do not weaken the existing backend integration checks.

## Exit criteria still outstanding for beta readiness

- [x] Authenticated API + frontend HTTP acceptance implemented in CI; awaiting successful workflow execution.
- [ ] Cross-tenant HTTP acceptance executed with disposable accounts.
- [ ] Portfolio/benchmark acceptance scenarios executed through the application.
- [ ] Backup and isolated restore verified with recorded RTO/RPO.
- [ ] Alert delivery verified against a configured receiver.
- [ ] Load test completed with concurrency, latency percentiles, error rate, and database-pool utilization recorded.
- [ ] Live SEC imports reconciled against filing-backed references, including documented treatment of cash flow and CAPEX.

## Conclusion

The repository has a healthy automated engineering baseline on the audited commit: backend quality, PostgreSQL tests, migration round-trip, API health/readiness, frontend type-check/build, and container-image verification all passed. It is **not yet justified to label the platform beta-ready** because authenticated end-to-end acceptance and operational recovery/resilience exercises remain unverified. The next step should close the P1 acceptance gap before expanding product scope.


---

## Operational evidence addendum — 2026-12-18

This addendum supersedes earlier gap statements where newer CI evidence exists. The original 2026-12-02 audit remains intact as a historical snapshot.

### Current engineering and acceptance evidence

- PR #105 refreshed `docs/testing/acceptance-testing.md` to document the authenticated Playwright browser journey already present in CI.
- The source PR's CI and Security checks passed. The authenticated API acceptance, authenticated browser E2E, general browser E2E, backend/PostgreSQL and container verification jobs all passed in CI run #726 for the then-current main baseline.
- PR #106 added `docs/operations/postgresql-backup-restore-drill.md` and made that drill run when its evidence guide changes.
- PR #107 added a hard-bounded authenticated API load probe, loopback/test-environment guards, and corrected the ambiguous Playwright exact-text assertions. Its CI and Security checks passed before merge to `develop`.
- Post-merge CI for the latest `develop` revision is being rechecked; see the linked Actions run before treating the branch promotion as complete.

### Backup/restore drill evidence

The PostgreSQL 16.16 disposable CI drill passed in workflow run [#10](https://github.com/DiogoMegaMartins/market-analytics/actions/runs/50328907680), and the post-merge develop run [#11](https://github.com/DiogoMegaMartins/market-analytics/actions/runs/50329483401) also passed.

The first detailed run verified a custom-format archive, manifest fields, SHA-256, `pg_restore --list`, destructive restore into the dedicated loopback target, exact recovery of all three synthetic fixture rows, and removal of the stale target row. On that tiny fixture, the backup command took approximately 1.14 seconds and the restore command approximately 0.031 seconds; all fixture rows were recovered.

These timings and zero observed fixture data loss are correctness observations for a three-row CI database only. They are not production RTO/RPO commitments. The CI drill did not test age encryption, remote object storage, object lock, off-site replication, key rotation/custody, or recovery-key availability. Those hosting-specific controls remain outstanding.

### Internal alert delivery evidence

The PostgreSQL integration test `backend/tests/integration/test_thesis_alert_notifications_postgres.py` exercises synthetic alerts using disposable PostgreSQL data. It covers idempotent enqueue, owner/admin eligibility, retry, lease recovery, atomic in-app receipt creation, `SENT` state and cross-company rejection. Backend/PostgreSQL run #726 completed with 379 passed and the integration-skip guard passed.

This validates the internal inbox delivery path only. External email, SMS, push and webhook providers are not implemented or enabled and were not contacted.

### Bounded API load baseline

The new authenticated probe ran in CI run [#737](https://github.com/DiogoMegaMartins/market-analytics/actions/runs/50330225576) against the ephemeral PostgreSQL service, using a synthetic CI identity and authenticated `GET /auth/me`:

| Measurement | Result |
|---|---:|
| Concurrency | 5 |
| Requests | 60 |
| Successful HTTP 200 | 60 |
| Error rate | 0% |
| p50 latency | 8.54 ms |
| p95 latency | 19.08 ms |
| p99 latency | 21.55 ms |
| Throughput | 515.61 requests/second |
| Configured pool capacity | 15 |
| Peak observed backend connections | 6 (40% of configured capacity) |
| Peak observed active backend connections | 1 |

Pool figures are sampled from `pg_stat_activity` every 20 ms and are a backend-connection-footprint proxy, not exact SQLAlchemy checked-out connection telemetry. This is a bounded CI smoke-load baseline, not a production capacity test or SLO.

### Remaining beta-readiness blockers

- Controlled live SEC Company Facts imports have not yet been reconciled against filing-backed references for accession, taxonomy tag, context, unit, period, accounting scope, cash flow and CAPEX. Existing fixture tests and orchestration code do not prove this operational exercise.
- Hosting-specific encrypted backup storage, retention, object lock, off-site replication and key recovery remain unverified.
- No production deployment, production database migration, worker/scheduler activation, external notification delivery or production load test has been performed or authorized.

**Conclusion:** the internal alert path, disposable backup/restore correctness and bounded CI API load probe now have reproducible evidence. The platform is not declared beta-ready while live SEC reconciliation and hosting-specific recovery controls remain unverified.
