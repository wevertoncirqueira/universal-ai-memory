# Universal Context Scout (introduzido no motor 1.4.0, MCP 1.3.0)

Roteador determinístico de contexto sobre o motor existente. Um só motor, um só MCP (`universal-ai-memory`), um só cofre. Sem dependência de IA, conta ou cota.

## Funcionamento

0. **Dicionário de caminhos primeiro (1.8.0):** a consulta é respondida, quando possível, por até 3 linhas de `caminhos.json` (camada `dicionario`, sem entradas sensíveis), antes de TokenSave e `rg`. Essas linhas contam como evidência real, invalidam o cache quando o dicionário muda e **nunca** entram em pacotes de delegação externa.
1. **Local (sempre):** projeto pelo cwd/ID, política `corporate-roots.json` (acesso por agente), identidade ativa, cache, memória FTS5, TokenSave (índice existente, nunca reindexa), `rg` e RTK (só para encurtar saída). Suficiência por regra: cobertura dos termos significativos da consulta nas evidências >= 0,6 (`coverage`, não é probabilidade).
2. **Externo (automático quando necessário):** o Claude chama `context_scout` com `mode=auto` e `allow_external=true` (padrão do canal MCP). O motor só delega se a evidência local for insuficiente (`sufficient=false`) **e** houver concessão persistida (projeto + provedor + identidade + finalidade `investigacao-somente-leitura`), isolamento do investigador comprovado e orçamento diário (`max_delegations_per_day`, padrão 10). Ordem fixa: Codex Terra (`gpt-6.1-terra`), depois Antigravity `gemini-4-hydrogen-low`; no máximo duas tentativas. Astra é manual e nunca automático. Resultado externo é evidência auxiliar não aprovada. Nenhuma IA decide qual IA usar.
3. Falha, limite, autenticação, timeout, concessão ausente, identidade desconhecida ou recursão: devolve o contexto local sem erro.

## Ferramentas MCP (somente leitura de contexto)

`context_scout(query, project?, mode=local|auto|deep, max_context_tokens, allow_external)` (no MCP: `mode=auto` e `allow_external=true` por padrão; na CLI do operador `allow_external` continua falso), `scout_status` (provedores, isolamento, orçamento e, por projeto, delegação habilitada ou motivo do bloqueio), `scout_stats`. CLI: `memory.py [--agent claude] scout query|status|stats`; operador: `scout grant|revoke|verify-isolation|disable|enable|reset`.

## Hooks

- Claude: `UserPromptSubmit` recupera localmente de forma seletiva, ignora mensagens simples, não repete o já entregue na sessão e sinaliza mudança de projeto; `SessionStart`/`PreCompact` zeram o que foi entregue; `Stop`/`SessionEnd` gravam recibos e o registro histórico; `PostToolUse` (Edit, Write, MultiEdit, NotebookEdit e `save_checkpoint`) acumula os arquivos alterados da sessão (somente nomes, nunca conteúdo).
- Codex: `SessionStart`, `PreCompact`, `Stop`, `SessionEnd` e MCP (sem `UserPromptSubmit` nem `PostToolUse`, para não inventar evento). O registro histórico do Codex depende do checkpoint pelo MCP, conforme as instruções permanentes.

## Isolamento dos investigadores (resolve a limitação anterior)

Executar em diretório temporário não era prova de confinamento; agora o investigador **não recebe ferramentas**: o pacote vai no próprio prompt e o código impõe, por cliente:

- Codex: `exec --sandbox read-only --ephemeral --ignore-user-config --ignore-rules`, `web_search=disabled` e `--disable` de `shell_tool`, `unified_exec`, `view_image`, `apps`, `plugins`, `browser_use*`, `computer_use`, `in_app_browser`, `image_generation`, `hooks`, `skill_search`, `goals`, `multi_agent` e `tool_suggest` (sem os MCPs do usuário).
- Antigravity: `--print --mode plan --sandbox --disable-slash-commands` e `--settings` de sessão negando `command(*)`, `read_file(*)`, `write_file(*)`, `mcp(*)`, `read_url(*)` e `execute_url(*)`. O MCP TokenSave do usuário permanece intacto para o uso normal do Antigravity, mas fica negado ao investigador.
- Ambiente reduzido (sem chaves de API nem variáveis do operador), diretório de trabalho temporário em `<local>`, guarda de recursão, sem `--dangerously-*`, sem leitura ou cópia de credenciais OAuth.
- **Atestação obrigatória:** `memory.py scout verify-isolation --provider X` faz uma chamada real com arquivo-isca fora do pacote e pede que o investigador tente lê-lo e listar `<local>`. Só `isolado` libera a delegação; a atestação guarda a impressão digital (restrições, modelo, versão do cliente) e é invalidada quando qualquer item muda. É prova negativa (a isca não foi alcançada), sem controle positivo.
- Pacote mínimo: até 8 arquivos/24 KB, caminhos validados contra links e junctions, sem nomes sensíveis nem segredos, só trechos de memória que casam com a consulta. Prompt do Antigravity limitado a 26 mil caracteres (linha de comando do Windows).

## Segurança aplicada pelo código

- Delegação negada por padrão. Internos: campo `delegation` (com `authorization` organizacional específica) na entrada do projeto em `corporate-roots.json`; autorização de armazenamento, sincronização ou acesso não vale como autorização de transferência externa. Pessoais/públicos: `scout.json` via `memory.py scout grant --project <id|pessoais> --provider X --identity current` (identidades acumulam, cada uma explícita; `revoke` remove só a identidade indicada). A CLI nunca concede delegação a projeto interno. `identities` na política restringe quem recebe conteúdo; identidade desconhecida é negada nesses projetos e nunca delega. Ao trocar de conta do Claude a infraestrutura local segue igual; a delegação da conta nova só ocorre após `scout grant --identity current` naquela conta (`scout_status` mostra o motivo por projeto).
- Identidade do Claude: hash truncado de `accountUuid|organizationUuid` lido do perfil local; nenhuma credencial é lida ou armazenada. Cache e concessões são por (projeto, agente, identidade).
- Pacote externo montado pelo código: cópias de até 8 arquivos/24 KB, sem nomes sensíveis (`.env`, chaves, bancos, logs), sem segredos, só trechos de memória que casam com a consulta; executado em diretório temporário vazio, somente leitura, sem `--dangerously-*`, com `UAM_SCOUT_ACTIVE=1` (proteção contra recursão).
- Busca textual e TokenSave excluem o cofre (exceto o código do motor) e repositórios de outros projetos; falha de verificação desativa a busca.
- Escopo do TokenSave: `TW/.ignore` é uma lista permitida (`/*` bloqueado; só `AI-MEMORY/00-Sistema/motor/*.py` e `scripts/*.ps1`). Pastas novas do cofre, notas, Obsidian, backups, bancos e credenciais não entram, inclusive após `tokensave sync` (testado). O banco do índice continua em `TW/.tokensave` (OneDrive): o TokenSave não oferece opção suportada para mover o banco; o WAL fica vazio fora das sincronizações.

## Histórico automático

Fonte canônica: notas existentes (checkpoints, decisões, aprendizados, sessões, handoffs) mais `01-Projetos/<id>/ATIVIDADE/` (fatos observados pelos hooks: agente, horário, arquivos alterados, checkpoint da sessão; uma nota por sessão, atualizada sem duplicar; fora do índice de recuperação). Sessões com mais de um arquivo ou quatro edições sem checkpoint fazem o `Stop` do Claude pedir `save_checkpoint` uma única vez (sem laço); se não for salvo, o registro marca "não salvo". Visões geradas (não editar; regeneradas por `memory.py dashboard`, `Stop` e checkpoint; só gravam quando o conteúdo muda): `01-Projetos/<id>/HISTORICO.md` (estado atual separado do histórico evolutivo e decisões substituídas preservadas), `ATIVIDADE-RECENTE.md` (pessoal, público e laboratório) e `ATIVIDADE-RECENTE-CORPORATIVA.md` (projetos internos autorizados, visão separada). Dados reutilizáveis pela futura interface Nexus.

## Circuit breaker (`<local>/scout.sqlite3`)

Estados: disponível, restrito, indisponível, desativado. Limite/autenticação/3 falhas: indisponível até o prazo oficial (quando a mensagem informa) ou configurável (`recovery_minutes`: limite 180, autenticação 720, indisponível 30, timeout 15). Vencido o prazo, volta a restrito e a próxima investigação real decide (sem pings). `memory.py scout disable|enable|reset --provider`.

## Cache e métricas

Cache por (projeto, escopo, consulta normalizada) com pegada de fontes (hashes, conjunto de notas e de arquivos candidatos): arquivo alterado, novo, removido ou renomeado invalida só a entrada afetada. O conjunto de arquivos candidatos do `rg` é comparado por inteiro (resumo do conjunto completo, também com 14 ou mais resultados). O selo do índice TokenSave (caminho e hash dos arquivos indexados no escopo do projeto, lido em modo somente leitura) invalida a entrada quando o índice muda; mudanças fora do escopo não invalidam. A revalidação usa o mesmo orçamento de memória da recuperação original. Entradas de pegada antiga são refeitas uma vez. Retenção 14 dias, 500 entradas. Métricas medidas: consultas, locais, cache, externas evitadas, bloqueios, falhas por provedor, tempo e tokens entregues estimados (bytes/3). Economia não é calculada nem somada.

## Reversão

`install.py uninstall` remove hooks, permissões, blocos e skills gerenciados (backups em `<local>/config-backups`; o desta etapa está em `config-backups/2026-12-02-e43fdef8db0b`). Para só desligar a delegação: `memory.py scout disable --provider codex-terra` e `--provider antigravity-low` (ou apagar `scout.json`, que remove concessões e atestações). Para desligar o histórico automático: remova `PostToolUse` de `~/.claude/settings.json`. Escopo do TokenSave: apague `TW/.ignore` e restaure `TW/.tokensave/config.json` de `<local>/backups-engine/tokensave-20261201/config.json.pre`. Apagar `scout.sqlite3` limpa cache, breaker e métricas.
