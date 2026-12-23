"""Telemetria operacional local da Universal AI Memory.

Coleta fatos já disponíveis nos hooks, no servidor MCP e no Scout e os grava em SQLite local (fora do cofre e do
OneDrive). Não chama modelos, não cria agentes e não registra prompts, respostas, conteúdo de arquivos ou comandos:
cada evento guarda apenas tipo, nome, projeto, agente, tamanho em bytes, duração e atributos escalares curtos.
Qualquer falha é silenciosa: o trabalho principal nunca depende da telemetria.

Tokens são ESTIMADOS (bytes UTF-8 / 3, mesma regra do restante do motor). Economias do RTK e do Headroom são
copiadas como relatório das próprias ferramentas e nunca somadas entre si nem atribuídas a uma tarefa.
"""
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone

from core import digest, now

FILE = "telemetry.sqlite3"
CONFIG = "telemetry.json"
DEFAULTS = {"enabled": True, "retention_days": 180, "external_every_hours": 6}
NAME = re.compile(r"[\w.:\-/]{1,80}")
SHAREABLE = ("pessoal", "publica")
RETRIEVAL = ("get_context", "search_memory", "get_decisions", "get_status", "audit_memory", "search_knowledge")
WRITES = {"save_checkpoint": "checkpoint", "save_decision": "learning", "save_learning": "learning",
          "save_session": "learning", "save_handoff": "learning", "save_knowledge": "learning",
          "update_status": "status"}
UNAVAILABLE = [
    "Tokens reais de cada tarefa: os clientes não os informam aos hooks; só há estimativa por bytes.",
    "Economia do RTK e do Headroom por tarefa: as ferramentas reportam totais globais; não há atribuição por projeto.",
    "Uso do RTK por comando: o hook de reescrita pertence ao RTK; só o relatório agregado dele está disponível.",
    "Codex e Antigravity: sem hook de ferramenta; só eventos de início/fim e chamadas ao MCP da memória.",
    "Skills do Codex e do Antigravity: sem evento de uso; a telemetria de skills cobre apenas o Claude Code.",
]


def config(local):
    try:
        raw = json.loads((Path(local) / CONFIG).read_text(encoding="utf-8"))
        raw = raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        raw = {}
    cfg = DEFAULTS | {k: v for k, v in raw.items() if k in DEFAULTS}
    cfg["retention_days"] = min(3650, max(7, int(cfg["retention_days"]) if isinstance(cfg["retention_days"], int) else 180))
    cfg["enabled"] = cfg["enabled"] is not False
    return cfg


def connect(local):
    local = Path(local)
    local.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(local / FILE, timeout=3)
    db.row_factory = sqlite3.Row
    # WAL: vários processos curtos (hooks e servidores MCP) gravam ao mesmo tempo sem bloquear as leituras do painel.
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, day TEXT NOT NULL, agent TEXT,
            project TEXT, run TEXT, kind TEXT NOT NULL, name TEXT NOT NULL, size INTEGER DEFAULT 0,
            ms INTEGER DEFAULT 0, status TEXT DEFAULT 'ok', detail TEXT);
        CREATE INDEX IF NOT EXISTS events_day ON events(day, kind);
        CREATE INDEX IF NOT EXISTS events_project ON events(project, day);
        CREATE TABLE IF NOT EXISTS external(ts TEXT NOT NULL, tool TEXT NOT NULL, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);""")
    return db


def run_id(payload):
    session = payload.get("session_id") if isinstance(payload, dict) else None
    return digest(session.encode())[:16] if isinstance(session, str) and session and len(session) <= 200 else None


def _prune(db, cfg):
    today = now()[:10]
    row = db.execute("SELECT value FROM meta WHERE key='pruned'").fetchone()
    if row and row["value"] == today:
        return
    cut = (datetime.now(timezone.utc) - timedelta(days=cfg["retention_days"])).date().isoformat()
    db.execute("DELETE FROM events WHERE day < ?", (cut,))
    db.execute("DELETE FROM external WHERE ts < ?", (cut,))
    db.execute("INSERT INTO meta VALUES('pruned', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (today,))


def record(hub, kind, name, project=None, run=None, size=0, ms=0, status="ok", **detail):
    """Grava um evento. Retorna True/False; nunca levanta exceção. `detail` aceita só escalares curtos."""
    try:
        cfg = config(hub.local)
        if not cfg["enabled"] or not isinstance(name, str):
            return False
        name = name if NAME.fullmatch(name) else "invalido"
        clean = {k: v for k, v in detail.items() if isinstance(v, (bool, int, float))
                 or isinstance(v, str) and NAME.fullmatch(v)}
        stamp = now()
        with closing(connect(hub.local)) as db, db:
            db.execute("INSERT INTO events(ts, day, agent, project, run, kind, name, size, ms, status, detail) "
                       "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (stamp, stamp[:10], getattr(hub, "agent", None), project, run, kind, name, int(size), int(ms),
                        status if isinstance(status, str) and NAME.fullmatch(status) else "ok",
                        json.dumps(clean, ensure_ascii=True) if clean else None))
            _prune(db, cfg)
        return True
    except Exception:  # noqa: BLE001 - monitorar nunca pode interromper o trabalho principal
        return False


def _size(value):
    try:
        return len(json.dumps(value, ensure_ascii=False, default=str).encode()) if value is not None else 0
    except (TypeError, ValueError):
        return 0


def observe_tool(hub, meta, payload):
    """PostToolUse (Claude): skills e ferramentas auxiliares usadas. Só nomes e tamanhos; nunca argumentos."""
    tool = payload.get("tool_name")
    if not isinstance(tool, str):
        return False
    given = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    if tool == "Skill":
        skill = given.get("skill")
        if not isinstance(skill, str):
            return False
        return record(hub, "skill", skill.lstrip("/"), meta["id"], run_id(payload), with_args=bool(given.get("args")))
    for prefix, kind in (("mcp__tokensave__", "tokensave"), ("mcp__headroom__", "headroom")):
        if tool.startswith(prefix):
            return record(hub, kind, tool[len(prefix):], meta["id"], run_id(payload), _size(payload.get("tool_response")))
    return False


def session_event(hub, meta, payload, name, size=0):
    source = payload.get("source") if isinstance(payload.get("source"), str) else None
    return record(hub, "session", name, meta["id"], run_id(payload), size, source=source)


def track(hub, name, args, result, ms, status="ok"):
    """Servidor MCP: chamadas à memória por qualquer agente (inclui Codex). O Scout registra a si mesmo."""
    if name == "context_scout" and status == "ok":
        return False
    project = args.get("project") if isinstance(args, dict) else None
    if project is None and isinstance(result, dict) and name == "identify_project":
        project = result.get("id")
    kind = ("memory" if name in RETRIEVAL else WRITES.get(name, "mcp"))
    extra = {}
    if name == "get_context" and isinstance(args, dict):
        extra["level"] = args.get("level") or 1
    return record(hub, kind, name, project if isinstance(project, str) else None, None,
                  _size(result) if status == "ok" else 0, ms, status, **extra)


# -- fontes externas (relatórios das próprias ferramentas) ----------------------------------------
def _json(command, timeout):
    exe = shutil.which(command[0])
    if not exe:
        return None
    try:
        out = subprocess.run([exe, *command[1:]], capture_output=True, text=True, encoding="utf-8", timeout=timeout,
                             stdin=subprocess.DEVNULL)
        return json.loads(out.stdout) if out.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def snapshot_external(hub):
    """Copia os totais que RTK e Headroom informam. Não soma, não converte em custo e não atribui a tarefas."""
    taken = []
    rtk = _json(["rtk", "gain", "--format", "json"], 8)
    keys = ("total_commands", "total_input", "total_output", "total_saved", "avg_savings_pct")
    if isinstance(rtk, dict) and isinstance(rtk.get("summary"), dict):
        taken.append(("rtk", {k: rtk["summary"].get(k) for k in keys}))
    hr = _json(["headroom", "savings", "--json", "--days", "30"], 30)
    if isinstance(hr, dict) and isinstance(hr.get("lifetime"), dict):
        pick = ("tokens_saved", "tokens_before", "calls", "savings_percent")
        taken.append(("headroom", {"lifetime": {k: hr["lifetime"].get(k) for k in pick},
                                   "today": {k: (hr.get("windows", {}).get("today") or {}).get(k) for k in pick}}))
    with closing(connect(hub.local)) as db, db:
        for tool, data in taken:
            db.execute("INSERT INTO external VALUES(?,?,?)", (now(), tool, json.dumps(data)))
    return [tool for tool, _ in taken]


def maybe_snapshot(hub):
    """Dispara a coleta em segundo plano no máximo a cada `external_every_hours`; o hook não espera por ela."""
    try:
        cfg = config(hub.local)
        if not cfg["enabled"]:
            return False
        with closing(connect(hub.local)) as db, db:
            row = db.execute("SELECT value FROM meta WHERE key='external_at'").fetchone()
            due = not row or datetime.fromisoformat(row["value"]) < datetime.now(timezone.utc) - timedelta(
                hours=cfg["external_every_hours"])
            if not due:
                return False
            db.execute("INSERT INTO meta VALUES('external_at', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (now(),))
        flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)) if os.name == "nt" else 0
        subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--local-dir", str(hub.canonical.local.parent),
                          "--agent", hub.agent or "claude", "--snapshot"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)
        return True
    except Exception:  # noqa: BLE001
        return False


# -- consulta (CLI e painel; nada disso usa modelos) ----------------------------------------------
def summary(hub, days=7, project=None):
    days = min(max(int(days), 1), 3650)
    since = (datetime.now(timezone.utc) - timedelta(days=days - 1)).date().isoformat()
    where, params = "day >= ?", [since]
    if project:
        where += " AND project = ?"
        params.append(project)
    with closing(connect(hub.local)) as db:
        rows = db.execute(f"SELECT * FROM events WHERE {where} ORDER BY id", params).fetchall()
        external = {r["tool"]: {"coletado": r["ts"][:19], **json.loads(r["data"])} for r in db.execute(
            "SELECT tool, ts, data FROM external ORDER BY ts")}
    kinds, agents, projects, runs, skills, errors, scout = {}, {}, {}, set(), {}, {}, {
        "consultas": 0, "cache_acertos": 0, "local_suficiente": 0, "tokensave_usado": 0, "delegadas": 0,
        "delegadas_por_provedor": {}, "externas_bloqueadas_ou_indisponiveis": 0, "motivos": {}, "origem": {},
        "ms_total": 0, "tokens_estimados": 0}
    for r in rows:
        node = kinds.setdefault(r["kind"], {}).setdefault(r["name"], {"n": 0, "tokens_est": 0, "ms": 0})
        node["n"] += 1
        node["tokens_est"] += -(-r["size"] // 3)
        node["ms"] += r["ms"]
        agents[r["agent"] or "?"] = agents.get(r["agent"] or "?", 0) + 1
        if r["project"]:
            projects[r["project"]] = projects.get(r["project"], 0) + 1
        if r["run"]:
            runs.add(r["run"])
        if r["kind"] == "skill":
            skills[r["name"]] = skills.get(r["name"], 0) + 1
        if r["status"] != "ok":
            errors[r["status"]] = errors.get(r["status"], 0) + 1
        if r["kind"] == "scout":
            d = json.loads(r["detail"] or "{}")
            scout["consultas"] += 1
            scout["cache_acertos"] += bool(d.get("cached"))
            scout["local_suficiente"] += bool(d.get("sufficient"))
            scout["tokensave_usado"] += bool(d.get("tokensave"))
            scout["ms_total"] += r["ms"]
            scout["tokens_estimados"] += -(-r["size"] // 3)
            note = d.get("note", "local")
            scout["origem"][d.get("origin", "?")] = scout["origem"].get(d.get("origin", "?"), 0) + 1
            if note == "externo":
                scout["delegadas"] += 1
                prov = d.get("provider", "?")
                scout["delegadas_por_provedor"][prov] = scout["delegadas_por_provedor"].get(prov, 0) + 1
            elif note.startswith("externo-") and note != "externo-nao-solicitado":
                scout["externas_bloqueadas_ou_indisponiveis"] += 1
                scout["motivos"][note] = scout["motivos"].get(note, 0) + 1
    for group in kinds.values():
        for node in group.values():
            node["avg_ms"] = round(node["ms"] / node["n"], 1) if node["n"] else 0
            del node["ms"]
    scout["avg_ms"] = round(scout["ms_total"] / scout["consultas"], 1) if scout["consultas"] else 0
    del scout["ms_total"]
    return {"periodo": {"de": since, "dias": days, "projeto": project}, "eventos": len(rows), "sessoes_distintas": len(runs),
            "por_agente": agents, "por_projeto": projects, "por_tipo": kinds, "scout": scout, "skills": skills,
            "falhas_e_recusas": errors, "relatado_pelas_ferramentas": external,
            "indisponivel": UNAVAILABLE,
            "nota": "Tokens são estimativas (bytes/3). Os totais de RTK e Headroom são relatórios das próprias "
                    "ferramentas (globais, sobrepostos entre si): não somar nem atribuir a tarefas."}


def events(hub, limit=30, kind=None, project=None):
    sql, params = "SELECT ts, agent, project, kind, name, size, ms, status, detail FROM events", []
    clauses = [("kind = ?", kind), ("project = ?", project)]
    used = [(c, v) for c, v in clauses if v]
    if used:
        sql += " WHERE " + " AND ".join(c for c, _ in used)
        params = [v for _, v in used]
    with closing(connect(hub.local)) as db:
        rows = db.execute(sql + " ORDER BY id DESC LIMIT ?", (*params, min(max(int(limit), 1), 500))).fetchall()
    return [dict(r) for r in rows]


def purge(hub, older_than_days):
    cut = (datetime.now(timezone.utc) - timedelta(days=max(int(older_than_days), 0))).date().isoformat()
    with closing(connect(hub.local)) as db, db:
        n = db.execute("DELETE FROM events WHERE day < ?", (cut,)).rowcount
    return {"removed": n, "before": cut}


def panel(hub, days=30):
    """Painel único no cofre (`00-Sistema/TELEMETRIA.md`), gerado sob demanda. Projetos internos entram agregados."""
    from history import _write
    data = summary(hub, days)
    kinds = {p["id"]: p["classification"] for p in hub.projects(True)}
    open_rows = {p: n for p, n in data["por_projeto"].items() if kinds.get(p) in SHAREABLE}
    internal = sum(n for p, n in data["por_projeto"].items() if kinds.get(p) not in SHAREABLE)
    out = [f"# Telemetria · últimos {days} dia(s)", "",
           "> Gerado localmente por `memory telemetria painel`. Sem IA e sem prompts. Tokens são estimativas (bytes/3).", "",
           f"Eventos: **{data['eventos']}** · sessões distintas (com hook): **{data['sessoes_distintas']}**", "",
           "## Por tipo", "", "| Tipo | Nome | Eventos | Tokens estimados | Média (ms) |", "| --- | --- | ---: | ---: | ---: |"]
    for kind, group in sorted(data["por_tipo"].items()):
        for name, n in sorted(group.items(), key=lambda kv: -kv[1]["n"])[:12]:
            out.append(f"| {kind} | {name} | {n['n']} | {n['tokens_est']} | {n['avg_ms']} |")
    s = data["scout"]
    out += ["", "## Scout", "", f"Consultas {s['consultas']} · cache {s['cache_acertos']} · suficiente só com o local "
            f"{s['local_suficiente']} · delegadas {s['delegadas']} · bloqueadas ou indisponíveis {s['externas_bloqueadas_ou_indisponiveis']} · média {s['avg_ms']} ms", "",
            "## Projetos", ""]
    out += [f"- `{p}` · {n}" for p, n in sorted(open_rows.items(), key=lambda kv: -kv[1])] or ["- (nenhum)"]
    out.append(f"- projetos internos (agregado) · {internal}")
    out += ["", "## Skills usadas (Claude Code)", ""]
    out += [f"- `{k}` · {v}" for k, v in sorted(data["skills"].items(), key=lambda kv: -kv[1])] or ["- (nenhuma registrada)"]
    out += ["", "## Relatado pelas ferramentas (globais; não somar)", ""]
    out += [f"- {tool} · {json.dumps(vals, ensure_ascii=False)}" for tool, vals in data["relatado_pelas_ferramentas"].items()] or ["- (sem coleta)"]
    out += ["", "## Métricas indisponíveis", ""] + [f"- {item}" for item in UNAVAILABLE]
    changed = _write(hub.canonical, "00-Sistema/TELEMETRIA.md", "\n".join(out) + "\n")
    return {"file": "00-Sistema/TELEMETRIA.md", "updated": changed}


if __name__ == "__main__":
    import argparse
    from roots import Hub
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-dir")
    parser.add_argument("--agent", choices=("codex", "claude"), default="claude")
    parser.add_argument("--snapshot", action="store_true")
    cli = parser.parse_args()
    try:
        if cli.snapshot:
            snapshot_external(Hub(local=cli.local_dir, agent=cli.agent))
    except Exception:  # noqa: BLE001
        pass
