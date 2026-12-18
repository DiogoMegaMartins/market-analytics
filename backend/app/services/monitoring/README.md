# Monitoring and Alert Delivery

**Estado: IN PROGRESS — produtor automático, fila PostgreSQL, worker standalone, outbox durável, inbox in-app, reconciliação tenant-scoped e métricas operacionais implementados; deployment de produção e canais externos continuam pendentes.**

A API mantém o endpoint on-demand `POST /thesis/{thesis_id}/monitor`. A fila de jobs durável suporta enqueue idempotente, claim concorrente com `FOR UPDATE SKIP LOCKED`, leases, recuperação e retries. A outbox de notificações usa o mesmo padrão de claim/lease, com tentativas limitadas, backoff exponencial com jitter e estado terminal `FAILED`.

O worker pode ser executado separadamente no backend com:

```bash
python -m app.services.monitoring.worker
```

Configuração opcional:
- `THESIS_MONITORING_WORKER_ID`: identificador estável do processo (gerado se omitido).
- `THESIS_MONITORING_POLL_SECONDS`: intervalo de polling (predefinição 2 segundos).
- `THESIS_MONITORING_LEASE_SECONDS`: duração do lease (predefinição 300 segundos).

O worker **não é iniciado pelo processo API**. O cálculo anual de métricas enfileira automaticamente um job por tese ativa e versão atual, na mesma transação PostgreSQL do `FinancialMetricRun`. A chave idempotente associa o job ao run e à versão da tese. O endpoint on-demand continua disponível. O claim é confirmado antes do handler; o handler e a conclusão/falha usam transações separadas. A execução é limitada à versão de tese e à empresa gravadas no job. Erros persistidos são códigos sanitizados, não mensagens de exceção.

## Periodic reconciliation

A reconciliação é um comando tenant-scoped e bounded. Deve ser agendada externamente uma vez por empresa, sem fazer um scan global a cada polling:

```bash
# Um lote (predefinição)
python -m app.services.monitoring.reconcile --company-id <COMPANY_UUID> --limit 100

# Paginação completa, mantendo o mesmo metric_run_id em todos os lotes
python -m app.services.monitoring.reconcile --company-id <COMPANY_UUID> --all-pages --limit 500 --max-batches 100
```

O modo `--all-pages` confirma cada lote numa transação separada e fixa o `metric_run_id` escolhido no primeiro lote, evitando misturar runs se uma nova ingestão ocorrer durante a paginação. O limite permitido é 1–500 teses por lote e 1–1000 lotes por invocação. A saída agregada contém `complete` e `next_after_thesis_id`; se `complete=false`, o scheduler deve persistir o cursor e continuar mais tarde com o mesmo `--metric-run-id` e `--after-thesis-id`. A chave idempotente é a mesma do produtor normal (`metric-run:{run_id}:version:{version_id}`), pelo que a reconciliação repara enqueues em falta sem duplicar jobs já existentes. O comando não descobre empresas nem percorre tenants por si: cada scheduler deve receber um company ID explícito e manter estado/cursor por empresa.

Existe um exemplo Kubernetes em `deploy/monitoring/kubernetes/monitoring-runtime.example.yaml`. Tanto o Deployment do worker (`replicas: 0`) como o CronJob (`suspend: true`) vêm desativados. Antes de ativar, substituir a imagem por uma tag/digest aprovado, criar o ConfigMap com um único `company-id` e o Secret runtime com `DATABASE_URL` e `SECRET_KEY`. Criar uma instância do CronJob por empresa; não partilhar cursores entre empresas. O exemplo executa no máximo 100 lotes por invocação e impede execuções sobrepostas. Se a saída indicar `complete=false`, guardar o cursor para uma continuação controlada; não reiniciar a paginação desde o início para uma empresa que exceda o limite.

Os eventos gerados pelo worker usam `actor_user_id = NULL` para não atribuir falsamente ações automáticas a um utilizador. Eventos iniciados por utilizadores continuam a registar o respetivo ator. Alertas são determinísticos e exigem revisão humana; não há invalidação automática de teses nem canais externos de notificação. Quando um alerta novo é criado (pelo worker ou endpoint on-demand), a mesma transação grava uma intenção de entrega na `thesis_notification_outbox` para o proprietário da tese e membros ativos `ADMIN` da empresa. A chave única `(alert_id, recipient_user_id)` evita duplicados. O worker reclama itens com `FOR UPDATE SKIP LOCKED`; cada tentativa tem lease, contador limitado e backoff exponencial com jitter. Depois de confirmar novamente a associação ativa do destinatário à empresa, a entrega cria o recibo na inbox e marca a outbox como `SENT` na mesma transação. Perda de autorização termina em `FAILED` sem revelar conteúdo. Falhas transitórias ficam em `RETRY`; leases expirados são recuperáveis por outro worker. `SENT` significa que o recibo está persistido e disponível na inbox interna; não significa envio por email/SMS/push. A outbox está preparada apenas para entrega in-app; providers externos continuam fora do âmbito e desligados.

## Queue metrics

O endpoint Prometheus `GET /metrics` inclui agora métricas agregadas da fila, consultadas diretamente no PostgreSQL:
- `market_analytics_monitoring_queue_jobs{state}`: jobs por estado, com estados fixos `pending`, `processing`, `retry`, `completed` e `dead`.
- `market_analytics_monitoring_queue_oldest_ready_age_seconds`: idade do job mais antigo pronto para processamento.
- `market_analytics_monitoring_queue_expired_leases`: jobs em processamento com lease expirado.
- `market_analytics_monitoring_queue_database_up`: indica se foi possível consultar a fila.
- `market_analytics_notification_outbox_jobs{state}`: itens de outbox por estado (`pending`, `processing`, `retry`, `sent`, `failed`).
- `market_analytics_notification_outbox_oldest_ready_age_seconds`: idade do item de outbox pronto mais antigo.
- `market_analytics_notification_outbox_expired_leases`: leases expirados na outbox.

As métricas não incluem IDs de empresas, teses, utilizadores ou jobs. Se a base de dados estiver indisponível, o endpoint continua a devolver as restantes métricas e assinala `database_up = 0` para a fila. A consulta é global e agregada, não altera estados nem reclama jobs nem itens de outbox.

Para execução local integrada, pode iniciar o serviço Compose opcional com `docker compose --profile monitoring -f docker-compose.app.yml up --build -d`. Sem esse perfil, o worker não arranca. A inbox autenticada está disponível em `GET /thesis/companies/{company_id}/notifications`; `PATCH /thesis/companies/{company_id}/notifications/{notification_id}/read` marca a leitura. O utilizador só consulta os próprios recibos e a rota confirma a empresa da tese. Ainda não existe deployment do worker em produção nem canais externos de notificação. A fila pode acumular jobs até existir um worker ativo; a API não os processa em background.
