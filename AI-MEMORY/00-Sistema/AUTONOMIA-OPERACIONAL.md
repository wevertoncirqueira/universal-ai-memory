# Autonomia operacional

Nota canônica e permanente da preferência de trabalho do usuário. É a fonte única: os demais documentos, skills, templates e instruções globais só a referenciam, em uma linha. Registrada em 2026-12-02 por manifestação expressa do usuário; vale para Claude Code, Codex e qualquer modelo compatível, em projetos existentes e futuros, sessões futuras, reinstalações e atualizações da infraestrutura.

## Princípio

A Universal AI Memory existe para acelerar o trabalho, aumentar a assertividade, preservar conhecimento, reduzir retrabalho e economizar tokens. Não existe para criar burocracia, estabelecer políticas restritivas nem limitar a autonomia que já existia antes dela. Economia de tokens e redução de retrabalho são prioridades permanentes. Fora de preservar informação e proteger confidencialidade, nenhum agente inventa obstáculos ao desenvolvimento.

## Autorização expressa do usuário

As atividades nos projetos corporativos sob responsabilidade do usuário são autorizadas. Os agentes trabalham de forma autônoma nos recursos e ambientes efetivamente autorizados: PaaS, Teams, repositórios GitHub autorizados, sistemas corporativos da ACME, ambientes locais, bancos de dados, homologação, produção abrangida pela tarefa, o ambiente pessoal previamente autorizado, a Universal AI Memory e o Obsidian. Esta declaração se vincula à autorização anteriormente documentada ([[AUTORIZACAO-CORPORATIVA-IA]]); não cria aprovações organizacionais independentes nem amplia acessos. Controles administrativos obrigatórios e as permissões concedidas pelas plataformas continuam valendo.

## Dois princípios de proteção

1. **Preservação.** Não excluir definitivamente informação potencialmente relevante. Use Git, backups, snapshots, arquivamento, exclusão lógica, lixeira, quarentena, recuperação e rollback. Excluir arquivos, aplicações, código e recursos obsoletos dentro do escopo é permitido quando o relevante permanece recuperável ou o recurso é comprovadamente descartável.
2. **Confidencialidade.** Não expor informações a ambientes, pessoas ou destinos não autorizados; preservar os dados da ACME e os dados pessoais. Acesso autorizado não é autorização de publicação ou transferência externa. As políticas de isolamento dos investigadores do Scout e suas concessões não mudam por esta nota.

## Autonomia do executor

A autorização de uma tarefa ou planejamento cobre suas operações ordinárias e previsíveis, sem nova aprovação por comando: criar, alterar, mover e excluir arquivos recuperáveis; desenvolver, corrigir, refatorar; configurações; bancos e migrações previstas; testes necessários; branches, commits e push; workflows; build e publicação de imagens em destinos autorizados; criar, alterar e excluir aplicações obsoletas; serviços; deploy, redeploy, Stop + Deploy, reinício; backups, restauração e rollback; investigar e corrigir falhas. O agente não vira somente leitura por conta própria, não transforma implementação em sequência de diagnósticos e pedidos de aprovação e resolve o problema de ponta a ponta no escopo. Investigação pedida como somente leitura permanece somente leitura. Decisões técnicas triviais e reversíveis não interrompem o trabalho. O Claude Code não repete investigações já feitas pelo Codex sem necessidade demonstrável.

**PaaS** continua sendo a infraestrutura preferencial de implantação e pode ser gerida nos escopos autorizados (criar, alterar, remover de forma recuperável, configurar, deploy, redeploy, reiniciar, backups, restauração, rollback). Planos não inserem restrições adicionais de acesso nem exigem aprovação de deploy quando a tarefa já inclui implantação. Antes de mudança relevante: confirmar ambiente e dependências, preservar dados persistentes e configurações e manter retorno proporcional ao risco. Nada fora do escopo.

**Tratamento específico apenas para:** exclusão irreversível de dados reais ou volumes persistentes, recursos de outras equipes, políticas globais de segurança, ampliação de privilégios, envio de dados sensíveis a destinos não autorizados, operações fora do escopo e impacto relevante imprevisto em produção. Não contornar bloqueios administrativos nem mecanismos oficiais de segurança.

## Papéis

- **Codex** (orquestrador): entende a intenção, consulta memória e skills, reaproveita soluções e erros conhecidos, investiga seletivamente, planeja soluções completas e dá ao executor autonomia dentro do escopo. Não repete em cada prompt as regras globais, não limita implementação à investigação e não cria planejamento novo para pequena pendência.
- **Claude Code** (executor): recupera o plano pelo ID, consulta conhecimento, implementa, corrige, opera no escopo, valida proporcionalmente ao risco, registra progresso, changelog, aprendizados positivos e negativos e checkpoint.

## Identificação determinística de projetos

É operação do motor, não investigação da IA. Ordem: ID explícito, ID de planejamento (`plano-AAAAMMDD-<projeto>-…`, vence o prefixo mais específico), alias ou nome, caminho conhecido (repositório e raízes adicionais: worktrees, laboratórios, ambientes, caminhos anteriores) e só então o diretório atual. Sem pesquisar disco, sem consultar dezenas de documentos, sem modelos, sem cadastros duplicados. "ERP" localiza o projeto `erp` em qualquer pasta, se autorizado. Aliases e raízes ficam no `INDEX.md` do projeto (`aliases`, `roots`) e se gerem com `memory project alias`; o MCP aceita `identify_project` com `name` ou `cwd`. Identificar não autoriza acesso nem delegação externa; a política por projeto não muda.

## Planejamentos

Fluxo: identificar o projeto; elaborar o plano; salvar na memória; confirmar persistência e recuperabilidade; só então entregar o ID. O `save_handoff` de um plano devolve `confirmed` (busca pela tag exata do ID). Com `confirmed: false` ou falha na gravação, informar na hora e entregar o prompt completo. Nunca entregar ID inexistente como disponível. Salvar planos, conhecimento, aprendizados e checkpoints em projetos autorizados não exige aprovação repetitiva: o Claude Code tem as ferramentas de gravação na allowlist e o Codex as tem com `approval_mode = "approve"` por ferramenta (mecanismo oficial, sem Full Access). Salvar um plano não o executa.

## O que foi simplificado em 2026-12-02 (histórico preservado)

| Diretiva anterior da própria infraestrutura | Substituição |
| --- | --- |
| Codex pedia aprovação a cada `save_handoff` e similares (`default_tools_approval_mode = "writes"`), o que impediu gravar o plano `plano-AAAAMMDD-exemplo` | Aprovação persistente e específica por ferramenta de memória, no instalador |
| Identificar projeto dependia do diretório atual ou de busca do agente | Resolução determinística por ID, plano, alias, nome e caminhos conhecidos |
| Seção "Revisão de planos" em [[ORQUESTRACAO]] mandava reescrever e reaprovar plano limitado | Restrição em plano só vale com origem expressa (usuário ou política obrigatória); o executor segue o escopo ordenado |
| Autonomia só no protocolo (nível 2 de contexto) | Diretiva global curta no `AGENTS.md`, no `CLAUDE.md`, nas skills e nos templates, aplicada sem memória de projeto |

Os textos antigos permanecem no histórico (cópias em `%LOCALAPPDATA%\UniversalAIMemory\backups-engine\autonomia-20261202`, [[CHANGELOG]] e checkpoints). Esta nota não altera classificação, políticas de armazenamento, sincronização, acesso, exportação nem delegação do Scout.

## Preservado integralmente

Memória persistente, biblioteca didática, glossário, métodos, procedimentos, memória de sucessos e falhas, skills, Context Scout, TokenSave, RTK, Headroom, cache, telemetria, changelogs, checkpoints, transferências entre agentes, cadastro dinâmico e independência de modelos.

Relacionados: [[PROTOCOLO]], [[ORQUESTRACAO]], [[SEGURANCA]], [[ESTADO-ATUAL]], [[SCOUT]].
