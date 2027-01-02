# Run from the repository root with the private frozen inputs. No network at inference.
$ErrorActionPreference = 'Stop'
uv run --locked --group ml python -m sheriff_avm.parity
if ($LASTEXITCODE) {throw 'Reference preparation failed'}
docker build -t avm-parity:local -f deploy/valuation/Dockerfile .
if ($LASTEXITCODE) {throw 'Linux worker build failed'}
$fixture=(Resolve-Path data/avm/release54/parity).Path
$probe=(Resolve-Path deploy/valuation/benchmark.py).Path
docker run --rm --network none --read-only --memory 1g --memory-swap 1g --cpus 1 --tmpfs /tmp:rw,size=768m -e TMPDIR=/tmp -e PYTHONPATH=/app --mount "type=bind,source=$fixture,target=/fixture,readonly" --mount "type=bind,source=$probe,target=/app/benchmark.py,readonly" --entrypoint python avm-parity:local /app/benchmark.py
if ($LASTEXITCODE) {throw 'Linux parity failed'}
