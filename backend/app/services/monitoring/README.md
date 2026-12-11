# Monitoring and Alert Delivery

**Estado: IN PROGRESS — produtor automático, fila PostgreSQL e worker standalone implementados; deployment de produção e entrega externa de alertas continuam pendentes.**

A API mantém o endpoint on-demand `POST /thesis/{thesis_id}/monitor`. A fila durável suporta enqueue idempotente, claim concorrente com `FOR UPDATE SKIP LOCKED`, leases, recuperação e retries.

O worker pode ser executado separadamente no backend com:

```bash
python -m app.services.monitoring.worker
```

Configuração opcional:
- `THESIS_MONITORING_WORKER_ID`: identificador estável do processo (gerado se omitido).
- `THESIS_MONITORING_POLL_SECONDS`: intervalo de polling (predefinição 2 segundos).
- `THESIS_MONITORING_LEASE_SECONDS`: duração do lease (predefinição 300 segundos).

O worker **não é iniciado pelo processo API**. O cálculo anual de métricas enfileira automaticamente um job por tese ativa e versão atual, na mesma transação PostgreSQL do `FinancialMetricRun`. A chave idempotente associa o job ao run e à versão da tese. O endpoint on-demand continua disponível. O claim é confirmado antes do handler; o handler e a conclusão/falha usam transações separadas. A execução é limitada à versão de tese e à empresa gravadas no job. Erros persistidos são códigos sanitizados, não mensagens de exceção.

Os eventos gerados pelo worker usam `actor_user_id = NULL` para não atribuir falsamente ações automáticas a um utilizador. Eventos iniciados por utilizadores continuam a registar o respetivo ator. Alertas são determinísticos e exigem revisão humana; não há invalidação automática de teses nem canais externos de notificação.

Para execução local integrada, pode iniciar o serviço Compose opcional com `docker compose --profile monitoring -f docker-compose.app.yml up --build -d`. Sem esse perfil, o worker não arranca. Ainda não existe deployment do worker em produção, delivery receipts ou canais externos de notificação. A fila pode acumular jobs até existir um worker ativo; a API não os processa em background.
