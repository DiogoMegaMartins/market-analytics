# Financial Data Pipeline

A pasta contém uma implementação funcional do pipeline financeiro SEC para o âmbito atualmente suportado. Não é apenas uma fronteira arquitectural, mas também não representa ainda uma plataforma universal de dados financeiros.

## Fluxo implementado

1. **Importação SEC Company Facts** — `SECCompanyFactsImportService` obtém o payload Company Facts, usa cache de provider e preserva o payload raw com hash, URL de origem e timestamp de recolha.
2. **Factos reportados** — os tags US-GAAP mapeados são convertidos em `FinancialFact`. São preservados, entre outros, o tag original, unidade, moeda quando identificável, período, formulário SEC, accession, `filed_at`, frame e `retrieved_at`.
3. **Normalização** — cada facto reportado elegível origina um `NormalizedFinancialFact` com origem `REPORTED`, versão de mapeamento e ligação de lineage directa ao facto fonte.
4. **Resolução** — `FinancialFactResolutionService` suporta `LATEST_RESTATED` e `AS_KNOWN_AT`, agrupando observações comparáveis sem misturar unidades ou moedas.
5. **Derivação trimestral** — `FinancialQuarterDerivationService` deriva Q2, Q3 e Q4 a partir de observações trimestrais/YTD/anuais compatíveis. A versão atual é `quarter-derivation-v1.1`; as observações derivadas são versionadas e ligadas às fontes.
6. **Metrics** — `FinancialMetricsService` calcula métricas anuais a partir de factos normalizados elegíveis e persiste MetricRuns, resultados, lineage e findings de qualidade. A derivação trimestral é separada: não assumir que todas as métricas trimestrais estão já calculadas ou expostas pelo Metrics Engine.

## Limites temporais e contabilísticos

- `filed_at` é armazenado como data, sem hora. Em `AS_KNOWN_AT`, a data de filing limita a elegibilidade e `available_at`/`retrieved_at` ajuda a ordenar versões; isto não reconstrói a hora exata em que a informação ficou pública.
- O importador cobre atualmente um conjunto explícito de tags US-GAAP. A cobertura de taxonomias, emissores e apresentações não é universal.
- O Metrics Engine é conservador perante conflitos de período, unidade, moeda, duplicados e sinais inesperados. CAPEX negativo não é convertido silenciosamente com `abs()`; o FCF afetado permanece indisponível/requer revisão.
- Períodos fiscais não calendários, restatements, tags alternativos, fluxos YTD e unidades devem continuar a ser validados com casos de referência.
- A existência de lineage não prova, por si só, que todas as transformações downstream estejam completas; cada resultado deve ser validado quanto às fontes e à versão do cálculo.

## Testes relevantes

- `backend/tests/unit/test_sec_company_facts.py`
- `backend/tests/unit/test_fact_resolution.py`
- `backend/tests/unit/test_quarter_derivation.py`
- `backend/tests/unit/test_metrics_calculator.py`
- `backend/tests/integration/test_sec_to_metrics_pipeline.py`
- `backend/tests/integration/test_sec_import_idempotency.py`
- `backend/tests/integration/test_point_in_time_metrics_postgres.py`

Os testes usam fixtures e/ou bases de dados de teste. Não implicam importação ou alteração de dados reais de produção.
