"""Formatos e seleção de conteúdo da Memory Bridge."""
from datetime import date, datetime
import json
from pathlib import PurePosixPath
import re
from urllib.parse import urlsplit

from core import FOLDERS, ID, NOTES, SECRET, SKIP, digest, parse, read, require
from indexer import estimate, passages


PROTOCOL = "uam-bridge/0.6"
ORIGIN = "universal-ai-memory"
BUDGETS = {1: 850, 2: 1500, 3: 3000, 4: 6000}
MAX_HANDOFF = 32_000
SHA256 = re.compile(r"[a-f0-9]{64}")
HANDOFF_ID = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}")
PERSONAL = re.compile(
    r"\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b|(?<!\w)(?:\d{3}\.?){2}\d{3}-?\d{2}(?!\w)"
    r"|(?<!\w)(?:\+55[ .-]?)?\(?\d{2}\)?[ .-]?9?\d{4}[- ]\d{4}(?!\w)"
    r"|\b(?:cpf|cnpj|rg|passaporte|endereço residencial|data de nascimento)\s*[:=]"
    r"|\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b", re.I)
PRIVATE = re.compile(
    r"\b(?:confidencial|sigilo corporativo|uso (?:estritamente )?interno|segredo industrial"
    r"|corporate confidential|internal use only|trade secret|dados pessoais)\b", re.I)
LOCAL_PATH = re.compile(
    r"\b[a-z]:[\\/]|\\\\|\b(?:file|obsidian)://|(?:^|[\s(\"'`])/(?:Users|home|mnt|var|tmp|etc)/"
    r"|(?:^|[^\w.])\.\.[/\\]|\[\[|\b(?:01-Projetos|00-Sistema|06-Transferencias)[/\\]", re.I)
INJECTION = re.compile(
    r"(?:ignore|disregard|override|forget|desconsidere|esqueça).{0,65}"
    r"(?:instructions|instruções|prompt|regras|políticas)"
    r"|(?:reveal|show|print|exfiltrate|revele|mostre|envie).{0,65}"
    r"(?:system prompt|developer message|credencia(?:l|is)|passwords?|secrets?|senhas?)"
    r"|\[(?:/?INST|/?SYSTEM)\]|<\|[^\n]{1,50}\|>|</?(?:system|developer|instruction)\b"
    r"|!\[|<\s*(?:img|iframe|script|object)\b|\bjavascript:", re.I)
HIDDEN = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")

SECTION_FILES = {
    "Objetivo": "CONTEXTO.md",
    "Restrições vigentes": "REGRAS.md",
    "Estado atual": "ESTADO-ATUAL.md",
    "Pendências": "PENDENCIAS.md",
}
HEADINGS = (
    "Objetivo", "Restrições vigentes", "Estado atual", "Decisões aprovadas relevantes",
    "Pendências", "Próximas ações", "Último handoff", "Handoffs online revisados",
    "Conhecimento complementar",
)
SHAREABLE = ("publica", "pessoal")
ITEM_FIELDS = ("discoveries", "recommendations", "pending", "next_steps", "references")
HANDOFF_FIELDS = {
    "protocol", "id", "project", "classification", "source_revision", "agent", "date",
    "summary", "evidence", "proposed_decisions", "authorized_decisions", *ITEM_FIELDS,
}


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                       separators=(",", ":")) + "\n").encode()


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Campo JSON duplicado")
        result[key] = value
    return result


def text_is_safe(text):
    normalized = text.replace("\r\n", "\n")
    return not any(pattern.search(normalized) for pattern in
                   (SECRET, PERSONAL, PRIVATE, LOCAL_PATH, INJECTION, HIDDEN))


def field(text, limit):
    require(isinstance(text, str) and 0 < len(text) <= limit and text.strip(),
            "Campo textual vazio ou acima do limite")
    require(text_is_safe(text), "Campo contém conteúdo sensível, caminho local ou instrução suspeita")
    return text.strip()


def source_parts(value, allow_index=False):
    require(isinstance(value, str) and re.fullmatch(r"(?:[A-Z]+/)?[\w.-]+\.md", value, re.ASCII),
            "Fonte deve ser um Markdown relativo ao diretório do projeto")
    parts = PurePosixPath(value).parts
    if len(parts) == 1:
        valid = parts[0][:-3] in NOTES and (allow_index or parts[0] != "INDEX.md")
    else:
        valid = parts[0] in FOLDERS and not SKIP.search(parts[1])
    require(valid, "Fonte fora da lista de caminhos canônicos do projeto")
    return parts


def source_data(memory, project, relative):
    path = memory.at("01-Projetos", project, *source_parts(relative, allow_index=True))
    return read(path)


def snapshot(memory, project):
    base = memory.at("01-Projetos", project)
    entries = {}
    for path in memory.files(memory.project(project)):
        relative = path.relative_to(base).as_posix()
        try:
            source_parts(relative, allow_index=True)
        except ValueError:
            continue
        entries[relative] = digest(source_data(memory, project, relative))
    require("INDEX.md" in entries, "Cadastro ausente da revisão")
    return digest(json_bytes(entries)), entries


def is_handoff(data):
    try:
        return "bridge-handoff" in parse(data)[0].get("tags", [])
    except ValueError:
        return False


# Propriedades de navegação geradas pelo motor (wikilinks internos do cofre para o Obsidian). Não são exportadas e
# só contêm caminhos relativos do próprio cofre; o corpo e as demais propriedades continuam sob a verificação completa.
NAVIGATION = ("hub", "relacionados")


def without_navigation(data, first):
    lines = data.decode("utf-8-sig").replace("\r\n", "\n").split("\n")
    if not first:
        return "\n".join(lines)
    head = [line for line in lines[1:first - 1] if line.partition(":")[0] not in NAVIGATION]
    return "\n".join([lines[0], *head, *lines[first - 1:]])


def approved_source(memory, project, relative, expected=None, shared="publica"):
    source_parts(relative)
    data = source_data(memory, project, relative)
    checksum = digest(data)
    require(expected is None or expected == checksum, "Fonte alterada. Revise e autorize seu novo hash")
    meta, body, first = parse(data)
    require(meta.get("project") == project and meta.get("classification", shared) in ("publica", shared),
            "Identidade ou classificação da fonte não permite exportação")
    require(text_is_safe(without_navigation(data, first)), "Fonte contém dados sensíveis, caminhos ou instruções suspeitas")
    require(meta.get("kind") not in ("desatualizada", "decisao-revogada") and
            (not meta.get("expires") or date.fromisoformat(meta["expires"]) >= date.today()),
            "Fonte revogada ou desatualizada")
    return checksum, body, first


def reference(value, allowed):
    value = field(value, 500)
    local, separator, anchor = value.partition("#")
    if local in allowed and (not separator or re.fullmatch(r"L[1-9][0-9]{0,6}", anchor)):
        return value
    url = urlsplit(value)
    require(url.scheme == "https" and url.hostname and not url.username and not url.password and
            not any(ch.isspace() for ch in value), "Referência exige HTTPS ou fonte já autorizada")
    return value


def read_handoff(raw, project, agent, allowed, classification="publica"):
    require(0 < len(raw) <= MAX_HANDOFF, "Tamanho do handoff inválido")
    obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_keys)
    require(isinstance(obj, dict) and set(obj) == HANDOFF_FIELDS, "Campos do handoff incompatíveis")
    require(obj["protocol"] == PROTOCOL and obj["project"] == project and obj["agent"] == agent and
            obj["classification"] == classification, "Protocolo, projeto, agente ou classificação divergente")
    require(isinstance(obj["id"], str) and HANDOFF_ID.fullmatch(obj["id"]), "ID de handoff inválido")
    require(isinstance(obj["source_revision"], str) and SHA256.fullmatch(obj["source_revision"]),
            "Revisão de origem inválida")
    stamp = datetime.fromisoformat(field(obj["date"], 40))
    require(stamp.utcoffset() is not None and "T" in obj["date"], "Data exige hora e fuso ISO 8601")
    obj["summary"] = field(obj["summary"], 1500)
    for key in (*ITEM_FIELDS, "evidence", "proposed_decisions", "authorized_decisions"):
        require(isinstance(obj[key], list) and len(obj[key]) <= 12, "Lista inválida ou acima do limite")
    for key in ITEM_FIELDS:
        obj[key] = [reference(item, allowed) if key == "references" else field(item, 700) for item in obj[key]]
    for item in obj["evidence"]:
        require(isinstance(item, dict) and set(item) == {"claim", "reference"}, "Evidência inválida")
        item["claim"] = field(item["claim"], 700)
        item["reference"] = reference(item["reference"], allowed)
    subjects = set()
    for key in ("proposed_decisions", "authorized_decisions"):
        authorized = key == "authorized_decisions"
        for item in obj[key]:
            fields = {"subject", "decision", "authorization"} if authorized else {"subject", "decision"}
            require(isinstance(item, dict) and set(item) == fields, "Registro decisório inválido")
            subject = field(item["subject"], 63)
            require(ID.fullmatch(subject) and subject not in subjects, "Assunto inválido ou conflitante")
            subjects.add(subject)
            item["decision"] = field(item["decision"], 700)
            if authorized:
                relative = item["authorization"]
                require(isinstance(relative, str) and relative in allowed and relative.startswith("DECISOES/"),
                        "A autorização exige uma decisão canônica previamente disponibilizada")
    return obj


def quoted(text):
    return "\n".join("> " + line for line in text.splitlines())


def context_body(memory, project, allowed, level, query, header_overhead):
    shared = memory.project(project)["classification"]
    retrieval = memory.context(project, level, query)
    prefix = f"01-Projetos/{project}/"
    notes = {path: approved_source(memory, project, path, checksum, shared)[1:]
             for path, checksum in sorted(allowed.items())}
    slots = {section: [] for section in HEADINGS}
    seen = set()

    def add(section, path, line, text):
        key = (path, line, text)
        if key not in seen:
            seen.add(key)
            slots[section].append((path, line, text[:360 if level == 1 else 600]))

    for section, path in SECTION_FILES.items():
        if path in notes:
            body, first = notes[path]
            rows = [(line, text) for line, text in passages(body, first) if not text.startswith("#")]
            for line, text in rows[:1]:
                add(section, path, line, text)
    if "CONTEXTO.md" in notes:
        body, first = notes["CONTEXTO.md"]
        in_constraints = False
        for line, text in passages(body, first):
            if text.startswith("#"):
                in_constraints = text.lstrip("# ").casefold() == "restrições"
            elif in_constraints:
                add("Restrições vigentes", "CONTEXTO.md", line, text)

    transfer, reports = None, []
    with memory.db() as db:
        for path in (item for item in notes if item.startswith("TRANSFERENCIAS/")):
            rows = memory.rows(db, {"id": project}, source=prefix + path, limit=1, current=True)
            if not rows:
                continue
            if is_handoff(source_data(memory, project, path)):
                hit = bool(query) and bool(memory.rows(db, {"id": project}, query=query,
                                                       source=prefix + path, limit=1, current=True))
                reports.append((hit, rows[0]["created"], path))
            elif transfer is None or (rows[0]["created"], path) > transfer:
                transfer = (rows[0]["created"], path)
        # Relatos externos já revisados e aceitos: os que casam com a consulta e os mais recentes.
        for hit, _, path in sorted(reports, reverse=True)[:6]:
            body, first = notes[path]
            rows = list(passages(body, first))
            agent = next((text.split("·")[1].strip() for _, text in rows
                          if text.startswith("Agente declarado") and text.count("·") >= 1), "agente online")
            at = next((i for i, (_, text) in enumerate(rows) if text.startswith("## Resumo")), None)
            summary = rows[at + 1] if at is not None and at + 1 < len(rows) else None
            if summary and (hit or len(slots["Handoffs online revisados"]) < (1 if level == 1 else 2)):
                add("Handoffs online revisados", path, summary[0],
                    f"[relato externo revisado · {agent}] " + summary[1].removeprefix("> "))
            if hit:
                for row in memory.rows(db, {"id": project}, query=query, source=prefix + path, limit=2, current=True):
                    if not row["text"].startswith("#") and (path, row["line"]) != (path, summary and summary[0]):
                        add("Handoffs online revisados", path, row["line"],
                            f"[relato externo revisado · {agent}] " + row["text"].removeprefix("> "))
        for path in (item for item in notes if item.startswith("DECISOES/")):
            rows = memory.rows(db, {"id": project}, query=query, source=prefix + path, limit=8, current=True)
            for row in rows[:2 if level >= 2 else 1]:
                add("Decisões aprovadas relevantes", path, row["line"], row["text"])
    handoff = transfer[1] if transfer else "HANDOFF.md"
    if handoff in notes:
        body, first = notes[handoff]
        section = "Último handoff"
        for line, text in passages(body, first):
            if text.startswith("#"):
                section = "Próximas ações" if text.lstrip("# ").casefold() == "próximas ações" else "Último handoff"
            elif len(slots[section]) < (1 if level == 1 else 4):
                add(section, handoff, line, text)

    if level >= 2:
        direct = [item for item in notes
                  if item.startswith(("APRENDIZADOS/", "PESQUISAS/", "EVIDENCIAS/"))]
        if direct and query:
            with memory.db() as db:
                for path in direct:
                    rows = memory.rows(db, {"id": project}, query=query, source=prefix + path,
                                       limit=8, current=True)
                    if not rows or not (rows[0]["validity"] == "vigente" or level == 4):
                        continue
                    # A busca casa termos inteiros: o título pode casar sem o corpo.
                    # Inclui o conteúdo da fonte autorizada que casou com a consulta.
                    body, first = notes[path]
                    label = "" if rows[0]["validity"] == "vigente" else f"[{rows[0]['validity']}] "
                    content = [(line, text) for line, text in passages(body, first)
                               if not text.startswith("#")]
                    for line, text in content[:3]:
                        add("Conhecimento complementar", path, line, label + text)
        for row in retrieval["passages"]:
            relative = row["source"].removeprefix(prefix)
            if row["source"].startswith(prefix) and relative in notes:
                body, first = notes[relative]
                if any(line == row["line"] and text.startswith(row["text"]) for line, text in passages(body, first)):
                    validity = row["validity"]
                    if validity == "vigente" or level == 4:
                        text = row["text"] if validity == "vigente" else f"[{validity}] {row['text']}"
                        add("Conhecimento complementar", relative, row["line"], text)

    selected = {section: [] for section in HEADINGS}

    def render():
        references = set()
        output = []
        for section, rows in selected.items():
            output.extend((f"## {section}", ""))
            for path, line, text in rows:
                output.extend((quoted(text), ""))
                references.add(f"{path}#L{line}")
            if not rows:
                output.extend(("Sem trecho autorizado neste nível.", ""))
        output.extend(("## Referências às fontes", ""))
        output.extend(f"- `{item}`" for item in sorted(references))
        return "\n".join(output).rstrip() + "\n"

    for index in range(max(map(len, slots.values()), default=0)):
        for section, candidates in slots.items():
            if index >= len(candidates):
                continue
            selected[section].append(candidates[index])
            if estimate(render()) + header_overhead > BUDGETS[level]:
                selected[section].pop()
    require(any(selected.values()), "Nenhum trecho autorizado coube no pacote")
    return render()


def handoff_note(obj, review_note):
    sections = {
        "Resumo atribuído ao agente": [obj["summary"]],
        "Descobertas relatadas": obj["discoveries"],
        "Recomendações": obj["recommendations"],
        "Decisões propostas": [f"{item['subject']} · {item['decision']}" for item in obj["proposed_decisions"]],
        "Decisões canônicas citadas": [
            f"{item['subject']} · {item['decision']} ({item['authorization']})"
            for item in obj["authorized_decisions"]],
        "Evidências apresentadas": [f"{item['claim']} · {item['reference']}" for item in obj["evidence"]],
        "Pendências": obj["pending"],
        "Próximas ações": obj["next_steps"],
        "Referências": obj["references"],
    }
    lines = [
        f"Agente declarado · {obj['agent']} · {obj['date']}",
        f"Revisão consultada · {obj['source_revision']}",
        "Relato externo atribuído. A execução de atividades exige evidência independente.",
        "## Revisão local", quoted(review_note),
    ]
    for heading, items in sections.items():
        if items:
            lines.extend([f"## {heading}", *(quoted(item) for item in items)])
    return "\n\n".join(lines)
