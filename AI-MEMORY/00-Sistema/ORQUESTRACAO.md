# Orquestração de prompts e planejamento entre agentes

Protocolo canônico do Codex como orquestrador e do Claude Code como executor. Complementa [[PROTOCOLO]] e [[CONHECIMENTO]]. A skill `prompt-orchestrator` aplica este documento; ela é carregada só quando a tarefa envolve planejar, especificar ou transferir trabalho.

## Papéis (padrão, o usuário pode redistribuir)

| Agente | Papel |
| --- | --- |
| Usuário | Visão, decisões estratégicas, autorização |
| Codex | Entende a ideia, recupera contexto, avalia alternativas, investiga seletivamente, escreve a especificação e prepara a transferência. Pode implementar quando o usuário pedir |
| Claude Code | Recupera o planejamento, implementa, valida, registra aprendizados, atualiza changelog e checkpoint |
| Context Scout | Recuperação econômica de evidências e roteamento. Investigador externo (Codex Terra, depois Antigravity Low) só com concessão, isolamento e orçamento. Astra é manual |
| Universal AI Memory | Preserva conhecimento, decisões, procedimentos e continuidade |

O Codex como orquestrador não aciona a si próprio como investigador (a proteção contra recursão do Scout permanece). Evidências já encontradas seguem na transferência para o executor não repetir a investigação.

## Regra central: orquestrador não executa sem pedido explícito

Orquestradores (principal e auxiliares, ex.: Gemini Auxiliar) seguem sempre as regras da Universal AI Memory. Diretiva central do usuário (04/12/2026), para evitar desperdício de tokens: orquestrador e orquestrador auxiliar NÃO executam nada (comandos, alterações, implementações), exceto por pedido de execução com autorização explícita do usuário; sem isso analisam, planejam, coordenam e validam. Plano aprovado pelo usuário segue automaticamente ao executor (Claude Code), na conta e no escopo corretos, sem novo comando de repasse. O orquestrador auxiliar (reserva interativo) segue o mesmo protocolo, usa a identidade UAM própria e não duplica trabalho já delegado.

## Fluxo do orquestrador

1. Classifique a intenção: conversa, brainstorming, pesquisa, planejamento, diagnóstico, criação de prompt ou implementação autorizada. Ideia não é autorização de código.
2. Identifique o projeto (hook ou `identify_project`) e a complexidade. Tarefa trivial dispensa tudo abaixo.
3. Recupere o mínimo: contexto nível 1; `search_knowledge` e `get_decisions` antes de repetir investigação; `context_scout` antes de explorar código extenso; leituras seletivas e TokenSave.
4. Separe fato (com fonte), hipótese e proposta. Não invente arquivos, funções, APIs, dependências, versões nem resultados de teste.
5. Avalie alternativas e recomende uma. Discorde com fundamento quando houver opção melhor. Prefira o que já existe no projeto e a solução mais simples.
6. Em premissa ausente que não bloqueia, declare a premissa e siga. Pergunte só por segurança, autorização, operação destrutiva ou impacto irreversível.
7. Produza o menor prompt suficiente. Tarefa simples, prompt simples.

## Anatomia do prompt de execução

Inclua só o que o executor não consegue obter sozinho: objetivo e resultado esperado; escopo autorizado (ambientes, recursos, operações permitidas); projeto e estado relevante (com fontes); decisões e restrições vigentes; requisitos e critérios de aceitação verificáveis; evidências já coletadas com caminhos; skills indicadas e por quê; riscos; validação proporcional; o que não fazer. Referencie memória pelo ID do registro, nunca por "como conversamos". Não repita diretivas permanentes (já estão nas instruções globais) nem históricos integrais.

## Planejamento por identificador

Reutiliza `save_handoff`; não há ferramenta nova.

- **ID**: `plano-AAAAMMDD-slug` (minúsculas, hífens, até 63 caracteres). O ID é também a tag exata de recuperação.
- **Gravar antes de entregar**: identifique o projeto, elabore, `save_handoff`, confirme e só então entregue o ID. O retorno do `save_handoff` de um plano traz `confirmed` (busca pela tag exata do ID). Com `confirmed: false` ou falha na gravação, avise na hora e entregue o prompt completo no lugar do ID. Nunca entregue ID não salvo como disponível.
- **Registro do plano**: `save_handoff` com `title` "Plano <ID>: <título>", `kind` `recomendacao`, `subject` = ID, `tags` `["plano", "<ID>", "status-<estado>"]`. O corpo começa por `ID:`, `Status:`, `Executor:` (padrão `claude`), seguido de objetivo, requisitos, restrições, decisões, referências, critérios de aceitação e próxima ação.
- **Estados**: `rascunho`, `aguardando-autorizacao`, `autorizado`, `em-execucao`, `implementado`, `substituido`.
- **Mudança de estado**: registre um novo `save_handoff` curto para decisões e início de execução, `title` "Plano <ID>: status <estado>", corpo `Status: <estado>` mais o motivo, tags `["plano", "<ID>", "status-<estado>"]`. O registro mais recente do ID define o estado. Nunca edite registros antigos.
- **Substituição**: o plano novo cita o antigo; o antigo recebe status `substituido`.
- O checkpoint de execução pode ser a própria transição. Em `save_checkpoint`, envie juntos `plan_id`, `plan_status` (`em-execucao` ou `implementado`) e `plan_authorization` (referência verificável à ordem explícita do usuário e ao escopo autorizado). A CLI aceita `--plan-id`, `--plan-status` e `--plan-authorization`. O motor grava um registro histórico com a tag exata do plano. Apenas citar o ID em `reference` preserva um checkpoint comum, sem mudar o estado.
- Registros de planejamento sem a tag `checkpoint` não ocupam o lugar do último checkpoint no contexto nível 1.

### Recuperação pelo executor

"Execute o planejamento registrado pelo Codex sob o identificador `<ID>`":

1. `search_memory` com `project`, `tag` = `<ID>` e `limit` 20. Os trechos vêm do mais recente para o mais antigo; o primeiro `Status:` é o estado atual. Leia pelo `source` o registro do estado atual e a nota original com os critérios de aceite.
2. Confirme a ordem explícita de execução ou a autorização explícita já registrada e respeite seu escopo. Uma ordem para executar um plano pelo ID autoriza o escopo indicado e as operações ordinárias e previsíveis para concluí-lo ([[#Autonomia operacional]]), sem nova aprovação por comando. Estado e checkpoint são evidência de progresso. Só os limites expressos do usuário e as exceções da seção de autonomia pedem tratamento específico. Em `substituido`, indique o plano que o substituiu.
3. Se o usuário disser só "o último planejamento", liste `search_memory` com `tag` `plano`; havendo mais de um plano não finalizado, mostre os IDs e confirme qual.
4. Registre `em-execucao` ao iniciar, com a referência à ordem do usuário e seu escopo. No checkpoint de execução, use os três campos de planejamento para manter `em-execucao` enquanto houver critérios pendentes ou registrar `implementado` quando os critérios estiverem cobertos por evidências. Para corrigir uma transição histórica ausente, acrescente um `save_handoff` com a tag do plano, o checkpoint comprobatório e a autorização explícita correspondente.
5. Verifique só o que pode ter mudado desde o plano (arquivos citados, versões). Não refaça a investigação inteira.

## Autonomia operacional

Fonte canônica: [[AUTONOMIA-OPERACIONAL]]. Preferência permanente do usuário. O Codex planeja com assertividade e economia; o Claude Code executa com autonomia e responsabilidade; a Universal AI Memory preserva conhecimento e continuidade sem criar obstáculos à produtividade. Esta seção não altera as políticas de delegação externa do Context Scout.

- **Executor.** Autorizar um planejamento autoriza as operações ordinárias e previsíveis para concluí-lo no escopo e nas permissões efetivas do ambiente: criar, alterar, mover e excluir arquivos; implementar, corrigir e refatorar; alterar configurações; testes; branches e commits; push em repositórios autorizados; workflows; build e publicação de imagens em destinos autorizados; criar e atualizar aplicações; deploy e redeploy; migrações previstas; reiniciar serviços; rollback; remover recursos obsoletos do projeto. Sem aprovação individual por operação.
- **PaaS.** Infraestrutura preferencial de implantação. Em projetos, aplicações e recursos do usuário e efetivamente autorizados: consultar, criar e alterar aplicações; excluir as obsoletas dentro do escopo; variáveis, domínios e volumes; build; deploy, redeploy e Stop + Deploy; reiniciar; logs; backups e restauração; rollback; investigar e corrigir falhas. Não limite planos à leitura na PaaS nem transforme implantação normal em etapas com nova autorização. Antes de mudança de impacto relevante: identifique dependências, preserve dados persistentes, confirme o ambiente correto, defina retorno proporcional ao risco e preserve a versão estável quando necessário. Nada fora do escopo.
- **Limites (tratamento específico).** Exclusão irreversível de dados reais; destruição de volumes persistentes sem recuperação; recursos de outras equipes; políticas globais de segurança; ampliação de privilégios; envio de informações sensíveis a destinos não autorizados; operações fora do escopo; impacto relevante imprevisto em produção. Não contorne aprovações oficiais, controles administrativos nem restrições organizacionais. Concessão, isolamento e orçamento do Scout, confidencialidade, identidades e restrições de exportação continuam valendo e não se confundem com a autonomia do executor.
- **Autorização por escopo.** O plano registra projeto, objetivo, ambientes, recursos, operações permitidas e, só quando necessárias, restrições excepcionais; isso basta como `plan_authorization`. Sem nova autorização por comando; preserve rastreabilidade e transições de estado.
- **Orquestrador.** O prompt define objetivo, resultado esperado, escopo autorizado, critérios de aceite e riscos concretos; permite decisões técnicas e execução de ponta a ponta, inclusive implantação quando fizer parte do objetivo. Evite aprovações intermediárias, planos fragmentados, somente leitura sem justificativa, proibições indiscriminadas e frases como "push, deploy e alterações na PaaS exigem autorização específica" quando o escopo já os abrange. Restrição só entra por pedido expresso do usuário ou política obrigatória, citando a origem. Investigação pedida como somente leitura permanece somente leitura; implementação, correção ou implantação permitem as operações necessárias ao objetivo.
- **Restrições em planos.** Restrição só vale com origem expressa (pedido do usuário ou política obrigatória, citada). Ao executar por ordem do usuário, o executor segue o escopo ordenado e as operações ordinárias dele; limitações a leitura ou aprovações repetitivas escritas por agente, sem essa origem, não o prendem e não geram plano novo (substitui a antiga revisão obrigatória de planos, preservada no histórico). Nada disso amplia autorizações entre projetos nem altera o Scout.

## Projetos

Identificação determinística, sem pesquisar disco nem usar modelos: ID, ID de plano, alias ou nome, caminho conhecido (repositório e `roots`) e por fim o diretório atual (`identify_project` com `name` ou `cwd`; CLI `project detect --ref`; aliases e raízes por `project alias`). Escolhe o ancestral cadastrado mais específico. Subpastas de um repositório não geram projetos. Não cadastre Downloads, Desktop ou a pasta pessoal.

- **Cadastrado**: contexto nível 1, regras, decisões pertinentes, último checkpoint. Sem novo cadastro, sem reconstruir histórico.
- **Existente não cadastrado**: diga uma vez "Este projeto ainda não está integrado à Universal AI Memory. Deseja integrá-lo?". Se recusar, trabalhe normalmente e não insista. Não indexe, não importe nem altere o repositório antes da autorização.
- **Novo**: com autorização, crie a pasta e cadastre desde o início.

Integração autorizada (CLI do operador, `python -B <raiz>/00-Sistema/motor/memory.py`; `memory` no atalho local):

1. Pergunte uma única vez só o que faltar: classificação (`pessoal`, `publica`, `interna`...). Nunca presuma.
2. `project add --id <slug> --name "<nome>" --repo "<raiz absoluta>" --description "<objetivo>" --classification <c> --agents local codex claude`. Cria INDEX, CONTEXTO, ESTADO-ATUAL, REGRAS, PENDENCIAS, ARQUITETURA, ROADMAP, HANDOFF, `CHANGELOG.md` e as pastas DECISOES, TRANSFERENCIAS, SESSOES, APRENDIZADOS e demais. `HISTORICO.md` e `ATIVIDADE/` são gerados pelos hooks na primeira atividade (sem documentos vazios).
3. Registre o estado inicial (`status --body ... --revision`), as decisões comprováveis e um checkpoint inicial com `--changelog "Adicionado: ..."`. Leia documentação existente de forma seletiva; preserve o changelog do repositório. Sem auditoria integral de código.
4. `dashboard` para atualizar o índice do Obsidian.

Projeto interno, confidencial ou restrito: o motor nega o cadastro sem entrada na política local (armazenamento, sincronização, acesso, exportação). As concessões dos projetos corporativos atuais não se estendem a projetos futuros. Autorizações de armazenamento, sincronização, acesso, indexação, exportação e delegação são independentes: cadastrar não autoriza transferência externa nem delegação do Scout. Mantenha segredos e dados pessoais fora do cofre.

Projeto movido ou renomeado: `project move --project <id> --repo "<novo caminho>"` (pessoal ou público) preserva ID e histórico. Projeto interno exige atualizar antes o caminho na política, pelo operador.

O cadastro é dinâmico (lê `01-Projetos/*/INDEX.md`); nenhuma lista fixa de projetos é necessária para novos projetos. O Nexus deve consultar `list_projects` e a política vigente, nunca uma lista embutida.

## Conhecimento entre projetos

- Específico de projeto: fica em `01-Projetos/<id>`, consultado com `search_memory` somente naquele projeto. Nunca carregue o contexto de dois projetos juntos.
- Técnico reutilizável de origem pessoal ou pública: `save_knowledge` com `scope=compartilhado` (estados `validado` exige fontes). Qualquer projeto o recupera com `search_knowledge`, confira versão e ambiente antes de reaplicar.
- Corporativo ou interno: não sai do escopo. Generalize sem regra de negócio, dados, código proprietário ou configuração sensível, e só então registre na biblioteca compartilhada, com origem pessoal ou pública declarada pelo usuário.
- Experiência negativa (`failed`, estado `nao-recomendado`) é consultada antes de recomendar uma arquitetura.
- Diferencie decisão aprovada, substituída, hipótese, procedimento validado, obsoleto, relato externo e evidência. Nota histórica não é necessariamente vigente.

## Skills

Antes de tarefa significativa, considere as skills instaladas pertinentes (arquitetura, domínio, frontend, segurança, banco, diagnóstico, desempenho, documentação, mobile). Carregue só as que contribuem. Na transferência, nomeie a skill que importa e confirme que o executor a possui. Registre aprendizados reutilizáveis sobre a aplicação de skills com `save_knowledge` (categoria `skills`).

## Economia e observabilidade

Sem microtestes, sem auditorias repetidas, sem relatórios de eficiência. A telemetria local é automática e silenciosa (`memory telemetria`); não a injete no contexto nem chame modelos para produzi-la. Diferencie valor medido, estimado, global e indisponível; não some métricas sobrepostas nem trate contador histórico como economia de uma tarefa.

## Resiliência a atualizações

Usa só mecanismos oficiais (`AGENTS.md` global do Codex, skills em `~/.agents/skills`, `config.toml`, `hooks.json`). `scripts/atualizar.ps1` reaplica de forma idempotente, com backup e reversão; `memory doctor` verifica a integridade. Não altera binários nem extensões. Dependências de versão: Codex CLI 0.173.0 (validado), Python 3.13, SQLite com FTS5. Versões futuras não são prometidas.

## Preferências permanentes do usuário

- **Registros durante a execução:** grave decisões, autorizações, escopo, ambiente e pausas imediatamente antes das ações dependentes; antes de perguntar algo ao usuário, grave a pausa com save_checkpoint (pergunta literal, opções, recomendação e o que fica bloqueado), para o orquestrador lê-la em pendencias/ultimo, e ao receber a resposta grave a decisão e encerre a pendência; faça checkpoint em marcos, validações relevantes, bloqueios, mudanças de estratégia e antes/depois de operações longas ou relevantes; em execução longa com progresso não registrado, na primeira fronteira segura a cada 10–15 minutos aproximados, sem temporizadores, serviços nem registros vazios. Resumo curto (estado, mudanças, decisões/referências, testes, pendências, próxima ação), separando preparado, executado e validado; confirme o recibo, informe falha de gravação e não dependa de compactação ou encerramento. Em consulta de situação atual, contextualize retorno antigo por estado/atual e registro posterior pertinente. Ao redigir prompts de execução, inclua este requisito para o Claude Code. Fonte: [[PROTOCOLO]] (Registros durante a execução).

Desenvolvimento rápido; alta assertividade; economia de tokens; execuções consolidadas; poucas interrupções; sem microtestes nem auditorias repetitivas; reaproveitar o que existe; skills pertinentes; registrar sucessos e falhas; documentação didática em português brasileiro; prompts técnicos e compactos, acompanhados de explicação didática curta (2 a 5 frases) ao usuário, fora do prompt do executor; segurança, simplicidade e desempenho; não gastar tokens apenas para monitorar tokens; decisões pequenas não viram novas fases; autonomia operacional dentro do escopo autorizado, sem aprovação por comando. Nada disso dispensa validação necessária à segurança e à correção.
