# Run from Task Scheduler under the current non-elevated Windows user.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$folder = Join-Path $PSScriptRoot 'data/operations'
[System.IO.Directory]::CreateDirectory($folder) | Out-Null
$log = Join-Path $folder ("task-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + ".log")
try {
    . .\setup-spark.ps1
    $ErrorActionPreference = 'Continue'
    & .\.venv\Scripts\python.exe -u -m cricsheet_lakehouse.operations run *> $log
    if ($LASTEXITCODE -ne 0) { throw "Refresh failed. See $log" }
    & .\.venv\Scripts\python.exe -m cricsheet_lakehouse.operations health *>> $log
    if ($LASTEXITCODE -ne 0) { throw "Health check failed. See $log" }
    exit 0
} catch {
    $_.Exception.Message | Out-File -Append -FilePath $log
    exit 1
}
