"""Validação consolidada da v1.5.0: biblioteca de conhecimento, changelog, checkpoint com aprendizado e telemetria.

Usa um cofre sintético temporário (política fixture com um projeto interno) e, ao final, confere o cofre real somente
por leitura (changelogs dos seis projetos, validação da biblioteca, 20 ferramentas MCP). Sem chamadas a modelos.
"""
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import changelog  # noqa: E402
import conhecimento as kb  # noqa: E402
import telemetry  # noqa: E402
from core import NOTES, SECRET, parse, read  # noqa: E402
from roots import REGISTRY, Hub  # noqa: E402
from validar_unificado import fixture_registry  # noqa: E402

MOTOR = Path(__file__).resolve().parent
VAULT = MOTOR.parents[1]
SIX = ("portal-demo", "catalogo-casas", "erp-reservas", "erp", "universal-ai-memory", "memory-lab")
RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))


def refuses(name, fn, fragment=""):
    try:
        fn()
    except (ValueError, OSError) as error:
        check(name, fragment.casefold() in str(error).casefold(), str(error))
    else:
        check(name, False, "não recusou")


def fixture():
    tmp = Path(tempfile.mkdtemp(prefix="uam-conh-"))
    local, root, extra = tmp / "local", tmp / "vault" / "AI-MEMORY", tmp / "extra"
    names = ("alfa", "beta", "erp-x", "semsync", "semarmaz", "soclaude", "omega", "pess", "pub")
    repos = {k: tmp / "repos" / k for k in names}
    for r in repos.values():
        r.mkdir(parents=True)
    (root / "01-Projetos").mkdir(parents=True)
    extra.mkdir()
    local.mkdir()
    (local / REGISTRY).write_text(json.dumps(fixture_registry(root, extra, repos)), encoding="utf-8")
    hub = Hub(local=local, root=root)
    both = ["local", "claude"]
    hub.register(None, "alfa", "Alfa", str(repos["alfa"]), "Interno", "interna", both)
    hub.register(None, "pess", "Pessoal", str(repos["pess"]), "Pessoal", "pessoal", both)
    hub.register(None, "pub", "Publico", str(repos["pub"]), "Publico", "publica", both)
    return tmp, hub, local


def part_a(hub, local):
    store = hub.canonical
    # changelog nasce com o cadastro
    log = store.at("01-Projetos", "pess", "CHANGELOG.md")
    check("C1 cadastro cria CHANGELOG.md com 'Em desenvolvimento'", log.is_file() and "## Em desenvolvimento" in parse(read(log))[1])

    # checkpoint com aprendizado e changelog: uma chamada, idempotente
    args = dict(project="pess", title="Corrige login", state="Estado atual", changes="Alterou auth", tests="12/12",
                pending="nenhuma", next_steps="publicar", reference="commit abc1234",
                learned="Token com expiração curta resolve; comprovado pelo teste de sessão.",
                failed="Hipótese: cookie sem SameSite. Causa não confirmada.",
                changelog="Corrigido: login expirava cedo\nSegurança: sessão com expiração curta")
    first = hub.checkpoint(**args)
    again = hub.checkpoint(**args)
    check("C2 checkpoint grava handoff, aprendizado e changelog", all(k in first for k in ("source", "learning", "changelog")), first)
    check("C2 checkpoint repetido não duplica (handoff, aprendizado, changelog)",
          again.get("reused") and again["learning"] == first["learning"] and again["changelog"]["added"] == 0, again)
    text = parse(read(log))[1]
    check("C2 changelog com categorias na ordem e referência ao checkpoint",
          text.index("### Corrigido") < text.index("### Segurança") and f"[[{first['source'][:-3]}]]" in text, text[:400])
    meta, body, _ = parse(read(store.at(first["learning"])))
    check("C2 aprendizado com 'reference' vira resultado-validado e traz as duas seções",
          meta["kind"] == "resultado-validado" and "O que funcionou" in body and "O que deu errado" in body)
    plain = hub.checkpoint(project="pess", title="Sem aprendizado", state="s", changes="c", tests="t", pending="p", next_steps="n")
    check("C2 checkpoint antigo (cinco campos) continua igual", set(plain) >= {"id", "source"} and "learning" not in plain)
    hyp = hub.checkpoint(project="pess", title="Só hipótese", state="s", changes="c", tests="t", pending="p", next_steps="n",
                         failed="Causa provável: cache.")
    check("C2 aprendizado sem referência fica como hipótese", parse(read(store.at(hyp["learning"])))[0]["kind"] == "hipotese")
    refuses("C2 categoria de changelog inválida é recusada e nada é gravado", lambda: hub.checkpoint(
        project="pess", title="Inválido", state="s", changes="c", tests="t", pending="p", next_steps="n", changelog="Inventado: x"),
            "Categoria")
    refuses("C2 segredo no aprendizado é recusado", lambda: hub.checkpoint(
        project="pess", title="Segredo", state="s", changes="c", tests="t", pending="p", next_steps="n",
        learned="password: SuperSecreta12345"), "segredo")
    refuses("C2 marcação de chamada de ferramenta vazada no campo é recusada", lambda: hub.checkpoint(
        project="pess", title="Malformado", state="s", changes="c", tests="t", pending="p", next_steps="n",
        learned="ok", failed="causa x</failed>\n<parameter name=\"changelog\">Adicionado: y"), "marcação")
    check("C2 changelog sem linhas em branco duplas", "\n\n\n" not in parse(read(log))[1], parse(read(log))[1][:300])
    closed = changelog.release(store, "pess", "1.0.0")
    check("C2 'fechar' cria a seção da versão e reabre 'Em desenvolvimento'",
          closed["released"] == "1.0.0" and "## 1.0.0" in parse(read(log))[1] and "Nenhuma mudança registrada ainda." in parse(read(log))[1])

    # biblioteca: escopo, estados e busca
    item = kb.save(hub, "pess", "procedimentos", "Reiniciar o servidor MCP", "## Passos\n\nReinicie o cliente.",
                   state="validado", sources=["teste manual"], tags=["mcp"], version="1.0")
    check("C3 nota compartilhável criada com origem pessoal", (store.root / item["source"]).is_file())
    refuses("C3 'validado' sem fontes é recusado", lambda: kb.save(hub, "pess", "metodos", "Sem prova", "texto", state="validado"), "fontes")
    refuses("C3 origem interna é recusada na biblioteca compartilhada", lambda: kb.save(
        hub, "alfa", "metodos", "Detalhe interno", "texto"), "interna")
    refuses("C3 applied_in interno é recusado", lambda: kb.save(hub, "pess", "metodos", "Aplicado", "texto", applied_in=["alfa"]), "applied_in")
    refuses("C3 segredo na nota é recusado", lambda: kb.save(hub, "pess", "metodos", "Com segredo", "token: ghp_abcdefghijklmnopqrstuv123456"), "segredo")
    found = kb.search(hub, "reiniciar servidor")
    check("C3 busca local encontra a nota com estado e validade", found["results"] and found["results"][0]["validity"] == "vigente", found)
    kb.save(hub, "pess", "procedimentos", "Reiniciar o servidor MCP", state="obsoleto", reason="cliente mudou")
    check("C3 nota obsoleta sai da busca padrão e volta com include_inactive",
          not kb.search(hub, "reiniciar servidor")["results"] and kb.search(hub, "reiniciar servidor", include_inactive=True)["results"])
    note = parse(read(store.at(item["source"])))
    check("C3 histórico de estado preservado (validado → obsoleto)", [h["state"] for h in note[0]["history"]] == ["validado", "obsoleto"]
          and "validado → obsoleto" in note[1])
    internal = kb.save_project(hub, "alfa", "bugs", "Bug do projeto interno", "Sintoma e solução.", state="hipotese")
    check("C3 conhecimento de projeto interno vai para APRENDIZADOS do projeto e não para a biblioteca",
          internal["source"].startswith("01-Projetos/alfa/APRENDIZADOS/") and not kb.search(hub, "projeto interno")["results"])
    check("C3 validação da biblioteca sem problemas", kb.validate(hub)["problems"] == [], kb.validate(hub))
    kb.refresh(hub)
    shared = (store.root / "02-Conhecimento" / "INDEX.md").read_text(encoding="utf-8")
    corp = (store.root / "02-Conhecimento" / "INDEX-CORPORATIVO.md").read_text(encoding="utf-8")
    check("C3 índice compartilhável não cita o projeto interno; o corporativo é separado",
          "Bug do projeto interno" not in shared and "alfa" not in shared.replace("Alfa", "") and "Bug do projeto interno" in corp)
    graph = json.loads((Path(store.local) / "nexus" / "graph.json").read_text(encoding="utf-8"))
    alfa = next(n for n in graph["nodes"] if n["id"] == "projeto:alfa")
    check("C3 grafo do Nexus: projeto interno só como nó anônimo, sem títulos",
          alfa["title"] == "alfa" and "Bug do projeto interno" not in json.dumps(graph))

    # telemetria
    tel = Hub(local=local, root=store.root, agent="claude")
    telemetry.record(tel, "skill", "frontend-design", "pess", "abc")
    telemetry.record(tel, "memory", "get_context", "pess", None, 900, 12, level=1)
    telemetry.record(tel, "scout", "auto", "pess", None, 3000, 50, origin="mcp", cached=True, sufficient=False,
                     tokensave=True, note="externo-nao-autorizado", provider="nenhum")
    check("C4 registro rejeita nome inválido sem levantar exceção", telemetry.record(tel, "x", "nome com espaço e ; perigoso") is True)
    summary = telemetry.summary(tel, 1)
    check("C4 resumo agrega skills, Scout e bloqueios", summary["skills"] == {"frontend-design": 1} and
          summary["scout"]["consultas"] == 1 and summary["scout"]["cache_acertos"] == 1 and
          summary["scout"]["motivos"] == {"externo-nao-autorizado": 1}, summary["scout"])
    payload = {"tool_name": "Skill", "session_id": "s1", "tool_input": {"skill": "impeccable", "args": "SEGREDO-NA-ARGUMENTACAO"},
               "tool_response": "conteúdo"}
    telemetry.observe_tool(tel, {"id": "pess"}, payload)
    telemetry.observe_tool(tel, {"id": "pess"}, {"tool_name": "mcp__tokensave__tokensave_search", "session_id": "s1",
                                                  "tool_input": {"query": "SEGREDO-NA-CONSULTA"}, "tool_response": "x" * 300})
    with sqlite3.connect(Path(tel.local) / telemetry.FILE) as db:
        dump = json.dumps(db.execute("SELECT * FROM events").fetchall(), ensure_ascii=False)
        mode = db.execute("PRAGMA journal_mode").fetchone()[0]
        cols = {r[1] for r in db.execute("PRAGMA table_info(events)")}
    check("C4 nenhum argumento, consulta ou conteúdo é gravado", "SEGREDO" not in dump and "conteúdo" not in dump)
    check("C4 colunas só de metadados e banco em WAL", mode == "wal" and not ({"prompt", "text", "content", "args", "response"} & cols), (mode, cols))
    telemetry.record(tel, "memory", "search_memory", "pess")
    with sqlite3.connect(Path(tel.local) / telemetry.FILE) as db:
        db.execute("UPDATE events SET day='2000-01-01'")
        db.execute("DELETE FROM meta")
    telemetry.record(tel, "memory", "get_status", "pess")
    check("C4 retenção remove eventos antigos", all(e["name"] == "get_status" for e in telemetry.events(tel, 50)))
    (Path(tel.local) / telemetry.CONFIG).write_text(json.dumps({"enabled": False}), encoding="utf-8")
    check("C4 desligada, a telemetria não grava", telemetry.record(tel, "memory", "x") is False)
    (Path(tel.local) / telemetry.CONFIG).unlink()
    check("C4 painel gera apenas agregados e esconde projetos internos", telemetry.panel(tel, 7)["file"] == "00-Sistema/TELEMETRIA.md"
          and "alfa" not in (Path(tel.canonical.root) / "00-Sistema" / "TELEMETRIA.md").read_text(encoding="utf-8").split("## Projetos")[1].split("projetos internos")[0])


def part_b():
    hub = Hub(agent="claude")
    for pid in SIX:
        path = VAULT / "01-Projetos" / pid / "CHANGELOG.md"
        text = parse(read(path))[1] if path.is_file() else ""
        check(f"C5 {pid}: CHANGELOG.md com 'Em desenvolvimento', categorias válidas e sem segredos",
              "## Em desenvolvimento" in text and not SECRET.search(text) and all(
                  line[4:].strip() in changelog.CATEGORIES for line in text.splitlines() if line.startswith("### ")), pid)
    check("C5 projetos novos já nascem com CHANGELOG (NOTES)", "CHANGELOG" in NOTES)
    real = kb.validate(Hub())
    check("C5 biblioteca real sem problemas (formato, estados, links, segredos)", not real["problems"] and real["notes"] >= 10, real)
    check("C5 só origem pessoal ou pública na biblioteca real",
          all(m.get("classification") in kb.SHAREABLE for _, m, _, _ in kb._notes(Hub().canonical)))
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "search_knowledge", "arguments": {"query": "cache scout"}}}]
    for agent in ("claude", "codex"):
        out = subprocess.run([sys.executable, "-B", str(MOTOR / "mcp_memory.py"), "--agent", agent], input="\n".join(map(json.dumps, msgs)) + "\n",
                             capture_output=True, text=True, encoding="utf-8", timeout=120)
        reply = {json.loads(line)["id"]: json.loads(line) for line in out.stdout.splitlines() if line.strip()}
        tools = {t["name"] for t in reply[2]["result"]["tools"]}
        found = json.loads(reply[3]["result"]["content"][0]["text"])
        check(f"C5 MCP {agent}: 21 ferramentas incluindo search_knowledge, save_knowledge, read_reference, edit_reference e save_lesson",
              len(tools) == 21 and {"search_knowledge", "save_knowledge", "read_reference", "edit_reference",
                                    "save_lesson"} <= tools, sorted(tools))
        check(f"C5 MCP {agent}: search_knowledge encontra o bug do cache do Scout", any(
            "cache-do-scout" in r["source"] for r in found["results"]), found)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    tmp = None
    try:
        tmp, hub, local = fixture()
        part_a(hub, local)
        part_b()
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    failed = [r for r in RESULTS if not r[1]]
    for name, ok, detail in RESULTS:
        print(("OK   " if ok else "FALHA"), name, "" if ok else f"({str(detail)[:300]})")
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} verificações aprovadas")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
