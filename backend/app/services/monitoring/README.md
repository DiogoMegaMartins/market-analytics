# Monitoring and Alert Delivery

**Estado: PARTIAL — persistência e fluxo de alertas associados a teses existem; serviço autónomo de monitorização/entrega não está implementado.**

O fluxo atual de alertas está associado ao domínio de Investment Thesis e é exposto em `app/api/v1/endpoints/thesis.py`. A API permite acionar avaliação/monitorização, persistir alertas e registar eventos de estado para revisão.

Esta implementação não inclui um scheduler/background worker autónomo, garantias de execução periódica, canais de notificação externos, retries de entrega ou observabilidade de entregas. Não assumir que os alertas são enviados automaticamente quando os dados mudam.
