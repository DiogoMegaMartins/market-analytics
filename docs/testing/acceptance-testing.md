# Integration and acceptance testing

The acceptance script checks the running API, database readiness, request IDs, unauthenticated access, local CORS, and the frontend. When disposable authenticated credentials are supplied, it also exercises tenant isolation and a small end-to-end portfolio ledger flow. Those write operations must only target a disposable test database.

## Run against the local Compose profile

```bash
cp .env.compose.example .env
# Replace POSTGRES_PASSWORD and SECRET_KEY with unique 64-character hex values.
# Example: openssl rand -hex 32

docker compose -f docker-compose.app.yml up --build -d
docker compose -f docker-compose.app.yml ps
./scripts/acceptance-test.sh
```

The Compose profile binds API and frontend ports to loopback. It is a local integration profile, not a production ingress, TLS, secrets-management, or high-availability deployment.

## Authenticated and tenant-isolation checks

Create dedicated disposable test users and provision two companies: one to which the test user belongs, and another to which the user deliberately has no membership. Do not use a real account or production data.

```bash
export MA_ACCEPTANCE_EMAIL='acceptance-user@example.test'
export MA_ACCEPTANCE_PASSWORD='use-a-disposable-test-password'
export MA_ACCEPTANCE_COMPANY_ID='00000000-0000-0000-0000-000000000001'
export MA_ACCEPTANCE_FOREIGN_COMPANY_ID='00000000-0000-0000-0000-000000000000'
./scripts/acceptance-test.sh
```

The cross-tenant check requests the company financial-facts endpoint and requires HTTP 404, matching the application's tenant-hiding policy. Use real company UUIDs from the isolated test database; the example UUIDs are placeholders.

## Portfolio ledger acceptance

With authenticated credentials and `MA_ACCEPTANCE_COMPANY_ID` set, the script creates a disposable USD portfolio, records a cash deposit, replays the same idempotency key, rejects a conflicting reuse of that key, and verifies that the position snapshot reports exactly one transaction and a reconciled cash balance. The API writes data during this section; only run it against a disposable database that can be discarded after the test.

The CI provisioning script creates a fresh PostgreSQL-only analyst and two synthetic companies for every run. The analyst is a member of only the own company. Credentials are generated at runtime, masked in Actions logs, and written to a permission-restricted temporary environment file; passwords are never printed or placed in repository files.

## CI coverage

The GitHub Actions workflow provisions PostgreSQL 16, applies Alembic migrations, runs the backend suite with `TEST_DATABASE_URL`, checks the migration revision, performs API health smoke tests, and builds/verifies container images. The PostgreSQL integration tests include membership isolation, role authorization, and immutable audit-event constraints. The workflow also has separate authenticated API acceptance and Playwright browser E2E jobs; their execution is conditional on the workflow event and job conditions, so inspect the individual run rather than assuming every run executes every job.

A successful CI run is not a substitute for a restore drill, external alert-delivery test, load test, or deployment review in the target hosting environment. Record the tested commit, database version, migration revision, backup/restore duration, and observed RTO/RPO for each operational exercise.

## Automated authenticated CI acceptance

The `authenticated-acceptance` GitHub Actions job runs on pull requests, manual workflow dispatches, and pushes to `main`. It provisions a fresh PostgreSQL 16 service, applies migrations, and creates a disposable analyst plus two synthetic companies. The analyst is a member of only one company.

The job starts the API and a production-mode Next.js server, then runs:

- liveness and readiness checks, including database connectivity;
- unauthenticated `/auth/me` rejection;
- login through `POST /auth/token`, access-cookie verification, and authenticated `GET /auth/me`;
- cross-tenant financial-facts access returning the tenant-hiding HTTP 404;
- authenticated creation and listing of a company-scoped portfolio;
- a cash-deposit ledger write, idempotent replay, and rejection of conflicting idempotency-key reuse;
- a deterministic positions/cash snapshot assertion;
- CORS preflight for the exact CI frontend origin and frontend root HTTP response.

Set `REQUIRE_AUTH_ACCEPTANCE=true` to make missing test credentials or company identifiers fatal rather than silently skipping authenticated checks. All test data is confined to the ephemeral PostgreSQL service; no Neon, Oracle, or production database is contacted.

This is authenticated API + frontend HTTP acceptance. Interactive browser behaviour is covered separately by the `authenticated-browser-e2e` Playwright job and `frontend/tests/e2e/authenticated-portfolio.spec.ts`. That browser journey signs in with disposable CI credentials, opens the portfolio workspace, creates a portfolio, records a deposit, and verifies the ledger status and balance. The job must be reported as passed in the specific Actions run before claiming that browser acceptance was exercised.
