# Replay one reviewed countywide market snapshot. Run from Windows Task Scheduler
# after the upstream market and residential evidence has been refreshed.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Events,
    [Parameter(Mandatory)][string]$ParcelKey,
    [string]$Centroids = "data/parcel_centroids_2025_march.csv",
    [switch]$RefreshBoundaries,
    [switch]$Apply
)
$ErrorActionPreference = "Stop"
Push-Location (Join-Path $PSScriptRoot "../..")
try {
    function Invoke-Market([string[]]$Arguments) {
        & uv run sheriff-pipeline neighborhood @Arguments
        if ($LASTEXITCODE -ne 0) { throw "Neighborhood pipeline failed at $($Arguments[0])" }
    }
    $matches = "data/reports/neighborhood/parcel-matches.csv"
    if ($Apply -and -not $env:PUBLIC_PUBLISHER_URL) { throw "Set PUBLIC_PUBLISHER_URL for listing match publication" }
    if ($RefreshBoundaries -or -not (Test-Path -LiteralPath $matches)) {
        Invoke-Market @("download","--raw","data/raw")
        Invoke-Market @("match","--raw","data/raw","--centroids",$Centroids,"--output",$matches)
        Invoke-Market @("render","--raw","data/raw","--output","apps/web/public/market")
    }
    $arguments = @("statistics","--events",$Events,"--centroids",$Centroids,"--key",$ParcelKey,"--matches",$matches,"--output","data/reports/neighborhood/statistics.csv")
    if ($Apply) { $arguments += "--apply" }
    Invoke-Market $arguments
    if ($Apply) { Invoke-Market @("publish-matches","--matches",$matches) }
} finally { Pop-Location }
