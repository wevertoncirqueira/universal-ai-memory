# Manual do usuário

No PowerShell, a partir da raiz do cofre:

```powershell
$mem = Resolve-Path 'AI-MEMORY/00-Sistema/motor/memory.py'
python -B $mem doctor
python -B $mem project add --id meu-projeto --name 'Meu projeto' --repo 'C:\Projetos\MeuProjeto' --description 'Objetivo breve' --classification pessoal --agents local codex claude
python -B $mem --cwd 'C:\Projetos\MeuProjeto' project detect
python -B $mem context --project meu-projeto --level 2
python -B $mem search 'arquitetura' --project meu-projeto --category semantica --since 2026-01-01
python -B $mem dashboard
```

Projetos internos só podem ser cadastrados se a política local `corporate-roots.json` (em `%LOCALAPPDATA%\UniversalAIMemory`) autorizar o ID, o repositório e os agentes; `roots` lista as autorizações. Use `--json` antes do subcomando para JSON compacto. `doctor` verifica Python, SQLite, FTS5 e integridade; `refresh` atualiza somente arquivos cujo conteúdo mudou; `reindex` reconstrói o catálogo; `audit` aponta conflitos e vencimentos; `backup` gera um ZIP local com manifesto SHA-256. O atalho `memory.cmd` é instalado por usuário em AppData quando a instalação global está autorizada.

Para salvar estado, leia `status`, copie `revision` e informe `status --body ... --revision ...`. Para registros, consulte `decision add --help`, `learning add --help`, `session add --help` e `handoff --help`. Edite o conteúdo de contexto e regras no Obsidian preservando a identidade do projeto. Para exportar material público use `export --project <id> --authorize-export` e revise o pacote local antes de transferir qualquer dado.

Para restaurar, compare o manifesto com a cópia, extraia em um diretório separado e reconcilie por arquivo. Execute `reindex` após restaurar.
