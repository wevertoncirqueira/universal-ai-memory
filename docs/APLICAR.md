# Como aplicar

Detalhes completos em [`INSTALACAO.md`](../AI-MEMORY/00-Sistema/INSTALACAO.md). Este é o caminho curto.

## 1. Pré-requisitos

Windows 10/11, PowerShell, Python 3.11+ com SQLite FTS5 e ao menos um cliente com MCP STDIO (Claude Code, Codex ou Antigravity). [ripgrep](https://github.com/BurntSushi/ripgrep) no PATH para a busca textual do Scout.

## 2. Separe o cofre do clone

Copie a pasta `AI-MEMORY` para o local definitivo (ex.: `<pasta-da-memoria>\AI-MEMORY`), **fora** deste clone. Assim a memória real nunca fica dentro de um repositório.

O estado local (índice, política) precisa ficar fora do cofre, da pasta-mãe dele e do OneDrive; o padrão `%LOCALAPPDATA%\UniversalAIMemory` atende.

## 3. Instale

Na pasta que contém `AI-MEMORY`. O instalador altera o perfil dos clientes (MCP, hooks, skill), com backup:

```powershell
& '.\AI-MEMORY\00-Sistema\scripts\instalar.ps1'
```

Reabra as sessões dos clientes. No Codex, aprove os hooks em `/hooks`.

## 4. Cadastre um projeto

```powershell
& '.\AI-MEMORY\00-Sistema\scripts\memory.ps1' project add --id meu-projeto --name 'Meu Projeto' --repo 'C:\caminho\do\repo' --description 'objetivo' --classification pessoal --agents local claude codex
```

Para projeto interno, crie antes `corporate-roots.json` no diretório local, a partir de `exemplo/corporate-roots.example.json`, **somente com autorização real do responsável**.

## 5. Prove que funciona

1. Numa sessão nova de um agente, peça `identify_project` no diretório do projeto.
2. Peça um `save_checkpoint`.
3. Em **outro** agente, leia `uam://meu-projeto/ultimo/checkpoint`.

O passo 3 é a prova de que a memória é compartilhada.

## 6. Regras globais dos agentes (opcional)

`central.propagate` copia um bloco para `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md` e `~/.gemini/GEMINI.md`. A fonte é `01-Projetos/universal-ai-memory/REGRAS.md`, entre os marcadores:

```markdown
<!-- uam:injetavel:inicio -->
- **Minha regra:** texto curto.
<!-- uam:injetavel:fim -->
```

```powershell
python -B .\AI-MEMORY\00-Sistema\scripts\propagar_diretrizes.py
```

As regras originais (autonomia, orquestração) refletem o gosto do dono em `PROTOCOLO.md`, `AUTONOMIA-OPERACIONAL.md` e nas constantes de `install.py`. **Revise-as antes de adotar**: a de autonomia permite push, deploy e migrações dentro do escopo autorizado.

## Desinstalar

```powershell
& '.\AI-MEMORY\00-Sistema\scripts\desinstalar.ps1'
```

Remove o que o instalador gerencia; notas e backups permanecem.
