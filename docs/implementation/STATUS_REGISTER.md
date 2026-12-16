# Registo de estado da implementação

Este registo descreve o estado observado no código e nos testes do repositório, e não o estado de um scaffold inicial. "Core implementado" significa que existem implementação e testes identificáveis; não significa produção pronta, cobertura completa ou validação de todos os casos financeiros.

| Domínio | Estado observado | Evidência no repositório | Limites conhecidos / trabalho pendente |
|---|---|---|---|
| Foundation | CORE IMPLEMENTED | Configuração, observabilidade, aplicação API, frontend, Docker e workflows CI | Continuar validação operacional e hardening antes de produção. |
| Database / Alembic | CORE IMPLEMENTED | Modelos SQLAlchemy, cadeia de migrações Alembic e testes PostgreSQL de migração | Validar cada alteração futura em CI; integrações externas continuam fora do âmbito desta validação. |
| Asset / SEC identity | CORE IMPLEMENTED | Registo de empresas/ativos, resolução de identidade SEC, classificação SIC e endpoints de identidade | Cobertura de universo, múltiplas classes/listings e reconciliação global ainda são incompletas. |
| Financial data pipeline | CORE IMPLEMENTED | Importação SEC Company Facts, preservação de payload raw, factos reportados/normalizados, lineage, resolução e derivação trimestral | A precisão de `filed_at` é diária; a disponibilidade intradiária não é reconstruída. Validar tags, unidades, moedas e calendários fiscais adicionais. |
| Metrics / Data quality | CORE IMPLEMENTED (ÂMBITO LIMITADO) | Cálculo anual, persistência de MetricRuns/resultados, lineage, findings de qualidade e testes SEC→metrics | O Metrics Engine calcula métricas anuais; a derivação trimestral é um serviço separado e ainda exige validação da integração downstream. CAPEX e regras contabilísticas permanecem conservadores. |
| Sector-specific engines | PARTIAL | Componentes de Business Quality e avaliação/evidência existem | Não há evidência suficiente de motores financeiros completos e validados para Banking, Insurance, REIT e Software. |
| Valuation / Decision | CORE IMPLEMENTED (DCF V1) | FCFF DCF, cenários Bear/Base/Bull, sensibilidades, persistência de snapshots e comparação de avaliações | Sem dados de mercado/previsões automáticas, sem métodos especializados por setor e sem recomendação automática. Revisão do analista obrigatória. |
| Research / AI | PARTIAL | Research brief, copilot com citações limitadas à evidência fornecida e adaptador OpenAI opcional | Provider desativado por omissão; avaliação de qualidade, governance, privacidade e operação de produção ainda necessárias. Não produz recomendação de investimento. |
| Investment thesis | CORE IMPLEMENTED | Teses versionadas, pressupostos, ligações a evidência, avaliação determinística, decisões e eventos | Uma quebra de limiar é apenas candidata a revisão; não invalida automaticamente uma tese. |
| Monitoring / alerts | PARTIAL — EXECUÇÃO DURÁVEL, RECONCILIAÇÃO BOUNDED E INBOX IN-APP IMPLEMENTADAS | Queue PostgreSQL idempotente, worker standalone com leases/heartbeat/retries, enqueue automático, CLI de reconciliação company-scoped com keyset pagination, métricas agregadas da fila, alertas auditáveis e recibos in-app idempotentes por destinatário, com inbox autenticada; runbook em `docs/operations/thesis-monitoring.md` | Falta configurar scheduler e deployment supervisionado no hosting escolhido, validar operação no ambiente alvo e executar drills de recuperação. Sem email/SMS/push/webhooks e sem ativação automática de teses. |
| Portfolio | CORE IMPLEMENTED | Ledger, posições/snapshots, TWR, MWR, benchmarks, qualidade de valorização, endpoints e workspace | A cobertura E2E browser de toda a jornada ainda é limitada; não confundir com backtesting. |
| Backtesting | NOT IMPLEMENTED | Apenas fronteira documental/README | Falta motor de simulação, custos, universo point-in-time e validação contra look-ahead/survivorship bias. |
| Macro / Market data | NOT IMPLEMENTED | Apenas fronteiras documentais/README para macro e market data | Faltam fornecedores, vintages, preços, FX e corporate actions integrados. |
| Identity / access | CORE IMPLEMENTED | Autenticação, sessões, RBAC, auditoria, rate limits, acesso por empresa e testes multi-tenant | Rever continuamente autorização, recuperação de sessão e cobertura por rota. |
| Billing / entitlements | NOT IMPLEMENTED | Apenas fronteiras documentais/README | Faltam planos, quotas/metering, integração de billing e webhooks. |
| Frontend | PARTIAL | Workspaces de Portfolio e Valuation, seletor de empresa/ativo e outras superfícies funcionais | Várias áreas de produto permanecem apenas documentadas ou incompletas; validar jornadas completas com API real. |
| Testing / security | CORE IMPLEMENTED (BASE DE VALIDAÇÃO) | Unit tests, PostgreSQL integration, authenticated HTTP acceptance, browser E2E, audits e scans de imagens | Os testes browser de seleção de empresa/ativo usam fixtures de API; não são E2E browser com backend autenticado live. Os workflows Neon e publicação de imagens podem ser ignorados conforme condições do CI. |

## Interpretação da validação

- Os testes PostgreSQL e authenticated acceptance usam uma base de dados descartável no CI; não implicam acesso ou alterações à base de dados de produção.
- Os testes browser E2E validam a integração da interface com respostas controladas quando indicado pelos testes; não devem ser descritos como autenticação browser ponta-a-ponta contra um backend live.
- Os estados acima são uma fotografia de implementação, não uma declaração de prontidão para produção.
- Riscos de point-in-time, lineage, consistência contabilística, cobertura setorial, licenças de dados e enviesamentos de backtesting continuam sujeitos a validação específica.

Última revisão: 2026-12-11.
