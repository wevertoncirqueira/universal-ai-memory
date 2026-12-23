"""Histórico evolutivo e atividade recente da Universal AI Memory.

Fonte canônica: as notas Markdown já existentes (checkpoints, decisões, aprendizados, sessões, handoffs) e as notas de
atividade automática criadas pelos hooks do cliente (`ATIVIDADE/`, fora do índice de recuperação para não poluir o
contexto). As visões são GERADAS a partir desses registros, nunca os reescrevem:

- `01-Projetos/<id>/HISTORICO.md`: histórico evolutivo do projeto (estado atual separado do histórico);
- `ATIVIDADE-RECENTE.md`: últimas alterações de projetos pessoais, públicos e do laboratório;
- `ATIVIDADE-RECENTE-CORPORATIVA.md`: o mesmo para projetos internos (visão separada: não mistura classes).

Os registros são fatos observados (arquivos alterados, agente, horário). Motivo, resultado de testes e pendências vêm do
checkpoint do agente, que a visão apenas referencia. Nada é inventado e nenhuma credencial é gravada.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from core import FOLDERS, SECRET, SKIP, atomic, checked, digest, indexable, now, parse, read, render, safe

SENSITIVE = re.compile(r"(^|[\\/])(\.env.*|.*\.(pem|key|pfx|p12|sqlite3?|db|log|bak|zip|7z|kdbx)|id_rsa.*|"
                       r"secrets?\..*|credentials?\..*)$", re.I)
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
CHECKPOINT_TOOL = "save_checkpoint"
CLI_WINDOW = 6 * 3600               # idade máxima de um checkpoint fora do MCP aceito no Stop
MIN_FILES, MIN_EDITS = 2, 4          # abaixo disso a sessão é considerada trivial: registra, mas não exige checkpoint
LABELS = {"DECISOES": "decisão", "APRENDIZADOS": "aprendizado", "SESSOES": "sessão", "TRANSFERENCIAS": "handoff",
          "ERROS": "erro", "EVIDENCIAS": "evidência", "PESQUISAS": "pesquisa", "ATIVIDADE": "atividade automática",
          "LICOES": "lição"}
TRAIL = {"geral": "03-Desenvolvedor/INDEX.md", "corporativo": "03-Desenvolvedor/INDEX-CORPORATIVO.md"}
LEVEL_LABELS = {"iniciante": "iniciante", "intermediario": "intermediário", "avancado": "avançado"}
PIPE = "\\|"                          # em tabelas do Obsidian o apelido do wikilink exige a barra escapada
GLOBAL_FILES = {"geral": "ATIVIDADE-RECENTE.md", "corporativo": "ATIVIDADE-RECENTE-CORPORATIVA.md"}


# -- registro automático (hooks) ------------------------------------------------------------------
def _state_file(mem, payload):
    session = payload.get("session_id")
    if not isinstance(session, str) or not session or len(session) > 200:
        return None
    return safe(mem.local, "logs", "activity", f"{mem.agent}-{digest(session.encode())[:24]}.json")


def _load(file):
    try:
        data = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _relevant(store, repo, raw):
    """Caminho relativo ao repositório do projeto, ou None se o arquivo não deve ser registrado: fora do repositório,
    memória do cofre (já registrada pelos próprios registros), nomes sensíveis."""
    try:
        path = Path(raw).resolve()
        rel = path.relative_to(Path(repo).resolve())
        vault = Path(store.root).resolve()
        if path.is_relative_to(vault) and not any(path.is_relative_to(vault / p) for p in
                                                  ("00-Sistema/motor", "00-Sistema/scripts", "05-Templates")):
            return None
    except (OSError, ValueError):
        return None
    text = rel.as_posix()
    return None if SENSITIVE.search(text) or SKIP.search(rel.name) or SECRET.search(text) else text


def observe(mem, store, meta, payload):
    """PostToolUse: acumula arquivos alterados e a marca do último checkpoint da sessão. Sem conteúdo de arquivos."""
    file = _state_file(mem, payload)
    tool = payload.get("tool_name")
    if file is None or not isinstance(tool, str):
        return
    state = _load(file)
    state.setdefault("project", meta["id"])
    if state["project"] != meta["id"]:          # mudança de projeto na mesma sessão: começa outro rastro
        state = {"project": meta["id"]}
    state.setdefault("started", now())
    state.setdefault("files", {})
    state.setdefault("seq", 0)
    state.setdefault("checkpoint_seq", 0)
    if tool in EDIT_TOOLS:
        target = (payload.get("tool_input") or {}).get("file_path") or (payload.get("tool_input") or {}).get("notebook_path")
        rel = _relevant(store, meta["repo"], target) if isinstance(target, str) else None
        if rel:
            state["files"][rel] = state["files"].get(rel, 0) + 1
            state["seq"] += 1
            state["last_edit_at"] = now()
    elif tool.endswith(CHECKPOINT_TOOL):
        state["checkpoint_seq"] = state["seq"]
        state["checkpoint_at"] = now()
    else:
        return
    atomic(file, json.dumps(state, ensure_ascii=True).encode())
    if tool.endswith(CHECKPOINT_TOOL):
        write_activity(mem, store, meta, state, payload)
        refresh(store)


def _offline_checkpoint(mem, store, meta, state, payload):
    """Stop: reconhece um checkpoint gravado fora do MCP desta sessão (CLI de contingência ou motor). Exige nota do
    mesmo projeto com tag checkpoint, autor igual ao agente da sessão (ou 'local', a identidade da CLI sem --agent),
    criada depois da última edição da sessão e há no máximo CLI_WINDOW segundos, e reivindicação exclusiva do seu hash
    (logs/activity/claims): o mesmo checkpoint nunca satisfaz duas sessões. Antigos ou alheios não satisfazem."""
    folder = store.at("01-Projetos", meta["id"], "TRANSFERENCIAS")
    best = None
    for file in folder.glob("*.md") if folder.is_dir() else ():
        try:
            data = read(file)
            m, _, _ = parse(data)
        except (OSError, ValueError):
            continue
        if "checkpoint" in m.get("tags", []) and m.get("project") == meta["id"]:
            best = max(best or ("",), (str(m.get("created", "")), str(m.get("author", "")), digest(data)))
    if not best or len(best) < 3:
        return False
    created, author, sha = best
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(created)).total_seconds()
    except (TypeError, ValueError):
        return False
    after = state.get("last_edit_at") or state.get("started") or ""
    if author not in (mem.agent, "local") or not 0 <= age <= CLI_WINDOW or not after or created < after:
        return False
    session = digest(str(payload.get("session_id")).encode())[:24]
    claim = safe(mem.local, "logs", "activity", "claims", f"{sha[:32]}.json")
    owner = _load(claim).get("session")
    if owner and owner != session:
        return False
    if not owner:
        try:
            atomic(claim, json.dumps({"session": session, "agent": mem.agent, "project": meta["id"],
                                      "at": now()}, ensure_ascii=True).encode(), new=True)
        except (OSError, ValueError):
            if _load(claim).get("session") != session:
                return False
    state["checkpoint_seq"] = state["seq"]
    state["checkpoint_at"] = now()
    state["checkpoint_sha"] = sha
    state["checkpoint_via"] = "fora-do-mcp"
    return True


def _latest_checkpoint(store, project):
    folder = store.at("01-Projetos", project, "TRANSFERENCIAS")
    best = None
    for file in folder.glob("*.md") if folder.is_dir() else ():
        try:
            m, _, _ = parse(read(file))
        except (OSError, ValueError):
            continue
        if "checkpoint" in m.get("tags", []) and m.get("project") == project:
            best = max(best or ("", ""), (m.get("created", ""), file.relative_to(store.root).as_posix()))
    return best


def write_activity(mem, store, meta, state, payload):
    """Cria ou atualiza (idempotente, uma nota por sessão) o registro automático de atividade. Retorna a fonte."""
    files = state.get("files") or {}
    if not files:
        return None
    session = payload.get("session_id")
    started = state.get("started") or now()
    pending = state["seq"] > state["checkpoint_seq"]
    top = sorted(files.items(), key=lambda kv: (-kv[1], kv[0]))[:20]
    lines = [f"- Agente · {mem.agent}", f"- Projeto · {meta['id']}", f"- Início da sessão (UTC) · {started[:19]}",
             f"- Arquivos alterados · {len(files)} ({sum(files.values())} edição(ões))"]
    lines += [f"  - `{name}` · {n}x" for name, n in top]
    if len(files) > len(top):
        lines.append(f"  - … e mais {len(files) - len(top)} arquivo(s)")
    latest = _latest_checkpoint(store, meta["id"])
    if state.get("checkpoint_seq") and latest:
        lines.append(f"- Checkpoint da sessão · [[{latest[1].removesuffix('.md')}]]")
    elif pending:
        lines.append("- Checkpoint da sessão · **não salvo** (motivo, testes e pendências não estão registrados)")
    lines.append("- Origem · hook PostToolUse do cliente (fatos observados; motivo e resultado constam do checkpoint)")
    title = f"Atividade automática ({mem.agent}): {len(files)} arquivo(s) alterado(s)"
    body = "\n".join(lines)
    try:
        body = checked(body, 6000)
    except ValueError:
        return None
    stamp = now()
    identifier = digest(f"{meta['id']}|{mem.agent}|{session}".encode())[:32]
    path = store.at(meta["memory"], "ATIVIDADE", f"{started[:10]}-{identifier}.md")
    fields = {"id": identifier, "project": meta["id"], "category": "episodica",
              "classification": meta["classification"], "kind": "fato-verificado", "author": mem.agent,
              "tags": ["atividade-automatica"], "subject": "", "source": "hook PostToolUse", "expires": "",
              "created": started, "updated": stamp}
    old = read(path) if path.is_file() else None
    if old is not None:
        prior, content, _ = parse(old)
        if content.strip() == f"# {title}\n\n{body}":
            return path.relative_to(store.root).as_posix()
        fields["created"] = prior.get("created", started)
    atomic(path, render(fields, title, body), revision=digest(old) if old is not None else None, new=old is None)
    return path.relative_to(store.root).as_posix()


def on_stop(mem, store, meta, payload, final=False):
    """Stop/SessionEnd/PreCompact: grava o registro da sessão e, no Stop do Claude, exige um checkpoint uma única vez
    quando há alterações relevantes sem checkpoint. Nunca bloqueia duas vezes (stop_hook_active) nem em sessão trivial."""
    file = _state_file(mem, payload)
    if file is None:
        return {}
    state = _load(file)
    if not state.get("files") or state.get("project") != meta["id"]:
        return {}
    before = digest(json.dumps(state, sort_keys=True).encode())
    source = write_activity(mem, store, meta, state, payload)
    if source:
        refresh(store)
    pending = state["seq"] > state["checkpoint_seq"]
    heavy = len(state["files"]) >= MIN_FILES or state["seq"] >= MIN_EDITS
    if pending and heavy and _offline_checkpoint(mem, store, meta, state, payload):
        pending = False
    if (mem.agent == "claude" and not final and pending and heavy and not state.get("blocked")
            and not payload.get("stop_hook_active")):
        state["blocked"] = True
        atomic(file, json.dumps(state, ensure_ascii=True).encode())
        return {"decision": "block", "reason": (
            f"Universal AI Memory: esta sessão alterou {len(state['files'])} arquivo(s) no projeto {meta['id']} sem "
            "checkpoint. Antes de encerrar, chame save_checkpoint (estado, alterações com o motivo, testes executados "
            "ou a informação de que nenhum rodou, pendências, próxima ação; commit em reference, se existir; learned, "
            "failed e changelog quando houver aprendizado ou mudança relevante). Se não "
            "for possível salvar, diga isso claramente ao usuário.")}
    if digest(json.dumps(state, sort_keys=True).encode()) != before:
        atomic(file, json.dumps(state, ensure_ascii=True).encode())
    return {}


# -- visões ---------------------------------------------------------------------------------------
def _cell(text):
    return re.sub(r"\s+", " ", re.sub(r"[|\[\]]", " ", str(text))).strip()[:140]


def collect(store, p, per_folder=120):
    """Eventos de um projeto lidos dos cabeçalhos das notas (nunca do corpo completo)."""
    events = []
    for folder in (*FOLDERS, "ATIVIDADE"):
        base = store.at(p["memory"], folder)
        if not base.is_dir():
            continue
        try:
            safe(store.at(p["memory"]), folder)
        except ValueError:
            continue
        for file in sorted(base.glob("*.md"))[-per_folder:]:
            try:
                meta, body, _ = parse(read(file))
            except (OSError, ValueError):
                continue
            title = next((line[2:].strip() for line in body.splitlines() if line.startswith("# ")), file.stem)
            kind = LABELS[folder]
            if folder == "TRANSFERENCIAS" and "checkpoint" in meta.get("tags", []):
                kind = "checkpoint"
            if meta.get("kind") == "decisao-revogada":
                kind = "decisão revogada"
            tags = meta.get("tags") if isinstance(meta.get("tags"), list) else []
            events.append({"time": str(meta.get("created") or ""), "type": kind, "agent": str(meta.get("author") or "—"),
                           "title": title, "link": file.relative_to(store.root).as_posix().removesuffix(".md"),
                           "subject": meta.get("subject") or "", "folder": folder, "id": str(meta.get("id") or ""),
                           "tags": [t for t in tags if isinstance(t, str)], "kind": meta.get("kind") or ""})
    events.sort(key=lambda e: (e["time"], e["link"]), reverse=True)
    return events


def _row(e, project=None):
    stamp = e["time"][:16].replace("T", " ")
    head = f"| {stamp} | " + (f"{project} | " if project else "")
    return head + f"{e['type']} | {_cell(e['agent'])} | {_cell(e['title'])} | [[{e['link']}{PIPE}abrir]] |"


def project_view(p, events):
    """Estado atual (links) separado do histórico evolutivo; decisões substituídas continuam listadas."""
    base = p["memory"]
    out = [f"# Histórico · {_cell(p['name'])}", "",
           "> Visão gerada a partir dos registros do projeto. Não edite: o histórico original fica nas notas citadas "
           "e nunca é reescrito.", "",
           "## Estado atual (como o projeto funciona hoje)", "",
           f"[[{base}/INDEX|Mapa do projeto]] · [[{base}/ESTADO-ATUAL|Estado]] · [[{base}/PENDENCIAS|Pendências]] · "
           f"[[{base}/CONTEXTO|Contexto]] · [[{base}/ARQUITETURA|Arquitetura]] · [[{base}/REGRAS|Regras]]", "",
           "## Histórico evolutivo (mais recente primeiro)", "",
           "| Data/hora (UTC) | Tipo | Agente | Resumo | Nota |", "| --- | --- | --- | --- | --- |"]
    out += [_row(e) for e in events[:150]]
    if len(events) > 150:
        out.append(f"\n_Mostrando 150 de {len(events)} registros; os demais seguem nas pastas do projeto._")
    if not events:
        out.append("| — | — | — | Nenhum registro ainda | — |")
    decisions = [e for e in events if e["folder"] == "DECISOES"]
    by_subject = {}
    for e in sorted(decisions, key=lambda x: x["time"]):
        if e["subject"]:
            by_subject.setdefault(e["subject"], []).append(e)
    superseded = [(sub, items) for sub, items in by_subject.items() if len(items) > 1]
    out += ["", "## Decisões substituídas (preservadas)", ""]
    if superseded:
        for sub, items in superseded:
            for old, new in zip(items, items[1:]):
                out.append(f"- `{sub}` · [[{old['link']}|{_cell(old['title'])}]] ({old['time'][:10]}) → substituída por "
                           f"[[{new['link']}|{_cell(new['title'])}]] ({new['time'][:10]})")
    else:
        out.append("Nenhuma decisão foi substituída até agora.")
    return "\n".join(out) + "\n"


def _link(e):
    return f"[[{e['link']}|{_cell(e['title'])}]]"


def _level(e):
    return next((LEVEL_LABELS[t] for t in e.get("tags", ()) if t in LEVEL_LABELS), "—")


def in_force(events):
    """Decisões em vigor: sem revogação, sem substituição declarada e, por assunto, só a mais recente."""
    superseded = {t[len("substitui-"):] for e in events for t in e.get("tags", ()) if t.startswith("substitui-")}
    latest, out = {}, []
    for e in sorted((e for e in events if e["folder"] == "DECISOES"), key=lambda x: x["time"], reverse=True):
        if e["kind"] in ("decisao-revogada", "desatualizada") or e["id"] in superseded:
            continue
        if e["subject"]:
            if e["subject"] in latest:
                continue
            latest[e["subject"]] = e
        out.append(e)
    return out


def project_map(p, events):
    """Corpo do INDEX do projeto: mapa navegável (o que vale agora, o que foi feito, o que se aprendeu)."""
    base, pid = p["memory"], p["id"]
    corporate = p["classification"] not in ("publica", "pessoal")
    trail = TRAIL["corporativo" if corporate else "geral"].removesuffix(".md")
    pick = lambda folder, n: [e for e in events if e["folder"] == folder][:n]
    checkpoints = [e for e in events if e["type"] == "checkpoint"]
    decisions = in_force(events)
    lessons = pick("LICOES", 20)
    out = [f"# {_cell(p['name'])}", "",
           "> [!info] Mapa do projeto · gerado a partir dos registros a cada checkpoint; não edite (o cadastro fica nas "
           "propriedades).",
           f"> Para IAs: `uam://{pid}/mapa`. Cada registro: `uam://{pid}/registro/<id>` (os 32 caracteres finais do "
           "nome do arquivo).", "",
           "## Agora", "",
           f"- [[{base}/ESTADO-ATUAL|Estado atual]] · [[{base}/PENDENCIAS|Pendências]] · [[{base}/REGRAS|Regras]]",
           f"- [[{base}/CONTEXTO|Contexto]] · [[{base}/ARQUITETURA|Arquitetura]] · [[{base}/ROADMAP|Roadmap]]"]
    if checkpoints:
        e = checkpoints[0]
        out.append(f"- Último checkpoint · {e['time'][:10]} · {_cell(e['agent'])} · {_link(e)}")
    out += ["", f"## Decisões em vigor ({len(decisions)})", ""]
    out += [f"- {e['time'][:10]} · {_link(e)}" for e in decisions[:25]] or ["Nenhuma decisão registrada."]
    if len(decisions) > 25:
        out.append(f"- … e mais {len(decisions) - 25} na [[{base}/HISTORICO|linha do tempo]]")
    out += ["", "## O que foi feito (últimos checkpoints)", ""]
    out += [f"- {e['time'][:10]} · {_cell(e['agent'])} · {_link(e)}" for e in checkpoints[:8]] or ["Nenhum checkpoint ainda."]
    out += ["", "## Aprendizados recentes", ""]
    out += [f"- {e['time'][:10]} · {_link(e)}" for e in pick("APRENDIZADOS", 6)] or ["Nenhum aprendizado ainda."]
    out += ["", "## Lições para o desenvolvedor", ""]
    out += [f"- {e['time'][:10]} · {_level(e)} · {_link(e)}" for e in lessons] or [
        f"Nenhuma lição ainda. As próximas aparecem aqui e na [[{trail}|Trilha do desenvolvedor]]."]
    out += ["", "## Histórico completo", "",
            f"[[{base}/HISTORICO|Linha do tempo]] · [[{base}/CHANGELOG|Changelog]] · [[{trail}|Trilha do desenvolvedor]]"]
    return "\n".join(out) + "\n"


FRONT = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n", re.S)


def write_map(store, p, events):
    """Troca só o corpo do INDEX; as propriedades (cadastro, autorização, aliases) ficam byte a byte iguais."""
    target = store.at(p["memory"], "INDEX.md")
    if not target.is_file():
        return False
    old = read(target)
    raw = old.decode("utf-8-sig")
    head = FRONT.match(raw)
    if not head:
        return False
    data = (("﻿" if old.startswith(b"\xef\xbb\xbf") else "") + head.group(0) + project_map(p, events)).encode()
    if data == old:
        return False
    parse(data)  # recusa antes de gravar se o resultado não for um cadastro legível
    atomic(target, data, revision=digest(old))
    return True


def trail_view(key, lessons, glossary=()):
    corporate = key == "corporativo"
    other = TRAIL["geral" if corporate else "corporativo"].removesuffix(".md")
    out = ["# Trilha do desenvolvedor" + (" · corporativa" if corporate else ""), "",
           "> [!info] Para aprender junto: cada lição explica, em linguagem simples, o que foi feito, por que foi feito "
           "assim e os termos técnicos envolvidos.",
           "> Visão gerada a cada checkpoint; não edite. As lições ficam em `LICOES/` de cada projeto, com a mesma "
           "classificação dele. Endereço da mais recente: `uam://<projeto>/ultimo/licao`.", "",
           "## Como estudar", "",
           "1. Comece pelas lições de nível **iniciante**.",
           "2. Em cada lição, a propriedade *relacionados* leva à decisão ou ao checkpoint de origem (contexto completo).",
           "3. Termos técnicos: [[02-Conhecimento/INDEX|Conhecimento geral]] (glossário, métodos, procedimentos).",
           f"4. {'Lições dos projetos pessoais' if corporate else 'Lições dos projetos corporativos'}: [[{other}|outra trilha]].",
           "", "## Lições mais recentes", "", "| Data | Projeto | Nível | Lição |", "| --- | --- | --- | --- |"]
    out += [f"| {e['time'][:10]} | {_cell(name)} | {_level(e)} | [[{e['link']}{PIPE}{_cell(e['title'])}]] |"
            for _, name, e in lessons[:40]] or ["| — | — | — | Nenhuma lição ainda |"]
    groups = {}
    for _, name, e in lessons:
        groups.setdefault(name, []).append(e)
    if groups:
        out += ["", "## Por projeto", ""]
        for name, items in sorted(groups.items()):
            out += [f"### {_cell(name)}", ""] + [f"- {_level(e)} · {_link(e)}" for e in items] + [""]
    if glossary:
        out += ["", "## Glossário (termos explicados)", "", " · ".join(glossary)]
    out += ["", "[[README|Comece aqui]]"]
    return "\n".join(out) + "\n"


def _glossary(store):
    try:
        from conhecimento import _notes
        return [f"[[{s.removesuffix('.md')}|{_cell(t)}]]" for s, meta, t, _ in _notes(store)
                if meta.get("category") == "glossario" and meta.get("state") in ("validado", "parcialmente-validado")]
    except (OSError, ValueError, ImportError):
        return []


def global_view(title, note, rows):
    out = [f"# {title}", "", f"> {note}", "", "| Data/hora (UTC) | Projeto | Tipo | Agente | Resumo | Nota |",
           "| --- | --- | --- | --- | --- | --- |"]
    out += rows[:80] or ["| — | — | — | — | Nenhum registro | — |"]
    if len(rows) > 80:
        out.append(f"\n_Mostrando 80 de {len(rows)} registros recentes._")
    out += ["", "[[INDEX|Painel geral]]"]
    return "\n".join(out) + "\n"


def _write(store, relative, text):
    target = store.at(relative)
    data = text.encode()
    old = read(target) if target.is_file() else None
    if old is not None and digest(old) == digest(data):
        return False
    atomic(target, data, revision=digest(old) if old is not None else None, new=old is None)
    return True


def refresh(store):
    """Regenera as visões a partir dos registros. Só grava quando o conteúdo muda. Projetos internos entram apenas se
    autorizados (mesma regra do painel) e ficam em visão própria."""
    groups = {"geral": [], "corporativo": []}
    lessons = {"geral": [], "corporativo": []}
    changed = []
    for p in store.projects(True):
        if p.get("archived") or not indexable(p):
            continue
        events = collect(store, p)
        if _write(store, f"{p['memory']}/HISTORICO.md", project_view(p, events)):
            changed.append(f"{p['memory']}/HISTORICO.md")
        try:  # mapa do projeto: falha não impede as demais visões (o cadastro nunca é reescrito se ilegível)
            if write_map(store, p, events):
                changed.append(f"{p['memory']}/INDEX.md")
        except (OSError, ValueError):
            pass
        key = "geral" if p["classification"] in ("publica", "pessoal") else "corporativo"
        groups[key] += [(e["time"], _row(e, f"[[{p['memory']}/HISTORICO{PIPE}{_cell(p['name'])}]]")) for e in events[:25]]
        if not p.get("synthetic"):
            lessons[key] += [(e["time"], p["name"], e) for e in events if e["folder"] == "LICOES"]
    for key, rows in lessons.items():
        rows.sort(key=lambda r: r[0], reverse=True)
        if _write(store, TRAIL[key], trail_view(key, rows, _glossary(store) if key == "geral" else ())):
            changed.append(TRAIL[key])
    texts = {"geral": ("Atividade recente · pessoal, público e laboratório",
                       "Últimas alterações. Projetos corporativos: [[ATIVIDADE-RECENTE-CORPORATIVA|visão separada]]."),
             "corporativo": ("Atividade recente · corporativa",
                             "Projetos internos autorizados. Visão separada da pessoal: não compartilhe fora das "
                             "identidades autorizadas.")}
    for key, rows in groups.items():
        ordered = [r for _, r in sorted(rows, key=lambda x: x[0], reverse=True)]
        if _write(store, GLOBAL_FILES[key], global_view(*texts[key], ordered)):
            changed.append(GLOBAL_FILES[key])
    return {"updated": changed, "global": list(GLOBAL_FILES.values())}
