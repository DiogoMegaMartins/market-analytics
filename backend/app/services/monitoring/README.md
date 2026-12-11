# Monitoring and Alert Delivery

**Estado: IN PROGRESS — alertas on-demand e persistência de jobs estão implementadas; serviço de fila e worker ainda não estão ativos.**

O fluxo atual de alertas está associado ao domínio de Investment Thesis e é exposto em `app/api/v1/endpoints/thesis.py`. A API permite acionar avaliação/monitorização, persistir alertas e registar eventos de estado para revisão.

A migration `0026_thesis_monitoring_jobs` e o modelo `ThesisMonitoringJob` introduzem a base PostgreSQL para jobs duráveis, com chave de idempotência, tentativas limitadas, agendamento e leases. Esta camada ainda não inclui operações de enqueue/claim/retry, scheduler, background worker, trigger automático após ingestão de métricas ou recibos de entrega.

Não assumir que os alertas são processados ou enviados automaticamente quando os dados mudam. Não estão configurados canais externos de notificação.
