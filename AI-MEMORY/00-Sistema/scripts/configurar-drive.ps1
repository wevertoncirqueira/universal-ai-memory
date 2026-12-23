<#
Rotina unica de configuracao do canal Google Drive (pasta UAM-BRIDGE) da Memory Bridge.
Faz, nesta ordem: login OAuth na conta pessoal -> autorizacao por agente -> primeira publicacao -> tarefa agendada (opcional).
Nada e enviado antes da confirmacao. Use somente uma conta Google pessoal (nunca a conta corporativa ACME).

Exemplo:
  powershell -File configurar-drive.ps1 -Conta voce@gmail.com -ClienteJson C:\caminho\client_secret.json `
      -Projeto universal-ai-memory -PermitirPessoal -Agendar
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory)][string]$Conta,
  [Parameter(Mandatory)][string]$ClienteJson,
  [Parameter(Mandatory)][string]$Projeto,
  [string[]]$Agentes = @('chatgpt-online', 'claude-online'),
  [string[]]$Fontes = @('CONTEXTO.md', 'ESTADO-ATUAL.md', 'REGRAS.md', 'PENDENCIAS.md', 'HANDOFF.md', 'TRANSFERENCIAS/*:8'),
  [ValidateRange(1, 4)][int]$Nivel = 2,
  [switch]$PermitirPessoal,
  [switch]$Agendar,
  [int]$IntervaloMin = 15,
  [string]$PermitirDominio,
  [switch]$Sim
)
$ErrorActionPreference = 'Stop'
$motor = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\motor')).Path
$python = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$env:PYTHONIOENCODING = 'utf-8'

if ($Conta -match '(?i)acme') { throw 'A conta corporativa ACME nao e permitida.' }
if (-not (Test-Path -LiteralPath $ClienteJson)) { throw "Arquivo de cliente OAuth nao encontrado: $ClienteJson" }

Write-Host "`nResumo do que sera configurado"
Write-Host "  Conta Google pessoal : $Conta"
Write-Host "  Projeto              : $Projeto  (classificacao conforme o cadastro; pessoal exige -PermitirPessoal)"
Write-Host "  Agentes              : $($Agentes -join ', ')"
Write-Host "  Fontes selecionadas  : $($Fontes -join ', ')"
Write-Host "  Escopos Google       : drive.file (criar os documentos) e drive.readonly (ler a pasta RETORNO)"
Write-Host "  Destino              : Meu Drive/UAM-BRIDGE/$Projeto (somente o contexto filtrado pela Bridge)"
Write-Host "  Agendamento          : $(if ($Agendar) { "a cada $IntervaloMin min" } else { 'nao' })"
if (-not $Sim -and (Read-Host 'Digite SIM para continuar') -ne 'SIM') { throw 'Cancelado pelo usuario.' }

function Invoke-Py([string[]]$ArgList) {
  & $python -B @ArgList
  if ($LASTEXITCODE -ne 0) { throw "Falha: $($ArgList -join ' ')" }
}

# 1. Login (abre o navegador; o servidor local escuta apenas 127.0.0.1 durante o consentimento)
$login = @((Join-Path $motor 'gdrive.py'), 'login', '--account', $Conta, '--client-file', $ClienteJson)
if ($PermitirDominio) { $login += @('--allow-domain', $PermitirDominio) }
Invoke-Py $login

# 2. Autorizacao por agente e destino (selecao explicita de fontes; renovavel apenas dentro dela)
foreach ($agente in $Agentes) {
  $auth = @((Join-Path $motor 'memory.py'), '--json', 'bridge', 'authorize', '--project', $Projeto, '--agent', $agente,
            '--destination', 'google-drive', '--max-level', $Nivel)
  foreach ($f in $Fontes) { $auth += @('--select', $f) }
  if ($PermitirPessoal) { $auth += '--allow-personal' }
  Invoke-Py $auth
}

# 3. Primeira publicacao e importacao de retornos
Invoke-Py @((Join-Path $motor 'gdrive.py'), 'sync', '--project', $Projeto)

# 4. Rotina automatica (publica mudancas, importa retornos para revisao; nunca aceita sozinha)
if ($Agendar) {
  $log = Join-Path $env:LOCALAPPDATA 'UniversalAIMemory\gdrive-sync.log'
  $cmd = "& '$python' -B '$(Join-Path $motor 'gdrive.py')' sync *>> '$log'"
  $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -Command `"$cmd`""
  $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $IntervaloMin)
  Register-ScheduledTask -TaskName 'UAM-BRIDGE-Drive' -Action $action -Trigger $trigger -Force `
    -Description 'Publica contextos autorizados e importa handoffs da pasta UAM-BRIDGE (aceite continua humano).' | Out-Null
  Write-Host "Tarefa agendada UAM-BRIDGE-Drive criada (log: $log)."
}

Write-Host "`nConcluido. Revisar retornos pendentes:"
Write-Host "  python -B `"$(Join-Path $motor 'memory.py')`" bridge inbox --project $Projeto"
Write-Host "  python -B `"$(Join-Path $motor 'memory.py')`" bridge validate --project $Projeto --receipt RECIBO [--accept --review-note TEXTO]"
