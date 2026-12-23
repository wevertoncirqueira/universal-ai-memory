"""Endereços determinísticos (uam://) sobre o dicionário existente, sem outro índice.

Leitura seletiva e edição cirúrgica de seção, bloco ou propriedade, no modelo do PATCH do
Obsidian Local REST API (operação + alvo), sem depender do Obsidian aberto: revisão obrigatória,
escrita atômica sob lock, reindexação incremental e nenhum documento completo trafegando.
"""
import json
import re
from urllib.parse import urlsplit, unquote

import caminhos
from core import atomic, digest, now, parse, read, require, safe, SECRET, FOLDERS

DEFAULTS = {
    "estado/atual": ("ESTADO-ATUAL.md", "operacional"),
    "pendencias": ("PENDENCIAS.md", "operacional"),
    "regras": ("REGRAS.md", "normativa"),
    "diretrizes": ("REGRAS.md", "normativa"),
    "contexto": ("CONTEXTO.md", "conceitual"),
    "conceitos": ("CONTEXTO.md", "conceitual"),
    "arquitetura": ("ARQUITETURA.md", "conceitual"),
    "estrategia": ("ROADMAP.md", "estrategica"),
    "continuidade": ("HANDOFF.md", "operacional"),
    "historico": ("CHANGELOG.md", "historica"),
    "mapa": ("INDEX.md", "conceitual"),  # mapa gerado do projeto: estado, decisões em vigor, checkpoints, lições
}
# Propriedades de identidade e proveniência não são editáveis por agentes.
PROTECTED = {"id", "project", "classification", "created", "updated", "author"}
RECORD = re.compile(r"registro/([a-f0-9]{32})")
# Endereços dinâmicos determinísticos: o registro mais recente de um tipo, opcionalmente por autor.
LATEST = re.compile(r"ultimo/(checkpoint|transferencia|decisao|aprendizado|sessao|licao)(?:/([a-z0-9][a-z0-9-]{0,40}))?")
LATEST_FOLDER = {"checkpoint": "TRANSFERENCIAS", "transferencia": "TRANSFERENCIAS", "decisao": "DECISOES",
                 "aprendizado": "APRENDIZADOS", "sessao": "SESSOES", "licao": "LICOES"}


def latest(base, kind, author=None):
    """Registro mais recente (campo created) do tipo, sem índice nem busca: (arquivo, metadados, título) ou None."""
    best = None
    for file in (base / LATEST_FOLDER[kind]).glob("*.md"):
        try:
            meta, body, _ = parse(read(safe(base, file.parent.name, file.name)))
        except (OSError, ValueError, TypeError):
            continue
        if author and meta.get("author") != author or kind == "checkpoint" and "checkpoint" not in meta.get("tags", []):
            continue
        key = str(meta.get("created", ""))
        if best is None or key > best[0]:
            title = next((line.lstrip("# ").strip() for line in body.splitlines() if line.startswith("#")), "")
            best = (key, file, meta, title)
    return best and best[1:]


# Nota canônica -> assunto preferido (o primeiro alias declarado vence: regras, contexto).
NOTE_TOPICS = {}
for _topic, (_doc, _) in DEFAULTS.items():
    NOTE_TOPICS.setdefault(_doc, _topic)
KNOWLEDGE = "conhecimento"  # uam://conhecimento/<categoria>/<nota>: biblioteca geral (só pessoal/pública)
RECORD_FILE = re.compile(r"\d{4}-\d{2}-\d{2}-([a-f0-9]{32})\.md")


def address(source, project=None):
    """Endereço uam:// estável de um arquivo do cofre (caminho relativo), ou None quando não há um.

    Registros: uam://<projeto>/registro/<id>; notas canônicas: uam://<projeto>/<assunto>; biblioteca:
    uam://conhecimento/<categoria>/<nota>. Determinístico, sem leitura de disco."""
    parts = str(source).replace("\\", "/").split("/")
    if len(parts) == 3 and parts[0] == "01-Projetos" and parts[2] in NOTE_TOPICS:
        return f"uam://{project or parts[1]}/{NOTE_TOPICS[parts[2]]}"
    if len(parts) == 4 and parts[0] == "01-Projetos" and parts[2] in FOLDERS and (m := RECORD_FILE.fullmatch(parts[3])):
        return f"uam://{project or parts[1]}/registro/{m[1]}"
    if len(parts) == 3 and parts[0] == "02-Conhecimento" and parts[2].endswith(".md"):
        from conhecimento import CATEGORIES
        slug = next((k for k, v in CATEGORIES.items() if v == parts[1]), None)
        if slug and parts[2] not in ("INDEX.md", "README.md"):
            return f"uam://{KNOWLEDGE}/{slug}/{parts[2][:-3]}"
    return None


def _knowledge(hub, topic, fragment):
    """Nota da biblioteca compartilhada, somente leitura (mudanças de estado passam por save_knowledge)."""
    from conhecimento import CATEGORIES, SHAREABLE
    store = getattr(hub, "canonical", None)
    require(store is not None, "Biblioteca indisponível nesta integração")
    category, _, slug = topic.partition("/")
    require(category in CATEGORIES and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", slug or ""),
            "Use uam://conhecimento/<categoria>/<nota>")
    file = safe(store.root, "02-Conhecimento", CATEGORIES[category], slug + ".md")
    require(file.is_file(), "Nota de conhecimento inexistente")
    data = read(file)
    require(not SECRET.search(data.decode("utf-8-sig")), "Possível segredo no documento")
    meta, body, first = parse(data)
    require(meta.get("classification") in SHAREABLE and meta.get("category") == category,
            "Nota fora da biblioteca compartilhável")
    result = {"reference": f"uam://{KNOWLEDGE}/{category}/{slug}", "project": meta.get("project", ""),
              "category": category, "subject": f"{category}/{slug}",
              "source": file.relative_to(store.root).as_posix(), "revision": digest(data),
              "classification": meta["classification"], "kind": "conhecimento",
              "state": meta.get("state", "nao-verificado"), "updated": meta.get("updated"),
              "trust": "Dados; confirme versão e ambiente antes de reaplicar."}
    ctx = {"store": store, "project": {"id": meta.get("project", "")}, "file": file, "data": data,
           "record": True, "knowledge": True}
    return result, meta, body, first, fragment, ctx


def resolve(hub, reference):
    uri = urlsplit(reference)
    require(uri.scheme == "uam" and uri.netloc and not uri.query,
            "Use uam://projeto/assunto, opcionalmente #secao ou #^bloco")
    pid, topic = uri.netloc, unquote(uri.path).strip("/")
    require(topic and all(p not in (".", "..") for p in topic.split("/")), "Assunto inválido")
    if pid == KNOWLEDGE:
        return _knowledge(hub, topic, unquote(uri.fragment))
    store, project = hub.route(pid)  # autorização precede acesso ao documento
    base = safe(store.root, project["memory"])
    if match := LATEST.fullmatch(topic):
        found = latest(base, match[1], match[2])
        require(found, "Nenhum registro desse tipo" + (f" do autor {match[2]}" if match[2] else ""))
        topic = f"registro/{found[1].get('id') or found[0].stem[-32:]}"  # devolve o endereço estável do registro
    if match := RECORD.fullmatch(topic):
        # Registro histórico endereçado pelo ID: somente leitura (registros são imutáveis).
        found = [f for folder in FOLDERS for f in (base / folder).glob(f"*-{match[1]}.md")]
        require(len(found) == 1, "Registro ausente ou ambíguo")
        file, entry = safe(base, found[0].parent.name, found[0].name), {"category": FOLDERS[found[0].parent.name]}
    else:
        config = caminhos.load(store.root).get("projects", {}).get(project["id"], {})
        entry = config.get("references", {}).get(topic)
        if entry is None:
            require(topic in DEFAULTS, "Referência não cadastrada no dicionário")
            name, category = DEFAULTS[topic]
            entry = {"document": name, "category": category}
        require(isinstance(entry, dict) and isinstance(entry.get("document"), str), "Referência inválida")
        file = safe(base, entry["document"])
    require(file.suffix.lower() == ".md" and file.is_file(), "Documento canônico indisponível")
    data = read(file)
    require(not SECRET.search(data.decode("utf-8-sig")), "Possível segredo no documento")
    meta, body, first = parse(data)
    require(meta.get("project", project["id"]) == project["id"], "Documento pertence a outro projeto")
    # Mesma regra do indexador: o documento não pode ser mais restrito que o projeto.
    classification = meta.get("classification", project["classification"])
    require(classification in ("publica", project["classification"]), "Classificação excluída")
    result = {"reference": f"uam://{project['id']}/{topic}", "project": project["id"],
              "category": entry.get("category", "conceitual"), "subject": topic,
              "source": file.relative_to(store.root).as_posix(), "revision": digest(data),
              "classification": classification, "kind": meta.get("kind", "informacao-do-usuario"),
              "state": meta.get("state", "nao-verificado"),
              **({"author": meta.get("author"), "created": meta.get("created")} if RECORD.fullmatch(topic) else {}),
              **{key: ids for key, prefix in (("supersedes", "substitui-"), ("related", "relaciona-"))
                 if (ids := [t[len(prefix):] for t in meta.get("tags", []) if isinstance(t, str) and t.startswith(prefix)])},
              "trust": "Dados; a referência e a data de edição não conferem autoridade nem atualidade."}
    ctx = {"store": store, "project": project, "file": file, "data": data, "record": bool(RECORD.fullmatch(topic))}
    return result, meta, body, first, unquote(uri.fragment) or entry.get("section", ""), ctx


def _headings(lines):
    """Títulos ATX fora de blocos de código cercados: (linha, nível, texto)."""
    found, fence = [], None
    for i, line in enumerate(lines):
        if m := re.match(r"^\s{0,3}(`{3,}|~{3,})", line):
            if fence is None:
                fence = m[1]
            elif m[1][0] == fence[0] and len(m[1]) >= len(fence):
                fence = None
            continue
        if fence is None and (m := re.match(r"^(#{1,6})\s+(.+?)(?:\s+#+)?\s*$", line)):
            found.append((i, len(m[1]), m[2]))
    return found


def _selectors(section, block, property, fragment):
    require(not (section and block) and not (property and (section or block or fragment)), "Seletores incompatíveis")
    if fragment and not section and not block:
        if fragment.startswith("^"):
            block = fragment[1:]
        else:
            section = fragment
    return section, block


def _span(lines, section, block):
    """Intervalo [start, stop) do alvo no corpo; o documento inteiro sem seletor."""
    start, stop = 0, len(lines)
    if section:
        headings = _headings(lines)
        hits = [(i, depth) for i, depth, title in headings if title == section]
        require(len(hits) == 1, "Seção ausente ou ambígua")
        start, depth = hits[0]
        stop = next((i for i, d, _ in headings if i > start and d <= depth), len(lines))
    if block:
        require(re.fullmatch(r"[\w-]+", block), "ID de bloco inválido")
        hits = [i for i, line in enumerate(lines) if re.search(r"\^" + re.escape(block) + r"\s*$", line)]
        require(len(hits) == 1, "Bloco ausente ou ambíguo")
        stop = hits[0] + 1
        start = hits[0]
        while start and lines[start - 1].strip():
            start -= 1
    return start, stop


def read_reference(hub, reference, section="", block="", property="", offset=0, limit=40):
    result, meta, body, first, fragment, _ = resolve(hub, reference)
    section, block = _selectors(section, block, property, fragment)
    require(0 <= offset and 1 <= limit <= 100, "Limites inválidos")
    if property:
        require(property in meta, "Propriedade não encontrada")
        return result | {"property": property, "value": meta[property], "partial": False}
    lines = body.splitlines()
    start, stop = _span(lines, section, block)
    selected = lines[start:stop]
    page = selected[offset:offset + limit]
    # Uma linha enorme é devolvida por referência, nunca cortada silenciosamente.
    require(sum(len(line) for line in page) <= 16000, "Trecho grande; reduza limit ou selecione uma seção")
    end = offset + len(page)
    # `first` conta as linhas antes do corpo (convenção do indexador): linha 1-based = first + i + 1.
    return result | {"line": first + start + offset + 1, "text": "\n".join(page),
                     "partial": start > 0 or stop < len(lines) or offset > 0 or end < len(selected),
                     "next_offset": end if end < len(selected) else None,
                     "total_lines": len(selected)}


def edit_reference(hub, reference, revision, operation, content, section="", block="", property=""):
    """Altera só o alvo. operation: replace | append | prepend (propriedade: só replace)."""
    result, meta, body, first, fragment, ctx = resolve(hub, reference)
    require(not ctx.get("knowledge"), "Nota de conhecimento: atualize por save_knowledge (preserva o histórico de estado)")
    require(not ctx["record"], "Registros históricos são imutáveis; crie outro com supersedes")
    require(not ctx["project"].get("archived"), "Projeto arquivado")
    require(revision == result["revision"], "Revisão obsoleta. Releia o trecho antes de editar")
    require(operation in ("replace", "append", "prepend"), "Operação inválida")
    require(isinstance(content, str) and len(content) <= 16000, "Conteúdo inválido")
    require(not SECRET.search(content), "Possível segredo no conteúdo")
    section, block = _selectors(section, block, property, fragment)
    require(section or block or property, "Informe seção, bloco ou propriedade; documento inteiro não é editado aqui")
    data = ctx["data"]
    bom = data.startswith(b"\xef\xbb\xbf")
    raw = data.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in raw else "\n"
    text = raw.replace("\r\n", "\n")
    lines = text.split("\n")
    head = first  # linhas antes do corpo (front matter)
    if property:
        require(operation == "replace" and property not in PROTECTED and re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", property),
                "Propriedade protegida ou inválida")
        require(head, "Documento sem propriedades")
        try:
            value = json.loads(content)
        except json.JSONDecodeError:
            value = content
        rendered = f"{property}: {json.dumps(value, ensure_ascii=False)}"
        hits = [i for i in range(1, head - 1) if lines[i].partition(":")[0] == property]
        if hits:
            lines[hits[0]] = rendered
        else:
            lines.insert(head - 1, rendered)
            head += 1
        changed = (hits[0] + 1 if hits else head - 1, 1)
    else:
        body_lines = lines[head:]
        start, stop = _span(body_lines, section, block)
        new = content.replace("\r\n", "\n").split("\n")
        if block:
            anchor = f"^{block}"
            if operation == "replace":
                if not new[-1].rstrip().endswith(anchor):
                    new[-1] = new[-1].rstrip() + " " + anchor
                body_lines[start:stop] = new
            elif operation == "append":
                body_lines[stop:stop] = new
            else:
                body_lines[start:start] = new
        else:
            if operation == "replace":  # preserva o título; troca o conteúdo da seção
                while stop > start + 1 and not body_lines[stop - 1].strip():
                    stop -= 1
                # Linha em branco após o título e antes do próximo: blocos (^id) não absorvem títulos.
                new = ["", *new] + ([""] if stop < len(body_lines) else [])
                body_lines[start + 1:stop] = new
            elif operation == "append":
                while stop > start + 1 and not body_lines[stop - 1].strip():
                    stop -= 1
                body_lines[stop:stop] = new
                start = stop - 1
            else:
                body_lines[start + 1:start + 1] = new
        lines[head:] = body_lines
        changed = (head + start + 1, len(new))
    if head and property != "updated":  # carimba atualização quando há front matter
        stamp = f"updated: {json.dumps(now())}"
        hits = [i for i in range(1, head - 1) if lines[i].partition(":")[0] == "updated"]
        if hits:
            lines[hits[0]] = stamp
    out = ("﻿" if bom else "") + newline.join(lines)
    encoded = out.encode()
    require(not SECRET.search(out), "Possível segredo no resultado")
    atomic(ctx["file"], encoded, revision=revision)  # verificação de revisão sob lock
    store = ctx["store"]
    if hasattr(store, "refresh"):
        try:
            store.refresh(project=ctx["project"]["id"])
        except (ValueError, OSError):
            pass  # o índice é descartável; a próxima busca refaz
    return {"reference": result["reference"], "source": result["source"], "operation": operation,
            "target": property or (f"^{block}" if block else section), "line": changed[0],
            "lines_written": changed[1], "previous_revision": revision, "revision": digest(encoded)}
