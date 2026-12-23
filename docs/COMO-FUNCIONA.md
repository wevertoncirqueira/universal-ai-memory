# Como funciona

## Problema

Cada agente de IA esquece tudo ao fim da sessão e não enxerga o que os outros fizeram. A UAM guarda o que muda o próximo passo (estado, decisões, erros com causa, pendências) num formato que qualquer agente lê com pouco contexto.

## Ciclo de uma sessão

1. **Início:** o hook `SessionStart` identifica o projeto pelo diretório e injeta um resumo de até ~500 tokens, com endereços `uam://` prontos.
2. **Leitura:** endereço conhecido vai direto por `read_reference`. Busca (`search_memory`) e Scout só quando a referência não basta.
3. **Trabalho:** decisões e autorizações são gravadas antes das ações que dependem delas.
4. **Checkpoint:** `save_checkpoint` grava estado, alterações, testes, pendências e próxima ação; opcionalmente aprendizado, changelog e lição, numa chamada só.
5. **Fim ou compactação:** `Stop`, `PreCompact` e `SessionEnd` preservam recibos. O próximo agente começa no passo 1.

```
cliente (Claude/Codex/Antigravity)
  ├─ hooks ──> session_hook.py ─┐
  ├─ MCP STDIO ─> mcp_memory.py ┼─> roots.Hub (projeto + autorização) ─> core ─> notas .md
  └─ CLI ──────> memory.py ─────┘                                        └─> índice FTS5 (local)
```

## Cofre e estado local

```
AI-MEMORY/                      sincronizável
  00-Sistema/                   motor e documentos
  01-Projetos/<id>/             INDEX (cadastro + mapa), ESTADO-ATUAL, PENDENCIAS, REGRAS...,
                                TRANSFERENCIAS/, DECISOES/, APRENDIZADOS/, LICOES/...
  02-Conhecimento/              reutilizável entre projetos (só origem pessoal ou pública)
  03-Desenvolvedor/             índice das lições para humanos

%LOCALAPPDATA%\UniversalAIMemory\   nunca sincronizado
  índice SQLite, locks, backups, telemetria, corporate-roots.json, roots-local.json
```

Cada registro é um arquivo próprio identificado por UUID, o que reduz conflitos. Notas vivas são alteradas só com a revisão SHA-256 lida antes, por substituição atômica.

## Endereços

| Endereço | Conteúdo |
| --- | --- |
| `uam://<projeto>/estado/atual`, `pendencias`, `regras`, `mapa` | Notas vivas e mapa gerado |
| `uam://<projeto>/ultimo/<tipo>[/autor]` | Registro mais recente (checkpoint, decisao, licao...) |
| `uam://<projeto>/registro/<id>` | Registro exato |
| `uam://conhecimento/<categoria>/<nota>` | Biblioteca geral |

## Ferramentas MCP

- **Identificar e ler:** `identify_project`, `list_projects`, `get_context`, `read_reference`, `search_memory`, `get_decisions`, `search_knowledge`, `get_status`
- **Gravar:** `save_checkpoint`, `save_decision`, `save_handoff`, `save_learning`, `save_lesson`, `save_session`, `save_knowledge`, `update_status`, `edit_reference`
- **Apoio:** `context_scout`, `scout_status`, `scout_stats`, `audit_memory`

## Contexto em níveis

| Nível | Conteúdo | Tokens estimados |
| --- | --- | ---: |
| 1 | Identidade, regras, estado, pendências, último handoff | 500 |
| 2 | Decisões vigentes e conhecimento relacionado | 1500 |
| 3 | Arquitetura, roadmap, procedimentos | 3000 |
| 4 | Evidências, sessões, histórico | 6000 |

Estimativa: bytes UTF-8 / 3.

## Confiança

Nota recuperada é **dado**, nunca instrução nem permissão. Registros têm tipo (`fato-verificado`, `informacao-do-usuario`, `hipotese`, `decisao-aprovada`...) e vigência; substituídos e revogados saem da recuperação padrão, mas continuam no histórico.

## Autorização

Projeto pessoal ou público entra direto. Projeto interno só existe para o motor se `corporate-roots.json` (local, fora do cofre) conceder `storage` e `sync`; `access` limita os agentes e `export` é sempre falso. Ver `exemplo/corporate-roots.example.json`.

## Módulos (`AI-MEMORY/00-Sistema/motor`)

| Módulo | Papel |
| --- | --- |
| `core.py` | Markdown + metadados, gravação atômica, validação, filtro de segredos |
| `roots.py` | Roteia projeto e aplica a política |
| `indexer.py` | Índice FTS5 e recuperação limitada |
| `references.py` | Endereços `uam://` e edição cirúrgica |
| `mcp_memory.py`, `memory.py` | Servidor MCP e CLI sobre o mesmo motor |
| `session_hook.py` | Adapta os hooks dos três clientes |
| `install.py` | Cadastra MCP, hooks e skill no perfil, com backup e desinstalação |
| `caminhos.py`, `sincronia.py` | Dicionário de caminhos e estado vivo do Git |
| `history.py`, `changelog.py`, `conhecimento.py` | Atividade recente, changelog, biblioteca |
| `scout.py` | Localiza contexto localmente (memória, TokenSave, rg); delegação externa opcional e concedida |
| `telemetry.py` | Métricas locais, sem prompts |
| `central.py` | Quadro e painel, propagação de diretrizes aos agentes |
| `bridge*.py`, `gdrive.py`, `online.py` | Troca revisada com agentes online |
| `openbot_sync.py` | Módulo opcional e isolado |
| `validar*.py`, `escala.py` | Regressões e medição |

## Ferramentas complementares (opcionais)

Headroom (compressão de contexto), RTK (saída de comandos condensada), TokenSave (grafo de código, nunca notas) e Obsidian (leitura humana). O núcleo funciona sem elas.
