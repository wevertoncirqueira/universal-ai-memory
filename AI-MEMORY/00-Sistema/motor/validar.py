"""Validação agrupada, com perfis e notas inteiramente sintéticos."""
from contextlib import contextmanager
from datetime import date
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zipfile

from core import NOTES, atomic, digest, local_base
from indexer import Memory
from install import install
from memory import parser, run
from session_hook import run as hook


def rejects(action, error=ValueError):
    try:
        action()
    except error:
        return
    raise AssertionError("Operação indevida aceita")


@contextmanager
def client(agent, local, server):
    process = subprocess.Popen([sys.executable, "-B", str(server),
                                "--agent", agent, "--local-dir", str(local)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    request_id = 0
    def request(method, params=None, notification=False):
        nonlocal request_id
        request_id += 1
        request = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notification:
            request["id"] = request_id
        process.stdin.write(json.dumps(request).encode() + b"\n")
        process.stdin.flush()
        if not notification:
            response = json.loads(process.stdout.readline())
            assert response["id"] == request_id
            return response["result"]
    def tool(name, **args):
        result = request("tools/call", {"name": name, "arguments": args})
        text = result["content"][0]["text"]
        return result if result.get("isError") else json.loads(text)
    try:
        assert request("initialize", {"protocolVersion": "2025-11-25"})["protocolVersion"] == "2025-11-25"
        request("notifications/initialized", notification=True)
        assert {item['name'] for item in request('tools/list')['tools']} >= {
            'identify_project', 'get_context', 'save_checkpoint', 'save_handoff'}
        yield tool
    finally:
        process.stdin.close()
        if process.poll() is None:
            process.wait(timeout=10)
        process.stdout.close()
        assert process.returncode == 0


def memory_roundtrip(folder):
    root, local = folder / "vault" / "AI-MEMORY", folder / "local"
    root.mkdir(parents=True)
    repo = folder / "repos" / "aplicacao"
    sibling = repo.with_name("aplicacao-extra")
    for path in (repo, sibling):
        path.mkdir(parents=True)
    m = Memory(root=root, local=local)
    m.register("memory-lab", "MEMORY-LAB", repo, "Objetivo sintético.", "publica", ["local", "codex", "claude"], True)
    m.register("memory-lab-extra", "MEMORY-LAB Extra", sibling, "Escopo distinto.", "interna", ["local"], True)
    assert m.project(cwd=repo / "src")["id"] == "memory-lab"
    assert m.project(cwd=sibling)["id"] == "memory-lab-extra"
    assert m.refresh()["changed"] == 2 * len(NOTES)  # notas canonicas por projeto registrado
    assert m.refresh()["changed"] == 0
    decision = m.record("DECISOES", "memory-lab", "Escolha", "Índice local determinístico.",
                        kind="decisao-aprovada", subject="indice", reference="especificação sintética", tags=["teste"])
    m.record("APRENDIZADOS", "memory-lab", "Aprendizado", "Pesquisar diacríticos funciona.",
             kind="resultado-validado", reference="experimento sintético", expires="2000-01-01")
    m.record("SESSOES", "memory-lab-extra", "Isolamento", "metadadoexclusivodob")
    status = m.status("memory-lab")
    m.status("memory-lab", "Status sintético verificável.", status["revision"])
    rejects(lambda: m.status("memory-lab", "Revisão obsoleta", status["revision"]))
    rejects(lambda: m.project("../memory-lab-extra"))
    rejects(lambda: m.at("..", "extravio"))
    assert m.refresh()["changed"] == 4
    assert m.refresh()["changed"] == 0
    assert m.search("memory-lab", query="indice", category="decisoria", tag="teste",
                    since=date.today().isoformat())[0]["source"] == decision["source"]
    assert not m.search("memory-lab", query="metadadoexclusivodob")
    context = m.context("memory-lab", 1)
    assert context["approx_tokens"] <= 850
    assert any("Status sintético" in row["text"] for row in context["passages"])
    assert any("Índice local" in row["text"] for row in m.context("memory-lab", 2, "indice")["passages"])
    checkpoint = {"project": "memory-lab", "title": "Etapa conferida", "state": "Estado do checkpoint",
                  "changes": "Alternativa removida", "tests": "Ensaio sintético executado",
                  "pending": "Conferir observações", "next_steps": "Validar em cliente real"}
    saved = m.checkpoint(**checkpoint)
    assert m.checkpoint(**checkpoint)['id'] == saved['id']
    assert any(row['source'] == saved['source'] for row in m.context('memory-lab')['passages'])
    rejects(lambda: m.context("memory-lab", 4))
    assert m.context("memory-lab", 4, "indice")["passages"]
    copy = m.at("01-Projetos", "memory-lab", "DECISOES", "duplicata.md")
    copy.write_bytes(m.at(*Path(decision["source"]).parts).read_bytes())
    conflict = copy.with_name("conflito.md")
    conflict.write_bytes(copy.read_bytes())
    reasons = [v["reason"] for v in m.audit()["findings"]]
    assert len(reasons) >= 4 and any("duplicado" in r for r in reasons)
    rejects(lambda: m.record("SESSOES", "memory-lab", "Teste", "password: fixture-blocked"))
    rejects(lambda: m.export("memory-lab-extra", True))
    rejects(lambda: m.export("memory-lab", False))
    exported = m.export("memory-lab", True)
    assert Path(exported["file"]).is_file() and not exported["uploaded"]
    # notas canonicas dos dois projetos + decisao, aprendizado, sessao, checkpoint e duplicata (conflito.md e rejeitado)
    assert m.refresh(full=True)["changed"] == 2 * len(NOTES) + 5
    assert m.archive("memory-lab-extra", True)["archived"]
    rejects(lambda: m.project(cwd=sibling))
    assert not m.archive("memory-lab-extra", False)["archived"]
    assert m.dashboard()["findings"] >= 4
    with zipfile.ZipFile(m.backup()["backup"]) as archive:
        assert archive.testzip() is None and "MANIFESTO-SHA256.json" in archive.namelist()
    print("PASS cadastro, deteccao, escrita, incremental, BM25, filtros, contexto, isolamento, revisao, "
          "conflito, exportacao, painel, backup e reconstrução", flush=True)


def installer_roundtrip(folder):
    profile, local = folder / "profile", folder / "install-local"
    files = {".codex/AGENTS.md": b"@RTK.md\r\n", ".claude/CLAUDE.md": b"# Original\n",
             ".codex/config.toml": b'[mcp_servers.headroom]\ncommand = "keep"\n',
             ".claude.json": b'{"mcpServers":{"other":{"command":"keep"}},"config":true}\n',
             ".claude/settings.json": b'{"permissions":{"allow":[]}}\n'}
    for relative, data in files.items():
        atomic(profile / relative, data, new=True)
    first = install("install", profile, local)
    assert set(map(str, first["changed"])) == {
        ".codex/AGENTS.md", ".claude/CLAUDE.md", ".codex/config.toml", ".claude.json", ".codex/hooks.json",
        ".claude/settings.json", ".agents/skills/universal-ai-memory/SKILL.md",
        ".claude/skills/universal-ai-memory/SKILL.md", ".agents/skills/prompt-orchestrator/SKILL.md",
        "AppData/Local/UniversalAIMemory/bin/memory.cmd"}
    assert (Path(first["backup"]) / ".codex" / "AGENTS.md").read_bytes() == files[".codex/AGENTS.md"]
    manifest = json.loads((Path(first['backup']) / 'manifest.json').read_bytes())
    assert all(digest((Path(first['backup']) / name).read_bytes()) == sha for name, sha in manifest['sha256'].items())
    assert 'SessionStart' in json.loads((profile / '.codex/hooks.json').read_bytes())['hooks']
    assert not install("update", profile, local)["changed"]
    assert install("uninstall", profile, local)["knowledge_preserved"]
    assert not install("uninstall", profile, local)["changed"]
    assert all((profile / path).read_bytes() == data for path, data in files.items())
    assert not (profile / ".agents/skills/universal-ai-memory/SKILL.md").exists()
    # Perfil com Antigravity CLI: GEMINI.md e grupo de hooks gerenciados, grupo alheio (rtk) preservado.
    agy_files = {".gemini/GEMINI.md": b"# Gemini\n",
                 ".gemini/config/hooks.json": b'{"rtk": {"enabled": true, "PreToolUse": []}}\n'}
    for relative, data in agy_files.items():
        atomic(profile / relative, data, new=True)
    second = install("install", profile, local)
    assert {".gemini/GEMINI.md", ".gemini/config/hooks.json"} <= set(map(str, second["changed"]))
    hooks = json.loads((profile / ".gemini/config/hooks.json").read_bytes())
    assert hooks["rtk"] == {"enabled": True, "PreToolUse": []}
    group = hooks["universal-ai-memory"]
    assert {"SessionStart", "PreInvocation", "Stop", "PostToolUse"} <= set(group)
    assert "--agent antigravity" in group["SessionStart"][0]["command"]
    assert "universal-ai-memory:start" in (profile / ".gemini/GEMINI.md").read_text(encoding="utf-8")
    assert not install("update", profile, local)["changed"]
    install("uninstall", profile, local)
    assert all((profile / path).read_bytes() == data for path, data in (files | agy_files).items())
    print("PASS instalacao, atualizacao idempotente, backup e desinstalacao preservando bytes (Claude, Codex e "
          "Antigravity)", flush=True)


def continuity_roundtrip(folder):
    root = folder / 'fixture' / 'memory'
    base = folder / 'operational'
    mem = Memory(root=root, local=base)
    repo = folder / 'repos' / 'principal'
    blocked = repo / 'interno'
    blocked.mkdir(parents=True)
    mem.register('projects', 'Principal', repo, 'Teste do fluxo local.', 'publica', ['local', 'claude', 'codex'])
    mem.register('private-subdir', 'Interno', blocked, 'Escopo local.', 'pessoal', ['local'])
    agent = Memory(root=root, local=base, agent='codex')
    rejects(lambda: agent.project(cwd=blocked))
    data = {'project': 'projects', 'title': 'Transferência revisada', 'state': 'Estado observado',
            'changes': 'Mudança sintética', 'tests': 'Teste executado e aprovado',
            'pending': 'Verificar resultado', 'next_steps': 'Abrir as evidências'}
    incoming = folder / 'handoff.json'
    incoming.write_bytes(json.dumps(data).encode())
    arguments = parser().parse_args(['import-handoff', '--project', 'projects', '--file', str(incoming),
                                    '--provider', 'chatgpt', '--reviewed'])
    receipt = run(mem, arguments)
    assert run(mem, arguments)['reused']
    assert digest(mem.at(*Path(receipt['source']).parts).read_bytes()) == receipt['sha256']
    start = {'hook_event_name': 'SessionStart', 'cwd': str(repo), 'session_id': 'fixture-session',
             'transcript_path': str(folder / 'transcript-intentionally-absent.jsonl')}
    report = hook(agent, start)['hookSpecificOutput']['additionalContext']
    assert receipt['source'] in report and 'Abrir as evidências' in report
    for event in ('Stop', 'PreCompact', 'SessionEnd'):
        assert not hook(agent, start | {'hook_event_name': event})
        logs = list((agent.local / 'logs' / 'sessions').glob(f'codex-{event}-*.json'))
        assert len(logs) == 1 and json.loads(logs[0].read_bytes())['checkpoint']['sha256'] == receipt['sha256']
    print('PASS handoff revisado, SHA-256, escopo aninhado e adaptadores de sessão', flush=True)


def mcp_roundtrip(folder):
    memory_root = folder / "memory"
    server = memory_root / "00-Sistema" / "motor" / "mcp_memory.py"
    server.parent.mkdir(parents=True)
    for source in Path(__file__).parent.glob("*.py"):  # motor completo: core importa modulos irmaos
        if not source.name.startswith("validar"):
            shutil.copyfile(source, server.with_name(source.name))
    repo = folder / "repo"
    repo.mkdir()
    m = Memory(root=memory_root, local=folder.parent / "mcp-index")
    local = m.local.parent
    m.register("memory-lab", "MEMORY-LAB", repo, "Fixture STDIO.", "publica", ["codex", "claude"], True)
    with client("codex", local, server) as codex, client("claude", local, server) as claude:
        assert codex("identify_project", cwd=str(repo))["id"] == "memory-lab"
        assert codex("get_context", project="../fora")["isError"]
        assert claude("get_context", project="nao-cadastrado")["isError"]
        assert codex("save_decision", project="memory-lab", title="X", body="Y", kind="decisao-aprovada")["isError"]
        stamp = "handoffsintetico" + str(time.time_ns())
        handoff = codex("save_handoff", project="memory-lab", title="Handoff de fixture Codex",
                        body="Teste STDIO sintético " + stamp)
        result = claude("search_memory", project="memory-lab", query=stamp)
        assert result and result[0]["source"] == handoff["source"]
    print("PASS MCP STDIO em processos distintos, esquema, rejeicoes e transferencia entre perfis simulados", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    start, cpu = time.perf_counter(), time.process_time()
    directory = local_base() / 'cache' / ("uam-validar-" + str(time.time_ns()))
    directory.mkdir(parents=True)
    try:
        memory_roundtrip(directory)
        installer_roundtrip(directory)
        continuity_roundtrip(directory)
        mcp_roundtrip(directory / "mcp-local")
        print(json.dumps({"wall_seconds": round(time.perf_counter() - start, 3),
                          "parent_cpu_seconds": round(time.process_time() - cpu, 3)}))
    finally:
        shutil.rmtree(directory)
