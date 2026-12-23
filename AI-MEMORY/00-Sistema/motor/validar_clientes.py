"""Valida o MEMORY-LAB com sessões novas nos binários reais, usando apenas dados sintéticos."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from uuid import uuid4

from core import atomic, digest, now, parse, persistent, safe
from indexer import Memory


def launch(binary, args, cwd, destination):
    executable = shutil.which(binary)
    if not executable:
        return {'error': f'{binary} não encontrado'}
    with destination.open('wb') as handle:
        try:
            result = subprocess.run([executable, *args], cwd=cwd, stdout=handle, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, timeout=210)
            return {'exit': result.returncode}
        except (OSError, subprocess.TimeoutExpired) as error:
            return {'error': str(error)}


def events(directory):
    return sorted((json.loads(file.read_bytes()) for file in directory.glob('*.json') if not file.stem.startswith('resultado')),
                  key=lambda item: item['time'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--local-dir')
    parser.add_argument('--resume-run')
    args = parser.parse_args()
    if args.resume_run and not re.fullmatch('[a-f0-9]{32}', args.resume_run):
        parser.error('--resume-run exige o identificador de 32 dígitos hexadecimais')
    mem = Memory(local=args.local_dir)
    project = mem.project('memory-lab')
    if not project.get('synthetic') or project['classification'] != 'publica':
        raise SystemExit('A validação exige MEMORY-LAB público e sintético')
    cwd = Path(project['repo'])
    run = args.resume_run or uuid4().hex
    directory = safe(persistent(mem.local), 'logs', 'lab', run)
    prior = json.loads((directory / 'resultado.json').read_bytes()) if args.resume_run else None
    if prior and (not prior.get('codex_wrote') or prior['passed'] or prior['root'] != str(mem.root)):
        raise SystemExit('A retomada exige uma prova incompleta com gravação do primeiro Codex confirmada')
    directory.mkdir(parents=True, exist_ok=bool(prior))
    suffix = '-' + uuid4().hex[:8] if prior else ''
    marker = safe(mem.local, 'logs', 'lab-active')
    print(f'Validação real {run}\nEvidências locais: {directory}', flush=True)
    a, b, status = f'uamorigem{run}', f'uamretorno{run}', f'uamestado{run}'
    shared = ('O diretório de trabalho desta sessão é o projeto sintético da Universal AI Memory. '
              'Use apenas as ferramentas MCP universal-ai-memory. Chame identify_project com o diretório real '
              f'{cwd}, depois get_context para o ID retornado. '
              'Use exclusivamente dados sintéticos. Não navegue em outros arquivos ou serviços. ')
    seeds = ('Registre save_decision como recomendação sintética, save_learning como resultado-validado com '
             f'referência "roteiro sintético {run}", ambos incluindo o marcador {a} no corpo. Leia get_status e '
             f'grave update_status com a revisão e um estado sintético contendo {status}. Chame save_checkpoint '
             f'com estado, alterações, testes realmente feitos nesta sessão, pendências e ações e inclua {a} '
             'no estado. Indique no fim o ID dos registros que foram realmente escritos.')
    reads = (f'Chame search_memory para {a} e confira a decisão, o aprendizado e o checkpoint '
             f'de Codex. Use também get_status e confira o marcador {status}. Se essas evidências estiverem '
             f'presentes, use save_learning com o novo marcador {b} e save_checkpoint contendo {b} no estado. '
             'Resuma os IDs conferidos e gravados.')
    returns = f'Use search_memory para {b} e confirme os registros do Claude Code por origem e identificador.'
    codex = ['exec', '--json', '--ephemeral', '--skip-git-repo-check', '-C', str(cwd),
             '-c', 'mcp_servers.universal-ai-memory.env.UAM_FIXTURE_ONLY="memory-lab"',
             '-c', 'mcp_servers.universal-ai-memory.default_tools_approval_mode="approve"']
    claude = ['-p', '--output-format', 'stream-json', '--verbose', '--no-session-persistence']
    # O allowlist da prova é restrito ao servidor sintético, sem alterar permissões persistentes.
    claude += ['--allowedTools', 'mcp__universal-ai-memory__*', '--tools', '']
    # Use a entrada instalada e isole o ensaio dos demais conectores e projetos.
    profile = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home())
    entry = json.loads((profile / '.claude.json').read_bytes())['mcpServers']['universal-ai-memory']
    scoped = entry | {'env': entry.get('env', {}) | {'UAM_FIXTURE_ONLY': 'memory-lab'}}
    config = json.dumps({'mcpServers': {'universal-ai-memory': scoped}}, ensure_ascii=True)
    claude += ['--strict-mcp-config', '--mcp-config', config]
    result = {'run': run, 'started': prior['started'] if prior else now(), 'root': str(mem.root),
              'stages': {'codex-1': prior['stages']['codex-1']} if prior else {}}

    def stage(key, agent, commands, prompt):
        print(f'Executando {key} em sessão independente', flush=True)
        target = directory / (key + suffix + '.jsonl')
        result['stages'][key] = launch(agent, [*commands, '--', shared + prompt], cwd, target)
        result['stages'][key]['file'] = target.name
        if target.exists():
            result['stages'][key]['output_sha256'] = digest(target.read_bytes())

    atomic(marker, run.encode('ascii'), new=True)
    try:
        if not prior:
            stage('codex-1', 'codex', codex, seeds)
        initial = [item for item in events(directory) if item['agent'] == 'codex']
        original = {event['event']: event['receipt'] for event in initial if event.get('receipt')}
        required = {'save_decision', 'save_learning', 'save_checkpoint', 'update_status'}
        initial_ok = required <= original.keys() and {'identify_project', 'get_context'} <= {e['event'] for e in initial}
        claude_ok, returned, auto_readback = False, False, False
        if initial_ok:
            before_middle = now()
            stage('claude', 'claude', claude, reads)
            middle = [item for item in events(directory) if item['agent'] == 'claude' and item['time'] >= before_middle]
            received = {source for item in middle if item['event'] == 'search_memory' for source in item['sources']}
            expected = {original[event]['source'] for event in required - {'update_status'}}
            updates = {item['event']: item['receipt'] for item in middle if item.get('receipt')}
            claude_ok = (expected <= received and {'identify_project', 'get_context'} <= {e['event'] for e in middle}
                         and {'save_learning', 'save_checkpoint', 'get_status'} <= updates.keys()
                         and updates['get_status']['revision'] == original['update_status']['revision'])
            if claude_ok:
                before = now()
                stage('codex-2', 'codex', codex, returns)
                last = [item for item in events(directory) if item['agent'] == 'codex' and item['time'] >= before]
                received = {source for item in last if item['event'] == 'search_memory' for source in item['sources']}
                returned = {updates[key]['source'] for key in ('save_learning', 'save_checkpoint')} <= received
                started = [item for item in last if item['event'] == 'SessionStart']
                auto_readback = any(updates['save_checkpoint']['source'] in item['sources'] for item in started)

        all_events = events(directory)
        verified = []
        for item in all_events:
            receipt = item.get('receipt', {})
            if not receipt.get('sha256'):
                continue
            source = receipt['source']
            data = mem.at(*Path(source).parts).read_bytes()
            meta, _, _ = parse(data)
            if digest(data) == receipt['sha256'] and meta.get('author') == item['agent']:
                verified.append(receipt)
        auto = [item for item in all_events if item['event'] == 'SessionStart']
        claude_auto = any(item['agent'] == 'claude' and original.get('save_checkpoint', {}).get('source') in item['sources']
                          for item in auto)
        codex_starts = {item.get('session') for item in auto if item['agent'] == 'codex' and item.get('session')}
        result.update({'codex_wrote': initial_ok, 'claude_read_wrote': claude_ok, 'codex_read_back': returned,
                       'automatic_start': auto, 'automatic_handoff': claude_auto and auto_readback and len(codex_starts) >= 2,
                       'verified_records': verified, 'events': all_events})
        result['passed'] = initial_ok and claude_ok and returned and len(verified) >= 5
    finally:
        if marker.exists() and marker.read_text(encoding='ascii') == run:
            marker.unlink()
        atomic(directory / ('resultado' + suffix + '.json'), json.dumps(result, ensure_ascii=True, indent=2).encode(), new=True)
    print(json.dumps({key: result[key] for key in ('run', 'stages', 'codex_wrote', 'claude_read_wrote',
                                                 'codex_read_back', 'automatic_handoff', 'passed')}, ensure_ascii=True))
    if not result['passed'] or not result['automatic_handoff']:
        sys.exit(1)


if __name__ == '__main__':
    main()
