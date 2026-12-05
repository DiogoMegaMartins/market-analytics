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
