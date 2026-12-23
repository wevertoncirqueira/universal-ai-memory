$ErrorActionPreference = 'Stop'
& python -B (Join-Path $PSScriptRoot '../motor/install.py') install @args
exit $LASTEXITCODE
