# Monitoring and Alert Delivery

**Estado: IN PROGRESS — alertas on-demand, schema PostgreSQL e primitivas transacionais da fila estão implementados; worker e scheduler ainda não estão ativos.**

O fluxo atual de alertas está associado ao domínio de Investment Thesis e é exposto em `app/api/v1/endpoints/thesis.py`. A API permite acionar avaliação/monitorização, persistir alertas e registar eventos de estado para revisão.

A migration `0026_thesis_monitoring_jobs` e o modelo `ThesisMonitoringJob` introduzem a base PostgreSQL para jobs duráveis, com chave de idempotência, tentativas limitadas, agendamento e leases. O serviço `job_queue.py` acrescenta enqueue com validação de tenant, claim concorrente com `FOR UPDATE SKIP LOCKED`, recuperação de leases, conclusão e retries com backoff limitado. As funções não fazem commit: o worker deverá confirmar o claim antes de executar o handler. Ainda não existe scheduler, background worker, trigger automático após ingestão de métricas ou recibos de entrega.

Não assumir que os alertas são processados ou enviados automaticamente quando os dados mudam. Não estão configurados canais externos de notificação.
