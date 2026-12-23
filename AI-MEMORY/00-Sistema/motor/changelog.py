"""CHANGELOG.md por projeto, mantido junto da memória (nunca nos repositórios).

Formato: seção `## Em desenvolvimento` no topo e, abaixo, uma seção por versão ou data. Dentro de cada seção, as
categorias `### Adicionado`, `### Alterado`, `### Corrigido`, `### Removido`, `### Segurança` e `### Descontinuado`.
Cada entrada pode citar o checkpoint ou o commit que a originou. Nada é inventado: versões e datas vêm de quem chama.
"""
import re

from core import atomic, checked, digest, now, parse, read, render, require

CATEGORIES = ("Adicionado", "Alterado", "Corrigido", "Removido", "Segurança", "Descontinuado")
PENDING = "Em desenvolvimento"
LIMIT = 60000
_ALIASES = {c.casefold(): c for c in CATEGORIES} | {"seguranca": "Segurança"}
_LINE = re.compile(r"^\s*(?:[-*]\s*)?([A-Za-zÀ-ÿ]+)\s*[:\-–—]\s*(.+?)\s*$")
INTRO = ("> Registro das mudanças relevantes do projeto, na ordem inversa do tempo. Categorias: Adicionado, Alterado, "
         "Corrigido, Removido, Segurança, Descontinuado. Cada entrada cita o checkpoint ou o commit quando existir. "
         "Mudanças triviais não entram. Os changelogs dos repositórios continuam valendo; este registro os complementa "
         "com o que a memória do projeto sabe.")


def parse_entries(text):
    """Linhas `Categoria: texto` → [(categoria, texto)]. Recusa categorias fora da lista."""
    entries = []
    for line in str(text or "").splitlines():
        if not line.strip():
            continue
        m = _LINE.match(line)
        category = _ALIASES.get(m.group(1).casefold()) if m else None
        require(category, "Changelog: use linhas 'Categoria: texto' com " + ", ".join(CATEGORIES))
        entries.append((category, checked(m.group(2), 400)))
    require(len(entries) <= 12, "Changelog: no máximo 12 entradas por checkpoint")
    return entries


def default_body():
    return f"{INTRO}\n\n## {PENDING}\n\nNenhuma mudança registrada ainda."


def _section(lines, title):
    """Intervalo [início, fim) da seção `## title`."""
    start = next((i for i, line in enumerate(lines) if line.strip() == f"## {title}"), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return start, end


def _insert(lines, entries, reference):
    """Insere as entradas em `## Em desenvolvimento`, criando a seção e as categorias quando faltarem."""
    span = _section(lines, PENDING)
    if span is None:
        first = next((i for i, line in enumerate(lines) if line.startswith("## ")), len(lines))
        lines[first:first] = [f"## {PENDING}", ""]
        span = _section(lines, PENDING)
    start, end = span
    placeholder = [i for i in range(start, end) if lines[i].strip() == "Nenhuma mudança registrada ainda."]
    for i in reversed(placeholder):
        del lines[i]
        end -= 1
        if i < len(lines) and not lines[i].strip() and not lines[i - 1].strip():
            del lines[i]  # evita duas linhas em branco seguidas onde estava o marcador
            end -= 1
    added = []
    for category, text in entries:
        item = f"- {text}" + (f" ({reference})" if reference else "")
        start, end = _section(lines, PENDING)
        if any(lines[i].strip() == item for i in range(start, end)):
            continue
        head = next((i for i in range(start, end) if lines[i].strip() == f"### {category}"), None)
        if head is None:
            order = CATEGORIES.index(category)
            later = [i for i in range(start, end) if lines[i].startswith("### ") and lines[i][4:].strip() in CATEGORIES
                     and CATEGORIES.index(lines[i][4:].strip()) > order]
            at = later[0] if later else end
            lines[at:at] = [f"### {category}", "", item, ""]
        else:
            tail = next((i for i in range(head + 1, end) if lines[i].startswith("### ")), end)
            at = tail
            while at > head + 1 and not lines[at - 1].strip():
                at -= 1
            lines.insert(at, item)
            if at + 1 < len(lines) and lines[at + 1].strip():
                lines.insert(at + 1, "")
        added.append(item)
    return added


def add(store, project, entries, reference=""):
    """Acrescenta entradas ao CHANGELOG.md do projeto. Idempotente (a mesma entrada com a mesma referência não repete)."""
    if not entries:
        return {"added": 0}
    p = store.project(project)
    require(not p.get("archived"), "Projeto arquivado")
    path = store.at(p["memory"], "CHANGELOG.md")
    ref = f"[[{reference.removesuffix('.md')}]]" if reference.startswith(p["memory"]) else (
        checked(reference, 200, optional=True) if reference else "")
    with store.db():
        data = read(path) if path.is_file() else None
        meta, content, _ = parse(data) if data is not None else (
            {"project": p["id"], "category": "operacional", "kind": "informacao-do-usuario", "created": now()}, "", 0)
        body = content.split("\n", 2)[2] if content.startswith("# ") else (content or default_body())
        lines = body.strip("\n").split("\n")
        added = _insert(lines, entries, ref)
        text = "\n".join(lines).strip("\n")
        require(len(text) <= LIMIT and "\x00" not in text, "CHANGELOG acima do limite")
        if not added:
            return {"added": 0, "source": path.relative_to(store.root).as_posix()}
        out = render(meta | {"updated": now(), "author": store.agent or "local"}, "CHANGELOG", text)
        atomic(path, out, revision=digest(data) if data is not None else None, new=data is None)
    return {"added": len(added), "source": path.relative_to(store.root).as_posix()}


def release(store, project, label):
    """Fecha `Em desenvolvimento` sob o rótulo informado (versão ou data) e abre uma seção vazia."""
    label = checked(label, 80)
    p = store.project(project)
    path = store.at(p["memory"], "CHANGELOG.md")
    with store.db():
        data = read(path)
        meta, content, _ = parse(data)
        lines = content.split("\n", 2)[2].strip("\n").split("\n")
        span = _section(lines, PENDING)
        require(span and any(line.startswith("- ") for line in lines[span[0]:span[1]]), "Nada em desenvolvimento para fechar")
        require(_section(lines, label) is None, "Rótulo já existe")
        lines[span[0]] = f"## {label}"
        lines[span[0]:span[0]] = [f"## {PENDING}", "", "Nenhuma mudança registrada ainda.", ""]
        atomic(path, render(meta | {"updated": now()}, "CHANGELOG", "\n".join(lines).strip("\n")), revision=digest(data))
    return {"released": label, "source": path.relative_to(store.root).as_posix()}


def create(store, project, body):
    """Cria o CHANGELOG.md inicial de um projeto existente a partir de texto já revisado. Recusa sobrescrever."""
    p = store.project(project)
    path = store.at(p["memory"], "CHANGELOG.md")
    require(not path.exists(), "CHANGELOG.md já existe")
    stamp = now()
    with store.db():
        atomic(path, render({"project": p["id"], "created": stamp, "updated": stamp, "category": "operacional",
                             "kind": "informacao-do-usuario"}, "CHANGELOG", checked(body, LIMIT)), new=True)
    return {"source": path.relative_to(store.root).as_posix()}
