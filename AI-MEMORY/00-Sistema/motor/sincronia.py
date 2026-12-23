"""Estado vivo: o Git real alimenta caminhos.json, CAMINHOS.md e um bloco automatico no ESTADO-ATUAL de cada projeto.

Roda em segundo plano pela central (disparada pelos hooks de sessao), nunca no caminho sincrono do hook; sem IA e sem rede. Somente leitura sobre os repositorios;
grava apenas o bloco delimitado por marcadores no ESTADO-ATUAL (o texto curado fica intacto) e os campos de Git do
dicionario. PaaS nao e consultado aqui (exige credencial): fica como registro manual com data, sinalizado quando antigo.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import json
import os
import re
import subprocess
import time

from core import atomic, digest, safe
import caminhos

BEGIN = "<!-- uam:vivo:inicio -->"
END = "<!-- uam:vivo:fim -->"
BLOCK = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.S)
STALE_DAYS = 7
THROTTLE = 20  # segundos entre execucoes completas


def _git(path, *args):
    try:
        out = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=6,
                             encoding="utf-8", errors="replace", creationflags=0x08000000 if os.name == "nt" else 0)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def snapshot(path):
    """Branch, HEAD, data do commit, itens alterados e distancia ao remoto de uma arvore Git (ou None)."""
    if not (path / ".git").exists():
        return None
    head = _git(path, "log", "-1", "--format=%h|%ad|%s", "--date=short")
    if not head:
        return None
    sha, when, subject = (head.split("|", 2) + ["", ""])[:3]
    dirty = _git(path, "status", "--porcelain")
    pair = _git(path, "rev-list", "--left-right", "--count", "HEAD...@{u}")
    ahead = behind = None
    if pair and len(pair.split()) == 2:
        ahead, behind = (int(n) for n in pair.split())
    return {"branch": _git(path, "branch", "--show-current") or "(HEAD destacado)", "head": sha, "date": when,
            "subject": subject[:70], "dirty": len([l for l in (dirty or "").splitlines() if l.strip()]),
            "ahead": ahead, "behind": behind, "upstream": _git(path, "rev-parse", "--abbrev-ref", "@{u}")}


def _tree(snap, remote):
    if snap["dirty"]:
        state = f'{snap["dirty"]} alteracao(oes) nao commitada(s)'
    else:
        state = "limpa"
    if snap["upstream"] is None:
        sync = "sem upstream" if not remote else "branch sem upstream"
    elif snap["ahead"] or snap["behind"]:
        sync = f'{snap["ahead"]} a frente / {snap["behind"]} atras de {snap["upstream"]}'
    else:
        sync = f'= {snap["upstream"]}'
    return state, sync


def _paas_rows(proj):
    today = date.today()
    rows = []
    for h in proj.get("paas", ()):
        m = re.search(r"(\d{4}-\d{2}-\d{2})", h.get("status", ""))
        old = ""
        if m:
            try:
                age = (today - date.fromisoformat(m.group(1))).days
                old = f" âš  conferido ha {age} dias" if age > STALE_DAYS else ""
            except ValueError:
                pass
        rows.append(f'- {h.get("ref", "")} Â· {h.get("status", "")}{old}' + (f' â€” {h["note"]}' if h.get("note") else ""))
    return rows


def render(pid, proj, snaps, stamp):
    lines = [BEGIN, "## Estado vivo (automatico)", "",
             "Gerado pelo motor a partir do Git real a cada inicio e fim de sessao; **nao edite**. "
             "O texto acima e curado por agentes e pode estar atrasado: em caso de conflito, vale este bloco.",
             f"Atualizado em {stamp}.", "",
             "| Diretorio | Branch | HEAD | Arvore | Remoto |", "| --- | --- | --- | --- | --- |"]
    for g in proj.get("git", ()):
        snap = snaps.get(g["path"])
        if not snap:
            lines.append(f'| {g["path"]} | - | - | indisponivel nesta maquina | - |')
            continue
        state, sync = _tree(snap, g.get("remote"))
        lines.append(f'| {g["path"]} | `{snap["branch"]}` | `{snap["head"]}` ({snap["date"]}) {snap["subject"]} | {state} | {sync} |')
    if not proj.get("git"):
        lines.append("| - | sem repositorio Git registrado | - | - | - |")
    rows = _paas_rows(proj)
    if rows:
        lines += ["", "PaaS (conferencia manual pelo Coolify; o motor nao consulta a PaaS):", *rows]
    lines.append(END)
    return "\n".join(lines)


def _strip_stamp(text):
    return re.sub(r"Atualizado em [^\n]*\n", "", text)


def sync(hub, local=None, force=False):
    root = hub.canonical.root
    cache = safe(local, "logs", "sincronia.json") if local else None
    now = time.time()
    if cache and not force:
        try:
            if now - json.loads(cache.read_text(encoding="utf-8")).get("t", 0) < THROTTLE:
                return {"pulado": "intervalo minimo"}
        except (OSError, ValueError):
            pass
    data = json.loads(json.dumps(caminhos.load(root)))
    base = caminhos.bases(local)
    jobs = []
    for pid, proj in data["projects"].items():
        for g in proj.get("git", ()):
            entry = next((e for e in proj["paths"] if e["id"] == g.get("path")), None)
            roots = caminhos._roots(pid, entry, base) if entry else []
            if roots:
                jobs.append((pid, g, roots[0]))
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda j: snapshot(j[2]), jobs))
    live = {}
    changed_json = False
    today = date.today().isoformat()
    for (pid, g, _), snap in zip(jobs, results):
        live.setdefault(pid, {})[g["path"]] = snap
        if snap and (g.get("branch") != snap["branch"] or g.get("head") != snap["head"]):
            g.update(branch=snap["branch"], head=snap["head"], verified=today)
            changed_json = True
    written = []
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    index = {p["id"]: p for p in hub.canonical.projects(True)}
    for pid, proj in data["projects"].items():
        meta = index.get(pid)
        if not meta or meta.get("synthetic") or not proj.get("git"):
            continue
        target = safe(root, *meta["memory"].split("/"), "ESTADO-ATUAL.md")
        if not target.is_file():
            continue
        raw = target.read_bytes()
        text = raw.decode("utf-8-sig")
        nl = "\r\n" if "\r\n" in text else "\n"
        text = text.replace("\r\n", "\n")
        block = render(pid, proj, live.get(pid, {}), stamp)
        old = BLOCK.search(text)
        if old and _strip_stamp(old.group(0)) == _strip_stamp(block):
            continue
        new = BLOCK.sub(lambda _: block, text) if old else text.rstrip("\n") + "\n\n" + block + "\n"
        out = new.replace("\n", nl).encode("utf-8")
        if raw.startswith(b"\xef\xbb\xbf"):
            out = b"\xef\xbb\xbf" + out
        try:
            atomic(target, out, revision=digest(raw))
            written.append(pid)
        except Exception:  # alguem editou no meio: tenta de novo na proxima sessao
            continue
    if changed_json or written:
        if caminhos.check(hub, git=False, local=local)["ok"]:
            data["verified"] = today
        caminhos.save(data, root)
        caminhos.generate(hub)
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"t": now}), encoding="utf-8")
    return {"atualizados": written, "dicionario": changed_json, "repositorios": len(jobs)}


if __name__ == "__main__":  # execucao destacada pelo session_hook quando a central nao esta configurada
    import argparse
    from roots import Hub
    ap = argparse.ArgumentParser()
    ap.add_argument("--local-dir", required=True)
    local = ap.parse_args().local_dir
    sync(Hub(local=local, agent="local"), local=local)
