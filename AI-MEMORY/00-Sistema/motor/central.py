"""Central de desenvolvimento: sincronizacao deterministica entre UAM, Git e Backlog.md (sem IA, sem rede).

Fontes canonicas (cada categoria tem UMA; o resto e projecao somente leitura):
  - tarefas, etapa, responsavel, criterios de aceite ....... Backlog.md (arquivos da central)
  - plano/checkpoint/decisao/conhecimento/licao ............ UAM (TRANSFERENCIAS, DECISOES, ...)
  - commits, versao, arvore suja ........................... Git real dos repositorios (somente leitura)
  - estado de publicacao (PaaS) ........................... conferencia manual registrada na UAM
A UAM aciona esta rotina por eventos (inicio/fim de sessao, checkpoint, MCP); ela roda em segundo plano, e idempotente
(baseada em estado, nao em fila), por isso uma execucao interrompida se recupera sozinha na seguinte.
Regras: plano da UAM cria/avanca a tarefa ate '5 Validacao' (nunca ate Concluido); Concluido sem criterios completos ou
com evidencia (SHA) diferente do HEAD volta para revisao/validacao. Nada aqui modifica repositorios de projeto.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

STAGES = ["Backlog", "1 Investigação", "2 Pesquisa", "3 Planejamento", "4 Implementação", "5 Validação",
          "6 Revisão", "7 Publicação", "8 Registro", "Concluído"]
LABEL = {"universal-ai-memory": "uam", "centralizacao-acesso-remoto-agentes": "infra-agentes"}
NOWIN = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW: nenhum subprocesso abre janela de console
THROTTLE_LOCK = 180  # segundos: lock mais antigo e considerado orfao
DELAY = 4  # segundos de espera da execucao disparada por hook antes da varredura Git (nao disputa CPU com o hook seguinte)
PLAN = re.compile(r"plano-[0-9]{8}-[a-z0-9]+(?:-[a-z0-9]+)*")
SHA = re.compile(r"Evid[êe]ncia-SHA:\s*([0-9a-f]{7,40})", re.I)
REPO = re.compile(r"Evid[êe]ncia-Repo:\s*(\S.*)", re.I)
VAL = re.compile(r"Evid[êe]ncia-Valida[çc][ãa]o:\s*uam://[a-z0-9-]+/registro/([0-9a-f]{32})", re.I)
BLOCK = re.compile(r"<!-- uam:central:inicio -->.*?<!-- uam:central:fim -->", re.S)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".sync")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    os.replace(tmp, path)


def paths(local):
    logs = Path(local) / "logs"
    return {"state": logs / "central-sync.json", "lock": logs / "central-sync.lock",
            "trigger": logs / "central-sync.trigger", "config": Path(local) / "central-config.json"}


def _alive(pid):
    if os.name == "nt":  # API direta (~1 ms); tasklist custava ~0,8 s dentro do limite dos hooks
        try:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.restype = ctypes.c_void_p
            handle = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return ctypes.get_last_error() == 5  # acesso negado: o processo existe
            try:
                code = ctypes.c_ulong()
                ok = k32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
                return bool(ok) and code.value == 259  # STILL_ACTIVE
            finally:
                k32.CloseHandle(ctypes.c_void_p(handle))
        except (OSError, AttributeError, ValueError):
            pass
    else:
        try:
            os.kill(int(pid), 0)
            return True
        except PermissionError:
            return True
        except (OSError, ValueError):
            return False
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, timeout=5, creationflags=NOWIN)
        return str(pid) in out.stdout
    except (OSError, subprocess.SubprocessError):
        return False


def _lock_live(lock):
    try:
        pid, stamp = lock.read_text(encoding="ascii").split()
        return time.time() - float(stamp) < THROTTLE_LOCK and _alive(int(pid))
    except (OSError, ValueError):
        return False


def spawn(local, force=True):
    """Chamado pelos hooks e pelo MCP: marca o gatilho e, se nao ha execucao viva, inicia uma em segundo plano."""
    p = paths(local)
    if not p["config"].is_file():
        return False
    if not force:  # eventos frequentes (cada prompt): no maximo uma reconciliacao a cada 30 s
        try:
            if time.time() - p["state"].stat().st_mtime < 30:
                return False
        except OSError:
            pass
    p["trigger"].parent.mkdir(parents=True, exist_ok=True)
    p["trigger"].write_text(str(time.time()), encoding="ascii")
    if _lock_live(p["lock"]):
        return False  # a execucao em andamento relê o gatilho ao terminar
    # sem janela (console oculto herdado pelos filhos) + novo grupo + prioridade abaixo do normal (herdada pelos git)
    flags = NOWIN | 0x00000200 | 0x00004000 if os.name == "nt" else 0
    subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--local-dir", str(local), "--atraso", str(DELAY)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags, close_fds=True)
    return True


# -- Backlog.md -------------------------------------------------------------------------------------------------
def parse_task(path):
    text = path.read_text(encoding="utf-8")
    head = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not head:
        return None
    fm, body = head.groups()
    get = lambda key: (re.search(rf"^{key}:\s*(.*)$", fm, re.M) or [None, ""])[1].strip().strip("'\"")
    labels = re.findall(r"^\s+-\s*(.+)$", (re.search(r"^labels:\n((?:\s+-.*\n?)+)", fm + "\n", re.M) or [None, ""])[1], re.M)
    assignee = re.findall(r"^\s+-\s*(.+)$", (re.search(r"^assignee:\n((?:\s+-.*\n?)+)", fm + "\n", re.M) or [None, ""])[1], re.M)

    def boxes(tag):
        m = re.search(rf"<!-- {tag}:BEGIN -->(.*?)<!-- {tag}:END -->", body, re.S)
        items = re.findall(r"^- \[( |x|X)\]", m.group(1), re.M) if m else []
        return len(items), sum(1 for i in items if i != " ")

    ac, dod = boxes("AC"), boxes("DOD")
    title = get("title")
    if title in (">-", ">", "|", "|-"):  # YAML dobrado: o titulo esta nas linhas indentadas seguintes
        folded = re.search(r"^title:\s*[>|]-?\n((?:[ \t]+.*\n?)+)", fm + "\n", re.M)
        title = " ".join(l.strip() for l in folded[1].splitlines()) if folded else title
    return {"path": path, "id": get("id"), "title": title, "status": get("status"),
            "labels": [l.strip("'\" ") for l in labels], "assignee": [a.strip("'\" ") for a in assignee],
            "ac": ac, "dod": dod, "body": body, "text": text}


def tasks(central):
    folder = Path(central) / "backlog" / "tasks"
    return [t for t in (parse_task(f) for f in sorted(folder.glob("*.md"))) if t]


AUTO_AGENTS = ("codex", "claude", "gemini", "antigravity")


def auto_reassign(task, who):
    """Troca o responsável só se ele foi posto pela central (um único agente automático) e for outro agente;
    atribuições feitas por pessoas (outros nomes ou mais de um responsável) são preservadas."""
    current = [a.lstrip("@") for a in task["assignee"]]
    return len(current) == 1 and current[0] in AUTO_AGENTS and current[0] != who


def set_status(task, status, who=None):
    try:  # relê o arquivo agora: se um agente editou a tarefa depois da leitura inicial, preserva a edição dele
        text = Path(task["path"]).read_text(encoding="utf-8")
    except OSError:
        text = task["text"]
    text = re.sub(r"^status:.*$", f"status: {status}", text, count=1, flags=re.M)
    if who and not task["assignee"]:
        text = re.sub(r"^assignee: \[\]$", f"assignee:\n  - '@{who}'", text, count=1, flags=re.M)
    elif who and auto_reassign(task, who):  # executor gravou progresso: ele passa a ser o responsável
        text = re.sub(r"^assignee:\n(?:\s+-.*\n?)+", f"assignee:\n  - '@{who}'\n", text, count=1, flags=re.M)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    if re.search(r"^updated_date:", text, re.M):
        text = re.sub(r"^updated_date:.*$", f"updated_date: '{stamp}'", text, count=1, flags=re.M)
    else:
        text = re.sub(r"^(created_date:.*)$", rf"\1\nupdated_date: '{stamp}'", text, count=1, flags=re.M)
    _write(task["path"], text)


def create_task(central, title, label, plan_id, status, who, ref):
    desc = f"Criada automaticamente a partir do plano UAM {plan_id}. Fonte canonica: {ref}"
    cmd = ["npx.cmd", "-y", "backlog.md@1.57.4", "task", "create", title, "-l", f"{label},{plan_id}", "-s", status, "-d", desc]
    if who:
        cmd += ["-a", f"@{who}"]
    out = subprocess.run(cmd, cwd=central, capture_output=True, text=True, timeout=60, encoding="utf-8", creationflags=NOWIN,
                         env={**os.environ, "BACKLOG_CWD": str(central)})
    if out.returncode != 0:
        raise RuntimeError(f"backlog task create falhou: {(out.stderr or out.stdout)[:200]}")
    return out.stdout.strip()[:80]


# -- UAM / Git --------------------------------------------------------------------------------------------------
def git(path, *args):
    try:
        out = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=8,
                             encoding="utf-8", errors="replace", creationflags=NOWIN)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


PAPEIS = ("producao", "homologacao", "candidata", "desenvolvimento", "laboratorio")


def envs(hub, local):
    """Todos os ambientes Git registrados no dicionario (caminhos.json), com papel e status, sem buscar em disco."""
    import caminhos
    data = caminhos.load(hub.canonical.root)
    base = caminhos.bases(local)
    out = []
    for pid, proj in data["projects"].items():
        for g in proj.get("git", ()):
            entry = next((e for e in proj["paths"] if e["id"] == g.get("path")), None)
            roots = caminhos._roots(pid, entry, base) if entry else []
            if roots:
                out.append({"pid": pid, "id": g["path"], "path": roots[0], "papel": g.get("papel", "desenvolvimento"),
                            "status": entry["status"], "reg_branch": g.get("branch"), "reg_head": g.get("head")})
    return out


def repos(hub, local):
    found = {}
    for e in sorted(envs(hub, local), key=lambda e: 0 if e["papel"] == "desenvolvimento" and e["status"] == "oficial" else 1):
        found.setdefault(e["pid"], e["path"])
    return found


def scan_uam(hub, meta, since):
    """Ultimo checkpoint e ultimo estado de cada plano (>= since) de um projeto, lendo so o cabecalho dos registros."""
    from core import parse
    folder = Path(hub.canonical.root) / meta["memory"] / "TRANSFERENCIAS"
    latest, plans = None, {}
    names = sorted((n for n in os.listdir(folder) if n.endswith(".md")), reverse=True) if folder.is_dir() else []
    for name in names[:80]:
        try:
            note, body, _ = parse((folder / name).read_bytes())
        except (OSError, ValueError, TypeError):
            continue
        tags = note.get("tags") or []
        if not isinstance(tags, list) or not ({"checkpoint", "plano"} & set(tags)):
            continue
        created = str(note.get("created", ""))
        item = {"created": created, "title": str(note.get("title", ""))[:100], "author": note.get("author", ""),
                "ref": f"uam://{meta['id']}/registro/{note.get('id')}"}
        if "checkpoint" in tags and (latest is None or created > latest["created"]):
            latest = item
        plan = next((t for t in tags if isinstance(t, str) and PLAN.fullmatch(t)), None)
        status = next((t[7:] for t in tags if isinstance(t, str) and t.startswith("status-")), None)
        if plan and status and created >= since and (plan not in plans or created > plans[plan]["created"]):
            plans[plan] = item | {"status": status, "plan": plan}
    return latest, plans


# -- propagacao das diretrizes (fonte unica: REGRAS.md) ---------------------------------------------------------
SRC = re.compile(r"<!-- uam:injetavel:inicio -->\s*(.*?)\s*<!-- uam:injetavel:fim -->", re.S)
DEST_BEGIN, DEST_END = "<!-- uam:diretrizes:inicio -->", "<!-- uam:diretrizes:fim -->"
DEST = re.compile(re.escape(DEST_BEGIN) + r".*?" + re.escape(DEST_END), re.S)


def propagate(hub, local, cfg, actions):
    """Copia o resumo injetavel de REGRAS para cada arquivo que os agentes carregam sozinhos. Idempotente: so grava se
    o bloco estiver ausente ou diferente (divergencia detectada = reparada e registrada). Backup uma unica vez.
    As pastas de agentes do OpenBot sao tratadas pelo modulo isolado `openbot_sync` (sempre atualizado, sem acoplar ao nucleo)."""
    src = Path(hub.canonical.root) / "01-Projetos" / "universal-ai-memory" / "REGRAS.md"
    found = SRC.search(src.read_text(encoding="utf-8-sig"))
    if not found:
        raise RuntimeError("resumo injetavel nao encontrado em REGRAS.md")
    block = f"{DEST_BEGIN}\n{found.group(1).strip()}\n{DEST_END}"
    report = {}
    backup = Path(local) / "backups" / "diretrizes-20261206"
    targets = [(Path(t), False) for t in cfg.get("diretrizes_destinos", [])]
    for path, create in targets:
        try:
            if not path.is_file():
                if not create:
                    report[path.name] = "ausente"
                    continue
                _write_bytes(path, (block + "\n").encode("utf-8"))  # agente sem arquivo de instrucoes: cria so o bloco
                report[str(path)] = "criado"
                actions.append({"acao": "diretrizes-criado", "arquivo": str(path)})
                continue
            raw = path.read_bytes()
            bom = raw.startswith(b"\xef\xbb\xbf")
            text = raw.decode("utf-8-sig")
            crlf = "\r\n" in text
            text = text.replace("\r\n", "\n")
            current = DEST.search(text)
            if current and current.group(0) == block:
                report[str(path)] = "ok"
                continue
            backup.mkdir(parents=True, exist_ok=True)
            safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", str(path))
            if not (backup / safe_name).exists():
                (backup / safe_name).write_bytes(raw)
            new = DEST.sub(lambda _: block, text) if current else text.rstrip("\n") + "\n\n" + block + "\n"
            out = (new.replace("\n", "\r\n") if crlf else new).encode("utf-8")
            _write_bytes(path, (b"\xef\xbb\xbf" if bom else b"") + out)
            report[str(path)] = "reparado" if current else "inserido"
            actions.append({"acao": "diretrizes-" + report[str(path)], "arquivo": str(path)})
        except OSError as error:
            report[str(path)] = f"erro: {error}"
    try:
        import openbot_sync
        report.update(openbot_sync.sync_from_central(block, local, cfg, actions))
    except Exception as error:
        actions.append({"acao": "openbot-sync-erro", "erro": f"{type(error).__name__}: {str(error)[:80]}"})
    return report


def agent_instruction_files(folders):
    """Compatibilidade delegada ao modulo isolado `openbot_sync`."""
    import openbot_sync
    return openbot_sync.agent_instruction_files(folders)


def _write_bytes(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".sync")
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.replace(tmp, path)


# -- divergencias, saude e provas (somente leitura: nunca corrige informacao ambigua sozinho) -----------------------
def _registro(hub, rid):
    """Cabecalho do registro UAM (ou None se nao existe)."""
    from core import parse
    for hit in (Path(hub.canonical.root) / "01-Projetos").glob(f"*/*/*{rid}.md"):
        try:
            return parse(hit.read_bytes())[0]
        except (OSError, ValueError, TypeError):
            return None
    return None


def _porta(port):
    import socket
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.6):
            return True
    except OSError:
        return False


def iniciar_interface(central, porta=6420):
    """Sobe a interface visual (Backlog.md) em 127.0.0.1 se nao estiver ativa. Sem janela, sem administrador, sem matar
    processo de terceiros: porta ocupada por outro processo vira impedimento visivel."""
    if _porta(porta):
        return "ativa"
    try:
        subprocess.Popen(["npx.cmd", "-y", "backlog.md@1.57.4", "browser", "--port", str(porta), "--no-open"], cwd=str(central),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                         creationflags=NOWIN | 0x00000008 | 0x00000200 if os.name == "nt" else 0,
                         env={**os.environ, "BACKLOG_CWD": str(central)})
    except OSError as error:
        return f"falha ao iniciar: {error}"
    for _ in range(20):
        time.sleep(1)
        if _porta(porta):
            return "iniciada agora"
    return "iniciando (ainda sem resposta)"


def _nc(path):
    return os.path.normcase(os.path.normpath(str(path)))


def divergencias(hub, local, ambientes, latest):
    """Lista de achados: caminhos, worktrees nao registrados, HEAD/branch fora do dicionario, PaaS antiga e painel atrasado."""
    import caminhos
    from sincronia import _paas_rows
    out = []
    reg = {_nc(e["path"]) for e in ambientes}
    data = caminhos.load(hub.canonical.root)
    for e in ambientes:
        live = git(e["path"], "branch", "--show-current") or "(destacado)"
        if e["reg_branch"] and live != e["reg_branch"]:
            out.append(f'{e["pid"]}/{e["id"]}: branch registrada {e["reg_branch"]}, atual {live} (dicionario sera atualizado na proxima sincronizacao)')
    seen = set()
    for e in ambientes:
        listing = git(e["path"], "worktree", "list", "--porcelain") or ""
        for line in listing.splitlines():
            if line.startswith("worktree "):
                wt = line[9:].strip()
                if _nc(wt) in seen:
                    continue
                seen.add(_nc(wt))
                known = _nc(wt) in reg or any(_nc(wt) == _nc(x) for x in _all_paths(hub, local))
                if not known:
                    out.append(f'{e["pid"]}: worktree {wt} nao esta no caminhos.json (decida o papel e registre; nao movido nem alterado)')
    for pid, proj in data["projects"].items():
        for row in _paas_rows(proj):
            if "conferido ha" in row:
                out.append(f'{pid}: PaaS {row[2:90]}...')
    base_map = Path(hub.canonical.root) / "PAINEL" / "Mapas"
    for pid, cp in latest.items():
        mapa = base_map / f"{pid}.md"
        if not mapa.is_file():
            continue
        m = re.search(r"^confirmado_em:\s*['\"]?(\d{4}-\d{2}-\d{2})", mapa.read_text(encoding="utf-8-sig"), re.M)
        if m and cp["created"][:10] > m.group(1):
            out.append(f'{pid}: mapa do painel confirmado em {m.group(1)}, ha checkpoint de {cp["created"][:10]} (mapa desatualizado; edicao manual do agente)')
    try:
        chk = caminhos.check(hub, git=False, local=local)
        out += [f"caminhos: {w}" for w in chk["avisos"] + chk["erros"]]
    except Exception as error:
        out.append(f"caminhos: verificacao falhou ({type(error).__name__})")
    return out


def _all_paths(hub, local):
    import caminhos
    base = caminhos.bases(local)
    for proj in caminhos.load(hub.canonical.root)["projects"].values():
        for e in proj["paths"]:
            yield from caminhos._roots("x", e, base)


def avaliar_provas(hub, cfg, central):
    """Provas de recuperacao por agente: so contam evidencias reais (registro UAM do autor + tarefa no quadro + resposta
    que cobre os criterios guardados na configuracao, nunca no prompt)."""
    rows = []
    quadro = tasks(central)
    for pr in cfg.get("provas", []):
        plan = pr["plano"]
        rec = None
        folder = Path(hub.canonical.root) / "01-Projetos" / pr.get("projeto", "memory-lab") / "TRANSFERENCIAS"
        for f in sorted(folder.glob("*.md"), reverse=True) if folder.is_dir() else []:
            from core import parse
            try:
                note, body, _ = parse(f.read_bytes())
            except (OSError, ValueError, TypeError):
                continue
            if plan in (note.get("tags") or []) and "status-em-execucao" in (note.get("tags") or []) and note.get("author") in pr.get("autores", [pr["agente"]]):
                rec = (note, body)
                break
        task = next((t for t in quadro if plan in t["labels"]), None)
        checks = {"registro do agente": bool(rec), "tarefa no quadro": bool(task),
                  "tarefa avancou para Implementacao": bool(task and task["status"] in ("4 Implementação", "5 Validação"))}
        if rec:
            text = rec[1].casefold()
            for grupo in pr.get("criterios", []):
                checks["resposta: " + grupo[0]] = any(k.casefold() in text for k in grupo)
        state = "comprovada" if all(checks.values()) else ("aguardando agente" if not rec else "falhou")
        rows.append({"agente": pr["agente"], "plano": plan, "estado": state, "checks": checks,
                     "ref": f"uam://{pr.get('projeto', 'memory-lab')}/registro/{rec[0].get('id')}" if rec else ""})
    return rows


# -- reconciliacao ----------------------------------------------------------------------------------------------
def reconcile(hub, central, projmeta, plans, repo_of, actions):
    existing = tasks(central)
    by_plan = {l: t for t in existing for l in t["labels"] if PLAN.fullmatch(l)}
    for pid, plist in plans.items():
        label = LABEL.get(pid, pid)
        for plan_id, item in plist.items():
            target = {"em-execucao": "4 Implementação", "implementado": "5 Validação"}.get(item["status"], "3 Planejamento")
            who = item["author"] if item["author"] in AUTO_AGENTS else None
            executing = item["status"] in ("em-execucao", "implementado")
            task = by_plan.get(plan_id)
            if task is None:
                msg = create_task(central, f"[{plan_id}] {item['title']}"[:120], label, plan_id, target, who, item["ref"])
                actions.append({"acao": "tarefa-criada", "plano": plan_id, "etapa": target, "ref": item["ref"]})
            elif STAGES.index(task["status"]) < STAGES.index(target) if task["status"] in STAGES else False:
                set_status(task, target, who if executing or not task["assignee"] else None)
                actions.append({"acao": "etapa-avancada", "tarefa": task["id"], "de": task["status"], "para": target,
                                "ref": item["ref"]})
            elif who and (not task["assignee"] or (executing and auto_reassign(task, who))):
                set_status(task, task["status"], who)
                actions.append({"acao": "responsavel", "tarefa": task["id"], "agente": who})
    # quality gates (sobre todas as tarefas, relidas)
    for task in tasks(central):
        st = task["status"]
        if st not in STAGES:
            continue
        label = next((l for l in task["labels"] if not PLAN.fullmatch(l)), None)
        pid = next((p for p in projmeta if LABEL.get(p, p) == label), None)
        sha, repo = SHA.search(task["body"]), REPO.search(task["body"])
        repo_path = repo[1].strip() if repo else repo_of.get(pid)
        idx = STAGES.index(st)
        if sha and repo_path and idx >= STAGES.index("6 Revisão"):
            head = git(repo_path, "rev-parse", "HEAD")
            want = sha[1].lower()
            if head and not (head.startswith(want) or want.startswith(head)):
                set_status(task, "5 Validação")
                actions.append({"acao": "evidencia-invalidada", "tarefa": task["id"], "de": st,
                                "para": "5 Validação", "sha_validado": want[:12], "head_atual": head[:12]})
                continue
        if idx >= STAGES.index("6 Revisão"):  # passar de Validacao exige registro UAM real de validacao, nao declaracao
            val = VAL.search(task["body"])
            note = _registro(hub, val[1]) if val else None
            tags = (note or {}).get("tags") or []
            ok = bool(note) and ((note.get("kind") == "resultado-validado") or "validacao" in tags or "resultado-validado" in tags)
            if not ok:
                set_status(task, "5 Validação")
                actions.append({"acao": "validacao-sem-evidencia", "tarefa": task["id"], "de": st, "para": "5 Validação",
                                "motivo": "sem 'Evidência-Validação: uam://<projeto>/registro/<id>' de um resultado validado"})
                continue
        if st == "Concluído":
            (an, ad), (dn, dd) = task["ac"], task["dod"]
            needs_sha = repo_path is not None and not sha
            if ad < an or dd < dn or needs_sha:
                set_status(task, "6 Revisão")
                why = "criterios incompletos" if (ad < an or dd < dn) else "sem Evidencia-SHA da versao entregue"
                actions.append({"acao": "gate-reabriu", "tarefa": task["id"], "motivo": why, "para": "6 Revisão"})


ROTULO = {"producao": "Produção", "homologacao": "Homologação", "candidata": "Versão candidata",
          "desenvolvimento": "Desenvolvimento", "laboratorio": "Laboratório"}


def _classe(a):
    """Commit local nao e entrega: so 'publicado' quando limpo e igual ao upstream; o resto e trabalho local."""
    if a["dirty"]:
        return f'{a["dirty"]} alteração(ões) não commitada(s)'
    if a["upstream"] is None:
        return "commit local sem upstream (WIP, não publicado)"
    if a["ahead"]:
        return f'{a["ahead"]} commit(s) à frente do {a["upstream"]} (não enviado)'
    return f'= {a["upstream"]} (publicado no Git)'


def _idade(iso):
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds() / 60
    except (TypeError, ValueError):
        return None


def render(now, state, projmeta, latest, ambientes, board, divs, provas, saude, paas):
    ok, bad = state.get("last_ok"), state.get("last_error")
    lines = ["<!-- uam:central:inicio -->", "# Central de Desenvolvimento (gerada automaticamente; não edite)", "",
             f"**Última sincronização bem-sucedida:** {ok or 'nunca'}  ", f"**Última tentativa:** {state.get('last_attempt')}  ",
             f"**Falha atual:** {bad or 'nenhuma'}  ", f"**Execuções recuperadas após interrupção:** {state.get('recovered', 0)}", "",
             "Fontes: tarefas = Backlog.md; checkpoints/decisões = UAM; commits e worktrees = Git real; caminhos = caminhos.json. "
             "Esta página é projeção; em conflito vale a fonte. Informação ambígua é sinalizada abaixo, nunca sobrescrita.", "",
             "## Saúde da sincronização", ""]
    lines += [f"- {k}: {v}" for k, v in saude.items()]
    lines += ["", "## Projetos", "", "| Projeto | Estado | Último checkpoint | Tarefas abertas |", "| --- | --- | --- | --- |"]
    for pid, meta in sorted(projmeta.items()):
        cp = latest.get(pid)
        cp_txt = f"{cp['created'][:16]} {cp['author']}: {cp['title']}" if cp else "—"
        open_ = [t for t in board if LABEL.get(pid, pid) in t["labels"] and t["status"] != "Concluído"]
        lines.append(f"| {meta['name']} | {meta.get('state', '')} | {cp_txt} | {len(open_)} |")
    lines += ["", "## Ambientes (laboratório, desenvolvimento, candidata, produção)", "",
              "| Projeto | Papel | Pasta | Branch · HEAD | Situação do Git |", "| --- | --- | --- | --- | --- |"]
    for e in sorted(ambientes, key=lambda e: (e["pid"], PAPEIS.index(e["papel"]) if e["papel"] in PAPEIS else 9)):
        a = e.get("snap")
        pasta = Path(e["path"]).name
        flag = "" if e["status"] == "oficial" else f" _({e['status']})_"
        if a:
            lines.append(f"| {e['pid']} | {ROTULO.get(e['papel'], e['papel'])}{flag} | {pasta} | `{a['branch']}` · `{a['head']}` | {_classe(a)} |")
        else:
            lines.append(f"| {e['pid']} | {ROTULO.get(e['papel'], e['papel'])}{flag} | {pasta} | — | indisponível nesta máquina |")
    lines += ["", "**PaaS (conferência manual registrada; o motor não consulta a PaaS):**", ""]
    lines += paas or ["- nenhuma"]
    lines += ["", "## Em andamento", ""]
    ativos = [t for t in board if t["status"] in ("1 Investigação", "2 Pesquisa", "3 Planejamento", "4 Implementação", "5 Validação")]
    lines += [f"- {t['status']} · {t['id']} · {t['title'][:90]}" + (f" · {','.join(t['assignee'])}" if t["assignee"] else "")
              for t in ativos] or ["- nenhuma"]
    lines += ["", "## Impedimentos e informações desatualizadas", ""]
    imp = [f"- Falha da sincronização: {bad}"] if bad else []
    imp += [f"- {d}" for d in divs]
    imp += [f"- Prova do agente {p['agente']} {p['estado']}: " + ", ".join(k for k, v in p["checks"].items() if not v)
            for p in provas if p["estado"] != "comprovada"]
    lines += imp or ["- nenhum"]
    if provas:
        lines += ["", "## Provas de recuperação em sessão nova (TASK-7)", "", "| Agente | Plano | Estado | Registro |", "| --- | --- | --- | --- |"]
        lines += [f"| {p['agente']} | {p['plano']} | {p['estado']} | {p['ref'] or '—'} |" for p in provas]
    lines += ["", "## Quadro por etapa", ""]
    for st in STAGES:
        items = [t for t in board if t["status"] == st]
        if items:
            lines.append(f"**{st}** ({len(items)})")
            lines += [f"- {t['id']} · {t['title']} · {', '.join(l for l in t['labels'] if not PLAN.fullmatch(l))}"
                      f"{' · ' + ','.join(t['assignee']) if t['assignee'] else ''}" for t in items]
            lines.append("")
    lines += ["## Ações automáticas recentes", ""]
    recent = state.get("history", [])[-12:]
    lines += [f"- {h['time']} · {h['acao']} · {', '.join(f'{k}={v}' for k, v in h.items() if k not in ('time', 'acao'))}" for h in recent] or ["- nenhuma"]
    lines += ["", "<!-- uam:central:fim -->", ""]
    return "\n".join(lines)


def run_once(hub, local, cfg, simulate_crash=False):
    p = paths(local)
    central = cfg["central"]
    since = cfg.get("since", "2026-12-06T00:00:00")
    state = _read_json(p["state"], {})
    actions = []
    projmeta, plans, latest = {}, {}, {}
    for meta in hub.canonical.projects(True):
        if meta.get("archived"):
            continue
        projmeta[meta["id"]] = meta
        try:
            cp, pl = scan_uam(hub, meta, since)
        except OSError:
            continue
        if cp:
            latest[meta["id"]] = cp
        if pl:
            plans[meta["id"]] = pl
    repo_of = repos(hub, local)
    state["diretrizes"] = propagate(hub, local, cfg, actions)
    reconcile(hub, central, projmeta, plans, repo_of, actions) if not simulate_crash else None
    if simulate_crash:  # validacao: cria a tarefa e morre antes de gravar o recibo
        pending = [(pid, plan_id, it) for pid, pl in plans.items() for plan_id, it in pl.items()]
        existing = {l for t in tasks(central) for l in t["labels"]}
        for pid, plan_id, it in [x for x in pending if x[1] not in existing][:1]:
            if True:
                create_task(central, f"[{plan_id}] {it['title']}"[:120], LABEL.get(pid, pid), plan_id, "4 Implementação",
                            None, it["ref"])
        os._exit(99)
    try:  # mantem caminhos.json e o bloco vivo do ESTADO-ATUAL a partir do Git real (motor existente)
        import sincronia
        sincronia.sync(hub, local=hub.local, force=True)
    except Exception as error:
        actions.append({"acao": "sincronia-falhou", "erro": f"{type(error).__name__}: {str(error)[:80]}"})
    try:  # INDEX.md, ATIVIDADE-RECENTE* e conhecimento: so o comando manual `dashboard` os gerava (ficavam defasados)
        hub.canonical.dashboard()  # idempotente: grava apenas quando o conteudo muda
    except Exception as error:
        actions.append({"acao": "painel-falhou", "erro": f"{type(error).__name__}: {str(error)[:80]}"})
    import sincronia as _s
    ambientes = envs(hub, local)
    for e in ambientes:
        e["snap"] = _s.snapshot(e["path"])
    board = tasks(central)
    now = utc()
    for a in actions:
        a["time"] = now
    state["history"] = (state.get("history", []) + actions)[-60:]
    divs = divergencias(hub, local, ambientes, latest)
    provas = avaliar_provas(hub, cfg, central)
    import caminhos
    paas = []
    for pid, proj in sorted(caminhos.load(hub.canonical.root)["projects"].items()):
        paas += [f"- {pid}: " + r[2:] for r in _s._paas_rows(proj)]
        if proj.get("paas") and not any("production" in h.get("ref", "") for h in proj["paas"]):
            paas.append(f"- {pid}: **sem ambiente de produção registrado** (só homologação/candidata)")
    ui = iniciar_interface(central) if cfg.get("interface_automatica", True) else ("ativa" if _porta(6420) else "inativa")
    import openbot_sync
    ob_cfg = openbot_sync.config_from(cfg)
    ob_roots = tuple(os.path.normcase(str(Path(f))) for f in ob_cfg["agent_folders"])
    core_dirs = {k: v for k, v in state.get("diretrizes", {}).items()
                 if not (ob_roots and os.path.normcase(str(Path(k))).startswith(ob_roots))}
    ob_dirs = {k: v for k, v in state.get("diretrizes", {}).items() if k not in core_dirs}
    saude = {"Interface visual (Backlog.md)": f"{ui}: http://127.0.0.1:6420 (somente localhost)" if _porta(6420) else f"INATIVA ({ui})",
             "Painel ao vivo (visão)": "ativo em http://127.0.0.1:4317" if _porta(4317) else "inativo",
             "Tarefas no quadro": len(board),
             "Diretrizes nos agentes (núcleo)": ", ".join(f"{Path(k).parent.name}/{Path(k).name}:{v}" for k, v in core_dirs.items()),
             "Módulo OpenBot (separado)": openbot_sync.summary_line(ob_dirs),
             "Divergências abertas": len(divs), "Ambientes Git lidos": sum(1 for e in ambientes if e["snap"])}
    state.update(last_ok=now, last_attempt=now, last_error=None, pending=None, ultimo_resumo={"acoes": len(actions)},
                 divergencias=divs, provas=[{k: v for k, v in p.items() if k != "checks"} | {"falhas": [k for k, v in p["checks"].items() if not v]} for p in provas])
    page = render(now, state, projmeta, latest, ambientes, board, divs, provas, saude, paas)
    vault = Path(hub.canonical.root) / "PAINEL" / "Central.md"
    _write(vault, page)
    docs = Path(central) / "backlog" / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    doc = next(iter(docs.glob("doc-*Status*.md")), None) or docs / "doc-1 - Status-da-central.md"
    _write(doc, "---\nid: doc-1\ntitle: Status da central\ntype: other\ncreated_date: '2026-12-06 20:00'\n---\n\n" + page)
    _write(p["state"], json.dumps(state, ensure_ascii=False, indent=1))
    return actions


def main(local, delay=0):
    p = paths(local)
    cfg = _read_json(p["config"], None)
    if not cfg:
        return 0
    p["lock"].parent.mkdir(parents=True, exist_ok=True)
    if _lock_live(p["lock"]):
        return 0
    p["lock"].write_text(f"{os.getpid()} {time.time()}", encoding="ascii")
    try:
        time.sleep(max(0.0, min(float(delay), 30.0)))  # libera a janela dos hooks seguintes (SessionEnd: 3 s no Codex)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from roots import Hub
        base = Path(local).parent if re.fullmatch(r"[0-9a-f]{16}", Path(local).name) else Path(local)  # spawn passa Hub.local
        hub = Hub(local=str(base), agent="local")
        for _ in range(3):  # reexecuta se um novo gatilho chegou durante a execucao
            started = time.time()
            state = _read_json(p["state"], {})
            if state.get("pending"):  # execucao anterior interrompida: o estado das fontes e reavaliado do zero
                state["recovered"] = state.get("recovered", 0) + 1
                state["last_recovery"] = utc()
            state["pending"] = {"since": utc(), "pid": os.getpid()}
            state["last_attempt"] = utc()
            _write(p["state"], json.dumps(state, ensure_ascii=False, indent=1))
            try:
                run_once(hub, local, cfg, simulate_crash="--simulate-crash" in sys.argv)
            except Exception as error:  # a falha fica visivel; a proxima execucao tenta de novo
                state = _read_json(p["state"], state)
                state.update(last_error=f"{utc()} {type(error).__name__}: {str(error)[:200]}", pending=None)
                _write(p["state"], json.dumps(state, ensure_ascii=False, indent=1))
                return 1
            try:
                if float(p["trigger"].read_text(encoding="ascii")) <= started:
                    break
            except (OSError, ValueError):
                break
    finally:
        try:
            p["lock"].unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--local-dir", required=True)
    ap.add_argument("--simulate-crash", action="store_true")
    ap.add_argument("--atraso", type=float, default=0.0)
    args = ap.parse_args()
    sys.exit(main(args.local_dir, args.atraso))
