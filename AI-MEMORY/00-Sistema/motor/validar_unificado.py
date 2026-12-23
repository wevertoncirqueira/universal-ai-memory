"""Regressão agrupada da unificação do cofre (substitui validar_corporativo.py).

Parte A: fixtures sintéticas e temporárias exercitam a política de autorização (armazenamento, sincronização,
acesso, exportação), a negação por padrão, o roteamento, o isolamento, a Bridge e a deduplicação.
Parte B: lê os projetos reais cadastrados (só leitura; o índice local pode ser atualizado) e confere a integridade da
migração, a identificação por diretório, o contexto, o bloqueio de exportação e a compatibilidade com MCP, hooks e CLI.
Não abre sessões de clientes, não repete testes de escala e não toca nos repositórios dos projetos.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bridge import Bridge  # noqa: E402
from core import ID, atomic, local_base, parse, render  # noqa: E402
from indexer import Memory  # noqa: E402
from roots import CANONICAL, Hub, REGISTRY, load_registry  # noqa: E402

MOTOR = Path(__file__).resolve().parent
VAULT = MOTOR.parents[1]
OLD = "ACME-" + "AI-MEMORY"  # nome da raiz corporativa anterior (montado para não casar consigo mesmo)
SIX = {"portal-demo", "catalogo-casas", "erp-reservas", "erp", "universal-ai-memory", "memory-lab",
       "centralizacao-acesso-remoto-agentes", "indicadores-rc"}  # projetos cadastrados (o 8.º entrou em 07/12/2026)
MIGRATED_INTERNAL = ("portal-demo", "catalogo-casas", "erp-reservas", "erp")
INTERNAL = (*MIGRATED_INTERNAL, "indicadores-rc")
RESULTS, METRICS = [], {}


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))


def refuses(name, fn, fragment=""):
    try:
        fn()
    except (ValueError, OSError) as error:
        check(name, fragment.casefold() in str(error).casefold(), str(error))
    else:
        check(name, False, "não recusou")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def policy_entry(repo, **over):
    return {"repo": str(repo), "storage": True, "sync": True, "access": ["local", "claude"], "export": False} | over


def fixture_registry(root, extra, repos):
    return {"version": 2,
            "canonical": {"path": str(root), "classes": ["interna"], "agents": ["local", "claude"], "export": False,
                          "authorization": "fixture", "erp_projects": ["erp-x"],
                          "projects": {
                              "alfa": policy_entry(repos["alfa"]), "beta": policy_entry(repos["beta"]),
                              "erp-x": policy_entry(repos["erp-x"]),
                              "semsync": policy_entry(repos["semsync"], sync=False),
                              "semarmaz": policy_entry(repos["semarmaz"], storage=False),
                              "soclaude": policy_entry(repos["soclaude"], access=["claude"])}},
            "roots": [{"id": "extra", "path": str(extra), "classes": ["interna"], "agents": ["local", "claude"],
                       "export": False, "authorization": "fixture",
                       "projects": {"omega": policy_entry(repos["omega"])}}]}


def plant(root, project, repo, classification="interna", **extra):
    """Simula um cadastro que chegou ao cofre sem passar pelo motor (p. ex. por sincronização)."""
    meta = {"id": project, "name": project.upper(), "repo": str(repo), "description": "plantado", "state": "ativo",
            "classification": classification, "agents": ["local", "claude"], "archived": False, "synthetic": False,
            "created": "2026-01-01T00:00:00+00:00", "updated": "2026-01-01T00:00:00+00:00"} | extra
    atomic(root / "01-Projetos" / project / "INDEX.md", render(meta, project.upper(), "plantado"), new=True)


def part_a():
    tmp = Path(tempfile.mkdtemp(prefix="uam-unif-"))
    local, root, extra = tmp / "local", tmp / "OneDrive-fixture" / "AI-MEMORY", tmp / "extra-root"
    names = ("alfa", "beta", "erp-x", "gamma", "semsync", "semarmaz", "soclaude", "omega", "pess", "pub", "lab",
             "intruso", "erp-y")
    repos = {k: tmp / "repos" / k for k in names}
    for r in repos.values():
        (r / "src").mkdir(parents=True)
    (root / "01-Projetos").mkdir(parents=True)
    extra.mkdir()
    local.mkdir()
    registry = fixture_registry(root, extra, repos)
    (local / REGISTRY).write_text(json.dumps(registry), encoding="utf-8")
    hub = lambda agent=None, base=local: Hub(local=base, agent=agent, root=root)  # noqa: E731
    admin = hub()
    both = ["local", "claude"]

    # A1. raiz canônica única; raiz adicional é opcional; política carregada sem erros
    check("A1 raiz canônica única + raiz adicional opcional", set(admin.stores) == {CANONICAL, "extra"} and not admin.errors,
          admin.errors)
    check("A1 cofre canônico reconhecido como sincronizado; raiz extra, não",
          admin.canonical.synced is True and admin.stores["extra"].synced is False)

    # A2. cadastro interno expressamente autorizado, coexistindo com pessoal, público e laboratório
    for pid in ("alfa", "beta", "erp-x"):
        admin.register(None, pid, pid.upper(), str(repos[pid]), "Projeto de fixture", "interna", both)
    admin.register(None, "pess", "Pessoal", str(repos["pess"]), "Projeto pessoal", "pessoal", both)
    admin.register(None, "pub", "Publico", str(repos["pub"]), "Projeto público", "publica", both)
    admin.register(None, "memory-lab-fx", "Lab", str(repos["lab"]), "Laboratório", "interna", both, True)
    ids = {p["id"] for p in admin.canonical.projects(True)}
    check("A2 seis tipos coexistem no mesmo cofre", ids == {"alfa", "beta", "erp-x", "pess", "pub", "memory-lab-fx"}, ids)
    check("A2 classificação preservada (interna não vira pessoal nem pública)", all(
        p["classification"] == "interna" for p in admin.canonical.projects(True) if p["id"] in ("alfa", "beta", "erp-x")))
    check("A2 autorizações separadas (armazenamento, sincronização, acesso, exportação)",
          admin.canonical.grants(admin.canonical.project("alfa")) ==
          {"storage": True, "sync": True, "access": both, "export": False})
    refuses("A2 registro pelo apelido anterior 'pessoal' ainda roteia para a raiz canônica",
            lambda: admin.register("pessoal", "gamma", "Gamma", str(repos["gamma"]), "x", "interna", both),
            "negado por padrão")

    # A3. negação por padrão e cada autorização isoladamente
    refuses("A3 interno fora da política recusado", lambda: admin.register(
        None, "gamma", "Gamma", str(repos["gamma"]), "x", "interna", both), "negado por padrão")
    refuses("A3 interno sem autorização de armazenamento recusado", lambda: admin.register(
        None, "semarmaz", "S", str(repos["semarmaz"]), "x", "interna", both), "armazenamento")
    refuses("A3 interno sem autorização de sincronização recusado (cofre sincronizado)", lambda: admin.register(
        None, "semsync", "S", str(repos["semsync"]), "x", "interna", both), "sincroniza")
    refuses("A3 agente fora do acesso autorizado recusado", lambda: admin.register(
        None, "soclaude", "S", str(repos["soclaude"]), "x", "interna", ["local", "claude"]), "Agente")
    refuses("A3 repositório divergente do autorizado recusado", lambda: admin.canonical.register(
        "beta", "Beta", str(repos["gamma"]), "x", "interna", both), "armazenamento")
    refuses("A3 classe não autorizada (confidencial) recusada", lambda: admin.register(
        None, "alfa", "Alfa", str(repos["alfa"]), "x", "confidencial", both), "armazenamento")
    refuses("A3 projeto sintético não usa a autorização de projetos reais", lambda: admin.canonical.register(
        "soclaude", "S", str(repos["soclaude"]), "x", "interna", ["claude"], True), "armazenamento")
    refuses("A3 ERP não autorizado recusado, mesmo como pessoal", lambda: admin.register(
        None, "erp-y", "ERP Y", str(repos["erp-y"]), "x", "pessoal", both), "ERP")
    semkey = Memory(root=tmp / "v2" / "AI-MEMORY", local=local)
    refuses("A3 sem política alguma, interno é negado", lambda: semkey.register(
        "x", "X", str(repos["gamma"]), "x", "interna", ["local"]), "negado por padrão")
    refuses("A3 raiz desconhecida recusada", lambda: admin.register(
        "outra", "alfa", "Alfa", str(repos["alfa"]), "x", "interna", both), "Raiz desconhecida")

    # A4. cadastros plantados no cofre não concedem nada (nem 'authorized: true' escrito na nota)
    for pid in ("intruso", "semsync", "semarmaz"):
        plant(root, pid, repos[pid], **({"authorized": True} if pid == "intruso" else {}))
    agent = hub("claude")
    visible = {p["id"] for p in agent.projects()}
    check("A4 interno plantado/sem autorização completa não aparece para agentes",
          not visible & {"intruso", "semsync", "semarmaz"}, visible)
    refuses("A4 interno plantado não é resolvido pelo diretório", lambda: agent.project(cwd=str(repos["intruso"])),
            "Projeto indisponível")
    admin.canonical.refresh()
    with admin.canonical.db() as db:
        indexed = {r[0] for r in db.execute("SELECT DISTINCT project FROM notes")}
    check("A4 interno não autorizado não entra no índice", not indexed & {"intruso", "semsync", "semarmaz"}, indexed)
    refuses("A4 interno plantado sem política não é cadastrável pelo ID", lambda: admin.canonical.set_note(
        "intruso", "REGRAS", "x"), "Projeto indisponível")
    note = root / "01-Projetos" / "alfa" / "DECISOES" / "plantada.md"
    atomic(note, render({"id": "z" * 8, "project": "alfa", "classification": "confidencial", "kind": "informacao-do-usuario"},
                        "Plantada", "texto"), new=True)
    rep = admin.canonical.refresh(project="alfa")
    check("A4 nota confidencial plantada em projeto interno é rejeitada",
          any("Classificação excluída" in r["reason"] for r in rep["rejected"]), rep["rejected"])
    note.unlink()

    # A5. identificação por diretório, visibilidade por agente, isolamento entre projetos
    found = {pid: agent.project(cwd=str(repos[pid] / "src")) for pid in ("alfa", "beta", "erp-x")}
    check("A5 identificação pelo diretório (subpasta)", all(
        found[k]["id"] == k and found[k]["root"] == CANONICAL for k in found))
    refuses("A5 diretório não cadastrado recusado", lambda: agent.project(cwd=str(repos["gamma"])), "Projeto indisponível")
    codex = hub("codex")
    check("A5 agente sem acesso não enxerga projetos internos", not {p["id"] for p in codex.projects()} & {
        "alfa", "beta", "erp-x"})
    agent.record("DECISOES", "alfa", "Decisão alfa", "Marcador exclusivo zircônio para o projeto alfa.",
                 kind="decisao-aprovada", subject="uso-zirconio", reference="fixture")
    agent.record("APRENDIZADOS", "beta", "Aprendizado beta", "Marcador exclusivo tungstênio para o projeto beta.")
    admin.canonical.set_note("alfa", "REGRAS", "Regra alfa crítica de fixture.")
    check("A5 busca encontra o próprio projeto", any("zircônio" in r["text"] for r in agent.search("alfa", query="zirconio")))
    check("A5 isolamento entre projetos", not agent.search("beta", query="zirconio") and
          not any("tungst" in r["text"] for r in agent.search("alfa", query="tungstenio")))
    ctx = [agent.context("alfa", 1), agent.context("alfa", 2, "zircônio"), agent.context("alfa", 3),
           agent.context("alfa", 4, "zircônio")]
    check("A5 limites de contexto 500/1500/3000/6000", [c["budget"] for c in ctx] == [500, 1500, 3000, 6000] and all(
        c["approx_tokens"] <= c["budget"] for c in ctx), [c["approx_tokens"] for c in ctx])
    check("A5 contexto traz só o projeto identificado", all(
        r["source"].startswith("01-Projetos/alfa/") for c in ctx for r in c["passages"]))
    refuses("A5 nível 4 exige consulta", lambda: agent.context("alfa", 4), "consulta")
    refuses("A5 ID com travessia recusado", lambda: agent.record("DECISOES", "../beta", "t", "b"), "")
    refuses("A5 caminho fora da raiz recusado", lambda: admin.canonical.at("..", "x"), "fora da raiz")
    log = admin.canonical.local / "logs" / "access.jsonl"
    logged = {json.loads(line)["project"] for line in log.read_text(encoding="utf-8").splitlines()} if log.is_file() else set()
    check("A5 trilha de acesso cobre só projetos internos autorizados", logged and logged <= {"alfa", "beta", "erp-x"}, logged)
    check("A5 trilha sem conteúdo de memória", "zirc" not in (log.read_text(encoding="utf-8") if log.is_file() else ""))

    # A6. exportação e Bridge: armazenar e sincronizar não autorizam exportar
    for pid in ("alfa", "pess"):
        refuses(f"A6 exportação recusada para {pid}", lambda pid=pid: admin.canonical.export(pid, True), "bloqueada")
    refuses("A6 exportação sem autorização expressa recusada", lambda: admin.canonical.export("pub", False), "")
    check("A6 projeto público segue exportável localmente", Path(admin.canonical.export("pub", True)["file"]).is_file())
    bridge = Bridge(admin.canonical)
    refuses("A6 Memory Bridge recusa projeto interno", lambda: bridge.authorize(
        "alfa", "chatgpt-online", "manual", ["CONTEXTO.md"]), "público ou pessoal")
    bridge.dashboard()
    panel = (root / "00-Sistema" / "MEMORY-BRIDGE-PAINEL.md").read_text(encoding="utf-8")
    check("A6 painel da Bridge não lista projetos internos", "## alfa" not in panel and "## pub" in panel)

    # A7. painel com categorias, classificações e filtros
    admin.canonical.dashboard()
    dash = (root / "INDEX.md").read_text(encoding="utf-8")
    check("A7 painel separa categorias com contagem", all(h in dash for h in (
        "## Projetos pessoais (1)", "## Projetos corporativos (3)", "## Laboratório (1)", "## Projetos públicos (1)")))
    check("A7 painel traz classificações e tags de filtro", all(t in dash for t in (
        "#categoria/corporativo", "#classificacao/interna", "#categoria/laboratorio", "#categoria/pessoal")))
    check("A7 painel preserva links internos e não lista o plantado", "[[01-Projetos/alfa/INDEX|ALFA]]" in dash and
          "INTRUSO" not in dash and "[[00-Sistema/PROTOCOLO|Protocolo]]" in dash)

    # A8. deduplicação e idempotência
    first = agent.record("APRENDIZADOS", "beta", "Aprendizado beta", "Marcador exclusivo tungstênio para o projeto beta.")
    check("A8 deduplicação de registros (agente)", first.get("reused") is True)
    c1 = agent.checkpoint("beta", "cp", "estado", "alt", "testes", "pend", "prox")
    c2 = agent.checkpoint("beta", "cp", "estado", "alt", "testes", "pend", "prox")
    check("A8 checkpoint idempotente", c2.get("reused") is True and c1["source"] == c2["source"])
    n1, n2 = (admin.canonical.set_note("beta", "ROADMAP", "Roadmap fixture") for _ in range(2))
    check("A8 nota-base idempotente", not n1["reused"] and n2["reused"])

    # A9. raiz adicional opcional (capacidade preservada, não exigida)
    admin.register("extra", "omega", "OMEGA", str(repos["omega"]), "Projeto na raiz opcional", "interna", both)
    check("A9 raiz adicional opcional serve seu projeto autorizado", agent.project(cwd=str(repos["omega"]))["root"] == "extra")
    refuses("A9 raiz adicional exclusiva recusa projeto não autorizado", lambda: admin.register(
        "extra", "pess2", "P", str(repos["gamma"]), "x", "pessoal", both), "só aceita projetos autorizados")
    refuses("A9 projeto da raiz adicional não vaza para a canônica", lambda: admin.canonical.project("omega"),
            "Projeto indisponível")
    refuses("A9 ID já cadastrado em outra raiz recusado", lambda: admin.register(
        "extra", "alfa", "A", str(repos["alfa"]), "x", "interna", both), "")
    refuses("A9 exportação da raiz adicional bloqueada", lambda: admin.stores["extra"].export("omega", True), "bloqueada")

    # A10. endurecimento do registro: nada é concedido por política inválida
    def load_with(mutate):
        reg = json.loads(json.dumps(registry))
        mutate(reg)
        folder = tmp / ("reg" + str(len(RESULTS)))
        folder.mkdir()
        (folder / REGISTRY).write_text(json.dumps(reg), encoding="utf-8")
        return load_registry(folder)

    c, _, errs = load_with(lambda r: r["canonical"].update(export=True))
    check("A10 política com exportação liberada é ignorada", c is None and errs, errs)
    c, _, errs = load_with(lambda r: r["canonical"]["projects"]["alfa"].update(export=True))
    check("A10 projeto com exportação liberada invalida a política", c is None and errs, errs)
    c, _, errs = load_with(lambda r: r["canonical"]["projects"]["alfa"].update(access=["codex"]))
    check("A10 acesso fora dos agentes da política é recusado", c is None and errs, errs)
    c, _, errs = load_with(lambda r: r["canonical"]["projects"]["alfa"].pop("storage"))
    check("A10 sem 'storage' explícito, nada é autorizado (negação por padrão)",
          c and c["projects"]["alfa"]["storage"] is False and not errs, errs)
    c, _, errs = load_with(lambda r: r["canonical"].update(classes=["pessoal"]))
    check("A10 classe pessoal/pública não pode ser objeto da política interna", c is None and errs, errs)
    c, ex, errs = load_with(lambda r: r["roots"][0].update(id="pessoal"))
    check("A10 raiz adicional não pode usar o nome da raiz canônica", not ex and errs, errs)
    other = tmp / "local-outra"
    other.mkdir()
    reg = json.loads(json.dumps(registry))
    reg["canonical"]["path"] = str(tmp / "outra-raiz")
    (other / REGISTRY).write_text(json.dumps(reg), encoding="utf-8")
    stray = Hub(local=other, root=root)
    check("A10 política que aponta para outra raiz não se aplica à raiz canônica",
          stray.canonical.policy is None and stray.errors and not stray.canonical.grants({"id": "alfa"})["storage"],
          stray.errors)
    return tmp


def part_b():
    local = local_base()
    backups = Path(os.environ.get("UAM_UNIF_BACKUP", local / "backups-unificacao-20261201"))
    hub = Hub()
    projects = {p["id"]: p for p in hub.projects(True)}
    check("B1 os projetos cadastrados estão presentes e únicos", set(projects) == SIX, sorted(projects))
    check("B1 uma única raiz ativa (a canônica) e política sem erros", list(hub.stores) == [CANONICAL] and not hub.errors,
          (list(hub.stores), hub.errors))
    check("B1 classificação preservada: 4 internos, 1 pessoal, laboratório sintético", all(
        projects[i]["classification"] == "interna" for i in INTERNAL) and
          projects["universal-ai-memory"]["classification"] == "pessoal" and projects["memory-lab"]["synthetic"] is True)
    check("B1 todos em AI-MEMORY/01-Projetos/<id>", all((VAULT / "01-Projetos" / i / "INDEX.md").is_file() for i in SIX))

    # B2. integridade dos registros migrados, byte a byte, contra o backup verificado
    manifest = json.loads((backups / (OLD + "-pre.manifest.json")).read_text(encoding="utf-8"))
    mine = {r: h for r, h in manifest.items() if r.startswith("01-Projetos/")}
    # Notas de estado podem evoluir depois da migração (ESTADO-ATUAL, REGRAS...); registros históricos não mudam.
    mutable = {"INDEX.md", "CONTEXTO.md", "ESTADO-ATUAL.md", "ARQUITETURA.md", "REGRAS.md", "ROADMAP.md", "PENDENCIAS.md", "HANDOFF.md"}
    bad = [r for r, h in mine.items() if not (VAULT / r).is_file() or (
        sha((VAULT / r).read_bytes()) != h and not (r.count("/") == 2 and r.rsplit("/", 1)[1] in mutable))]
    # Visões e registros gerados pela v1.4.0 (HISTORICO.md, ATIVIDADE/) não fazem parte do conteúdo migrado.
    found = {p.relative_to(VAULT).as_posix() for i in MIGRATED_INTERNAL for p in (VAULT / "01-Projetos" / i).rglob("*")
             if p.is_file() and p.name not in ("HISTORICO.md", "CHANGELOG.md") and "ATIVIDADE" not in p.relative_to(VAULT).parts}
    later = {f for f in found - set(mine) if Path(f).name[:10] >= "2026-12-02"}  # registros criados depois da migração
    check("B2 103 arquivos dos quatro projetos idênticos ao backup (SHA-256); só notas de estado evoluíram", len(mine) == 103
          and not bad and found - later == set(mine), (len(mine), bad[:3], sorted((found - later) ^ set(mine))[:3]))
    meta_bad = []
    for rel in mine:
        if rel.endswith(".md"):
            meta, _, _ = parse((VAULT / rel).read_bytes())
            if meta.get("project", rel.split("/")[1]) != rel.split("/")[1]:
                meta_bad.append(rel)
    check("B2 metadados e identificadores preservados (projeto de cada nota = pasta)", not meta_bad, meta_bad[:3])
    pre = json.loads((backups / "corporate-roots.json.pre").read_text(encoding="utf-8"))["roots"][0]["projects"]
    check("B2 repositórios cadastrados idênticos aos da autorização anterior", all(
        os.path.normcase(projects[i]["repo"]) == os.path.normcase(pre[i]["repo"]) for i in MIGRATED_INTERNAL))
    findings = hub.audit()["findings"]
    check("B2 auditoria sem conflitos, duplicatas ou segredos", not findings, findings[:3])
    ids = {}
    for p in (VAULT / "01-Projetos").glob("*/*/*.md"):
        meta, _, _ = parse(p.read_bytes())
        if meta.get("id"):
            ids.setdefault(meta["id"], []).append(p.name)
    check("B2 identificadores de registro únicos em todo o cofre", all(len(v) == 1 for v in ids.values()),
          [k for k, v in ids.items() if len(v) > 1][:3])
    with hub.canonical.db() as db:
        rows = dict(db.execute("SELECT project, COUNT(*) FROM notes GROUP BY project").fetchall())
    check("B2 índice canônico cobre os projetos cadastrados", set(rows) == SIX and all(rows[i] >= 20 for i in MIGRATED_INTERNAL)
          and rows.get("indicadores-rc", 0) >= 8, rows)

    # B3. cadastro interno autorizado no cofre canônico; recusa de projetos internos não autorizados
    policy = hub.canonical.policy
    check("B3 política canônica: classe interna, exportação bloqueada, ERP autorizado", policy and policy["classes"] == [
        "interna"] and policy["export"] is False and policy["erp_projects"] == ["erp", "erp-reservas"])
    check("B3 quatro autorizações vigentes por projeto interno", all(
        hub.canonical.grants(projects[i]) == {"storage": True, "sync": True, "access": ["local", "codex", "claude", "antigravity"],
                                              "export": False} for i in INTERNAL))
    refuses("B3 novo projeto interno não autorizado é recusado", lambda: hub.register(
        None, "novo-interno", "Novo", tempfile.gettempdir(), "x", "interna", ["local"]), "negado por padrão")
    refuses("B3 ERP novo não autorizado é recusado", lambda: hub.register(
        None, "erp-novo", "ERP novo", tempfile.gettempdir(), "x", "pessoal", ["local"]), "ERP")

    # B4. identificação automática por diretório (somente leitura de caminhos; nenhum repositório é aberto)
    for agent in ("claude", "codex", "antigravity"):  # antigravity nos internos: registro f5960cd2 (2026-12-07)
        h = Hub(agent=agent)
        check(f"B4 identificação por diretório ({agent})", all(
            h.project(cwd=projects[i]["repo"])["id"] == i for i in SIX if i != "memory-lab") and
              h.project(cwd=str(Path(projects["erp"]["repo"]) / "src" / "x"))["id"] == "erp")
    refuses("B4 diretório não cadastrado recusado", lambda: Hub(agent="claude").project(cwd=os.environ.get(
        "SystemRoot", "C:\\Windows")), "Projeto indisponível")

    # B5. isolamento lógico e recuperação contextual, projeto a projeto
    queries = {"portal-demo": "frontend", "catalogo-casas": "Excel", "erp-reservas": "reserva", "erp": "ranking",
               "universal-ai-memory": "motor", "memory-lab": "memoria",
               "centralizacao-acesso-remoto-agentes": "agentes", "indicadores-rc": "relatorio"}
    agent = Hub(agent="claude")
    for pid in sorted(SIX):
        own = f"01-Projetos/{pid}/"
        c1, c2 = agent.context(pid, 1), agent.context(pid, 2, queries[pid])
        c3, c4 = agent.context(pid, 3), agent.context(pid, 4, queries[pid])
        METRICS[pid] = c1["approx_tokens"]
        check(f"B5 {pid}: níveis 1-4 dentro de 500/1500/3000/6000", c1["approx_tokens"] <= 500 and c2["approx_tokens"] <= 1500
              and c3["approx_tokens"] <= 3000 and c4["approx_tokens"] <= 6000,
              [c["approx_tokens"] for c in (c1, c2, c3, c4)])
        check(f"B5 {pid}: contexto e busca só do próprio projeto", all(
            r["source"].startswith(own) for c in (c1, c2, c3, c4) for r in c["passages"]) and all(
            r["source"].startswith(own) for r in agent.search(pid, query=queries[pid])))
        check(f"B5 {pid}: recuperação contextual encontra conteúdo", bool(c1["passages"]) and bool(
            agent.search(pid, query=queries[pid])), queries[pid])

    # B6. exportação corporativa continua bloqueada
    for pid in (*MIGRATED_INTERNAL, "universal-ai-memory"):
        refuses(f"B6 exportação recusada para {pid}", lambda pid=pid: hub.canonical.export(pid, True), "bloqueada")
    bridge = Bridge(hub.canonical)
    for pid in MIGRATED_INTERNAL:
        refuses(f"B6 Memory Bridge recusa {pid}", lambda pid=pid: bridge.authorize(
            pid, "claude-online", "manual", ["CONTEXTO.md"]), "público ou pessoal")

    # B7. compatibilidade com MCP, hooks e CLI, nos processos reais (leitura)
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_projects", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
                "name": "identify_project", "arguments": {"cwd": projects["erp-reservas"]["repo"]}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {
                "name": "get_context", "arguments": {"project": "portal-demo"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {
                "name": "get_context", "arguments": {"project": "nao-cadastrado"}}}]
    expected = {"list_projects", "identify_project", "get_context", "search_memory", "get_status", "get_decisions",
                "update_status", "audit_memory", "save_checkpoint", "save_decision", "save_learning", "save_session",
                "save_handoff", "context_scout", "scout_status", "scout_stats", "search_knowledge", "save_knowledge", "read_reference", "edit_reference", "save_lesson"}
    for agent_name in ("claude", "codex"):
        out = subprocess.run([sys.executable, "-B", str(MOTOR / "mcp_memory.py"), "--agent", agent_name],
                             input="\n".join(map(json.dumps, msgs)) + "\n", capture_output=True, text=True,
                             encoding="utf-8", timeout=120)
        reply = {json.loads(line)["id"]: json.loads(line) for line in out.stdout.splitlines() if line.strip()}
        tools = {t["name"] for t in reply[2]["result"]["tools"]}
        listed = json.loads(reply[3]["result"]["content"][0]["text"])
        check(f"B7 MCP {agent_name}: 21 ferramentas (16 anteriores + conhecimento + referências + lições)", tools == expected, sorted(expected ^ tools))
        check(f"B7 MCP {agent_name}: lista os projetos cadastrados, IDs válidos, raiz única", {p["id"] for p in listed} == SIX and
              all(ID.fullmatch(p["id"]) and p["root"] == CANONICAL for p in listed))
        check(f"B7 MCP {agent_name}: identifica por diretório e recupera contexto",
              json.loads(reply[4]["result"]["content"][0]["text"])["id"] == "erp-reservas" and
              json.loads(reply[5]["result"]["content"][0]["text"])["project"]["id"] == "portal-demo")
        check(f"B7 MCP {agent_name}: projeto desconhecido é recusado", reply[6]["result"].get("isError") is True)
    for pid in (*MIGRATED_INTERNAL, "universal-ai-memory"):
        payload = {"hook_event_name": "SessionStart", "cwd": projects[pid]["repo"], "session_id": "unif-regressao"}
        out = subprocess.run([sys.executable, "-B", str(MOTOR / "session_hook.py"), "--agent", "claude"],
                             input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", timeout=120)
        text = json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"] if out.stdout.strip() else ""
        check(f"B7 hook SessionStart injeta o contexto de {pid}", out.returncode == 0 and f'"id":"{pid}"' in text and
              all(f"01-Projetos/{o}/" not in text for o in SIX if o != pid))
    out = subprocess.run([sys.executable, "-B", str(MOTOR / "session_hook.py"), "--agent", "claude"], input=json.dumps(
        {"hook_event_name": "SessionStart", "cwd": os.environ.get("SystemRoot", "C:\\Windows")}),
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    # desde 07/12: sem cadastro, o SessionStart entrega so a orientacao generica (pastas de agentes do OpenBot), sem
    # nenhum dado de projeto; continua sem bloquear
    text = json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"] if out.stdout.strip() else ""
    check("B7 hook em diretório sem cadastro não bloqueia e só orienta, sem dados de projeto", out.returncode == 0 and
          "decision" not in out.stdout and "identify_project" in text and "01-Projetos/" not in text and '"id":' not in text)
    cli = lambda *a: subprocess.run([sys.executable, "-B", str(MOTOR / "memory.py"), "--json", *a],  # noqa: E731
                                    capture_output=True, text=True, encoding="utf-8", timeout=120)
    roots = json.loads(cli("roots").stdout)
    check("B7 CLI roots: uma raiz, quatro autorizações por projeto interno", list(roots["roots"]) == [CANONICAL] and set(
        roots["roots"][CANONICAL]["authorizations"]) == set(INTERNAL) and not roots["errors"])
    detect = cli("--agent", "codex", "--cwd", projects["erp"]["repo"], "project", "detect")
    check("B7 CLI detect por diretório", detect.returncode == 0 and json.loads(detect.stdout)["id"] == "erp")
    ctx = cli("--agent", "claude", "context", "--project", "catalogo-casas")
    check("B7 CLI context", ctx.returncode == 0 and json.loads(ctx.stdout)["approx_tokens"] <= 500)
    denied = cli("--agent", "claude", "project", "add", "--id", "x", "--name", "x", "--repo", tempfile.gettempdir(),
                 "--description", "x", "--classification", "interna")
    check("B7 CLI de agente não administra cadastros", denied.returncode != 0)

    # B8. nenhuma referência ativa à raiz corporativa anterior; ela permanece só como backup
    history = {"CHANGELOG.md", "RELATORIO-VALIDACAO.md"}
    active = [p for p in VAULT.rglob("*") if p.is_file() and p.suffix in (".md", ".py", ".json", ".ps1")
              and "99-Arquivo" not in p.parts and "__pycache__" not in p.parts and p.name not in history
              and not {"TRANSFERENCIAS", "DECISOES", "SESSOES", "APRENDIZADOS"} & set(p.parts)  # registros históricos
              and not p.name.startswith(".uam-")]
    home = Path.home()
    configs = [home / ".claude.json", home / ".claude" / "settings.json", home / ".claude" / "CLAUDE.md",
               home / ".codex" / "config.toml", home / ".codex" / "hooks.json", home / ".codex" / "AGENTS.md",
               local / REGISTRY, *list(local.glob("*/installation.json")), *list(local.glob("bin/*")),
               *list((home / ".claude" / "skills" / "universal-ai-memory").glob("*")),
               *list((home / ".agents" / "skills" / "universal-ai-memory").glob("*")),
               *list((home / ".claude" / "rules").glob("*.md"))]
    hits = [str(p) for p in (*active, *configs) if p.is_file() and OLD.casefold() in p.read_text(
        encoding="utf-8", errors="replace").casefold()]
    check("B8 sem referências ativas à raiz anterior (motor, documentos, configurações, registro, skills)", not hits, hits[:5])
    raw = json.loads((local / REGISTRY).read_text(encoding="utf-8"))
    check("B8 registro não ativa raiz alguma além da canônica", raw.get("roots") == [] and "canonical" in raw)
    old_root = Path(os.environ.get("USERPROFILE", str(home))) / OLD
    old_manifest = manifest
    intact = old_root.is_dir() and all((old_root / r).is_file() and sha((old_root / r).read_bytes()) == h
                                       for r, h in old_manifest.items())
    check("B8 raiz anterior preservada, intacta e fora do roteamento (backup de recuperação)", intact and all(
        not Path(s.root).samefile(old_root) for s in hub.stores.values()))
    # integrações preservadas
    claude_cfg = (home / ".claude.json").read_text(encoding="utf-8", errors="replace")
    codex_cfg = (home / ".codex" / "config.toml").read_text(encoding="utf-8", errors="replace")
    hooks = (home / ".codex" / "hooks.json").read_text(encoding="utf-8", errors="replace")
    check("B8 MCP, Headroom, TokenSave e hooks preservados nas configurações", all(
        k in claude_cfg for k in ("universal-ai-memory", "headroom", "tokensave")) and all(
        k in codex_cfg for k in ("universal-ai-memory", "headroom")) and "SessionStart" in hooks)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    tmp = None
    try:
        tmp = part_a()
        part_b()
    finally:
        if tmp:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
    failed = [r for r in RESULTS if not r[1]]
    for name, ok, detail in RESULTS:
        print(("OK   " if ok else "FALHA"), name, "" if ok else f"({detail})")
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} verificações aprovadas")
    print("Contexto inicial (nível 1, tokens estimados):", json.dumps(METRICS, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
