# Identity and Asset Resolution

Esta pasta contém serviços de identidade de empresas/ativos com foco na resolução SEC e classificação SIC:

- `sec_identity.py`: resolução e verificação de identidade a partir de identificadores SEC;
- `sic_classification.py`: classificação SIC e respetiva utilização no domínio;
- os modelos de empresa/ativo e os endpoints de identidade encontram-se em `app/models/identity.py` e `app/api/v1/endpoints/identity.py`.

A autenticação de utilizadores, sessões e controlos RBAC não está implementada nesta pasta: encontra-se nos endpoints de autenticação, dependências de autorização e `app/services/auth/security.py`, com migrações próprias e testes de segurança/multi-tenant.

O âmbito atual fornece uma base de identidade registada; não equivale a um universo global completo, nem resolve todas as relações entre emitentes, classes de ações e listings.
