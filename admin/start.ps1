Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
uv run --group admin streamlit run admin/app.py --server.address 127.0.0.1
exit $LASTEXITCODE
