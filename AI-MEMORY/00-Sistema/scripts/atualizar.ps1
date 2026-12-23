$ErrorActionPreference = 'Stop'
& python -B (Join-Path $PSScriptRoot '../motor/install.py') update @args
exit $LASTEXITCODE
