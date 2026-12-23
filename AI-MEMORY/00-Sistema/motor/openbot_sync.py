"""Módulo opcional e isolado de sincronização com o OpenBot.

Mantém as pastas de agentes do OpenBot (~/OpenBot/Agents/*) sempre atualizadas com o bloco `uam:diretrizes` vigente
e expõe diagnóstico próprio de higiene/sincronia, sem acoplar o motor principal nem a Central ao OpenBot.
Se o OpenBot não estiver instalado, estiver desativado ou falhar, o núcleo da UAM segue intacto.

CLI independente:
  python openbot_sync.py status
  python openbot_sync.py sync
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

DEST_BEGIN, DEST_END = "<!-- uam:diretrizes:inicio -->", "<!-- uam:diretrizes:fim -->"
DEST = re.compile(re.escape(DEST_BEGIN) + r".*?" + re.escape(DEST_END), re.S)
SRC = re.compile(r"<!-- uam:injetavel:inicio -->\s*(.*?)\s*<!-- uam:injetavel:fim -->", re.S)


def _write_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".sync")
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.replace(tmp, path)


def config_from(cfg):
    """Lê a seção `openbot` de central-config.json (com compatibilidade retroativa para `diretrizes_pastas_agentes`)."""
    raw = cfg.get("openbot") if isinstance(cfg, dict) else None
    if isinstance(raw, dict):
        enabled = raw.get("enabled", True) is not False
        folders = list(raw.get("agent_folders") or cfg.get("diretrizes_pastas_agentes") or [])
    else:
        enabled = True
        folders = list((cfg or {}).get("diretrizes_pastas_agentes") or [])
    return {"enabled": enabled, "agent_folders": folders}


def agent_instruction_files(folders):
    """Pastas de agentes (ex.: OpenBot/Agents): um destino por subpasta. O OpenBot envia AGENTS.md ou CLAUDE.md
    da pasta do agente como instrução e ignora o ~/.claude/CLAUDE.md global quando 'Use my Claude Code setup' está desligado."""
    found = []
    for folder in folders:
        try:
            subdirs = sorted(p for p in Path(folder).iterdir() if p.is_dir())
        except OSError:
            continue
        for agent in subdirs:
            existing = [agent / n for n in ("AGENTS.md", "CLAUDE.md") if (agent / n).is_file()]
            found.append(existing[0] if existing else agent / "AGENTS.md")
    return found


def sync_block(block, local, folders, actions=None):
    """Sincroniza `block` (já com marcadores DEST_BEGIN/DEST_END) em todas as pastas de agentes configuradas.
    Idempotente, com backup único na primeira alteração e isolamento de falhas por agente."""
    report = {}
    backup = Path(local) / "backups" / "openbot-diretrizes"
    for path in agent_instruction_files(folders):
        try:
            if not path.is_file():
                _write_bytes(path, (block + "\n").encode("utf-8"))
                report[str(path)] = "criado"
                if actions is not None:
                    actions.append({"acao": "openbot-diretrizes-criado", "arquivo": str(path)})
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
            if actions is not None:
                actions.append({"acao": "openbot-diretrizes-" + report[str(path)], "arquivo": str(path)})
        except OSError as error:
            report[str(path)] = f"erro: {error}"
    return report


def sync_from_central(block, local, cfg, actions=None):
    """Ponto único chamado pela Central: isolado, opcional e sempre atualizado quando habilitado."""
    ob = config_from(cfg)
    if not ob["enabled"] or not ob["agent_folders"]:
        return {}
    return sync_block(block, local, ob["agent_folders"], actions=actions)


def summary_line(report):
    """Resumo compacto para exibição separada no painel da Central."""
    if not report:
        return "desativado ou sem pastas configuradas"
    ok = sum(1 for v in report.values() if v in ("ok", "criado", "inserido", "reparado"))
    errs = [f"{Path(k).parent.name}:{v}" for k, v in report.items() if v not in ("ok", "criado", "inserido", "reparado")]
    base = f"{ok}/{len(report)} agentes sincronizados"
    return f"{base} ({', '.join(errs)})" if errs else f"{base} (módulo isolado, em dia)"


def status(vault_root, local_dir):
    """Diagnóstico independente do módulo OpenBot (sem tocar no núcleo)."""
    cfg_path = Path(local_dir) / "central-config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    ob = config_from(cfg)
    regras = Path(vault_root) / "01-Projetos" / "universal-ai-memory" / "REGRAS.md"
    found = SRC.search(regras.read_text(encoding="utf-8-sig")) if regras.is_file() else None
    block = f"{DEST_BEGIN}\n{found.group(1).strip()}\n{DEST_END}" if found else ""
    agents = []
    for path in agent_instruction_files(ob["agent_folders"]):
        exists = path.is_file()
        aligned = False
        if exists and block:
            m = DEST.search(path.read_text(encoding="utf-8-sig").replace("\r\n", "\n"))
            aligned = bool(m and m.group(0) == block)
        extra_files = sum(1 for x in path.parent.iterdir() if x.name not in ("AGENTS.md", "CLAUDE.md"))
        agents.append({"agent": path.parent.name, "instruction_file": str(path),
                       "aligned": aligned, "top_level_extra_entries": extra_files})
    return {"module": "openbot_sync", "enabled": ob["enabled"], "folders": ob["agent_folders"], "agents": agents}


def _cli():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from core import ROOT, local_base
    from indexer import Memory
    ap = argparse.ArgumentParser(description="Módulo isolado de sincronização OpenBot <-> UAM")
    ap.add_argument("command", choices=("status", "sync"))
    ap.add_argument("--local-dir")
    args = ap.parse_args()
    mem = Memory(local=local_base(args.local_dir))
    if args.command == "status":
        print(json.dumps(status(ROOT, mem.local), ensure_ascii=False, indent=2))
        return 0
    cfg_path = Path(mem.local) / "central-config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {
        "openbot": {"enabled": True, "agent_folders": [str(Path.home() / "OpenBot" / "Agents")]}}
    regras = ROOT / "01-Projetos" / "universal-ai-memory" / "REGRAS.md"
    found = SRC.search(regras.read_text(encoding="utf-8-sig"))
    if not found:
        raise SystemExit("Resumo injetável não encontrado em REGRAS.md")
    block = f"{DEST_BEGIN}\n{found.group(1).strip()}\n{DEST_END}"
    actions = []
    rep = sync_from_central(block, mem.local, cfg, actions)
    print(json.dumps({"synced": rep, "actions": actions, "summary": summary_line(rep)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(_cli())
