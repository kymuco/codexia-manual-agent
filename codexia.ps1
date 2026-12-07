# Codexia local developer preview. Does not change PowerShell execution policy.
$ErrorActionPreference = 'Stop'
$py = "$env:LOCALAPPDATA\Codexia\migration\dw92d_cwa042\venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $py -PathType Leaf)) { throw 'CODEXIA_PYTHON_NOT_FOUND' }
$old = $env:PYTHONPATH
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:PYTHONPATH = "$PSScriptRoot;$PSScriptRoot\src"
    & $py -B -m tools.dw92e_developer_v1 @args
    $code = $LASTEXITCODE
} finally {
    Pop-Location
    $env:PYTHONPATH = $old
}
exit $code
