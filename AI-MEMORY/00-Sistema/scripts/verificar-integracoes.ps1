# Diagnostico independente e somente leitura. Nao reinicia servicos nem altera configuracoes.
# Execute em PowerShell: & .\verificar-integracoes.ps1
[CmdletBinding()]
param([string]$Python = 'python', [int]$HeadroomPort = 8787)
$ErrorActionPreference = 'Stop'
if ($HeadroomPort -lt 1 -or $HeadroomPort -gt 65535) { throw 'Porta invalida' }
$auditCode = @'
import hashlib, json, pathlib, subprocess, sys, tomllib, urllib.request

home = pathlib.Path.home()
paths = {
    'codex': home / '.codex/config.toml',
    'claude': home / '.claude.json',
    # CLI agy (instalado) lê ~/.gemini/config; ~/.gemini/antigravity é o caminho do IDE, não instalado.
    'antigravity': home / '.gemini/config/mcp_config.json',
}
for client, path in paths.items():
    report = {'client': client, 'configuration_exists': path.exists()}
    if not path.exists():
        print(json.dumps(report)); continue
    raw = path.read_bytes()
    config = tomllib.loads(raw.decode('utf-8-sig')) if path.suffix == '.toml' else json.loads(raw)
    servers = config.get('mcp_servers', config.get('mcpServers', {}))
    entry = servers.get('universal-ai-memory')
    report.update(configuration_sha256=hashlib.sha256(raw).hexdigest(),
                  memory_registered=entry is not None, headroom_registered='headroom' in servers)
    if not entry:
        report['note'] = 'Registro ausente. Nao reutilizar a identidade de outro cliente.'
        print(json.dumps(report)); continue
    args = entry.get('args', [])
    # Nao execute comandos arbitrarios: apenas o servidor Python canônico conhecido.
    expected = pathlib.Path(sys.argv[2]).resolve()
    server_args = [pathlib.Path(a) for a in args if str(a).endswith('mcp_memory.py')]
    if len(server_args) != 1 or server_args[0].resolve() != expected:
        report['note'] = 'Comando inesperado; inspeção manual necessaria.'
        print(json.dumps(report)); continue
    agent = args[args.index('--agent') + 1:args.index('--agent') + 2] if '--agent' in args else []
    if agent != [client]:
        report['note'] = 'Identidade divergente; teste nao executado.'
        print(json.dumps(report)); continue
    report['motor_sha256'] = hashlib.sha256(expected.read_bytes()).hexdigest()
    messages = [
        {'jsonrpc':'2.0','id':1,'method':'initialize','params':{
            'protocolVersion':'2025-11-25','capabilities':{},
            'clientInfo':{'name':'uam-integration-diagnostic','version':'1'}}},
        {'jsonrpc':'2.0','method':'notifications/initialized'},
        {'jsonrpc':'2.0','id':2,'method':'tools/list'},
        {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{
            'name':'identify_project','arguments':{'name':'PortalDemo'}}},
    ]
    try:
        proc = subprocess.run([entry['command'], *args],
            input='\n'.join(map(json.dumps, messages))+'\n', capture_output=True,
            text=True, timeout=20)
        report.update(exit_code=proc.returncode, stderr_bytes=len(proc.stderr.encode()))
        for line in proc.stdout.splitlines():
            message = json.loads(line)
            result = message.get('result', {})
            if message.get('id') == 1: report['server'] = result.get('serverInfo')
            if message.get('id') == 2: report['tool_count'] = len(result.get('tools', []))
            if message.get('id') == 3:
                report['identify_error'] = bool(result.get('isError') or message.get('error'))
                if not report['identify_error']:
                    body = json.loads(result['content'][0]['text'])
                    report['portal_project'] = body.get('id')
                    report['vault'] = body.get('root')
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        report['probe_error'] = type(error).__name__
    print(json.dumps(report, ensure_ascii=True))
for route in ('health','readyz','stats'):
    report = {'headroom_route': route}
    try:
        data = json.load(urllib.request.urlopen('http://127.0.0.1:'+sys.argv[1]+'/'+route, timeout=5))
        for key in ('status','version','uptime_seconds'):
            if key in data: report[key] = data[key]
        if route == 'stats': report['compression_cache'] = data.get('compression_cache')
    except Exception as error:
        report['error'] = type(error).__name__
    print(json.dumps(report))
print(json.dumps({'limitation':'Prova de novos processos MCP configurados; nao certifica processos antigos nem sessoes dos modelos. Nenhum servico reiniciado.'}))
'@
$motorPath = Join-Path (Split-Path $PSScriptRoot -Parent) 'motor\mcp_memory.py'
$auditCode | & $Python -B - $HeadroomPort $motorPath
if ($LASTEXITCODE -ne 0) { throw "Diagnostico falhou: $LASTEXITCODE" }
