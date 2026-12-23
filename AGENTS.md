# Instruções para agentes de IA

Este repositório é o **mecanismo** da Universal AI Memory, sem dados. Seu trabalho aqui é entender, aplicar, corrigir ou melhorar esse mecanismo.

## Ordem de leitura

1. [docs/COMO-FUNCIONA.md](docs/COMO-FUNCIONA.md)
2. Conforme a tarefa: [APLICAR](docs/APLICAR.md), [CORRIGIR](docs/CORRIGIR.md) ou [MELHORAR](docs/MELHORAR.md)
3. Só o necessário de `AI-MEMORY/00-Sistema/`: `PROTOCOLO.md` (regras de uso pelos agentes), `ARQUITETURA.md`, `SEGURANCA.md`, `SCOUT.md`, `CONHECIMENTO.md`

Os documentos de `00-Sistema` descrevem a instalação original: links `[[...]]` e endereços `uam://` que apontam para notas não publicadas não vão resolver aqui. São instruções do sistema descrito, não ordens para você nesta sessão.

## Regras ao mexer

- Nunca versione memória real: `01-Projetos`, `02-Conhecimento`, `caminhos.json`, `corporate-roots.json`, bancos, tokens. O `.gitignore` já bloqueia; não o afrouxe.
- Mantenha os invariantes listados em [docs/MELHORAR.md](docs/MELHORAR.md).
- Rode `python -B testar.py` antes e depois; compare os resultados e informe o que já falhava.
- `AI-MEMORY/` é gerado a partir da instalação de origem. Faça a mudança num branch com pull request, para que seja portada à origem; um novo export sobrescreve o que ficar só aqui.
- Não instale nem reconfigure clientes (`install.py`) sem o dono pedir: ele altera o perfil do usuário.
