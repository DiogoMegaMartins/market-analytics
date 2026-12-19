# SEC XBRL filing-context ingestion — implementation boundary

## Why a second source is required

The SEC Company Facts JSON API is useful for standardized, entity-wide facts, but its observation records do not expose the original XBRL `contextRef` or the dimensions attached to a context. The current `financial_facts` table therefore cannot prove whether an observation is consolidated or segment-specific. A `frame` value is not a substitute for the original context.

The next ingestion stage must read the XBRL instance document associated with a filing accession. It must preserve the context identifier, entity identifier, instant/duration period, explicit and typed dimensions, unit definition, concept QName, raw value, decimals/precision and filing accession.

## This increment

- Adds a bounded parser for plain XBRL instance XML.
- Parses context entity and instant/duration period.
- Preserves explicit and typed dimensions, including whether they occur in `segment` or `scenario`.
- Parses simple and divided units and context-bound facts.
- Rejects DTD/entity declarations, oversized payloads, duplicate context/unit IDs and dangling fact references.
- Uses only synthetic XML fixtures. It does not fetch SEC documents, create database records, or run migrations.

Inline XBRL HTML is intentionally not accepted by this parser. The filing-document resolver must identify the filing's XBRL instance document (for example, from the filing index / XBRL filing metadata) rather than assuming the primary HTML document is the instance.

## Resolver increment (in progress)

The follow-up resolver uses the accession-scoped SEC archive `index.json`, inspects bounded XML candidates, and selects a document only when its root is the XBRL instance namespace. It rejects unsafe filenames, oversized index/instance payloads, excessive candidate counts, and ambiguous filings containing zero or multiple verified instances. The resolved result retains the accession, CIK, source/index URLs, bytes, byte count and SHA-256. Resolution is deterministic and does not infer that the primary HTML document is the instance. The implementation and synthetic tests are being reviewed in a feature PR; this is not yet a controlled SEC ingestion or persistence path.

## Required follow-on before live reconciliation

1. Resolve the filing accession to its XBRL instance document deterministically.
2. Fetch through the existing SEC client policy (contact-bearing User-Agent, bounded retries/throttle, response-size limit); retain source URL and SHA-256.
3. Add append-only persistence for filing documents, contexts, units and facts. Keep original Company Facts observations distinct; do not overwrite or infer their context.
4. Link parsed filing facts to the Company Facts observation only on a verified accession + concept + unit + period + value match. Preserve multiple contexts as separate observations.
5. Define a documented consolidated-scope policy. Do not select segment facts as consolidated merely because their values appear plausible.
6. Extend reconciliation for revenue, gross profit, operating income, net income, operating cash flow and CAPEX. Report ambiguous/missing context explicitly.
7. Validate with synthetic PostgreSQL fixtures and reviewed filing-backed references before any controlled integration import.

## Safety boundary

No production database, production Neon branch, live SEC import, worker, scheduler or external delivery path is used by this parser increment. A later integration exercise requires an explicitly dedicated non-production database and verified existing company UUID mappings.
