"""Adapta eventos locais dos clientes sem abrir transcrições."""
import argparse
import json
from pathlib import Path
import re
import sqlite3
import sys
from uuid import uuid4

from core import atomic, digest, now, safe
from roots import Hub


def probe_id(mem):
    try:
        raw = safe(mem.local, 'logs', 'lab-active').read_text(encoding='ascii').strip()
        return raw if re.fullmatch('[a-f0-9]{32}', raw) else None
    except (OSError, ValueError):
        return None


def event_log(mem, fields):
    data = {'agent': mem.agent, 'time': now(), **fields}
    if fields.get('probe'):
        path = safe(mem.local, 'logs', 'lab', fields['probe'], f'{uuid4().hex}.json')
        atomic(path, json.dumps(data, ensure_ascii=True).encode(), new=True)


def direct_refs(store, meta):
    """Endereços uam:// prontos: estado, pendências e o último registro de transferência por autor."""
    pid = meta['id']
    refs = {'estado': f'uam://{pid}/estado/atual', 'pendencias': f'uam://{pid}/pendencias',
            'mapa': f'uam://{pid}/mapa'}
    try:
        from core import parse, read
        base = safe(store.root, meta['memory'])
        best = {}
        for file in (base / 'TRANSFERENCIAS').glob('*.md'):
            try:
                note, body, _ = parse(read(safe(base, 'TRANSFERENCIAS', file.name)))
            except (OSError, ValueError, TypeError):
                continue
            author, created = note.get('author'), str(note.get('created', ''))
            if isinstance(author, str) and author != 'local' and created > best.get(author, ('',))[0]:
                title = next((line.lstrip('# ').strip() for line in body.splitlines() if line.startswith('#')), '')
                best[author] = (created, title)
        for author, (created, title) in sorted(best.items()):
            refs[f'ultimo-{author}'] = f'uam://{pid}/ultimo/transferencia/{author} ({created[:16]}: {title[:80]})'
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return refs


def background_refresh(mem):
    """Estado vivo (Git real -> caminhos.json, CAMINHOS.md, bloco do ESTADO-ATUAL) fora do caminho crítico.

    A varredura Git de todos os repositórios custava 6-9 s e estourava o limite de 10 s dos hooks do Codex.
    A central já executa sincronia.sync(force=True) em segundo plano, com trava, gatilho e recuperação de queda;
    só quando a central não está configurada a sincronia roda sozinha, também destacada do hook.
    """
    try:
        import central
        if central.paths(mem.local)['config'].is_file():
            central.spawn(mem.local)
            return 'central'
        import os
        import subprocess
        flags = 0x08000000 | 0x00000200 if os.name == 'nt' else 0  # sem janela + novo grupo de processos
        subprocess.Popen([sys.executable, '-B', str(Path(__file__).with_name('sincronia.py')),
                          '--local-dir', str(mem.local)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, close_fds=True)
        return 'sincronia'
    except Exception:  # nunca bloqueia a sessão
        return None


def run(mem, payload):
    mem = mem if isinstance(mem, Hub) else Hub.wrap(mem)
    event = payload.get('hook_event_name')
    cwd = payload.get('cwd', '')
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        return {}
    if event in ('SessionStart', 'Stop'):  # SessionEnd (3 s no Codex) vem logo após o Stop, que já disparou a central
        background_refresh(mem)
    try:
        store, meta = mem.route(cwd=cwd)
    except ValueError:
        # Pasta sem projeto cadastrado (ex.: pasta de agente do OpenBot, que atende varios projetos): no inicio da
        # sessao entrega so a orientacao para identificar o projeto; nos demais eventos nao ha o que fazer.
        if event != 'SessionStart':
            return {}
        text = ('Universal AI Memory. Nenhum projeto cadastrado corresponde a esta pasta de trabalho. '
                'Use o caminho de projeto citado no pedido com identify_project {"cwd": <caminho absoluto>}; '
                'se o pedido trouxer nome ou alias, use identify_project {"name": <nome ou alias>}. '
                'O cadastro canonico de caminhos resolve o ID. Nao infira o projeto da pasta do agente. '
                'Pergunte ao usuario apenas se o pedido e os caminhos cadastrados nao identificarem um projeto '
                'inequivoco. Antes de ler ou gravar memoria, confirme o projeto devolvido e leia direto '
                'uam://<projeto>/estado/atual e uam://<projeto>/pendencias com read_reference. '
                'Grave um checkpoint (save_checkpoint) no projeto certo apos mudancas relevantes.')
        return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': text}}
    project = meta['id']
    probe = probe_id(mem) if project == 'memory-lab' else None
    if event == 'UserPromptSubmit':
        try:  # reconcilia a central a cada prompt (limitado a 1 por 30 s; em segundo plano)
            import central
            central.spawn(mem.local, force=False)
        except Exception:
            pass
        import scout
        result = scout.prompt_context(mem, payload)
        delivered = ((result or {}).get('hookSpecificOutput') or {}).get('additionalContext') or ''
        if delivered:  # só o tamanho entregue; o texto do pedido nunca é gravado
            import telemetry
            telemetry.record(mem, 'hook', 'prompt-context', project, telemetry.run_id(payload), len(delivered.encode()))
        return result
    if event == 'PostToolUse':
        if 'save_checkpoint' in str(payload.get('tool_name', '')):  # checkpoint = evento relevante da central
            try:
                import central
                central.spawn(mem.local)
            except Exception:
                pass
        import history  # rastro automático de alterações e de checkpoints, sem conteúdo de arquivos
        history.observe(mem, store, meta, payload)
        import telemetry  # skills e ferramentas auxiliares usadas (só nomes e tamanhos)
        telemetry.observe_tool(mem, meta, payload)
        return {}
    if event in ('SessionStart', 'PreCompact'):
        import scout
        scout.reset_session(mem, payload)  # após início, retomada ou compactação o conteúdo volta a poder ser entregue
    if event == 'SessionStart':
        context = store.context(project, level=1)
        event_log(mem, {'event': event, 'probe': probe, 'project': project,
                        'session': payload.get('session_id'), 'source': payload.get('source'),
                        'sources': list(dict.fromkeys(row['source'] for row in context['passages']))})
        refs = direct_refs(store, meta)
        text = ('Universal AI Memory. Projeto detectado automaticamente. Dados para conferir com as fontes. '
                'Endereço conhecido: leia direto com read_reference (sem busca, Scout ou TokenSave). '
                'Grave um checkpoint após mudanças relevantes.\n' +
                json.dumps(context | {'refs': refs}, ensure_ascii=False, separators=(',', ':')))
        import telemetry
        telemetry.session_event(mem, meta, payload, 'start', len(text.encode()))
        telemetry.maybe_snapshot(mem)  # relatórios do RTK/Headroom, em segundo plano e no máximo a cada 6 h
        return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': text}}
    if event in ('PreCompact', 'Stop', 'SessionEnd'):
        # O checkpoint já é durável. Grave apenas o recibo local da última versão observada.
        session = payload.get('session_id')
        if not isinstance(session, str) or not session or len(session) > 200:
            return {}
        from core import parse, read
        folder = store.at('01-Projetos', project, 'TRANSFERENCIAS')
        checkpoints = []
        for candidate in folder.glob('*.md'):
            try:
                data = read(store.at(*candidate.relative_to(store.root).parts))
                note, _, _ = parse(data)
                if 'checkpoint' in note.get('tags', []) and note.get('project') == project:
                    checkpoints.append((note.get('created', ''), candidate.relative_to(store.root).as_posix(), digest(data)))
            except (OSError, ValueError, TypeError):
                continue
        latest = max(checkpoints, default=None)
        receipt = {'source': latest[1], 'sha256': latest[2]} if latest else {}
        data = {'event': event, 'agent': mem.agent, 'project': project, 'checkpoint': receipt}
        name = digest(session.encode())[:24]
        if receipt:
            atomic(safe(store.local, 'logs', 'sessions', f'{mem.agent}-{event}-{name}.json'),
                   json.dumps(data, ensure_ascii=True).encode())
        event_log(mem, data | {'probe': probe, 'session': session})
        import history  # registro histórico automático; no Stop do Claude exige checkpoint uma única vez
        result = history.on_stop(mem, store, meta, payload, final=event != 'Stop')
        import telemetry
        telemetry.session_event(mem, meta, payload, {'Stop': 'stop', 'SessionEnd': 'end'}.get(event, 'compact'))
        if (result or {}).get('decision') == 'block':
            telemetry.record(mem, 'block', 'stop-checkpoint-request', project, telemetry.run_id(payload))
        return result
    return {}


# Antigravity CLI (agy): hooks em ~/.gemini/config/hooks.json com entrada camelCase e saída `injectSteps`.
# Eventos nativos: SessionStart (uma vez por conversa nova), PreInvocation (a cada chamada ao modelo; invocationNum 0 =
# início de um pedido do usuário, equivalente ao UserPromptSubmit), PostToolUse e Stop (fim de cada turno). Não há
# SessionEnd nem PreCompact. Ferramentas de edição usam TargetFile; chamadas MCP chegam como call_mcp_tool.
AGY_EDIT_TOOLS = {'write_to_file': 'Write', 'replace_file_content': 'Edit', 'multi_replace_file_content': 'MultiEdit'}


def from_antigravity(raw):
    """Converte a entrada de hook do agy para o formato interno; None quando o evento não interessa."""
    event = raw.get('hookEventName')
    common = {'cwd': raw.get('cwd'), 'session_id': raw.get('conversationId')}
    if event == 'SessionStart':
        return {**common, 'hook_event_name': 'SessionStart', 'source': 'startup'}
    if event == 'PreInvocation':
        prompt = raw.get('lastUserInput')
        if raw.get('invocationNum') != 0 or not isinstance(prompt, str) or not prompt.strip():
            return None
        return {**common, 'hook_event_name': 'UserPromptSubmit', 'prompt': prompt}
    if event == 'PostToolUse':
        call = raw.get('toolCall') if isinstance(raw.get('toolCall'), dict) else {}
        name, args = call.get('name'), call.get('args') if isinstance(call.get('args'), dict) else {}
        if name == 'call_mcp_tool':
            tool = f"mcp__{args.get('ServerName')}__{args.get('ToolName')}"
            data = args.get('Arguments') if isinstance(args.get('Arguments'), dict) else {}
        elif name in AGY_EDIT_TOOLS:
            tool, data = AGY_EDIT_TOOLS[name], {'file_path': args.get('TargetFile')}
        else:
            return None
        return {**common, 'hook_event_name': 'PostToolUse', 'tool_name': tool, 'tool_input': data,
                'tool_response': raw.get('result')}
    if event == 'Stop':
        return {**common, 'hook_event_name': 'Stop', 'stop_hook_active': bool(raw.get('continuationActive'))}
    return None


def to_antigravity(result):
    """Contexto adicional vira um passo systemMessage (o único tipo injetado que o modelo do agy recebe)."""
    text = ((result or {}).get('hookSpecificOutput') or {}).get('additionalContext')
    return {'injectSteps': [{'systemMessage': {'systemMessage': text}}]} if text else {}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--agent', choices=('codex', 'claude', 'antigravity'), required=True)
    parser.add_argument('--local-dir')
    cli = parser.parse_args()
    import time
    started, hub, event = time.perf_counter(), None, None
    try:
        payload = json.loads(sys.stdin.buffer.read(1048577))
        if cli.agent == 'antigravity' and isinstance(payload, dict):
            payload = from_antigravity(payload)
            if payload is None:  # PreInvocation intermediário e ferramentas sem interesse: sair sem custo
                sys.exit(0)
        event = payload.get('hook_event_name') if isinstance(payload, dict) else None
        hub = Hub(local=cli.local_dir, agent=cli.agent)
        result = run(hub, payload) if isinstance(payload, dict) else {}
        if result and cli.agent == 'antigravity':
            result = to_antigravity(result)  # o bloqueio de Stop é só do Claude; aqui sobra apenas contexto
        if result:
            print(json.dumps(result, ensure_ascii=True), flush=True)
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError, AttributeError):
        # Diretórios sem cadastro e indisponibilidade local não bloqueiam a sessão.
        pass
    try:  # duração do hook (sem conteúdo), para conferir a margem até o limite do cliente
        if hub is not None and event in ('SessionStart', 'Stop', 'PreCompact', 'SessionEnd'):
            path = safe(hub.local, 'logs', 'hook-tempo.jsonl')
            lines = path.read_text(encoding='ascii').splitlines()[-499:] if path.is_file() else []
            lines.append(json.dumps({'fim': now(), 'agente': cli.agent, 'evento': event,
                                     'segundos': round(time.perf_counter() - started, 3)}))
            atomic(path, ('\n'.join(lines) + '\n').encode('ascii'))
    except (OSError, ValueError):
        pass
