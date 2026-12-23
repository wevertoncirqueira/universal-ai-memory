"""Testes portáveis do repositório: suítes sintéticas + um ciclo de ponta a ponta num cofre temporário.

Uso: python -B testar.py
Não toca no cofre do repositório nem no estado real da máquina: tudo roda em diretórios próprios, removidos ao final.
Ficam de fora as verificações que exigem uma instalação real com projetos cadastrados (ver docs/CORRIGIR.md).
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parent
SUITES = ("validar", "validar_referencias", "validar_trilha", "validar_hook_tempo", "validar_diretrizes",
          "validar_identificacao", "validar_bridge", "validar_scout")
UNIFICADO_A = ("import sys, validar_unificado as v; v.part_a(); bad = [r for r in v.RESULTS if not r[1]]; "
               "[print('FALHA', r[0], r[2]) for r in bad]; "
               "print(f'{len(v.RESULTS) - len(bad)}/{len(v.RESULTS)}'); sys.exit(bool(bad))")


def run(args, cwd, env, stdin=None):
    return subprocess.run([sys.executable, "-B", *args], cwd=cwd, env=env, input=stdin, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=900)


def ciclo(vault, local, repo, env):
    """Cadastra um projeto, grava um checkpoint pela CLI e o relê pelo servidor MCP, como faria outro agente."""
    motor = vault / "00-Sistema" / "motor"
    cli = [str(motor / "memory.py"), "--local-dir", str(local)]
    add = run([*cli, "project", "add", "--id", "demo", "--name", "Demo", "--repo", str(repo), "--description",
               "projeto de teste", "--classification", "pessoal", "--agents", "local", "claude"], motor, env)
    save = run([*cli, "checkpoint", "--project", "demo", "--title", "Primeiro", "--state", "marca-do-teste",
                "--changes", "nenhuma", "--tests", "ciclo", "--pending", "nada", "--next-steps", "nada"], motor, env)
    calls = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                  "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "teste", "version": "1"}}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                  "name": "read_reference", "arguments": {"reference": "uam://demo/ultimo/checkpoint"}}}]
    mcp = run([str(motor / "mcp_memory.py"), "--agent", "claude", "--local-dir", str(local)], motor, env,
              "\n".join(map(json.dumps, calls)) + "\n")
    ok = add.returncode == 0 and save.returncode == 0 and "marca-do-teste" in mcp.stdout
    return ok, "" if ok else (add.stderr + save.stderr + mcp.stderr + mcp.stdout)[-2000:]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    # Fora do %TEMP% porque o motor exige armazenamento local permanente para backups e instalação.
    work = Path(tempfile.mkdtemp(prefix="uam-testes-", dir=base))
    results = []
    try:
        vault, repo = work / "TW" / "AI-MEMORY", work / "repo-demo"
        shutil.copytree(REPO / "AI-MEMORY", vault, ignore=shutil.ignore_patterns("__pycache__"))
        repo.mkdir()
        motor = vault / "00-Sistema" / "motor"
        env = os.environ | {"UAM_LOCAL_DIR": str(work / "local"), "PYTHONUTF8": "1"}
        for name, args in [(s, [f"{s}.py"]) for s in SUITES] + [("validar_unificado (parte A)", ["-c", UNIFICADO_A])]:
            done = run(args, motor, env | {"UAM_LOCAL_DIR": str(work / "local" / name.split()[0])})
            # validar.py imprime o tempo só depois de todas as verificações; se cair depois disso, foi na limpeza do
            # diretório temporário (arquivo ainda preso no Windows), e isso vira aviso, não falha.
            cleanup = done.returncode != 0 and name == "validar" and '"wall_seconds"' in done.stdout
            results.append(done.returncode == 0 or cleanup)
            print(("OK   " if results[-1] else "FALHA"), name, "(aviso: limpeza temporária falhou)" if cleanup else "")
            if not results[-1]:
                lines = [line for line in done.stdout.splitlines() if line.startswith("FALHA")]
                print("\n".join(lines) or done.stderr[-2000:])
        ok, detail = ciclo(vault, work / "local" / "ciclo", repo, env)
        results.append(ok)
        print(("OK   " if ok else "FALHA"), "ciclo de ponta a ponta (cadastro, checkpoint, leitura MCP)", detail)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"\n{sum(results)}/{len(results)} blocos aprovados")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
