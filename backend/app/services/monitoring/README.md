# Monitoring and Alert Delivery

**Estado: IN PROGRESS — fila PostgreSQL e worker standalone implementados; deployment e ativação operacional continuam pendentes.**

A API mantém o endpoint on-demand `POST /thesis/{thesis_id}/monitor`. A fila durável suporta enqueue idempotente, claim concorrente com `FOR UPDATE SKIP LOCKED`, leases, recuperação e retries.

O worker pode ser executado separadamente no backend com:

```bash
python -m app.services.monitoring.worker
```

Configuração opcional:
- `THESIS_MONITORING_WORKER_ID`: identificador estável do processo (gerado se omitido).
- `THESIS_MONITORING_POLL_SECONDS`: intervalo de polling (predefinição 2 segundos).
- `THESIS_MONITORING_LEASE_SECONDS`: duração do lease (predefinição 300 segundos).

O worker **não é iniciado pelo processo API** e não cria jobs automaticamente. Um produtor tem de inserir jobs explicitamente. O claim é confirmado antes do handler; o handler e a conclusão/falha usam transações separadas. A execução é limitada à versão de tese e à empresa gravadas no job. Erros persistidos são códigos sanitizados, não mensagens de exceção.

Os eventos gerados pelo worker usam `actor_user_id = NULL` para não atribuir falsamente ações automáticas a um utilizador. Eventos iniciados por utilizadores continuam a registar o respetivo ator. Alertas são determinísticos e exigem revisão humana; não há invalidação automática de teses nem canais externos de notificação.

Ainda não existe trigger automático após ingestão de métricas, scheduler, deployment de um processo worker em produção ou delivery receipts. Não assumir processamento automático até o worker ser explicitamente implementado no deployment e existir um produtor de jobs.
