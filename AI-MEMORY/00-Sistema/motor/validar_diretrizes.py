"""Valida a propagacao das diretrizes (central.propagate): destinos fixos e pastas de agentes (OpenBot). Uso: python validar_diretrizes.py"""
import sys, tempfile, types
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import central
ok = True
def check(name, cond):
    global ok; ok &= bool(cond); print(("OK   " if cond else "FALHA"), name)
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    root = t / "cofre"; (root / "01-Projetos/universal-ai-memory").mkdir(parents=True)
    (root / "01-Projetos/universal-ai-memory/REGRAS.md").write_text("x\n<!-- uam:injetavel:inicio -->\nREGRA-A\n<!-- uam:injetavel:fim -->\n", encoding="utf-8")
    hub = types.SimpleNamespace(canonical=types.SimpleNamespace(root=str(root)))
    agents = t / "Agents"
    a1 = agents / "a1"; a2 = agents / "a2"; a3 = agents / "a3"
    for a in (a1, a2, a3): a.mkdir(parents=True)
    (a2 / "AGENTS.md").write_text("# Papel\nconteudo do usuario\r\n", encoding="utf-8")
    (a3 / "CLAUDE.md").write_text("instr claude\n", encoding="utf-8")
    cfg = {"diretrizes_destinos": [str(t / "naoexiste.md")], "diretrizes_pastas_agentes": [str(agents), str(t / "pasta-inexistente")]}
    acts = []
    r = central.propagate(hub, str(t / "local"), cfg, acts)
    check("destino fixo ausente nao e criado", not (t / "naoexiste.md").exists())
    check("agente sem arquivo ganha AGENTS.md so com o bloco", (a1 / "AGENTS.md").read_text(encoding="utf-8").strip().startswith(central.DEST_BEGIN))
    txt2 = (a2 / "AGENTS.md").read_text(encoding="utf-8")
    check("conteudo do usuario preservado e bloco inserido", "conteudo do usuario" in txt2 and "REGRA-A" in txt2)
    check("CLAUDE.md existente usado em vez de criar AGENTS.md", "REGRA-A" in (a3 / "CLAUDE.md").read_text(encoding="utf-8") and not (a3 / "AGENTS.md").exists())
    check("pasta inexistente ignorada sem erro", not any("erro" in v for v in r.values()))
    acts2 = []; r2 = central.propagate(hub, str(t / "local"), cfg, acts2)
    check("segunda execucao idempotente", acts2 == [] and all(v == "ok" for k, v in r2.items() if k != "naoexiste.md"))
    (a2 / "AGENTS.md").write_text(txt2.replace("REGRA-A", "ADULTERADO"), encoding="utf-8")
    (root / "01-Projetos/universal-ai-memory/REGRAS.md").write_text("<!-- uam:injetavel:inicio -->\nREGRA-B\n<!-- uam:injetavel:fim -->", encoding="utf-8")
    acts3 = []; central.propagate(hub, str(t / "local"), cfg, acts3)
    t2 = (a2 / "AGENTS.md").read_text(encoding="utf-8")
    check("divergencia reparada e fonte nova propagada", "REGRA-B" in t2 and "ADULTERADO" not in t2 and t2.count(central.DEST_BEGIN) == 1 and "conteudo do usuario" in t2)
# hook em pasta sem projeto cadastrado (ex.: pasta de agente do OpenBot): SessionStart orienta, demais eventos calam
import os, session_hook
from roots import Hub
hub_real = Hub(local=os.environ.get("UAM_LOCAL_DIR") or os.path.join(os.environ["LOCALAPPDATA"], "UniversalAIMemory"), agent="claude")
with tempfile.TemporaryDirectory() as livre:
    r1 = session_hook.run(hub_real, {"hook_event_name": "SessionStart", "cwd": livre, "session_id": "v", "source": "startup"})
    txt = ((r1 or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")
    check("H1 SessionStart sem projeto entrega orientacao identify_project", "identify_project" in txt and "Nenhum projeto" in txt)
    check("H1b nome ou alias da missao dispensam pedido de ID", "nome ou alias" in txt and "Sem ID na missao, pergunte" not in txt)
    check("H2 UserPromptSubmit sem projeto nao injeta nada", session_hook.run(hub_real, {"hook_event_name": "UserPromptSubmit", "cwd": livre, "prompt": "x"}) == {})
import openbot_sync
with tempfile.TemporaryDirectory() as tob:
    tob = Path(tob)
    ag = tob / "Agents" / "ag-1"; ag.mkdir(parents=True)
    rep = openbot_sync.sync_from_central(f"{openbot_sync.DEST_BEGIN}\nDIR-MOD\n{openbot_sync.DEST_END}", tob,
                                         {"openbot": {"enabled": True, "agent_folders": [str(tob / "Agents")]}})
    check("OB1 openbot_sync isolado sincroniza pasta de agente via secao openbot", "DIR-MOD" in (ag / "AGENTS.md").read_text(encoding="utf-8")
          and "1/1" in openbot_sync.summary_line(rep))
    rep_off = openbot_sync.sync_from_central("X", tob, {"openbot": {"enabled": False, "agent_folders": [str(tob / "Agents")]}})
    check("OB2 openbot_sync respeita enabled=False", rep_off == {})
print("RESULTADO", "aprovado" if ok else "reprovado"); sys.exit(0 if ok else 1)
