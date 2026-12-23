"""Regressoes da resolucao real, com cadastro/base sinteticos e sem escritas."""
from pathlib import Path
from unittest.mock import patch

from core import Store


def run():
    base = Path.cwd() / "fixture-identificacao-nao-criada"
    root, local = base / "AI-MEMORY", base / "local"
    repo, moved = base / "original", base / "OneDrive Espaços" / "PortalDemo"
    item = {"id": "portal-demo", "name": "Portal Demo", "repo": str(repo), "aliases": ["portaldemo"],
            "classification": "pessoal", "archived": False}
    mem = Store.__new__(Store)
    mem.root, mem.local, mem.agent = root, local, "codex"
    mem.projects = lambda unfiltered=False: [item]
    data = {"projects": {"portal-demo": {"paths": [{"id": "portatil", "path": "{DEV}/PortalDemo",
                                                    "kind": "repo", "status": "experimental"}]}}}

    def bases(selected=None):
        return {"DEV": moved.parent if selected == local else base / "maquina-diferente"}

    with patch("caminhos.load", return_value=data), patch("caminhos.bases", side_effect=bases):
        for name in ("portal-demo", "PortalDemo", "Portal Demo"):
            assert mem.project(project=name)["id"] == "portal-demo", name
        for path in (moved, moved / "src", moved / "src" / ".."):
            result = mem.project(cwd=str(path))
            assert result["id"] == "portal-demo", path
            assert result["environment"]["path_id"] == "portatil", result
            assert result["environment"]["status"] == "experimental", result
        try:
            mem.project(cwd=str(moved.parent / "PortalDemo-vizinho"))
        except ValueError:
            pass
        else:
            raise AssertionError("Prefixo textual nao pode identificar diretorio vizinho")
        print("PASS: aliases, base portatil local, espacos/acentos, descendentes, normalizacao e ambiente")


if __name__ == "__main__":
    run()
