# Investment Thesis

Existe uma implementação funcional do núcleo de teses de investimento:

- criação e consulta de teses por empresa;
- versões imutáveis do conteúdo, com pressupostos, riscos e referências de evidência;
- ligações de evidência a candidatos de Business Quality ou resultados de métricas;
- avaliação determinística de pressupostos explícitos contra métricas anuais;
- registo de decisões do analista e eventos da tese;
- criação e acompanhamento de alertas persistidos, com histórico de transições de estado.

A avaliação distingue ausência de dados, necessidade de revisão, candidato a quebra e ausência de quebra detetada. Uma quebra de limiar não invalida automaticamente a tese: a revisão e decisão permanecem humanas. Não são geradas recomendações de investimento.

A monitorização é acionada através dos endpoints da API; não existe aqui um scheduler autónomo nem entrega externa contínua de notificações. Ver também `app/api/v1/endpoints/thesis.py` e os modelos `thesis.py`, `thesis_evidence.py` e `thesis_alert.py`.
