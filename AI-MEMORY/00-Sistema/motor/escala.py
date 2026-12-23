"""Mede índice e qualidade com Markdown sintético fora da sincronização."""
import argparse
import ctypes as ct
from datetime import date
import json
import os
from pathlib import Path
import sqlite3
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter, process_time

from core import atomic, digest, local_base, now, persistent, render, require, safe
from indexer import Memory


def peak_ram():
    if os.name != 'nt':
        import resource
        size = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return size / (1024 if sys.platform != 'darwin' else 1024 ** 2)

    class Counters(ct.Structure):
        _fields_ = [('cb', ct.c_ulong), ('faults', ct.c_ulong)] + [(key, ct.c_size_t) for key in (
            'peak', 'current', 'peak_paged', 'paged', 'peak_nonpaged', 'nonpaged', 'pagefile', 'peak_pagefile')]

    result = Counters()
    process = ct.windll.kernel32.GetCurrentProcess
    process.restype = ct.c_void_p
    result.cb = ct.sizeof(result)
    if not ct.windll.psapi.GetProcessMemoryInfo(ct.c_void_p(process()), ct.byref(result), result.cb):
        raise ct.WinError()
    return result.peak / 1024 ** 2


def measure(action, repetitions=1):
    wall, cpu = [], []
    for _ in range(repetitions):
        start, running = perf_counter(), process_time()
        result = action()
        wall.append(1000 * (perf_counter() - start))
        cpu.append(1000 * (process_time() - running))
    tail = sorted(wall)[min(len(wall) - 1, (95 * len(wall) + 99) // 100 - 1)]
    stats = {'median_ms': round(median(wall), 2), 'p95_ms': round(tail, 2),
             'cpu_ms_total': round(sum(cpu), 2), 'cpu_pct': round(100 * sum(cpu) / sum(wall), 1),
             'samples': repetitions}
    return stats, result


def fixture(directory, count):
    vault = directory / 'vault' / 'AI-MEMORY'
    mem = Memory(root=vault, local=directory / 'index')
    slugs = [f'escala-{i}' for i in range(4)]
    for slug in slugs:
        repo = directory / slug
        repo.mkdir()
        mem.register(slug, slug, repo, f'Projeto sintético {slug}.', 'publica', ['local'])

    def note(slug, folder, key, text, kind, stamp, **extra):
        meta = {'id': digest(f'{slug}/{key}'.encode())[:32], 'project': slug, 'classification': 'publica',
                'kind': kind, 'created': stamp, 'updated': stamp, 'author': 'fixture-escala', **extra}
        path = mem.at('01-Projetos', slug, folder, key + '.md')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(render(meta, key, text))
        return path.relative_to(mem.root).as_posix()

    cases = [
        ('backup', 'APRENDIZADOS', 'cofre', 'Salvaguarda lacunar de restauração.', 'resultado-validado', {}),
        ('permissao galpao', 'PESQUISAS', 'galpao', 'Permissão de conexão do galpão.', 'fato-verificado', {}),
        ('procedimento obelisco', 'DECISOES', 'aprovacao', 'Procedimento obelisco autorizado.', 'decisao-aprovada', {'subject': 'obelisco'}),
        ('procedimento farol', 'DECISOES', 'revogacao', 'Procedimento farol revogado.', 'decisao-revogada', {'subject': 'farol'}),
        ('protocolo legado', 'ERROS', 'legado', 'Protocolo legado para telemetria.', 'resultado-validado', {'expires': '2021-01-01'}),
        ('diagnostico juriti', 'PESQUISAS', 'hipotese', 'Diagnóstico juriti preliminar.', 'hipotese', {}),
        ('procedimento farol', 'DECISOES', 'decisao-farol', 'Procedimento farol aprovado.', 'decisao-aprovada', {'subject': 'farol'}),
        ('registro gaviaob', 'APRENDIZADOS', 'vizinho', 'Registro gaviaob no projeto vizinho.', 'resultado-validado', {}),
    ]
    answers = []
    for i, (query, folder, key, body, kind, extra) in enumerate(cases):
        slug = slugs[1 if key == 'vizinho' else 0]
        stamp = '2020-03-01T00:00:00+00:00' if key in ('legado', 'decisao-farol') else '2026-01-01T00:00:00+00:00'
        source = note(slug, folder, key, body, kind, stamp, source='evidência da fixture', **extra)
        answers.append((query, key, source))
    folders = ('APRENDIZADOS', 'SESSOES', 'ERROS', 'PESQUISAS', 'DECISOES', 'EVIDENCIAS', 'TRANSFERENCIAS')
    for i in range(count - 8 * len(slugs) - len(cases)):
        slug = slugs[i % len(slugs)]
        folder = folders[i % len(folders)]
        kind = ('fato-verificado', 'resultado-validado', 'recomendacao', 'hipotese', 'desatualizada')[i % 5]
        note(slug, folder, f'amostra-{i}', f'Componente {i % 37}. Execução de rotina, estado {i % 9}.',
             f'{kind}', f'{2018 + i % 8}-02-{1 + i % 28:02d}T00:00:00+00:00')
    return mem, slugs[0], answers, note


def worker(directory, count):
    mem, project, answers, note = fixture(directory, count)
    rebuild, report = measure(lambda: mem.refresh(full=True))
    require(report['changed'] == count and not report['rejected'], 'Volume indexado diverge')
    note(project, 'PESQUISAS', 'alteracao-pontual', 'Atualização incremental de uma nota.',
         'resultado-validado', now(), source='evidência da fixture')
    incremental, report = measure(mem.refresh)
    require(report['changed'] == 1, 'Atualização incremental diverge')
    clean, _ = measure(mem.refresh, 3)
    timings, _ = measure(lambda: mem.search(project, query='permissao galpao'), 10)
    contextual, _ = measure(lambda: mem.context(project, 2, 'permissao galpao'), 10)
    tokens = {n: mem.context(project, n, 'procedimento obelisco')['approx_tokens'] for n in range(1, 5)}
    expected = {'cofre': 'vigente', 'galpao': 'vigente', 'aprovacao': 'vigente', 'revogacao': 'revogada',
                'legado': 'desatualizada', 'hipotese': 'provisoria', 'decisao-farol': 'superada-ou-ambigua'}
    quality = []
    for query, key, source in answers:
        raw = mem.search(project, query=query, limit=10)
        unique = list(dict.fromkeys(row['source'] for row in raw))
        active = mem.context(project, 2, query)['passages']
        historical = mem.context(project, 4, query)['passages']
        rank = unique.index(source) + 1 if source in unique else None
        if key == 'vizinho':
            passed = not raw and all(row['source'].startswith('01-Projetos/' + project + '/')
                                     for row in active + historical)
        else:
            desired = expected[key]
            checked_status = any(row['source'] == source and row['validity'] == desired for row in historical)
            shown_active = any(row['source'] == source for row in active)
            passed = rank is not None and rank <= 3 and checked_status and shown_active == (desired == 'vigente')
        quality.append({'query': query, 'expected_source': source, 'expected_state': expected.get(key, 'isolado'),
                        'rank': rank, 'pass': passed})
    index_size = (mem.local / 'index.sqlite3').stat().st_size
    return {'notes': count, 'rebuild': rebuild, 'incremental_one_note': incremental, 'refresh_clean': clean,
            'search': timings, 'context': contextual, 'peak_working_set_mib': round(peak_ram(), 2),
            'index_bytes': index_size, 'estimated_tokens': tokens, 'quality': quality}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--worker', type=Path)
    parser.add_argument('--volumes', nargs='+', type=int, default=[100, 1000, 5000, 10000])
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args.worker, args.volumes[0]), ensure_ascii=True))
        return
    if not args.report:
        parser.error('--report é obrigatório')
    base = persistent(local_base())
    cache = safe(base, 'cache')
    cache.mkdir(parents=True, exist_ok=True)
    results = []
    for count in args.volumes:
        with tempfile.TemporaryDirectory(prefix='uam-escala-', dir=cache) as directory:
            result = subprocess.run([sys.executable, '-B', __file__, '--worker', directory, '--volumes', str(count)],
                                    capture_output=True, check=True, text=True)
            item = json.loads(result.stdout)
            results.append(item)
            print(f'{count} notas: {sum(case["pass"] for case in item["quality"])}/{len(item["quality"])} casos', flush=True)
    report = {'date': date.today().isoformat(), 'python': sys.version.split()[0], 'sqlite': sqlite3.sqlite_version,
              'platform': sys.platform, 'results': results}
    atomic(args.report.absolute(), json.dumps(report, ensure_ascii=False, indent=2).encode(), new=True)
    if any(not case['pass'] for item in results for case in item['quality']):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
