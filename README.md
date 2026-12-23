# Universal AI Memory (UAM)

Memória persistente e compartilhada entre agentes de IA (Claude Code, Codex, Antigravity). Um agente registra o que fez e decidiu; outro, em outra sessão ou de outro fornecedor, continua dali sem reler conversas.

**Se você é uma IA lendo este repositório, comece por [AGENTS.md](AGENTS.md).**

## A ideia em um minuto

- **Fonte de verdade = notas Markdown** com metadados, num cofre local (navegável no Obsidian).
- **Índice = SQLite FTS5 descartável**, reconstruído a partir das notas.
- **Acesso = servidor MCP por STDIO** (ou CLI), com endereços diretos `uam://projeto/assunto`.
- **Automação = hooks** dos clientes entregam contexto curto no início da sessão e preservam checkpoints no fim.
- **Economia = contexto em níveis** (500 a 6000 tokens estimados); endereço conhecido é lido direto, sem busca.
- **Segurança = negação por padrão** para projetos internos, com quatro autorizações separadas e exportação sempre bloqueada.

Só usa a biblioteca padrão do Python (3.11+). Sem servidor de rede, banco externo ou chamada a modelo no núcleo.

## Mapa

| Caminho | O que é |
| --- | --- |
| [docs/COMO-FUNCIONA.md](docs/COMO-FUNCIONA.md) | Mecanismos, fluxo de uma sessão e módulos |
| [docs/APLICAR.md](docs/APLICAR.md) | Como instalar e adotar do zero |
| [docs/CORRIGIR.md](docs/CORRIGIR.md) | Testes, diagnóstico e problemas conhecidos |
| [docs/MELHORAR.md](docs/MELHORAR.md) | Invariantes e melhorias candidatas |
| `AI-MEMORY/00-Sistema/motor/` | Motor, servidor MCP, hooks, instalador e validadores |
| `AI-MEMORY/00-Sistema/*.md` | Documentos normativos (protocolo, arquitetura, segurança...) |
| `AI-MEMORY/00-Sistema/scripts/`, `visao/` | Atalhos PowerShell e painel visual |
| `AI-MEMORY/05-Templates/` | Skills e modelos usados pelo instalador |
| `exemplo/` | Modelos de configuração local |
| `testar.py` | Testes portáveis com dados sintéticos |

## Início rápido (Windows, PowerShell)

```powershell
python -B testar.py
```

Depois siga [docs/APLICAR.md](docs/APLICAR.md).

## O que este repositório não contém

Nenhuma memória real: sem projetos, registros, conhecimento acumulado, caminhos de máquina, políticas de autorização ou credenciais. Nomes internos que apareciam no código e nos testes foram trocados por genéricos (`erp`, `portal-demo`, `catalogo-casas`, `acme`, `paas`).

## Estado

Publicado em 23/12/2026 a partir de uma instalação em uso (motor MCP 1.6.0). Testado em Windows; outros sistemas não foram testados. O procedimento completo de instalação nunca foi executado numa segunda máquina.

Uso privado. Sem licença de distribuição.
