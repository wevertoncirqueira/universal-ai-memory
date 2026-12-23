# Instalação e reprodução no Windows

Manual canônico para instalar o Universal AI Memory (UAM) num Windows novo. Inventário, catálogo de portas e separação universal/local/privado: `uam://universal-ai-memory/arquitetura`. Regras de portas, processos e recursos temporários: `uam://universal-ai-memory/regras`.

> **Estado do teste (2026-12-02):** comandos conferidos nos scripts e na CLI desta instalação; **o procedimento completo nunca foi executado em outra máquina**. Itens marcados *(não testado)* dependem de instaladores de terceiros.

## 1. Pré-requisitos

- **Obrigatório:** Windows 10/11, PowerShell, Python 3.11+ com SQLite FTS5 (baseline: 3.13.16, SQLite 3.50.4). O motor usa só a biblioteca padrão.
- **Pelo menos um cliente IA com MCP STDIO:** Claude Code (baseline 2.1.334), OpenAI Codex CLI (0.173.0) ou Antigravity CLI. Cada um exige a conta do próprio fornecedor.
- **Opcionais:** Headroom 0.42.0 (via `uv`), RTK 1.1.0, TokenSave 7.16.0, Obsidian (só leitura humana; o MCP funciona com ele fechado), OneDrive (sincroniza só o Markdown).
- **Permissões:** usuário comum. Sem admin, firewall ou serviços do Windows.
- **Espaço observado:** cofre ~3 MB; dados locais ~16 MB (índice, logs, backups).

## 2. Instalação

1. **Cofre.** Copie a pasta `TW/AI-MEMORY` com o motor (`00-Sistema/motor`, `scripts`, `05-Templates`), a documentação de `00-Sistema` e `02-Conhecimento`. Leve só projetos pessoais ou públicos (`01-Projetos/universal-ai-memory`, `memory-lab`). **Não leve** os projetos internos, `corporate-roots.json`, credenciais ou dados corporativos. Para começar do zero, use o mesmo esqueleto sem `01-Projetos`.
2. **Diretório local** (fora do OneDrive). O padrão é `%LOCALAPPDATA%\UniversalAIMemory`. Para mudar, use `-DiretorioLocal`/`--local-dir` ou a variável `UAM_LOCAL_DIR`.
3. **Instalar e validar** (PowerShell, na raiz TW):
   ```powershell
   & '.\AI-MEMORY\00-Sistema\scripts\consolidar.ps1' -SemTesteReal
   ```
   Executa `install.py install` (cadastra MCP, hooks e skill nos clientes, com backup verificado do perfil), `memory.py doctor` (Python, SQLite, FTS5) e confere `codex mcp get universal-ai-memory` e `claude mcp get universal-ai-memory`. Sem `-SemTesteReal`, também roda `validar_clientes.py`, que chama modelos. Para instalar somente: `scripts\instalar.ps1` (aceita `--profile` e `--local-dir`).
4. **Codex:** abra o Codex e aprove os quatro hooks da memória pelo diálogo de confiança ou em `/hooks`. Reabra todas as sessões dos clientes.
5. **Raízes por máquina.** As bases `{TW}`, `{HOME}`, `{ONEDRIVE}`, `{ONEDRIVE_CORP}`, `{DEV}`, `{ERP_LOCAL}` e `{LOCALAPPDATA}` são lidas do ambiente (`USERPROFILE`, `OneDriveConsumer`, `OneDriveCommercial`, `UAM_DEV`, `LOCALAPPDATA`). Se algo diferir, crie `roots-local.json` no diretório local com `{"bases": {"DEV": "D:/Projetos"}}`. Confira com `scripts\memory.ps1 caminhos verificar`.
6. **Projetos.** Cadastre com `scripts\memory.ps1 project add --id <id> --name '<nome>' --repo '<caminho>' --description '<objetivo>' --classification pessoal --agents local codex claude` (ver [[MANUAL-USUARIO]]). Projetos internos exigem, antes, a política local `corporate-roots.json` autorizada **naquela máquina e identidade** (ver [[SEGURANCA]]).
7. **Antigravity** *(integração real nesta máquina; reprodução não testada)*: o MCP fica em `~/.gemini/config/mcp_config.json`, com a permissão `mcp(universal-ai-memory/*)` e escopo só nos projetos pessoais. Projetos corporativos são recusados por desenho.
8. **Context Scout:** vem com o motor. Delegação externa é opcional e concedida por projeto e identidade: `memory scout grant --project <id> --provider <provedor>` (revogar com `scout revoke`; isolamento com `scout verify-isolation --provider <p>`). Ver [[SCOUT]].
9. **RTK / TokenSave** *(não testado em outra máquina)*: instale os binários oficiais em `~/.local/bin`. TokenSave é cadastrado como MCP `tokensave serve` nos clientes e serve só para código, nunca para notas. RTK é integrado pelo hook do Claude Code.
10. **Headroom** *(não testado em outra máquina)*: instale `headroom-ai` com `uv` e inicialize o perfil de usuário `init-user`, que escuta em 127.0.0.1:8787 e aponta `ANTHROPIC_BASE_URL`/`OPENAI_BASE_URL` para ele. Crie `~/.headroom/settings.json`:
    ```json
    {"lossless": true, "protect_tool_results": "exec,Read,PowerShell,mcp__universal-ai-memory__*"}
    ```
    O arquivo só vale quando o proxy inicia. Para aplicar, use uma **janela PowerShell independente**, com os agentes ociosos: `headroom install agent ensure --profile init-user`. Bloco completo: procedimento `headroom-aplicar-settings-json-lossless-sem-derrubar-a-propr` em 02-Conhecimento. Confira com `headroom install status` e `GET http://127.0.0.1:8787/health`.
11. **Portas:** siga o catálogo e as faixas em `uam://universal-ai-memory/arquitetura`. Antes, confira as reservas do SO com `netsh int ipv4 show excludedportrange protocol=tcp`.

## 3. Validação

- **Saúde:** `scripts\diagnostico.ps1` (doctor); `claude mcp get universal-ai-memory` deve mostrar Connected; `codex mcp list`; Headroom `/health` deve retornar healthy.
- **Identificação:** numa sessão de cliente, `identify_project` com `{"cwd": "<repo>"}` ou `{"name": "<id>"}`.
- **Referência direta:** `read_reference` em `uam://<projeto>/estado/atual` deve responder em uma chamada.
- **Gravação e recuperação:** `save_checkpoint` num cliente, depois `uam://<projeto>/ultimo/checkpoint` em outro. Com isso o compartilhamento entre agentes está provado.
- **Suíte do motor:** `python -B AI-MEMORY/00-Sistema/motor/validar_unificado.py` (sem modelos).

## 4. Manutenção

- **Atualizar:** copie o motor novo e rode `scripts\atualizar.ps1`. Reabra os clientes, porque o MCP e os hooks só recarregam em sessão nova.
- **Backup:** `scripts\memory.ps1 backup` gera um ZIP local com manifesto SHA-256. O instalador guarda `config-backups` antes de alterar perfis.
- **Restaurar:** compare o manifesto, extraia num diretório separado, reconcilie arquivo por arquivo e rode `memory reindex`.
- **Mover diretórios:** cofre movido → rode `instalar.ps1` de novo, porque os clientes guardam caminhos absolutos. Diretório local → `--local-dir`/`UAM_LOCAL_DIR`. Raiz de projeto → `memory project move` ou `memory caminhos registrar`.
- **Alterar porta:** atualize o catálogo e ajuste o serviço e os seus consumidores juntos. No Headroom, isso inclui `--port` e as variáveis `*_BASE_URL`.
- **Incluir ou remover projeto:** `project add` / `project move`. Para remover, retire o projeto do cadastro e preserve as notas em `99-Arquivo`.
- **Falhas:** veja [[PROTOCOLO]] (seção Eficiência e disponibilidade) e `search_knowledge` antes de reinvestigar. Se o Headroom cair, rode `headroom install agent ensure --profile init-user`.
- **Desinstalar:** `scripts\desinstalar.ps1` remove as entradas que o instalador gerencia nos clientes e mantém conhecimento e backups. O Headroom, o RTK e o TokenSave têm desinstaladores próprios.

O estado operacional fica em `%LOCALAPPDATA%\UniversalAIMemory\<id-do-cofre>`: SQLite, locks, logs, cache, exportações e configuração local, sempre fora do OneDrive. A configuração desta máquina está em [[RELATORIO-VALIDACAO]].
