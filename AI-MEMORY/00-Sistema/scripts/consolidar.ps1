[CmdletBinding()]
param([switch]$SemTesteReal, [string]$DiretorioLocal)

$ErrorActionPreference = 'Stop'
$motor = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../motor')).Path
$python = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$localArgs = @()
if ($DiretorioLocal) {
    $localArgs = @('--local-dir', $DiretorioLocal)
}

& $python -B (Join-Path $motor 'install.py') install @localArgs
if ($LASTEXITCODE -ne 0) { throw 'A instalação da memória falhou.' }
& $python -B (Join-Path $motor 'memory.py') @localArgs doctor
if ($LASTEXITCODE -ne 0) { throw 'A verificação do SQLite falhou.' }

codex mcp get universal-ai-memory
$codexExit = $LASTEXITCODE
$claudeStatus = claude mcp get universal-ai-memory
$claudeExit = $LASTEXITCODE
$claudeStatus | Write-Output
if ($codexExit -ne 0 -or $claudeExit -ne 0 -or ($claudeStatus -join "`n") -notmatch 'Status:.*\bConnected\b') {
    throw 'Verifique o cadastro no Codex e a conexão MCP no Claude Code.'
}

if (-not $SemTesteReal) {
    & $python -B (Join-Path $motor 'validar_clientes.py') @localArgs
    $testExit = $LASTEXITCODE
    & $python -B (Join-Path $motor 'memory.py') @localArgs dashboard
    if ($testExit -ne 0) { throw 'A troca entre clientes ficou incompleta. Consulte a pasta de evidências indicada.' }
    if ($LASTEXITCODE -ne 0) { throw 'A atualização do painel falhou.' }
}
