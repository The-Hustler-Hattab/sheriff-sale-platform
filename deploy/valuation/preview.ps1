# Disposable PostgreSQL 18 reader only. Never load the repository .env.
$ErrorActionPreference = 'Stop'
$env:PUBLIC_AVM_RELEASE='1'
$env:PUBLIC_AVM_LOCAL='0'
$env:PUBLIC_EXPERIMENTAL_ESTIMATES='1'
$env:PUBLIC_DATABASE_URL='postgresql+psycopg2://sheriff_web@127.0.0.1:55497/postgres'
$env:NUXT_API_ORIGIN='http://127.0.0.1:8054'
$env:NUXT_PUBLIC_SITE_ORIGIN='http://127.0.0.1:3054'
$env:NITRO_HOST='127.0.0.1'
$env:NITRO_PORT='3054'
$env:AVM_BROWSER='1'
$env:AVM_RELEASE_TEST='1'
$env:VALUATION_PREVIEW_URL=$env:NUXT_PUBLIC_SITE_ORIGIN
$env:VALUATION_SAMPLE_DIR='data/avm/screens54'
$api=Start-Process -WindowStyle Hidden -PassThru .venv/Scripts/python.exe -ArgumentList '-m uvicorn sheriff_public.api:app --host 127.0.0.1 --port 8054'
try {
  $web=Start-Process -WindowStyle Hidden -PassThru node -ArgumentList 'apps/web/.output/server/index.mjs'
  Start-Sleep 6
  if ($api.HasExited -or $web.HasExited) { throw 'Preview startup failed' }
  uv run pytest -q tests/test_avm_preview.py tests/test_valuation_browser.py --tb=short
  if ($LASTEXITCODE) {throw 'Browser verification failed'}
} finally {
  if (!$api.HasExited) { Stop-Process -InputObject $api }
  if ($web -and !$web.HasExited) { Stop-Process -InputObject $web }
}
