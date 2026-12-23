# Arquitetura

- O cadastro é distribuído em notas INDEX para reduzir conflitos de um único registro central. Caminhos do repositório são metadados e a aplicação não lê código nem notas fora da raiz.
- Cada registro histórico é Markdown independente, identificado por UUID. Estado mutável usa SHA-256 e substituição atômica. O Markdown mantém categorias e referências auditáveis.
- O índice SQLite FTS5 local é reconstruível. A recuperação verifica os metadados do sistema de arquivos no projeto consultado e lê o conteúdo das notas alteradas. A auditoria revalida os hashes. BM25 ranqueia trechos com tokenizer Unicode e expansão determinística de termos. O motor funciona com a biblioteca padrão e SQLite.
- CLI e servidor STDIO compartilham o mesmo motor. O servidor confirma formatos e escopo, limita resultados e mantém o JSON-RPC em stdout.
- A API Python `Memory(root=..., policy=...)` aceita outra raiz. Projetos internos exigem sempre a política local de autorização.
- A fonte da skill está em [[05-Templates/universal-ai-memory/SKILL]]. O instalador gera duas cópias equivalentes com caminho resolvido.
- `session_hook.py` adapta `SessionStart`, `PreCompact`, `Stop` e `SessionEnd` dos dois clientes. Usa somente os campos de evento, ID e diretório. O hook de início injeta um orçamento pequeno. Os hooks de ciclo de vida preservam recibos locais do checkpoint disponível. `save_checkpoint` grava um único registro Markdown idempotente com as cinco seções do handoff.
- O estado operacional local usa `%LOCALAPPDATA%\UniversalAIMemory` e um identificador por cofre. Manifestos SHA-256 permitem verificar backups sem ler o conteúdo dos perfis. Arquivos operacionais ficam fora da sincronização.
- Front matter suportado: pares de nível superior com escalares ou arrays em sintaxe JSON, que também é YAML. Preserve o formato ao editar propriedades usadas pelo motor.

## Cofre único e autorizações (v1.2)

Todos os projetos, pessoais, corporativos e de laboratório, ficam na raiz canônica `AI-MEMORY`, em `01-Projetos/<id>`. `roots.Hub` roteia por ID de projeto ou diretório de trabalho (ancestral cadastrado mais específico) e cada pedido recupera somente a memória do projeto identificado. O índice SQLite, os locks, os backups e a trilha de acesso ficam em `<local>/<hash da raiz>`, fora do cofre.

A classificação (`pessoal`, `publica`, `interna`...) descreve a confidencialidade e não escolhe a raiz. Quatro autorizações independentes, por projeto, vêm da política local `corporate-roots.json` (fora de qualquer cofre sincronizado): armazenamento (`storage`), sincronização (`sync`, exigida porque o cofre fica em OneDrive), acesso (`access`, por agente) e exportação (`export`, sempre negada). Sem entrada válida, um projeto interno não é cadastrado, indexado nem roteado (negação por padrão). Uma nota nunca concede permissão.

Raízes adicionais isoladas continuam suportadas como capacidade opcional (`roots` na mesma política, `exclusive`); nenhuma é exigida. A CLI aceita `--root` nos comandos administrativos e `roots` lista as autorizações vigentes. Níveis de contexto: ver Recuperação progressiva.

## Recuperação progressiva (antigo RECUPERACAO-CONTEXTO)

| Nível | Conteúdo | Orçamento |
| --- | --- | ---: |
| 1 | Identidade, regras, estado, pendências e último handoff vigente | 500 |
| 2 | Decisões vigentes relacionadas e conhecimento por categoria | 1.500 |
| 3 | Arquitetura, roadmap e procedimentos | 3.000 |
| 4 | Evidências, pesquisas, sessões e histórico por consulta | 6.000 |

O diretório absoluto resolve o cadastro autorizado mais específico. O nível 1 amostra regras, estado e continuidade antes de outros detalhes. Em níveis maiores, use `task` no MCP ou `--task` na CLI para priorizar categorias de diagnóstico, implementação, pesquisa ou retomada. A busca usa SQLite FTS5 com BM25, diacríticos normalizados, sinônimos portugueses explícitos e desempate por referência e data. O índice é filtrado por projeto e classificação.

O histórico vem com `validity`. Hipóteses, recomendações, itens vencidos, revogações, aprovações superadas e registros substituídos (`supersedes`) ficam disponíveis em buscas e no nível 4 com consulta explícita. Uma aprovação vigente exige assunto e referência. Empates entre eventos de decisão no mesmo assunto são ambíguos e exigem revisão. Um evento mais recente de revogação impede a reativação automática de aprovações anteriores.

Configure o teto com `--budget` ou `budget`. A estimativa divide bytes UTF-8 do JSON compacto por três. As recuperações citam o caminho relativo e a linha. A busca também retorna o SHA-256, o autor, a data, a classificação e a referência quando disponíveis. O estado `vigente` descreve elegibilidade para contexto e deve ser interpretado em conjunto com o tipo do registro e a evidência.

## Governança da memória (antigo GOVERNANCA)

| Categoria | Conteúdo | Local |
| --- | --- | --- |
| Semântica | Fatos, arquitetura e domínio | CONTEXTO, ARQUITETURA, PESQUISAS |
| Episódica | Sessões, erros e evidências históricas | SESSOES, ERROS, EVIDENCIAS |
| Procedural | Métodos e procedimentos comprovados | REGRAS, APRENDIZADOS |
| Decisória | Alternativas, justificativas, consequências e vigência | DECISOES |
| Operacional | Estado, bloqueios, pendências e passagem de trabalho | ESTADO-ATUAL, PENDENCIAS, HANDOFF, TRANSFERENCIAS |

| Tipo | Uso |
| --- | --- |
| fato-verificado | Evidência identificável de um fato |
| informacao-do-usuario | Declaração atribuída ao usuário |
| hipotese | Explicação que ainda precisa de verificação |
| recomendacao | Proposta que aguarda deliberação |
| decisao-aprovada | Ato de aprovação com referência |
| decisao-revogada | Ato de revogação com referência e assunto |
| desatualizada | Informação que perdeu validade |
| resultado-validado | Resultado observado com método e evidência |

Classificações aceitas no cadastro: pessoal, pública, interna, confidencial e restrita. A classificação descreve a confidencialidade e não determina a raiz física. Projetos pessoais e públicos entram livremente no cofre. Projetos internos exigem autorização de armazenamento, de sincronização e de acesso na política local, e a exportação por canais externos é sempre bloqueada. Confidencial e restrita seguem a mesma regra e não têm autorização nesta instalação. No painel, a categoria (pessoal, corporativo, laboratório) é apenas apresentação. Verifique a origem, autor, data, validade e classificação antes de reutilizar um registro. Revisões de decisões são novos registros com o mesmo `subject`; auditoria sinaliza assunto com eventos múltiplos para revisão humana. Não promova hipótese ou recomendação automaticamente.

Agentes (`agents` no INDEX do projeto): `local`, `codex`, `claude`, `antigravity`. Um nome que o processo em execução não conhece é ignorado e nunca concede acesso; não invalida os demais projetos de sessões abertas antes da inclusão.

## Dicionário de caminhos (v1.8)

Uma fonte, uma visão: `00-Sistema/caminhos.json` (editável por `memory caminhos registrar`) gera [[CAMINHOS]] para o Obsidian. Módulo `motor/caminhos.py`; consumidores: `Memory.project` (resolução por diretório com papel do ambiente e recusa de ambiguidade), `identify_project` (`environment`, `locais`), `context_scout` (camada `dicionario`) e `project add/move` (entrada automática). O `INDEX.md` do projeto segue como âncora de identidade e autorização; `memory caminhos verificar` compara os dois. Bases `{NOME}` por computador em `<local>/roots-local.json` mantêm o registro portátil entre usuários, unidades e OneDrive.

## Conhecimento, changelog e telemetria (v1.5)

- `conhecimento.py` (biblioteca em `02-Conhecimento`, busca local, estados, escopo, índice de aprendizado, catálogo de skills e grafo do Nexus), `changelog.py` (CHANGELOG.md por projeto) e `telemetry.py` (SQLite WAL em `<local>/telemetry.sqlite3`). Os três reaproveitam `core` (parse, render, atomic, checked) e as políticas existentes; nenhum cria servidor.
- `Store.checkpoint` aceita `learned`, `failed` e `changelog` opcionais e grava handoff, aprendizado e changelog numa única chamada, de forma idempotente.
- Telemetria: gravada pelos hooks (`session_hook.py`), pelo servidor MCP (`mcp_memory.py`, após a resposta) e pelo Scout. Qualquer falha é silenciosa. Detalhes em [[CONHECIMENTO]].
