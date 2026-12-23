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


## Follow-up validation and end-to-end coverage (2026-12-21)

- PR #124 corrected the implementation-status documentation and is present on `main` at `a21a8742f4d0c89ddeb4f39195ebee83434f7faf`. Its PR CI run #50771415851 and Security run #50771415860 passed on the reviewed head; post-merge CI for PR #123, run #50771215256, completed successfully.
- PR #125 added a synthetic PostgreSQL end-to-end test composing Company Facts import, transactional parser-to-persistence and persisted reconciliation for revenue, gross profit, operating income, net income, OCF and CAPEX. It was merged at `4ec4b35950fa033838d97ac1d0e6efa2b831c5cc` after CI run #50772805730 and Security run #50772805715 passed on the same head `50b3c25d977bbe50e5184367e28fa42c7833a4ae`.
- Post-merge CI run #50775732027 for PR #125 merge commit: backend quality, frontend build, browser E2E, authenticated browser E2E, backend/PostgreSQL and authenticated acceptance passed. Conditional Neon migration and image publication jobs were skipped. Container-image verification was still in progress at the time of this documentation update; do not treat post-merge CI as fully complete until that job succeeds.
- PR #125 closes a synthetic test-composition gap only. It does not constitute controlled filing-backed evidence for approved real issuers and does not resolve consolidated/dimensional scope.
- The previous “latest reviewed implementation commit” reference above is historical (PR #123); current main includes the documentation update from PR #124 and the end-to-end synthetic test from PR #125.


## Consolidated-scope framework and latest validation (2026-12-21)

- PR #126 corrected the implementation-status record and is merged on `main` at `f981ab6c0300fafa535882fc97fe71a91b0c1c44`. Its PR CI run #50776212028 and Security run #50776212438 passed on the same reviewed head. Post-merge CI run #50778468518 completed successfully, including container-image verification.
- PR #127 added `docs/implementation/SEC-XBRL-CONSOLIDATED-SCOPE-POLICY.md`, a decision framework for future consolidated-scope rules. It passed CI run #50778753108 and Security run #50778753048 on exact head `add2eec96524e62dbea46ca5807fd81f398fa354`, then was squash-merged to `main` at `46e7120e9bc1df371dda58c4d2ccc37d5660bdf2`.
- The policy document is a proposal framework only. It does not approve an issuer, axis/member pattern, or allowlist, and does not change runtime behavior. Dimensioned filing candidates remain `AMBIGUOUS / DIMENSIONAL_SCOPE_UNRESOLVED`.
- The reference universes remain distinct: `SEC_HISTORICAL_UNIVERSE` contains MSFT, KO, COST, CAT and XOM; the FY2024 curated reference fixture contains MSFT, AAPL and KO. Neither list is an implicit approval for controlled filing-context evidence. Explicit issuer selection, company UUID mapping and exact filing accessions remain prerequisites.
- Post-merge CI run #50779607692 was triggered for merge commit `46e7120e9bc1df371dda58c4d2ccc37d5660bdf2`. At the time of this update it was still running; do not treat post-merge validation as complete until all required jobs, including container-image verification, finish successfully.
- PR #125's post-merge CI run #50775732027 completed successfully, including container-image verification. Its end-to-end coverage remains synthetic and does not substitute for controlled filing-backed evidence for explicitly approved issuers.

The controlled issuer exercise remains blocked on explicit issuer/accession selection and the collection/review of filing-backed evidence in a dedicated non-production environment. No live SEC imports, production/Neon production access, production migrations, workers, schedulers or external notifications are authorized by this documentation.


## PR #128 and post-merge validation (2026-12-21)

- PR #128 corrected the implementation-status documentation after PRs #126 and #127 and was squash-merged into `main` at `3c3fa0c63c1f3863a93632861f6611d571ec6ab4`. Its PR CI run #50779726256 and Security run #50779726328 passed on the same reviewed head `8524c8b70c56a799d7f96f912f68fa1bda6efa6e`.
- Post-merge CI run #50780293570 completed successfully on the PR #128 merge commit. Backend quality, frontend build, browser E2E, authenticated browser E2E, backend/PostgreSQL (including migration upgrade/downgrade and integration-test execution guard), authenticated acceptance and verify-container-images all passed. Conditional Neon integration migrations and container-image publication were skipped for this push event.
- This confirms general post-merge CI only. It does not provide controlled filing-backed evidence for approved issuers/accessions and does not approve any consolidated/dimensional scope rule.
- Current gates remain: explicit issuer/company UUID/accession selection; controlled non-production filing-backed reconciliation for all six metrics; and a reviewed, versioned dimensional/consolidated-scope policy. The matcher remains fail-closed for dimensioned candidates.
- No live SEC imports, production/Neon production access, production migrations, workers, schedulers or external notifications were used. Issue #104 remains open; beta readiness is not declared.


## PR #129 post-merge validation (2026-12-22)

- PR #129 is integrated into `main` at `d538ed564fd46740cddecd767a9da880d1faf38a`.
- Post-merge CI run #51131042409 completed successfully on that exact commit. The required jobs passed: backend quality, frontend build, browser E2E, authenticated browser E2E, backend/PostgreSQL (including isolated migrations, downgrade/upgrade, integration tests and schema verification), authenticated acceptance, and container-image verification (API/frontend image builds and HIGH/CRITICAL vulnerability scans).
- Conditional `neon-integration-migrations` and `publish-container-images` jobs were skipped for this push event. No production migration or image publication was performed.
- This is general post-merge CI evidence, not the controlled issuer exercise. The remaining gates are unchanged: explicitly approved issuer/company UUID/exact accession selection; filing-backed non-production reconciliation for revenue, gross profit, operating income, net income, OCF and CAPEX; and an explicitly reviewed/versioned dimensional/consolidated-scope policy. The matcher remains fail-closed for dimensioned candidates.
- No live SEC imports, production/Neon production access, production migrations, workers, schedulers or external notifications were used. Issue #104 remains open; beta readiness is not declared.


## PR #130 post-merge validation (2026-12-22)

- PR #130 is integrated into `main` at `8ce99c5ab4b6b7ab48e84714f2c7f354fc3afbf0`.
- Post-merge CI run #51134193211 completed successfully on that exact merge commit. All required jobs passed: backend quality, frontend build, browser E2E, authenticated browser E2E, backend/PostgreSQL (including isolated migrations, downgrade/upgrade, integration-test execution guard and schema verification), authenticated acceptance (including the bounded authenticated API load probe), and verify-container-images (API/frontend image builds, source revision labels and HIGH/CRITICAL vulnerability scans).
- Conditional `neon-integration-migrations` and `publish-container-images` jobs were skipped for this push event. No production migration or image publication was performed.
- This is general post-merge CI evidence, not the controlled issuer exercise. The remaining gates are unchanged: explicit issuer/company UUID/exact accession selection; controlled non-production filing-backed reconciliation for revenue, gross profit, operating income, net income, OCF and CAPEX; and an explicitly reviewed/versioned dimensional/consolidated-scope policy. The matcher remains fail-closed for dimensioned candidates.
- No live SEC imports, production/Neon production access, production migrations, workers, schedulers or external notifications were used. Issue #104 remains open; beta readiness is not declared.


## PR #131 and #132 validation (2026-12-23)

- PR #131's post-merge CI run #51137427682 completed successfully on merge commit `b8904428dc3311ba585aa8f827d47a913b23517c`. Backend quality, frontend build, browser E2E, authenticated browser E2E, backend/PostgreSQL, authenticated acceptance and verify-container-images all passed. Conditional Neon integration migrations and container-image publication were skipped.
- PR #132 added synthetic PostgreSQL coverage for a typed XBRL dimension in the `scenario`, alongside an explicit dimension in the `segment`, and asserts the existing fail-closed `AMBIGUOUS / DIMENSIONAL_SCOPE_UNRESOLVED` outcome. It was squash-merged to `main` at `e55584f3f8968f7e8397eb322ddcf5ffc93cd076`.
- PR #132 CI run #51137610938 and Security run #51137610731 passed on the exact PR head `3f6d64a7f36493a1376253d70fa3034675e49f21`. Post-merge CI run #51362739632 completed successfully on the exact merge commit. Backend quality, frontend build, browser E2E, authenticated browser E2E, backend/PostgreSQL (including isolated migrations and integration tests), authenticated acceptance and verify-container-images all passed. Conditional Neon integration migrations and container-image publication were skipped.
- This change adds test coverage only; it does not change runtime matching behavior, define a consolidated-scope policy, approve issuers or dimensions, or provide controlled filing-backed evidence.
- The controlled non-production issuer exercise remains gated on explicit issuer/company UUID/exact accession selection, filing-backed reconciliation evidence for all six metrics, and a reviewed/versioned dimensional/consolidated-scope policy. The matcher remains fail-closed for every dimensioned candidate.
- No live SEC imports, production/Neon production access, production migrations, workers, schedulers or external notifications were used. Issue #104 remains open; beta readiness is not declared.


## PR #133 — persisted nil-fact reconciliation coverage (2026-12-23)

- PR #133 adds a synthetic PostgreSQL case with a persisted XBRL filing occurrence marked `is_nil=True` and `value=NULL`, alongside a numeric Company Facts observation for the same concept/context/unit/period.
- The test confirms the nil occurrence remains present in accession-scoped source references but cannot match the numeric observation: `NO_MATCH / NO_EXACT_FILING_FACT`.
- CI run #51363883828 passed all required jobs on exact PR head `e79039de7720d48e8a51a20f1c11c3724167bb98`: backend quality, frontend build, browser E2E, authenticated browser E2E, backend/PostgreSQL (including migration downgrade/upgrade and integration tests), authenticated acceptance/load probe and container-image verification. Conditional Neon integration migrations and container-image publication were skipped.
- Security run #51363883694 passed repository vulnerability/secret/configuration scan, Python dependency audit and frontend dependency audit on the same head.
- PR #133 was squash-merged into `main` at `7b125ec554ab76a9bf82837d3dddebdb283a74c6`.
- This is test-only coverage. It does not change runtime matching or schema and does not provide controlled filing-backed evidence for approved issuers. Post-merge CI for the merge commit remains pending confirmation.
- Issue #104 remains open. Controlled non-production filing-backed reconciliation for all six metrics and an approved/versioned dimensional/consolidated-scope policy remain required. No live SEC imports or production access were used.


## PR #134 post-merge validation (2026-12-23)

- PR #134 documented the persisted nil-fact reconciliation coverage and the successful post-merge validation of PR #133. It was squash-merged into `main` at `4e9468c31403f815db14d8fa9ce3ab388147e90e`.
- Post-merge CI run #51385648838 completed successfully on that exact merge commit. Backend quality, frontend build, browser E2E, authenticated browser E2E, backend/PostgreSQL, authenticated acceptance and verify-container-images all passed. Conditional Neon integration migrations and container-image publication were skipped.
- PR #134's own CI run #51372797660 and Security run #51372797656 had passed on exact head `df41f07271265acef758eef1b05bf3eacb3a4df6`.
- PR #133 post-merge CI run #51372658979 also completed successfully on merge commit `7b125ec554ab76a9bf82837d3dddebdb283a74c6`.
- These are documentation and synthetic-test validation results only. They do not constitute controlled filing-backed evidence for approved issuers/accessions and do not implement or approve a consolidated/dimensional-scope policy. The matcher remains fail-closed for dimensioned candidates.
- Issue #104 remains open. The remaining gates are explicit issuer/company UUID/exact accession selection, controlled non-production filing-backed reconciliation for all six metrics, and a reviewed/versioned dimensional/consolidated-scope policy. No live SEC imports, production/Neon production access, production migrations, workers, schedulers or external notifications were used.


## PR #136 post-merge validation (2026-12-23)

- PR #136 validates the XBRL context `entity_scheme` before using `entity_identifier` as a SEC CIK for persisted reconciliation. Only `http://www.sec.gov/CIK` and `https://www.sec.gov/CIK` are eligible; other schemes remain visible as source occurrences but cannot match.
- PR #136 was squash-merged into `main` at `48baeb40899b991962f129f066e29addc30eaaee`.
- Post-merge CI run #51407799845 completed successfully on that exact merge commit: backend quality, frontend build, browser E2E, authenticated browser E2E, backend/PostgreSQL, authenticated acceptance and verify-container-images passed. Neon integration migrations and container-image publication were skipped.
- PR-level CI run #51402794630 and Security run #51402794655 passed on exact head `c956ef3bd28590f43f630e5707cd0c49de197d83`.
- Regression coverage uses synthetic PostgreSQL data with the same numeric identifier under an unrelated entity scheme. No live SEC imports, production access, schema changes or migrations were involved.
- This strengthens issuer identity validation but does not complete controlled filing-backed reconciliation for approved issuers/accessions, nor implement/approve the consolidated and dimensional-scope policy. Issue #104 remains open.


## PR #139 post-merge validation (2026-12-23)

- PR #139 adds synthetic PostgreSQL regression coverage for expired verified CIK identifiers and overlapping verified CIK validity intervals. The fixture respects the global `uq_asset_identifiers_type_value_from` uniqueness constraint while retaining overlapping validity at the filing date.
- PR #139 was squash-merged into `main` at `9208804a4e296e5e27e06aa686654d72a9e9b64a`.
- Post-merge CI run #51420941684 completed successfully on that exact merge commit: backend quality, frontend build, browser E2E, authenticated browser E2E, backend/PostgreSQL, authenticated acceptance and verify-container-images passed. Neon integration migrations and container-image publication were skipped.
- PR-level CI run #51418951332 and Security run #51418951374 passed on exact head `7806991e9bd109fbc6bb5845897869b09ccc6800`.
- These are synthetic identity-validity tests; they do not establish approved issuer/accession selection or live filing-backed evidence for the six financial metrics. No live SEC imports or production access were involved.
- Issue #104 remains open pending controlled non-production filing-backed reconciliation and a reviewed/versioned dimensional/consolidated-scope policy.


## PR #141 post-merge validation (2026-12-23)

- PR #141 adds synthetic PostgreSQL coverage for inclusive filing-date boundaries in verified company CIK ownership: `valid_from == filed_at` and `valid_to == filed_at` are both accepted.
- PR #141 was squash-merged into `main` at `d984adf82eebb6788bfbfda16d97f01aef96fbff`.
- Post-merge CI run #51427633678 completed successfully on that exact merge commit: backend quality, frontend build, browser E2E, authenticated browser E2E, backend/PostgreSQL, authenticated acceptance and verify-container-images passed. Neon integration migrations and container-image publication were skipped.
- PR-level CI run #51424947976 and Security run #51424947923 passed on exact head `f527f3052e01bcca4432df80927c96b9f9ef2f03`.
- This verifies inclusive date-boundary behavior in synthetic PostgreSQL tests only. It does not complete controlled filing-backed reconciliation for approved issuers/accessions or implement an approved dimensional/consolidated-scope policy. No live SEC imports or production access were involved; issue #104 remains open.
