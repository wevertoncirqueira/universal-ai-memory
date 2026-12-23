"""Validacao consolidada do dicionario canonico de caminhos (uma execucao, sem microtestes repetidos).

Parte R: le o cofre real (somente leitura; nao altera o dicionario real, conferido por hash no fim).
Parte F: fixtures em cofre temporario provam registro de projeto novo, ambiguidade e caminho quebrado.
"""
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import caminhos  # noqa: E402
import mcp_memory  # noqa: E402
import scout  # noqa: E402
from core import SECRET, digest  # noqa: E402
from roots import Hub  # noqa: E402

SIX = {"portal-demo", "catalogo-casas", "erp-reservas", "erp", "universal-ai-memory", "memory-lab"}
RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))


def refuses(name, fn, fragment=""):
    try:
        fn()
    except (ValueError, OSError) as error:
        check(name, fragment.casefold() in str(error).casefold(), str(error))
    else:
        check(name, False, "nao recusou")


def part_r():
    real = caminhos.file()
    before = digest(real.read_bytes())
    view_before = digest(caminhos.view().read_bytes())
    claude, codex = Hub(agent="claude"), Hub(agent="codex")
    data = caminhos.load()

    cadastro = {p["id"] for p in claude.canonical.projects(True)}  # 7 projetos desde 07/12 (centralizacao-acesso-remoto-agentes)
    check("R1 dicionario igual ao cadastro e contem os seis projetos de referencia",
          set(data["projects"]) == cadastro and SIX <= cadastro, sorted(data["projects"]))
    report = caminhos.check(claude)
    check("R2 verificacao sem erros (caminhos, ancora do cadastro, ambiguidade)", report["ok"], report["erros"])
    check("R3 sem segredos no dicionario", not SECRET.search(real.read_text(encoding="utf-8")))

    # resolucao: ID, alias, diretorio registrado
    by_id = {pid: claude.project(project=pid)["id"] for pid in SIX}
    check("R4 resolucao por ID dos seis projetos", set(by_id.values()) == SIX)
    aliases = {"erp-v70": "erp", "portal": "portal-demo", "catalogo": "catalogo-casas", "uam": "universal-ai-memory",
               "erp-lab": "erp"}
    check("R5 resolucao por alias", all(claude.project(project=a)["id"] == p for a, p in aliases.items()))
    base = caminhos.bases()
    official = {pid: [e for e in proj["paths"] if e["kind"] in caminhos.WORK and e["status"] == "oficial"]
                for pid, proj in data["projects"].items()}
    ok = True
    for pid, entries in official.items():
        for e in entries:
            ok &= claude.project(cwd=str(caminhos.expand(e["path"], base)))["id"] == pid
    check("R6 resolucao por diretorio registrado (seis projetos)", ok)
    check("R7 Codex e Claude resolvem igual", all(codex.project(project=p)["id"] == p for p in ("erp", "portal-demo")))

    # ambientes oficiais x experimentais x sensiveis x desconhecidos
    def env(path):
        return claude.project(cwd=path)["environment"]

    home = base["ERP_LOCAL"]
    demo_dir = next(home.glob("demo_*"), home / "demo_v79_preditivo")
    check("R8 pacote de implantacao ERP e oficial", env(str(home / "ERP_V70_PACOTE" / "backend"))["official"])
    check("R9 demos do ERP sao experimentais, nunca oficiais", env(str(demo_dir))["status"] == "experimental"
          and not env(str(demo_dir))["official"])
    check("R10 base real isolada e restrita", env(str(home / "dados_reais_isolados"))["restricted"])
    check("R11 diretorio desconhecido dentro da raiz fica nao-registrado", env(str(home / "integracao_v4"))["status"] == "nao-registrado")
    dev = base["DEV"]
    check("R12 clone experimental do Portal Demo nao e confundido com o oficial",
          env(str(dev / "portal-demo-homologacao-atual-lf"))["status"] == "experimental"
          and env(str(dev / "portal-demo-homologacao-atual"))["official"])
    check("R13 backup do ERP Reservas e historico", env(str(dev / "erp-reservas-backup-20261112-152332"))["status"] == "historico")
    check("R14 laboratorio nao vira o projeto principal", claude.project(cwd=str(caminhos.expand(
        data["projects"]["memory-lab"]["paths"][0]["path"], base)))["id"] == "memory-lab")

    # fontes de contexto localizadas diretamente
    refs = {pid: caminhos.memory_refs(pid) for pid in SIX}
    check("R15 fontes de contexto, estado, checkpoints, decisoes e pendencias localizadas nos seis", all(
        len(r["notas"]) == 8 and len(r["pastas"]) == 3 for r in refs.values()))

    # MCP e Scout
    out = mcp_memory.call(claude, "identify_project", {"cwd": str(home / "ERP_V70_PACOTE")})
    check("R16 MCP identify_project traz environment e locais", out["id"] == "erp" and out["environment"]["official"]
          and "v70-pacote" in out["locais"], out.get("locais"))
    check("R17 MCP por nome tambem traz locais", "repo" in mcp_memory.call(claude, "identify_project", {"name": "portal"})["locais"])
    lines = caminhos.answer("erp", "onde fica o diretorio oficial e a branch do erp")
    check("R18 dicionario responde localizacao sem busca", len(lines) >= 1 and all("dados_reais" not in l and "segredos" not in l for l in lines))
    bundle = scout.build_bundle({"repo": str(home)}, {"files": [], "terms": ["erp"], "memory": [
        {"layer": "dicionario", "source": "00-Sistema/caminhos.json", "text": "erp caminho C:/x"},
        {"layer": "memoria", "source": "01-Projetos/erp/REGRAS.md", "text": "erp regra"}]}, scout.config(claude.local))
    check("R19 caminhos nunca entram no pacote de delegacao externa", [m["source"] for m in bundle["memory"]] ==
          ["01-Projetos/erp/REGRAS.md"], bundle["memory"])
    refuses("R20 referencia com travessia nao vira ID", lambda: claude.project(project="../portal-demo"), "indispon")

    # portabilidade: base por computador
    tmp = Path(tempfile.mkdtemp(prefix="uam-cam-"))
    (tmp / "roots-local.json").write_text(json.dumps({"bases": {"DEV": str(tmp / "D-Dev")}}), encoding="utf-8")
    check("R21 base sobreposta por maquina (roots-local.json)", caminhos.expand("{DEV}/app", caminhos.bases(tmp)) == tmp / "D-Dev" / "app")
    check("R22 caminho sob base vira texto portatil", caminhos.portable(str(home / "ERP_V5_LAB")) == "{ERP_LOCAL}/ERP_V5_LAB")

    # derivacao e nao alteracao
    caminhos.generate(claude)
    check("R23 CAMINHOS.md e derivado e estavel (regerar nao muda)", digest(caminhos.view().read_bytes()) == view_before)
    check("R24 validacao nao alterou o dicionario real", digest(real.read_bytes()) == before)


def part_f():
    tmp = Path(tempfile.mkdtemp(prefix="uam-cam-fx-"))
    root, local = tmp / "cofre-fixture" / "AI-MEMORY", tmp / "local"
    (root / "01-Projetos").mkdir(parents=True)
    local.mkdir()
    repos = {k: tmp / "repos" / k for k in ("alfa", "beta")}
    shared = tmp / "shared"
    for p in (*repos.values(), shared / "sub"):
        p.mkdir(parents=True)
    hub = Hub(local=local, root=root)
    real_before = digest(caminhos.file().read_bytes())
    for pid, repo in repos.items():
        result = hub.register(None, pid, pid.upper(), str(repo), "fixture", "pessoal", ["local", "claude"])
        check(f"F1 project add registra {pid} no dicionario", "repo" in result.get("caminhos", {}), result.get("caminhos"))
    check("F2 entrada nasce no cofre em uso, nao no real", set(caminhos.load(root)["projects"]) == {"alfa", "beta"}
          and digest(caminhos.file().read_bytes()) == real_before)
    check("F3 visao derivada gerada no cofre temporario", (root / "00-Sistema" / "CAMINHOS.md").is_file())
    check("F4 novo projeto resolvido pelo diretorio", hub.project(cwd=str(repos["alfa"]))["id"] == "alfa")
    caminhos.add_path(hub, "alfa", "comum", str(shared), "docs", "oficial", "area compartilhada")
    caminhos.add_path(hub, "beta", "comum", str(shared), "docs", "oficial", "area compartilhada")
    refuses("F5 diretorio com dois projetos de mesma especificidade e recusado", lambda: hub.project(cwd=str(shared / "sub")), "ambiguo")
    check("F6 verificacao aponta a ambiguidade", any("ambiguo" in e for e in caminhos.check(hub, git=False)["erros"]))
    caminhos.add_path(hub, "alfa", "quebrado", "{DEV}/nao-existe-uam-xyz", "repo", "experimental", "teste")
    check("F7 caminho inexistente de recurso oficial/experimental e detectado", any(
        "inexistente" in e for e in caminhos.check(hub, git=False)["erros"]))
    # memoria desatualizada: HEAD registrado x atual, so com Git de verdade e sem tocar o dicionario real
    import subprocess

    def git(*args):
        subprocess.run(["git", "-C", str(repos["beta"]), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       check=True, capture_output=True)
    caminhos.add_path(hub, "alfa", "quebrado", "{DEV}/nao-existe-uam-xyz", "repo", "obsoleto", "removido do teste")
    caminhos.add_path(hub, "alfa", "comum", str(tmp / "sem-ambiguidade"), "docs", "obsoleto", "ambiguidade removida do teste")
    (tmp / "sem-ambiguidade").mkdir()
    caminhos.add_path(hub, "beta", "comum", str(tmp / "sem-ambiguidade-b"), "docs", "obsoleto", "ambiguidade removida do teste")
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "um")
    branch = subprocess.run(["git", "-C", str(repos["beta"]), "branch", "--show-current"], capture_output=True, text=True).stdout.strip()
    data = json.loads(json.dumps(caminhos.load(root)))
    data["projects"]["beta"]["git"] = [{"path": "repo", "remote": "", "branch": branch, "verified": "x"}]
    caminhos.save(data, root)
    stamped = caminhos.stamp(hub)
    head = caminhos.load(root)["projects"]["beta"]["git"][0].get("head")
    check("F9 carimbar grava o HEAD como linha de base", stamped["ok"] and bool(head), stamped)
    check("F10 sem mudanca nao ha aviso de memoria desatualizada", not any("desatualizada" in w for w in caminhos.check(hub)["avisos"]))
    git("commit", "-q", "--allow-empty", "-m", "dois")
    check("F11 novo commit gera aviso de memoria possivelmente desatualizada",
          any("beta/repo" in w and "desatualizada" in w for w in caminhos.check(hub)["avisos"]))
    check("F12 verificar sem --git nao consulta o HEAD", not any("desatualizada" in w for w in caminhos.check(hub, git=False)["avisos"]))
    check("F8 dicionario real intacto apos fixtures", digest(caminhos.file().read_bytes()) == real_before)


def main():
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    part_r()
    part_f()
    failed = [r for r in RESULTS if not r[1]]
    for name, ok, detail in RESULTS:
        print(("OK    " if ok else "FALHA ") + name + ("" if ok else f" ({detail})"))
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} verificacoes do dicionario de caminhos aprovadas")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
