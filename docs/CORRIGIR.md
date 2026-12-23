# Como diagnosticar e corrigir

## Testes

```powershell
python -B testar.py
```

Roda as suítes sintéticas e um ciclo de ponta a ponta (cadastro, checkpoint pela CLI, leitura pelo MCP) em diretório temporário. Não chama modelos.

| Fora do `testar.py` | Por quê |
| --- | --- |
| `validar_conhecimento.py` | 9 das 44 verificações exigem o cofre real com projetos cadastrados |
| `validar_caminhos.py` | Lê o `caminhos.json` real e exige os diretórios no disco |
| `validar_unificado.py`, parte B | Confere uma instalação migrada específica |
| `validar_clientes.py` | Abre sessões reais dos clientes e consome modelo |

## Diagnóstico de uma instalação

```powershell
& '.\AI-MEMORY\00-Sistema\scripts\diagnostico.ps1'
```

| Sintoma | Onde olhar |
| --- | --- |
| Projeto não identificado | Cadastro no `INDEX.md`; caminho mais específico vence; ambiguidade é recusada |
| Projeto interno some | `corporate-roots.json`: `storage` e `sync` explícitos |
| Mudança no código sem efeito | MCP e hooks só recarregam em sessão nova |
| "fora do cofre e do OneDrive" | O diretório local está dentro do cofre, da pasta-mãe dele ou da nuvem |
| "Possível segredo" | Filtro `SECRET` em `core.py`; remova o segredo do texto |
| Busca desatualizada | `memory reindex`; o índice é descartável |

## Problemas conhecidos (23/12/2026)

1. **Scout sem ripgrep:** na máquina de origem, sem `rg` no PATH, `validar_scout.py` aprova 87/96 (grupos R1, C2 a C7, H2, H4). O CI instala ripgrep para conferir; veja o resultado da aba Actions.
2. **Limpeza intermitente:** `validar.py` passa em todas as verificações, mas às vezes cai ao apagar o diretório temporário (`WinError 32` ou `145`, arquivo ainda preso). `testar.py` mostra como aviso. A causa provável é um processo de fundo ainda usando `telemetry.sqlite3` (não confirmada).
3. **Testes presos à instalação:** IDs de projetos e um manifesto de migração estão fixos em alguns validadores.
4. **Só Windows:** `LOCALAPPDATA`, DPAPI e PowerShell.

## Método

Reproduza com o menor teste, confirme se o processo recarregou o código atual, corrija na causa (`core`, `roots`, `references` são compartilhados por CLI, MCP e hooks), acrescente a verificação no validador da área e rode `testar.py`.
