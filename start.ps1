# Start the local public site with the deployed PostgreSQL connection in .env.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$envFile = Join-Path $PSScriptRoot '.env'
$composeFile = Join-Path $PSScriptRoot 'deploy/public-platform/compose.local.yaml'
if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
    throw "Missing repository .env. Set POSTGRES_URL to the deployed PostgreSQL connection."
}
# Compose gives process variables precedence. Use the repository file for this launch.
$previousUrl = $env:POSTGRES_URL
try {
    Remove-Item Env:POSTGRES_URL -ErrorAction SilentlyContinue
    docker compose --env-file $envFile -f $composeFile up --build --detach
    if ($LASTEXITCODE -ne 0) { throw 'Startup failed. Check Docker Desktop, the root .env and port 3000.' }
} finally {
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
