# Start the local public site with the deployed PostgreSQL connection in .env.
[CmdletBinding()]
param([switch]$Avm)

$ErrorActionPreference = 'Stop'
$envFile = Join-Path $PSScriptRoot '.env'
if ($Avm) { $envFile = Join-Path $PSScriptRoot 'data/avm/local/reader.env' }
$composeFile = Join-Path $PSScriptRoot 'deploy/public-platform/compose.local.yaml'
if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
    throw "Missing repository .env. Set POSTGRES_URL to the deployed PostgreSQL connection."
}
# Compose gives process variables precedence. Use the repository file for this launch.
$oldAvm = $env:PUBLIC_AVM_LOCAL
$oldReader = $env:PUBLIC_DATABASE_URL
$previousUrl = $env:POSTGRES_URL
try {
    Remove-Item Env:POSTGRES_URL -ErrorAction SilentlyContinue
    Remove-Item Env:PUBLIC_DATABASE_URL -ErrorAction SilentlyContinue
    $env:PUBLIC_AVM_LOCAL = if ($Avm) { '1' } else { '0' }
    docker compose --env-file $envFile -f $composeFile up --build --detach
    if ($LASTEXITCODE -ne 0) { throw 'Startup failed. Check Docker Desktop, the root .env and port 3000.' }
} finally {
    $env:PUBLIC_DATABASE_URL = $oldReader
    $env:PUBLIC_AVM_LOCAL = $oldAvm
    $env:POSTGRES_URL = $previousUrl
}

$site = 'http://localhost:3000'
$deadline = (Get-Date).AddMinutes(2)
do {
    try {
        $health = Invoke-RestMethod "$site/api/v1/health" -TimeoutSec 8 -ErrorAction Stop
        if ($health.status -eq 'ok') {
            $page = Invoke-WebRequest "$site/sheriff-sales" -UseBasicParsing -TimeoutSec 15
            if ($page.StatusCode -eq 200) {
                $sample = Invoke-RestMethod "$site/api/v1/listings?sort=estimate"
                $target = if ($Avm) { 'avm-db/avm_local (avm_reader)' } else { 'configured deployed publication' }
                Write-Output "Reader $target | model $($sample.items[0].model_version)"
                Write-Output "Sheriff sales is ready at $site/sheriff-sales"
                return
            }
        }
    } catch {
        # The web server can accept requests before its API is ready.
    }
    Start-Sleep -Seconds 2
} while ((Get-Date) -lt $deadline)
throw 'Services started, but the site or database health check failed. Inspect Docker Compose logs for sheriff-local.'
