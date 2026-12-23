"""Regressões de references.py (uam://) e de atomic concorrente, só com dados sintéticos em diretório temporário."""
import json
import tempfile
import threading
import traceback
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import core
from references import read_reference

RESULTS = []


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(("OK   " if ok else "FALHA"), name, "" if ok else detail)


def refused(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError as error:
        return str(error)
    return None


def organization_and_edit(folder):
    """Memória real (Memory) sobre cofre sintético: edição cirúrgica, duplicidade, substituição, relação, conflito."""
    from indexer import Memory
    from references import edit_reference
    root, local, repo = folder / "vault" / "memory", folder / "local", folder / "repo"
    repo.mkdir(parents=True)
    mem = Memory(root=root, local=local)
    mem.register("gama", "Gama", repo, "Fixture de organização.", "publica", ["local", "codex", "claude"], True)
    other = folder / "repo-delta"
    other.mkdir()
    mem.register("delta", "Delta", other, "Outro projeto.", "pessoal", ["local"], True)
    hub = SimpleNamespace(route=lambda pid: (mem, mem.project(pid)))
    state = mem.at(mem.project("gama")["memory"], "ESTADO-ATUAL.md")
    original = state.read_bytes()
    body = original.decode("utf-8-sig").replace("\r\n", "\n")
    with patch("caminhos.load", return_value={"projects": {}}):
        r = read_reference(hub, "uam://gama/estado/atual")
        mark, _, heading = next(l for l in r["text"].split("\n") if l.startswith("#")).partition(" ")
        e = edit_reference(hub, "uam://gama/estado/atual", r["revision"], "replace", "Estado novo X1 ^est", section=heading)
        after = state.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
        check("E1 replace de seção preserva título e o resto do documento",
              "Estado novo X1 ^est" in after and f"{mark} {heading}" in after
              and after.split("\n")[:3] == body.split("\n")[:3] and "text" not in e, e)
        check("E2 revisão obsoleta recusada sem alterar",
              refused(edit_reference, hub, "uam://gama/estado/atual", r["revision"], "append", "Y", section=heading)
              and "\nY\n" not in state.read_text(encoding="utf-8"))
        r2 = read_reference(hub, "uam://gama/estado/atual#^est")
        check("E1b bloco após replace de seção não absorve o título", r2["text"] == "Estado novo X1 ^est", r2["text"])
        e = edit_reference(hub, "uam://gama/estado/atual", r2["revision"], "replace", "Bloco trocado", block="est")
        check("E3 bloco substituído mantém âncora", "Bloco trocado ^est" in state.read_text(encoding="utf-8"), e)
        e = edit_reference(hub, "uam://gama/estado/atual", e["revision"], "replace", '"vigente"', property="state")
        r3 = read_reference(hub, "uam://gama/estado/atual", property="state")
        check("E4 propriedade alterada e revisão encadeada", r3["value"] == "vigente" and r3["revision"] == e["revision"], r3)
        check("E5 propriedades de identidade protegidas",
              refused(edit_reference, hub, "uam://gama/estado/atual", e["revision"], "replace", "delta", property="project"))
        check("E6 sem seletor o documento inteiro não é editado",
              refused(edit_reference, hub, "uam://gama/estado/atual", e["revision"], "replace", "tudo"))
        check("E7 segredo recusado na edição", refused(edit_reference, hub, "uam://gama/estado/atual", e["revision"],
                                                       "append", "sk-proj-" + "b" * 24, section=heading))
        found = mem.search("gama", query="X1")
        check("E8 índice incremental reflete a edição", any("Estado novo" in x["text"] or "Bloco trocado" in x["text"]
                                                            for x in mem.search("gama", query="trocado")), found)
        agent = Memory(root=root, local=local, agent="codex")
        agent_hub = SimpleNamespace(route=lambda pid: (agent, agent.project(pid)))
        delta = read_reference(hub, "uam://delta/estado/atual")
        check("E9 proteção entre projetos: agente sem autorização não lê nem edita outro projeto",
              refused(read_reference, agent_hub, "uam://delta/estado/atual")
              and refused(edit_reference, agent_hub, "uam://delta/estado/atual", delta["revision"], "append", "x",
                          section=heading) and read_reference(agent_hub, "uam://gama/estado/atual"))

        a = mem.record("APRENDIZADOS", "gama", "Cache do índice", "O índice fica fora do OneDrive.",
                       kind="fato-verificado", subject="indice", reference="teste", deduplicate=True)
        b = mem.record("APRENDIZADOS", "gama", "Cache do índice", "O índice fica fora do OneDrive.",
                       kind="fato-verificado", subject="indice", reference="teste", deduplicate=True)
        check("O1 informação equivalente não duplica", b.get("reused") and a["source"] == b["source"], b)
        mem.search("gama", query="índice")  # uso real: o agente consulta antes de escrever (atualiza o índice)
        c = mem.record("APRENDIZADOS", "gama", "Índice local", "O índice fica em AppData.", kind="fato-verificado",
                       subject="indice", reference="teste", deduplicate=True)
        check("O2 mesmo assunto é sinalizado na escrita", a["source"] in c.get("same_subject", []), c)
        mem.refresh()
        check("O3 contradição sem relação aparece na auditoria com origens",
              any(a["source"] in f.get("sources", []) and c["source"] in f.get("sources", [])
                  for f in mem.audit("gama")["findings"]))
        d = mem.record("APRENDIZADOS", "gama", "Índice local revisado", "O índice fica em AppData, fora do OneDrive.",
                       kind="fato-verificado", subject="indice", reference="teste", deduplicate=True,
                       supersedes=[a["id"], c["id"]])
        mem.refresh()
        default = [x["source"] for x in mem.search("gama", query="índice")]
        rows = []
        with mem.db() as db:
            rows = mem.rows(db, mem.project("gama"), query="índice", limit=20)
        validity = {x["source"]: x["validity"] for x in rows}
        check("O4 substituído sai da recuperação padrão e permanece no histórico",
              validity.get(a["source"]) == "substituida" and validity.get(d["source"]) == "vigente"
              and mem.at(*a["source"].split("/")).is_file(), validity)
        ctx = json.dumps(mem.context("gama", query="índice", level=2), ensure_ascii=False)
        check("O5 contexto padrão não traz o substituído", "AppData, fora do OneDrive" in ctx
              and "O índice fica fora do OneDrive." not in ctx, default)
        e2 = mem.record("APRENDIZADOS", "gama", "Complemento", "Backup do índice é descartável.",
                        kind="fato-verificado", subject="indice", reference="teste", related=[d["id"]])
        mem.refresh()
        check("O6 complemento relacionado não gera alerta de contradição",
              not any(d["source"] in f.get("sources", []) for f in mem.audit("gama")["findings"]), e2)
        check("O7 relação com registro de outro projeto ou inexistente recusada",
              refused(mem.record, "APRENDIZADOS", "gama", "x", "y", related=["0" * 32]))
        rr = read_reference(hub, f"uam://gama/registro/{d['id']}")
        check("O8 registro endereçável por ID, expõe supersedes e é imutável", "AppData" in rr["text"]
              and rr.get("supersedes") == [a["id"], c["id"]]
              and refused(edit_reference, hub, f"uam://gama/registro/{d['id']}", rr["revision"], "append", "z",
                          section="Índice local revisado"))
        t1 = mem.record("TRANSFERENCIAS", "gama", "Retorno antigo", "Primeiro retorno.")
        t2 = mem.record("TRANSFERENCIAS", "gama", "Retorno novo", "Segundo retorno.")
        author = read_reference(hub, f"uam://gama/registro/{t2['id']}")["author"]
        last = read_reference(hub, f"uam://gama/ultimo/transferencia/{author}")
        check("O9 ultimo/transferencia/<autor> resolve o mais recente para o endereço estável e é imutável",
              t1["id"] != t2["id"] and last["reference"] == f"uam://gama/registro/{t2['id']}"
              and "Segundo retorno." in last["text"]
              and read_reference(hub, "uam://gama/ultimo/transferencia")["reference"] == last["reference"]
              and refused(read_reference, hub, "uam://gama/ultimo/transferencia/autor-inexistente")
              and refused(edit_reference, hub, f"uam://gama/ultimo/transferencia/{author}", last["revision"],
                          "append", "z", section="x"), last)


def run():
    with tempfile.TemporaryDirectory(prefix="uam-ref-") as tmp:
        root = Path(tmp)
        memory = root / "01-Projetos" / "alfa"
        memory.mkdir(parents=True)
        (memory / "ESTADO-ATUAL.md").write_text(
            '---\nproject: "alfa"\nstate: "vigente"\n---\n# Estado\n\nlinha A\n\n## Detalhe\n\nlinha B\n'
            "```\n## Falso título\n```\nlinha C ^blk-1\n\n## Outra\n\nlinha D\n", encoding="utf-8")
        (memory / "PENDENCIAS.md").write_text("# Pendências\n" + "".join(f"p{i}\n" for i in range(10)),
                                              encoding="utf-8")
        (memory / "REGRAS.md").write_text('---\nproject: "beta"\n---\nx\n', encoding="utf-8")
        (memory / "CONTEXTO.md").write_text('---\nclassification: "corporativa"\n---\nx\n', encoding="utf-8")
        (memory / "ROADMAP.md").write_text("token sk-proj-" + "a" * 24 + "\n", encoding="utf-8")
        project = {"id": "alfa", "memory": "01-Projetos/alfa", "classification": "pessoal"}
        hub = SimpleNamespace(route=lambda pid: (SimpleNamespace(root=root), project)
                              if pid == "alfa" else (_ for _ in ()).throw(ValueError("Projeto indisponível")))

        with patch("caminhos.load", return_value={"projects": {}}):
            r = read_reference(hub, "uam://alfa/estado/atual")
            check("R1 documento padrão com revisão e estado", r["state"] == "vigente" and r["revision"]
                  and r["partial"] is False and r["line"] == 5, r)
            r = read_reference(hub, "uam://alfa/estado/atual", section="Detalhe")
            check("R2 seção termina no próximo título de mesmo nível e ignora título em bloco de código",
                  r["text"].startswith("## Detalhe") and "linha C" in r["text"] and "Outra" not in r["text"]
                  and r["partial"] is True, r)
            check("R3 linha 1-based com front matter", r["line"] == 9, r["line"])
            r = read_reference(hub, "uam://alfa/estado/atual#^blk-1")
            check("R4 bloco por fragmento", r["text"].endswith("^blk-1") and "linha B" in r["text"], r)
            r = read_reference(hub, "uam://alfa/estado/atual", property="state")
            check("R5 propriedade", r["value"] == "vigente", r)
            r = read_reference(hub, "uam://alfa/pendencias", offset=2, limit=3)
            check("R6 linha 1-based sem front matter e paginação", r["line"] == 3 and r["text"] == "p1\np2\np3"
                  and r["next_offset"] == 5 and r["partial"] is True, r)
            check("R7 recusa documento de outro projeto", refused(read_reference, hub, "uam://alfa/regras"))
            check("R8 recusa classificação diferente da do projeto", refused(read_reference, hub, "uam://alfa/contexto"))
            check("R9 recusa possível segredo", refused(read_reference, hub, "uam://alfa/estrategia"))
            check("R10 recusa travessia de caminho", refused(read_reference, hub, "uam://alfa/../x"))
            check("R11 recusa assunto não cadastrado", refused(read_reference, hub, "uam://alfa/inexistente"))
            check("R12 recusa esquema e consulta inválidos", refused(read_reference, hub, "http://alfa/regras")
                  and refused(read_reference, hub, "uam://alfa/regras?x=1"))
            check("R13 recusa projeto não autorizado", refused(read_reference, hub, "uam://beta/regras"))
            check("R14 recusa seletores incompatíveis",
                  refused(read_reference, hub, "uam://alfa/estado/atual", section="Estado", block="blk-1"))
            check("R15 seção ausente", refused(read_reference, hub, "uam://alfa/estado/atual", section="Falso título"))

        with patch("caminhos.load", return_value={"projects": {"alfa": {"references": {
                "custom": {"document": "../alfa/PENDENCIAS.md", "category": "operacional"},
                "fora": {"document": "../../../fora.md"}}}}}):
            r = read_reference(hub, "uam://alfa/custom")
            check("R16 referência customizada do dicionário", r["category"] == "operacional", r)
            check("R17 referência customizada não sai da memória do projeto", refused(read_reference, hub, "uam://alfa/fora"))

        organization_and_edit(root / "org")

        target = root / "concorrente.md"
        target.write_bytes(b"0")
        errors = []

        def writer(n):
            for i in range(20):
                try:
                    core.atomic(target, f"{n}-{i}".encode() * 200)
                except Exception:  # noqa: BLE001 - qualquer falha reprova o teste
                    errors.append(traceback.format_exc(limit=-3))

        threads = [threading.Thread(target=writer, args=(n,)) for n in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        data = target.read_bytes()
        unit = data[:len(data) // 200]
        check("A1 atomic concorrente sem erro nem conteúdo misturado", not errors and unit * 200 == data,
              errors[:2])
        check("A2 sem temporários remanescentes", not list(root.glob(".uam-*.tmp")))
        revision = core.digest(data)
        core.atomic(target, b"novo", revision=revision)
        check("A3 revisão obsoleta recusada",
              refused(core.atomic, target, b"outro", revision=revision) is not None and target.read_bytes() == b"novo")
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} verificações de referências aprovadas")
    raise SystemExit(0 if all(RESULTS) else 1)


if __name__ == "__main__":
    run()
