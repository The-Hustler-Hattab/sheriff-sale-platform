$ErrorActionPreference = 'Stop'
$dir = Join-Path $PSScriptRoot '../../data/avm/local'
New-Item -ItemType Directory -Force $dir | Out-Null
if (!(Test-Path "$dir/admin.env")) {
  $secret = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
  "POSTGRES_PASSWORD=$secret" | Set-Content -Encoding ascii "$dir/admin.env"
  $reader = [guid]::NewGuid().ToString('N')
  "PUBLIC_DATABASE_URL=postgresql+psycopg2://avm_reader:$reader@avm-db:5432/avm_local" | Set-Content -Encoding ascii "$dir/reader.env"
}
if (!(docker network ls --filter 'name=^sheriff-local_default$' -q)) { docker network create sheriff-local_default }
if (docker ps -aq --filter 'name=^/avm-db$') { docker start avm-db }
else { docker run -d --name avm-db --network sheriff-local_default --env-file "$dir/admin.env" -v sheriff-avm-data:/var/lib/postgresql/data -p 127.0.0.1:55496:5432 postgres:17 }
if ($LASTEXITCODE) { throw 'Local database startup failed' }
for ($i=0;$i -lt 45;$i++) {
  docker exec avm-db pg_isready -h 127.0.0.1 -U postgres
  if (!$LASTEXITCODE) { return }
  Start-Sleep 1
}
throw 'Database failed readiness check'
