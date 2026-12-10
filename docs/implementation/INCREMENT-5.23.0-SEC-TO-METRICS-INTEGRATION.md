# Increment — SEC to persisted financial metrics integration

## Scope

Added an opt-in PostgreSQL integration test that exercises the existing product pipeline end to end:

1. Creates an isolated synthetic company in the CI PostgreSQL database.
2. Supplies a deterministic SEC Company Facts-shaped response through a fixture client; no public SEC request is made.
3. Imports six annual US-GAAP observations through the production SEC import service.
4. Persists immutable raw payload, reported facts, normalized facts and direct-source lineage.
5. Calculates annual metrics through `FinancialMetricsService` and persists the metric run, results and metric lineage.
6. Verifies the FCF result is linked to exactly the OCF and CAPEX normalized facts used.

## Expected calculations

| Metric | Expected value |
|---|---:|
| Gross margin | 0.60 |
| Operating margin | 0.20 |
| Net margin | 0.15 |
| OCF margin | 0.18 |
| FCF | USD 130 |
| FCF margin | 0.13 |
| Revenue growth | Unavailable (no prior-year fact supplied) |

## Safety

- Synthetic data only; the SEC client is replaced with a deterministic fixture.
- Requires `TEST_DATABASE_URL` and is skipped when it is not configured.
- No Neon, production database, external provider credentials, Oracle Cloud or infrastructure changes.
- No changes to migrations or runtime application behaviour.

## Validation

The test is executed by the existing PostgreSQL integration test workflow when that workflow supplies `TEST_DATABASE_URL`. CI results are authoritative; local execution is not claimed here.
