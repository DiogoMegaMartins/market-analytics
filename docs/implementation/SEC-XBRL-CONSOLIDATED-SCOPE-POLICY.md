# SEC XBRL consolidated-scope policy — decision framework

**Status: proposal framework only — no issuer or dimension pattern is approved by this document.**

## 1. Purpose

Define the evidence and review requirements that must exist before a filing-backed XBRL context can be treated as eligible for a consolidated financial metric. The current matcher intentionally returns `AMBIGUOUS / DIMENSIONAL_SCOPE_UNRESOLVED` for every dimensioned candidate. This fail-closed behavior remains in force until a separate, explicit policy is approved and implemented.

Company Facts observations do not retain the original XBRL `contextRef`, segment/scenario location or dimensional members. A numeric or period match is therefore insufficient to establish accounting scope.

## 2. Required outcome classes

A future policy must produce one of these auditable outcomes for each source observation and filing occurrence:

- **ELIGIBLE_CONSOLIDATED** — all issuer, concept, period, unit, value and approved scope requirements are met by a versioned policy.
- **EXCLUDED_SCOPE** — the context is demonstrably segment-, product-, geography-, legal-entity- or otherwise non-consolidated for the metric being reconciled.
- **UNRESOLVED_SCOPE** — evidence is incomplete, conflicting, unsupported or outside the policy. This must not be coerced into a match.

These are proposed policy outcomes, not current runtime statuses. Until implementation and review, existing `MATCH`, `AMBIGUOUS` and `NO_MATCH` behavior remains authoritative.

## 3. Evidence required before approving a rule

Each rule must be scoped at least by:

1. Issuer identity: approved company mapping, CIK, filing accession and the context's own entity identifier.
2. Filing identity: form, fiscal period, filing date, taxonomy namespace/version and source-document hash.
3. Metric identity: normalized metric ID and exact filing concept QName(s); alternatives must not be combined.
4. Context: instant/duration type and exact start/end/instant dates.
5. Unit: full XBRL unit numerator, denominator and measures.
6. Dimensions: every explicit axis/member QName, typed dimension value, and whether it appears in segment or scenario.
7. Filing presentation evidence: where the fact appears and whether the context is used for primary consolidated statements, segment disclosures, footnotes or another schedule.
8. Occurrence uniqueness: duplicate facts, duplicate contexts and competing candidates must be recorded, not silently deduplicated.
9. Value agreement: raw value, decimals/precision and the existing conservative tolerance behavior.

A missing field or unreviewed taxonomy/axis/member combination must yield UNRESOLVED_SCOPE.

## 4. Rules that must not be assumed

The implementation must not infer consolidated scope from any of the following alone:

- A matching numeric value, period, accession or Company Facts frame.
- A familiar or human-readable axis/member label without its expanded QName and filing evidence.
- The absence of dimensions, unless the approved policy explicitly establishes how the issuer's primary-statement contexts are identified.
- A dimension that appears harmless, is a default member, or is commonly used by another issuer.
- A custom taxonomy QName that resembles a standard US-GAAP concept.
- A single candidate. Uniqueness does not establish accounting scope.

Typed dimensions must be compared using a deterministic, reviewed canonicalization rule. Until that exists, typed-dimension contexts remain unresolved.

## 5. Required policy record

Every approved rule must be versioned and carry:

| Field | Requirement |
|---|---|
| Policy ID/version | Stable identifier and semantic version |
| Issuer scope | Explicit approved CIK/company mapping or documented reusable class |
| Effective taxonomy | Namespace and taxonomy release coverage |
| Metric scope | Metric IDs and exact concept QNames |
| Dimension rule | Exact axis/member QNames and segment/scenario treatment |
| Context rule | Entity, period kind and period-boundary requirements |
| Unit/value rule | Exact unit shape and value/decimals requirements |
| Evidence | Filing accession, source hash, context refs and reviewer rationale |
| Tests | Positive, negative, duplicate, missing and regression fixtures |
| Approval | Named reviewer/approver and date, recorded in repository governance |

Rules must be narrow by default. A rule for one issuer or metric must not silently generalize to other issuers, concepts or taxonomy releases.

## 6. Minimum synthetic test matrix

Before a policy can be enabled, tests must demonstrate:

- Approved consolidated context is eligible only when every required field matches.
- Segment/geography/product/legal-entity dimensions are excluded when the policy says so.
- Unknown axis, member, typed value or taxonomy version remains unresolved.
- Segment and scenario locations are distinguished.
- Default members and omitted dimensions follow an explicitly tested rule.
- Multiple contexts or fact occurrences remain ambiguous unless the policy explicitly resolves them with filing evidence.
- CIK mismatch, accession mismatch, period mismatch, unit mismatch and decimals-boundary behavior remain strict.
- Comparative periods, amendments/restatements and multiple forms cannot be accidentally cross-matched.
- Revenue, gross profit, operating income, net income, OCF and CAPEX are tested independently; cash flow and CAPEX sign conventions are not changed by scope classification.

Fixtures may be synthetic or sanitized, but must preserve the relevant expanded QNames, context relationships and ambiguity cases.

## 7. Approval workflow and current boundary

1. Select approved reference issuers through an explicit project/repository decision; none are selected by this document.
2. Collect filing-backed evidence in a dedicated non-production environment under the separately approved controlled-ingestion procedure.
3. Draft narrow issuer/metric rules and attach source evidence.
4. Review the rules with accounting/domain owners and engineering; record the approval in version control.
5. Implement a versioned policy evaluator behind tests, preserving UNRESOLVED_SCOPE as the default.
6. Run a shadow comparison and report every candidate, exclusion and unresolved outcome before any policy is used to produce canonical metrics.

**Current decision: no consolidated-scope rule is approved.** The matcher must continue to reject all dimensioned candidates as `AMBIGUOUS / DIMENSIONAL_SCOPE_UNRESOLVED`. No issuer-specific allowlist, dimension heuristic or automatic match is introduced here.

## 8. Safety boundary

This framework does not authorize live SEC imports, production or Neon production access, production migrations, workers/schedulers, external notifications or production load tests. Any future filing-backed issuer exercise must use approved issuer mappings and a dedicated disposable/non-production database/session. Beta-readiness issue #104 remains open until the controlled evidence and policy approval are complete.


## 9. Existing repository reference-universe inventory

A repository review found two distinct pre-existing reference sets:

- `SEC_HISTORICAL_UNIVERSE` in `backend/app/orchestration/sec_historical_import.py` lists MSFT, KO, COST, CAT and XOM as the historical import allowlist.
- `backend/app/data/reference_financials_2024.json` contains FY2024 curated income-statement references for MSFT, AAPL and KO.

These sets are not identical and serve different purposes. The presence of a ticker in either file must not silently approve it for the controlled filing-context exercise or establish a consolidated-scope rule. Before the exercise, the project must record one explicit issuer set, resolve existing company UUID mappings in the dedicated non-production database, and identify the exact filing accessions and fiscal periods to be tested. No company UUIDs or accessions are inferred by this framework.
