"""Copia o resumo de diretrizes (REGRAS.md) para os agentes deste computador, sob demanda, sem central nem processo de fundo."""
import os
import sys
import types
from pathlib import Path

sys.dont_write_bytecode = True
VAULT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VAULT / "00-Sistema" / "motor"))
import central  # noqa: E402

HOME = Path.home()
targets = [str(p) for p in (HOME / ".claude/CLAUDE.md", HOME / ".codex/AGENTS.md", HOME / ".gemini/GEMINI.md") if p.is_file()]
hub = types.SimpleNamespace(canonical=types.SimpleNamespace(root=str(VAULT)))
local = Path(os.environ["LOCALAPPDATA"]) / "UniversalAIMemory"
report = central.propagate(hub, str(local), {"diretrizes_destinos": targets}, [])
for path, result in report.items():
    print(f"{Path(path).parent.name}/{Path(path).name}: {result}")
sys.exit(0 if report and all(v in ("ok", "reparado", "inserido") for v in report.values()) else 1)
