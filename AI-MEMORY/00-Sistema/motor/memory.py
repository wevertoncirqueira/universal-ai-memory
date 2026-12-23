"""Administração da Memória Universal."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from core import AGENTS, CLASSES, TYPES, digest, require
from roots import Hub

RECORDS = {"decision": "DECISOES", "learning": "APRENDIZADOS", "session": "SESSOES",
           "handoff": "TRANSFERENCIAS"}


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--local-dir")
    p.add_argument("--cwd")
    p.add_argument("--json", action="store_true")
    p.add_argument("--root", help="Raiz de memória para comandos administrativos (padrão: a raiz canônica)")
    p.add_argument('--agent', choices=('codex', 'claude'), help='Limita a CLI ao escopo autorizado do cliente')
    commands = p.add_subparsers(dest="command", required=True)
    from bridge_cli import add_bridge
    add_bridge(commands)
    project = commands.add_parser("project").add_subparsers(dest="action", required=True)
    project.add_parser("list")
    project.add_parser("detect").add_argument("--ref", help="ID, alias, nome ou ID de planejamento (sem depender do diretório)")
    alias = project.add_parser("alias", help="Aliases e raízes conhecidas (worktrees, laboratórios, caminhos antigos); só identificam")
    alias.add_argument("--project", required=True)
    alias.add_argument("--add", nargs="*", default=[])
    alias.add_argument("--root", nargs="*", default=[], dest="roots")
    alias.add_argument("--remove", nargs="*", default=[])
    for action in ("archive", "restore"):
        project.add_parser(action).add_argument("--project", required=True)
    move = project.add_parser("move", help="Atualiza o caminho de um projeto pessoal ou público movido ou renomeado")
    move.add_argument("--project", required=True)
    move.add_argument("--repo", required=True)
    add = project.add_parser("add")
    for key in ("id", "name", "repo", "description"):
        add.add_argument("--" + key, required=True)
    add.add_argument("--classification", choices=CLASSES, required=True)
    add.add_argument("--agents", choices=AGENTS, nargs="+", default=["local"])
    add.add_argument("--synthetic", action="store_true")
    for action in ("init", "doctor", "reindex", "refresh", "audit", "backup", "dashboard", "roots"):
        commands.add_parser(action)
    ways = commands.add_parser("caminhos", help="Dicionario canonico de caminhos (consulta local, sem IA)").add_subparsers(
        dest="action", required=True)
    ways.add_parser("gerar", help="Regenera CAMINHOS.md a partir de caminhos.json e dos cadastros")
    check = ways.add_parser("verificar", help="Detecta caminhos quebrados, divergencias e ambientes ambiguos")
    check.add_argument("--sem-git", action="store_true", help="Nao consulta a branch atual dos repositorios")
    check.add_argument("--carimbar", action="store_true", help="Se nao houver erros, atualiza a data de verificacao")
    ways.add_parser("sincronizar", help="Atualiza caminhos.json, CAMINHOS.md e o bloco vivo do ESTADO-ATUAL a partir do Git real")
    ways.add_parser("resolver", help="Projeto, papel do ambiente e locais oficiais do diretorio atual (--cwd) ou de --ref").add_argument("--ref")
    reg = ways.add_parser("registrar", help="Registra ou atualiza um caminho de um projeto")
    reg.add_argument("--project", required=True)
    reg.add_argument("--path-id", required=True)
    reg.add_argument("--path", required=True, help="Caminho absoluto ou com base, ex.: {DEV}/app")
    reg.add_argument("--kind", required=True)
    reg.add_argument("--status", required=True)
    reg.add_argument("--note", default="")
    for action in ("context", "export"):
        cmd = commands.add_parser(action)
        cmd.add_argument("--project")
        cmd.add_argument("--level", type=int, default=1)
        cmd.add_argument("--query", default="")
        if action == "export":
            cmd.add_argument("--authorize-export", action="store_true")
        else:
            cmd.add_argument("--budget", type=int)
            cmd.add_argument("--task", choices=("diagnostico", "implementacao", "pesquisa", "retomada"), default="")
    status = commands.add_parser("status")
    status.add_argument("--project")
    status.add_argument("--body")
    status.add_argument("--revision")
    status.add_argument("--author", default="local")
    search = commands.add_parser("search")
    search.add_argument("query", nargs="?", default="")
    search.add_argument("--project")
    for key in ("category", "tag", "since", "until"):
        search.add_argument("--" + key)
    search.add_argument("--limit", type=int, default=15)
    incoming = commands.add_parser('import-handoff', help='Importa transferência online revisada como informação atribuída')
    incoming.add_argument('--project', required=True)
    incoming.add_argument('--file', type=Path, required=True)
    incoming.add_argument('--provider', choices=('chatgpt', 'claude'), required=True)
    incoming.add_argument('--reviewed', action='store_true', required=True)
    scout = commands.add_parser("scout", help="Universal Context Scout").add_subparsers(dest="action", required=True)
    query = scout.add_parser("query")
    query.add_argument("text")
    query.add_argument("--project")
    query.add_argument("--mode", choices=("local", "auto", "deep"), default="local")
    query.add_argument("--max-tokens", type=int, default=1500)
    query.add_argument("--allow-external", action="store_true")
    for action in ("status", "stats"):
        scout.add_parser(action)
    scout.add_parser("identity")
    for action in ("disable", "enable", "reset", "verify-isolation"):
        scout.add_parser(action).add_argument("--provider", required=True)
    for action in ("grant", "revoke"):
        cmd = scout.add_parser(action)
        cmd.add_argument("--project", required=True)
        cmd.add_argument("--provider", required=True)
        cmd.add_argument("--identity", default="current")
    checkpoint = commands.add_parser('checkpoint')
    checkpoint.add_argument('--project')
    for key in ('title', 'state', 'changes', 'tests', 'pending', 'next-steps'):
        checkpoint.add_argument('--' + key, required=True)
    for key in ('reference', 'learned', 'failed', 'changelog', 'plan-id', 'plan-authorization', 'lesson'):
        checkpoint.add_argument('--' + key, default='')
    checkpoint.add_argument('--plan-status', choices=('em-execucao', 'implementado'), default='')
    know = commands.add_parser('conhecimento', help='Biblioteca de conhecimento (consulta local, sem IA)').add_subparsers(
        dest='action', required=True)
    find = know.add_parser('buscar')
    find.add_argument('query', nargs='?', default='')
    find.add_argument('--category')
    find.add_argument('--state')
    find.add_argument('--tag')
    find.add_argument('--limit', type=int, default=8)
    find.add_argument('--all', action='store_true', help='Inclui notas obsoletas e substituídas')
    keep = know.add_parser('salvar', help='Cria ou atualiza nota compartilhável (origem pessoal ou pública)')
    keep.add_argument('--project')
    for key in ('category', 'title'):
        keep.add_argument('--' + key, required=True)
    keep.add_argument('--body', default='')
    keep.add_argument('--state', default='parcialmente-validado')
    keep.add_argument('--version', default='')
    keep.add_argument('--difficulty', default='')
    keep.add_argument('--skill', default='')
    keep.add_argument('--reason', default='')
    for key in ('tags', 'sources', 'tech', 'applied-in'):
        keep.add_argument('--' + key, nargs='*', default=[])
    for action in ('indice', 'validar', 'skills', 'grafo'):
        know.add_parser(action)
    tele = commands.add_parser('telemetria', help='Telemetria local (sem IA)').add_subparsers(dest='action', required=True)
    resume = tele.add_parser('resumo')
    resume.add_argument('--days', type=int, default=7)
    resume.add_argument('--project')
    events = tele.add_parser('eventos')
    events.add_argument('--limit', type=int, default=30)
    events.add_argument('--kind')
    events.add_argument('--project')
    tele.add_parser('painel').add_argument('--days', type=int, default=30)
    tele.add_parser('coletar')
    tele.add_parser('limpar').add_argument('--older-than-days', type=int, required=True)
    log = commands.add_parser('changelog', help='CHANGELOG.md do projeto').add_subparsers(dest='action', required=True)
    for action in ('mostrar', 'adicionar', 'fechar'):
        item = log.add_parser(action)
        item.add_argument('--project')
        if action == 'adicionar':
            item.add_argument('--entry', action='append', required=True, help="'Categoria: texto' (repita para várias)")
            item.add_argument('--reference', default='')
        if action == 'fechar':
            item.add_argument('--label', required=True, help='Versão ou data que fecha "Em desenvolvimento"')
    for action in RECORDS:
        cmd = commands.add_parser(action)
        if action != "handoff":
            cmd = cmd.add_subparsers(dest="action", required=True).add_parser("add")
        cmd.add_argument("--project")
        cmd.add_argument("--title", required=True)
        cmd.add_argument("--body", required=True)
        cmd.add_argument("--author", default="local")
        cmd.add_argument("--kind", choices=TYPES, default="informacao-do-usuario")
        cmd.add_argument("--tags", nargs="*", default=[])
        for key in ("subject", "expires", "reference"):
            cmd.add_argument("--" + key, default="")
    return p


def run(hub, a):
    hub = hub if isinstance(hub, Hub) else Hub.wrap(hub)
    cmd = a.command
    if a.agent:
        require(cmd in ('context', 'search', 'status', 'checkpoint') or
                cmd == 'conhecimento' and a.action in ('buscar', 'validar') or
                cmd == 'changelog' and a.action in ('mostrar', 'adicionar') or
                cmd == 'telemetria' and a.action in ('resumo', 'eventos') or
                cmd == 'project' and a.action in ('detect', 'list') or
                cmd == 'caminhos' and a.action in ('verificar', 'resolver', 'registrar', 'gerar') or
                cmd == 'scout' and a.action in ('query', 'status', 'stats'),
                'Operação administrativa fora do escopo do agente')
    if cmd == "caminhos":
        import caminhos
        if a.action == "gerar":
            return caminhos.generate(hub)
        if a.action == "sincronizar":
            import sincronia
            return sincronia.sync(hub, local=hub.local, force=True)
        if a.action == "verificar":
            return caminhos.stamp(hub) if a.carimbar else caminhos.check(hub, git=not a.sem_git)
        if a.action == "resolver":
            found = hub.project(project=a.ref) if a.ref else hub.project(cwd=a.cwd or str(Path.cwd()))
            root = hub.canonical.root
            return {"id": found["id"], "environment": found.get("environment"),
                    "locais": caminhos.locais(found["id"], root), "memoria": caminhos.memory_refs(found["id"], root)}
        store, found = hub.route(a.project)  # exige projeto autorizado para este agente
        return caminhos.add_path(hub, found["id"], a.path_id, a.path, a.kind, a.status, a.note)
    if cmd == "scout":
        import scout
        if a.action == "query":
            return scout.context_scout(hub, a.text, project=a.project, cwd=a.cwd or str(Path.cwd()), mode=a.mode,
                                       max_context_tokens=a.max_tokens, allow_external=a.allow_external, agent=a.agent)
        if a.action == "status":
            return scout.scout_status(hub, a.agent)
        if a.action == "stats":
            return scout.scout_stats(hub)
        return scout.admin(hub, a.action, agent=a.agent, **{k: v for k, v in vars(a).items()
                                                            if k in ("provider", "project", "identity")})
    if cmd == "conhecimento":
        import conhecimento as kb
        if a.action == "buscar":
            return kb.search(hub, a.query, a.category, a.state, a.tag, a.limit, a.all)
        if a.action == "salvar":
            project = a.project or hub.project(cwd=a.cwd or str(Path.cwd()))["id"]
            return kb.save(hub, project, a.category, a.title, a.body, a.state, a.tags, a.version, a.sources, a.difficulty,
                           a.tech, a.applied_in, a.skill, a.reason)
        if a.action == "validar":
            return kb.validate(hub)
        if a.action == "skills":
            return {"catalogo": kb.catalog_skills(hub)}
        if a.action == "grafo":
            return kb.export_graph(hub)
        return kb.refresh(hub)
    if cmd == "telemetria":
        import telemetry
        if a.action == "resumo":
            return telemetry.summary(hub, a.days, a.project)
        if a.action == "eventos":
            return telemetry.events(hub, a.limit, a.kind, a.project)
        if a.action == "painel":
            return telemetry.panel(hub, a.days)
        if a.action == "coletar":
            return {"coletado": telemetry.snapshot_external(hub)}
        return telemetry.purge(hub, a.older_than_days)
    if cmd == "changelog":
        import changelog as log
        from core import parse, read
        store, found = hub.route(a.project, a.cwd or str(Path.cwd()))
        if a.action == "mostrar":
            path = store.at(found["memory"], "CHANGELOG.md")
            return {"source": path.relative_to(store.root).as_posix(), "text": parse(read(path))[1]}
        if a.action == "adicionar":
            return log.add(store, found["id"], log.parse_entries("\n".join(a.entry)), a.reference)
        return log.release(store, found["id"], a.label)
    if cmd == "bridge":
        from bridge_cli import run_bridge
        return run_bridge(hub.canonical, a)  # a Bridge só compartilha projetos públicos ou pessoais autorizados
    if cmd == "roots":
        # Classificação e as quatro autorizações (armazenamento, sincronização, acesso, exportação), por projeto.
        return {"roots": {k: {"path": str(s.root), "index": str(s.local), "synced": s.synced,
                              "exclusive": bool(s.policy and s.policy.get("exclusive")),
                              "authorizations": {p["id"]: {"classification": p["classification"]} | s.grants(p)
                                                 for p in s.projects(True) if p["classification"] not in
                                                 ("publica", "pessoal") and not p.get("synthetic")}}
                          for k, s in hub.stores.items()}, "errors": hub.errors}
    if cmd == "project":
        if a.action == "add":
            return hub.register(a.root, a.id, a.name, a.repo, a.description, a.classification, a.agents, a.synthetic)
        if a.action == "move":
            moved = hub.store(a.root).relocate(a.project, a.repo)
            try:  # o dicionario acompanha o novo caminho oficial
                import caminhos
                moved["caminhos"] = caminhos.ensure(hub, a.project, moved["repo"])
            except (OSError, ValueError, KeyError) as error:
                moved["caminhos"] = {"aviso": f"Dicionario nao atualizado: {error}"}
            return moved
        if a.action in ("archive", "restore"):
            return hub.route(a.project)[0].archive(a.project, a.action == "archive")
        if a.action == "alias":
            return hub.alias(a.project, add=a.add, roots=a.roots, remove=a.remove)
        if a.action == "list":
            return hub.projects()
        return hub.project(project=a.ref) if a.ref else hub.project(cwd=a.cwd or str(Path.cwd()))
    if cmd in ("init", "reindex", "refresh"):
        return hub.store(a.root).refresh(full=cmd == "reindex")
    if cmd == "doctor":
        mem = hub.store(a.root)
        with mem.db() as db:
            return {"python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version, "fts5": True,
                    "index": str(mem.local), "memory": str(mem.root),
                    "integrity": db.execute("PRAGMA quick_check").fetchone()[0]}
    if cmd in ("audit", "backup", "dashboard"):
        return getattr(hub.store(a.root), cmd)()
    mem, found = hub.route(a.project, a.cwd or str(Path.cwd()))
    project = found["id"]
    if cmd == "context":
        return mem.context(project, a.level, a.query, a.budget, a.task)
    if cmd == "export":
        return mem.export(project, a.authorize_export, a.level, a.query)
    if cmd == "search":
        return mem.search(project, query=a.query, category=a.category, tag=a.tag, since=a.since,
                          until=a.until, limit=a.limit)
    if cmd == "status":
        return mem.status(project, a.body, a.revision, a.author)
    if cmd == 'checkpoint':
        return mem.checkpoint(project, a.title, a.state, a.changes, a.tests, a.pending, a.next_steps, a.reference,
                              a.learned, a.failed, a.changelog, a.plan_id, a.plan_status, a.plan_authorization,
                              a.lesson)
    if cmd == 'import-handoff':
        path = a.file.resolve(strict=True)
        require(path.is_file() and path.stat().st_size <= 32000, 'Arquivo de handoff inválido ou acima do limite')
        data = path.read_bytes()
        incoming = json.loads(data)
        fields = ('project', 'title', 'state', 'changes', 'tests', 'pending', 'next_steps')
        require(isinstance(incoming, dict) and set(incoming) == set(fields) and
                all(isinstance(value, str) for value in incoming.values()) and incoming['project'] == project,
                'O arquivo deve seguir o modelo e indicar o mesmo projeto')
        incoming.pop('project')
        return mem.checkpoint(project=project, reference=f'Handoff revisado de {a.provider}, SHA-256 {digest(data)}', **incoming)
    return mem.record(RECORDS[cmd], project, a.title, a.body, a.author, a.kind, a.tags,
                      a.subject, a.expires, a.reference)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    try:
        result = run(Hub(local=args.local_dir, agent=args.agent), args)
        print(json.dumps(result, ensure_ascii=False, indent=None if args.json else 2))
    except (ValueError, OSError, sqlite3.Error) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
