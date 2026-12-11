# Financial Metrics Engine

## Âmbito atual

`FinancialMetricsService.calculate_annual` calcula métricas anuais a partir de observações `NormalizedFinancialFact` do período `ANNUAL`. A seleção aplica a política temporal solicitada e escolhe versões elegíveis por métrica/unidade/moeda. O serviço persiste MetricRuns, resultados, lineage explícito para os factos usados e findings de qualidade.

As métricas incluem margens operacionais e líquidas, margem OCF, FCF, margem FCF e crescimento de receita face ao ano anterior. Os cálculos usam `Decimal`; valores ausentes não são tratados como zero. Conflitos de unidade, moeda, período, duplicados ou qualidade bloqueiam/requerem revisão em vez de serem resolvidos silenciosamente.

## CAPEX e qualidade

CAPEX é esperado como magnitude positiva. Valores negativos não são convertidos com `abs()`; o FCF afetado fica inválido/indisponível até existir uma regra de normalização explícita, versionada e suportada por evidência. As regras atuais são controlos conservadores, não um modelo completo de qualidade contabilística nem um detector de fraude.

## Derivação trimestral separada

`FinancialQuarterDerivationService` está versionado como `quarter-derivation-v1.1` e deriva:
- Q2 = Q2 YTD − Q1;
- Q3 = Q3 YTD − Q2 YTD;
- Q4 = FY − Q3 YTD.

A derivação valida empresa, métrica, ano fiscal, unidade, moeda, período, datas de início e ordem cronológica, preserva as observações reportadas e cria lineage para as fontes. Suporta seleção temporal dos inputs com `LATEST_RESTATED` ou `AS_KNOWN_AT`. Este serviço não significa que o Metrics Engine já calcule todas as métricas trimestrais: `calculate_annual` continua limitado a períodos anuais.

## Point-in-time

`AS_KNOWN_AT` filtra pela data `filed_at` e usa `available_at` para ordenar versões. Como `filed_at` tem granularidade diária, não é possível reconstruir a disponibilidade intradiária a partir dos dados atuais. Esta limitação deve ser considerada em backtests e análises históricas.

Versão do motor de métricas: `financial-metrics-v1.0`.
