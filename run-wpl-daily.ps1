<#
.SYNOPSIS
Repeatable daily WPL 2027 research, coverage, and tournament desk refresh.
Does NOT record owner approvals, schedule, or publish social media posts.
#>
param(
    [string]$DataRoot = "data",
    [string]$OutDir = "data/wpl-2027",
    [string]$ProvisionalFile = "",
    [switch]$SkipNetworkRefresh
)

$ErrorActionPreference = "Stop"
$Py = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { $Py = "python" }

if (-not $SkipNetworkRefresh) {
    Write-Host "[1/4] Refreshing Cricsheet incremental feed & health check..."
    & $Py -m cricsheet_lakehouse.operations refresh --root $DataRoot --feed added-2
    & $Py -m cricsheet_lakehouse.operations health --root $DataRoot
}

Write-Host "[2/4] Updating coverage profiles & verifying WPL 2023-2026 editions..."
& $Py -m cricsheet_lakehouse.coverage --editions --db "$DataRoot/analytics.sqlite"
& $Py -m cricsheet_lakehouse.coverage_profile --db "$DataRoot/analytics.sqlite" --out-dir "$OutDir/datasets"

if ($ProvisionalFile -and (Test-Path $ProvisionalFile)) {
    Write-Host "[3/4] Importing verified provisional scorecard into tournament desk..."
    & $Py -m cricsheet_lakehouse.league_desk --root $DataRoot --import-file $ProvisionalFile
} else {
    Write-Host "[3/4] Rendering tournament desk (fixtures + verified Cricsheet records)..."
    & $Py -m cricsheet_lakehouse.league_desk --root $DataRoot
}

Write-Host "[4/4] Refreshing WPL 2027 mart, reports, 22 match packets, editorial library & index..."
& $Py -m cricsheet_lakehouse.wpl_research --root $DataRoot --out $OutDir

Write-Host "Done. Open $OutDir/index.html and $DataRoot/tournaments/index.html for review."
