$ErrorActionPreference = 'Stop'
& python -B (Join-Path $PSScriptRoot '../motor/memory.py') @args doctor
exit $LASTEXITCODE
