"""Dicionario canonico de caminhos: onde cada projeto e seus recursos estao, sem pesquisar disco.

Fonte unica: 00-Sistema/caminhos.json (localizacoes, Git, comandos, PaaS, pendencias). Identidade, aliases, nome e
classificacao continuam no INDEX.md de cada projeto (ancora da autorizacao) e sao apenas lidos aqui. CAMINHOS.md e
sempre derivado. Caminhos usam bases {NOME} resolvidas por maquina (roots-local.json), nunca por usuario fixo.
Identificar um local nao concede acesso: a autorizacao continua na politica do motor.
"""
from datetime import date
import fnmatch
import json
import os
from pathlib import Path
import re
import subprocess
import unicodedata

from core import ID, ROOT, SECRET, atomic, digest, local_base, require

def file(root=None):
    """Dicionario do cofre em uso (nunca o de outro cofre: validacoes usam cofres temporarios)."""
    return Path(root or ROOT) / "00-Sistema" / "caminhos.json"


def view(root=None):
    return Path(root or ROOT) / "00-Sistema" / "CAMINHOS.md"


STATUS = ("oficial", "experimental", "historico", "obsoleto", "pendente")
KINDS = ("repo", "trabalho", "desenvolvimento", "execucao", "laboratorio", "homologacao", "producao", "implantacao",
         "onedrive", "backup", "config", "banco", "docs", "sensivel")
WORK = ("repo", "trabalho")
BASE = re.compile(r"\{([A-Z][A-Z0-9_]*)\}")
NOTES = ("CONTEXTO", "ESTADO-ATUAL", "REGRAS", "ARQUITETURA", "PENDENCIAS", "ROADMAP", "HANDOFF", "CHANGELOG")
FOLDERS = ("DECISOES", "TRANSFERENCIAS", "APRENDIZADOS")
_cache = {}


def fold(text):
    return unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().casefold()


def parts(path):
    return tuple(os.path.normcase(p) for p in Path(path).parts)


# -- bases por maquina --------------------------------------------------------------------------------------------------
def bases(local=None):
    """Raizes-base desta maquina. Padroes vem do ambiente; roots-local.json (por maquina) sobrepoe."""
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    found = {"TW": ROOT.parent, "HOME": home,
             "ONEDRIVE": Path(os.environ.get("OneDriveConsumer") or home / "OneDrive"),
             "ONEDRIVE_CORP": Path(os.environ.get("OneDriveCommercial") or os.environ.get("OneDrive") or home / "OneDrive"),
             "DEV": Path(os.environ.get("UAM_DEV") or "C:/Dev"), "ERP_LOCAL": home / "ERP_LOCAL",
             "LOCALAPPDATA": Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")}
    base_dir = local_base(local)
    candidates = [base_dir.parent / "roots-local.json", base_dir / "roots-local.json"] if re.fullmatch(
        r"[0-9a-f]{16}", base_dir.name) else [base_dir / "roots-local.json"]
    for file in candidates:
        if file.is_file():
            try:
                over = json.loads(file.read_text(encoding="utf-8")).get("bases", {})
                found.update({k: Path(v) for k, v in over.items() if re.fullmatch(r"[A-Z][A-Z0-9_]*", k) and isinstance(v, str)})
            except (OSError, ValueError, AttributeError):
                pass
    return found


def expand(raw, base):
    """Texto com {BASE} para Path; None se a base nao existe nesta maquina."""
    names = BASE.findall(raw)
    if any(n not in base for n in names):
        return None
    return Path(BASE.sub(lambda m: str(base[m.group(1)]).replace("\\", "/"), raw))


# -- leitura e gravacao -------------------------------------------------------------------------------------------------
def load(root=None):
    path = file(root)
    if not path.is_file():
        return {"version": 1, "verified": "", "bases": {}, "projects": {}}
    key = (str(path), path.stat().st_mtime_ns)
    if _cache.get("key") != key:
        data = json.loads(path.read_text(encoding="utf-8"))
        require(isinstance(data, dict) and isinstance(data.get("projects"), dict), "Dicionario invalido")
        _cache.update(key=key, data=data)
    return _cache["data"]


def _fmt(value, level=0):
    pad = "  " * level
    if isinstance(value, dict) and level <= 2:
        rows = [f'{pad}  {json.dumps(k, ensure_ascii=False)}: {_fmt(v, level + 1).lstrip()}' for k, v in value.items()]
        return "{\n" + ",\n".join(rows) + f"\n{pad}}}" if rows else "{}"
    if isinstance(value, list) and value and all(isinstance(i, dict) for i in value):
        rows = [f"{pad}  {json.dumps(i, ensure_ascii=False)}" for i in value]
        return "[\n" + ",\n".join(rows) + f"\n{pad}]"
    return json.dumps(value, ensure_ascii=False)


def save(data, root=None):
    text = json.dumps(data, ensure_ascii=False)
    require(not SECRET.search(text), "Possivel segredo no dicionario")
    body = (_fmt(data) + "\n").encode()
    path = file(root)
    old = path.read_bytes() if path.is_file() else None
    if old != body:
        atomic(path, body, revision=digest(old) if old else None, new=old is None)
    _cache.clear()


# -- resolucao ----------------------------------------------------------------------------------------------------------
def _roots(pid, entry, base):
    """Raizes concretas de uma entrada; padrao com * no ultimo trecho casa o primeiro componente abaixo do pai."""
    path = expand(entry["path"], base)
    if path is None:
        return []
    if "*" not in path.name:
        return [path]
    parent = path.parent
    try:
        return [c for c in parent.iterdir() if fnmatch.fnmatch(c.name.casefold(), path.name.casefold())]
    except OSError:
        return []


def match(cwd, root=None, local=None):
    """[(projeto, entrada, profundidade)] das entradas do dicionario que contem cwd (mais especifica primeiro)."""
    base, here, found = bases(local), parts(Path(cwd).resolve()), []
    for pid, proj in load(root)["projects"].items():
        for entry in proj.get("paths", ()):
            for root in _roots(pid, entry, base):
                rp = parts(root)
                if here[:len(rp)] == rp:
                    found.append((pid, entry, len(rp)))
    return sorted(found, key=lambda m: -m[2])


def environment(cwd, pid, root=None, local=None):
    """Papel do diretorio dentro do projeto: oficial, experimental, historico, sensivel... Nunca concede acesso."""
    hits = [m for m in match(cwd, root, local) if m[0] == pid]
    if not hits:
        return {"path_id": None, "kind": None, "status": "nao-registrado", "official": False, "restricted": False,
                "note": "Dentro de uma raiz conhecida, mas fora do dicionario (00-Sistema/caminhos.json)"}
    _, entry, _ = hits[0]
    restricted = entry["kind"] == "sensivel"
    return {"path_id": entry["id"], "kind": entry["kind"], "status": entry["status"],
            "official": entry["status"] == "oficial" and not restricted, "restricted": restricted, "note": entry.get("note", "")}


def locais(pid, root=None, local=None):
    """Locais oficiais nao sensiveis do projeto (para identify_project e Scout)."""
    proj = load(root)["projects"].get(pid)
    if not proj:
        return {}
    base = bases(local)
    out = {}
    for e in proj.get("paths", ()):
        if e["status"] == "oficial" and e["kind"] != "sensivel":
            p = expand(e["path"], base)
            if p is not None and "*" not in e["path"]:
                out[e["id"]] = f'{e["kind"]}: {p}'
    return out


def lines(pid, root=None, local=None):
    """Linhas curtas e pesquisaveis do dicionario do projeto (sem entradas sensiveis)."""
    proj, base = load(root)["projects"].get(pid, {}), bases(local)
    rows = []
    for e in proj.get("paths", ()):
        if e["kind"] != "sensivel":
            rows.append(f'caminho {e["id"]} [{e["kind"]}/{e["status"]}] {expand(e["path"], base) or e["path"]} - {e.get("note", "")}')
    rows += [f'git {g["path"]} branch {g.get("branch", "")} remoto {g.get("remote") or "nenhum"} (verificado {g.get("verified", "?")})'
             for g in proj.get("git", ())]
    rows += [f'comando {k}: {v}' for k, v in proj.get("commands", {}).items()]
    rows += [f'paas {h["ref"]} [{h["env"]}/{h["status"]}] {h.get("note", "")}' for h in proj.get("paas", ())]
    rows += [f"pendente: {t}" for t in proj.get("pending", ())]
    return rows


LOCATION_WORDS = ("onde", "caminho", "diretorio", "pasta", "repositorio", "branch", "paas", "comando", "worktree",
                  "localiz", "oficial", "homologacao", "producao", "remoto")


def answer(pid, query, limit=8, root=None, local=None):
    """Resposta direta do dicionario antes de qualquer busca exploratoria (deterministica, sem IA)."""
    q = fold(query)
    words = [w for w in re.findall(r"[a-z0-9]{4,}", q)]
    asks = any(w in q for w in LOCATION_WORDS)
    scored = []
    for row in lines(pid, root, local):
        f = fold(row)
        hits = sum(1 for w in set(words) if w in f)
        if hits and (asks or hits >= 2):
            scored.append((hits, row))
    return [r[:320] for _, r in sorted(scored, key=lambda s: -s[0])[:limit]]


def memory_refs(pid, root=None):
    """Fontes de contexto do projeto (derivadas; nao duplicadas no JSON)."""
    base = Path(root or ROOT) / "01-Projetos" / pid
    return {"notas": [n for n in NOTES if (base / f"{n}.md").is_file()],
            "pastas": [f for f in FOLDERS if (base / f).is_dir()]}


# -- verificacao --------------------------------------------------------------------------------------------------------
def _branch(path):
    try:
        out = subprocess.run(["git", "-C", str(path), "branch", "--show-current"], capture_output=True, text=True,
                             timeout=5, creationflags=0x08000000 if os.name == "nt" else 0)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _head(path):
    try:
        out = subprocess.run(["git", "-C", str(path), "log", "-1", "--format=%h"], capture_output=True, text=True,
                             timeout=5, creationflags=0x08000000 if os.name == "nt" else 0)
        return out.stdout.strip() or None if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def check(hub, git=True, local=None):
    """Caminhos quebrados, divergencias com o cadastro, ambientes ambiguos e desvio de branch. Somente leitura."""
    root = hub.canonical.root
    data, base = load(root), bases(local)
    errors, warnings = [], []
    index = {p["id"]: p for p in hub.canonical.projects(True)}
    ids = {}
    for pid in index:
        if pid not in data["projects"]:
            errors.append(f"{pid}: sem entrada no dicionario")
    for pid, proj in data["projects"].items():
        if pid not in index:
            warnings.append(f"{pid}: entrada sem projeto cadastrado")
            continue
        seen = set()
        anchor = index[pid]["repo"]
        has_anchor = False
        for e in proj.get("paths", ()):
            where = f'{pid}/{e.get("id")}'
            if not (ID.fullmatch(str(e.get("id", ""))) and e.get("status") in STATUS and e.get("kind") in KINDS):
                errors.append(f"{where}: id, tipo ou status invalido")
                continue
            if e["id"] in seen:
                errors.append(f"{where}: id repetido")
            seen.add(e["id"])
            missing = [n for n in BASE.findall(e["path"]) if n not in base]
            if missing:
                errors.append(f"{where}: base desconhecida {missing} (mapeie em roots-local.json)")
                continue
            roots = _roots(pid, e, base)
            if "*" in e["path"]:
                if not roots:
                    warnings.append(f"{where}: padrao sem correspondencia nesta maquina")
            elif not roots[0].exists():
                (warnings if e["status"] in ("historico", "obsoleto", "pendente") else errors).append(
                    f"{where}: caminho inexistente {roots[0]}")
            if e["kind"] in WORK and roots and os.path.normcase(str(roots[0].resolve())) == os.path.normcase(str(Path(anchor).resolve())):
                has_anchor = True
            for r in roots:
                key = parts(r.resolve())
                if key in ids and ids[key] != pid:
                    errors.append(f"{where}: caminho tambem registrado em {ids[key]} (ambiguo)")
                ids[key] = pid
        if not has_anchor:
            errors.append(f"{pid}: o repositorio do cadastro ({anchor}) nao consta como repo/trabalho no dicionario")
        for g in proj.get("git", ()):
            entry = next((e for e in proj["paths"] if e["id"] == g.get("path")), None)
            if not entry:
                errors.append(f'{pid}: git aponta para caminho desconhecido {g.get("path")}')
            elif git and (roots := _roots(pid, entry, base)) and (roots[0] / ".git").exists():
                live = _branch(roots[0])
                if live is not None and live != g.get("branch"):
                    warnings.append(f'{pid}/{entry["id"]}: branch registrada {g.get("branch")!r}, atual {live!r}')
                head = _head(roots[0]) if g.get("head") else None
                if head and head != g["head"]:
                    warnings.append(f'{pid}/{entry["id"]}: HEAD registrado {g["head"]}, atual {head}; '
                                    "a memoria do projeto pode estar desatualizada (revise o estado e carimbe)")
        refs = memory_refs(pid, root)
        gaps = [n for n in NOTES if n not in refs["notas"]] + [f for f in FOLDERS if f not in refs["pastas"]]
        if gaps:
            warnings.append(f"{pid}: memoria sem {', '.join(gaps)}")
    return {"ok": not errors, "projetos": len(data["projects"]), "erros": errors, "avisos": warnings,
            "verificado": data.get("verified")}


def stamp(hub, local=None):
    """Carimba a data de verificacao somente quando nao ha erros."""
    result = check(hub, local=local)
    require(result["ok"], "Dicionario com erros; corrija antes de carimbar a verificacao")
    root = hub.canonical.root
    data = json.loads(json.dumps(load(root)))
    data["verified"] = date.today().isoformat()
    base = bases(local)
    for pid, proj in data["projects"].items():  # linha de base do HEAD: so muda quando alguem revisa e carimba
        for g in proj.get("git", ()):
            entry = next((e for e in proj["paths"] if e["id"] == g.get("path")), None)
            roots = _roots(pid, entry, base) if entry else []
            if roots and (roots[0] / ".git").exists() and (head := _head(roots[0])):
                g["head"] = head
    save(data, root)
    generate(hub)
    return result | {"verificado": data["verified"]}


# -- escrita pelo fluxo normal ------------------------------------------------------------------------------------------
def _entry_for(pid, path, kind="repo", status="oficial", note="", path_id="repo"):
    return {"id": path_id, "path": path, "kind": kind, "status": status, "note": note}


def portable(path, local=None):
    """Caminho absoluto para texto com {BASE} quando estiver sob uma base conhecida (mais especifica)."""
    target = parts(Path(path).resolve())
    best = None
    for name, root in bases(local).items():
        rp = parts(root.resolve())
        if target[:len(rp)] == rp and (best is None or len(rp) > best[1]):
            best = (name, len(rp), root.resolve())
    if not best:
        return str(Path(path).resolve()).replace("\\", "/")
    rel = Path(path).resolve().relative_to(best[2]).as_posix()
    return "{" + best[0] + "}" + ("/" + rel if rel != "." else "")


def ensure(hub, pid, repo, scope="", note="", local=None):
    """Cadastro minimo do projeto no dicionario (idempotente). Usado por project add/move sem passo manual."""
    require(ID.fullmatch(pid), "ID invalido")
    root = hub.canonical.root
    data = json.loads(json.dumps(load(root)))
    proj = data["projects"].setdefault(pid, {"scope": scope or "a-classificar", "paths": [], "git": [], "commands": {},
                                             "docs": [], "paas": [], "pending": ["Complete ambientes, Git e comandos"]})
    text = portable(repo, local)
    entry = next((e for e in proj["paths"] if e["kind"] in WORK and e["status"] == "oficial"), None)
    if entry:
        entry["path"] = text
    else:
        proj["paths"].insert(0, _entry_for(pid, text, note=note or "Diretorio oficial no cadastro"))
    save(data, root)
    generate(hub)
    return {"id": pid, "repo": text}


def add_path(hub, pid, path_id, path, kind, status, note="", local=None):
    require(pid in {p["id"] for p in hub.canonical.projects(True)}, "Projeto nao cadastrado")
    require(ID.fullmatch(path_id) and kind in KINDS and status in STATUS, "ID, tipo ou status invalido")
    root = hub.canonical.root
    data = json.loads(json.dumps(load(root)))
    proj = data["projects"].setdefault(pid, {"scope": "a-classificar", "paths": [], "git": [], "commands": {},
                                             "docs": [], "paas": [], "pending": []})
    text = path if BASE.search(path) else portable(path, local)
    new = _entry_for(pid, text, kind, status, note, path_id)
    proj["paths"] = [new if e["id"] == path_id else e for e in proj["paths"]] if any(
        e["id"] == path_id for e in proj["paths"]) else [*proj["paths"], new]
    save(data, root)
    generate(hub)
    return {"id": pid, "path": new}


# -- visao derivada para o Obsidian -------------------------------------------------------------------------------------
def generate(hub, local=None):
    """Gera CAMINHOS.md a partir do JSON e do cadastro. Nao edite o Markdown: ele e sobrescrito."""
    root = hub.canonical.root
    data, base = load(root), bases(local)
    index = {p["id"]: p for p in hub.canonical.projects(True)}
    out = ["---", 'category: "operacional"', 'kind: "fato-verificado"', "generated: true", "---", "# Caminhos",
           "", "> Visao derivada de `caminhos.json` e dos cadastros. **Nao edite aqui.** Altere com "
           "`memory caminhos registrar` ou no JSON e rode `memory caminhos gerar`.",
           f"> Ultima verificacao: **{data.get('verified')}**. Validacao: `memory caminhos verificar`.", "",
           "## Bases (por maquina)", ""]
    out += [f"- `{{{k}}}` = `{base.get(k, '?')}` - {v}" for k, v in data.get("bases", {}).items()]
    out += ["", "## Projetos", ""]
    out += [f"- [{p['name']}](#{pid}) (`{pid}`) - {p['classification']}" for pid, p in index.items() if pid in data["projects"]]
    for pid, proj in data["projects"].items():
        meta = index.get(pid, {})
        out += ["", f"## {pid}", "", f"**{meta.get('name', pid)}** - {meta.get('description', '')}", "",
                f"- Classificacao: `{meta.get('classification', '?')}` · escopo: `{proj.get('scope')}`",
                f"- Aliases: {', '.join(f'`{a}`' for a in meta.get('aliases', [])) or '-'}",
                f"- Memoria: [[01-Projetos/{pid}/INDEX|INDEX]]"]
        refs = memory_refs(pid, root)
        out.append("- Contexto: " + ", ".join(f"[[01-Projetos/{pid}/{n}|{n}]]" for n in refs["notas"]) +
                   " · pastas: " + ", ".join(f"`{f}/`" for f in refs["pastas"]))
        out += ["", "| Id | Tipo | Status | Caminho | Nota |", "| --- | --- | --- | --- | --- |"]
        for e in proj.get("paths", ()):
            out.append(f"| {e['id']} | {e['kind']} | {e['status']} | `{e['path']}` | {e.get('note', '')} |")
        for title, rows in (("Git", [f"`{g['path']}`: branch `{g.get('branch', '')}` · remoto {g.get('remote') or 'nenhum'} · verificado {g.get('verified', '?')}" for g in proj.get('git', ())]),
                            ("Comandos", [f"`{k}`: `{v}`" for k, v in proj.get('commands', {}).items()]),
                            ("PaaS", [f"{h['ref']} · {h['env']} · {h['status']} - {h.get('note', '')}" for h in proj.get('paas', ())]),
                            ("Documentos", [f"`{d}`" for d in proj.get('docs', ())]),
                            ("Pendentes de identificacao", list(proj.get('pending', ())))):
            if rows:
                out += ["", f"**{title}**", ""] + [f"- {r}" for r in rows]
    body = ("\n".join(out) + "\n").encode()
    target = view(root)
    old = target.read_bytes() if target.is_file() else None
    if old != body:
        atomic(target, body, revision=digest(old) if old else None, new=old is None)
    return {"arquivo": target.relative_to(root).as_posix(), "projetos": len(data["projects"]), "bytes": len(body)}
