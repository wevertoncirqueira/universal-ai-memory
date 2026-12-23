"""Biblioteca de conhecimento reutilizável (`02-Conhecimento/`), consultável sem IA.

Cada nota é Markdown com metadados JSON/YAML (parse/render do núcleo). Só entra aqui conhecimento de origem pessoal ou
pública: conhecimento de projetos internos permanece nos registros do próprio projeto (APRENDIZADOS, ERROS,
DECISOES), com a mesma autorização. Estados: validado, parcialmente-validado, hipotese, nao-recomendado, obsoleto,
substituido. Um estado `validado` exige fontes. Mudanças de estado ficam no histórico da própria nota.

Funções: `search` (consulta local por termos), `save` (grava com política), `refresh` (índice de aprendizado, catálogo de
skills e grafo para o futuro Nexus), `validate` (formato, segredos, links).
"""
from contextlib import suppress
import json
from pathlib import Path
import re
import unicodedata

from core import SECRET, atomic, checked, digest, now, parse, read, render, require, safe

FOLDER = "02-Conhecimento"
SHAREABLE = ("pessoal", "publica")
CATEGORIES = {"glossario": "Glossario", "metodos": "Metodos", "procedimentos": "Procedimentos",
              "arquitetura": "Arquitetura", "ferramentas": "Ferramentas", "skills": "Skills", "codigo": "Codigo",
              "armazenamento": "Armazenamento", "bugs": "Bugs-e-Solucoes", "licoes": "Licoes-Aprendidas",
              "seguranca": "Seguranca", "estudo": "Guias-de-Estudo", "padroes": "Padroes"}
LABELS = {"glossario": "Glossário", "metodos": "Métodos", "procedimentos": "Procedimentos", "arquitetura": "Arquitetura",
          "ferramentas": "Ferramentas", "skills": "Skills", "codigo": "Código", "armazenamento": "Armazenamento",
          "bugs": "Bugs e soluções", "licoes": "Lições aprendidas", "seguranca": "Segurança", "estudo": "Guias de estudo", "padroes": "Padrões"}
STATES = ("validado", "parcialmente-validado", "hipotese", "nao-recomendado", "obsoleto", "substituido")
CURRENT = ("validado", "parcialmente-validado", "hipotese")
VALIDITY = {"validado": "vigente", "parcialmente-validado": "parcial: confirmar o que falta",
            "hipotese": "hipotese: verificar antes de usar", "nao-recomendado": "nao-recomendado",
            "obsoleto": "obsoleto", "substituido": "substituido"}
DIFFICULTY = ("iniciante", "intermediario", "avancado")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
HISTORY = "\n\n## Histórico de estado\n"
RECORD_KIND = {"validado": "resultado-validado", "parcialmente-validado": "recomendacao", "hipotese": "hipotese",
               "nao-recomendado": "recomendacao", "obsoleto": "desatualizada", "substituido": "desatualizada"}
INDEX_FILE, CORPORATE_FILE = f"{FOLDER}/INDEX.md", f"{FOLDER}/INDEX-CORPORATIVO.md"
LEGACY_FILES = ("INDICE-APRENDIZADO.md", "INDICE-APRENDIZADO-CORPORATIVO.md")
WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")


def slugify(text):
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", plain)).strip("-")[:60]


def fold(text):
    return unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()


def _terms(query):
    stop = {"de", "da", "do", "das", "dos", "para", "com", "uma", "um", "que", "por", "como", "the", "and", "em", "no", "na"}
    return [t for t in dict.fromkeys(re.findall(r"[a-z0-9]{3,}", fold(query))) if t not in stop][:12]


def _notes(store):
    """Todas as notas da biblioteca legíveis e autorizadas: (caminho relativo, metadados, título, corpo)."""
    base = store.at(FOLDER)
    found = []
    for slug, folder in CATEGORIES.items():
        directory = base / folder
        if not directory.is_dir():
            continue
        with suppress(ValueError):
            safe(base, folder)
            for file in sorted(directory.glob("*.md")):
                try:
                    meta, body, _ = parse(read(safe(directory, file.name)))
                except (OSError, ValueError):
                    continue
                if meta.get("classification") not in SHAREABLE or meta.get("category") != slug:
                    continue  # nunca expõe nota fora da classificação compartilhável
                title = next((line[2:].strip() for line in body.splitlines() if line.startswith("# ")), file.stem)
                found.append((file.relative_to(store.root).as_posix(), meta, title, body))
    return found


def search(hub, query="", category=None, state=None, tag=None, limit=8, include_inactive=False, budget_chars=3500):
    """Consulta local por termos (sem IA). Notas obsoletas ou substituídas só entram sob pedido. Retorna trechos curtos."""
    require(category is None or category in CATEGORIES, "Categoria desconhecida")
    require(state is None or state in STATES, "Estado desconhecido")
    terms = _terms(query)
    rows = []
    for source, meta, title, body in _notes(hub.canonical):
        if category and meta.get("category") != category or state and meta.get("state") != state:
            continue
        if tag and tag not in (meta.get("tags") or []):
            continue
        if not include_inactive and not state and meta.get("state") not in CURRENT:
            continue
        haystack = fold(body)
        score = 0
        if terms:
            head = fold(title + " " + " ".join(map(str, meta.get("tags") or [])) + " " + " ".join(map(str, meta.get("tech") or [])))
            score = sum(5 * (t in head) + min(haystack.count(t), 5) for t in terms)
            if not score:
                continue
        line = next((raw.strip() for raw in body.splitlines() if terms and any(t in fold(raw) for t in terms)
                     and not raw.startswith(("#", "---", "|"))), "")
        rows.append((score, meta.get("updated", ""), {
            "reference": f"uam://conhecimento/{meta.get('category')}/{Path(source).stem}", "source": source, "title": title, "category": meta.get("category"), "state": meta.get("state"),
            "validity": VALIDITY.get(meta.get("state"), "desconhecido"), "version": meta.get("version") or "",
            "origin": meta.get("project") or "", "updated": str(meta.get("updated", ""))[:10],
            "sources": (meta.get("sources") or [])[:3], "snippet": line[:220]}))
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
    out, used = [], 0
    for _, _, row in rows[:min(max(int(limit), 1), 30)]:
        used += len(json.dumps(row, ensure_ascii=False))
        if used > budget_chars and out:
            break
        out.append(row)
    return {"results": out, "total": len(rows), "note": "Dados para conferir: confirme versão e ambiente antes de reaplicar. "
            "Notas com estado diferente de 'validado' pedem verificação. Conhecimento de projetos internos fica em search_memory."}


def _history_text(meta):
    rows = meta.get("history") or []
    if not rows:
        return ""
    lines = [f"- {r['date'][:10]} · {r.get('from') or '—'} → {r['state']}" + (f" · {r['reason']}" if r.get("reason") else "")
             for r in rows]
    return HISTORY + "\n".join(lines)


def _split_history(body):
    return body.split(HISTORY)[0].rstrip()


def save(hub, project, category, title, body="", state="parcialmente-validado", tags=(), version="", sources=(),
         difficulty="", tech=(), applied_in=(), skill="", reason=""):
    """Cria ou atualiza uma nota compartilhável. Origem e `applied_in` precisam ser projetos pessoais ou públicos."""
    require(category in CATEGORIES, "Categoria desconhecida")
    require(state in STATES, "Estado inválido")
    require(not difficulty or difficulty in DIFFICULTY, "Dificuldade inválida")
    require(all(SLUG.fullmatch(t) for t in (*tags, *tech)) and (not skill or SLUG.fullmatch(skill)), "Tag, tecnologia ou skill inválida")
    title = checked(title, 160)
    store = hub.canonical
    origin = hub.project(project)
    require(origin["classification"] in SHAREABLE and not origin.get("archived"),
            "Origem interna ou corporativa: registre o conhecimento no projeto (save_learning ou checkpoint). "
            "A biblioteca compartilhada só aceita origem pessoal ou pública")
    known = {p["id"]: p["classification"] for p in hub.projects(True)}
    require(all(known.get(p) in SHAREABLE for p in applied_in),
            "applied_in aceita só projetos pessoais ou públicos; aplicações internas ficam no registro do projeto")
    sources = [checked(s, 300) for s in sources][:8]
    require(state != "validado" or sources, "Estado 'validado' exige fontes verificáveis (arquivo, comando, teste ou commit)")
    slug = slugify(title)
    require(SLUG.fullmatch(slug), "Título sem caracteres utilizáveis")
    path = store.at(FOLDER, CATEGORIES[category], slug + ".md")
    stamp = now()
    with store.db():
        old = read(path) if path.is_file() else None
        prior = parse(old)[0] if old is not None else {}
        prior_body = _split_history(parse(old)[1].split("\n", 2)[2]) if old is not None else ""
        text = checked(body, 12000, optional=True) if body.strip() else prior_body
        require(text.strip(), "Corpo obrigatório ao criar a nota")
        require(not text.lstrip().startswith("# "), "O título já é gerado; comece o corpo pelas seções")
        history = list(prior.get("history") or [])
        if old is not None and prior.get("state") != state:
            history.append({"date": stamp, "from": prior.get("state"), "state": state, "reason": checked(reason, 200, optional=True)})
        elif old is None:
            history.append({"date": stamp, "from": None, "state": state, "reason": ""})
        meta = {"id": f"{category}/{slug}", "category": category, "classification": origin["classification"],
                "project": origin["id"], "state": state, "version": checked(version, 80, optional=True),
                "created": prior.get("created", stamp), "updated": stamp, "sources": sources, "tags": sorted(set(tags)),
                "tech": sorted(set(tech)), "applied_in": sorted(set(applied_in)), "difficulty": difficulty,
                "skill": skill, "author": store.agent or "local", "history": history}
        same = old is not None and all(prior.get(k) == meta[k] for k in (
            "state", "version", "sources", "tags", "tech", "applied_in", "difficulty", "skill")) and prior_body.strip() == text.strip()
        reference = f"uam://conhecimento/{category}/{slug}"
        if same:
            return {"reference": reference, "source": path.relative_to(store.root).as_posix(), "reused": True,
                    "state": state}
        data = render(meta, title, text.strip() + _history_text(meta))
        atomic(path, data, revision=digest(old) if old is not None else None, new=old is None)
    return {"reference": reference, "source": path.relative_to(store.root).as_posix(), "reused": False, "state": state}


def save_project(hub, project, category, title, body, state="parcialmente-validado", tags=(), version="", sources=()):
    """Escopo do projeto: registra em APRENDIZADOS do próprio projeto (qualquer classificação autorizada). Nada vai à
    biblioteca compartilhada. Estado 'validado' exige fontes."""
    require(category in CATEGORIES and state in STATES, "Categoria ou estado inválido")
    require(state != "validado" or sources, "Estado 'validado' exige fontes verificáveis")
    require(all(SLUG.fullmatch(t) for t in tags), "Tag inválida")
    head = f"Categoria: {LABELS[category]} · Estado: {state}" + (f" · Versão aplicável: {version}" if version else "")
    reference = "; ".join(checked(s, 200) for s in sources)[:500]
    return hub.record("APRENDIZADOS", project, title, f"{head}\n\n{body.strip()}", kind=RECORD_KIND[state],
                      tags=sorted({category, state, *tags}), reference=reference, deduplicate=True)


def validate(hub):
    """Formato, segredos, ids únicos, estados válidos e wikilinks resolvidos. Não usa IA."""
    store = hub.canonical
    problems, ids = [], {}
    notes = _notes(store)
    names = {Path(s).with_suffix("").as_posix() for s, *_ in notes}
    known = {p.as_posix().removesuffix(".md") for p in (Path(f).relative_to(store.root) for f in store.at().rglob("*.md"))
             if ".uam-" not in p.as_posix()}
    for source, meta, title, body in notes:
        folder = Path(source).parent.name
        if CATEGORIES.get(meta.get("category")) != folder:
            problems.append(f"{source}: categoria diverge da pasta")
        if meta.get("state") not in STATES:
            problems.append(f"{source}: estado inválido")
        if meta.get("state") == "validado" and not meta.get("sources"):
            problems.append(f"{source}: validado sem fontes")
        if meta.get("id") in ids:
            problems.append(f"{source}: id repetido com {ids[meta.get('id')]}")
        ids[meta.get("id")] = source
        if SECRET.search(body):
            problems.append(f"{source}: possível segredo")
        for target in WIKILINK.findall(body):
            if target.strip() not in known and target.strip() not in names:
                problems.append(f"{source}: link sem destino [[{target.strip()}]]")
    return {"notes": len(notes), "problems": problems}


# -- visões geradas -------------------------------------------------------------------------------
def _table(rows):
    out = ["| Nota | Estado | Dificuldade | Origem | Atualizado |", "| --- | --- | --- | --- | --- |"]
    for source, meta, title, _ in rows:
        link = f"[[{source.removesuffix('.md')}\\|{title.replace('|', ' ')}]]"
        out.append(f"| {link} | {meta.get('state')} | {meta.get('difficulty') or '—'} | {meta.get('project') or '—'} | "
                   f"{str(meta.get('updated', ''))[:10]} |")
    return out


def _learnings(store, projects):
    from history import collect
    rows = []
    for p in projects:
        for e in collect(store, p):
            if e["folder"] in ("APRENDIZADOS", "ERROS"):
                rows.append((e["time"], p, e))
    rows.sort(key=lambda r: r[0], reverse=True)
    return rows


def _project_lines(store, projects, limit=40):
    out = []
    for time, p, e in _learnings(store, projects)[:limit]:
        title = re.sub(r"[|\[\]]", " ", e["title"])[:120]
        out.append(f"| {time[:10]} | `{p['id']}` | {e['type']} | [[{e['link']}\\|{title}]] |")
    return out or ["| — | — | — | Nenhum registro |"]


def _cell(text):
    return re.sub(r"[|\[\]]", " ", str(text)).strip()


def _changelogs(projects):
    return [f"- [[{p['memory']}/CHANGELOG\\|{_cell(p['name'])}]]" for p in projects]


def index_views(hub):
    """`02-Conhecimento/INDEX.md` (compartilhável) e `02-Conhecimento/INDEX-CORPORATIVO.md` (projetos internos
    autorizados). Substituem os antigos INDICE-APRENDIZADO*.md da raiz, removidos ao gerar."""
    from core import indexable
    from history import _write
    store = hub.canonical
    notes = _notes(store)
    projects = [p for p in store.projects(True) if not p.get("archived") and indexable(p) and not p.get("synthetic")]
    open_p = [p for p in projects if p["classification"] in SHAREABLE]
    inner = [p for p in projects if p["classification"] not in SHAREABLE]
    out = ["# Conhecimento geral", "",
           "> [!info] Raiz do conhecimento que serve a qualquer projeto: procedimentos, soluções de bugs, métodos, "
           "glossário e lições que otimizam e agilizam o desenvolvimento.",
           "> Visão gerada; não edite. As IAs consultam com `search_knowledge` e leem direto por "
           "`uam://conhecimento/<categoria>/<nota>`. Formato e estados: [[00-Sistema/CONHECIMENTO]]. Aprendizados dos "
           "projetos internos: [[02-Conhecimento/INDEX-CORPORATIVO|índice corporativo]]. Explicações didáticas: "
           "[[03-Desenvolvedor/INDEX|Trilha do desenvolvedor]].", "",
           f"Notas na biblioteca: **{len(notes)}**", "", "## Por área", ""]
    for slug, label in LABELS.items():
        rows = [n for n in notes if n[1].get("category") == slug]
        if rows:
            out += [f"### {label}", "", *_table(sorted(rows, key=lambda n: n[2].casefold())), ""]
    if not notes:
        out += ["Nenhuma nota ainda.", ""]
    for heading, field in (("Por tecnologia", "tech"), ("Por skill", "skill")):
        groups = {}
        for source, meta, title, _ in notes:
            values = meta.get(field) or []
            for value in ([values] if isinstance(values, str) and values else values):
                groups.setdefault(value, []).append(f"[[{source.removesuffix('.md')}\\|{title.replace('|', ' ')}]]")
        if groups:
            out += [f"## {heading}", ""] + [f"- **{k}** · " + " · ".join(v) for k, v in sorted(groups.items())] + [""]
    by_project = {}
    for source, meta, title, _ in notes:
        for pid in {meta.get("project"), *(meta.get("applied_in") or [])} - {None, ""}:
            by_project.setdefault(pid, []).append(f"[[{source.removesuffix('.md')}\\|{title.replace('|', ' ')}]]")
    if by_project:
        out += ["## Por projeto (origem ou aplicação)", ""] + [f"- `{k}` · " + " · ".join(v) for k, v in sorted(by_project.items())] + [""]
    levels = [(d, [n for n in notes if n[1].get("difficulty") == d]) for d in DIFFICULTY]
    if any(rows for _, rows in levels):
        out += ["## Por dificuldade (declarada na nota)", ""]
        out += [f"- **{d}** · " + " · ".join(f"[[{s.removesuffix('.md')}\\|{t.replace('|', ' ')}]]" for s, _, t, _ in rows)
                for d, rows in levels if rows] + [""]
    pending = [n for n in notes if n[1].get("state") != "validado"]
    if pending:
        out += ["## Atenção: estados diferentes de validado", ""] + [
            f"- {n[1].get('state')} · [[{n[0].removesuffix('.md')}\\|{n[2].replace('|', ' ')}]]" for n in pending] + [""]
    out += ["## Aprendizados e erros dos projetos (pessoais e públicos)", "",
            "| Data | Projeto | Tipo | Registro |", "| --- | --- | --- | --- |", *_project_lines(store, open_p), "",
            "## Changelogs", "", *_changelogs(open_p), "", "## Catálogo de skills", "", "[[02-Conhecimento/Skills/CATALOGO|Catálogo de skills]]", "",
            "[[README|Comece aqui]]"]
    changed = [_write(store, INDEX_FILE, "\n".join(out) + "\n")]
    corp = ["# Conhecimento · projetos corporativos", "",
            "> Projetos internos autorizados. Visão separada: não compartilhe fora das identidades autorizadas. Conteúdo "
            "permanece nos registros de cada projeto.", "",
            "| Data | Projeto | Tipo | Registro |", "| --- | --- | --- | --- |", *_project_lines(store, inner, 80), "",
            "## Changelogs", "", *_changelogs(inner), "", "[[02-Conhecimento/INDEX|Conhecimento geral]]"]
    changed.append(_write(store, CORPORATE_FILE, "\n".join(corp) + "\n"))
    for legacy in LEGACY_FILES:  # endereços anteriores (raiz do cofre): visões geradas, recriáveis a qualquer momento
        old = store.at(legacy)
        if old.is_file():
            old.unlink()
            changed.append(f"removido {legacy}")
    return changed


def _skill_files():
    home = Path.home()
    seen = {}
    for client, root in (("claude", home / ".claude" / "skills"), ("codex", home / ".agents" / "skills")):
        if not root.is_dir():
            continue
        for item in sorted(root.iterdir()):
            file = item / "SKILL.md"
            try:
                text = file.read_text(encoding="utf-8-sig")
            except OSError:
                continue
            head = text.split("\n---", 1)[0] if text.startswith("---") else ""
            m = re.search(r"^name:\s*(.+)$", head, re.M)
            d = re.search(r"^description:\s*(.+?)(?=^\w[\w-]*:|\Z)", head, re.M | re.S)
            v = re.search(r"^\s*version:\s*[\"']?([\w.\-]+)", head, re.M)
            name = (m.group(1).strip().strip("\"'") if m else item.name)
            desc = re.sub(r"\s+", " ", (d.group(1) if d else "")).strip().strip("\"'>|- ")
            entry = seen.setdefault(name, {"name": name, "description": desc, "version": v.group(1) if v else "", "clients": set()})
            entry["clients"].add(client)
    return sorted(seen.values(), key=lambda e: e["name"])


def catalog_skills(hub):
    """Catálogo compacto de skills instaladas (nome, finalidade, clientes). Sem copiar o conteúdo das skills."""
    from history import _write
    store = hub.canonical
    internal = [p for p in store.projects(True) if p["classification"] not in SHAREABLE]
    names = {w for p in internal for w in (p["id"], p["name"], *[t for t in p["name"].split()[:1] if t.isupper() and len(t) >= 4])}
    words = re.compile("|".join(re.escape(w) for w in names) or "(?!)", re.I)
    exp = {}
    for _, meta, title, _ in _notes(store):
        if meta.get("skill"):
            exp.setdefault(meta["skill"], []).append(title)
    out = ["# Catálogo de skills", "",
           "> Gerado por `memory conhecimento skills`. Lista nome, finalidade e clientes; o conteúdo das skills não é copiado. "
           "Uma skill instalada não é uma skill usada: o uso real aparece em `memory telemetria resumo`. Selecione por "
           "necessidade da tarefa e leia a skill só quando for aplicá-la.", "",
           "| Skill | Finalidade (início da descrição) | Clientes | Versão | Experiências |", "| --- | --- | --- | --- | --- |"]
    omitted = 0
    for e in _skill_files():
        if words.search(e["name"] + " " + e["description"]):
            omitted += 1
            continue
        desc = e["description"][:170] + ("…" if len(e["description"]) > 170 else "")
        slug = slugify(e["name"])
        links = " · ".join(f"[[{FOLDER}/Skills/{slugify(t)}\\|{t.replace('|', ' ')}]]" for t in exp.get(e["name"], exp.get(slug, [])))
        out.append(f"| `{e['name']}` | {desc.replace('|', ' ')} | {', '.join(sorted(e['clients']))} | {e['version'] or '—'} | {links or '—'} |")
    if omitted:
        out += ["", f"{omitted} skill(s) específica(s) de projeto interno omitida(s) deste catálogo compartilhável."]
    out += ["", "Limite: skills de plugins e as embutidas no cliente não ficam em disco e não aparecem aqui."]
    return _write(store, f"{FOLDER}/Skills/CATALOGO.md", "\n".join(out) + "\n")


def export_graph(hub):
    """Grafo de conhecimento para o futuro Nexus: `<local>/nexus/graph.json`, fora do cofre. Projetos internos entram
    só como nó anônimo (id e classificação), sem títulos e sem conteúdo."""
    store = hub.canonical
    nodes, edges = {}, []
    notes = _notes(store)
    for p in store.projects(True):
        if p.get("archived"):
            continue
        open_ = p["classification"] in SHAREABLE
        nodes[f"projeto:{p['id']}"] = {"id": f"projeto:{p['id']}", "type": "project", "title": p["name"] if open_ else p["id"],
                                       "classification": p["classification"]}
    for source, meta, title, body in notes:
        key = source.removesuffix(".md")
        nodes[key] = {"id": key, "type": meta.get("category"), "title": title, "state": meta.get("state"),
                      "difficulty": meta.get("difficulty") or None, "tags": meta.get("tags") or [], "tech": meta.get("tech") or [],
                      "updated": str(meta.get("updated", ""))[:10]}
        if meta.get("project") and f"projeto:{meta['project']}" in nodes:
            edges.append({"from": key, "to": f"projeto:{meta['project']}", "type": "origem"})
        edges += [{"from": key, "to": f"projeto:{pid}", "type": "aplicado-em"} for pid in meta.get("applied_in") or []
                  if f"projeto:{pid}" in nodes]
        edges += [{"from": key, "to": t.strip(), "type": "link"} for t in dict.fromkeys(WIKILINK.findall(body))
                  if t.strip().startswith(FOLDER + "/")]
    edges = [e for e in edges if e["to"] in nodes]
    data = json.dumps({"generated": now(), "schema": 1, "nodes": list(nodes.values()), "edges": edges},
                      ensure_ascii=False, indent=1).encode()
    target = safe(store.local, "nexus", "graph.json")
    old = target.read_bytes() if target.is_file() else None
    if old and json.loads(old).get("nodes") == json.loads(data)["nodes"] and json.loads(old).get("edges") == json.loads(data)["edges"]:
        return {"file": str(target), "nodes": len(nodes), "edges": len(edges), "updated": False}
    atomic(target, data)
    return {"file": str(target), "nodes": len(nodes), "edges": len(edges), "updated": True}


def refresh(hub):
    return {"indices": index_views(hub), "catalogo_skills": catalog_skills(hub), "grafo": export_graph(hub),
            "validacao": validate(hub)}
