# SEC XBRL filing-context ingestion — implementation boundary

## Why a second source is required

The SEC Company Facts JSON API provides standardized entity-wide observations, but it does not expose the original XBRL `contextRef` or the dimensions attached to a context. The `financial_facts` table therefore cannot establish whether an observation is consolidated or segment-specific. A Company Facts `frame` is not a substitute for the original filing context.

A filing-backed source must preserve the accession, concept QName, context/entity identity, instant or duration period, explicit and typed dimensions, unit definition, raw value and decimals/precision.

## Implemented and merged on main

The following increments are merged and have passed their PR CI and Security gates:

- **Parser and resolver foundation (PRs #111–#113):** bounded plain-XBRL parser; expanded QNames; context/entity/period/dimension/unit/fact extraction; accession-scoped archive index resolution; safe filename and XML-root validation; source SHA-256 retention. Inline XBRL HTML is not treated as an instance document.
- **Append-only persistence (PR #114):** immutable filing document, context, dimension, unit and fact-occurrence records; same-document references; source bytes and provenance; repeated fact ordinals retained.
- **Transactional parser-to-persistence (PR #115):** composes resolver, parser and persistence in the caller-owned transaction; validates content hash, accession, filename and SEC context CIK; idempotent retry for identical immutable provenance; rejects changed-source conflicts; does not commit the caller's session.
- **Strict Company Facts matching (PR #116):** exact CIK, accession, US-GAAP concept, unit, period and decimals-aware value checks. Duplicate occurrences remain ambiguous; no consolidated/segment heuristic is applied.
- **Persisted reconciliation (PRs #117–#123):** read-only matching of persisted Company Facts to filing facts, including OCF and CAPEX. Synthetic PostgreSQL coverage includes CIK, accession, concept, unit, period, decimals, duplicate occurrence and dimensional ambiguity. PR #123 ensures candidate identity comes from the context's own `entity_identifier`, not merely the filing document CIK.

Latest reviewed implementation commit: `c226a95ceb9202ae0487d64a85d3cd4d43273ca5` (PR #123). PR CI run #50770115487 and Security run #50770115481 passed on the exact PR head. Post-merge CI run #50771215256 was still running when this document update was prepared; its completion must be verified separately.

All parser/persistence/reconciliation tests use synthetic fixtures and disposable CI PostgreSQL. No live SEC imports or production database operations have been performed.

## Remaining work before controlled issuer reconciliation

1. **Finish post-merge validation** for commit `c226a95ceb9202ae0487d64a85d3cd4d43273ca5`.
2. **Define and review a consolidated-scope policy.** Current matcher behavior intentionally returns `AMBIGUOUS / DIMENSIONAL_SCOPE_UNRESOLVED` for every dimensioned candidate, including a single candidate. Do not infer consolidated scope from values, labels, or a guessed dimension allowlist. Any future policy must be explicit, versioned, reviewable and covered by synthetic tests.
3. **Build a controlled non-production issuer exercise.** Use only approved reference issuer mappings and a dedicated integration database/session. Resolve and persist accession-backed instances, reconcile revenue, gross profit, operating income, net income, operating cash flow and CAPEX, and retain evidence for accession, context/entity, concept, unit, period, dimensions and match outcome.
4. **Report unresolved outcomes rather than forcing matches.** Missing filing facts, entity mismatch, unsupported units, multiple contexts, dimensional scope and value/period mismatch must remain distinguishable.
5. **Record reproducible evidence** linked to the reviewed commit, fixture or approved filing reference, database environment and result. Do not close beta-readiness issue #104 until these conditions and the dimensional-scope policy are satisfied.

## Safety boundary

This work does not authorize production database access, production Neon migrations, live SEC imports, worker/scheduler activation, external notifications or production load tests. A later controlled integration exercise requires an explicitly dedicated non-production database and verified existing company UUID mappings. Production rollout remains gated separately by issue #103.
