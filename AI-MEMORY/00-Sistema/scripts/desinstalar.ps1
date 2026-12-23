$ErrorActionPreference = 'Stop'
& python -B (Join-Path $PSScriptRoot '../motor/install.py') uninstall @args
exit $LASTEXITCODE
