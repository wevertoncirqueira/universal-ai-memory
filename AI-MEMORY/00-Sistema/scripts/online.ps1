param(
  [Parameter(Mandatory, Position=0)][ValidateSet('pacote','importar')][string]$Acao,
  [Parameter(Mandatory)][string]$Projeto,
  [Parameter(Mandatory)][ValidateSet('claude','chatgpt')][string]$Plataforma,
  [int]$Nivel = 2,
  [string]$Arquivo,
  [switch]$Aceitar
)
$py = Join-Path $PSScriptRoot '..\motor\online.py'
$a = @('-B', $py, $Acao, '--project', $Projeto, '--platform', $Plataforma)
if ($Acao -eq 'pacote') { $a += @('--level', $Nivel) }
else { if ($Arquivo) { $a += @('--file', $Arquivo) }; if ($Aceitar) { $a += '--aceitar' } }
$env:PYTHONIOENCODING = 'utf-8'
python @a
