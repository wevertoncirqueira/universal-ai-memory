"""Regressões da v1.6.0 (memória conectada, Trilha do desenvolvedor e endereços assertivos), só com dados sintéticos
em diretório temporário. Sem chamadas a modelos."""
import json
import sys
import tempfile
import traceback
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

import history  # noqa: E402
import mcp_memory  # noqa: E402
from bridge_protocol import text_is_safe, without_navigation  # noqa: E402
from core import parse, read  # noqa: E402
from references import address, edit_reference, read_reference  # noqa: E402
from roots import Hub  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append(ok)
    print(("OK   " if ok else "FALHA"), name, "" if ok else detail)


def refused(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError as error:
        return str(error) or "recusado"
    return None


def run(folder):
    root, local = folder / "vault" / "memory", folder / "local"
    repos = {k: folder / f"repo-{k}" for k in ("pess", "lab")}
    for repo in repos.values():
        repo.mkdir(parents=True)
    hub = Hub(local=local, root=root)
    mem = hub.canonical
    mem.register("pess", "Pessoal Um", repos["pess"], "Projeto pessoal de teste.", "pessoal", ["local", "claude"])
    mem.register("lab", "Lab", repos["lab"], "Laboratório sintético.", "publica", ["local"], True)
    check("T0 ID 'conhecimento' reservado para a biblioteca",
          refused(mem.register, "conhecimento", "X", folder, "x", "pessoal", ["local"]))

    # T1-T2 registro conectado e endereço devolvido
    d1 = hub.record("DECISOES", "pess", "Usar SQLite local", "Motivo: simples e sem servidor.")
    meta = parse(read(root / d1["source"]))[0]
    check("T1 gravação devolve endereço uam:// exato do registro", d1["reference"] == f"uam://pess/registro/{d1['id']}", d1)
    check("T1 propriedades title e hub (wikilink ao mapa) no registro novo",
          meta.get("title") == "Usar SQLite local" and meta.get("hub") == "[[01-Projetos/pess/INDEX|Pessoal Um]]", meta)
    d2 = hub.record("DECISOES", "pess", "Usar SQLite com WAL", "Motivo: escritas concorrentes.", supersedes=(d1["id"],))
    meta2 = parse(read(root / d2["source"]))[0]
    check("T2 substituição vira wikilink em relacionados",
          meta2.get("relacionados") == [f"[[{d1['source'].removesuffix('.md')}]]"], meta2)
    first = hub.record("DECISOES", "pess", "Banco local", "Motivo: sem servidor.", deduplicate=True)
    again = hub.record("DECISOES", "pess", "Banco local", "Motivo: sem servidor.", deduplicate=True)
    check("T2 conteúdo idêntico continua reaproveitado (dedupe intacto) e devolve o endereço",
          again.get("reused") and again["id"] == first["id"] and again["reference"] == first["reference"], again)

    # T3 checkpoint com aprendizado e lição
    cp = hub.checkpoint("pess", "Etapa A", "Estado A", "Mudou X porque Y", "teste 1 ok", "nenhuma", "seguir",
                        learned="WAL evita bloqueio", lesson="Explicação simples: WAL deixa ler enquanto se escreve.")
    lesson_meta = parse(read(root / cp["lesson"]))[0]
    check("T3 checkpoint com lesson cria lição em LICOES, ligada ao checkpoint, com endereços",
          cp["lesson"].startswith("01-Projetos/pess/LICOES/") and cp["lesson_reference"].startswith("uam://pess/registro/")
          and cp["learning_reference"].startswith("uam://pess/registro/")
          and f"relaciona-{cp['id']}" in lesson_meta["tags"] and lesson_meta["category"] == "didatica", cp)
    cp2 = hub.checkpoint("pess", "Etapa A", "Estado A", "Mudou X porque Y", "teste 1 ok", "nenhuma", "seguir",
                         learned="WAL evita bloqueio", lesson="Explicação simples: WAL deixa ler enquanto se escreve.")
    check("T3 repetir o checkpoint não duplica lição nem aprendizado",
          (cp2["lesson"], cp2["learning"], cp2["id"]) == (cp["lesson"], cp["learning"], cp["id"]), (cp, cp2))
    check("T3 lição recusa marcação de ferramenta vazada",
          refused(hub.checkpoint, "pess", "B", "s", "c", "t", "p", "n", lesson="</lesson> x"))

    # T4 save_lesson estruturado (via MCP)
    les = mcp_memory.call(hub, "save_lesson", {
        "project": "pess", "title": "Por que WAL", "context": "Dois processos gravavam ao mesmo tempo.",
        "explanation": "O banco anota mudanças num diário antes de aplicá-las.",
        "why": "Evita travar leituras; a alternativa (lock global) deixava tudo lento.",
        "terms": "WAL: write-ahead logging.", "level": "iniciante", "related": [d2["id"]]})
    body = parse(read(root / les["source"]))[1]
    check("T4 save_lesson grava seções didáticas, nível e endereço",
          all(h in body for h in ("## O que aconteceu", "## Explicação simples", "## Por que foi feito assim",
                                  "## Termos explicados")) and les["reference"].startswith("uam://pess/registro/"), les)
    check("T4 save_lesson exige o porquê e nível válido",
          refused(hub.lesson, "pess", "X", "c", "e", "") and refused(hub.lesson, "pess", "X", "c", "e", "w", level="guru"))
    check("T4 ferramenta save_lesson anunciada como escrita e search_memory aceita categoria didatica",
          mcp_memory.TOOLS["save_lesson"]["annotations"]["readOnlyHint"] is False and "didatica" in
          mcp_memory.TOOLS["search_memory"]["inputSchema"]["properties"]["category"]["enum"])

    # T5 mapa, trilha e cadastro preservado
    index = root / "01-Projetos" / "pess" / "INDEX.md"
    head_before = read(index).decode().split("\n---\n", 1)[0]
    history.refresh(mem)
    text = index.read_text(encoding="utf-8")
    check("T5 INDEX do projeto vira mapa (decisões em vigor, checkpoints, lições) com propriedades intactas",
          text.split("\n---\n", 1)[0] == head_before and "## Decisões em vigor (2)" in text and "Usar SQLite com WAL" in text
          and "Usar SQLite local" not in text.split("## O que foi feito")[0] and "## Lições para o desenvolvedor" in text
          and "Por que WAL" in text, text.split("\n---\n", 1)[1][:1500])
    check("T5 cadastro continua legível depois do mapa", {p["id"] for p in mem.projects()} >= {"pess", "lab"})
    trail = (root / "03-Desenvolvedor" / "INDEX.md").read_text(encoding="utf-8")
    corp = (root / "03-Desenvolvedor" / "INDEX-CORPORATIVO.md").read_text(encoding="utf-8")
    check("T5 trilha lista as lições do projeto pessoal; a corporativa não as mistura",
          "Por que WAL" in trail and "iniciante" in trail and "Por que WAL" not in corp, trail[:400])
    history.refresh(mem)
    check("T5 visões idempotentes: segunda geração não regrava nada", not history.refresh(mem)["updated"])

    # T6 endereços e busca
    with patch("caminhos.load", return_value={"projects": {}}):
        latest = read_reference(hub, "uam://pess/ultimo/licao")
        check("T6 uam://pess/ultimo/licao resolve a lição mais recente", latest["reference"] == les["reference"], latest)
        mapa = read_reference(hub, "uam://pess/mapa")
        check("T6 uam://pess/mapa lê o mapa gerado", "Decisões em vigor" in mapa["text"], mapa)
        check("T6 registro histórico continua imutável por edit_reference",
              refused(edit_reference, hub, latest["reference"], latest["revision"], "append", "x", section="Por que WAL"))
    rows = hub.search("pess", query="concorrentes")
    check("T6 search_memory devolve o endereço de cada resultado",
          rows and all(r.get("reference", "").startswith("uam://pess/") for r in rows), rows[:2])
    check("T6 corpo do mapa fica fora do índice textual (sem passagens duplicadas)",
          not any(r["source"].endswith("/INDEX.md") for r in hub.search("pess", query="vigor")))
    check("T6 address() mapeia nota, registro e biblioteca",
          address("01-Projetos/pess/ESTADO-ATUAL.md") == "uam://pess/estado/atual"
          and address("01-Projetos/pess/REGRAS.md") == "uam://pess/regras"
          and address(d2["source"]) == d2["reference"]
          and address("02-Conhecimento/Glossario/wal.md") == "uam://conhecimento/glossario/wal"
          and address("ATIVIDADE-RECENTE.md") is None)

    # T7 biblioteca endereçável
    import conhecimento
    kn = conhecimento.save(hub, "pess", "glossario", "WAL", "## Definição\n\nDiário de escrita antecipada.",
                           state="validado", sources=["teste"])
    found = conhecimento.search(hub, "diario escrita")
    with patch("caminhos.load", return_value={"projects": {}}):
        doc = read_reference(hub, kn["reference"])
        check("T7 save_knowledge e search_knowledge devolvem uam://conhecimento/<categoria>/<nota> legível",
              kn["reference"] == "uam://conhecimento/glossario/wal" and found["results"][0]["reference"] == kn["reference"]
              and "Diário de escrita" in doc["text"], (kn, found, doc))
        check("T7 nota da biblioteca não é editada por edit_reference (usa save_knowledge)",
              refused(edit_reference, hub, kn["reference"], doc["revision"], "append", "x", section="Definição"))
        check("T7 endereço de biblioteca inválido é recusado", refused(read_reference, hub, "uam://conhecimento/x/../y"))
    conhecimento.index_views(hub)
    check("T7 índice do conhecimento geral mora em 02-Conhecimento/INDEX.md e o antigo da raiz some",
          (root / "02-Conhecimento" / "INDEX.md").is_file() and not (root / "INDICE-APRENDIZADO.md").exists())
    history.refresh(mem)
    check("T7 trilha traz o glossário da biblioteca", "02-Conhecimento/Glossario/wal" in
          (root / "03-Desenvolvedor" / "INDEX.md").read_text(encoding="utf-8"))

    # T8 Bridge: navegação gerada não bloqueia, conteúdo continua verificado
    data = read(root / d2["source"])
    first = parse(data)[2]
    check("T8 Bridge ignora só hub/relacionados; corpo com wikilink continua bloqueado",
          not text_is_safe(data.decode()) and text_is_safe(without_navigation(data, first))
          and not text_is_safe(without_navigation(data.replace(b"Motivo", b"[[x]] Motivo"), first)))


def main():
    with tempfile.TemporaryDirectory() as tmp:
        try:
            run(Path(tmp))
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            RESULTS.append(False)
    print(f"{sum(RESULTS)}/{len(RESULTS)} verificações da trilha e dos endereços aprovadas")
    return 0 if RESULTS and all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
